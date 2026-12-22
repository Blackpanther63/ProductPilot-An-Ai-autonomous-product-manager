"""
AI comment agent endpoints.

  POST /prds/{prd_id}/comments/scan         read new Jira comments, make AI replies
  GET  /prds/{prd_id}/comments?status=      list comments seen by the agent
  POST /comments/{record_id}/post           post the (edited) reply to Jira
  POST /comments/{record_id}/ignore         mark as no reply needed
  POST /comments/{record_id}/regenerate     ask Groq again for a new draft
  GET  /agent/settings                      current agent settings from .env
"""

from typing import Optional

from fastapi import APIRouter, HTTPException
from mongoengine.errors import ValidationError
from pydantic import BaseModel

from app.db.models import PRD, JiraComment, utc_now
from app.services import comment_agent_service as agent

router = APIRouter(tags=["AI Comment Agent"])


class PostReplyRequest(BaseModel):
    reply_text: Optional[str] = None


def _record_json(r):
    return {
        "id": str(r.id),
        "comment_id": r.comment_id,
        "issue_key": r.issue_key,
        "issue_summary": r.issue_summary,
        "story_id": r.story_id,
        "author_name": r.author_name,
        "text": r.text,
        "jira_created": r.jira_created,
        "intent": r.intent,
        "needs_reply": bool(r.needs_reply),
        "reply_text": r.reply_text,
        "status": r.status,
        "reply_comment_id": r.reply_comment_id,
        "error": r.error,
    }


def _get_prd(prd_id):
    try:
        prd = PRD.objects(id=prd_id).first()
    except ValidationError:
        raise HTTPException(status_code=400, detail="Invalid PRD ID")
    if not prd:
        raise HTTPException(status_code=404, detail="PRD not found")
    return prd


def _get_record(record_id):
    try:
        record = JiraComment.objects(id=record_id).first()
    except ValidationError:
        raise HTTPException(status_code=400, detail="Invalid comment ID")
    if not record:
        raise HTTPException(status_code=404, detail="Comment not found")
    return record


@router.get("/agent/settings")
def agent_settings():
    return {
        "auto_post": agent.auto_post_enabled(),
        "interval_min": agent._env_int("COMMENT_AGENT_INTERVAL_MIN", 0),
        "days": agent._env_int("COMMENT_AGENT_DAYS", 7),
        "max_per_scan": agent._env_int("COMMENT_AGENT_MAX_PER_SCAN", 10),
    }


@router.post("/prds/{prd_id}/comments/scan")
def scan_comments(prd_id: str):
    prd = _get_prd(prd_id)
    try:
        return agent.scan_prd_comments(prd)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Comment scan failed: {str(exc)[:300]}")


@router.get("/prds/{prd_id}/comments")
def list_comments(prd_id: str, status: Optional[str] = None):
    _get_prd(prd_id)
    query = JiraComment.objects(prd_id=prd_id)
    if status:
        query = query.filter(status=status)
    records = query.order_by("-created_at")[:100]
    return {"prd_id": prd_id, "count": len(records), "comments": [_record_json(r) for r in records]}


@router.post("/comments/{record_id}/post")
def post_comment_reply(record_id: str, body: PostReplyRequest):
    record = _get_record(record_id)
    if record.status == "posted":
        raise HTTPException(status_code=409, detail="Reply already posted")
    try:
        record = agent.post_reply(record, body.reply_text)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    if record.status != "posted":
        raise HTTPException(status_code=502, detail=record.error or "Posting failed")
    return _record_json(record)


@router.post("/comments/{record_id}/ignore")
def ignore_comment(record_id: str):
    record = _get_record(record_id)
    if record.status == "posted":
        raise HTTPException(status_code=409, detail="Reply already posted")
    record.status = "ignored"
    record.updated_at = utc_now()
    record.save()
    return _record_json(record)


@router.post("/comments/{record_id}/regenerate")
def regenerate_reply(record_id: str):
    """Deletes the saved record so the next scan reads this comment again."""
    record = _get_record(record_id)
    if record.status == "posted":
        raise HTTPException(status_code=409, detail="Reply already posted")
    prd = _get_prd(record.prd_id)
    record.delete()
    try:
        agent.scan_prd_comments(prd)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Regenerate failed: {str(exc)[:300]}")
    new = JiraComment.objects(comment_id=record.comment_id).first()
    if not new:
        raise HTTPException(status_code=404, detail="Comment no longer found in Jira")
    return _record_json(new)
