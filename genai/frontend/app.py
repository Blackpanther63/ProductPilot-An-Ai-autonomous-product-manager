"""
ProductPilot - Streamlit frontend for the Autonomous AI Product Manager backend.

Flow:
  1. Problem statement  -> POST /prds/generate
  2. PRD view           -> GET  /prds/{prd_id}       + POST /prds/tech-stack
  3. Tech stack review  -> GET  /tech-stacks/{id}     + POST /tech-stacks/review
  4. Stories + Jira     -> POST /prds/stories         + GET  /prds/{prd_id}/stories

Run (backend must already be running on http://127.0.0.1:8000):
  uv run streamlit run frontend/app.py
"""

import re

import requests
import streamlit as st


# ----------------------------------------------------------------------------
# Page setup
# ----------------------------------------------------------------------------

st.set_page_config(
    page_title="ProductPilot",
    page_icon="🧭",
    layout="wide",
)

PAGES = [
    "1. Problem Statement",
    "2. PRD",
    "3. Tech Stack Review",
    "4. Stories & Jira",
]

PRIORITY_LABELS = {1: "Must Have", 2: "Should Have", 3: "Could Have"}

# Session state defaults (kept between reruns)
for key, default in {
    "page": PAGES[0],
    "prd_id": "",
    "stack_id": "",
    "backend_url": "http://127.0.0.1:8000",
    "jira_url": "",
}.items():
    if key not in st.session_state:
        st.session_state[key] = default


# Streamlit does not allow changing a widget's value (page, prd_id, stack_id)
# after that widget is drawn. So we store the change in "_pending", rerun,
# and apply it at the top of the next run, before any widget is drawn.
if "_pending" in st.session_state:
    for key, value in st.session_state.pop("_pending").items():
        st.session_state[key] = value


def go_to(page_index: int | None = None, flash: tuple | None = None, **values):
    """Change page and/or prd_id / stack_id, then redraw the app."""
    pending = dict(values)
    if page_index is not None:
        pending["page"] = PAGES[page_index]
    if flash:
        pending["_flash"] = flash  # (kind, message) shown once after rerun
    st.session_state["_pending"] = pending
    st.rerun()


def show_flash():
    """Shows a one-time message saved before the last rerun."""
    flash = st.session_state.pop("_flash", None)
    if flash:
        kind, message = flash
        getattr(st, kind)(message)


# ----------------------------------------------------------------------------
# Backend helper
# ----------------------------------------------------------------------------

def call_api(method: str, path: str, json_body=None, timeout: int = 120):
    """
    Calls the FastAPI backend.
    Returns (status_code, data). status_code is None if the backend is not reachable.
    """
    url = st.session_state.backend_url.rstrip("/") + path
    try:
        response = requests.request(method, url, json=json_body, timeout=timeout)
    except requests.exceptions.ConnectionError:
        return None, "Could not connect to the backend. Is uvicorn running?"
    except requests.exceptions.Timeout:
        return None, f"Request did not finish in {timeout} seconds (timeout)."

    try:
        data = response.json()
    except ValueError:
        data = response.text

    return response.status_code, data


def error_text(data) -> str:
    """Pulls a readable error message out of a FastAPI error response."""
    if isinstance(data, dict) and "detail" in data:
        detail = data["detail"]
        if isinstance(detail, list):  # Pydantic validation errors
            return "; ".join(
                f"{'.'.join(str(p) for p in err.get('loc', []))}: {err.get('msg')}"
                for err in detail
            )
        return str(detail)
    return str(data)


def jira_link(key: str | None) -> str:
    """Markdown link to a Jira issue, or plain text if Jira URL is not set."""
    if not key:
        return "_not synced_"
    base = st.session_state.jira_url.strip().rstrip("/")
    if base:
        return f"[{key}]({base}/browse/{key})"
    return f"`{key}`"


# ----------------------------------------------------------------------------
# Sidebar
# ----------------------------------------------------------------------------

with st.sidebar:
    st.title("🧭 ProductPilot")
    st.caption("Autonomous AI Product Manager")

    st.radio("Steps", PAGES, key="page")

    st.divider()
    st.subheader("Current run")
    st.text_input("PRD ID", key="prd_id")
    st.text_input("Tech Stack ID", key="stack_id")
    st.caption("To open an older PRD, paste its IDs here.")

    if st.button("🔄 Start new product"):
        go_to(0, prd_id="", stack_id="")

    st.divider()
    st.subheader("Settings")
    st.text_input("Backend URL", key="backend_url")
    st.text_input(
        "Jira site URL (for links)",
        key="jira_url",
        placeholder="https://your-site.atlassian.net",
    )

    if st.button("Check backend health"):
        code, data = call_api("GET", "/health", timeout=15)
        if code == 200:
            st.success("Backend + MongoDB connected ✅")
        else:
            st.error(error_text(data))


# ----------------------------------------------------------------------------
# Step 1: Problem statement
# ----------------------------------------------------------------------------

def page_problem():
    st.header("1. Problem Statement")
    st.write(
        "Enter your product title and problem statement. "
        "The AI will generate a PRD and create a Jira board with Epics."
    )

    with st.form("problem_form"):
        title = st.text_input(
            "Product title",
            max_chars=200,
            placeholder="e.g. Hostel Mess Feedback App",
        )
        text = st.text_area(
            "Problem statement",
            height=220,
            placeholder="Describe the problem, the users, and what they need...",
        )
        submitted = st.form_submit_button("🚀 Generate PRD", type="primary")

    if not submitted:
        return

    if not title.strip() or len(text.strip()) < 10:
        st.warning("Please enter a title and a problem statement of at least 10 characters.")
        return

    with st.spinner("Generating PRD and creating Jira Epics... (1-3 min)"):
        code, data = call_api(
            "POST",
            "/prds/generate",
            {"title": title.strip(), "text": text.strip()},
            timeout=600,
        )

    if code == 201:
        message = "PRD generated ✅"
        if data.get("jira_board_name"):
            message += (
                f" Jira board: {data['jira_board_name']} "
                f"(ID {data.get('jira_board_id')})"
            )
        go_to(1, flash=("success", message), prd_id=data["prd_id"], stack_id="")

    elif code == 502:
        # PRD is saved, only Jira sync failed. Try to pick the PRD ID from the message.
        message = error_text(data)
        match = re.search(r"PRD ([0-9a-f]{24})", message)
        if match:
            go_to(
                1,
                flash=(
                    "warning",
                    "The PRD was saved in MongoDB, but Jira sync failed. "
                    "Check the backend terminal for the error (Jira .env values).",
                ),
                prd_id=match.group(1),
                stack_id="",
            )
        st.error(message)
    else:
        st.error(f"PRD generation failed: {error_text(data)}")


# ----------------------------------------------------------------------------
# Step 2: PRD view
# ----------------------------------------------------------------------------

def load_prd(prd_id: str):
    code, data = call_api("GET", f"/prds/{prd_id}", timeout=30)
    if code != 200:
        st.error(f"Could not load PRD: {error_text(data)}")
        return None
    return data


def show_jira_info(prd: dict):
    """Shows the Jira board name / ID and the FR -> Epic mapping of this PRD."""
    if "jira_board_id" not in prd:
        st.info(
            "To show the Jira board name and ID, update the backend file "
            "app/api/prds.py (Jira fields in GET /prds/{id})."
        )
        return

    with st.container(border=True):
        st.markdown("#### 🗂️ Jira")
        c1, c2, c3 = st.columns(3)
        c1.markdown(f"**Board name**  \n{prd.get('jira_board_name') or '-'}")
        c2.markdown(f"**Board ID**  \n{prd.get('jira_board_id') or '-'}")
        c3.markdown(f"**Sync status**  \n{prd.get('jira_sync_status') or '-'}")

        base = st.session_state.jira_url.strip().rstrip("/")
        if base and prd.get("jira_board_id"):
            st.markdown(
                f"[Open board]({base}/secure/RapidBoard.jspa?rapidView={prd['jira_board_id']})"
            )
        if prd.get("jira_label"):
            st.caption(f"Jira label: `{prd['jira_label']}`")
        if prd.get("jira_sync_error"):
            st.error(f"Jira sync error: {prd['jira_sync_error']}")

        epics = prd.get("jira_epics") or {}
        if epics:
            st.markdown("**Epics (one Epic per FR)**")
            for fr_id, epic in epics.items():
                st.markdown(f"- {fr_id}: {epic.get('title', '')} → {jira_link(epic.get('jira_key'))}")


def show_list(title: str, items):
    if items:
        st.markdown(f"**{title}**")
        for item in items:
            st.markdown(f"- {item}")


def page_prd():
    st.header("2. Product Requirements Document")

    prd_id = st.session_state.prd_id.strip()
    if not prd_id:
        st.info("Generate a PRD in Step 1 first, or paste a PRD ID in the sidebar.")
        return

    prd = load_prd(prd_id)
    if not prd:
        return

    content = prd.get("content", {})
    st.caption(f"PRD ID: `{prd['id']}` · status: {prd.get('status')}")

    show_jira_info(prd)

    st.subheader("Overview")
    st.write(content.get("overview", ""))

    col1, col2, col3 = st.columns(3)
    with col1:
        show_list("🎯 Goals", content.get("goals"))
    with col2:
        show_list("👥 Target users", content.get("target_users"))
    with col3:
        show_list("📈 Success metrics", content.get("success_metrics"))

    st.subheader("Functional Requirements (har FR = ek Jira Epic)")
    frs = content.get("functional_requirements", [])
    if frs:
        st.dataframe(
            [
                {
                    "ID": fr.get("id"),
                    "Title": fr.get("title"),
                    "Priority": fr.get("priority"),
                    "Status": fr.get("status"),
                    "Description": fr.get("description"),
                }
                for fr in frs
            ],
            width="stretch",
            hide_index=True,
        )

    st.subheader("Non-Functional Requirements")
    nfrs = content.get("non_functional_requirements", [])
    if nfrs:
        st.dataframe(
            [
                {
                    "ID": nfr.get("id"),
                    "Title": nfr.get("title"),
                    "Status": nfr.get("status"),
                    "Description": nfr.get("description"),
                }
                for nfr in nfrs
            ],
            width="stretch",
            hide_index=True,
        )

    with st.expander("Out of scope, assumptions, open questions"):
        show_list("Out of scope", content.get("out_of_scope"))
        show_list("Assumptions", content.get("assumptions"))
        show_list("Open questions", content.get("open_questions"))

    st.divider()

    if st.session_state.stack_id.strip():
        st.success("A tech stack has already been generated for this PRD.")
        if st.button("➡️ Go to Tech Stack Review", type="primary"):
            go_to(2)
        return

    if st.button("🛠️ Generate Tech Stack", type="primary"):
        with st.spinner("Generating tech stack..."):
            code, data = call_api(
                "POST", "/prds/tech-stack", {"prd_id": prd_id}, timeout=300
            )

        if code == 201:
            go_to(2, stack_id=data["tech_stack_id"])
        elif code == 409:
            st.warning(
                "A tech stack already exists for this PRD. "
                "Paste its Tech Stack ID in the sidebar (from the MongoDB tech_stacks collection)."
            )
        else:
            st.error(f"Tech stack failed: {error_text(data)}")


# ----------------------------------------------------------------------------
# Step 3: Tech stack review
# ----------------------------------------------------------------------------

STATUS_BADGE = {
    "approved": "🟢 Approved",
    "pending": "🟡 Pending",
    "rejected": "🔴 Rejected",
}


def page_stack():
    st.header("3. Tech Stack Review")

    stack_id = st.session_state.stack_id.strip()
    if not stack_id:
        st.info("Generate a tech stack in Step 2 first, or paste a Tech Stack ID in the sidebar.")
        return

    code, stack = call_api("GET", f"/tech-stacks/{stack_id}", timeout=30)
    if code != 200:
        st.error(f"Could not load tech stack: {error_text(stack)}")
        return

    # If the user only pasted a stack ID, fill the PRD ID from it
    if not st.session_state.prd_id.strip():
        go_to(prd_id=stack["prd_id"])

    items = stack.get("items", [])
    pending = [item for item in items if item.get("status") == "pending"]

    st.caption(
        f"Tech Stack ID: `{stack['id']}` · overall status: **{stack['status']}** · "
        f"pending: {len(pending)} / {len(items)}"
    )

    if stack["status"] == "approved":
        st.success("All components are approved ✅ You can now generate stories.")
        for item in items:
            st.markdown(
                f"- **{item.get('component_name', item['component'])}**: {item['technology']}"
            )
        if st.button("➡️ Go to Stories", type="primary"):
            go_to(3)
        return

    st.write(
        "**Approve** or **Reject** each component. A comment is required when rejecting, "
        "and a new option will be suggested that needs to be reviewed again."
    )

    decisions = {}

    for item in items:
        component = item["component"]
        name = item.get("component_name") or component

        with st.container(border=True):
            left, right = st.columns([3, 2])

            with left:
                st.markdown(f"#### {name}")
                st.markdown(f"**{item['technology']}**  ·  {STATUS_BADGE.get(item['status'], item['status'])}")
                st.caption(item.get("reason", ""))
                if item.get("last_rejected_technology"):
                    st.caption(
                        f"Previously rejected: {item['last_rejected_technology']} "
                        f"({item.get('last_rejection_comment') or ''})"
                    )

            with right:
                if item["status"] == "pending":
                    choice = st.radio(
                        "Decision",
                        ["Approve", "Reject"],
                        key=f"decision_{stack_id}_{component}",
                        horizontal=True,
                    )
                    comment = ""
                    if choice == "Reject":
                        comment = st.text_area(
                            "Why are you rejecting it? What do you suggest?",
                            key=f"comment_{stack_id}_{component}",
                            placeholder="e.g. Use PostgreSQL, the team knows SQL",
                            height=80,
                        )
                    decisions[component] = (choice, comment)
                else:
                    st.write("✔️ Reviewed")

    if not decisions:
        return

    col1, col2 = st.columns(2)
    submit = col1.button("✅ Submit review", type="primary")
    approve_all = col2.button("Approve all pending")

    if not (submit or approve_all):
        return

    body_decisions = []
    for component, (choice, comment) in decisions.items():
        if approve_all or choice == "Approve":
            body_decisions.append({"component": component, "decision": "approved"})
        else:
            if not comment.strip():
                st.warning(f"Please add a comment to reject '{component}'.")
                return
            body_decisions.append(
                {"component": component, "decision": "rejected", "comment": comment.strip()}
            )

    with st.spinner("Saving review..."):
        code, data = call_api(
            "POST",
            "/tech-stacks/review",
            {"stack_id": stack_id, "decisions": body_decisions},
            timeout=300,
        )

    if code == 200:
        if data.get("status") == "approved":
            go_to(3, flash=("success", "Tech stack approved ✅"))
        go_to(flash=("info", "Review saved. Please review the new suggestions."))
    else:
        st.error(f"Review failed: {error_text(data)}")


# ----------------------------------------------------------------------------
# Step 4: Stories grouped by Epic, with Jira links
# ----------------------------------------------------------------------------

def epic_titles_from_prd(prd: dict | None, stories: list) -> dict:
    """
    Builds {epic_key: "FR-1 - Title"} using the PRD's functional requirements.
    A story that covers exactly one FR sits under that FR's Epic; the rest go
    to the TECH-NFR Epic (same rule as jira_sync_service.py).
    """
    fr_titles = {}
    if prd:
        for fr in prd.get("content", {}).get("functional_requirements", []):
            fr_titles[fr.get("id")] = fr.get("title")

    names = {}
    for story in stories:
        epic_key = story.get("jira_epic_key")
        if not epic_key or epic_key in names:
            continue
        frs = sorted({c for c in story.get("covers", []) if c in fr_titles})
        if len(frs) == 1:
            names[epic_key] = f"{frs[0]} - {fr_titles[frs[0]]}"
        else:
            names[epic_key] = "TECH-NFR - Technical and Non-Functional Requirements"
    return names


def page_stories():
    st.header("4. User Stories & Jira")

    prd_id = st.session_state.prd_id.strip()
    if not prd_id:
        st.info("Generate a PRD first, or paste a PRD ID in the sidebar.")
        return

    code, data = call_api("GET", f"/prds/{prd_id}/stories", timeout=30)
    if code != 200:
        st.error(f"Could not load stories: {error_text(data)}")
        return

    stories = data.get("stories", [])

    if not stories:
        st.write(
            "This PRD has no stories yet. Once the tech stack is approved, "
            "generate stories. They will also be created in the Jira backlog under their Epics."
        )
        st.caption("This can take 2-4 minutes because of the Groq free-tier rate limit. Please keep this page open.")

        if st.button("📝 Generate Stories", type="primary"):
            with st.spinner("Generating stories and creating them in Jira... (2-4 min)"):
                code, result = call_api(
                    "POST", "/prds/stories", {"prd_id": prd_id}, timeout=900
                )
            if code == 200:
                go_to(flash=("success", f"{result['stories_created']} stories created ✅"))
            elif code == 409:
                st.warning(error_text(result))
            elif code is None:
                st.warning(
                    f"{result} The backend may still be working. "
                    "Refresh the page in 1-2 minutes."
                )
            else:
                st.error(f"Story generation failed: {error_text(result)}")
        return

    synced = sum(1 for s in stories if s.get("jira_issue_key"))
    epics = {s.get("jira_epic_key") for s in stories if s.get("jira_epic_key")}

    m1, m2, m3 = st.columns(3)
    m1.metric("Stories", len(stories))
    m2.metric("Synced to Jira", f"{synced} / {len(stories)}")
    m3.metric("Epics", len(epics))

    if not st.session_state.jira_url.strip():
        st.caption("Tip: add your Jira site URL in the sidebar to make issue keys clickable.")

    prd = load_prd(prd_id)
    epic_names = epic_titles_from_prd(prd, stories)

    # Group stories by their Jira Epic
    groups: dict[str, list] = {}
    for story in stories:
        groups.setdefault(story.get("jira_epic_key") or "Not synced", []).append(story)

    for epic_key, epic_stories in groups.items():
        title = epic_names.get(epic_key, "Not synced to Jira")
        st.subheader(f"📦 {title}")
        if epic_key != "Not synced":
            st.markdown(f"Epic: {jira_link(epic_key)} · {len(epic_stories)} stories")

        for story in epic_stories:
            priority = PRIORITY_LABELS.get(story.get("priority"), story.get("priority"))
            header = f"{story.get('jira_issue_key') or '—'} · {story['title']} · {priority}"
            with st.expander(header):
                st.markdown(f"**Jira:** {jira_link(story.get('jira_issue_key'))}")
                st.write(story.get("description", ""))
                st.markdown(f"**Covers:** {', '.join(story.get('covers', [])) or '-'}")
                if story.get("depends_on"):
                    st.markdown(f"**Depends on:** {', '.join(story['depends_on'])}")
                st.markdown("**Definition of Done**")
                for line in (story.get("definition_of_done") or "").splitlines():
                    if line.strip():
                        st.markdown(f"- {line.strip()}")


# ----------------------------------------------------------------------------
# Router
# ----------------------------------------------------------------------------

# Top navigation buttons (same as the sidebar steps)
nav_cols = st.columns(4)
nav_labels = ["📝 Problem", "📄 PRD", "🛠️ Tech Stack", "📦 Stories"]
for index, (col, label) in enumerate(zip(nav_cols, nav_labels)):
    is_current = st.session_state.page == PAGES[index]
    if col.button(
        label,
        key=f"nav_{index}",
        type="primary" if is_current else "secondary",
        width="stretch",
    ):
        go_to(index)

show_flash()

page = st.session_state.page
if page == PAGES[0]:
    page_problem()
elif page == PAGES[1]:
    page_prd()
elif page == PAGES[2]:
    page_stack()
else:
    page_stories()
