import os

from fastapi import APIRouter, HTTPException, status
from mongoengine.errors import ValidationError
from app.models.schemas import PRDIdRequest
from app.services.jira_sync_service import sync_story_to_jira, sync_sprint_for_prd
from app.services.assignment_service import auto_assign_after_generation

from app.db.models import (
    PRD,
    PipelineRun,
    TechStack,
    Story,
    utc_now,
)

from app.services.pipeline_service import (
    generate_stories,
)


router = APIRouter(
    tags=["Stories"]
)


@router.post("/prds/stories")
def create_stories(request: PRDIdRequest):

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

    stack = TechStack.objects(
        prd_id=str(prd.id)
    ).first()

    if not stack:

        raise HTTPException(
            status_code=404,
            detail=(
                "Tech stack has not been "
                "generated yet"
            )
        )

    if stack.status != "approved":

        raise HTTPException(
            status_code=409,
            detail=(
                "All technology recommendations "
                "must be approved before "
                "stories can be generated."
            )
        )

    if not stack.genai_output:
        raise HTTPException(
            status_code=409,
            detail="Original GenAI tech stack data is missing"
        )

    components = stack.genai_output.get("components", [])
    print("OVERALL STATUS:", stack.status)

    print("GENAI COMPONENT STATUS:")
    for component in components:
        print(
            component.get("component_id"),
            component.get("recommended_technology"),
            component.get("status")
        )
    if not components or any(
        component.get("status") != "Approved"
        for component in components
    ):
        raise HTTPException(
            status_code=409,
            detail="GenAI tech stack components are not all approved"
        )

    existing_story_count = Story.objects(
        prd_id=str(prd.id)
    ).count()

    if existing_story_count > 0:

        raise HTTPException(
            status_code=409,
            detail=(
                "Stories have already been "
                "generated for this PRD"
            )
        )


    # STEP 1: Call real GenAI story generator
    try:
        backlog = generate_stories(
            prd_content=prd.content,
            approved_tech_stack=stack.genai_output
        )

        generated_stories = backlog["stories"]

        if not generated_stories:
            raise ValueError("GenAI returned no stories")

        # STEP 2: Convert GenAI priorities
        priority_mapping = {
            "Must Have": 1,
            "Should Have": 2,
            "Could Have": 3
        }

        stories_to_save = []

        # STEP 3: Convert each GenAI story
        for generated_story in generated_stories:

            story = Story(
                prd_id=str(prd.id),
                tech_stack_id=str(stack.id),
                run_id=prd.run_id,

                title=generated_story["title"],

                description=generated_story["description"],

                covers=generated_story[
                    "related_prd_requirements"
                ],

                depends_on=generated_story["dependencies"],

                priority=priority_mapping[
                    generated_story["priority"]
                ],

                definition_of_done="\n".join(
                    generated_story["definition_of_done"]
                ),

                status=generated_story["status"].lower(),

                genai_output=generated_story
            )

            stories_to_save.append(story)

    except Exception as exc:
        print(
            "GenAI story generation error:",
            type(exc).__name__,
            str(exc)
        )

        raise HTTPException(
            status_code=502,
            detail="GenAI story generation failed"
        ) from exc

    # STEP 4: Save generated stories in MongoDB
    saved_story_ids = []

    jira_failures = []

    for story in stories_to_save:
        # Save Story in MongoDB
        story.save()
        saved_story_ids.append(str(story.id))

        # Create Jira Story under its Epic (one failure must not stop the rest)
        try:
            sync_story_to_jira(story, prd)
        except Exception as exc:
            print("Jira story sync error:", story.title, str(exc)[:300])
            story.jira_sync_status = "failed"
            story.jira_sync_error = str(exc)[:500]
            story.save()
            jira_failures.append(story.title)

    # AI agent: assign stories to team members (skills + workload).
    # Turn off with AUTO_ASSIGN_STORIES=false in .env
    assignment_result = auto_assign_after_generation(prd)

    # Create Sprint 1 on this PRD's board, add stories, and start it.
    # With JIRA_SPRINT_AUTO_START=false the stories stay in the Backlog and
    # the sprint is made only when the user presses "Create & start sprint".
    prd.reload()
    sprint_result = None
    try:
        if os.getenv("JIRA_SPRINT_AUTO_START", "true").lower() == "true":
            sprint_result = sync_sprint_for_prd(prd)
        else:
            sprint_result = {"message": "Stories are in the Backlog. Start the sprint from the app."}
    except Exception as exc:
        print("Jira sprint error:", str(exc)[:300])
        prd.jira_sprint_error = str(exc)[:500]
        prd.save()
        sprint_result = {"error": prd.jira_sprint_error}


    run = PipelineRun.objects(
        id=prd.run_id
    ).first()

    if run:

        run.backlog_output = backlog
        run.status = "completed"
        run.updated_at = utc_now()
        run.save()

    return {
        "message": "Stories generated and saved",
        "prd_id": str(prd.id),
        "tech_stack_id": str(stack.id),
        "stories_created": len(
            saved_story_ids
        ),
        "story_ids": saved_story_ids,
        "jira_failed_stories": jira_failures,
        "sprint": sprint_result,
        "assignment": assignment_result,
        "status": "completed"
    }


@router.post("/prds/{prd_id}/sprint")
def create_or_update_sprint(prd_id: str, start: bool = True):
    """
    Creates (or reuses) Sprint 1 for this PRD, adds its Jira stories,
    and starts it. Useful for PRDs whose stories were made before.
    """
    try:
        prd = PRD.objects(id=prd_id).first()
    except ValidationError:
        raise HTTPException(status_code=400, detail="Invalid PRD ID")

    if not prd:
        raise HTTPException(status_code=404, detail="PRD not found")

    try:
        return sync_sprint_for_prd(prd, start=start)
    except Exception as exc:
        prd.jira_sprint_error = str(exc)[:500]
        prd.save()
        raise HTTPException(status_code=502, detail=f"Sprint failed: {str(exc)[:300]}")


@router.get(
    "/prds/{prd_id}/stories"
)
def get_stories(
    prd_id: str
):

    stories = Story.objects(
        prd_id=prd_id
    ).order_by(
        "priority"
    )

    result = []

    for story in stories:

        result.append(
            {
                "id": str(story.id),
                "title": story.title,
                "description": story.description,
                "covers": story.covers,
                "depends_on": story.depends_on,
                "priority": story.priority,
                "definition_of_done": (
                    story.definition_of_done
                ),
                "status": story.status,
                "jira_issue_key": story.jira_issue_key,
                "jira_epic_key": story.jira_epic_key,
                "jira_sync_status": story.jira_sync_status,
                "story_points": story.story_points or (story.genai_output or {}).get("story_points"),
                "assignee_member_id": story.assignee_member_id,
                "assignee_name": story.assignee_name,
                "assignment_reason": story.assignment_reason,
                "jira_assign_status": story.jira_assign_status,
                "jira_assign_error": story.jira_assign_error
            }
        )

    return {
        "prd_id": prd_id,
        "count": len(result),
        "stories": result
    }