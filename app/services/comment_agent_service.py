"""
AI comment agent: reads new comments on a PRD's Jira issues and writes replies with Groq.

Flow for each new comment (not written by the agent itself):
  1. Context  - story (title, description, Definition of Done, assignee, dependencies),
                its FR from the PRD, approved tech stack, earlier comments on the issue.
  2. Groq     - decides intent (question / blocker / update / thanks / other),
                whether a reply is needed, and writes a short helpful reply.
  3. Result   - saved in MongoDB (jira_comments). If COMMENT_AGENT_AUTO_POST=true the reply is
                posted to Jira at once; otherwise it waits as a "draft" for approval in the app.

.env options (all optional):
  COMMENT_AGENT_AUTO_POST=false     true = post replies to Jira without approval
  COMMENT_AGENT_INTERVAL_MIN=0      >0 = scan all PRDs automatically every N minutes
  COMMENT_AGENT_DAYS=7              only look at issues updated in the last N days
  COMMENT_AGENT_MAX_PER_SCAN=10     max new comments handled per scan (Groq free tier)
"""

import json
import os
import re
import threading
import time

from app.db.models import PRD, JiraComment, ProblemStatement, Story, TechStack, utc_now
from app.services.jira_service import (
    BOT_MARKER,
    add_issue_comment,
    find_recently_commented_issues,
    get_issue_comments,
)


def _env_int(name, default):
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def auto_post_enabled():
    return os.getenv("COMMENT_AGENT_AUTO_POST", "false").lower() == "true"


# ---------------------------------------------------------------------------
# Context for the LLM
# ---------------------------------------------------------------------------

def _prd_context(prd):
    try:
        problem = ProblemStatement.objects(id=prd.problem_id).first()
    except Exception:
        problem = None
    content = prd.content or {}
    stack = TechStack.objects(prd_id=str(prd.id)).first()
    components = (stack.genai_output or {}).get("components", []) if stack else []
    tech = ", ".join(
        f"{c.get('component_name')}: {c.get('recommended_technology')}"
        for c in components
        if c.get("status") == "Approved"
    )
    return {
        "product": problem.title if problem else "",
        "overview": str(content.get("overview", ""))[:600],
        "tech_stack": tech[:600],
        "frs": {fr.get("id"): fr for fr in content.get("functional_requirements", [])},
    }


def _issue_context(prd, prd_ctx, issue_key, issue_summary):
    story = Story.objects(prd_id=str(prd.id), jira_issue_key=issue_key).first()
    if story:
        frs = [
            f"{fid}: {prd_ctx['frs'][fid].get('title')} - {str(prd_ctx['frs'][fid].get('description', ''))[:250]}"
            for fid in (story.covers or [])
            if fid in prd_ctx["frs"]
        ]
        deps = []
        for dep_id in story.depends_on or []:
            dep = Story.objects(prd_id=str(prd.id), genai_output__id=dep_id).first()
            deps.append(f"{dep.jira_issue_key or dep_id} {dep.title}" if dep else dep_id)
        return story, {
            "type": "Story",
            "key": issue_key,
            "title": story.title,
            "description": (story.description or "")[:600],
            "definition_of_done": (story.definition_of_done or "")[:600],
            "acceptance_criteria": ((story.genai_output or {}).get("acceptance_criteria") or [])[:6],
            "requirements": frs,
            "depends_on": deps,
            "assignee": story.assignee_name or "unassigned",
            "priority": {1: "Must Have", 2: "Should Have", 3: "Could Have"}.get(story.priority, ""),
        }

    # Epic or an issue made by hand in Jira
    epic = next(
        (
            {"fr_id": fid, **info}
            for fid, info in (prd.jira_epics or {}).items()
            if info.get("jira_key") == issue_key
        ),
        None,
    )
    if epic:
        fr = prd_ctx["frs"].get(epic["fr_id"], {})
        return None, {
            "type": "Epic",
            "key": issue_key,
            "title": epic.get("title"),
            "description": str(fr.get("description", ""))[:600],
        }
    return None, {"type": "Issue", "key": issue_key, "title": issue_summary}


# ---------------------------------------------------------------------------
# Groq call
# ---------------------------------------------------------------------------

def _ask_llm(prd_ctx, issue_ctx, history, comment):
    from genai.chains import get_llm

    client, model_name = get_llm()

    prompt = (
        "You are ProductPilot, the AI product manager of a software team. "
        "A team member wrote a comment on a Jira issue. Decide if it needs a reply, and write one.\n\n"
        f"PRODUCT: {prd_ctx['product']}\n"
        f"OVERVIEW: {prd_ctx['overview']}\n"
        f"APPROVED TECH STACK: {prd_ctx['tech_stack'] or 'unknown'}\n\n"
        f"ISSUE:\n{json.dumps(issue_ctx, indent=1)}\n\n"
        f"EARLIER COMMENTS (oldest first):\n{history or '(none)'}\n\n"
        f"NEW COMMENT by {comment['author_name']}:\n\"\"\"{comment['text'][:1500]}\"\"\"\n\n"
        "Rules:\n"
        "- intent: question | blocker | update | thanks | other.\n"
        "- needs_reply = true for questions, blockers, unclear requirements or requests. "
        "false for simple status updates, thanks, or comments that need nothing.\n"
        "- Answer ONLY from the issue, PRD and tech stack above. If the answer is not there, "
        "say so honestly and suggest who should decide (product owner / assignee) - never invent requirements.\n"
        "- For a blocker: suggest a concrete next step (e.g. check dependency story, split the story, ask the assignee).\n"
        "- ALWAYS write the reply in simple professional English, even if the comment, the thread history or "
        "earlier replies are in Hindi, Hinglish or another language. "
        "Friendly, max 80 words, plain text, no markdown headings.\n\n"
        'Return ONLY JSON: {"intent": "...", "needs_reply": true, "reply": "..."}'
    )

    last_error = None
    json_mode = True
    for attempt in range(3):
        try:
            extra = {"response_format": {"type": "json_object"}} if json_mode else {}
            response = client.chat.completions.create(
                model=model_name,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                **extra,
            )
            content = (response.choices[0].message.content or "").strip()
            content = re.sub(r"^```(?:json)?|```$", "", content).strip()
            data = json.loads(content)
            needs = data.get("needs_reply")
            if isinstance(needs, str):
                needs = needs.lower() == "true"
            reply = str(data.get("reply") or "").strip()
            return {
                "intent": str(data.get("intent") or "other").lower()[:20],
                "needs_reply": bool(needs) and bool(reply),
                "reply": reply[:2000],
            }
        except Exception as exc:
            last_error = exc
            msg = str(exc)
            if "413" in msg or "429" in msg or "tokens per minute" in msg:
                print("[comments] Groq rate limit hit, waiting 65 seconds...")
                time.sleep(65)
            else:
                json_mode = False
                time.sleep(5)
    raise last_error


# ---------------------------------------------------------------------------
# Scan + post
# ---------------------------------------------------------------------------

def _is_own_comment(text):
    return text.strip().startswith(BOT_MARKER)


def scan_prd_comments(prd, max_new=None):
    """Finds new comments on this PRD's Jira issues and makes AI replies."""
    if not prd.jira_project_key:
        raise ValueError("This PRD has no Jira project yet")

    max_new = max_new or _env_int("COMMENT_AGENT_MAX_PER_SCAN", 10)
    days = _env_int("COMMENT_AGENT_DAYS", 7)
    label = prd.jira_label or f"prd-{prd.id}"

    issues = find_recently_commented_issues(prd.jira_project_key, days=days)

    # Shared project (old mode): only this PRD's issues
    if prd.jira_project_key == os.getenv("JIRA_PROJECT_KEY", ""):
        own_keys = {s.jira_issue_key for s in Story.objects(prd_id=str(prd.id)) if s.jira_issue_key}
        own_keys |= {e.get("jira_key") for e in (prd.jira_epics or {}).values()}
        issues = [i for i in issues if i["key"] in own_keys]

    prd_ctx = None
    handled, skipped_old = [], 0

    for issue in issues:
        if len(handled) >= max_new:
            break
        comments = get_issue_comments(issue["key"])
        if not comments:
            continue

        for index, comment in enumerate(comments):
            if len(handled) >= max_new:
                break
            if not comment["text"] or _is_own_comment(comment["text"]):
                continue
            if JiraComment.objects(comment_id=comment["id"]).first():
                skipped_old += 1
                continue

            # Already answered by the agent later in the thread (e.g. reply posted by hand)
            later = comments[index + 1:]
            if any(_is_own_comment(c["text"]) for c in later):
                JiraComment(
                    comment_id=comment["id"], issue_key=issue["key"], issue_summary=issue["summary"],
                    prd_id=str(prd.id), author_name=comment["author_name"],
                    author_account_id=comment["author_account_id"], text=comment["text"],
                    jira_created=comment["created"], status="ignored", intent="answered",
                ).save()
                continue

            if prd_ctx is None:
                prd_ctx = _prd_context(prd)
            story, issue_ctx = _issue_context(prd, prd_ctx, issue["key"], issue["summary"])
            history = "\n".join(
                f"- {c['author_name']}: {c['text'][:300]}" for c in comments[max(0, index - 5):index]
            )

            record = JiraComment(
                comment_id=comment["id"],
                issue_key=issue["key"],
                issue_summary=issue["summary"],
                prd_id=str(prd.id),
                story_id=str(story.id) if story else None,
                author_name=comment["author_name"],
                author_account_id=comment["author_account_id"],
                text=comment["text"][:5000],
                jira_created=comment["created"],
            )

            try:
                result = _ask_llm(prd_ctx, issue_ctx, history, comment)
                record.intent = result["intent"]
                record.needs_reply = 1 if result["needs_reply"] else 0
                record.reply_text = result["reply"]
                record.status = "draft" if result["needs_reply"] else "ignored"
            except Exception as exc:
                record.status = "failed"
                record.error = f"AI failed: {str(exc)[:400]}"

            record.save()

            if record.status == "draft" and auto_post_enabled():
                post_reply(record)

            handled.append(record)

    return {
        "prd_id": str(prd.id),
        "project_key": prd.jira_project_key,
        "issues_checked": len(issues),
        "new_comments": len(handled),
        "drafts": sum(1 for r in handled if r.status == "draft"),
        "posted": sum(1 for r in handled if r.status == "posted"),
        "no_reply_needed": sum(1 for r in handled if r.status == "ignored"),
        "failed": sum(1 for r in handled if r.status == "failed"),
        "already_seen": skipped_old,
        "auto_post": auto_post_enabled(),
    }


def post_reply(record, reply_text=None):
    """Posts the (optionally edited) reply to Jira as a comment."""
    text = (reply_text if reply_text is not None else record.reply_text or "").strip()
    if not text:
        raise ValueError("Reply text is empty")
    record.reply_text = text

    body = f"{BOT_MARKER} (reply to {record.author_name or 'comment'}):\n{text}"

    try:
        created = add_issue_comment(record.issue_key, body)
        record.reply_comment_id = str(created.get("id", ""))
        record.status = "posted"
        record.error = None
    except Exception as exc:
        record.status = "failed"
        record.error = f"Jira post failed: {str(exc)[:400]}"
    record.updated_at = utc_now()
    record.save()
    return record


# ---------------------------------------------------------------------------
# Background scanner (optional)
# ---------------------------------------------------------------------------

_scanner_started = False


def _scan_all_once():
    for prd in PRD.objects(jira_project_key__ne=None):
        if not prd.jira_project_key:
            continue
        try:
            result = scan_prd_comments(prd)
            if result["new_comments"]:
                print(f"[comments] {prd.jira_project_key}: {result}")
        except Exception as exc:
            print(f"[comments] scan failed for {prd.jira_project_key}: {str(exc)[:200]}")


def start_background_scanner():
    """Starts a daemon thread that scans every COMMENT_AGENT_INTERVAL_MIN minutes (0 = off)."""
    global _scanner_started
    minutes = _env_int("COMMENT_AGENT_INTERVAL_MIN", 0)
    if minutes <= 0 or _scanner_started:
        return False
    _scanner_started = True

    def loop():
        while True:
            time.sleep(minutes * 60)
            _scan_all_once()

    threading.Thread(target=loop, daemon=True, name="comment-agent").start()
    print(f"[comments] background comment agent started: every {minutes} min")
    return True
