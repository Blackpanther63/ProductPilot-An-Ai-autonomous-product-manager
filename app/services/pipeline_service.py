from genai.prd.generator import generate_prd as real_generate_prd

def generate_prd(problem_text: str) -> dict:

    print("REAL GENAI PRD FUNCTION CALLED")

    result = real_generate_prd(problem_text)

    print("REAL GENAI PRD RESPONSE RECEIVED")

    return result.model_dump(mode="json")


def generate_tech_stack(
    prd_content: dict,
    prd_id: str
) -> dict:

    # Step 1: Import the real GenAI function
    from genai.tech_stack.generator import generate_technology_stack

    # Step 2: Display message in terminal
    print("REAL GENAI TECH STACK FUNCTION CALLED")

    # Step 3: Send PRD to real GenAI
    result = generate_technology_stack(
        prd=prd_content,
        prd_id=prd_id
    )

    # Step 4: Display message after receiving output
    print("REAL GENAI TECH STACK RESPONSE RECEIVED")

    # Step 5: Convert GenAI output into a dictionary
    return result.model_dump(mode="json")


def stack_items_for_api(stack_content: dict) -> list[dict]:

    status_mapping = {
        "Proposed": "pending",
        "Approved": "approved",
        "Rejected": "rejected"
    }

    converted_items = []

    for item in stack_content["components"]:

        converted_items.append({
            "component": item["component_id"],
            "technology": item["recommended_technology"],
            "reason": item["reason"],
            "status": status_mapping[item["status"]],
            "component_name": item["component_name"],
            "review_comment": None
        })

    return converted_items


def _compact_prd_for_prompt(prd_content: dict | None) -> str:
    """
    Small version of the PRD for the regeneration prompt.
    Groq free tier allows only ~8000 tokens per minute, so we send only
    the overview and requirement IDs + titles, not the full PRD.
    """
    import json

    if not prd_content:
        return "{}"

    compact = {
        "overview": (prd_content.get("overview") or "")[:1200],
        "functional_requirements": [
            f"{fr.get('id')}: {fr.get('title')}"
            for fr in prd_content.get("functional_requirements", [])
        ],
        "non_functional_requirements": [
            f"{nfr.get('id')}: {nfr.get('title')}"
            for nfr in prd_content.get("non_functional_requirements", [])
        ],
    }
    return json.dumps(compact, ensure_ascii=False)


def regenerate_tech_component(
    component: str,
    old_technology: str,
    rejection_comment: str,
    genai_output: dict | None = None,
    items: list | None = None,
    prd_content: dict | None = None,
) -> dict:
    """
    Real GenAI replacement for a rejected technology (Groq).

    Uses the user's rejection comment, the PRD, and the already approved
    components, and returns a new recommendation for only this component.
    """
    import json
    import time

    from genai.chains import get_llm
    from genai.tech_stack.prompt import component_regeneration_prompt
    from genai.tech_stack.schema import StackComponent

    genai_components = (genai_output or {}).get("components", [])
    target = next(
        (c for c in genai_components if c.get("component_id") == component),
        {},
    )
    target_name = target.get("component_name") or component

    # Components approved so far (from the reviewed items saved in MongoDB)
    approved_lines = []
    for item in items or []:
        if item.get("status") == "approved" and item.get("component") != component:
            approved_lines.append(
                f"- {item.get('component_name') or item.get('component')} "
                f"({item.get('component')}): {item.get('technology')}"
            )
    approved_summary = "\n".join(approved_lines) or "None"

    constraints = (genai_output or {}).get("project_constraints") or {}

    prompt = component_regeneration_prompt.format(
        prd_json=_compact_prd_for_prompt(prd_content),
        constraints_json=json.dumps(constraints, ensure_ascii=False),
        target_id=component,
        target_name=target_name,
        previous_tech=old_technology,
        rejection_feedback=rejection_comment,
        approved_summary=approved_summary,
    )
    prompt += (
        "\n\nIMPORTANT: The user rejected the previous technology. Follow the "
        "rejection feedback above. If the user names a specific technology, "
        "recommend that technology unless it is clearly impossible. Do NOT "
        f"recommend '{old_technology}' again.\n"
        "Return one JSON object with exactly these keys: component_id, "
        "component_name, recommended_technology, version, reason, "
        "related_prd_requirements, key_tradeoffs, alternatives, status, "
        "rejection_feedback."
    )

    client, model_name = get_llm()

    print(f"REAL GENAI REGENERATE: {component} (rejected {old_technology})")

    last_error = None

    for attempt in range(4):
        try:
            response = client.chat.completions.create(
                model=model_name,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                # Small limit: Groq counts max tokens against the 8000 TPM limit
                max_completion_tokens=2048,
                response_format={"type": "json_object"},
            )

            text = response.choices[0].message.content or ""
            data = json.loads(text)

            # Force the fixed fields so the backend can match the component
            data["component_id"] = component
            data["component_name"] = target_name
            data["status"] = "Proposed"
            data["rejection_feedback"] = None

            new_component = StackComponent.model_validate(data)

            if new_component.recommended_technology.strip().lower() == (
                old_technology or ""
            ).strip().lower():
                raise ValueError("Model suggested the same rejected technology again")

            print(f"REAL GENAI REGENERATE DONE: {new_component.recommended_technology}")

            return {
                "component": component,
                "technology": new_component.recommended_technology,
                "reason": new_component.reason,
                "version": new_component.version,
                "related_prd_requirements": new_component.related_prd_requirements,
                "key_tradeoffs": new_component.key_tradeoffs,
                "alternatives": new_component.alternatives,
            }

        except Exception as exc:
            last_error = exc
            message = str(exc)
            print(f"Regenerate attempt {attempt + 1} failed: {type(exc).__name__}: {message[:200]}")

            if "413" in message or "429" in message or "tokens per minute" in message:
                # Groq free tier limit: wait for the next minute window
                time.sleep(65)
            else:
                time.sleep(3)

    raise RuntimeError(f"Could not regenerate '{component}': {last_error}")



def regenerate_stack_with_feedback(
    items: list,
    rejections: list,
    previous_feedback: list | None = None,
    genai_output: dict | None = None,
    prd_content: dict | None = None,
) -> dict:
    """
    Regenerates the whole tech stack in ONE Groq call, using the user's
    rejection comments as constraints (for example "team only knows Python").

    - Rejected components MUST get a new technology that follows the feedback.
    - Pending components can change to stay consistent with the feedback.
    - Approved components stay the same unless they conflict with the feedback.

    Returns {component_id: {technology, reason, change_note, ...}}.
    """
    import json
    import time

    from genai.chains import get_llm

    rejected_ids = {r["component"] for r in rejections}

    current = []
    for item in items:
        current.append({
            "component_id": item.get("component"),
            "component_name": item.get("component_name") or item.get("component"),
            "technology": item.get("technology"),
            "status": (
                "rejected" if item.get("component") in rejected_ids
                else item.get("status")
            ),
        })

    feedback_lines = [
        f"- {r['component']} (rejected {r['technology']}): {r['comment']}"
        for r in rejections
    ]
    for line in previous_feedback or []:
        feedback_lines.append(f"- earlier feedback, {line}")

    constraints = (genai_output or {}).get("project_constraints") or {}

    prompt = f"""You are an experienced software architect.
The user reviewed a technology stack and rejected some components with feedback.
Treat ALL the feedback as hard team constraints for the WHOLE stack
(for example, if the team only knows Python, every component should fit a Python team).

PRD (short):
{_compact_prd_for_prompt(prd_content)}

Project constraints: {json.dumps(constraints, ensure_ascii=False)}

Current stack:
{json.dumps(current, ensure_ascii=False, indent=1)}

User feedback (constraints):
{chr(10).join(feedback_lines)}

Rules:
1. Every component with status "rejected" MUST get a NEW technology that follows the feedback.
   Never repeat the rejected technology. If the user names a technology, use it unless impossible.
2. Components with status "pending" may change if a different choice fits the feedback better.
3. Components with status "approved" must stay EXACTLY the same, unless they clearly conflict
   with the feedback. Only then change them.
4. The final stack must work together as one consistent system.
5. For every component you change, give a short "change_note" saying why (one sentence).

Return ONLY one JSON object:
{{"components": [{{"component_id": "...", "technology": "...", "version": null,
"reason": "short reason tied to FR-/NFR- IDs", "change_note": null or "...",
"key_tradeoffs": ["..."], "alternatives": ["..."], "related_prd_requirements": ["FR-1"]}}]}}
Include EVERY component_id from the current stack exactly once.
"""

    client, model_name = get_llm()
    print(f"REAL GENAI STACK REGENERATE: rejected {sorted(rejected_ids)}")

    valid_ids = {item.get("component") for item in items}
    rejected_old = {r["component"]: (r["technology"] or "").strip().lower() for r in rejections}
    last_error = None

    for attempt in range(4):
        try:
            response = client.chat.completions.create(
                model=model_name,
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3,
                # Keep small: Groq counts max tokens against the 8000 TPM limit
                max_completion_tokens=3000,
                response_format={"type": "json_object"},
            )

            data = json.loads(response.choices[0].message.content or "")
            components = data.get("components") or []

            updates = {}
            for comp in components:
                component_id = comp.get("component_id")
                technology = (comp.get("technology") or "").strip()
                if component_id in valid_ids and technology:
                    updates[component_id] = {
                        "technology": technology,
                        "reason": comp.get("reason") or "",
                        "change_note": comp.get("change_note"),
                        "version": comp.get("version"),
                        "key_tradeoffs": comp.get("key_tradeoffs") or [],
                        "alternatives": comp.get("alternatives") or [],
                        "related_prd_requirements": comp.get("related_prd_requirements") or [],
                    }

            # Every rejected component must have a new, different technology
            for component_id, old_tech in rejected_old.items():
                if component_id not in updates:
                    raise ValueError(f"Model did not return rejected component '{component_id}'")
                if updates[component_id]["technology"].lower() == old_tech:
                    raise ValueError(f"Model repeated the rejected technology for '{component_id}'")

            print("REAL GENAI STACK REGENERATE DONE:",
                  {k: v["technology"] for k, v in updates.items()})
            return updates

        except Exception as exc:
            last_error = exc
            message = str(exc)
            print(f"Stack regenerate attempt {attempt + 1} failed: {type(exc).__name__}: {message[:200]}")
            if "413" in message or "429" in message or "tokens per minute" in message:
                time.sleep(65)  # Groq free tier: wait for the next minute
            else:
                time.sleep(3)

    raise RuntimeError(f"Could not regenerate the tech stack: {last_error}")


def generate_stories(
    prd_content: dict,
    approved_tech_stack: dict
) -> dict:

    from genai.stories.generator import generate_product_backlog

    print("REAL GENAI STORY FUNCTION CALLED")

    result = generate_product_backlog(
        prd=prd_content,
        stack=approved_tech_stack
    )

    print("REAL GENAI STORY RESPONSE RECEIVED")

    return result.model_dump(mode="json")




def review_stack(
    current_stack_content: dict,
    decisions: list[dict]
) -> dict:

    from genai.tech_stack.generator import (
        apply_component_decision,
        regenerate_rejected_component,
    )

    from genai.tech_stack.schema import TechnologyStack

    # Convert saved MongoDB JSON into a GenAI object
    stack = TechnologyStack.model_validate(
        current_stack_content
    )

    # Find components still waiting for review
    pending_ids = {
        component.component_id
        for component in stack.components
        if component.status == "Proposed"
    }

    # Check that submitted decisions are valid
    seen_ids = set()

    for decision in decisions:
        component_id = decision["component"]

        if component_id in seen_ids:
            raise ValueError(
                "Duplicate component decision"
            )

        seen_ids.add(component_id)

        if component_id not in pending_ids:
            raise ValueError(
                f"{component_id} is not pending review"
            )

    # First approve accepted technologies
    for decision in decisions:

        if decision["decision"] == "approved":

            stack = apply_component_decision(
                stack,
                {
                    "component_id": decision["component"],
                    "action": "approve"
                }
            )

    # Then regenerate rejected technologies
    for decision in decisions:

        if decision["decision"] == "rejected":

            feedback = (
                decision.get("comment") or ""
            ).strip()

            if not feedback:
                raise ValueError(
                    "Rejection comment is required"
                )

            stack = apply_component_decision(
                stack,
                {
                    "component_id": decision["component"],
                    "action": "reject",
                    "feedback": feedback
                }
            )

            stack = regenerate_rejected_component(
                {
                    "current_stack": stack.model_dump(
                        mode="json"
                    ),
                    "component_to_regenerate": (
                        decision["component"]
                    ),
                    "rejection_feedback": feedback,
                    "project_constraints": (
                        stack.project_constraints.model_dump(
                            mode="json"
                        )
                        if stack.project_constraints is not None
                        else None
                    )
                }
            )

    # Return updated tech stack as dictionary
    return stack.model_dump(mode="json")


def stack_is_approved(stack_content: dict) -> bool:

    components = stack_content.get("components", [])

    return bool(components) and all(
        item["status"] == "Approved"
        for item in components
    )