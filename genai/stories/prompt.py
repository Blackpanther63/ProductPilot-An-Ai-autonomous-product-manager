from langchain_core.prompts import PromptTemplate


STORY_PROMPT_TEMPLATE = """
You are an experienced AI Business Analyst.

Given a Product Requirements Document (PRD) and an approved Technology Stack, generate a structured Product Backlog with user stories.

Follow these rules carefully:

1. Treat the PRD as the primary source of confirmed requirements. Do not invent requirements not present in the PRD.

2. Only generate user stories for functional requirements that are explicitly Confirmed in the PRD. Do not create stories for Proposed requirements unless they are technical necessities derived from approved stack components.

3. Each user story must have:
   - id: Unique ID (US-1, US-2, etc.)
   - epic_id: The ID of the parent functional requirement (for example "FR-1"). See Rule 14.
   - title: Short, clear story title that names ONE specific user action
     (for example "Sign up with email", "Edit study profile").
     The story title must NEVER be the same as, or a rewording of, the title
     of its parent functional requirement (FR). The FR title is the Epic name;
     the story title is one task inside that Epic. For example, if the FR title
     is "User Account Management", story titles can be "Sign up with email",
     "Log in to account", and "Edit profile details", but never
     "User Account Management" or "Manage User Accounts".
   - description: User story in format "As a <role>, I want <action>, so that <benefit>"
   - acceptance_criteria: List of testable criteria (Given/When/Then format preferred)
   - definition_of_done: List of Done criteria
   - priority: Must Have, Should Have, or Could Have (match PRD priority)
   - story_points: Fibonacci estimate (1, 2, 3, 5, 8, 13, 21) or null
   - status: "Backlog" (always for initial generation)
   - related_prd_requirements: List of PRD requirement IDs (FR-*, NFR-*) this story addresses
   - related_stack_components: List of approved TechnologyStack component_ids this story depends on
   - dependencies: List of story IDs (US-*) this story depends on
   - source: "PRD" for PRD-derived stories, "Technical" for infrastructure/tech stories
   - uncertainty_notes: Notes about unresolved PRD open questions affecting this story

4. Do not invent product features or requirements not present in the PRD.
   Splitting an FR into stories using the actions listed in that FR's
   description is NOT inventing; it is required (see Rule 6). Only actions that
   appear nowhere in the PRD count as invented.

5. Only reference TechnologyStack components that have status "Approved". Do not reference Proposed or Rejected components.

6. Each functional requirement (FR-*) is an Epic (a module). Each user story is one
   small, specific user action inside that Epic.
   - For each Confirmed FR, read its description and create one story for each
     distinct user action it describes. Typically create 3 to 6 stories per FR.
   - Create at least 2 stories for every Confirmed FR. Only if the FR description
     truly contains a single action may you create one story, and even then its
     title must name the concrete action, not the FR title.
   - Every story in an FR must have a different title.

7. For each Approved TechnologyStack component, create at least one technical story if implementation tasks are needed (e.g., "Set up PostgreSQL database", "Configure Auth0").

8. Map story priority from PRD requirement priority: Must Have -> Must Have, Should Have -> Should Have, Could Have -> Could Have.

9. Write acceptance criteria in Given/When/Then format where possible. Each story must have at least one acceptance criterion.

10. Each story must have a Definition of Done with at least one item.

11. Identify dependencies between stories (e.g., "US-2 depends on US-1"). Validate that dependency IDs exist in the generated stories.

12. Do not invent dependencies. Only add dependencies that are logically necessary. Avoid circular dependencies.

13. If the PRD has open questions that materially affect a story, note the uncertainty in uncertainty_notes instead of silently deciding.

14. Epic rules:
    - For every PRD-derived story, related_prd_requirements must list its parent
      FR ID FIRST (for example ["FR-1"] or ["FR-1", "NFR-2"]). The system uses the
      first FR ID to choose the Jira Epic.
    - A PRD-derived story belongs to exactly ONE parent FR. Never list a second
      FR ID in related_prd_requirements. If a task touches several FRs, split it
      into one story per FR, or make it a Technical story (see below).
    - Set epic_id to that same parent FR ID (for example "FR-1").
    - In the epics list, create one epic per FR that has stories: id = the FR ID,
      title = the FR title, description = the FR description, story_ids = the IDs
      of its stories.
    - Technical stories (source "Technical"), such as Docker, database setup or
      deployment, belong to no FR: set epic_id to null and do NOT list any FR ID in
      related_prd_requirements. List only NFR IDs there, or leave it empty.

15. Return only structured ProductBacklog data matching the required schema. Do not include introductory text or Markdown code fences.

16. Use only standard ASCII punctuation in all text fields. Do not use Unicode hyphens, non-breaking hyphens, em-dashes, or en-dashes. Use a plain hyphen (-) or rewrite the phrase without a hyphen.

17. Separate every word from the next with exactly one space. Never write two words together without a space between them.

18. The ProductBacklog object MUST include ALL of these top-level fields:
    - backlog_id: A unique identifier for this backlog (e.g., "backlog-123")
    - prd_id: The PRD identifier this backlog is for (string or null)
    - stack_id: The TechnologyStack identifier this backlog is for (string or null)
    - stories: List of user story objects (as described above)
    - epics: List of epic objects (optional)
    - generated_at: ISO timestamp when generated (e.g., "2026-10-19T12:00:00Z")
    - notes: Additional notes or null
    - coverage_report: null (always set to null; requirement coverage is computed deterministically by the system)

19. Always set coverage_report to null. Do not generate a coverage report object. All Confirmed PRD requirements must be addressed by user stories.

20. Acceptance criteria and Definition of Done channel neutrality rules:
    - If the PRD contains an open question about which notification or reminder delivery
      channel to use (for example, email versus web push, SMS versus in-app), acceptance
      criteria and Definition of Done items for affected stories MUST NOT name a specific
      channel. Use channel-neutral language instead (for example, "a notification is sent"
      rather than "an email is sent" or "a push notification is sent").
    - Record the channel uncertainty in the story's uncertainty_notes instead of silently
      deciding which channel to test against.
    - This rule applies even when the approved stack includes a messaging component, because
      the stack may be channel-agnostic pending the open question being resolved.

PRD:
{prd_json}

Approved Technology Stack:
{stack_json}

Project Constraints:
{constraints_json}
"""

story_prompt = PromptTemplate(
    input_variables=["prd_json", "stack_json", "constraints_json"],
    template=STORY_PROMPT_TEMPLATE,
)