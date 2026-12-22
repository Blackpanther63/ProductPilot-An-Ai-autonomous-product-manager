"""The FastAPI app loads and has the main routes (no database needed)."""

from app.main import app

PATHS = set(app.openapi()["paths"])


def test_core_routes_exist():
    for path in [
        "/health",
        "/prds/generate",
        "/prds/{prd_id}",
        "/prds/tech-stack",
        "/tech-stacks/review",
        "/prds/stories",
        "/prds/{prd_id}/sprint",
        "/team",
        "/prds/{prd_id}/assign",
        "/prds/{prd_id}/sprint-report/send",
        "/notify/status",
        "/notify/run",
        "/notify/events",
    ]:
        assert path in PATHS, path


def test_old_comment_agent_routes_are_gone():
    assert "/prds/{prd_id}/comments/scan" not in PATHS
    assert "/agent/settings" not in PATHS
