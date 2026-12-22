"""Workload balancing of the AI assignment agent (no LLM, no Jira)."""

from datetime import datetime, timedelta
from types import SimpleNamespace

from app.services.assignment_service import _balance, _keyword_rank, _story_points

T0 = datetime(2026, 12, 1)


def story(sid, title, priority=1, points=3, minutes=0):
    return SimpleNamespace(
        id=sid, title=title, description="", priority=priority, story_points=points,
        genai_output={}, created_at=T0 + timedelta(minutes=minutes), jira_issue_key=f"T-{sid}",
    )


def member(mid, name, role, skills, capacity):
    return SimpleNamespace(id=mid, name=name, role=role, skills=skills, capacity_points=capacity)


def test_story_points_default():
    s = story("1", "x", points=None)
    assert _story_points(s) == 3


def test_keyword_rank_prefers_matching_skills():
    stories = [story("1", "Build React login page")]
    members = [
        member("a", "Amar", "Backend developer", ["fastapi", "mongodb"], 20),
        member("m", "Mehul", "Frontend developer", ["react", "css"], 20),
    ]
    ranking = _keyword_rank(stories, members)
    assert ranking["1"]["ranked"][0] == "m"


def test_balance_moves_work_when_member_is_full():
    members = [member("a", "Amar", "dev", ["python"], 5), member("h", "Harjeet", "dev", ["python"], 20)]
    stories = [story("1", "API one", points=5, minutes=0), story("2", "API two", points=5, minutes=1)]
    ranking = {"1": {"ranked": ["a"], "reason": "r"}, "2": {"ranked": ["a"], "reason": "r"}}
    plan, workload = _balance(stories, members, ranking, {"a": 0, "h": 0})

    assert [p["member_id"] for p in plan] == ["a", "h"]
    assert "was full" in plan[1]["reason"]
    totals = {w["member_id"]: w["total_points"] for w in workload}
    assert totals == {"a": 5, "h": 5}


def test_balance_must_have_first():
    members = [member("a", "Amar", "dev", [], 3)]
    stories = [story("low", "Could have", priority=3, minutes=0), story("must", "Must have", priority=1, minutes=5)]
    plan, _ = _balance(stories, members, {}, {"a": 0})
    assert plan[0]["story_id"] == "must"
    assert "over capacity" in plan[1]["reason"]
