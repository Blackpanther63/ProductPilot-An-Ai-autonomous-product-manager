"""
AI sprint report agent: sprint progress summary + email.

Report contents:
  - Sprint stats from Jira: done / in progress / to do (stories + story points), % done,
    days left, expected % by today (ideal line) and on-track / behind.
  - Per member: done / in progress / to do (assignee from the app, else from Jira).
  - Risks: stale in-progress stories, Must Have stories not started late in the sprint,
    "blocker" comments and unanswered questions (from the comment agent), over-capacity members.
  - Groq: 2-3 line summary, "today's focus" (2-3 stories with reason), and advice.
    If Groq fails, a rule-based summary is used so the report always works.

Email (free Gmail SMTP). .env:
  SMTP_HOST=smtp.gmail.com
  SMTP_PORT=465
  SMTP_USER=yourname@gmail.com
  SMTP_PASSWORD=xxxx xxxx xxxx xxxx     # Gmail App Password (not your normal password)
  EMAIL_FROM=ProductPilot <yourname@gmail.com>   # optional
  REPORT_EXTRA_EMAILS=                  # optional, comma separated (e.g. mentors)
  SPRINT_REPORT_DAILY_TIME=             # e.g. 09:30 = send every day at 09:30 (PC time). Empty = off
  SPRINT_REPORT_STALE_DAYS=2            # in-progress story not updated for N days = risk
"""

import html
import json
import os
import re
import smtplib
import ssl
import threading
import time
from datetime import datetime, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path

from dotenv import load_dotenv

from app.db.models import (
    PRD,
    JiraComment,
    NotifyEvent,
    ProblemStatement,
    SprintReport,
    Story,
    TeamMember,
)
from app.services.jira_service import BASE_URL, get_active_sprint, get_jira_sprint, get_sprint_issues

ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

CATEGORY_NAMES = {"done": "Done", "indeterminate": "In Progress", "new": "To Do"}
PRIORITY_NAMES = {1: "Must Have", 2: "Should Have", 3: "Could Have"}


def _env_int(name, default):
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _parse_jira_date(value):
    """Jira dates: '2026-12-16T10:00:00.000+0000' or '...Z' -> aware datetime (or None)."""
    if not value:
        return None
    text = value.replace("Z", "+00:00")
    text = re.sub(r"\.\d+", "", text)
    text = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", text)
    try:
        parsed = datetime.fromisoformat(text)
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _story_points(story):
    if story and story.story_points:
        return story.story_points
    points = ((story.genai_output or {}).get("story_points") if story else None)
    return points if isinstance(points, int) and points > 0 else 3


def _product_title(prd):
    try:
        problem = ProblemStatement.objects(id=prd.problem_id).first()
    except Exception:
        problem = None
    return problem.title if problem else "Product"


def board_link(prd):
    if not BASE_URL or not prd.jira_board_id:
        return None
    if prd.jira_project_key:
        return f"{BASE_URL}/jira/software/projects/{prd.jira_project_key}/boards/{prd.jira_board_id}"
    return f"{BASE_URL}/jira/software/c/boards/{prd.jira_board_id}"


# ---------------------------------------------------------------------------
# 1. Collect data
# ---------------------------------------------------------------------------

def _find_sprint(prd):
    sprint = None
    if prd.jira_sprint_id:
        try:
            sprint = get_jira_sprint(prd.jira_sprint_id)
            if sprint.get("state") != "active":
                sprint = None
        except Exception:
            sprint = None
    if sprint is None and prd.jira_board_id:
        sprint = get_active_sprint(prd.jira_board_id)
    return sprint


def collect_sprint_data(prd):
    if not prd.jira_board_id:
        raise ValueError("This PRD has no Jira board yet")

    sprint = _find_sprint(prd)
    if not sprint:
        raise ValueError("No active sprint on this PRD's board. Start the sprint first.")

    now = datetime.now(timezone.utc)
    start = _parse_jira_date(sprint.get("startDate")) or now
    end = _parse_jira_date(sprint.get("endDate")) or now
    total_days = max((end - start).total_seconds() / 86400, 1)
    elapsed_days = min(max((now - start).total_seconds() / 86400, 0), total_days)
    days_left = max((end - now).total_seconds() / 86400, 0)
    expected_pct = round(100 * elapsed_days / total_days)

    jira_issues = [i for i in get_sprint_issues(sprint["id"]) if i["type"] != "Epic"]
    stories_by_key = {
        s.jira_issue_key: s for s in Story.objects(prd_id=str(prd.id)) if s.jira_issue_key
    }

    # Story ids from the AI (US-7) -> Jira keys (CERA-11), so the email never shows US-ids
    us_to_key = {
        (s.genai_output or {}).get("id"): s.jira_issue_key
        for s in stories_by_key.values() if (s.genai_output or {}).get("id")
    }

    stale_days = _env_int("SPRINT_REPORT_STALE_DAYS", 2)
    items = []
    for issue in jira_issues:
        story = stories_by_key.get(issue["key"])
        updated = _parse_jira_date(issue["updated"])
        idle_days = round((now - updated).total_seconds() / 86400, 1) if updated else 0
        items.append(
            {
                "key": issue["key"],
                "title": issue["summary"],
                "status": issue["status"],
                "category": issue["status_category"],
                "assignee": (story.assignee_name if story and story.assignee_name else issue["assignee"]) or "Unassigned",
                "priority": PRIORITY_NAMES.get(story.priority if story else None, "-"),
                "priority_num": story.priority if story else 3,
                "points": _story_points(story),
                "idle_days": idle_days,
                "depends_on": [us_to_key.get(d, d) for d in (story.depends_on or [])] if story else [],
            }
        )

    def count(cat):
        return sum(1 for i in items if i["category"] == cat)

    def points(cat):
        return sum(i["points"] for i in items if i["category"] == cat)

    total_points = sum(i["points"] for i in items) or 1
    done_pct = round(100 * points("done") / total_points)

    stats = {
        "total": len(items),
        "done": count("done"),
        "in_progress": count("indeterminate"),
        "todo": count("new"),
        "points_total": sum(i["points"] for i in items),
        "points_done": points("done"),
        "points_in_progress": points("indeterminate"),
        "done_pct": done_pct,
        "expected_pct": expected_pct,
        "days_total": round(total_days),
        "days_left": round(days_left, 1),
        "on_track": done_pct + 10 >= expected_pct,
    }

    # Per member
    capacity = {m.name: m.capacity_points for m in TeamMember.objects(active="yes")}
    members = {}
    for i in items:
        m = members.setdefault(
            i["assignee"],
            {"name": i["assignee"], "done": 0, "in_progress": 0, "todo": 0,
             "points": 0, "points_done": 0, "capacity": capacity.get(i["assignee"])},
        )
        key = {"done": "done", "indeterminate": "in_progress"}.get(i["category"], "todo")
        m[key] += 1
        m["points"] += i["points"]
        if i["category"] == "done":
            m["points_done"] += i["points"]
    member_list = sorted(members.values(), key=lambda m: m["name"])

    # Risks
    risks = []
    for i in items:
        if i["category"] == "indeterminate" and i["idle_days"] >= stale_days:
            risks.append({"type": "stale", "key": i["key"],
                          "text": f"{i['key']} '{i['title']}' is In Progress but nobody touched it for {i['idle_days']:.0f} days ({i['assignee']})."})
        if i["category"] == "new" and i["priority_num"] == 1 and expected_pct >= 50:
            risks.append({"type": "not_started", "key": i["key"],
                          "text": f"Must Have {i['key']} '{i['title']}' has not started and half the sprint is gone ({i['assignee']})."})
    for m in member_list:
        if m["capacity"] and m["points"] > m["capacity"]:
            risks.append({"type": "overload", "key": None,
                          "text": f"{m['name']} has more work than capacity ({m['points']} of {m['capacity']} points). Move a story to someone with room."})

    blockers = JiraComment.objects(prd_id=str(prd.id), intent="blocker", status__ne="ignored")
    for c in blockers:
        risks.append({"type": "blocker", "key": c.issue_key,
                      "text": f"Blocker on {c.issue_key} by {c.author_name}: {c.text[:150]}"})

    # Comments the developer has not answered yet (from the developer email notifier)
    questions = [
        {"key": n.issue_key, "author": n.comment_author, "text": n.comment_text[:200], "status": n.status}
        for n in NotifyEvent.objects(project_key=prd.jira_project_key, kind="comment", status="open")
    ]

    return {
        "product": _product_title(prd),
        "project_key": prd.jira_project_key,
        "board_link": board_link(prd),
        "sprint": {
            "id": sprint["id"],
            "name": sprint.get("name", ""),
            "goal": sprint.get("goal", ""),
            "start": sprint.get("startDate", ""),
            "end": sprint.get("endDate", ""),
        },
        "stats": stats,
        "members": member_list,
        "risks": risks,
        "open_questions": questions,
        "items": items,
    }


# ---------------------------------------------------------------------------
# 2. Groq summary (+ rule-based fallback)
# ---------------------------------------------------------------------------

def _rule_based(data):
    s = data["stats"]
    status = "on track" if s["on_track"] else "behind plan"
    days_gone = max(s["days_total"] - round(s["days_left"]), 0)
    if s["done"] == 0:
        summary = f"Nothing is finished yet and {days_gone} of {s['days_total']} days are gone, so the sprint is {status}."
    else:
        summary = f"{s['done']} of {s['total']} stories are finished with {s['days_left']:.0f} days left, so the sprint is {status}."
    open_items = [i for i in data["items"] if i["category"] != "done"]
    open_items.sort(key=lambda i: (i["priority_num"], 0 if i["category"] == "indeterminate" else 1, -i["idle_days"]))
    waiting = {}
    for i in data["items"]:
        for dep in i.get("depends_on", []):
            waiting[dep] = waiting.get(dep, 0) + 1

    def reason(i):
        parts = [i["priority"]]
        if waiting.get(i["key"]):
            parts.append(f"{waiting[i['key']]} other stories wait for it")
        parts.append("already started, finish it" if i["category"] == "indeterminate" else "nobody has started it yet")
        return ", ".join(parts)

    open_items.sort(key=lambda i: (i["priority_num"], -waiting.get(i["key"], 0),
                                   0 if i["category"] == "indeterminate" else 1))
    focus = [
        {"key": i["key"], "title": i["title"], "assignee": i["assignee"], "reason": reason(i)}
        for i in open_items[:3]
    ]
    advice = "Start the stories below today and fix the points under 'Needs attention'." if data["risks"] else "Keep moving Must Have stories to Done."
    return {"summary": summary, "focus": focus, "advice": advice}


def _llm_summary(data):
    from genai.chains import get_llm

    client, model_name = get_llm()
    compact = {
        "product": data["product"],
        "sprint": data["sprint"],
        "stats": data["stats"],
        "members": data["members"],
        "risks": [r["text"] for r in data["risks"]][:10],
        "open_questions": len(data["open_questions"]),
        "open_items": [
            {k: i[k] for k in ("key", "title", "status", "assignee", "priority", "points", "idle_days", "depends_on")}
            for i in data["items"] if i["category"] != "done"
        ][:30],
    }
    prompt = (
        "You are the AI product manager. Write today's sprint update for the team.\n\n"
        f"DATA:\n{json.dumps(compact, indent=1)}\n\n"
        "Return ONLY JSON:\n"
        '{"summary": "max 2 short sentences in plain words: how the sprint is going and the one thing to fix",\n'
        ' "focus": [{"key": "...", "reason": "max 12 words"}],\n'
        ' "advice": "one short sentence, a concrete action"}\n'
        "Rules:\n"
        "- focus = 2-3 open stories that matter most today (Must Have first, stories other stories wait for, blockers).\n"
        "- Use only keys from open_items.\n"
        "- focus reason = why it matters, in words a student understands, e.g. "
        "'Must Have, and 2 other stories wait for it' or 'Must Have, nobody has started it yet'. "
        "Never write raw numbers like 'idle 5.9 days', never write 'depends on US-7', no percentages in reasons.\n"
        "- summary: no repeated numbers lists; say e.g. 'Nothing is finished yet and 6 of 14 days are gone, so the sprint is behind.'\n"
        "- Refer to people by name only, never he/she. Simple English, no markdown, no jargon."
    )
    last_error = None
    json_mode = True
    for attempt in range(3):
        try:
            extra = {"response_format": {"type": "json_object"}} if json_mode else {}
            response = client.chat.completions.create(
                model=model_name, messages=[{"role": "user", "content": prompt}], temperature=0.3, **extra
            )
            content = (response.choices[0].message.content or "").strip()
            content = re.sub(r"^```(?:json)?|```$", "", content).strip()
            result = json.loads(content)
            by_key = {i["key"]: i for i in data["items"]}
            focus = [
                {"key": f["key"], "title": by_key[f["key"]]["title"],
                 "assignee": by_key[f["key"]]["assignee"], "reason": str(f.get("reason", ""))[:150]}
                for f in result.get("focus", []) if f.get("key") in by_key
            ][:3]
            if not result.get("summary"):
                raise ValueError("empty summary")
            return {"summary": str(result["summary"])[:800], "focus": focus,
                    "advice": str(result.get("advice", ""))[:400]}
        except Exception as exc:
            last_error = exc
            msg = str(exc)
            if "413" in msg or "429" in msg or "tokens per minute" in msg:
                print("[report] Groq rate limit hit, waiting 65 seconds...")
                time.sleep(65)
            else:
                json_mode = False
                time.sleep(5)
    raise last_error


def build_report(prd, use_llm=True, trigger="manual"):
    data = collect_sprint_data(prd)
    method = "rules"
    ai = None
    if use_llm:
        try:
            ai = _llm_summary(data)
            method = "llm"
        except Exception as exc:
            print("[report] Groq summary failed, using rules:", str(exc)[:200])
    if ai is None:
        ai = _rule_based(data)
    if not ai["focus"]:
        ai["focus"] = _rule_based(data)["focus"]
    data.update(ai)
    data["generated_at"] = datetime.now().strftime("%d %b %Y, %I:%M %p")
    data["method"] = method

    report = SprintReport(
        prd_id=str(prd.id), sprint_id=data["sprint"]["id"], sprint_name=data["sprint"]["name"],
        data=data, method=method, trigger=trigger,
    ).save()
    return report


# ---------------------------------------------------------------------------
# 3. Email
# ---------------------------------------------------------------------------

def email_settings():
    # Read .env again so the values are never stale (VS Code terminals can keep old ones)
    load_dotenv(ENV_FILE, override=True)
    team = [m.email for m in TeamMember.objects(active="yes") if m.email]
    extra = [e.strip() for e in os.getenv("REPORT_EXTRA_EMAILS", "").split(",") if e.strip()]
    return {
        "configured": bool(os.getenv("SMTP_USER") and os.getenv("SMTP_PASSWORD")),
        "from": os.getenv("EMAIL_FROM") or os.getenv("SMTP_USER", ""),
        "default_recipients": sorted(set(team + extra)),
        "daily_time": os.getenv("SPRINT_REPORT_DAILY_TIME", "").strip(),
    }


def report_html(data):
    """Simple email: status at a glance -> what to do today -> what needs attention -> team (small)."""
    e = html.escape
    s = data["stats"]
    sprint = data["sprint"]
    on_track = s["on_track"]
    badge_bg, badge_fg = ("#dafbe1", "#1a7f37") if on_track else ("#ffebe9", "#cf222e")
    badge = "🟢 On track" if on_track else "🔴 Behind plan"
    days_gone = max(s["days_total"] - round(s["days_left"]), 0)

    # Progress bar: green = done, grey line = where we should be today
    done_w = max(min(s["done_pct"], 100), 0)
    expected_w = max(min(s["expected_pct"], 100), 0)
    bar = f"""
<table width="100%" cellpadding="0" cellspacing="0" style="margin:6px 0 2px 0"><tr>
<td style="background:#eaeef2;border-radius:6px;height:14px;position:relative">
<div style="width:{done_w}%;background:#2da44e;height:14px;border-radius:6px"></div></td></tr></table>
<div style="font-size:12px;color:#57606a">{s['done_pct']}% done · should be about {expected_w}% by today</div>"""

    # What to do today, grouped by person
    by_person = {}
    for f in data.get("focus", []):
        by_person.setdefault(f["assignee"], []).append(f)
    todo_rows = "".join(
        f"""<tr><td style="padding:8px 0;border-bottom:1px solid #eaeef2;vertical-align:top;width:130px"><b>{e(person)}</b></td>
<td style="padding:8px 0;border-bottom:1px solid #eaeef2">""" +
        "".join(
            f"""<div style="margin-bottom:6px"><b>{e(f['key'])}</b> {e(f['title'])}<br><span style="color:#57606a;font-size:13px">{e(f['reason'])}</span></div>"""
            for f in items
        ) + "</td></tr>"
        for person, items in by_person.items()
    )

    # Needs attention: risks + unanswered questions, one line each
    attention = [e(r["text"]) for r in data.get("risks", [])]
    for q in data.get("open_questions", []):
        text = q["text"] if len(q["text"]) <= 110 else q["text"][:107] + "..."
        attention.append(
            f"{e(q['author'])} asked on <b>{e(q['key'])}</b>: “{e(text)}” · not answered yet"
        )
    attention_html = (
        "<ul style='margin:6px 0;padding-left:20px'>"
        + "".join(f"<li style='margin:4px 0'>{a}</li>" for a in attention)
        + "</ul>"
        if attention
        else "<p style='margin:6px 0'>Nothing right now 🎉</p>"
    )

    # Team: one short line each
    team_lines = []
    for m in data.get("members", []):
        stories = m["done"] + m["in_progress"] + m["todo"]
        load = f"{m['points']}/{m['capacity']} pts" if m.get("capacity") else f"{m['points']} pts"
        warn = " ⚠️ overloaded" if m.get("capacity") and m["points"] > m["capacity"] else ""
        team_lines.append(
            f"<b>{e(m['name'])}</b>: {m['done']} of {stories} done"
            + (f", {m['in_progress']} in progress" if m["in_progress"] else "")
            + f" · {load}{warn}"
        )
    team_html = "<br>".join(team_lines)

    button = (
        f"""<p style="margin:22px 0 8px 0"><a href="{e(data['board_link'])}" style="background:#0969da;color:#ffffff;
text-decoration:none;padding:10px 18px;border-radius:6px;font-weight:bold">Open board in Jira</a></p>"""
        if data.get("board_link") else ""
    )

    summary = e(data.get("summary", ""))
    if data.get("advice"):
        summary += f"<br><b>Next step:</b> {e(data['advice'])}"

    h3 = "font-size:16px;margin:24px 0 4px 0"
    return f"""<div style="font-family:Arial,Helvetica,sans-serif;max-width:600px;color:#1f2328;font-size:14px;line-height:1.45">
<div style="font-size:13px;color:#57606a">{e(data['product'])} · {e(data.get('generated_at', ''))}</div>
<h2 style="margin:4px 0 10px 0;font-size:20px">{e(sprint['name'])}
<span style="background:{badge_bg};color:{badge_fg};font-size:13px;padding:3px 10px;border-radius:12px;margin-left:6px;vertical-align:middle">{badge}</span></h2>
<div style="font-size:15px"><b>{s['done']} of {s['total']} stories done</b> · {s['in_progress']} in progress ·
<b>{s['days_left']:.0f} days left</b> (day {days_gone} of {s['days_total']})</div>
{bar}
<p style="background:#f6f8fa;border-left:4px solid {badge_fg};padding:10px 12px;margin:16px 0 0 0">{summary}</p>

<h3 style="{h3}">✅ What to do today</h3>
<table width="100%" cellpadding="0" cellspacing="0">{todo_rows}</table>

<h3 style="{h3}">⚠️ Needs attention</h3>
{attention_html}

<h3 style="{h3}">👥 Team</h3>
<div>{team_html}</div>
{button}
<p style="color:#8c959f;font-size:12px;margin-top:24px">Sent by ProductPilot AI agent · daily sprint update</p></div>"""


def send_report_email(report, recipients=None):
    settings = email_settings()
    if not settings["configured"]:
        raise ValueError("Email is not set up. Add SMTP_USER and SMTP_PASSWORD (Gmail App Password) to .env")
    recipients = [r.strip() for r in (recipients or settings["default_recipients"]) if r and r.strip()]
    if not recipients:
        raise ValueError("No recipients. Add emails on the Team page or REPORT_EXTRA_EMAILS in .env")

    data = report.data
    message = MIMEMultipart("alternative")
    message["Subject"] = (
        f"[{data.get('project_key') or 'Sprint'}] {data['sprint']['name']}: "
        f"{'On track' if data['stats']['on_track'] else 'Behind plan'} · "
        f"{data['stats']['done']}/{data['stats']['total']} stories done · {data['stats']['days_left']:.0f} days left"
    )
    message["From"] = settings["from"]
    message["To"] = ", ".join(recipients)
    message.attach(MIMEText(data.get("summary", ""), "plain", "utf-8"))
    message.attach(MIMEText(report_html(data), "html", "utf-8"))

    host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    port = _env_int("SMTP_PORT", 465)
    user = os.getenv("SMTP_USER", "").strip()
    password = os.getenv("SMTP_PASSWORD", "").replace(" ", "").strip()
    step = "connect"
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30) as server:
                step = "login"
                server.login(user, password)
                step = "send"
                server.sendmail(user, recipients, message.as_string())
        else:
            with smtplib.SMTP(host, port, timeout=30) as server:
                server.starttls(context=ssl.create_default_context())
                step = "login"
                server.login(user, password)
                step = "send"
                server.sendmail(user, recipients, message.as_string())
        report.emailed_to = recipients
        report.email_status = "sent"
        report.email_error = None
    except Exception as exc:
        report.email_status = "failed"
        report.email_error = f"[{step}, user {user}] {exc}"[:400]
    report.save()
    return report


# ---------------------------------------------------------------------------
# 4. Daily schedule (optional)
# ---------------------------------------------------------------------------

_daily_started = False


def _daily_job():
    for prd in PRD.objects(jira_board_id__ne=None):
        try:
            report = build_report(prd, trigger="daily")
            send_report_email(report)
            print(f"[report] daily report {prd.jira_project_key}: {report.email_status}")
        except ValueError as exc:
            # e.g. no active sprint: skip quietly
            print(f"[report] skip {prd.jira_project_key}: {exc}")
        except Exception as exc:
            print(f"[report] daily report failed for {prd.jira_project_key}: {str(exc)[:200]}")


def start_daily_scheduler():
    """SPRINT_REPORT_DAILY_TIME=HH:MM (PC local time) sends every day; empty = off."""
    global _daily_started
    daily = os.getenv("SPRINT_REPORT_DAILY_TIME", "").strip()
    if not daily or _daily_started:
        return False
    if not re.fullmatch(r"\d{1,2}:\d{2}", daily):
        print(f"[report] SPRINT_REPORT_DAILY_TIME '{daily}' is not HH:MM, daily report off")
        return False
    _daily_started = True

    def loop():
        last_day = None
        while True:
            now = datetime.now()
            if now.strftime("%H:%M") == daily.zfill(5) and last_day != now.date():
                last_day = now.date()
                _daily_job()
            time.sleep(30)

    threading.Thread(target=loop, daemon=True, name="sprint-report").start()
    print(f"[report] daily sprint report scheduled at {daily}")
    return True
