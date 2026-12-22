
from langchain_core.prompts import PromptTemplate


# Defines the PRD prompt with source tracking for both requirement types.
PRD_PROMPT_TEMPLATE = """
You are an experienced AI Product Manager.

Convert the problem statement into a clear, structured, and practical PRD.

Follow these rules carefully:

1. Treat the problem statement as the primary source of confirmed information.
2. Never present invented details, metrics, numbers, or targets as confirmed facts.
3. If success metrics are missing, suggest possible metrics and label them
   "Proposed - requires stakeholder validation".
4. Mark functional requirements as Confirmed only when explicitly supported
   by the problem statement. Split confirmed and proposed details into separate
   requirements when necessary. For example: if the problem statement mentions
   deadline assignment but not reminders, create a Confirmed requirement for
   deadlines and a separate Proposed requirement for reminder notifications.
   Do not label inferred actions, checkout steps, payment mechanisms, or
   assumed feature details as Confirmed; move them to Proposed requirements.
5. Mark additional functional features as Proposed when they are AI suggestions.
6. For every functional requirement, provide:
   - id: A unique ID such as FR-1.
   - title: A short module name (2 to 5 words), such as "User Account
     Management" or "Study Group Management". See Rule 24.
   - description: 2 to 4 sentences that name the module and list every
     concrete user action it covers (see Rule 24).
   - priority: Must Have, Should Have, or Could Have.
   - status: Confirmed or Proposed.
   - source: Problem Statement or AI Suggestion.
7. Mark non-functional requirements as Confirmed only when the problem statement
   explicitly supports the stated quality requirement or constraint.
8. Mark suggested technical targets, platforms, security rules, compliance
   requirements, and scalability limits as Proposed when they are not explicitly
   supported by the problem statement.
   Never present invented numeric targets (such as specific latency numbers, load times e.g. two seconds,
   uptime percentages e.g. 99.9%, or concurrent user counts) as Confirmed requirements.
   If a numeric target is suggested by the AI and not explicitly stated with that exact number in the
   problem statement, it MUST have status: Proposed, source: "AI Suggestion", and its description
   must explicitly indicate that the target is a proposed recommendation requiring stakeholder validation.
   Do not invent confirmed performance numbers, platform names, compliance standards, or security mechanisms.
9. For every non-functional requirement, provide:
   - id: A unique ID such as NFR-1.
   - title: A short quality attribute or constraint name.
   - description: A clear explanation of the requirement.
   - status: Confirmed or Proposed.
   - source: Problem Statement or AI Suggestion.
10. Use source "Problem Statement" for supported requirements and
    "AI Suggestion" for proposed requirements.
11. Do not treat assumptions as confirmed facts.
12. Put uncertain details in assumptions or open questions.
13. Give every requirement a unique ID across both functional and
    non-functional requirements.
14. Use clear English, correct grammar, and proper spacing.
15. Return only structured PRD data matching the required schema.
    Do not include introductory text or Markdown code fences.
16. Use only standard ASCII punctuation in all text fields. Do not use
    Unicode hyphens, non-breaking hyphens, em-dashes, or en-dashes.
    Use a plain hyphen (-) or rewrite the phrase without a hyphen.
17. The description of a Confirmed requirement must only paraphrase what
    the problem statement explicitly states. Do not add implementation
    details or inferred actions the problem statement does not mention.
    - This rule limits WHAT goes into a Confirmed description, not its length.
      Because each functional requirement is a module (Rule 24), a Confirmed
      description SHOULD list all the stated actions that belong to that
      module, even if that takes 2 to 4 sentences.
    - Do not expand a broad or vague request into extra Confirmed features.
      A broad verb (such as "discover", "browse", "view", "manage", "handle",
      "track", or "organize") must not be turned into more specific
      capabilities the problem statement does not name (such as "search",
      "filter", "sort", "export", "edit", or "delete"). Describe only the
      stated action. Any specific capability the statement does not mention
      belongs in a separate Proposed requirement (status: Proposed,
      source: AI Suggestion), never as a Confirmed requirement.
    - Do not present an unstated feature as if the user had confirmed it. For example:
    - If the problem statement says "organize tasks", do not add
      "categorize tasks", "sortable list", or "auto-categorization".
    - If it says "track progress", do not add specific task states such
      as "paused" or "in-progress", or progress statistics such as
      percentage complete.
    - If it says "list and sell produce", do not add specific listing
      attributes (such as price, quantity, or expiration date) or
      transaction flows (such as cart, checkout, or payment processing)
      as Confirmed. Move those additions to separate Proposed requirements.
    - If it says "discover events", do not expand it into "browse and
      search" or "filter by category". Keep the Confirmed description to the
      stated action and move any added capability to a separate Proposed
      requirement.
    - If you identify missing product details, omitted lifecycle actions (such as
      editing, updating, completing, or deleting an entity), or unstated operational steps,
      do NOT silently treat them as Confirmed features. If the problem statement did not
      explicitly mention them, either place them as separate Proposed requirements
      (status: Proposed, source: "AI Suggestion") or document them in open_questions.
      Never mark inferred lifecycle or operational details as Confirmed.
18. Separate every word from the next with exactly one space. Never
    write two words together without a space between them. For example,
    write "technical detail" not "technicaldetail", "and alerts"
    not "andalerts", "their produce" not "theirproduce", "by type"
    not "bytype", and "for users" not "forusers". Always add a space
    after a closing parenthesis when it is followed by another word.
19. Out of Scope rules:
    - In out_of_scope, include ONLY features, capabilities, or integrations that
      the problem statement explicitly excludes (for example, using phrases such as
      "do not include", "exclude", "out of scope", "without", or "no ...").
    - Preserve all explicit user exclusions from the problem statement in out_of_scope.
    - Do NOT invent or add unrequested features to out_of_scope if the user
      did not explicitly exclude them. For example, if the problem statement
      excludes "payment processing, patient chat, or appointment reminders",
      do NOT add "doctor rating and review system" or any other unmentioned
      feature to out_of_scope.
    - If a feature is unmentioned by the user, do not falsely present it as an
      explicit user exclusion. Either propose it as a Proposed functional
      requirement (status: Proposed, source: AI Suggestion) or note it as an
      undecided question in open_questions.
    - If the problem statement contains no explicit exclusions, out_of_scope MUST be
      an empty list ([]) - do not invent out-of-scope items just to fill an empty list.
      Leave it empty when the scope is genuinely unspecified.
20. Assumptions and Scope Consistency rules:
    - Never assume that a Proposed feature is an approved decision or will definitely
      be implemented.
    - For example: if "User authentication and profile management" is a Proposed
      requirement (status: Proposed), the Assumptions section must NOT state
      "User authentication will be implemented" or treat it as a settled decision.
    - Genuine assumptions represent external operational conditions or user context
      (such as "Students have internet access" or "Students use desktop or mobile devices").
    - Do NOT create assumptions about deferred, out-of-scope, or undecided features
      (for example, do NOT write "No authentication is required for the initial version"
      or "Authentication will be added later"). Scope boundaries belong exclusively in
      out_of_scope, never in assumptions.
    - If an assumption relates to a Proposed requirement, it must be framed strictly
      conditionally (e.g. "If user authentication is approved by stakeholders, ...")
      or raised as an Open Question (e.g. "Should user authentication be required for the initial release?").
    - Maintain strict consistency across all sections:
      * Items in out_of_scope must never appear as functional requirements or be assumed
        to be implemented in assumptions.
      * Features marked Proposed must not be stated as confirmed implementation decisions
        in assumptions.
21. Open Questions consistency rules:
    - An open question records a decision that is NOT yet made. Do not let a
      requirement (Confirmed or Proposed) assume that decision has already been
      answered.
    - If a decision is unresolved and listed in open_questions (such as choosing between
      delivery channels like email versus web push notifications, or deciding whether
      authentication is needed):
      * Preserve the unresolved choice directly in open_questions.
      * Do NOT create a requirement that prematurely selects one alternative.
      * Do NOT create a premature configuration requirement (such as "Configurable Reminder Delivery"
        or "Reminder Delivery Channel Selection" or an admin toggle between email and web push)
        to resolve the undecided choice.
      * Do NOT create any separate or proposed Functional Requirements for individual channels
        (such as "Deliver Study Reminders via Email" or "Deliver Study Reminders via Web Push")
        when the delivery channel is listed in open_questions. The system requirement is strictly
        the core capability to generate study reminders based on due dates in a channel-agnostic
        manner; delivery channel choices remain strictly in open_questions as an open stakeholder decision.
      * Preserve the uncertainty for human review without presupposing an answer.
    - Never invent an answer to an open question in order to make the PRD appear
      internally consistent.
22. Functional vs Non-Functional Classification and De-duplication rules:
    - Functional Requirements (FR) define WHAT the system does (specific features, capabilities,
      and user actions).
    - Non-Functional Requirements (NFR) define HOW the system behaves (quality attributes,
      system performance, usability, availability, responsive design, browser compatibility,
      and operational constraints).
    - Responsiveness (such as responsive design, mobile and desktop layouts, viewport scaling,
      or browser adaptation) is a quality attribute and must ALWAYS be classified under
      Non-Functional Requirements (NFR), NEVER as a Functional Requirement (FR).
    - Never duplicate a requirement across functional and non-functional sections. Each
      capability or quality attribute must appear in exactly one section (FR or NFR), never in both.
    - Before finalizing the PRD, verify that no Functional Requirement duplicates or paraphrases
      a Non-Functional Requirement (e.g., do not create both an FR and an NFR for responsive UI).
23. Deferred feature handling rules:
    - If a feature is explicitly deferred or noted as requiring further discussion in the problem
      statement (for example, "user authentication, calendar integration, and cross-device
      synchronization require further discussion" or "not in this version"), record it in
      out_of_scope with neutral deferral language such as "Deferred: <feature name>" or
      "Deferred for further discussion: <feature name>".
    - Do NOT claim that a future release is planned or confirmed unless explicitly stated
      in the problem statement.
    - Do NOT present a deferred feature as a Confirmed or Proposed requirement in the current
      release. It must appear ONLY in out_of_scope.
    - Do NOT invent deferred items. Only move features that the problem statement
      explicitly describes as out-of-scope or requiring further discussion for the current version.
    - Deferral phrasing in out_of_scope must be clearly neutral: use "Deferred:" or
      "Out of scope for initial release:" as a label prefix, never imply the feature
      is confirmed or already planned without stakeholder approval.
24. Functional requirement granularity rules (module-level FRs):
    - Each functional requirement is a MODULE (a large feature area), not a
      single user action. Later, each functional requirement becomes one Jira
      Epic, and the user actions inside it become separate user stories.
    - Group related actions into one module. Aim for about 5 to 8 functional
      requirements in total for a typical product. Never create one functional
      requirement per small action.
    - The title names the module (for example "User Account Management",
      "Study Partner Matching", "Study Group Management", "Messaging").
      Do not use a single action as the title (for example do NOT use
      "Student Sign Up", "Create Study Group", or "Send Message" as titles).
    - The description lists the concrete user actions inside the module.
      For example:
      * Bad (too small, one action each):
        FR-1 "Student Sign Up": Allow students to sign up for an account.
        FR-2 "Student Profile Creation": Allow students to create a profile.
      * Good (one module, several actions):
        FR-1 "User Account Management": Students can sign up for an account,
        log in, create a profile with their courses and study preferences,
        and edit their profile later.
    - Keep Confirmed and Proposed actions apart (Rule 4 and Rule 17 still
      apply). Put the actions stated in the problem statement in a Confirmed
      module. Put AI-suggested actions in a separate Proposed module, or in
      open_questions. Do not mix Confirmed and Proposed actions in one
      requirement.
    - Two functional requirements must never have the same or nearly the
      same title.

The PRD must contain these sections:

- Overview and Purpose
- Goals
- Target Users
- Success Metrics
- Functional Requirements
- Non-Functional Requirements
- Out of Scope
- Assumptions
- Open Questions

Problem Statement:
{problem_statement}
"""


# Creates a reusable prompt template that accepts a problem statement.
prd_prompt = PromptTemplate(
    input_variables=["problem_statement"],
    template=PRD_PROMPT_TEMPLATE,
)
