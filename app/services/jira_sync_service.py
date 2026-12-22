import os

from app.db.models import ProblemStatement, Story

from app.services.jira_service import (
    PROJECT_PER_PRD,
    ensure_prd_project,
    ensure_scrum_board,
    create_jira_epic,
    create_jira_story,
    create_jira_sprint,
    get_jira_sprint,
    find_open_sprint,
    move_issues_to_sprint,
    start_jira_sprint,
)


def extract_functional_requirements(prd_content):

    requirements = prd_content.get(
        "functional_requirements"
    )

    if not isinstance(requirements, list):
        raise ValueError(
            "PRD functional_requirements must be a list. "
            "Check your GenAI PRD output schema."
        )

    normalized = []

    for fr in requirements:

        fr_id = (
            fr.get("id")
            or fr.get("requirement_id")
            or fr.get("fr_id")
        )

        title = (
            fr.get("title")
            or fr.get("name")
        )

        description = fr.get("description", "")

        if not fr_id or not title:
            raise ValueError(
                f"Missing FR ID or title: {fr}"
            )

        normalized.append({
            "id": str(fr_id),
            "title": str(title),
            "description": str(description)
        })

    return normalized


def sync_prd_to_jira(prd):

    if not prd.id:
        raise ValueError("Save PRD in MongoDB first")

    problem = ProblemStatement.objects(id=prd.problem_id).first()
    board_title = problem.title if problem else None

    board = None

    if PROJECT_PER_PRD:
        # New: every PRD gets its own Jira project with its own board
        try:
            board = ensure_prd_project(
                prd_id=str(prd.id),
                board_title=board_title,
                saved_project_key=prd.jira_project_key,
            )
        except RuntimeError as exc:
            # Jira account is not an admin -> fall back to the shared project
            if "403" not in str(exc) and "401" not in str(exc):
                raise
            print("Cannot create Jira project (no admin rights). Using JIRA_PROJECT_KEY instead.")

    if board is None:
        # Old: filter board inside the shared JIRA_PROJECT_KEY project
        board = ensure_scrum_board(
            prd_id=str(prd.id),
            saved_filter_id=prd.jira_filter_id,
            saved_board_id=prd.jira_board_id,
            board_title=board_title
        )

    # Save project + board details in MongoDB
    prd.jira_project_key = board["project_key"]
    prd.jira_project_name = board.get("project_name") or board["project_key"]
    prd.jira_board_id = board["board_id"]
    prd.jira_filter_id = board["filter_id"]
    prd.jira_board_name = board["board_name"]
    prd.jira_label = board["label"]
    prd.jira_sync_status = "in_progress"
    prd.save()

    requirements = extract_functional_requirements(
        prd.content
    )

    # Create one Epic for each Functional Requirement
    for fr in requirements:

        epic_mapping = dict(prd.jira_epics or {})

        # Skip Epics already saved in MongoDB
        if fr["id"] in epic_mapping:
            continue

        created = create_jira_epic(
            fr_id=fr["id"],
            title=fr["title"],
            description=fr["description"],
            label=prd.jira_label,
            project_key=prd.jira_project_key
        )

        epic_mapping[fr["id"]] = {
            "jira_key": created["key"],
            "jira_id": created["id"],
            "title": fr["title"]
        }

        prd.jira_epics = epic_mapping
        prd.save()

    prd.jira_sync_status = "completed"
    prd.jira_sync_error = None
    prd.save()

    return board



def sync_story_to_jira(story, prd):

    if not story.id:
        raise ValueError("Save Story in MongoDB first")

    # Avoid recreating an already synced Story
    if story.jira_issue_key:
        return story.jira_issue_key

    epic_mapping = prd.jira_epics or {}

    print("DEBUG PRD ID:", prd.id)
    print("DEBUG JIRA EPICS:", epic_mapping)
    print("DEBUG STORY TITLE:", story.title)
    print("DEBUG STORY COVERS:", story.covers)


    # Find which FR this Story covers
    
    # Get existing Jira Epics
    epic_mapping = dict(prd.jira_epics or {})

    # Find Functional Requirements covered by Story
    matching_frs = [
        str(fr_id)
        for fr_id in (story.covers or [])
        if str(fr_id) in epic_mapping
    ]

    if len(set(matching_frs)) == 1:
        # Normal Story: covers exactly one FR, use that FR Epic
        epic_key = epic_mapping[
            matching_frs[0]
        ]["jira_key"]


    elif len(set(matching_frs)) > 1 or not story.covers or all(
        str(req).startswith("NFR-")
        for req in story.covers
    ):

        # Setup story (covers many FRs) or NFR-only Story: use Technical Epic
        technical_id = "TECH-NFR"

        if technical_id not in epic_mapping:

            created = create_jira_epic(
                fr_id="TECH-NFR",
                title="Technical and Non-Functional Requirements",
                description=(
                    "Monitoring, security, performance, "
                    "reliability and infrastructure tasks."
                ),
                label=prd.jira_label,
                project_key=prd.jira_project_key
            )

            epic_mapping[technical_id] = {
                "jira_key": created["key"],
                "jira_id": created["id"],
                "title": "Technical and Non-Functional Requirements"
            }

            # Save Technical Epic mapping in MongoDB
            prd.jira_epics = epic_mapping
            prd.save()

        epic_key = epic_mapping[
            technical_id
        ]["jira_key"]

    else:
        raise ValueError(
            f"No Jira Epic found for requirements: {story.covers}"
        )


    description = (
        f"{story.description}\n\n"
        f"Covers PRD Requirements: "
        f"{', '.join(story.covers or [])}\n\n"
        f"Definition of Done:\n"
        f"{story.definition_of_done}"
    )

    created = create_jira_story(
        title=story.title,
        description=description,
        epic_key=epic_key,
        label=prd.jira_label,
        project_key=prd.jira_project_key
    )

    # Save Jira IDs in MongoDB
    story.jira_issue_id = created["id"]
    story.jira_issue_key = created["key"]
    story.jira_epic_key = epic_key

    story.jira_sync_status = "completed"
    story.jira_sync_error = None
    story.save()

    return created["key"]



def sync_sprint_for_prd(prd, start=None):
    """
    Creates Sprint 1 on the PRD's own board, adds the PRD's Jira stories
    to it, and starts it.

    .env options (all optional):
      JIRA_SPRINT_DAYS=14          sprint length in days
      JIRA_SPRINT_AUTO_START=true  start the sprint automatically
      JIRA_SPRINT_PRIORITIES=      e.g. "1" = only Must Have stories,
                                   "1,2" = Must + Should, empty = all stories
    """
    if not prd.jira_board_id:
        raise ValueError("This PRD has no Jira board yet")

    days = int(os.getenv("JIRA_SPRINT_DAYS", "14"))

    if start is None:
        start = os.getenv("JIRA_SPRINT_AUTO_START", "true").lower() == "true"

    priority_setting = os.getenv("JIRA_SPRINT_PRIORITIES", "").strip()
    allowed_priorities = {
        int(p) for p in priority_setting.split(",") if p.strip().isdigit()
    }

    stories = Story.objects(prd_id=str(prd.id))
    issue_keys = [
        story.jira_issue_key
        for story in stories
        if story.jira_issue_key
        and (not allowed_priorities or story.priority in allowed_priorities)
    ]

    if not issue_keys:
        raise ValueError("No synced Jira stories found for this PRD")

    # Reuse the saved sprint if it still exists and is not closed
    sprint = None
    if prd.jira_sprint_id:
        try:
            sprint = get_jira_sprint(prd.jira_sprint_id)
            if sprint.get("state") == "closed":
                sprint = None
        except Exception:
            sprint = None

    if sprint is None:
        # Reuse the empty sprint Jira makes for new projects
        try:
            sprint = find_open_sprint(prd.jira_board_id)
        except Exception:
            sprint = None

    if sprint is None:
        problem = ProblemStatement.objects(id=prd.problem_id).first()
        full_title = problem.title if problem else "PRD"

        # Sprint name max 30 chars: keep whole words that fit in 20 chars
        short_title = ""
        for word in full_title.split():
            if len(short_title) + len(word) + 1 > 20:
                break
            short_title = f"{short_title} {word}".strip()
        short_title = short_title or full_title[:20]

        sprint = create_jira_sprint(
            board_id=prd.jira_board_id,
            name=f"{short_title} Sprint 1",
            goal=f"Deliver the first stories of {full_title}",
            days=days,
        )

    prd.jira_sprint_id = int(sprint["id"])
    prd.jira_sprint_name = sprint.get("name")
    prd.jira_sprint_state = sprint.get("state")
    prd.jira_sprint_error = None
    prd.save()

    move_issues_to_sprint(prd.jira_sprint_id, issue_keys)

    if start and prd.jira_sprint_state == "future":
        try:
            started = start_jira_sprint(prd.jira_sprint_id, days=days)
            prd.jira_sprint_state = started.get("state", "active")
        except Exception as exc:
            # Common reason: another sprint is already active on this board
            prd.jira_sprint_error = f"Sprint created but not started: {str(exc)[:400]}"

    prd.save()

    return {
        "sprint_id": prd.jira_sprint_id,
        "sprint_name": prd.jira_sprint_name,
        "sprint_state": prd.jira_sprint_state,
        "issues_added": len(issue_keys),
        "error": prd.jira_sprint_error,
    }
