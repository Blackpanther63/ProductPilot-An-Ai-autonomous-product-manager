from fastapi import APIRouter

from app.db.models import Insight
from app.models.schemas import InsightRead


router = APIRouter(
    prefix="/insights",
    tags=["Insights"],
)


@router.get(
    "",
    response_model=list[InsightRead],
)
def list_insights():
    insights = Insight.objects()

    return [
        {
            "id": str(insight.id),
            "document_id": insight.document_id,
            "sentiment": insight.sentiment,
            "themes": insight.themes,
            "pain_points": insight.pain_points,
            "feature_requests": insight.feature_requests,
            "competitor_mentions": insight.competitor_mentions,
            "summary": insight.summary,
        }
        for insight in insights
    ]
