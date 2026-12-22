from fastapi import APIRouter, HTTPException, status
from mongoengine.errors import ValidationError
from copy import deepcopy
from genai.tech_stack.schema import TechnologyStack
from app.db.models import (
    PRD,
    PipelineRun,
    TechStack,
    utc_now,
)

from app.models.schemas import (
    TechStackReviewRequest,
    PRDIdRequest,
    TechStackReviewBody
)

from app.services.pipeline_service import (
    generate_tech_stack,
    regenerate_tech_component,
    regenerate_stack_with_feedback,
    stack_items_for_api,
    review_stack,
    stack_is_approved,
)


router = APIRouter(
    tags=["Tech Stack"]
)


@router.post(
    "/prds/tech-stack",
    status_code=status.HTTP_201_CREATED
)
def create_tech_stack(request: PRDIdRequest):

    prd_id = request.prd_id

    try:

        prd = PRD.objects(
            id=prd_id
        ).first()

    except ValidationError:

        raise HTTPException(
            status_code=400,
            detail="Invalid PRD ID"
        )

    if not prd:

        raise HTTPException(
            status_code=404,
            detail="PRD not found"
        )

    existing_stack = TechStack.objects(
        prd_id=str(prd.id)
    ).first()

    if existing_stack:

        raise HTTPException(
            status_code=409,
            detail="Tech stack already exists for this PRD"
        )

    try:
        genai_result = generate_tech_stack(
            prd_content=prd.content,
            prd_id=str(prd.id)
        )

        items_for_database = stack_items_for_api(
            genai_result
        )

    except Exception as exc:
        print(
            "Tech stack generation error:",
            type(exc).__name__,
            str(exc)
        )

        raise HTTPException(
            status_code=502,
            detail="GenAI tech stack generation failed"
        ) from exc


    stack = TechStack(
        prd_id=str(prd.id),
        run_id=prd.run_id,
        items=items_for_database,
        genai_output=genai_result,
        status="pending"
    )

    stack.save()

    run = PipelineRun.objects(
        id=prd.run_id
    ).first()

    if run:

        run.status = "awaiting_approval"
        run.updated_at = utc_now()
        run.save()

    return {
        "message": "Tech stack generated",
        "tech_stack_id": str(stack.id),
        "prd_id": stack.prd_id,
        "status": stack.status,
        "items": stack.items
    }


@router.get(
    "/tech-stacks/{stack_id}"
)
def get_tech_stack(
    stack_id: str
):

    try:

        stack = TechStack.objects(
            id=stack_id
        ).first()

    except ValidationError:

        raise HTTPException(
            status_code=400,
            detail="Invalid Tech Stack ID"
        )

    if not stack:

        raise HTTPException(
            status_code=404,
            detail="Tech stack not found"
        )

    return {
        "id": str(stack.id),
        "prd_id": stack.prd_id,
        "run_id": stack.run_id,
        "status": stack.status,
        "items": stack.items
    }


@router.get(
    "/tech-stacks/{stack_id}/pending"
)
def get_pending_technologies(
    stack_id: str
):

    try:

        stack = TechStack.objects(
            id=stack_id
        ).first()

    except ValidationError:

        raise HTTPException(
            status_code=400,
            detail="Invalid Tech Stack ID"
        )

    if not stack:

        raise HTTPException(
            status_code=404,
            detail="Tech stack not found"
        )

    pending_items = [
        item
        for item in stack.items
        if item.get("status") == "pending"
    ]

    return {
        "tech_stack_id": str(stack.id),
        "pending_count": len(pending_items),
        "items": pending_items
    }


@router.post(
    "/tech-stacks/review"
)
def review_tech_stack(
    request: TechStackReviewBody
):

    stack_id = request.stack_id

    try:

        stack = TechStack.objects(
            id=stack_id
        ).first()

    except ValidationError:

        raise HTTPException(
            status_code=400,
            detail="Invalid Tech Stack ID"
        )

    if not stack:

        raise HTTPException(
            status_code=404,
            detail="Tech stack not found"
        )

    items = list(stack.items)
    items_by_component = {item.get("component"): item for item in items}

    rejections = []

    # STEP 1: Check every decision and apply approvals
    for decision in request.decisions:

        matching_item = items_by_component.get(decision.component)

        if matching_item is None:
            raise HTTPException(
                status_code=400,
                detail=f"Component '{decision.component}' does not exist",
            )

        if matching_item.get("status") != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"Component '{decision.component}' has already been reviewed",
            )

        if decision.decision == "approved":
            matching_item["status"] = "approved"
            matching_item["review_comment"] = None
            matching_item["auto_updated"] = False
            matching_item["change_note"] = None
        else:
            rejections.append(
                {
                    "component": decision.component,
                    "technology": matching_item.get("technology"),
                    "comment": decision.comment.strip(),
                }
            )

    # STEP 2: If something was rejected, regenerate the WHOLE stack once,
    # using the rejection comments as team constraints. Approved components
    # only change if they conflict with the feedback.
    if rejections:

        prd = PRD.objects(id=stack.prd_id).first()

        # Earlier feedback is also kept, so old constraints are not forgotten
        previous_feedback = [
            f"{item.get('component')}: {item.get('last_rejection_comment')}"
            for item in items
            if item.get("last_rejection_comment")
        ]

        try:
            updates = regenerate_stack_with_feedback(
                items=items,
                rejections=rejections,
                previous_feedback=previous_feedback,
                genai_output=stack.genai_output,
                prd_content=prd.content if prd else None,
            )
        except Exception as exc:
            print("Stack regeneration error:", type(exc).__name__, str(exc))
            raise HTTPException(
                status_code=502,
                detail="Could not generate a new tech stack from your feedback. Please try again in a minute.",
            ) from exc

        rejected_ids = {r["component"] for r in rejections}
        rejection_by_id = {r["component"]: r for r in rejections}

        for item in items:
            component_id = item.get("component")
            update = updates.get(component_id)

            if component_id in rejected_ids:
                rejection = rejection_by_id[component_id]
                item["last_rejected_technology"] = rejection["technology"]
                item["last_rejection_comment"] = rejection["comment"]

            if not update:
                continue

            new_technology = update["technology"]
            changed = (
                new_technology.strip().lower()
                != (item.get("technology") or "").strip().lower()
            )

            if not changed and component_id not in rejected_ids:
                # Nothing changed for this component
                continue

            if changed and component_id not in rejected_ids:
                # Changed only to stay consistent with the feedback
                item["previous_technology"] = item.get("technology")
                item["auto_updated"] = True
                item["change_note"] = update.get("change_note") or (
                    "Updated to match your feedback on another component."
                )
            elif component_id in rejected_ids:
                item["auto_updated"] = False
                item["change_note"] = None

            item["technology"] = new_technology
            item["reason"] = update["reason"]

            for extra_field in (
                "version",
                "related_prd_requirements",
                "key_tradeoffs",
                "alternatives",
            ):
                if extra_field in update:
                    item[extra_field] = update[extra_field]

            # Every new recommendation must be reviewed (again)
            item["status"] = "pending"
            item["review_comment"] = None

    # Match the reviewed items with original GenAI components
    genai_data = deepcopy(stack.genai_output or {})
    genai_components = genai_data.get("components", [])

    items_by_id = {
        item["component"]: item
        for item in items
    }

    genai_ids = {
        component["component_id"]
        for component in genai_components
    }

    if not genai_components or genai_ids != set(items_by_id):
        raise HTTPException(
            status_code=409,
            detail="Tech stack component data does not match"
        )

    status_mapping = {
        "approved": "Approved",
        "pending": "Proposed",
        "rejected": "Rejected"
    }

    # Update original GenAI data using reviewed decisions
    for component in genai_components:
        component_id = component["component_id"]
        reviewed_item = items_by_id[component_id]

        component["status"] = status_mapping[
            reviewed_item["status"]
        ]

        component["recommended_technology"] = reviewed_item[
            "technology"
        ]

        component["reason"] = reviewed_item["reason"]

        # Copy GenAI details of a regenerated technology
        for extra_field in (
            "version",
            "related_prd_requirements",
            "key_tradeoffs",
            "alternatives",
        ):
            if extra_field in reviewed_item:
                component[extra_field] = reviewed_item[extra_field]

        # Clear old rejection feedback once the component is proposed again
        component["rejection_feedback"] = None

    # Validate before saving
    TechnologyStack.model_validate(genai_data)

    all_approved = bool(items) and all(
        item["status"] == "approved"
        for item in items
    )

    stack.genai_output = genai_data
    stack.items = items

    stack.status = (
        "approved" if all_approved else "pending"
    )

    stack.updated_at = utc_now()
    stack.save()


    run = PipelineRun.objects(
        id=stack.run_id
    ).first()

    if run:

        if all_approved:
            run.status = "stack_approved"
        else:
            run.status = "awaiting_approval"

        run.updated_at = utc_now()
        run.save()

    return {
        "message": "Review processed",
        "tech_stack_id": str(stack.id),
        "status": stack.status,
        "items": stack.items
    }