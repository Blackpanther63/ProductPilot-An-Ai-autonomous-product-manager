# ProductPilot: Autonomous AI Product Manager

ProductPilot turns a one-paragraph problem statement into a ready-to-run Jira Scrum project.
An LLM writes the PRD, proposes a tech stack that the team approves or rejects, breaks the
PRD into user stories, and pushes everything to Jira as Epics, Stories and a Sprint. AI agents
then help run the sprint: they assign stories to team members, email developers about new
issues and comments (with reminders, and their email replies go back to Jira as comments),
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
   - Developer email notifications (background, every 2 min):
       new issue assigned -> email the developer (many at once -> one summary email)
       new comment on their issue -> email the developer
       no response in NOTIFY_REMINDER_HOURS -> reminder email (max 2)
       developer replies to the email -> reply is posted on the Jira issue as a threaded comment
   - Sprint report: progress vs. plan, risks, open questions, emailed to the team
```

Every PRD gets its own company-managed Jira project (key from the title, e.g.
"Library Book Reservation App" becomes `LBRA`), so each project's board opens normally in Jira.
All Jira issues are also labelled `prd-<prd_id>`.

A PRD and its full report can be downloaded as PDF.

---

## Screenshots

### 1. Problem statement
Enter a product title and the problem. One click generates the PRD and the Jira project.

![Problem statement page](images/01-problem-statement.jpg)

### 2. PRD with its own Jira project
Every PRD gets a new Jira project and board, with one Epic per functional requirement.

![PRD page with Jira project, board and Epics](images/02-prd-jira.jpg)

![Functional and non-functional requirements](images/03-prd-requirements.jpg)

### 3. Tech stack review
Approve or reject each component. A rejection comment makes the AI regenerate the whole stack.

![Tech stack review](images/04-tech-stack-review.jpg)

### 4. User stories, sprint and AI assignment
Stories are synced to Jira, Sprint 1 is started, and the AI assigns stories by skills and capacity.

![Stories page with sprint status](images/05-stories-sprint.jpg)

![Stories grouped by Epic with assignees](images/06-stories-by-epic.jpg)

### 5. Result in Jira

![Jira backlog with Sprint 1](images/07-jira-backlog.jpg)

![Jira board](images/08-jira-board.jpg)

### 6. Developer email notifications
A developer gets an email when an issue is assigned to them or someone comments on their issue.

![New issue email](images/10-email-new-issue.jpg)

![New comment email with the developer's reply](images/09-email-new-comment.jpg)

The developer just replies to the email, and the reply appears in Jira as a threaded answer.

![Email reply posted as a threaded Jira comment](images/11-jira-email-reply.jpg)

### 7. Daily AI sprint report email

<img src="images/12-sprint-report-email.jpg" alt="AI sprint report email" width="500">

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
| Email | Gmail SMTP (send) + IMAP (read replies), Python `smtplib` / `imaplib` |
| Tests | pytest |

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
    notify.py              developer email notifications (status, manual run, events)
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
    notification_service.py  developer emails, reminders, email reply -> Jira comment
    sprint_report_service.py
genai/
  chains.py                Groq client
  prd/, tech_stack/, stories/   schema + prompt + generator for each step
  pdf/                     ReportLab PDF builder
frontend/
  app.py                   Streamlit UI
images/                    screenshots used in this README
scripts/
  create_scrum_board.py    one-off helper (not used by the app)
tests/                     unit tests (no Mongo / Jira / Groq / Gmail needed)
start.ps1                  starts backend + frontend on Windows
```

MongoDB collections: `problem_statements`, `runs`, `prds`, `tech_stacks`, `stories`,
`team_members`, `notify_events`, `notify_state`, `sprint_reports` (plus `raw_documents`,
`insights`, and the old `jira_comments`).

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
| Gmail | For developer emails and the sprint report. Turn on 2-Step Verification, then create an App Password at https://myaccount.google.com/apppasswords. To read email replies, IMAP must be on: Gmail, Settings, See all settings, Forwarding and POP/IMAP, Enable IMAP. |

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
| `NOTIFY_ENABLED` [`true`] | Turn developer email notifications on or off |
| `NOTIFY_INTERVAL_MIN` [`2`] | Check Jira and the inbox every N minutes |
| `NOTIFY_REMINDER_HOURS` [`24`] | Reminder after N hours without a response (decimals allowed, `0.1` = 6 min for testing) |
| `NOTIFY_MAX_REMINDERS` [`2`] | Max reminders per email |
| `NOTIFY_DIGEST_MIN` [`4`] | This many new issues for one developer at once -> one summary email |
| `NOTIFY_SKIP_OWN_COMMENTS` [`true`] | `false` = also email when the developer comments on their own issue (only for single-account testing) |
| `NOTIFY_READ_REPLIES` [`true`] | Read email replies over IMAP and post them to Jira |
| `IMAP_HOST` [`imap.gmail.com`] | IMAP server for reading replies |
| `SMTP_HOST` [`smtp.gmail.com`] | SMTP server |
| `SMTP_PORT` [`465`] | SMTP port (SSL) |
| `SMTP_USER` | Gmail address that sends all emails (and receives replies) |
| `SMTP_PASSWORD` | Gmail App Password (16 letters) of `SMTP_USER`, not the normal password. Used for SMTP and IMAP |
| `EMAIL_FROM` [`SMTP_USER`] | Sender shown in the email, e.g. `ProductPilot <you@gmail.com>`. Use the same address as `SMTP_USER` |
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
   see them grouped by Epic with Jira links, create and start the sprint, and preview and
   apply the AI assignment.
5. **Team**: add team members (name, email, role, skills, capacity). Members must be invited
   to the Jira site with the same email to be assignable, and need an email to get notifications.

Developer emails need no button: they run in the background while the backend is running.
The backend terminal shows `[notify] developer email notifier started: every 2 min`.
Jira also sends its own "assigned" / "commented" emails, so developers may get two. To keep
only ProductPilot's (which supports reply-to-Jira), turn those off in Jira: Personal settings,
Email notifications, or Project settings, Notifications.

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
| GET | `/notify/status` | Notification settings, watched projects, last check |
| POST | `/notify/run` | Run one notification check now |
| GET | `/notify/events` | Emails sent to developers (`?status=open\|answered\|closed&issue_key=CERA-8`) |
| POST | `/prds/{prd_id}/sprint-report` | Build a sprint report (no email) |
| POST | `/prds/{prd_id}/sprint-report/send` | Build + email (`{"recipients": [...]}` or `{}` for the team) |
| GET | `/prds/{prd_id}/sprint-report/latest` | Latest report |
| GET | `/sprint-reports/{report_id}/html` | Email preview in the browser |
| POST | `/sprint-reports/{report_id}/email` | Email an existing report |
| GET | `/email/settings` | Email configuration status |

Full request/response schemas are in Swagger at `/docs`.

---

## Tests

The tests do not need MongoDB, Jira, Groq or Gmail and send nothing. They check email reply
cleaning, Jira project keys and rich text, FR parsing, story title rules, workload balancing,
and that the API routes exist.

```powershell
uv add --dev pytest      # once
uv run pytest -q
```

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
| Email fails / "Connection unexpectedly closed" | Use a Gmail App Password of the same account as `SMTP_USER`; 2-Step Verification must be on. |
| Email replies do not reach Jira | Turn on IMAP in Gmail. Reply from the same address the email was sent to (the Team member's email). |
| Changed `.env` but the old value is still used | An old backend is still running on port 8000. Close all backend windows (or end the `python.exe` processes in Task Manager) and start again. |
| No notification emails | The first run only saves the start time (nothing old is emailed). The developer needs an email on the Team page. For single-account testing set `NOTIFY_SKIP_OWN_COMMENTS=false`. |

---

## Known limitations

- Groq free tier is slow for large PRDs (rate-limit waits).
- No endpoint to list all PRDs yet; old runs are reopened by ID.
- Background jobs (developer emails, daily report) only run while the backend is running.
- Tests cover the helper logic only; there are no end-to-end tests against real Jira / Groq.
