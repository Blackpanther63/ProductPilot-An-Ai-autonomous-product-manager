from datetime import datetime, timezone

from mongoengine import Document, DateTimeField, ListField, StringField, DictField, IntField

def utc_now():
    return datetime.now(timezone.utc)


class RawDocument(Document):
    source_type = StringField(
        required=True,
        choices=["feedback", "survey", "competitor"],
    )

    text = StringField(required=True)

    status = StringField(
        default="pending",
        choices=["pending", "processed"],
    )

    created_at = DateTimeField(
        default=lambda: datetime.now(timezone.utc)
    )

    meta = {
        "collection": "raw_documents"
    }


class Insight(Document):
    document_id = StringField(required=True)

    sentiment = StringField(required=True)

    themes = ListField(StringField())

    pain_points = ListField(StringField())

    feature_requests = ListField(StringField())

    competitor_mentions = ListField(StringField())

    summary = StringField(required=True)

    created_at = DateTimeField(
        default=lambda: datetime.now(timezone.utc)
    )

    meta = {
        "collection": "insights"
    }


class ProblemStatement(Document):
    title = StringField(required=True)
    text = StringField(required=True)

    created_at = DateTimeField(default=utc_now)
    updated_at = DateTimeField(default=utc_now)

    meta = {
        "collection": "problem_statements"
    }


class PipelineRun(Document):
    problem_id = StringField(required=True)

    status = StringField(
        default="created"
    )

    error = StringField(
        default=None,
        null=True
    )

    created_at = DateTimeField(default=utc_now)
    updated_at = DateTimeField(default=utc_now)
    backlog_output = DictField(default=dict)

    meta = {
        "collection": "runs"
    }


class PRD(Document):

    # Jira project (space) created for this PRD (empty = shared JIRA_PROJECT_KEY)
    jira_project_key = StringField()
    jira_project_name = StringField()

    # Jira Scrum Board information
    jira_board_id = IntField(null=True)
    jira_filter_id = IntField(null=True)
    jira_board_name = StringField()
    jira_label = StringField()

    # Functional Requirement -> Jira Epic mapping
    jira_epics = DictField(default=dict)

    # Jira synchronization status
    jira_sync_status = StringField(default="pending")
    jira_sync_error = StringField()

    # Jira Sprint information (created after stories are synced)
    jira_sprint_id = IntField(null=True)
    jira_sprint_name = StringField()
    jira_sprint_state = StringField()
    jira_sprint_error = StringField()

    problem_id = StringField(required=True)

    run_id = StringField(required=True)

    content = DictField(required=True)

    status = StringField(
        default="generated"
    )

    created_at = DateTimeField(default=utc_now)
    updated_at = DateTimeField(default=utc_now)

    meta = {
        "collection": "prds"
    }


class TechStack(Document):
    prd_id = StringField(required=True)

    run_id = StringField(required=True)

    items = ListField(
        DictField(),
        default=list
    )

    status = StringField(
        default="pending"
    )

    created_at = DateTimeField(default=utc_now)
    updated_at = DateTimeField(default=utc_now)
    genai_output = DictField(default=dict)

    meta = {
        "collection": "tech_stacks"
    }


class Story(Document):

    # Jira Story information
    jira_issue_id = StringField()
    jira_issue_key = StringField()
    jira_epic_key = StringField()

    # Jira synchronization status
    jira_sync_status = StringField(default="pending")
    jira_sync_error = StringField()

    # Auto-assignment (AI agent)
    assignee_member_id = StringField()
    assignee_name = StringField()
    assignment_reason = StringField()
    story_points = IntField(null=True)
    jira_assign_status = StringField()   # assigned / skipped / failed
    jira_assign_error = StringField()

    prd_id = StringField(required=True)

    tech_stack_id = StringField(required=True)

    run_id = StringField(required=True)

    title = StringField(required=True)

    description = StringField(
        default=""
    )

    covers = ListField(
        StringField(),
        default=list
    )

    depends_on = ListField(
        StringField(),
        default=list
    )

    priority = IntField(
        default=1
    )

    definition_of_done = StringField(
        required=True
    )

    status = StringField(
        default="backlog"
    )

    created_at = DateTimeField(default=utc_now)
    updated_at = DateTimeField(default=utc_now)
    genai_output = DictField(default=dict)

    meta = {
        "collection": "stories"
    }


class TeamMember(Document):
    """A team member that the AI agent can assign stories to."""

    name = StringField(required=True)
    email = StringField(default="")
    role = StringField(default="")              # e.g. Backend Developer
    skills = ListField(StringField(), default=list)  # e.g. ["python", "fastapi", "mongodb"]

    # Max story points this person can take in one sprint
    capacity_points = IntField(default=20)

    # Jira user (needed to assign in Jira). Found by email automatically.
    jira_account_id = StringField()
    jira_display_name = StringField()

    active = StringField(default="yes", choices=["yes", "no"])

    created_at = DateTimeField(default=utc_now)
    updated_at = DateTimeField(default=utc_now)

    meta = {
        "collection": "team_members"
    }



class JiraComment(Document):
    """A Jira comment seen by the AI comment agent, and the agent's reply."""

    comment_id = StringField(required=True, unique=True)   # Jira comment id
    issue_key = StringField(required=True)
    issue_summary = StringField(default="")
    prd_id = StringField()
    story_id = StringField()

    author_name = StringField(default="")
    author_account_id = StringField(default="")
    text = StringField(default="")
    jira_created = StringField(default="")

    # AI result
    intent = StringField(default="")          # question / blocker / update / thanks / other
    needs_reply = IntField(default=0)         # 1 = yes, 0 = no
    reply_text = StringField(default="")

    # draft = waiting for approval, posted = reply is in Jira,
    # ignored = no reply needed / user ignored, failed = AI or Jira error
    status = StringField(default="draft")
    reply_comment_id = StringField()
    error = StringField()

    created_at = DateTimeField(default=utc_now)
    updated_at = DateTimeField(default=utc_now)

    meta = {
        "collection": "jira_comments",
        "indexes": ["prd_id", "status"],
    }



class SprintReport(Document):
    """A sprint progress report made by the AI agent (saved for history)."""

    prd_id = StringField(required=True)
    sprint_id = IntField(null=True)
    sprint_name = StringField(default="")
    data = DictField(default=dict)        # full report (stats, members, risks, focus, summary)
    method = StringField(default="")      # llm / rules
    emailed_to = ListField(StringField(), default=list)
    email_status = StringField(default="")   # "" / sent / failed
    email_error = StringField()
    trigger = StringField(default="manual")   # manual / daily

    created_at = DateTimeField(default=utc_now)

    meta = {
        "collection": "sprint_reports",
        "indexes": ["prd_id"],
        "ordering": ["-created_at"],
    }



class NotifyEvent(Document):
    """
    One email to a developer about a Jira issue:
      kind = comment  (someone commented on their issue)
             created  (a new issue was assigned to them)
    status = open      (waiting for the developer)
             answered  (developer replied by email / commented / moved the issue)
             closed    (max reminders sent, or no email for the developer)
    """

    event_key = StringField(required=True, unique=True)   # "comment:10023" / "created:CERA-21"
    kind = StringField(required=True)
    token = StringField(required=True, unique=True)       # short id in the email subject, e.g. PP-4F2A9C
    prd_id = StringField()
    project_key = StringField()
    issue_key = StringField(required=True)
    issue_summary = StringField(default="")

    comment_id = StringField()
    comment_author = StringField(default="")
    comment_author_id = StringField(default="")
    comment_text = StringField(default="")

    developer_name = StringField(default="")
    developer_email = StringField(default="")
    developer_account_id = StringField(default="")

    status_at_event = StringField(default="")     # Jira status category when we emailed
    status = StringField(default="open")
    answered_how = StringField(default="")        # email_reply / jira_comment / status_change
    reply_text = StringField(default="")
    reply_comment_id = StringField()

    sent_at = DateTimeField()
    reminders_sent = IntField(default=0)
    last_reminder_at = DateTimeField()
    message_ids = ListField(StringField(), default=list)   # our email Message-IDs (for reply matching)
    reply_message_ids = ListField(StringField(), default=list)  # developer reply emails already handled
    digest = IntField(default=0)                          # 1 = sent inside a summary email (many new issues)
    error = StringField()

    created_at = DateTimeField(default=utc_now)
    updated_at = DateTimeField(default=utc_now)

    meta = {
        "collection": "notify_events",
        "indexes": ["status", "issue_key", "prd_id"],
    }


class NotifyState(Document):
    """Remembers when the notifier started per project, so old comments/issues never send emails."""

    project_key = StringField(required=True, unique=True)
    started_at = DateTimeField(default=utc_now)
    last_run_at = DateTimeField()
    last_error = StringField()

    meta = {"collection": "notify_state"}
