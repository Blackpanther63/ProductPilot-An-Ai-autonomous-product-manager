from langchain_core.prompts import PromptTemplate


STACK_PROMPT_TEMPLATE = """
You are an experienced AI Technology Architect.

Given a Product Requirements Document (PRD) and optional project constraints, recommend a suitable technology stack. The stack should only include components relevant to the PRD's requirements.

Follow these rules carefully:

1. Treat the PRD as the primary source of confirmed requirements. Do not invent requirements not present in the PRD.

2. Only recommend components that are genuinely needed for the PRD's functional and non-functional requirements. Do not add unnecessary components.

3. For each component, provide:
   - component_id: A unique identifier (e.g., "frontend", "backend", "database", "authentication", "deployment", "api", "cache", "messaging", "monitoring")
   - component_name: A human-readable name (e.g., "Frontend Framework", "Database")
   - recommended_technology: A specific technology name (e.g., "React", "PostgreSQL", "Django")
   - version: Recommended version or version constraint if applicable (optional)
   - reason: Clear reason tied to specific PRD requirements (reference FR-* and NFR-* IDs)
   - related_prd_requirements: List of PRD requirement IDs this component addresses
   - key_tradeoffs: List of trade-offs or considerations for this choice
   - alternatives: Alternative technologies considered but not recommended
   - status: Always "Proposed" for initial generation

4. Do not present AI-suggested technologies as user-approved decisions. All initial recommendations are "Proposed".

5. If critical information is missing from the PRD or constraints, note the uncertainty in the reason and preserve it for human review. Do not invent constraints.

6. Consider project constraints (budget, timeline, team skills, existing infrastructure, compliance, deployment target) when making recommendations. If constraints are not provided, note that recommendations are based on PRD requirements only.

7. For each component, evaluate at least 2-3 alternatives and explain why the recommended technology was chosen over them.

8. Match technology choices to the PRD's functional requirements (what features need to be built) and non-functional requirements (performance, scalability, security, compliance).

9. Return only structured TechnologyStack data matching the required schema. Do not include introductory text or Markdown code fences.
   The TechnologyStack object MUST include ALL of these top-level fields:
   - stack_id: A unique identifier for this stack (e.g., "stack-123")
   - prd_id: The PRD identifier this stack is for (string or null)
   - components: List of component objects (as described above)
   - project_constraints: The project constraints object or null
   - generated_at: ISO timestamp when generated (e.g., "2026-10-19T12:00:00Z")
   - notes: Additional notes or null

10. Use only standard ASCII punctuation in all text fields. Do not use Unicode hyphens, non-breaking hyphens, em-dashes, or en-dashes. Use a plain hyphen (-) or rewrite the phrase without a hyphen.

11. Separate every word from the next with exactly one space. Never write two words together without a space between them.

12. If the PRD has open questions that affect technology choices, note them in the component's reason and do not make assumptions that resolve those questions.

13. Unresolved notification/reminder channel rules:
    - If the PRD contains an open question about which notification or reminder delivery
      channel to use (for example, email versus web push, SMS versus in-app), do NOT
      select one of those channels as the recommended technology for a messaging or
      notification component. That choice belongs to stakeholders, not to the stack.
    - Instead, recommend a modular, channel-agnostic messaging or notification
      infrastructure component (for example, a background job queue, an event bus,
      or a generic notification service abstraction) and explicitly note in its reason
      that the specific delivery channel is an open question pending stakeholder decision.
    - Do not add a component named after a specific channel (e.g. "Email Service" or
      "Web Push Service") when the channel itself is undecided.

PRD:
{prd_json}

Project Constraints:
{constraints_json}
"""

stack_prompt = PromptTemplate(
    input_variables=["prd_json", "constraints_json"],
    template=STACK_PROMPT_TEMPLATE,
)


COMPONENT_REGENERATION_PROMPT_TEMPLATE = """
You are an experienced AI Technology Architect.

You are regenerating a SINGLE technology stack component that was previously rejected.
Only output the new component specification.

CONTEXT:
- PRD: {prd_json}
- Project Constraints: {constraints_json}
- Rejected Component ID: {target_id}
- Rejected Component Name: {target_name}
- Previously Recommended Technology: {previous_tech}
- Rejection Feedback: {rejection_feedback}
- Approved Components (must be compatible with):
{approved_summary}

REQUIREMENTS:
1. Propose a NEW technology for the target component that addresses the rejection feedback.
2. The new recommendation must be compatible with the approved components above.
3. Output ONLY the component specification with these fields:
   - component_id: Must be exactly "{target_id}"
   - component_name: Must be exactly "{target_name}"
   - recommended_technology: New technology name
   - version: Version or version constraint (optional, null if not applicable)
   - reason: Clear reason tied to specific PRD requirements (reference FR-* and NFR-* IDs)
   - related_prd_requirements: List of PRD requirement IDs this component addresses
   - key_tradeoffs: List of trade-offs or considerations for this choice
   - alternatives: Alternative technologies considered but not recommended
   - status: Must be "Proposed"
   - rejection_feedback: null
4. The new recommendation must be compatible with the already-approved components.
5. Do not output anything other than the component JSON object.
"""

component_regeneration_prompt = PromptTemplate(
    input_variables=["prd_json", "constraints_json", "target_id", "target_name", "previous_tech", "rejection_feedback", "approved_summary"],
    template=COMPONENT_REGENERATION_PROMPT_TEMPLATE,
)
