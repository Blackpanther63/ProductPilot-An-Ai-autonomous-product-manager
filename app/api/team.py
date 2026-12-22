"""
Team members + AI story assignment endpoints.

  GET    /team                       list members
  POST   /team                       add member (Jira account found by email automatically)
  PUT    /team/{member_id}           edit member
  DELETE /team/{member_id}           remove member
  GET    /jira/users?query=...       search Jira users (to link a member)
  POST   /prds/{prd_id}/assign       AI auto-assign stories (dry_run=true = preview only)
  POST   /prds/{prd_id}/assign/apply save a (possibly edited) preview plan + assign in Jira
"""

from typing import List, Optional

from fastapi import APIRouter, HTTPException
from mongoengine.errors import ValidationError
from pydantic import BaseModel, Field

from app.db.models import PRD, Story, TeamMember, utc_now
from app.services.assignment_service import apply_assignment_plan, auto_assign_stories
from app.services.jira_service import search_jira_users

router = APIRouter(tags=["Team & Assignment"])


class TeamMemberIn(BaseModel):
    name: str
    email: str = ""
    role: str = ""
    skills: List[str] = Field(default_factory=list)
    capacity_points: int = 20
    jira_account_id: Optional[str] = None
    active: bool = True


class AssignRequest(BaseModel):
    dry_run: bool = True
    only_unassigned: bool = True
    use_llm: bool = True


class PlanRow(BaseModel):
    story_id: str
    member_id: str
    reason: str = ""
    story_points: Optional[int] = None


class ApplyRequest(BaseModel):
    plan: List[PlanRow]
    method: str = "manual"


def _member_json(member):
    return {
        "id": str(member.id),
        "name": member.name,
        "email": member.email,
        "role": member.role,
        "skills": member.skills,
        "capacity_points": member.capacity_points,
        "jira_account_id": member.jira_account_id,
        "jira_display_name": member.jira_display_name,
        "active": member.active == "yes",
    }


def _link_jira(member, given_account_id=None):
    """Sets jira_account_id: uses the given one, or searches Jira by email."""
    if given_account_id:
        member.jira_account_id = given_account_id
        return None
    if not member.email:
        return "No email given, Jira account not linked"
    try:
        users = search_jira_users(member.email)
    except Exception as exc:
        return f"Jira user search failed: {str(exc)[:200]}"
    exact = [u for u in users if (u.get("emailAddress") or "").lower() == member.email.lower()]
    match = exact[0] if exact else (users[0] if len(users) == 1 else None)
    if not match:
        return "No Jira user found for this email. Invite them to your Jira site first."
    member.jira_account_id = match["accountId"]
    member.jira_display_name = match["displayName"]
    return None


def _get_member(member_id):
    try:
        member = TeamMember.objects(id=member_id).first()
    except ValidationError:
        raise HTTPException(status_code=400, detail="Invalid member ID")
    if not member:
        raise HTTPException(status_code=404, detail="Team member not found")
    return member


def _get_prd(prd_id):
    try:
        prd = PRD.objects(id=prd_id).first()
    except ValidationError:
        raise HTTPException(status_code=400, detail="Invalid PRD ID")
    if not prd:
        raise HTTPException(status_code=404, detail="PRD not found")
    return prd


# ---------------------------------------------------------------------------
# Team CRUD
# ---------------------------------------------------------------------------

@router.get("/team")
def list_team():
    members = TeamMember.objects().order_by("name")
    return {"count": members.count(), "members": [_member_json(m) for m in members]}


@router.post("/team")
def add_member(body: TeamMemberIn):
    member = TeamMember(
        name=body.name.strip(),
        email=body.email.strip(),
        role=body.role.strip(),
        skills=[s.strip().lower() for s in body.skills if s.strip()],
        capacity_points=max(body.capacity_points, 1),
        active="yes" if body.active else "no",
    )
    if not member.name:
        raise HTTPException(status_code=400, detail="Name is required")
    warning = _link_jira(member, body.jira_account_id)
    member.save()
    return {"member": _member_json(member), "warning": warning}


@router.put("/team/{member_id}")
def update_member(member_id: str, body: TeamMemberIn):
    member = _get_member(member_id)
    email_changed = body.email.strip().lower() != (member.email or "").lower()
    member.name = body.name.strip() or member.name
    member.email = body.email.strip()
    member.role = body.role.strip()
    member.skills = [s.strip().lower() for s in body.skills if s.strip()]
    member.capacity_points = max(body.capacity_points, 1)
    member.active = "yes" if body.active else "no"
    warning = None
    if body.jira_account_id or email_changed or not member.jira_account_id:
        if email_changed and not body.jira_account_id:
            member.jira_account_id = None
            member.jira_display_name = None
        warning = _link_jira(member, body.jira_account_id)
    member.updated_at = utc_now()
    member.save()
    return {"member": _member_json(member), "warning": warning}


@router.delete("/team/{member_id}")
def delete_member(member_id: str):
    member = _get_member(member_id)
    member.delete()
    return {"deleted": member_id}


@router.get("/jira/users")
def jira_users(query: str):
    try:
        return {"users": search_jira_users(query)}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Jira user search failed: {str(exc)[:300]}")


# ---------------------------------------------------------------------------
# Assignment
# ---------------------------------------------------------------------------

@router.post("/prds/{prd_id}/assign")
def assign_stories(prd_id: str, body: AssignRequest):
    prd = _get_prd(prd_id)
    try:
        return auto_assign_stories(
            prd,
            dry_run=body.dry_run,
            only_unassigned=body.only_unassigned,
            use_llm=body.use_llm,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Assignment failed: {str(exc)[:300]}")


@router.post("/prds/{prd_id}/assign/apply")
def apply_plan(prd_id: str, body: ApplyRequest):
    prd = _get_prd(prd_id)
    if not body.plan:
        raise HTTPException(status_code=400, detail="Plan is empty")
    plan = [row.model_dump() for row in body.plan]
    return apply_assignment_plan(prd, plan, method=body.method)


@router.delete("/prds/{prd_id}/assign")
def clear_assignments(prd_id: str):
    """Clears assignees in MongoDB only (Jira assignees are not changed)."""
    _get_prd(prd_id)
    count = Story.objects(prd_id=prd_id).update(
        unset__assignee_member_id=True,
        unset__assignee_name=True,
        unset__assignment_reason=True,
        unset__jira_assign_status=True,
        unset__jira_assign_error=True,
    )
    return {"cleared": count}
