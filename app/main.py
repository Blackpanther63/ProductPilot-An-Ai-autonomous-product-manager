from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from mongoengine import disconnect

from app.api import tech_stacks
from app.api.documents import router as documents_router
from app.api.insights import router as insights_router
from app.db.mongo import connect_to_mongo, ping_mongo
from app.api.prds import router as prds_router
from app.api.tech_stacks import router as tech_stacks_router
from app.api.stories import router as stories_router
from app.api.team import router as team_router
from app.api.agent import router as agent_router
from app.services.comment_agent_service import start_background_scanner
from app.api.reports import router as reports_router
from app.services.sprint_report_service import start_daily_scheduler
from app.api.notify import router as notify_router
from app.services.notification_service import start_notifier

@asynccontextmanager
async def lifespan(app: FastAPI):
    connect_to_mongo()
    ping_mongo()

    # AI comment agent: auto-scan Jira comments (only if COMMENT_AGENT_INTERVAL_MIN > 0)
    start_background_scanner()

    # AI sprint report: daily email (only if SPRINT_REPORT_DAILY_TIME is set)
    start_daily_scheduler()

    # Developer emails: new issue / new comment / reminders / email reply -> Jira comment
    start_notifier()

    try:
        yield
    finally:
        disconnect(alias="default")


app = FastAPI(
    title="Autonomous AI Product Manager API",
    description="Backend API for the Autonomous AI Product Manager project.",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/health")
def health_check():
    try:
        ping_mongo()

        return {
            "status": "healthy",
            "database": "connected",
        }

    except Exception:
        raise HTTPException(
            status_code=503,
            detail="Database unavailable",
        )


app.include_router(documents_router)

app.include_router(insights_router)

app.include_router(prds_router)

app.include_router(tech_stacks_router)

app.include_router(stories_router)

app.include_router(team_router)

app.include_router(agent_router)

app.include_router(reports_router)

app.include_router(notify_router)
