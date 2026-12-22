import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests
from requests.auth import HTTPBasicAuth
from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env", override=True)

BASE_URL = os.getenv("JIRA_BASE_URL", "").rstrip("/")
EMAIL = os.getenv("JIRA_EMAIL", "")
TOKEN = os.getenv("JIRA_API_TOKEN", "")
PROJECT_KEY = os.getenv("JIRA_PROJECT_KEY", "")


# true  = every PRD gets its own new Jira project (space) with its own board
# false = old behaviour: one shared project (JIRA_PROJECT_KEY), one filter board per PRD
PROJECT_PER_PRD = os.getenv("JIRA_PROJECT_PER_PRD", "true").lower() == "true"

# Company-managed Scrum template (supports boards + sprints via API)
SCRUM_TEMPLATE = "com.pyxis.greenhopper.jira:gh-simplified-scrum-classic"


def jira_request(method, path, data=None, params=None):
    if not all([BASE_URL, EMAIL, TOKEN]):
        raise ValueError("Jira configuration missing in .env")

    response = requests.request(
        method=method,
        url=BASE_URL + path,
        auth=HTTPBasicAuth(EMAIL, TOKEN),
        headers={"Accept": "application/json", "Content-Type": "application/json"},
        json=data,
        params=params,
        timeout=30,
    )

    if not response.ok:
        raise RuntimeError(
            f"Jira API error {response.status_code}: {response.text[:500]}"
        )

    return response.json() if response.content else {}


def jira_description(text):
    """Convert plain text to Jira Cloud ADF."""
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {
                "type": "paragraph",
                "content": [
                    {"type": "text", "text": str(text or "No description")[:30000]}
                ],
            }
        ],
    }


def ensure_scrum_board(prd_id, saved_filter_id=None,
                       saved_board_id=None, board_title=None):
    """OLD mode (JIRA_PROJECT_PER_PRD=false): filter board inside JIRA_PROJECT_KEY."""
    if not PROJECT_KEY:
        raise ValueError("JIRA_PROJECT_KEY missing in .env")
    prd_id = str(prd_id)

    # Unique label keeps different PRDs separate
    label = f"prd-{prd_id}"

    # Filter name must stay the same: the code finds old filters by this name
    filter_name = f"PRD {prd_id} Scrum Filter"

    # Board name = problem title + short PRD id (fallback to old name)
    title = (board_title or "").strip()
    if title:
        board_name = f"{title} ({prd_id[-6:]})"[:200]
    else:
        board_name = f"PM Automation - {prd_id[-6:]} Scrum"

    jql = (
        f'project = "{PROJECT_KEY}" '
        f'AND labels = "{label}" '
        "ORDER BY Rank ASC"
    )

    # Reuse a previously saved filter
    if saved_filter_id:
        filter_id = int(saved_filter_id)
        existing = jira_request("GET", f"/rest/api/3/filter/{filter_id}")
        if existing.get("jql") != jql:
            raise ValueError("Saved Jira filter has incorrect JQL")
    else:
        filters = jira_request("GET", "/rest/api/3/filter/my")
        matches = [item for item in filters if item.get("name") == filter_name]

        if matches:
            filter_id = int(matches[0]["id"])
            existing = jira_request("GET", f"/rest/api/3/filter/{filter_id}")
            if existing.get("jql") != jql:
                raise ValueError("Existing Jira filter has incorrect JQL")
        else:
            created = jira_request(
                "POST",
                "/rest/api/3/filter",
                {"name": filter_name, "description": f"PRD {prd_id} issues", "jql": jql},
            )
            filter_id = int(created["id"])

    # Find boards already using this filter
    board_result = jira_request("GET", f"/rest/agile/1.0/board/filter/{filter_id}")

    if isinstance(board_result, list):
        existing_boards = board_result
    elif "values" in board_result:
        existing_boards = board_result["values"]
    elif board_result.get("id"):
        existing_boards = [board_result]
    else:
        existing_boards = []

    # Reuse board instead of creating duplicates
    if existing_boards:
        if len(existing_boards) > 1:
            raise ValueError(
                "Multiple boards use this filter. Please resolve the duplicate boards."
            )
        board_id = int(existing_boards[0]["id"])
        board = jira_request("GET", f"/rest/agile/1.0/board/{board_id}")
        if board["type"] != "scrum":
            raise ValueError("Existing board is not Scrum")
        board_name = board["name"]

    elif saved_board_id:
        raise ValueError("Saved Jira board was not found for this filter")

    else:
        board = jira_request(
            "POST",
            "/rest/agile/1.0/board",
            {
                "name": board_name,
                "type": "scrum",
                "filterId": filter_id,
                "location": {"type": "project", "projectKeyOrId": PROJECT_KEY},
            },
        )
        board_id = int(board["id"])

    return {
        "board_id": board_id,
        "board_name": board_name,
        "filter_id": filter_id,
        "label": label,
        "project_key": PROJECT_KEY,
    }


# ---------------------------------------------------------------------------
# NEW mode: one Jira project (space) per PRD
# ---------------------------------------------------------------------------

def _project_exists(key):
    try:
        jira_request("GET", f"/rest/api/3/project/{key}")
        return True
    except RuntimeError as exc:
        if "404" in str(exc):
            return False
        raise


def _make_project_key(title, prd_id):
    """
    Jira key rules: starts with a letter, only A-Z / 0-9, max 10 chars.
    Example: "Library Book Reservation App" -> "LBRA", then LBRA2, LBRA3... if taken.
    """
    words = re.findall(r"[A-Za-z]+", title or "")
    base = "".join(word[0] for word in words).upper()[:6]
    if len(base) < 2:
        base = ("P" + re.sub(r"[^A-Z]", "", (title or "").upper()))[:6]
    if len(base) < 2:
        base = "PRD"

    if not _project_exists(base):
        return base

    for number in range(2, 1000):
        key = f"{base}{number}"[:10]
        if not _project_exists(key):
            return key

    # Very unlikely fallback: use the end of the PRD id
    return f"P{re.sub(r'[^A-Z0-9]', '', str(prd_id).upper())[-8:]}"


def get_project_name(project_key):
    """Display name of a Jira project (space), e.g. 'Campus Event Registration App (842f46)'."""
    try:
        return jira_request("GET", f"/rest/api/3/project/{project_key}").get("name")
    except Exception:
        return None


def _find_project_board(project_key):
    result = jira_request(
        "GET",
        "/rest/agile/1.0/board",
        params={"projectKeyOrId": project_key, "type": "scrum"},
    )
    boards = result.get("values", [])
    return boards[0] if boards else None


def ensure_prd_project(prd_id, board_title=None, saved_project_key=None):
    """
    Creates a new company-managed Scrum project for this PRD (only once).
    Jira automatically creates the project's Scrum board, so it opens normally.
    Needs: the Jira user in .env must be a Jira admin.
    """
    prd_id = str(prd_id)
    label = f"prd-{prd_id}"
    title = (board_title or "").strip() or f"PRD {prd_id[-6:]}"

    project_name = f"{title} ({prd_id[-6:]})"[:80]

    if saved_project_key and _project_exists(saved_project_key):
        project_key = saved_project_key
        project_name = get_project_name(project_key) or project_name
    else:
        me = jira_request("GET", "/rest/api/3/myself")
        project_key = _make_project_key(title, prd_id)

        jira_request(
            "POST",
            "/rest/api/3/project",
            {
                "key": project_key,
                "name": project_name,
                "description": f"Created by ProductPilot for PRD {prd_id}",
                "projectTypeKey": "software",
                "projectTemplateKey": SCRUM_TEMPLATE,
                "leadAccountId": me["accountId"],
                "assigneeType": "UNASSIGNED",
            },
        )

    board = _find_project_board(project_key)
    if not board:
        raise ValueError(f"Jira did not create a Scrum board for project {project_key}")

    return {
        "board_id": int(board["id"]),
        "board_name": board.get("name"),
        "filter_id": None,
        "label": label,
        "project_key": project_key,
        "project_name": project_name,
    }


def _epic_name_field_id():
    """Finds the old 'Epic Name' custom field, if this Jira site still has it."""
    for field in jira_request("GET", "/rest/api/3/field"):
        if field.get("name") == "Epic Name":
            return field["id"]
    return None


def create_jira_epic(fr_id, title, description, label, project_key=None):
    payload = {
        "fields": {
            "project": {"key": project_key or PROJECT_KEY},
            "issuetype": {"name": "Epic"},
            "summary": f"[{fr_id}] {title}"[:255],
            "description": jira_description(description),
            "labels": [label],
        }
    }
    try:
        return jira_request("POST", "/rest/api/3/issue", payload)
    except RuntimeError as exc:
        # Some company-managed projects still require the "Epic Name" field
        if "Epic Name" not in str(exc) and "customfield" not in str(exc):
            raise
        field_id = _epic_name_field_id()
        if not field_id:
            raise
        payload["fields"][field_id] = str(title)[:255]
        return jira_request("POST", "/rest/api/3/issue", payload)


def create_jira_story(title, description, epic_key, label, project_key=None):
    payload = {
        "fields": {
            "project": {"key": project_key or PROJECT_KEY},
            "issuetype": {"name": "Story"},
            "summary": str(title)[:255],
            "description": jira_description(description),
            "parent": {"key": epic_key},
            "labels": [label],
        }
    }
    return jira_request("POST", "/rest/api/3/issue", payload)


# ---------------------------------------------------------------------------
# Sprints
# ---------------------------------------------------------------------------

def _jira_datetime(value):
    """Jira Agile API date format, e.g. 2026-12-16T10:00:00.000+0000"""
    return value.strftime("%Y-%m-%dT%H:%M:%S.000+0000")


def create_jira_sprint(board_id, name, goal="", days=14):
    """Creates a future sprint on the given Scrum board."""
    start = datetime.now(timezone.utc)
    end = start + timedelta(days=days)

    return jira_request(
        "POST",
        "/rest/agile/1.0/sprint",
        {
            "name": str(name)[:30],  # Jira allows max 30 characters
            "originBoardId": int(board_id),
            "goal": str(goal or "")[:255],
            "startDate": _jira_datetime(start),
            "endDate": _jira_datetime(end),
        },
    )


def find_open_sprint(board_id):
    """
    Returns an existing future (not started) sprint on the board, if any.
    New company-managed Scrum projects come with an empty "<KEY> Sprint 1",
    so we reuse it instead of creating a second sprint.
    """
    result = jira_request(
        "GET",
        f"/rest/agile/1.0/board/{int(board_id)}/sprint",
        params={"state": "future"},
    )
    sprints = result.get("values", [])
    return sprints[0] if sprints else None


def get_jira_sprint(sprint_id):
    return jira_request("GET", f"/rest/agile/1.0/sprint/{int(sprint_id)}")


def move_issues_to_sprint(sprint_id, issue_keys):
    """Moves issues into a sprint (Jira accepts max 50 per call)."""
    issue_keys = [key for key in issue_keys if key]
    for start in range(0, len(issue_keys), 50):
        jira_request(
            "POST",
            f"/rest/agile/1.0/sprint/{int(sprint_id)}/issue",
            {"issues": issue_keys[start:start + 50]},
        )


def start_jira_sprint(sprint_id, days=14):
    """Changes a future sprint to active (started)."""
    start = datetime.now(timezone.utc)
    end = start + timedelta(days=days)

    return jira_request(
        "POST",
        f"/rest/agile/1.0/sprint/{int(sprint_id)}",
        {
            "state": "active",
            "startDate": _jira_datetime(start),
            "endDate": _jira_datetime(end),
        },
    )



# ---------------------------------------------------------------------------
# Users + assignment (AI assignment agent)
# ---------------------------------------------------------------------------

def search_jira_users(query):
    """Finds Jira users by email or name. Returns [{accountId, displayName, emailAddress}]."""
    users = jira_request("GET", "/rest/api/3/user/search", params={"query": query, "maxResults": 20})
    return [
        {
            "accountId": user.get("accountId"),
            "displayName": user.get("displayName"),
            "emailAddress": user.get("emailAddress", ""),
        }
        for user in users
        if user.get("accountType") == "atlassian" and user.get("active", True)
    ]


def add_user_to_project(project_key, account_id):
    """
    Adds a user to the project's member role so they can be assigned.
    Ignores errors (user may already have access through the default permissions).
    """
    try:
        roles = jira_request("GET", f"/rest/api/3/project/{project_key}/role")
    except Exception:
        return False

    for wanted in ("Member", "Developers", "Administrators"):
        url = roles.get(wanted)
        if not url:
            continue
        role_id = url.rstrip("/").split("/")[-1]
        try:
            jira_request(
                "POST",
                f"/rest/api/3/project/{project_key}/role/{role_id}",
                {"user": [account_id]},
            )
            return True
        except RuntimeError as exc:
            # 400 "already a member" is fine
            if "already" in str(exc).lower():
                return True
    return False


def assign_jira_issue(issue_key, account_id, project_key=None):
    """Sets the assignee of a Jira issue. Tries once more after adding the user to the project."""
    try:
        return jira_request("PUT", f"/rest/api/3/issue/{issue_key}/assignee", {"accountId": account_id})
    except RuntimeError as exc:
        if project_key and ("400" in str(exc) or "403" in str(exc)):
            if add_user_to_project(project_key, account_id):
                return jira_request("PUT", f"/rest/api/3/issue/{issue_key}/assignee", {"accountId": account_id})
        raise


def count_open_issues(account_id):
    """How many not-done Jira issues this user already has (current workload). 0 on error."""
    try:
        result = jira_request(
            "GET",
            "/rest/api/3/search/jql",
            params={
                "jql": f'assignee = "{account_id}" AND statusCategory != Done',
                "maxResults": 100,
                "fields": "key",
            },
        )
        return len(result.get("issues", []))
    except Exception:
        return 0



# ---------------------------------------------------------------------------
# Comments (AI comment agent)
# ---------------------------------------------------------------------------

# Every reply posted by the agent starts with this, so the agent never answers itself
BOT_MARKER = "🤖 ProductPilot AI"


def adf_to_text(node):
    """Turns Jira ADF (comment body) into plain text."""
    if node is None:
        return ""
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return "".join(adf_to_text(n) for n in node)
    kind = node.get("type")
    if kind == "text":
        return node.get("text", "")
    if kind == "mention":
        return node.get("attrs", {}).get("text", "@someone")
    if kind == "hardBreak":
        return "\n"
    inner = adf_to_text(node.get("content", []))
    if kind in ("paragraph", "heading", "listItem", "codeBlock", "blockquote"):
        return inner.strip() + "\n"
    return inner


def text_to_adf(text):
    """Plain text (with blank lines) -> ADF with one paragraph per block."""
    blocks = [b.strip() for b in str(text or "").split("\n") if b.strip()] or ["-"]
    return {
        "type": "doc",
        "version": 1,
        "content": [
            {"type": "paragraph", "content": [{"type": "text", "text": block[:5000]}]}
            for block in blocks
        ],
    }


def find_recently_commented_issues(project_key, days=7, max_results=50):
    """Issue keys + summaries in a project that were updated in the last N days."""
    result = jira_request(
        "GET",
        "/rest/api/3/search/jql",
        params={
            "jql": f'project = "{project_key}" AND updated >= -{int(days)}d ORDER BY updated DESC',
            "maxResults": max_results,
            "fields": "summary",
        },
    )
    return [
        {"key": issue["key"], "summary": issue.get("fields", {}).get("summary", "")}
        for issue in result.get("issues", [])
    ]


def get_issue_comments(issue_key, max_results=50):
    """Comments of one issue, oldest first: [{id, author_name, author_account_id, text, created}]."""
    result = jira_request(
        "GET",
        f"/rest/api/3/issue/{issue_key}/comment",
        params={"maxResults": max_results, "orderBy": "created"},
    )
    comments = []
    for c in result.get("comments", []):
        author = c.get("author") or {}
        comments.append(
            {
                "id": str(c.get("id")),
                "author_name": author.get("displayName", ""),
                "author_account_id": author.get("accountId", ""),
                "text": adf_to_text(c.get("body")).strip(),
                "created": c.get("created", ""),
            }
        )
    return comments


def add_issue_comment(issue_key, text, reply_to=None):
    """
    Posts a comment on a Jira issue. Returns the new comment (with id).
    reply_to = id of an existing comment: the new one is posted as a reply under it.
    Jira accepts "parentId" for this but does not document it, so if Jira rejects it
    we post a normal comment and the text is never lost.
    """
    path = f"/rest/api/3/issue/{issue_key}/comment"
    body = {"body": text_to_adf(text)}
    if reply_to:
        parent = str(reply_to)
        try:
            # Jira threads have one level: a reply to a reply goes under the first comment
            parent = str(jira_request("GET", f"{path}/{parent}").get("parentId") or parent)
        except RuntimeError:
            parent = ""   # the comment was deleted
        for parent_id in ([int(parent), parent] if parent.isdigit() else []):
            try:
                created = jira_request("POST", path, {**body, "parentId": parent_id})
                if not created.get("parentId"):
                    print(f"[jira] {issue_key}: Jira did not confirm the reply position (parentId)")
                return created
            except RuntimeError as exc:
                if "error 400" not in str(exc):
                    raise
        print(f"[jira] {issue_key}: could not post as a reply, posting a normal comment")
    return jira_request("POST", path, body)


# ---------------------------------------------------------------------------
# Sprint report
# ---------------------------------------------------------------------------

def get_active_sprint(board_id):
    """The active sprint of a board, or None."""
    result = jira_request(
        "GET", f"/rest/agile/1.0/board/{int(board_id)}/sprint", params={"state": "active"}
    )
    sprints = result.get("values", [])
    return sprints[0] if sprints else None


def get_sprint_issues(sprint_id):
    """Issues in a sprint: [{key, summary, status, status_category, assignee, updated, type}]."""
    issues, start = [], 0
    while True:
        result = jira_request(
            "GET",
            f"/rest/agile/1.0/sprint/{int(sprint_id)}/issue",
            params={
                "startAt": start,
                "maxResults": 100,
                "fields": "summary,status,assignee,updated,issuetype",
            },
        )
        for issue in result.get("issues", []):
            fields = issue.get("fields", {})
            status = fields.get("status") or {}
            issues.append(
                {
                    "key": issue["key"],
                    "summary": fields.get("summary", ""),
                    "status": status.get("name", ""),
                    # new = To Do, indeterminate = In Progress, done = Done
                    "status_category": (status.get("statusCategory") or {}).get("key", "new"),
                    "assignee": (fields.get("assignee") or {}).get("displayName"),
                    "updated": fields.get("updated", ""),
                    "type": (fields.get("issuetype") or {}).get("name", ""),
                }
            )
        start += len(result.get("issues", []))
        if not result.get("issues") or start >= result.get("total", 0):
            break
    return issues



# ---------------------------------------------------------------------------
# Developer email notifications
# ---------------------------------------------------------------------------

def search_issues(jql, max_results=100):
    """Issues for a JQL: [{key, summary, type, status, status_category, assignee_id, assignee_name, created, updated}]."""
    issues, token = [], None
    while True:
        params = {
            "jql": jql,
            "maxResults": 100,
            "fields": "summary,issuetype,status,assignee,created,updated",
        }
        if token:
            params["nextPageToken"] = token
        result = jira_request("GET", "/rest/api/3/search/jql", params=params)
        for issue in result.get("issues", []):
            f = issue.get("fields", {})
            status = f.get("status") or {}
            assignee = f.get("assignee") or {}
            issues.append(
                {
                    "key": issue["key"],
                    "summary": f.get("summary", ""),
                    "type": (f.get("issuetype") or {}).get("name", ""),
                    "status": status.get("name", ""),
                    "status_category": (status.get("statusCategory") or {}).get("key", "new"),
                    "assignee_id": assignee.get("accountId"),
                    "assignee_name": assignee.get("displayName"),
                    "created": f.get("created", ""),
                    "updated": f.get("updated", ""),
                }
            )
        token = result.get("nextPageToken")
        if not token or result.get("isLast", True) or len(issues) >= max_results:
            break
    return issues[:max_results]


def get_issue(issue_key):
    found = search_issues(f'key = "{issue_key}"', max_results=1)
    return found[0] if found else None


def get_issue_description(issue_key):
    """Description of one issue as plain text ("" if it is empty)."""
    issue = jira_request("GET", f"/rest/api/3/issue/{issue_key}", params={"fields": "description"})
    return adf_to_text((issue.get("fields") or {}).get("description")).strip()


def issue_link(issue_key):
    return f"{BASE_URL}/browse/{issue_key}" if BASE_URL else issue_key
