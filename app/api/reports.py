"""
AI sprint report endpoints.

  POST /prds/{prd_id}/sprint-report            make a new report (Jira data + Groq summary), saved in MongoDB
  GET  /prds/{prd_id}/sprint-report/latest     last saved report
  GET  /sprint-reports/{report_id}/html        email preview (HTML)
  POST /sprint-reports/{report_id}/email       send the report by email
  POST /prds/{prd_id}/sprint-report/send      make a new report AND email it (one click, for Swagger / scripts)
  GET  /email/settings                         is email set up + default recipients
"""

from typing import List, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import HTMLResponse
from mongoengine.errors import ValidationError
from pydantic import BaseModel

from app.db.models import PRD, SprintReport
from app.services import sprint_report_service as reports

router = APIRouter(tags=["AI Sprint Report"])


class ReportRequest(BaseModel):
    use_llm: bool = True


class EmailRequest(BaseModel):
    recipients: Optional[List[str]] = None   # empty = team emails + REPORT_EXTRA_EMAILS


def _report_json(report):
    return {
        "report_id": str(report.id),
        "prd_id": report.prd_id,
        "method": report.method,
        "trigger": report.trigger,
        "created_at": report.created_at.isoformat() if report.created_at else None,
        "emailed_to": report.emailed_to,
        "email_status": report.email_status,
        "email_error": report.email_error,
        **report.data,
    }


def _get_prd(prd_id):
    try:
        prd = PRD.objects(id=prd_id).first()
    except ValidationError:
        raise HTTPException(status_code=400, detail="Invalid PRD ID")
    if not prd:
        raise HTTPException(status_code=404, detail="PRD not found")
    return prd


def _get_report(report_id):
    try:
        report = SprintReport.objects(id=report_id).first()
    except ValidationError:
        raise HTTPException(status_code=400, detail="Invalid report ID")
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return report


@router.get("/email/settings")
def get_email_settings():
    return reports.email_settings()


@router.post("/prds/{prd_id}/sprint-report")
def make_report(prd_id: str, body: ReportRequest = ReportRequest()):
    prd = _get_prd(prd_id)
    try:
        report = reports.build_report(prd, use_llm=body.use_llm)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Sprint report failed: {str(exc)[:300]}")
    return _report_json(report)


@router.get("/prds/{prd_id}/sprint-report/latest")
def latest_report(prd_id: str):
    _get_prd(prd_id)
    report = SprintReport.objects(prd_id=prd_id).order_by("-created_at").first()
    if not report:
        raise HTTPException(status_code=404, detail="No report yet")
    return _report_json(report)


@router.get("/sprint-reports/{report_id}/html", response_class=HTMLResponse)
def report_preview(report_id: str):
    return reports.report_html(_get_report(report_id).data)


@router.post("/sprint-reports/{report_id}/email")
def email_report(report_id: str, body: EmailRequest = EmailRequest()):
    report = _get_report(report_id)
    try:
        report = reports.send_report_email(report, body.recipients)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    if report.email_status != "sent":
        raise HTTPException(status_code=502, detail=f"Email failed: {report.email_error}")
    return {"email_status": "sent", "emailed_to": report.emailed_to}


@router.post("/prds/{prd_id}/sprint-report/send")
def make_and_send(prd_id: str, body: EmailRequest = EmailRequest()):
    """Makes today's report and emails it (same as the daily email, but now)."""
    prd = _get_prd(prd_id)
    try:
        report = reports.build_report(prd, use_llm=True)
        report = reports.send_report_email(report, body.recipients)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Sprint report failed: {str(exc)[:300]}")
    if report.email_status != "sent":
        raise HTTPException(status_code=502, detail=f"Email failed: {report.email_error}")
    return {
        "email_status": "sent",
        "emailed_to": report.emailed_to,
        "report_id": str(report.id),
        "summary": report.data.get("summary"),
        "preview": f"/sprint-reports/{report.id}/html",
    }
