"""
AI assignment agent: assigns a PRD's stories to team members.

How it decides (two steps):
  1. Skill match  - Groq LLM reads every story + every team member's role/skills
                    and ranks the best 3 members for each story (with a short reason).
                    If the LLM fails (rate limit, bad JSON), a simple keyword matcher is used.
  2. Workload     - stories are handed out in priority order (Must Have first).
                    Each member has capacity_points per sprint; current open Jira issues
                    count as existing load. A story goes to the best-ranked member who
                    still has room, otherwise to the least-loaded ranked member.

Then (if not dry_run) the result is saved on each Story in MongoDB and the
Jira issue's assignee is set.
"""

import json
import os
import re
import time

from app.db.models import PRD, Story, TeamMember, utc_now
from app.services.jira_service import assign_jira_issue, count_open_issues

DEFAULT_POINTS = 3
POINTS_PER_OPEN_JIRA_ISSUE = 2  # rough load of each already-open Jira issue

# Generic role words that say nothing about skills (ignored by the keyword matcher)
GENERIC_WORDS = {"engineer", "developer", "dev", "lead", "senior", "junior", "intern", "specialist", "member"}

STOP_WORDS = GENERIC_WORDS | {
    "the", "a", "an", "and", "or", "to", "of", "for", "in", "on", "with", "as", "i",
    "want", "so", "that", "can", "be", "is", "user", "users", "story", "my", "it",
    "by", "from", "at", "this", "will", "should", "must", "all", "new",
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _words(text):
    return {w for w in re.findall(r"[a-z0-9+#.]+", (text or "").lower()) if w not in STOP_WORDS and len(w) > 1}


def _story_points(story):
    if story.story_points:
        return story.story_points
    points = (story.genai_output or {}).get("story_points")
    return points if isinstance(points, int) and points > 0 else DEFAULT_POINTS


def _story_text(story):
    genai = story.genai_output or {}
    parts = [
        story.title,
        story.description,
        " ".join(genai.get("related_stack_components", []) or []),
        " ".join(genai.get("acceptance_criteria", []) or [])[:400],
    ]
    return " ".join(p for p in parts if p)


def _member_text(member):
    return f"{member.role} {' '.join(member.skills or [])}"


# ---------------------------------------------------------------------------
# Step 1a: LLM ranking
# ---------------------------------------------------------------------------

def _llm_rank(stories, members):
    """Returns {story_id: {"ranked": [member_id, ...], "reason": str}} or raises."""
    from genai.chains import get_llm

    client, model_name = get_llm()

    member_lines = [
        {
            "member_id": str(m.id),
            "name": m.name,
            "role": m.role,
            "skills": m.skills,
        }
        for m in members
    ]
    story_lines = [
        {
            "story_id": str(s.id),
            "title": s.title,
            "description": (s.description or "")[:300],
            "tech": (s.genai_output or {}).get("related_stack_components", []),
        }
        for s in stories
    ]

    prompt = (
        "You are an engineering manager. Match each user story to the team members "
        "whose role and skills fit it best.\n\n"
        f"TEAM MEMBERS:\n{json.dumps(member_lines, indent=1)}\n\n"
        f"STORIES:\n{json.dumps(story_lines, indent=1)}\n\n"
        "Rules:\n"
        f"- Return exactly {len(story_lines)} items: one for EVERY story_id, none skipped.\n"
        "- First decide the MAIN kind of work in the story (frontend UI, backend API, database, "
        "devops/deployment, auth/security, email/notifications, AI/LLM, testing). "
        "A full-stack feature story goes to the person whose skills match its hardest part.\n"
        "- rank up to 3 member_ids, best first, based only on role and skills.\n"
        "- reason: max 15 words, about the FIRST ranked member only, "
        "e.g. 'Mainly React form UI, matches Mehul's frontend skills'.\n"
        "- Use only member_ids and story_ids from the lists above.\n\n"
        'Return ONLY JSON: {"assignments": [{"story_id": "...", "ranked": ["member_id", ...], "reason": "..."}]}'
    )

    last_error = None
    json_mode = True
    for attempt in range(3):
        try:
            extra = {"response_format": {"type": "json_object"}} if json_mode else {}
            response = client.chat.completions.create(
                model=model_name,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.1,
                **extra,
            )
            content = (response.choices[0].message.content or "").strip()
            # Remove ```json fences if the model added them
            content = re.sub(r"^```(?:json)?|```$", "", content).strip()
            data = json.loads(content)
            valid_members = {str(m.id) for m in members}
            result = {}
            for item in data.get("assignments", []):
                ranked = [mid for mid in item.get("ranked", []) if mid in valid_members]
                if ranked:
                    result[str(item.get("story_id"))] = {
                        "ranked": ranked,
                        "reason": str(item.get("reason", ""))[:200],
                    }
            if not result:
                raise ValueError("LLM returned no usable assignments")
            return result
        except Exception as exc:
            last_error = exc
            msg = str(exc)
            if "413" in msg or "429" in msg or "tokens per minute" in msg:
                print("[assign] Groq rate limit hit, waiting 65 seconds...")
                time.sleep(65)
            else:
                json_mode = False  # some models do not support JSON mode
                time.sleep(5)
    raise last_error


# ---------------------------------------------------------------------------
# Step 1b: keyword fallback
# ---------------------------------------------------------------------------

def _keyword_rank(stories, members):
    result = {}
    for story in stories:
        story_words = _words(_story_text(story))
        scored = []
        for member in members:
            member_words = _words(_member_text(member))
            overlap = story_words & member_words
            scored.append((len(overlap), sorted(overlap), member))
        scored.sort(key=lambda x: x[0], reverse=True)
        best = scored[0]
        reason = (
            f"Skill match: {', '.join(best[1][:4])}" if best[0] > 0 else "No clear skill match, balanced by workload"
        )
        result[str(story.id)] = {
            "ranked": [str(m.id) for score, _, m in scored[:3] if score > 0] or [str(m.id) for _, _, m in scored],
            "reason": reason,
        }
    return result


# ---------------------------------------------------------------------------
# Step 2: workload balancing
# ---------------------------------------------------------------------------

def _balance(stories, members, ranking, start_load):
    by_id = {str(m.id): m for m in members}
    load = dict(start_load)
    plan = []

    for story in sorted(stories, key=lambda s: (s.priority or 3, s.created_at)):
        points = _story_points(story)
        info = ranking.get(str(story.id)) or {"ranked": [], "reason": "Not ranked, balanced by workload"}
        ranked = [mid for mid in info["ranked"] if mid in by_id]

        # Try ranked members first, then the rest (closest skills first)
        story_words = _words(_story_text(story))
        others = sorted(
            (mid for mid in by_id if mid not in ranked),
            key=lambda mid: len(story_words & _words(_member_text(by_id[mid]))),
            reverse=True,
        )

        chosen = None
        note = ""
        for mid in ranked + others:
            if load[mid] + points <= by_id[mid].capacity_points:
                chosen = mid
                break

        if chosen is None:
            # Everybody is full: give it to the least-loaded good match
            candidates = ranked or list(by_id)
            chosen = min(candidates, key=lambda mid: load[mid] / max(by_id[mid].capacity_points, 1))
            note = " (over capacity)"
        elif ranked and chosen != ranked[0]:
            note = " (best fit was full)"

        load[chosen] += points
        member = by_id[chosen]
        plan.append(
            {
                "story_id": str(story.id),
                "story_title": story.title,
                "jira_issue_key": story.jira_issue_key,
                "priority": story.priority,
                "story_points": points,
                "member_id": chosen,
                "member_name": member.name,
                "reason": (info.get("reason") or "") + note,
            }
        )

    workload = [
        {
            "member_id": mid,
            "name": by_id[mid].name,
            "capacity_points": by_id[mid].capacity_points,
            "existing_points": start_load[mid],
            "assigned_points": load[mid] - start_load[mid],
            "total_points": load[mid],
        }
        for mid in by_id
    ]
    return plan, workload


# ---------------------------------------------------------------------------
# Public function
# ---------------------------------------------------------------------------

def auto_assign_stories(prd, dry_run=False, only_unassigned=True, use_llm=True):
    members = list(TeamMember.objects(active="yes"))
    if not members:
        raise ValueError("No team members yet. Add team members first (Team page or POST /team).")

    stories = list(Story.objects(prd_id=str(prd.id)))
    if only_unassigned:
        stories = [s for s in stories if not s.assignee_member_id]
    if not stories:
        return {"prd_id": str(prd.id), "method": None, "plan": [], "workload": [], "message": "All stories are already assigned."}

    # Existing load = open Jira issues of each member (other projects too)
    start_load = {}
    for member in members:
        open_issues = count_open_issues(member.jira_account_id) if member.jira_account_id else 0
        start_load[str(member.id)] = open_issues * POINTS_PER_OPEN_JIRA_ISSUE

    method = "llm"
    ranking = None
    if use_llm:
        try:
            ranking = _llm_rank(stories, members)
        except Exception as exc:
            print("[assign] LLM ranking failed, using keyword matcher:", str(exc)[:200])
    if ranking is None:
        method = "keywords"
        ranking = _keyword_rank(stories, members)
    else:
        # Stories the LLM skipped: ask once more for only those, then keyword matcher
        missing = [s for s in stories if str(s.id) not in ranking]
        if missing:
            print(f"[assign] LLM skipped {len(missing)} stories, asking again for them")
            try:
                ranking.update(_llm_rank(missing, members))
            except Exception as exc:
                print("[assign] second LLM call failed:", str(exc)[:200])
            missing = [s for s in stories if str(s.id) not in ranking]
            if missing:
                ranking.update(_keyword_rank(missing, members))

    plan, workload = _balance(stories, members, ranking, start_load)

    if dry_run:
        return {"prd_id": str(prd.id), "method": method, "dry_run": True, "plan": plan, "workload": workload}

    return apply_assignment_plan(prd, plan, method, workload)


def apply_assignment_plan(prd, plan, method="manual", workload=None):
    """Saves a plan in MongoDB and sets the assignees in Jira."""
    members = {str(m.id): m for m in TeamMember.objects()}
    jira_assigned, jira_failed, jira_skipped = 0, [], 0

    for row in plan:
        story = Story.objects(id=row["story_id"], prd_id=str(prd.id)).first()
        member = members.get(row["member_id"])
        if not story or not member:
            continue

        story.assignee_member_id = str(member.id)
        story.assignee_name = member.name
        story.assignment_reason = row.get("reason", "")
        story.story_points = row.get("story_points") or story.story_points

        if story.jira_issue_key and member.jira_account_id:
            try:
                assign_jira_issue(story.jira_issue_key, member.jira_account_id, prd.jira_project_key)
                story.jira_assign_status = "assigned"
                story.jira_assign_error = None
                jira_assigned += 1
            except Exception as exc:
                story.jira_assign_status = "failed"
                story.jira_assign_error = str(exc)[:500]
                jira_failed.append({"story": story.title, "error": str(exc)[:200]})
        else:
            story.jira_assign_status = "skipped"
            story.jira_assign_error = (
                "Member has no Jira account linked" if not member.jira_account_id else "Story not synced to Jira"
            )
            jira_skipped += 1

        story.updated_at = utc_now()
        story.save()

    return {
        "prd_id": str(prd.id),
        "method": method,
        "dry_run": False,
        "plan": plan,
        "workload": workload or [],
        "jira_assigned": jira_assigned,
        "jira_skipped": jira_skipped,
        "jira_failed": jira_failed,
    }


def auto_assign_after_generation(prd):
    """Called after /prds/stories. Runs only if AUTO_ASSIGN_STORIES=true and a team exists."""
    if os.getenv("AUTO_ASSIGN_STORIES", "true").lower() != "true":
        return None
    if not TeamMember.objects(active="yes").count():
        return {"message": "No team members, stories left unassigned."}
    try:
        result = auto_assign_stories(PRD.objects(id=prd.id).first())
        return {
            "assigned": len(result.get("plan", [])),
            "method": result.get("method"),
            "jira_assigned": result.get("jira_assigned"),
            "jira_failed": len(result.get("jira_failed", [])),
        }
    except Exception as exc:
        print("[assign] auto-assign failed:", str(exc)[:300])
        return {"error": str(exc)[:300]}
