"""
Developer email notifications (runs by itself in the background, no buttons in the app).

Every NOTIFY_INTERVAL_MIN minutes, for every PRD's Jira project:
  1. New issue assigned to a developer   -> email the developer.
     Many new issues for one developer at once (e.g. stories generated) -> ONE summary email.
  2. New comment on a developer's issue  -> email the developer (comment text + link).
  3. Developer did not respond in NOTIFY_REMINDER_HOURS -> reminder email
     (max NOTIFY_MAX_REMINDERS; several due at once -> one reminder email).
     "Responded" = replied to our email, commented on the issue, or changed the issue status.
  4. Developer replies to our email -> the reply is added to the Jira issue as a comment.
     Replies are read from the sender Gmail inbox over IMAP (same App Password as SMTP).
     Only replies FROM the developer the email went to are accepted.

Nothing old is emailed: the first run only remembers the start time per project.
Comments posted by this app start with BOT_MARKER and never trigger emails.

.env (all optional except SMTP_USER / SMTP_PASSWORD):
  NOTIFY_ENABLED=true
  NOTIFY_INTERVAL_MIN=2            check Jira + inbox every N minutes
  NOTIFY_REMINDER_HOURS=24         remind after N hours without response (decimals ok, e.g. 0.1 for testing)
  NOTIFY_MAX_REMINDERS=2
  NOTIFY_DIGEST_MIN=4              this many new issues for one developer at once -> one summary email
  NOTIFY_SKIP_OWN_COMMENTS=true    false = also email when the developer comments on their own issue
                                   (needed for testing when everybody uses the same Jira account)
  NOTIFY_READ_REPLIES=true         read email replies and post them to Jira
  IMAP_HOST=imap.gmail.com
"""

import email
import email.header
import html
import imaplib
import os
import re
import secrets
import smtplib
import ssl
import threading
import time
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr, make_msgid, parseaddr
from pathlib import Path

from dotenv import load_dotenv

from app.db.models import PRD, NotifyEvent, NotifyState, Story, TeamMember, utc_now
from app.services.jira_service import (
    BOT_MARKER,
    add_issue_comment,
    get_issue_comments,
    get_issue_description,
    issue_link,
    search_issues,
)

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"
TOKEN_RE = re.compile(r"\[(PP-[A-Z0-9]{6})\]")


# ---------------------------------------------------------------------------
# Settings + small helpers
# ---------------------------------------------------------------------------

def settings():
    load_dotenv(ENV_FILE, override=True)

    def num(name, default):
        try:
            return float(os.getenv(name, str(default)))
        except ValueError:
            return float(default)

    return {
        "enabled": os.getenv("NOTIFY_ENABLED", "true").lower() == "true",
        "interval_min": num("NOTIFY_INTERVAL_MIN", 2),
        "reminder_hours": num("NOTIFY_REMINDER_HOURS", 24),
        "max_reminders": int(num("NOTIFY_MAX_REMINDERS", 2)),
        "digest_min": int(num("NOTIFY_DIGEST_MIN", 4)),
        "skip_own_comments": os.getenv("NOTIFY_SKIP_OWN_COMMENTS", "true").lower() == "true",
        "read_replies": os.getenv("NOTIFY_READ_REPLIES", "true").lower() == "true",
        "smtp_user": os.getenv("SMTP_USER", "").strip(),
        "smtp_password": os.getenv("SMTP_PASSWORD", "").replace(" ", "").strip(),
        "smtp_host": os.getenv("SMTP_HOST", "smtp.gmail.com"),
        "smtp_port": int(num("SMTP_PORT", 465)),
        "imap_host": os.getenv("IMAP_HOST", "imap.gmail.com"),
        "email_from": os.getenv("EMAIL_FROM", "").strip(),
    }


def _aware(value):
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _parse_jira_date(value):
    if not value:
        return None
    text = re.sub(r"\.\d+", "", value.replace("Z", "+00:00"))
    text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text)
    try:
        return _aware(datetime.fromisoformat(text))
    except ValueError:
        return None


def _new_token():
    while True:
        token = "PP-" + secrets.token_hex(3).upper()
        if not NotifyEvent.objects(token=token).first():
            return token


def _developer_for(issue):
    """(name, email, account_id) of the developer for a Jira issue, or None if no email is known."""
    member = None
    if issue.get("assignee_id"):
        member = TeamMember.objects(jira_account_id=issue["assignee_id"], active="yes").first()
    if member is None:
        story = Story.objects(jira_issue_key=issue["key"]).first()
        if story and story.assignee_member_id:
            try:
                member = TeamMember.objects(id=story.assignee_member_id, active="yes").first()
            except Exception:
                member = None
    if member is None or not member.email:
        return None
    return member.name, member.email.strip(), member.jira_account_id or issue.get("assignee_id") or ""


# ---------------------------------------------------------------------------
# Sending email
# ---------------------------------------------------------------------------

def send_mail(cfg, to_email, subject, text, html_body, reply_to_ids=None):
    """Sends one email and returns its Message-ID."""
    if not cfg["smtp_user"] or not cfg["smtp_password"]:
        raise ValueError("SMTP_USER / SMTP_PASSWORD missing in .env")

    message = MIMEMultipart("alternative")
    message_id = make_msgid(domain="productpilot.local")
    message["Message-ID"] = message_id
    message["Subject"] = subject
    message["From"] = cfg["email_from"] or formataddr(("ProductPilot", cfg["smtp_user"]))
    message["To"] = to_email
    message["Reply-To"] = cfg["smtp_user"]
    if reply_to_ids:
        message["In-Reply-To"] = reply_to_ids[-1]
        message["References"] = " ".join(reply_to_ids)
    message.attach(MIMEText(text, "plain", "utf-8"))
    message.attach(MIMEText(html_body, "html", "utf-8"))

    context = ssl.create_default_context()
    if cfg["smtp_port"] == 465:
        with smtplib.SMTP_SSL(cfg["smtp_host"], 465, context=context, timeout=30) as server:
            server.login(cfg["smtp_user"], cfg["smtp_password"])
            server.sendmail(cfg["smtp_user"], [to_email], message.as_string())
    else:
        with smtplib.SMTP(cfg["smtp_host"], cfg["smtp_port"], timeout=30) as server:
            server.starttls(context=context)
            server.login(cfg["smtp_user"], cfg["smtp_password"])
            server.sendmail(cfg["smtp_user"], [to_email], message.as_string())
    return message_id


def _wrap(title, body_html, footer):
    return f"""<div style="font-family:Arial,Helvetica,sans-serif;max-width:600px;color:#1f2328;font-size:14px;line-height:1.5">
<h2 style="font-size:18px;margin:0 0 12px 0">{title}</h2>
{body_html}
<p style="color:#8c959f;font-size:12px;margin-top:24px">{footer}</p></div>"""


def _button(url, label):
    return (f'<p style="margin:18px 0"><a href="{html.escape(url)}" style="background:#0969da;color:#fff;'
            f'text-decoration:none;padding:9px 16px;border-radius:6px;font-weight:bold">{label}</a></p>')


def _comment_email(ev, reminder=0):
    e = html.escape
    prefix = f"Reminder {reminder}: " if reminder else ""
    subject = f"{prefix}[{ev.issue_key}] New comment from {ev.comment_author}: {ev.issue_summary} [{ev.token}]"
    lead = ("You have not answered this comment yet." if reminder else
            f"{e(ev.comment_author)} commented on your issue.")
    body = (
        f"<p>Hi {e(ev.developer_name)},</p><p>{lead}</p>"
        f"<p><b>{e(ev.issue_key)}</b> · {e(ev.issue_summary)}</p>"
        f'<blockquote style="border-left:4px solid #d0d7de;margin:0;padding:8px 12px;background:#f6f8fa">'
        f"{e(ev.comment_text).replace(chr(10), '<br>')}</blockquote>"
        f"<p><b>Just reply to this email</b> and your answer will be added to the Jira issue as a comment.</p>"
        + _button(issue_link(ev.issue_key), "Open in Jira")
    )
    text = (
        f"Hi {ev.developer_name},\n\n{'You have not answered this comment yet.' if reminder else ev.comment_author + ' commented on your issue.'}\n\n"
        f"{ev.issue_key} - {ev.issue_summary}\n\n\"{ev.comment_text}\"\n\n"
        f"Reply to this email and your answer will be added to the Jira issue.\n{issue_link(ev.issue_key)}"
    )
    return subject, text, _wrap(f"💬 {prefix}New comment on {e(ev.issue_key)}", body,
                                f"Sent by ProductPilot · ref {ev.token}")


def _description(issue_key, limit=1500):
    """Issue description for the email. The email still goes out if Jira does not return it."""
    try:
        text = get_issue_description(issue_key)
    except Exception as exc:
        print(f"[notify] {issue_key}: description not loaded: {str(exc)[:150]}")
        return ""
    return text if len(text) <= limit else text[:limit].rstrip() + "..."


def _created_email(ev, reminder=0):
    e = html.escape
    description = _description(ev.issue_key)
    description_html = (
        '<div style="border-left:4px solid #d0d7de;padding:8px 12px;background:#f6f8fa">'
        f"<b>Description</b><br>{e(description).replace(chr(10), '<br>')}</div>" if description else ""
    )
    prefix = f"Reminder {reminder}: " if reminder else ""
    subject = f"{prefix}[{ev.issue_key}] Assigned to you: {ev.issue_summary} [{ev.token}]"
    lead = ("This issue is still in To Do. Please start it or reply if something blocks you." if reminder
            else "A new issue was created and assigned to you.")
    body = (
        f"<p>Hi {e(ev.developer_name)},</p><p>{lead}</p>"
        f"<p><b>{e(ev.issue_key)}</b> · {e(ev.issue_summary)}</p>"
        f"{description_html}"
        f"<p>Questions? <b>Reply to this email</b> and your message will be added to the Jira issue as a comment.</p>"
        + _button(issue_link(ev.issue_key), "Open in Jira")
    )
    text = (f"Hi {ev.developer_name},\n\n{lead}\n\n{ev.issue_key} - {ev.issue_summary}\n\n"
            + (f"Description:\n{description}\n\n" if description else "")
            + f"{issue_link(ev.issue_key)}\n\nReply to this email to add a comment to the issue.")
    return subject, text, _wrap(f"📌 {prefix}{e(ev.issue_key)} is assigned to you", body,
                                f"Sent by ProductPilot · ref {ev.token}")


def _digest_email(dev_name, events, project_key, reminder=False):
    e = html.escape
    rows = "".join(
        f'<li style="margin:4px 0"><a href="{e(issue_link(ev.issue_key))}"><b>{e(ev.issue_key)}</b></a> '
        f"{e(ev.issue_summary)}"
        + (f' <span style="color:#57606a">({e(ev.kind == "comment" and "new comment from " + ev.comment_author or "new issue")})</span>' if reminder else "")
        + "</li>"
        for ev in events
    )
    if reminder:
        subject = f"Reminder: {len(events)} issues are waiting for you [{project_key}]"
        lead = "These issues are still waiting for you (no reply, comment or status change yet):"
        title = f"⏰ {len(events)} issues waiting for you"
    else:
        subject = f"{len(events)} new issues assigned to you [{project_key}]"
        lead = f"{len(events)} new issues were created and assigned to you:"
        title = f"📌 {len(events)} new issues for you"
    body = (f"<p>Hi {e(dev_name)},</p><p>{lead}</p><ul style='padding-left:20px'>{rows}</ul>"
            "<p>To ask a question about one issue, comment on it in Jira.</p>")
    text = f"Hi {dev_name},\n\n{lead}\n" + "\n".join(
        f"- {ev.issue_key} {ev.issue_summary} {issue_link(ev.issue_key)}" for ev in events)
    return subject, text, _wrap(title, body, "Sent by ProductPilot")


# ---------------------------------------------------------------------------
# One check of one Jira project
# ---------------------------------------------------------------------------

def _minutes_since(moment, cap_days=3):
    minutes = int((datetime.now(timezone.utc) - moment).total_seconds() / 60) + 5
    return max(5, min(minutes, cap_days * 24 * 60))


def _check_project(cfg, project_key, prd_id, summary):
    state = NotifyState.objects(project_key=project_key).first()
    if state is None:
        # First run: remember "now", never email about older things
        NotifyState(project_key=project_key, started_at=utc_now(), last_run_at=utc_now()).save()
        summary["new_projects"].append(project_key)
        return
    started = _aware(state.started_at)
    window = _minutes_since(started)

    # 1. New issues
    created_by_dev = {}
    for issue in search_issues(
        f'project = "{project_key}" AND created >= -{window}m AND issuetype != Epic ORDER BY created ASC', 200
    ):
        created = _parse_jira_date(issue["created"])
        if not created or created <= started:
            continue
        if NotifyEvent.objects(event_key=f"created:{issue['key']}").first():
            continue
        dev = _developer_for(issue)
        if not dev:
            continue  # not assigned yet (or no email) -> checked again next time
        created_by_dev.setdefault(dev[1].lower(), []).append((issue, dev))

    for _, items in created_by_dev.items():
        events = []
        for issue, (name, mail, account_id) in items:
            events.append(NotifyEvent(
                event_key=f"created:{issue['key']}", kind="created", token=_new_token(), prd_id=prd_id,
                project_key=project_key, issue_key=issue["key"], issue_summary=issue["summary"],
                developer_name=name, developer_email=mail, developer_account_id=account_id,
                status_at_event=issue["status_category"], digest=1 if len(items) >= cfg["digest_min"] else 0,
            ))
        try:
            if len(events) >= cfg["digest_min"]:
                subject, text, body = _digest_email(events[0].developer_name, events, project_key)
                mid = send_mail(cfg, events[0].developer_email, subject, text, body)
                for ev in events:
                    ev.message_ids = [mid]
            else:
                for ev in events:
                    subject, text, body = _created_email(ev)
                    ev.message_ids = [send_mail(cfg, ev.developer_email, subject, text, body)]
            for ev in events:
                ev.sent_at = utc_now()
                ev.save()
            summary["emails"] += 1 if len(events) >= cfg["digest_min"] else len(events)
            summary["new_issue_events"] += len(events)
        except Exception as exc:
            summary["errors"].append(f"{project_key} new-issue email: {str(exc)[:200]}")

    # 2. New comments (+ developer comments count as "responded")
    for issue in search_issues(f'project = "{project_key}" AND updated >= -{window}m ORDER BY updated ASC', 200):
        try:
            comments = get_issue_comments(issue["key"])
        except Exception as exc:
            summary["errors"].append(f"{issue['key']} comments: {str(exc)[:150]}")
            continue
        for c in comments:
            created = _parse_jira_date(c["created"])
            if not created or created <= started or not c["text"]:
                continue
            if c["text"].strip().startswith(BOT_MARKER):
                continue  # posted by this app (e.g. an email reply) -> never triggers emails

            # A comment by the developer answers their open events on this issue
            for ev in NotifyEvent.objects(issue_key=issue["key"], status="open",
                                          developer_account_id=c["author_account_id"]):
                if ev.developer_account_id and _aware(ev.sent_at) and created > _aware(ev.sent_at):
                    ev.status, ev.answered_how, ev.updated_at = "answered", "jira_comment", utc_now()
                    ev.save()
                    summary["answered"] += 1

            key = f"comment:{c['id']}"
            if NotifyEvent.objects(event_key=key).first():
                continue
            dev = _developer_for(issue)
            if not dev:
                continue
            name, mail, account_id = dev
            if cfg["skip_own_comments"] and account_id and c["author_account_id"] == account_id:
                continue
            ev = NotifyEvent(
                event_key=key, kind="comment", token=_new_token(), prd_id=prd_id, project_key=project_key,
                issue_key=issue["key"], issue_summary=issue["summary"], comment_id=c["id"],
                comment_author=c["author_name"], comment_author_id=c["author_account_id"],
                comment_text=c["text"][:3000], developer_name=name, developer_email=mail,
                developer_account_id=account_id, status_at_event=issue["status_category"],
            )
            try:
                subject, text, body = _comment_email(ev)
                ev.message_ids = [send_mail(cfg, mail, subject, text, body)]
                ev.sent_at = utc_now()
                ev.save()
                summary["emails"] += 1
                summary["comment_events"] += 1
            except Exception as exc:
                summary["errors"].append(f"{issue['key']} comment email: {str(exc)[:200]}")

    state.last_run_at = utc_now()
    state.last_error = "; ".join(summary["errors"])[:500] or None
    state.save()


# ---------------------------------------------------------------------------
# Status changes + reminders (all projects)
# ---------------------------------------------------------------------------

def _check_status_changes(summary):
    open_events = list(NotifyEvent.objects(status="open"))
    keys = sorted({ev.issue_key for ev in open_events})
    current = {}
    for start in range(0, len(keys), 50):
        chunk = ", ".join(f'"{k}"' for k in keys[start:start + 50])
        for issue in search_issues(f"key in ({chunk})", 100):
            current[issue["key"]] = issue
    for ev in open_events:
        issue = current.get(ev.issue_key)
        if issue and ev.status_at_event and issue["status_category"] != ev.status_at_event:
            ev.status, ev.answered_how, ev.updated_at = "answered", "status_change", utc_now()
            ev.save()
            summary["answered"] += 1


def _send_reminders(cfg, summary):
    now = datetime.now(timezone.utc)
    wait = timedelta(hours=cfg["reminder_hours"])
    due = {}
    for ev in NotifyEvent.objects(status="open"):
        last = _aware(ev.last_reminder_at) or _aware(ev.sent_at)
        if not last or now - last < wait:
            continue
        if ev.reminders_sent >= cfg["max_reminders"]:
            ev.status, ev.answered_how, ev.updated_at = "closed", "no_response", utc_now()
            ev.save()
            continue
        due.setdefault(ev.developer_email.lower(), []).append(ev)

    for _, events in due.items():
        try:
            if len(events) == 1:
                ev = events[0]
                number = ev.reminders_sent + 1
                maker = _comment_email if ev.kind == "comment" else _created_email
                subject, text, body = maker(ev, reminder=number)
                mid = send_mail(cfg, ev.developer_email, subject, text, body, reply_to_ids=ev.message_ids)
                ev.message_ids = ev.message_ids + [mid]
            else:
                subject, text, body = _digest_email(events[0].developer_name, events,
                                                    events[0].project_key, reminder=True)
                send_mail(cfg, events[0].developer_email, subject, text, body)
            for ev in events:
                ev.reminders_sent += 1
                ev.last_reminder_at = utc_now()
                ev.updated_at = utc_now()
                ev.save()
            summary["emails"] += 1
            summary["reminders"] += len(events)
        except Exception as exc:
            summary["errors"].append(f"reminder to {events[0].developer_email}: {str(exc)[:200]}")


# ---------------------------------------------------------------------------
# Email replies -> Jira comments (IMAP)
# ---------------------------------------------------------------------------

QUOTE_START = [
    re.compile(r"^On .{5,200}wrote:\s*$", re.S),          # Gmail / Apple: "On Mon, ... <x> wrote:"
    re.compile(r"^-{2,}\s*Original Message\s*-{2,}", re.I),
    re.compile(r"^From:\s.+", re.I),                       # Outlook
    re.compile(r"^_{5,}"),
]


def clean_reply(text):
    """Keeps only the new part of an email reply (drops the quoted old email and signature)."""
    lines = (text or "").replace("\r\n", "\n").split("\n")
    kept = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        two = (stripped + " " + (lines[i + 1].strip() if i + 1 < len(lines) else "")).strip()
        if any(p.match(stripped) for p in QUOTE_START) or (stripped.startswith("On ") and QUOTE_START[0].match(two)):
            break
        if stripped.startswith(">"):
            continue
        if stripped == "--":
            break
        kept.append(line.rstrip())
    return "\n".join(kept).strip()


def _plain_body(msg):
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain" and "attachment" not in str(part.get("Content-Disposition")):
                return part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
        for part in msg.walk():
            if part.get_content_type() == "text/html":
                raw = part.get_payload(decode=True).decode(part.get_content_charset() or "utf-8", "replace")
                raw = re.sub(r"<br\s*/?>|</p>|</div>", "\n", raw, flags=re.I)
                return html.unescape(re.sub(r"<[^>]+>", "", raw))
        return ""
    return msg.get_payload(decode=True).decode(msg.get_content_charset() or "utf-8", "replace")


def _decode_subject(value):
    parts = email.header.decode_header(value or "")
    return "".join(p.decode(c or "utf-8", "replace") if isinstance(p, bytes) else p for p, c in parts)


def read_email_replies(cfg, summary):
    if not cfg["read_replies"] or not cfg["smtp_user"] or not cfg["smtp_password"]:
        return
    since = (datetime.now() - timedelta(days=3)).strftime("%d-%b-%Y")
    imap = imaplib.IMAP4_SSL(cfg["imap_host"], 993)
    try:
        imap.login(cfg["smtp_user"], cfg["smtp_password"])
        imap.select("INBOX")
        # Search by sender, then look for our PP-XXXXXX ref ourselves
        # (Gmail searches whole words, so SUBJECT "PP-" can miss "PP-8DCE80").
        senders = sorted({(ev.developer_email or "").strip().lower() for ev in NotifyEvent.objects()} - {""})
        nums = []
        for sender in senders:
            status, data = imap.search(None, f'(SINCE "{since}" FROM "{sender}")')
            if status == "OK" and data and data[0]:
                nums += [n for n in data[0].split() if n not in nums]
        summary["inbox_from_developers"] = len(nums)
        for num in nums:
            # Subject first, so other mails from the developer are not downloaded
            status, parts = imap.fetch(num, "(BODY.PEEK[HEADER.FIELDS (SUBJECT)])")
            if status != "OK" or not parts or not isinstance(parts[0], tuple):
                continue
            header = email.message_from_bytes(parts[0][1])
            if not TOKEN_RE.search(_decode_subject(header.get("Subject"))):
                continue
            summary["reply_emails_found"] += 1
            # BODY.PEEK = do not mark as read
            status, parts = imap.fetch(num, "(BODY.PEEK[])")
            if status != "OK" or not parts or not isinstance(parts[0], tuple):
                continue
            msg = email.message_from_bytes(parts[0][1])
            mid = (msg.get("Message-ID") or "").strip()
            if not mid or NotifyEvent.objects(reply_message_ids=mid).first() or NotifyEvent.objects(message_ids=mid).first():
                continue  # already handled, or one of our own emails
            match = TOKEN_RE.search(_decode_subject(msg.get("Subject")))
            if not match:
                continue
            ev = NotifyEvent.objects(token=match.group(1)).first()
            if not ev:
                continue
            sender = parseaddr(msg.get("From", ""))[1].lower()
            if sender != (ev.developer_email or "").lower():
                ev.update(push__reply_message_ids=mid)   # remember it, but never post it
                summary["ignored_replies"] += 1
                continue
            reply = clean_reply(_plain_body(msg))
            if not reply:
                ev.update(push__reply_message_ids=mid)
                continue
            try:
                created = add_issue_comment(
                    ev.issue_key, f"{BOT_MARKER} · email reply from {ev.developer_name}:\n{reply[:4000]}",
                    reply_to=ev.comment_id,
                )
                ev.reply_comment_id = str(created.get("id", ""))
                ev.reply_text = reply[:4000]
                ev.status, ev.answered_how = "answered", "email_reply"
                ev.reply_message_ids = ev.reply_message_ids + [mid]
                ev.updated_at = utc_now()
                ev.save()
                summary["replies_posted"] += 1
            except Exception as exc:
                summary["errors"].append(f"post reply to {ev.issue_key}: {str(exc)[:200]}")
    finally:
        try:
            imap.logout()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------

_lock = threading.Lock()
_started = False
last_run = {"at": None, "summary": None}


def run_once():
    """One full check: new issues, new comments, status changes, reminders, email replies."""
    cfg = settings()
    summary = {"new_projects": [], "new_issue_events": 0, "comment_events": 0, "answered": 0,
               "reminders": 0, "replies_posted": 0, "ignored_replies": 0, "emails": 0,
               "inbox_from_developers": 0, "reply_emails_found": 0, "errors": []}
    if not _lock.acquire(blocking=False):
        summary["errors"].append("Another check is already running")
        return summary
    try:
        projects = {}
        for prd in PRD.objects(jira_project_key__ne=None):
            if prd.jira_project_key and prd.jira_project_key not in projects:
                projects[prd.jira_project_key] = str(prd.id)
        for project_key, prd_id in projects.items():
            try:
                _check_project(cfg, project_key, prd_id, summary)
            except Exception as exc:
                summary["errors"].append(f"{project_key}: {str(exc)[:200]}")
        for step in (_check_status_changes_step, read_email_replies_step, _send_reminders_step):
            try:
                step(cfg, summary)
            except Exception as exc:
                summary["errors"].append(f"{step.__name__}: {str(exc)[:200]}")
    finally:
        _lock.release()
    last_run["at"] = datetime.now().strftime("%d %b %Y, %I:%M:%S %p")
    last_run["summary"] = summary
    return summary


# small adapters so every step has the same (cfg, summary) shape
def _check_status_changes_step(cfg, summary):
    _check_status_changes(summary)


def read_email_replies_step(cfg, summary):
    read_email_replies(cfg, summary)


def _send_reminders_step(cfg, summary):
    _send_reminders(cfg, summary)


def start_notifier():
    """Background thread: run_once() every NOTIFY_INTERVAL_MIN minutes (if NOTIFY_ENABLED=true)."""
    global _started
    cfg = settings()
    if not cfg["enabled"] or _started:
        return False
    _started = True

    def loop():
        time.sleep(20)  # let the app finish starting
        while True:
            try:
                result = run_once()
                if result["emails"] or result["replies_posted"] or result["errors"]:
                    print(f"[notify] {result}")
            except Exception as exc:
                print(f"[notify] check failed: {str(exc)[:200]}")
            time.sleep(max(settings()["interval_min"], 0.5) * 60)

    threading.Thread(target=loop, daemon=True, name="developer-notifier").start()
    print(f"[notify] developer email notifier started: every {cfg['interval_min']:g} min")
    return True
