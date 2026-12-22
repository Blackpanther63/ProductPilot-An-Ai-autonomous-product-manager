"""
Developer email notifications: status + manual check (everything also runs by itself in the background).

  GET  /notify/status          settings, last check result
  POST /notify/run             run one check now (new issues, comments, reminders, email replies)
  GET  /notify/events          emails sent to developers (?status=open|answered|closed&issue_key=CERA-5)
"""

from typing import Optional

from fastapi import APIRouter

from app.db.models import NotifyEvent, NotifyState
from app.services import notification_service as notify

router = APIRouter(tags=["Developer Email Notifications"])


def _event_json(ev):
    return {
        "id": str(ev.id),
        "kind": ev.kind,
        "token": ev.token,
        "issue_key": ev.issue_key,
        "issue_summary": ev.issue_summary,
        "developer": ev.developer_name,
        "developer_email": ev.developer_email,
        "comment_author": ev.comment_author,
        "comment_text": ev.comment_text,
        "status": ev.status,
        "answered_how": ev.answered_how,
        "reply_text": ev.reply_text,
        "summary_email": bool(ev.digest),
        "sent_at": ev.sent_at.isoformat() if ev.sent_at else None,
        "reminders_sent": ev.reminders_sent,
    }


@router.get("/notify/status")
def notify_status():
    cfg = notify.settings()
    return {
        "enabled": cfg["enabled"],
        "interval_min": cfg["interval_min"],
        "reminder_hours": cfg["reminder_hours"],
        "max_reminders": cfg["max_reminders"],
        "digest_min": cfg["digest_min"],
        "skip_own_comments": cfg["skip_own_comments"],
        "read_replies": cfg["read_replies"],
        "email_configured": bool(cfg["smtp_user"] and cfg["smtp_password"]),
        "sender": cfg["smtp_user"],
        "watching_projects": [
            {"project_key": s.project_key, "since": s.started_at.isoformat() if s.started_at else None,
             "last_check": s.last_run_at.isoformat() if s.last_run_at else None, "last_error": s.last_error}
            for s in NotifyState.objects()
        ],
        "open_events": NotifyEvent.objects(status="open").count(),
        "last_run": notify.last_run,
    }


@router.post("/notify/run")
def notify_run():
    return notify.run_once()


@router.get("/notify/events")
def notify_events(status: Optional[str] = None, issue_key: Optional[str] = None):
    query = NotifyEvent.objects()
    if status:
        query = query.filter(status=status)
    if issue_key:
        query = query.filter(issue_key=issue_key)
    events = query.order_by("-created_at")[:100]
    return {"count": len(events), "events": [_event_json(ev) for ev in events]}
