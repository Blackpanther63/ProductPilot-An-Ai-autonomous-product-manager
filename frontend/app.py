"""
ProductPilot - Streamlit frontend for the Autonomous AI Product Manager backend.

Flow:
  1. Problem statement  -> POST /prds/generate
  2. PRD view           -> GET  /prds/{prd_id}       + POST /prds/tech-stack
  3. Tech stack review  -> GET  /tech-stacks/{id}     + POST /tech-stacks/review
  4. Stories + Jira     -> POST /prds/stories         + GET  /prds/{prd_id}/stories
                           + POST /prds/{prd_id}/assign (AI assignment agent)
  5. Team               -> GET/POST/PUT/DELETE /team

Run (backend must already be running on http://127.0.0.1:8000):
  uv run streamlit run frontend/app.py
"""

import os
import re
from pathlib import Path

import requests
import streamlit as st

try:
    # Read JIRA_BASE_URL from the backend .env so Jira links work without typing it
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
except ImportError:
    pass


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
    "5. Team",
]

PRIORITY_LABELS = {1: "Must Have", 2: "Should Have", 3: "Could Have"}

# Session state defaults (kept between reruns)
for key, default in {
    "page": PAGES[0],
    "prd_id": "",
    "stack_id": "",
    "backend_url": "http://127.0.0.1:8000",
    "jira_url": os.getenv("JIRA_BASE_URL", ""),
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
                f" Jira project: {data.get('jira_project_name') or data.get('jira_project_key') or ''}, "
                f"board: {data['jira_board_name']} (ID {data.get('jira_board_id')})"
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


def board_url(prd: dict) -> str | None:
    """Link to the PRD's Jira board (needs the Jira site URL in Settings)."""
    base = st.session_state.jira_url.strip().rstrip("/")
    if not base or not prd.get("jira_board_id"):
        return None
    if prd.get("jira_project_key"):
        return f"{base}/jira/software/c/projects/{prd['jira_project_key']}/boards/{prd['jira_board_id']}"
    return f"{base}/secure/RapidBoard.jspa?rapidView={prd['jira_board_id']}"


def project_label(prd: dict) -> str:
    """e.g. 'Campus Event Registration App (842f46) · CERA'"""
    name = prd.get("jira_project_name")
    key = prd.get("jira_project_key")
    if name and key:
        return f"{name} · {key}"
    return name or key or "-"


def show_jira_header(prd: dict):
    """One-line Jira summary shown at the top of the Stories page."""
    if not prd or not prd.get("jira_board_id"):
        return
    link = board_url(prd)
    text = (
        f"🗂️ **Jira project:** {project_label(prd)}  ·  "
        f"**Board:** {prd.get('jira_board_name') or '-'} (ID {prd.get('jira_board_id')})"
    )
    if link:
        text += f"  ·  [Open board in Jira]({link})"
    st.info(text)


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
        c0, c1, c2, c3 = st.columns(4)
        c0.markdown(f"**Jira project**  \n{project_label(prd)}")
        c1.markdown(f"**Board name**  \n{prd.get('jira_board_name') or '-'}")
        c2.markdown(f"**Board ID**  \n{prd.get('jira_board_id') or '-'}")
        c3.markdown(f"**Sync status**  \n{prd.get('jira_sync_status') or '-'}")

        link = board_url(prd)
        if link:
            st.markdown(f"[Open board in Jira]({link})")
        if prd.get("jira_label"):
            st.caption(f"Jira label: `{prd['jira_label']}`")
        if prd.get("jira_sync_error"):
            st.error(f"Jira sync error: {prd['jira_sync_error']}")

        epics = prd.get("jira_epics") or {}
        if epics:
            st.markdown("**Epics (one Epic per FR)**")
            for fr_id, epic in epics.items():
                st.markdown(f"- {fr_id}: {epic.get('title', '')} → {jira_link(epic.get('jira_key'))}")


def pdf_download(prd_id: str, full: bool):
    """
    Two-step PDF download: first ask the backend to build the PDF,
    then show Streamlit's download button with the file bytes.
    """
    kind = "full" if full else "prd"
    cache_key = f"pdf_{kind}_{prd_id}"
    label = "Full report (PRD + Tech Stack + Stories)" if full else "PRD"

    if cache_key in st.session_state:
        file_name, data = st.session_state[cache_key]
        st.download_button(
            f"⬇️ Download {label} PDF",
            data=data,
            file_name=file_name,
            mime="application/pdf",
            key=f"download_{cache_key}",
        )
        return

    if st.button(f"📄 Create {label} PDF", key=f"make_{cache_key}"):
        url = (
            st.session_state.backend_url.rstrip("/")
            + f"/prds/{prd_id}/pdf"
            + ("?full=true" if full else "")
        )
        with st.spinner("Creating PDF..."):
            try:
                response = requests.get(url, timeout=120)
            except requests.exceptions.RequestException as exc:
                st.error(f"Could not reach the backend: {exc}")
                return

        if response.status_code != 200:
            try:
                st.error(f"PDF failed: {error_text(response.json())}")
            except ValueError:
                st.error(f"PDF failed: {response.text[:300]}")
            return

        match = re.search(r'filename="([^"]+)"', response.headers.get("content-disposition", ""))
        file_name = match.group(1) if match else f"{kind}.pdf"
        st.session_state[cache_key] = (file_name, response.content)
        st.rerun()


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

    pdf_download(prd_id, full=False)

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
        "**Approve** or **Reject** each component. When you reject, write what your team "
        "wants (e.g. \"our team only knows Python\"). The AI then updates the **whole stack** "
        "to match: the rejected part gets a new technology, and other parts change only "
        "if they conflict with your feedback. Changed parts must be reviewed again."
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
                        f"❌ You rejected: {item['last_rejected_technology']} "
                        f"(your feedback: {item.get('last_rejection_comment') or '-'})"
                    )
                if item.get("auto_updated") and item.get("status") == "pending":
                    st.info(
                        f"🔄 Auto-updated from **{item.get('previous_technology')}** "
                        f"to match your feedback. {item.get('change_note') or ''}"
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

    has_reject = any(d["decision"] == "rejected" for d in body_decisions)
    spinner_text = (
        "Saving review and updating the whole stack with your feedback... "
        "(can take 1-2 min because of the Groq rate limit)"
        if has_reject
        else "Saving review..."
    )
    with st.spinner(spinner_text):
        code, data = call_api(
            "POST",
            "/tech-stacks/review",
            {"stack_id": stack_id, "decisions": body_decisions},
            timeout=420,
        )

    if code == 200:
        if data.get("status") == "approved":
            go_to(3, flash=("success", "Tech stack approved ✅"))
        go_to(flash=("info", "Tech stack updated from your feedback. Please review the changed components (marked 🔄 or 🟡)."))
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


def show_sprint_box(prd_id: str):
    """Shows Sprint 1 of this PRD and a button to create / start it."""
    prd = load_prd(prd_id) or {}

    with st.container(border=True):
        st.markdown("#### 🏃 Sprint")

        if "jira_sprint_id" not in prd:
            st.caption("Update the backend (sprint-fix files) to see sprint details.")
            return

        state_badge = {
            "active": "🟢 Active (started)",
            "future": "🟡 Created, not started",
            "closed": "⚪ Closed",
        }

        if prd.get("jira_sprint_id"):
            c1, c2 = st.columns(2)
            c1.markdown(f"**Sprint**  \n{prd.get('jira_sprint_name') or '-'}")
            c2.markdown(
                f"**State**  \n{state_badge.get(prd.get('jira_sprint_state'), prd.get('jira_sprint_state') or '-')}"
            )
        else:
            st.write("No sprint yet for this PRD.")

        link = board_url(prd)
        if link:
            st.markdown(f"[Open board in Jira]({link})")

        if prd.get("jira_sprint_error"):
            st.warning(prd["jira_sprint_error"])

        if prd.get("jira_sprint_state") != "active":
            if st.button("🏃 Create & start sprint with these stories", key="sprint_button"):
                with st.spinner("Creating sprint in Jira..."):
                    code, data = call_api("POST", f"/prds/{prd_id}/sprint", timeout=180)
                if code == 200:
                    go_to(
                        flash=(
                            "success",
                            f"Sprint '{data.get('sprint_name')}' is {data.get('sprint_state')} "
                            f"with {data.get('issues_added')} stories ✅",
                        )
                    )
                else:
                    st.error(error_text(data))


def show_assign_box(prd_id: str, stories: list):
    """AI assignment agent: preview who gets which story, then apply to Jira."""
    assigned = sum(1 for s in stories if s.get("assignee_member_id"))

    with st.container(border=True):
        st.markdown("#### 🤖 AI Assignment Agent")

        if "assignee_name" not in (stories[0] if stories else {}):
            st.caption("Update the backend (assign-agent files) to use the assignment agent.")
            return

        code, team = call_api("GET", "/team", timeout=30)
        members = team.get("members", []) if code == 200 else []
        active = [m for m in members if m.get("active")]

        st.write(
            f"{assigned} / {len(stories)} stories assigned · {len(active)} active team members"
        )
        if not active:
            st.info("Add team members on the 👥 Team page first.")
            return

        only_new = st.checkbox(
            "Only unassigned stories", value=True, key="assign_only_new",
            help="Untick to re-plan all stories of this PRD.",
        )

        c1, c2 = st.columns(2)
        if c1.button("🔍 Preview assignment", key="assign_preview"):
            with st.spinner("AI is matching stories to skills and workload... (up to 2 min)"):
                code, data = call_api(
                    "POST", f"/prds/{prd_id}/assign",
                    {"dry_run": True, "only_unassigned": only_new}, timeout=400,
                )
            if code == 200:
                st.session_state["assign_plan_data"] = {"prd_id": prd_id, **data}
            else:
                st.error(error_text(data))

        if c2.button("⚡ Auto-assign now", key="assign_now"):
            with st.spinner("Assigning stories in Jira... (up to 2 min)"):
                code, data = call_api(
                    "POST", f"/prds/{prd_id}/assign",
                    {"dry_run": False, "only_unassigned": only_new}, timeout=400,
                )
            if code == 200:
                st.session_state.pop("assign_plan_data", None)
                go_to(flash=("success", assign_message(data)))
            else:
                st.error(error_text(data))

        preview = st.session_state.get("assign_plan_data")
        if not preview or preview.get("prd_id") != prd_id:
            return

        if not preview.get("plan"):
            st.info(preview.get("message") or "Nothing to assign.")
            return

        method = "Groq AI" if preview.get("method") == "llm" else "keyword matcher (AI was busy)"
        st.markdown(f"**Preview** (skill match by {method}). Change any assignee, then apply.")

        names = {m["id"]: m["name"] for m in active}
        ids = list(names)
        edited_plan = []
        for row in preview["plan"]:
            r1, r2 = st.columns([3, 2])
            r1.markdown(
                f"**{row.get('jira_issue_key') or '—'}** {row['story_title']}  \n"
                f"<small>{PRIORITY_LABELS.get(row.get('priority'), '')} · {row['story_points']} pts · {row['reason']}</small>",
                unsafe_allow_html=True,
            )
            default = ids.index(row["member_id"]) if row["member_id"] in ids else 0
            chosen = r2.selectbox(
                "Assignee", ids, index=default, format_func=lambda i: names[i],
                key=f"assign_sel_{row['story_id']}", label_visibility="collapsed",
            )
            edited_plan.append({
                "story_id": row["story_id"],
                "member_id": chosen,
                "story_points": row["story_points"],
                "reason": row["reason"] if chosen == row["member_id"] else "Changed by user",
            })

        st.markdown("**Workload after this plan** (story points)")
        for w in preview.get("workload", []):
            total = sum(p["story_points"] for p in edited_plan if p["member_id"] == w["member_id"]) + w["existing_points"]
            cap = max(w["capacity_points"], 1)
            st.progress(
                min(total / cap, 1.0),
                text=f"{w['name']}: {total} / {cap}" + (" ⚠️ over capacity" if total > cap else ""),
            )

        b1, b2 = st.columns(2)
        if b1.button("✅ Apply to Jira", type="primary", key="assign_apply"):
            with st.spinner("Saving and assigning in Jira..."):
                code, data = call_api(
                    "POST", f"/prds/{prd_id}/assign/apply",
                    {"plan": edited_plan, "method": preview.get("method") or "manual"}, timeout=300,
                )
            if code == 200:
                st.session_state.pop("assign_plan_data", None)
                go_to(flash=("success", assign_message(data)))
            else:
                st.error(error_text(data))
        if b2.button("Cancel", key="assign_cancel"):
            st.session_state.pop("assign_plan_data", None)
            st.rerun()


INTENT_BADGES = {
    "question": "❓ Question",
    "blocker": "🚧 Blocker",
    "update": "📢 Update",
    "thanks": "🙏 Thanks",
    "answered": "✔️ Already answered",
}


def show_comment_box(prd_id: str):
    """AI comment agent: reads Jira comments on this PRD's issues and drafts replies."""
    with st.container(border=True):
        st.markdown("#### 💬 AI Comment Agent")

        code, settings = call_api("GET", "/agent/settings", timeout=15)
        if code != 200:
            st.caption("Update the backend (comment-agent files) to use the comment agent.")
            return

        mode = "posts replies to Jira automatically" if settings.get("auto_post") else "drafts replies, you approve before posting"
        auto = (
            f"Auto-scan every {settings['interval_min']} min."
            if settings.get("interval_min")
            else "Auto-scan is off (scan with the button)."
        )
        st.caption(
            f"Reads new comments on this project's Jira issues and answers using the PRD, story and tech stack. "
            f"Mode: {mode}. {auto}"
        )

        if st.button("🔎 Scan Jira comments now", key="comments_scan"):
            with st.spinner("Reading Jira comments and writing replies... (Groq free tier, may take 1-2 min)"):
                code, data = call_api("POST", f"/prds/{prd_id}/comments/scan", timeout=600)
            if code == 200:
                msg = (
                    f"Checked {data['issues_checked']} recent issues · {data['new_comments']} new comments · "
                    f"{data['drafts']} drafts · {data['posted']} posted · "
                    f"{data['no_reply_needed']} need no reply"
                )
                if data.get("failed"):
                    msg += f" · {data['failed']} failed"
                go_to(flash=("success", msg + " ✅"))
            else:
                st.error(error_text(data))

        code, data = call_api("GET", f"/prds/{prd_id}/comments", timeout=30)
        if code != 200:
            st.error(error_text(data))
            return
        records = data.get("comments", [])
        drafts = [r for r in records if r["status"] in ("draft", "failed")]
        history = [r for r in records if r["status"] not in ("draft", "failed")]

        if not records:
            st.info("No comments seen yet. Write a question as a comment on a story in Jira, then press Scan.")
            return

        if not drafts:
            st.write("No replies waiting for approval.")

        for r in drafts:
            with st.container(border=True):
                badge = INTENT_BADGES.get(r["intent"], r["intent"] or "")
                st.markdown(
                    f"{jira_link(r['issue_key'])} · {r['issue_summary']}  \n"
                    f"**{r['author_name']}** · {badge}"
                )
                st.markdown("> " + r["text"].replace("\n", "\n> "))
                if r["status"] == "failed":
                    st.warning(r.get("error") or "Failed")
                reply = st.text_area(
                    "AI reply (you can edit)", r.get("reply_text") or "", key=f"reply_{r['id']}", height=110,
                )
                c1, c2, c3 = st.columns(3)
                if c1.button("📤 Post to Jira", key=f"post_{r['id']}", type="primary"):
                    code, res = call_api("POST", f"/comments/{r['id']}/post", {"reply_text": reply}, timeout=60)
                    if code == 200:
                        go_to(flash=("success", f"Reply posted on {r['issue_key']} ✅"))
                    else:
                        st.error(error_text(res))
                if c2.button("🙈 Ignore", key=f"ignore_{r['id']}"):
                    code, res = call_api("POST", f"/comments/{r['id']}/ignore", timeout=30)
                    if code == 200:
                        go_to(flash=("info", "Marked as no reply needed."))
                    else:
                        st.error(error_text(res))
                if c3.button("🔄 New AI reply", key=f"regen_{r['id']}"):
                    with st.spinner("Asking Groq again..."):
                        code, res = call_api("POST", f"/comments/{r['id']}/regenerate", timeout=300)
                    if code == 200:
                        go_to(flash=("success", "New reply drafted."))
                    else:
                        st.error(error_text(res))

        if history:
            with st.expander(f"History ({len(history)})"):
                for r in history:
                    status = "✅ replied" if r["status"] == "posted" else "⚪ no reply"
                    st.markdown(
                        f"{jira_link(r['issue_key'])} · **{r['author_name']}**: {r['text'][:150]}  \n"
                        f"{status} · {INTENT_BADGES.get(r['intent'], r['intent'] or '')}"
                    )
                    if r["status"] == "posted" and r.get("reply_text"):
                        st.caption(f"🤖 {r['reply_text'][:300]}")


def assign_message(data: dict) -> str:
    message = f"{len(data.get('plan', []))} stories assigned"
    if data.get("jira_assigned") is not None:
        message += f" · {data['jira_assigned']} set in Jira"
    if data.get("jira_skipped"):
        message += f" · {data['jira_skipped']} only in app (no Jira account)"
    if data.get("jira_failed"):
        message += f" · {len(data['jira_failed'])} failed in Jira"
    return message + " ✅"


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
                message = f"{result['stories_created']} stories created ✅"
                sprint = result.get("sprint") or {}
                if sprint.get("sprint_name"):
                    message += (
                        f" Sprint '{sprint['sprint_name']}' is {sprint.get('sprint_state')} "
                        f"with {sprint.get('issues_added')} stories."
                    )
                elif sprint.get("error"):
                    message += f" Sprint not created: {sprint['error']}"
                go_to(flash=("success", message))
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

    show_jira_header(load_prd(prd_id))

    synced = sum(1 for s in stories if s.get("jira_issue_key"))
    epics = {s.get("jira_epic_key") for s in stories if s.get("jira_epic_key")}

    m1, m2, m3 = st.columns(3)
    m1.metric("Stories", len(stories))
    m2.metric("Synced to Jira", f"{synced} / {len(stories)}")
    m3.metric("Epics", len(epics))

    show_sprint_box(prd_id)

    show_assign_box(prd_id, stories)


    col_a, col_b = st.columns(2)
    with col_a:
        pdf_download(prd_id, full=False)
    with col_b:
        pdf_download(prd_id, full=True)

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
            who = story.get("assignee_name")
            header = f"{story.get('jira_issue_key') or '—'} · {story['title']} · {priority}"
            header += f" · 👤 {who}" if who else " · 👤 unassigned"
            with st.expander(header):
                st.markdown(f"**Jira:** {jira_link(story.get('jira_issue_key'))}")
                if who:
                    jira_state = {
                        "assigned": "✅ assigned in Jira",
                        "skipped": "⚪ not in Jira",
                        "failed": "❌ Jira assign failed",
                    }.get(story.get("jira_assign_status"), "")
                    points = story.get("story_points")
                    st.markdown(
                        f"**Assignee:** {who} {('(' + str(points) + ' pts) ') if points else ''}{jira_state}  \n"
                        f"_Why: {story.get('assignment_reason') or '-'}_"
                    )
                    if story.get("jira_assign_status") in ("failed", "skipped") and story.get("jira_assign_error"):
                        st.caption(story["jira_assign_error"])
                st.write(story.get("description", ""))
                st.markdown(f"**Covers:** {', '.join(story.get('covers', [])) or '-'}")
                if story.get("depends_on"):
                    st.markdown(f"**Depends on:** {', '.join(story['depends_on'])}")
                st.markdown("**Definition of Done**")
                for line in (story.get("definition_of_done") or "").splitlines():
                    if line.strip():
                        st.markdown(f"- {line.strip()}")


# ----------------------------------------------------------------------------
# Step 5: Team members (used by the AI assignment agent)
# ----------------------------------------------------------------------------

def page_team():
    st.header("5. Team")
    st.write(
        "The AI agent assigns stories to these people based on their **role + skills** "
        "and **workload** (capacity in story points per sprint). "
        "Use the same email as their Jira account so stories are assigned in Jira too."
    )

    code, data = call_api("GET", "/team", timeout=30)
    if code != 200:
        st.error(f"Could not load team: {error_text(data)}")
        return
    members = data.get("members", [])

    with st.expander("➕ Add team member", expanded=not members):
        with st.form("add_member", clear_on_submit=True):
            c1, c2 = st.columns(2)
            name = c1.text_input("Name *")
            email = c2.text_input("Email (Jira account)")
            role = c1.text_input("Role", placeholder="Backend Developer")
            capacity = c2.number_input("Capacity (story points / sprint)", 1, 200, 20)
            skills = st.text_input("Skills (comma separated)", placeholder="python, fastapi, mongodb, jira api")
            if st.form_submit_button("Add member", type="primary"):
                body = {
                    "name": name, "email": email, "role": role,
                    "skills": [x.strip() for x in skills.split(",") if x.strip()],
                    "capacity_points": int(capacity),
                }
                code, result = call_api("POST", "/team", body, timeout=60)
                if code == 200:
                    msg = f"{name} added ✅"
                    if result.get("warning"):
                        msg += f" (Note: {result['warning']})"
                    go_to(flash=("success", msg))
                else:
                    st.error(error_text(result))

    if not members:
        st.info("No team members yet.")
        return

    for m in members:
        jira = f"🔗 Jira: {m['jira_display_name'] or 'linked'}" if m.get("jira_account_id") else "⚠️ No Jira account linked"
        status = "" if m.get("active") else " · ⏸️ inactive"
        with st.expander(f"👤 {m['name']} · {m['role'] or '-'} · {m['capacity_points']} pts{status}"):
            st.caption(jira)
            with st.form(f"edit_{m['id']}"):
                c1, c2 = st.columns(2)
                name = c1.text_input("Name", m["name"])
                email = c2.text_input("Email", m["email"] or "")
                role = c1.text_input("Role", m["role"] or "")
                capacity = c2.number_input("Capacity (points)", 1, 200, int(m["capacity_points"]))
                skills = st.text_input("Skills", ", ".join(m["skills"] or []))
                active = st.checkbox("Active (can get stories)", m.get("active", True))
                s1, s2 = st.columns(2)
                save = s1.form_submit_button("💾 Save")
                delete = s2.form_submit_button("🗑️ Delete")
            if save:
                body = {
                    "name": name, "email": email, "role": role,
                    "skills": [x.strip() for x in skills.split(",") if x.strip()],
                    "capacity_points": int(capacity), "active": active,
                }
                code, result = call_api("PUT", f"/team/{m['id']}", body, timeout=60)
                if code == 200:
                    msg = "Saved ✅" + (f" (Note: {result['warning']})" if result.get("warning") else "")
                    go_to(flash=("success", msg))
                else:
                    st.error(error_text(result))
            if delete:
                code, result = call_api("DELETE", f"/team/{m['id']}", timeout=30)
                if code == 200:
                    go_to(flash=("success", f"{m['name']} removed"))
                else:
                    st.error(error_text(result))


# ----------------------------------------------------------------------------
# Router
# ----------------------------------------------------------------------------

# Top navigation buttons (same as the sidebar steps)
nav_cols = st.columns(5)
nav_labels = ["📝 Problem", "📄 PRD", "🛠️ Tech Stack", "📦 Stories", "👥 Team"]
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
elif page == PAGES[3]:
    page_stories()
else:
    page_team()
