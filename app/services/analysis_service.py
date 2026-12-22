from app.db.models import Insight, RawDocument
from genai.analyzer import analyze_text


def analyze_document(document: RawDocument) -> Insight:
    result = analyze_text(
        source_type=document.source_type,
        text=document.text,
    )

    insight = Insight(
        document_id=str(document.id),
        sentiment=result["sentiment"],
        themes=result["themes"],
        pain_points=result["pain_points"],
        feature_requests=result["feature_requests"],
        competitor_mentions=result["competitor_mentions"],
        summary=result["summary"],
    )

    insight.save()

    document.status = "processed"
    document.save()

    return insight
