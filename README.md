# ProductPilot: Autonomous AI Product Manager

ProductPilot turns a one-paragraph problem statement into a ready-to-run Jira Scrum project.
An LLM writes the PRD, proposes a tech stack that the team approves or rejects, breaks the
PRD into user stories, and pushes everything to Jira as Epics, Stories and a Sprint. AI agents
then help run the sprint: they assign stories to team members, email developers about new
issues and comments (with reminders, and their email replies go back to Jira as comments),
and email a daily sprint report.

## Live demo

**Open the app:** https://productpilot-ai-wjs3.onrender.com

**Password:** `ProductPilot1`

To see a finished example, paste this PRD ID in the sidebar, press Enter and open the **PRD** page:
`6b2265a3aa8afdb210842f46`

> The app runs on a free server and sleeps when nobody uses it, so the first load can take a minute or more.
> Developer emails and the sprint report email work only when the backend runs on your own PC.
---

## Problem statement

Before a software team can start building, someone has to turn a rough idea into a clear plan. This is usually done by hand:

- A product manager writes the requirements document (PRD), which takes a lot of time.
- The team discusses which technologies to use.
- The requirements are split into small tasks and typed into Jira one by one.
- During the sprint, someone has to assign the work, follow up on unanswered comments and report progress.

This work is slow and repetitive, and details are easily missed between the document, Jira and the team.

**Our solution:** ProductPilot does this work with AI. The user describes the problem in a few lines. ProductPilot
writes the PRD, suggests a tech stack for the team to approve, creates the user stories and sets up the Jira project
and sprint. It then assigns the work, emails developers and sends a sprint report. The team still makes the important
decisions, such as approving the tech stack.

---

## About this project

This is an **internship project** built at the **Sabudh Foundation**.

- **Mentors:** Pulkit Komal, Apoorav Mittal
- **Team:** Mehul Sharma, Harjeet Singh, Amar Das, Suraj

### My role: Amar Das (GenAI and AI agents)

I worked on the GenAI part, which creates the plan, and on the AI agents, which help the team during the sprint.

**GenAI (from problem statement to user stories)**

- **PRD generation:** prompts and output structure that turn a short problem statement into a full PRD with functional and non-functional requirements.
- **Tech stack suggestion:** the AI proposes a technology for each part of the product and plans the stack again when the team rejects something.
- **User story generation:** breaks each requirement into small stories, checks the AI output and retries if it is not valid.
- **LLM integration:** connects the app to the Groq LLM and handles its free-tier rate limits.

**AI agents (during the sprint)**

- **AI assignment agent:** suggests a developer for each story based on skills and free capacity, and assigns it in Jira.
- **Developer email notifications:** emails the assigned developer about new issues and comments, and sends a reminder if there is no response.
- **Email replies to Jira:** posts a developer's email reply in Jira as a reply to the original comment.
- **AI sprint report:** checks sprint progress, finds risks and emails the team what to do next.

---

## Demo videos

### 1. Product film (1 min 35 s)

https://github.com/user-attachments/assets/74544291-fca5-4721-a041-003cee6e0f55

A short film of the complete flow: writing a problem statement, the AI creating the PRD, tech stack and stories,
the sprint in Jira, the emails developers receive, and the daily sprint report.

### 2. Feature tour with voiceover (2 min 39 s)

https://github.com/user-attachments/assets/ec2f09a6-7e68-4d1c-ac48-8a806d17676e

A longer tour that explains the features one by one: PRD, PDF export, tech stack review, stories, Jira project,
sprint, AI assignment and sprint report.

> **Note:** this tour shows an earlier version. Part 08 (AI comment replies inside the app) has since been replaced by
> developer email notifications: developers get an email and their reply is posted in Jira.

For a written explanation of each step, see the walkthrough below.

---
## How to use the app (step by step)

**Step 1: Open the app.**
Open the live link, type the password and click **Log in**. If the page does not load at once, wait a minute:
the free server is waking up.

**Step 2: Add your team.**
Open the **Team** page and click **Add team member**. Enter the name, email, role, skills and capacity, then click
**Add member**. The AI uses this list to assign the work. You can skip this step if the team is already there.

**Step 3: Describe the problem.**
Open the **Problem** page. Enter a product title and explain the problem in a few lines: who has it, what goes wrong
today and what you need. Click **Generate PRD** and wait 1 to 3 minutes.

**Step 4: Read the PRD.**
The **PRD** page shows the goals, target users and requirements. It also shows the new Jira project with a link to
its board. You can download the PRD as a PDF. Then click **Generate Tech Stack**.

**Step 5: Review the tech stack.**
Choose **Approve** or **Reject** for each part. If you reject one, write the reason, and the AI plans the stack again.
When everything is approved, click **Go to Stories**.

**Step 6: Generate the stories.**
Click **Generate Stories** and wait 2 to 4 minutes. The AI writes the user stories and adds them to Jira under
their Epics.

**Step 7: Start the sprint.**
On the same page, click **Create & start sprint with these stories**. If the sprint already shows as active,
nothing more is needed.

**Step 8: Assign the work.**
In the **AI Assignment Agent** box, preview who gets which story, change it if needed, and apply it. A developer
must be a member of the Jira site to be assigned there.

**Step 9: Work in Jira.**
Click **Open board in Jira** and move the stories from **To Do** to **Done** as the work progresses. You need
access to the Jira site to open the board.

**Tip:** copy the **PRD ID** and **Tech Stack ID** from the sidebar. Paste them there later to open the same product
again. To begin another product, click **Start new product**.

**Please note:** keep the page open while the AI is working. Every new PRD creates a real Jira project, so use the
example PRD ID above if you only want to look around.

---
## How it works

### Complete system

You describe the problem once. The blue steps are done by AI, the yellow step is decided by your team, and the
green steps happen in Jira.

```mermaid
flowchart TD
    A["Problem statement<br/>entered in the Streamlit app"] --> B["AI writes the PRD<br/>(Groq LLM)"]
    B --> C["New Jira project and board<br/>one Epic per functional requirement"]
    C --> D["AI suggests a tech stack"]
    D --> E{"Does the team<br/>approve every part?"}
    E -- "No, with a reason" --> D
    E -- "Yes" --> F["AI writes the user stories"]
    F --> G["Stories created in Jira<br/>under their Epics"]
    G --> H["Sprint 1 created and started"]
    G --> I["AI agent assigns each story<br/>to a developer"]
    H --> J["AI agents support the team<br/>emails, reminders, sprint report"]
    I --> J

    classDef ai fill:#dbeafe,stroke:#2563eb,color:#111827
    classDef team fill:#fef3c7,stroke:#d97706,color:#111827
    classDef jira fill:#dcfce7,stroke:#16a34a,color:#111827
    class B,D,F,I,J ai
    class A,E team
    class C,G,H jira
```

The PRD, tech stack, stories and reports are also saved in MongoDB, so an older product can be opened again.

### How the parts are connected

```mermaid
flowchart LR
    U["User"] --> S["Streamlit app<br/>(frontend)"]
    S <--> F["FastAPI<br/>(backend and AI agents)"]
    F <--> M[("MongoDB Atlas<br/>saved data")]
    F <--> G["Groq LLM<br/>AI text and decisions"]
    F <--> J["Jira Cloud<br/>projects, stories, comments"]
    F <--> E["Gmail<br/>sends emails, reads replies"]
    E <--> D["Developers"]
    J <--> D
```

### How the AI agents work

**1. Assignment agent: who should do which story?**

```mermaid
flowchart TD
    A["New user stories"] --> C["Groq LLM compares each story<br/>with the skills of the team"]
    B["Team page<br/>skills and capacity"] --> C
    C --> D["Best matching people<br/>for each story"]
    D --> E{"Does the best match<br/>have free capacity?"}
    E -- "Yes" --> F["Give the story to this person"]
    E -- "No" --> G["Try the next best person"]
    G --> F
    F --> H["Assign the story in Jira<br/>and save the reason"]
```

**2. Notification agent: keep developers informed**

```mermaid
flowchart TD
    A["Check Jira every 2 minutes"] --> B{"New issue or<br/>new comment?"}
    B -- "No" --> A
    B -- "Yes" --> C["Email the assigned developer"]
    C --> D{"Response within<br/>24 hours?"}
    D -- "No" --> E["Send a reminder<br/>(at most 2)"]
    E --> D
    D -- "Replied by email" --> F["Post the reply in Jira<br/>under the original comment"]
    D -- "Answered in Jira or<br/>changed the status" --> G["Done, no reminder"]
    F --> G
```

This agent follows fixed rules and does not use the LLM, so it never writes an answer on behalf of a developer.

**3. Sprint report agent: is the sprint on track?**

```mermaid
flowchart TD
    A["Read the active sprint from Jira"] --> B["Compare finished work<br/>with the plan for today"]
    B --> C["Find problems: stuck stories, too much work<br/>for one person, unanswered questions"]
    C --> D["Groq LLM writes a short summary<br/>and what to do today"]
    D --> E["Email the report to the team"]
```

### Good to know

Every PRD gets its own company-managed Jira project (key from the title, e.g.
"Library Book Reservation App" becomes `LBRA`), so each project's board opens normally in Jira.
All Jira issues are also labelled `prd-<prd_id>`.

A PRD and its full report can be downloaded as PDF.

---

## Screenshots: step-by-step walkthrough

This walkthrough follows one example product, the **Campus Event Registration App**, from a short
problem description to a running Jira sprint. Follow the same steps for your own product.

**New to these words?**

| Word | Meaning |
|---|---|
| PRD | Product Requirements Document: what the product must do, and for whom |
| FR / NFR | Functional Requirement (a feature) / Non-Functional Requirement (a quality, such as reliability) |
| Epic | A big feature in Jira. ProductPilot makes one Epic for each FR |
| Story | A small task inside an Epic that one developer can finish |
| Backlog | The list of all stories in the Jira project |
| Sprint | A fixed period (14 days by default) in which the team finishes a set of stories |

### 1. Problem statement

This is the first page of the app. You only describe the problem; you do not write any requirements yourself.

![Problem statement page](images/01-problem-statement.jpg)

**What to do here**

1. Enter a **Product title**. It also becomes the name of the Jira project.
2. In **Problem statement**, write a few lines: who has the problem, what goes wrong today and what you need.
   In this example, college clubs manage events on WhatsApp and Google Forms, and seats overflow.
3. Click **Generate PRD** and wait 1 to 3 minutes.

**What happens next:** the AI writes the PRD, saves it in MongoDB, and creates a Jira project with a board and Epics.

The buttons at the top (Problem, PRD, Tech Stack, Stories, Team) open the five pages. The sidebar shows the
**PRD ID** and **Tech Stack ID** of the current product. Save these IDs: paste them there later to open the same product again.

### 2. PRD with its own Jira project

When the PRD is ready, the PRD page first shows what was created in Jira.

![PRD page with Jira project, board and Epics](images/02-prd-jira.jpg)

**What you see**

- **Jira project:** every product gets its own project, so different products never mix. Here its short key is `CERA`.
- **Board name and Board ID:** the Jira board where the team will track the work.
- **Sync status:** `completed` means the project and Epics were created in Jira.
- **Open board in Jira:** opens the board directly.
- **Epics:** each functional requirement became one Epic. For example, FR-1 Event Management is `CERA-1`. Click a key to open it in Jira.

Scroll down on the same page to read the PRD itself: overview, goals, target users, success metrics and requirements.

![Functional and non-functional requirements](images/03-prd-requirements.jpg)

**What you see**

- **Functional Requirements** are the features. **Priority** shows how important each one is: *Must Have* features are essential, *Should Have* features are important but can come later.
- **Non-Functional Requirements** describe how well the product must work, such as usability, reliable email delivery and a layout that fits mobile screens.
- **Status** separates what came from your problem statement (*Confirmed*) from what the AI suggests (*Proposed*). Check the proposed ones with your team.
- **Out of scope, assumptions, open questions** opens a list of what is not included and what still needs an answer.

You can also download the PRD as a PDF from this page. To continue, click **Generate Tech Stack**.

### 3. Tech stack review

The AI suggests a technology for each part of the product. Nothing is final until your team approves it.

![Tech stack review](images/04-tech-stack-review.jpg)

**What to do here**

1. Read the suggestion for each part: frontend, backend, database, login, email and deployment.
2. **Approve** it if your team agrees.
3. **Reject** it if it does not suit your team, and write the reason, for example "team only knows Python".
   The AI then plans the whole stack again around that reason, and any part that changed comes back for review.

The screenshot shows the page after the review: **pending: 0 / 6** means all six parts are approved.
Click **Go to Stories** to continue. Stories can only be generated after everything is approved.

### 4. User stories, sprint and AI assignment

On this page, click **Generate Stories**. The AI breaks each requirement into small stories and creates them in Jira.
This takes 2 to 4 minutes.

![Stories page with sprint status](images/05-stories-sprint.jpg)

**What you see**

- **Stories: 14** is the number of stories the AI wrote.
- **Synced to Jira: 14 / 14** means every story was created in Jira. A lower first number means some are missing there.
- **Epics: 4** is the number of Epics that contain these stories.
- **Sprint** shows the sprint name and state. If it has not started yet, click **Create & start sprint with these stories**.
- **AI Assignment Agent** suggests a developer for each story, based on skills and free capacity. You can preview and change the plan before you apply it.

Add your developers on the **Team** page first (name, email, role, skills and capacity), because the agent chooses from that list.

![Stories grouped by Epic with assignees](images/06-stories-by-epic.jpg)

Further down, the stories are grouped by Epic. Each row shows the Jira key, story title, priority and
assigned developer, for example `CERA-11 · Access admin dashboard · Must Have · Mehul Sharma`.
Click a row to see the full story.

The **TECH-NFR** Epic holds setup work that is shared by several features, such as setting up React, the
backend API and the database.

### 5. Result in Jira

Everything from the app is now in Jira, and the team can work there as usual.

![Jira backlog with Sprint 1](images/07-jira-backlog.jpg)

**Backlog view:** `CERA Sprint 1` runs from 16 to 30 December and contains 14 work items. The coloured label
beside each story shows its Epic, and the round icon on the right shows who it is assigned to.

An empty icon means the story has no assignee in Jira. This happens when a team member has not been invited to the
Jira site: the app still shows their name, but Jira cannot assign the story to them.

![Jira board](images/08-jira-board.jpg)

**Active sprint view:** each card is one story. Developers move a card from **To Do** to **In Progress** when they
start and to **Done** when they finish. This sprint has just started, so all 14 cards are in To Do.
The sprint report (step 7) calculates progress from these columns.

### 6. Developer email notifications

Developers do not need to keep checking Jira. While the backend is running, ProductPilot looks for new
issues and comments every 2 minutes and emails the assigned developer.

![New issue email](images/10-email-new-issue.jpg)

**New issue email:** sent when an issue is created and assigned to a developer. It shows the issue key and title,
and the description if the issue has one. **Open in Jira** opens the issue.

![New comment email with the developer's reply](images/09-email-new-comment.jpg)

**New comment email:** sent when someone comments on the developer's issue. The comment is inside the email, so the
developer can answer with a normal **Reply**. In this example the question is "Should students get an email when a
waitlist seat opens?" and the developer's reply is below it.

The `PP-6BBE49` code in the subject tells ProductPilot which issue the reply belongs to. Do not remove it.

![Email reply posted as a threaded Jira comment](images/11-jira-email-reply.jpg)

**The reply in Jira:** ProductPilot reads the email reply and posts it directly under the original question, so the
whole team can see the answer. It starts with "ProductPilot AI · email reply from ..." to show who sent it.

If the developer does not respond within 24 hours, ProductPilot sends a reminder (at most 2). You can change both
numbers in `.env`.

### 7. Daily AI sprint report email

The report tells the team how the sprint is going without opening Jira.

<img src="images/12-sprint-report-email.jpg" alt="AI sprint report email" width="500">

**How to read it, from top to bottom**

- **Badge:** *On track* or *Behind plan*. It compares the finished work with what should be finished by today.
  Here 0% is done but about 43% was expected, so the sprint is behind.
- **Progress line:** stories done, stories in progress and days left.
- **Summary and next step:** the AI explains the situation in simple words and suggests what to do first.
- **What to do today:** the most important stories for each person, with the reason.
- **Needs attention:** problems such as a person with too much work, a story that is stuck, or an unanswered question.
- **Team:** finished stories and workload of each person. "23/20 pts" means 23 points of work for a capacity of 20.

To receive it every day, set `SPRINT_REPORT_DAILY_TIME` in `.env`, for example `09:00`. It goes to every team member
who has an email on the Team page.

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
git clone https://github.com/Blackpanther63/ProductPilot-An-Ai-autonomous-product-manager.git
cd ProductPilot-An-Ai-autonomous-product-manager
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
