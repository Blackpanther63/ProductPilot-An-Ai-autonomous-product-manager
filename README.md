# ProductPilot: Autonomous AI Product Manager

ProductPilot turns a one-paragraph problem statement into a ready-to-run Jira Scrum project.
An LLM writes the PRD, proposes a tech stack that the team approves or rejects, breaks the
PRD into user stories, and pushes everything to Jira as Epics, Stories and a Sprint. AI agents
then help run the sprint: they assign stories to team members, draft replies to Jira comments,
and email a daily sprint report.

Built as a Sabudh Foundation internship project.
Mentors: Pulkit Komal, Apoorav Mittal.
Team: Mehul Sharma, Harjeet Singh, Amar Das, Suraj.

---

## How it works

```
Problem statement
      |
      v
1. PRD generation (Groq LLM) ---------> saved in MongoDB
      |                                 new Jira project + board, one Epic per Functional Requirement
      v
2. Tech stack proposal (Groq)
      |   team approves / rejects each component
      |   a rejection comment is treated as a team constraint and the whole stack is regenerated
      v
3. User stories (Groq) ----------------> saved in MongoDB
      |                                 created in Jira under their Epic
      |                                 (stories that touch several FRs go to a TECH-NFR Epic)
      v
4. Sprint ------------------------------> Sprint 1 on the project's board (auto or one click)
      |
      v
5. AI agents
   - Assignment agent: ranks team members per story by skills and capacity, assigns in Jira
   - Comment agent: reads new Jira comments, drafts a reply using the PRD and stack as context
   - Sprint report: progress vs. plan, risks, open questions, emailed to the team
```

Every PRD gets its own company-managed Jira project (key from the title, e.g.
"Library Book Reservation App" becomes `LBRA`), so each project's board opens normally in Jira.
All Jira issues are also labelled `prd-<prd_id>`.

A PRD and its full report can be downloaded as PDF.

---

## Tech stack

| Part | Tool |
|---|---|
| Language | Python 3.12 |
| Package manager | [uv](https://docs.astral.sh/uv/) |
| Backend API | FastAPI + Uvicorn |
| Database | MongoDB Atlas with MongoEngine |
| LLM | Groq (`openai/gpt-oss-120b`) through the OpenAI-compatible client |
| Schemas / prompts | Pydantic, LangChain Core |
| Project management | Jira Cloud REST API v3 + Agile API 1.0 |
| Frontend | Streamlit |
| PDF | ReportLab |
| Email | Gmail SMTP (Python `smtplib`) |

---

## Project structure

```
app/
  main.py                  FastAPI app, routers, background jobs
  api/
    prds.py                generate PRD, get PRD, PRD PDF
    tech_stacks.py         generate stack, review (approve / reject)
    stories.py             generate stories, Jira sync, sprint
    team.py                team members, AI assignment
    agent.py               AI comment agent
    reports.py             AI sprint report + email
    documents.py, insights.py
  db/
    mongo.py               MongoDB connection
    models.py              MongoEngine documents
  services/
    pipeline_service.py    PRD -> stack -> stories pipeline, stack regeneration
    jira_service.py        low-level Jira REST calls
    jira_sync_service.py   project / board / Epics / Stories / Sprint sync
    assignment_service.py  AI assignment agent
    comment_agent_service.py
    sprint_report_service.py
genai/
  chains.py                Groq client
  prd/, tech_stack/, stories/   schema + prompt + generator for each step
  pdf/                     ReportLab PDF builder
frontend/
  app.py                   Streamlit UI
scripts/
  create_scrum_board.py    one-off helper (not used by the app)
start.ps1                  starts backend + frontend on Windows
```

MongoDB collections: `problem_statements`, `runs`, `prds`, `tech_stacks`, `stories`,
`team_members`, `jira_comments`, `sprint_reports` (plus `raw_documents`, `insights`).

---

## Setup (Windows)

### 1. Install the tools (once)

- Python 3.12
- uv: in PowerShell run
  `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
- Git and VS Code (optional but recommended)

### 2. Get the code and install packages

```powershell
git clone <repo-url>
cd ai-product-manager-Backend-GenAI-Jira-Integration
uv sync
```

`uv sync` creates `.venv` and installs everything from `pyproject.toml` / `uv.lock`.

### 3. Create the accounts you need

| Service | What to do |
|---|---|
| MongoDB Atlas | Create a free cluster and a database user. In **Network Access**, add your current IP (after a restart or network change you may need to add it again, otherwise you get a TLS error). |
| Groq | Create a free API key at https://console.groq.com/keys |
| Jira Cloud | Free site at https://www.atlassian.com/software/jira/free. Create an API token at https://id.atlassian.com/manage-profile/security/api-tokens. The account must be a **Jira admin** because the app creates a new project for every PRD. Make sure the project type has the **Epic** and **Story** work types. |
| Gmail (optional) | Only for the sprint report email. Turn on 2-Step Verification, then create an App Password at https://myaccount.google.com/apppasswords |

### 4. Create `.env`

```powershell
copy .env.example .env
```

Open `.env` and fill in the values (see the table below). `.env` is in `.gitignore`;
never commit it, put it in a zip, or paste it in chat. If it ever leaks, rotate the keys.

### 5. Run

One command (opens the backend in a new window and the frontend in the current one):

```powershell
.\start.ps1
```

If Windows says running scripts is disabled, run this once and try again:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`

Or run the two parts yourself, each in its own terminal, from the project root:

```powershell
# Terminal 1: backend
uv run uvicorn app.main:app --reload

# Terminal 2: frontend
uv run streamlit run frontend/app.py
```

Always start from the project root (the folder with `pyproject.toml`), because `.env` is
loaded from there.

| URL | What |
|---|---|
| http://127.0.0.1:8000/health | Backend + database check |
| http://127.0.0.1:8000/docs | Swagger UI, try every API here |
| http://localhost:8501 | ProductPilot Streamlit app |

---

## Environment variables

All variables are listed in `.env.example`.

### Required

| Variable | Example | Purpose |
|---|---|---|
| `MONGO_URL` | `mongodb+srv://user:pass@cluster0.xxxx.mongodb.net/` | MongoDB Atlas connection string |
| `MONGO_DB` | `pm_automation` | Database name |
| `GROQ_API_KEY` | `gsk_...` | Groq API key |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Groq model (this is also the default) |
| `JIRA_BASE_URL` | `https://your-site.atlassian.net` | Jira site |
| `JIRA_EMAIL` | `you@example.com` | Jira account email (must be admin for per-PRD projects) |
| `JIRA_API_TOKEN` | `...` | Jira API token |
| `JIRA_PROJECT_KEY` | `SCRUM` | Shared project: used when per-PRD projects are off, for old PRDs, and as fallback if project creation is refused |

### Optional (defaults in brackets)

| Variable | Purpose |
|---|---|
| `OPENROUTER_FALLBACK_MODELS` [empty] | Comma-separated extra models to try if story generation keeps failing |
| `JIRA_PROJECT_PER_PRD` [`true`] | `true` = new Jira project per PRD, `false` = everything in `JIRA_PROJECT_KEY` |
| `JIRA_SPRINT_DAYS` [`14`] | Sprint length |
| `JIRA_SPRINT_AUTO_START` [`true` in code, `false` in `.env.example`] | Start Sprint 1 automatically after stories. With `false`, use the "Create & start sprint" button |
| `JIRA_SPRINT_PRIORITIES` [empty] | `1` = only Must Have stories in Sprint 1, `1,2` = Must + Should, empty = all |
| `AUTO_ASSIGN_STORIES` [`true`] | Run the assignment agent right after stories are created (only if the Team page has members) |
| `COMMENT_AGENT_AUTO_POST` [`false`] | `false` = replies are drafts, a human presses Post |
| `COMMENT_AGENT_INTERVAL_MIN` [`0`] | Background scan every N minutes, `0` = off |
| `COMMENT_AGENT_DAYS` [`7`] | Look at comments from the last N days |
| `COMMENT_AGENT_MAX_PER_SCAN` [`10`] | Max comments per scan |
| `SMTP_HOST` [`smtp.gmail.com`] | SMTP server |
| `SMTP_PORT` [`465`] | SMTP port (SSL) |
| `SMTP_USER` | Gmail address that sends the report |
| `SMTP_PASSWORD` | Gmail App Password (16 letters), not the normal password |
| `EMAIL_FROM` [`SMTP_USER`] | Sender shown in the email, e.g. `ProductPilot <you@gmail.com>` |
| `REPORT_EXTRA_EMAILS` [empty] | Extra recipients (comma separated) besides team members |
| `SPRINT_REPORT_DAILY_TIME` [empty = off] | Send the report every day at `HH:MM` (backend must be running) |
| `SPRINT_REPORT_STALE_DAYS` [`2`] | Flag an In Progress story as stuck after N days |
| `JIRA_FILTER_ID`, `JIRA_BOARD_ID` | Only for `scripts/create_scrum_board.py` |

---

## Using the app

The Streamlit app has five pages:

1. **Problem Statement**: enter a title and the problem, click Generate PRD (1 to 3 minutes).
   The Jira project, board and Epics are created at the same time.
2. **PRD**: read the PRD, download it as PDF, see the Jira project and board link.
3. **Tech Stack Review**: approve or reject each component. A rejection needs a comment
   (for example "team only knows Python"); the whole stack is regenerated around it.
4. **Stories & Jira**: generate stories (2 to 4 minutes because of Groq free-tier limits),
   see them grouped by Epic with Jira links, create and start the sprint, preview and apply
   the AI assignment, and scan Jira comments for AI reply drafts.
5. **Team**: add team members (name, email, role, skills, capacity). Members must be invited
   to the Jira site with the same email to be assignable.

To reopen an old run, paste its PRD ID and Tech Stack ID in the sidebar.

---

## Main API endpoints

| Method | Path | What it does |
|---|---|---|
| GET | `/health` | Health check |
| POST | `/prds/generate` | Problem statement -> PRD + Jira project, board, Epics |
| GET | `/prds/{prd_id}` | Get a PRD with its Jira fields |
| GET | `/prds/{prd_id}/pdf` | PRD as PDF (`?full=true` for the full report) |
| POST | `/prds/tech-stack` | Generate a tech stack for a PRD |
| GET | `/tech-stacks/{stack_id}` | Get a tech stack |
| GET | `/tech-stacks/{stack_id}/pending` | Components still waiting for review |
| POST | `/tech-stacks/review` | Approve / reject components (body field `decisions`) |
| POST | `/prds/stories` | Generate stories + sync to Jira (+ sprint, + auto-assign) |
| GET | `/prds/{prd_id}/stories` | List stories of a PRD |
| POST | `/prds/{prd_id}/sprint` | Create / start the sprint |
| GET, POST, PUT, DELETE | `/team`, `/team/{member_id}` | Team members |
| GET | `/jira/users` | Users on the Jira site |
| POST | `/prds/{prd_id}/assign` | AI assignment preview (`dry_run`) |
| POST | `/prds/{prd_id}/assign/apply` | Apply an assignment plan in Jira |
| DELETE | `/prds/{prd_id}/assign` | Clear assignments |
| POST | `/prds/{prd_id}/comments/scan` | Scan Jira comments, draft AI replies |
| GET | `/prds/{prd_id}/comments` | List comment records |
| POST | `/comments/{id}/post`, `/ignore`, `/regenerate` | Act on a draft |
| GET | `/agent/settings` | Comment agent settings |
| POST | `/prds/{prd_id}/sprint-report` | Build a sprint report (no email) |
| POST | `/prds/{prd_id}/sprint-report/send` | Build + email (`{"recipients": [...]}` or `{}` for the team) |
| GET | `/prds/{prd_id}/sprint-report/latest` | Latest report |
| GET | `/sprint-reports/{report_id}/html` | Email preview in the browser |
| POST | `/sprint-reports/{report_id}/email` | Email an existing report |
| GET | `/email/settings` | Email configuration status |

Full request/response schemas are in Swagger at `/docs`.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| MongoDB TLS / timeout error on start | Add your current IP in Atlas, Network Access. Check the cluster is not paused. |
| `GROQ_API_KEY is not set` | `.env` missing or not in the project root. |
| Groq 429 / 413 "tokens per minute" | Free tier limit (8000 tokens/min). The story generator waits 65 s and retries automatically; just wait. |
| `409` on `/prds/stories` | Stories already exist for that PRD. Generate a new PRD, or delete that PRD's stories from MongoDB. |
| Jira 403 when creating a project | The `.env` Jira account is not a Jira admin. The app falls back to a board in `JIRA_PROJECT_KEY`. |
| Jira "We can't show this space" for a board | That board was made inside a team-managed project. Use `JIRA_PROJECT_PER_PRD=true` (company-managed project per PRD). |
| Story issue type missing in Jira | Add the **Story** work type to the project. |
| Assignment "skipped" for a member | The member's email is not a user on the Jira site. Invite them in Jira. |
| Sprint report email fails | Use a Gmail App Password, not your normal password; 2-Step Verification must be on. |

---

## Known limitations

- Groq free tier is slow for large PRDs (rate-limit waits).
- `genai/workflow.py` imports `langgraph`, which is not in `pyproject.toml`; it is not used by
  the API. Run `uv add langgraph` if you need it.
- No endpoint to list all PRDs yet; old runs are reopened by ID.
- No automated tests yet (`tests/` is empty).
- Background jobs (comment scan, daily report) only run while the backend is running.
