import os
import re
import tempfile
import traceback

from fastapi import APIRouter, HTTPException, Response, status
from mongoengine.errors import ValidationError

from app.services.jira_sync_service import sync_prd_to_jira
from app.db.models import ProblemStatement, PipelineRun, PRD, TechStack, utc_now
from app.models.schemas import ProblemStatementCreate
from app.services.pipeline_service import generate_prd


router = APIRouter(tags=["PRDs"])


@router.post("/prds/generate", status_code=status.HTTP_201_CREATED)
def create_prd(payload: ProblemStatementCreate):
    problem = ProblemStatement(title=payload.title, text=payload.text)
    problem.save()

    run = PipelineRun(problem_id=str(problem.id), status="generating_prd")
    run.save()

    try:
        generated_content = generate_prd(problem.text)

        prd = PRD(
            problem_id=str(problem.id),
            run_id=str(run.id),
            content=generated_content,
            status="generated",
        )
        prd.save()

        try:
            sync_prd_to_jira(prd)
        except Exception as exc:
            traceback.print_exc()
            prd.jira_sync_status = "failed"
            prd.jira_sync_error = str(exc)[:500]
            prd.save()

            run.status = "jira_sync_failed"
            run.error = str(exc)[:500]
            run.updated_at = utc_now()
            run.save()

            raise HTTPException(
                status_code=502,
                detail=f"PRD {prd.id} saved in MongoDB, but Jira synchronization failed.",
            ) from exc

        run.status = "prd_ready"
        run.updated_at = utc_now()
        run.save()

        return {
            "message": "PRD generated and saved successfully",
            "problem_id": str(problem.id),
            "run_id": str(run.id),
            "prd_id": str(prd.id),
            "status": prd.status,
            # Jira details, shown in the Streamlit frontend
            "jira_project_key": prd.jira_project_key,
            "jira_project_name": prd.jira_project_name,
            "jira_board_name": prd.jira_board_name,
            "jira_board_id": prd.jira_board_id,
        }

    except HTTPException:
        raise
    except Exception as exc:
        traceback.print_exc()
        run.status = "failed"
        run.error = str(exc)
        run.updated_at = utc_now()
        run.save()

        raise HTTPException(status_code=500, detail=f"PRD generation failed: {exc}")


@router.get("/prds/{prd_id}")
def get_prd(prd_id: str):
    try:
        prd = PRD.objects(id=prd_id).first()
    except ValidationError:
        raise HTTPException(status_code=400, detail="Invalid PRD ID")

    if not prd:
        raise HTTPException(status_code=404, detail="PRD not found")

    # Older PRDs: read the Jira project name once and save it
    if prd.jira_project_key and not prd.jira_project_name:
        try:
            from app.services.jira_service import get_project_name

            prd.jira_project_name = get_project_name(prd.jira_project_key)
            if prd.jira_project_name:
                prd.save()
        except Exception:
            pass

    return {
        "id": str(prd.id),
        "problem_id": prd.problem_id,
        "run_id": prd.run_id,
        "content": prd.content,
        "status": prd.status,
        # Jira details, shown in the Streamlit frontend
        "jira_project_key": prd.jira_project_key,
        "jira_project_name": prd.jira_project_name,
        "jira_board_name": prd.jira_board_name,
        "jira_board_id": prd.jira_board_id,
        "jira_label": prd.jira_label,
        "jira_epics": prd.jira_epics,
        "jira_sync_status": prd.jira_sync_status,
        "jira_sync_error": prd.jira_sync_error,
        "jira_sprint_id": prd.jira_sprint_id,
        "jira_sprint_name": prd.jira_sprint_name,
        "jira_sprint_state": prd.jira_sprint_state,
        "jira_sprint_error": prd.jira_sprint_error,
        "created_at": prd.created_at,
        "updated_at": prd.updated_at,
    }


@router.get("/prds/{prd_id}/pdf")
def download_prd_pdf(prd_id: str, full: bool = False):
    """
    Download the PRD as a PDF.

    full=false -> PRD only
    full=true  -> PRD + approved tech stack + user stories (after stories are generated)
    """
    from genai.pdf.generator import (
        REPORTLAB_AVAILABLE,
        generate_consolidated_pdf,
        generate_prd_pdf,
    )

    if not REPORTLAB_AVAILABLE:
        raise HTTPException(status_code=500, detail="ReportLab is not installed")

    try:
        prd = PRD.objects(id=prd_id).first()
    except ValidationError:
        raise HTTPException(status_code=400, detail="Invalid PRD ID")

    if not prd:
        raise HTTPException(status_code=404, detail="PRD not found")

    problem = ProblemStatement.objects(id=prd.problem_id).first()
    problem_text = problem.text if problem else ""
    title = problem.title if problem else "PRD"

    stack = None
    backlog = None

    if full:
        stack = TechStack.objects(prd_id=str(prd.id)).first()
        run = PipelineRun.objects(id=prd.run_id).first()
        backlog = run.backlog_output if run else None

        if not stack or not stack.genai_output or not backlog:
            raise HTTPException(
                status_code=409,
                detail="Full report needs an approved tech stack and generated stories.",
            )

    # ReportLab writes to a file, so use a temporary file and read it back
    handle, pdf_path = tempfile.mkstemp(suffix=".pdf")
    os.close(handle)

    try:
        if full:
            generate_consolidated_pdf(
                prd=prd.content,
                stack=stack.genai_output,
                backlog=backlog,
                output_path=pdf_path,
                problem_statement=problem_text,
            )
        else:
            generate_prd_pdf(
                prd=prd.content,
                output_path=pdf_path,
                problem_statement=problem_text,
            )

        with open(pdf_path, "rb") as pdf_file:
            pdf_bytes = pdf_file.read()

    except HTTPException:
        raise
    except Exception as exc:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"PDF generation failed: {exc}")
    finally:
        if os.path.exists(pdf_path):
            os.remove(pdf_path)

    safe_title = re.sub(r"[^A-Za-z0-9]+", "_", title).strip("_") or "PRD"
    file_name = f"{safe_title}_{'Full_Report' if full else 'PRD'}.pdf"

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{file_name}"'},
    )
