import json
import time
from datetime import datetime, timezone
from typing import Optional, Union

from genai.chains import get_llm
from genai.tech_stack.schema import (
    ComponentDecision,
    ProjectConstraints,
    StackComponent,
    StackRegenerationRequest,
    TechnologyStack,
)
from genai.prd.schema import PRD
from genai.tech_stack.prompt import (
    component_regeneration_prompt,
    stack_prompt,
)
from langchain_core.output_parsers import PydanticOutputParser


def _make_strict_schema(schema: dict) -> dict:
    """
    Convert a Pydantic-generated JSON Schema into Groq strict-mode form.

    Groq's strict mode (constrained decoding) requires every object to set
    "additionalProperties" to false and to list every property in "required".
    Pydantic marks fields that have defaults as optional and can emit "default",
    so both are normalised here. The schema is mutated in place and returned.
    """
    if isinstance(schema, dict):
        properties = schema.get("properties")
        if isinstance(properties, dict):
            schema["required"] = list(properties.keys())
            schema["additionalProperties"] = False
        schema.pop("default", None)
        for value in schema.values():
            _make_strict_schema(value)
    elif isinstance(schema, list):
        for item in schema:
            _make_strict_schema(item)
    return schema


_STACK_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "technology_stack",
        "strict": True,
        "schema": _make_strict_schema(TechnologyStack.model_json_schema()),
    },
}

_MAX_COMPLETION_TOKENS = 16384


def _build_constraints_json(constraints: Optional[ProjectConstraints]) -> str:
    """Serialize project constraints to JSON string for prompt."""
    if constraints is None:
        return "{}"
    return json.dumps(constraints.model_dump(exclude_none=True), ensure_ascii=False)


def _generate_stack_id() -> str:
    """Generate a unique stack ID based on timestamp."""
    return f"stack-{int(time.time() * 1000)}"


def _find_component(stack: TechnologyStack, component_id: str, context: str = "stack") -> StackComponent:
    """Find a component in the stack by ID or raise ValueError."""
    for component in stack.components:
        if component.component_id == component_id:
            return component
    raise ValueError(f"Component '{component_id}' not found in {context}")


def _approve_component(stack: TechnologyStack, component_id: str) -> TechnologyStack:
    """Approve a component in the stack."""
    component = _find_component(stack, component_id, context="stack")
    if component.status == "Rejected":
        raise ValueError(f"Cannot approve component '{component_id}': it was previously rejected. Regenerate it first.")
    component.status = "Approved"
    return stack


def _reject_component(stack: TechnologyStack, component_id: str, feedback: str) -> TechnologyStack:
    """Reject a component in the stack with feedback."""
    if not feedback or not feedback.strip():
        raise ValueError("Rejection feedback is required when rejecting a component")
    component = _find_component(stack, component_id, context="stack")
    if component.status == "Approved":
        raise ValueError(f"Cannot reject component '{component_id}': it is already approved. Unapprove it first if needed.")
    if component.status == "Rejected":
        raise ValueError(f"Cannot reject component '{component_id}': it is already rejected. Regenerate it first.")
    component.status = "Rejected"
    component.rejection_feedback = feedback.strip()
    return stack


def _sanitize_error_message(error_msg: str) -> str:
    """Sanitize error message to remove potential API keys or secrets."""
    import re
    # Match sk- followed by 16+ alphanumeric (common API key patterns)
    sanitized = re.sub(r'sk-[a-zA-Z0-9]{16,}', '[REDACTED]', error_msg)
    # Match any 32+ alphanumeric sequence (potential keys)
    sanitized = re.sub(r'[a-zA-Z0-9]{32,}', '[REDACTED]', sanitized)
    return sanitized


def _regenerate_component(
    request: StackRegenerationRequest,
    client,
    model_name: str,
) -> TechnologyStack:
    """Regenerate a single rejected component while preserving all others exactly."""
    parser = PydanticOutputParser(pydantic_object=StackComponent)

    current_stack = request.current_stack
    target_id = request.component_to_regenerate

    target_component = _find_component(current_stack, target_id, context="current stack")
    if target_component.status != "Rejected":
        raise ValueError(f"Component '{target_id}' is not in 'Rejected' status; only rejected components can be regenerated")

    # Build context for the regeneration
    approved_components = [c for c in current_stack.components if c.status == "Approved"]
    approved_summary = "\n".join([
        f"- {c.component_name} ({c.component_id}): {c.recommended_technology} - {c.reason}"
        for c in approved_components
    ]) if approved_components else "None"

    prd_json = json.dumps({
        "note": "PRD context is implied from original generation. Regenerating only the rejected component.",
    }, ensure_ascii=False)

    formatted_prompt = (
        component_regeneration_prompt.format(
            prd_json=prd_json,
            constraints_json=_build_constraints_json(request.project_constraints),
            target_id=target_component.component_id,
            target_name=target_component.component_name,
            previous_tech=target_component.recommended_technology,
            rejection_feedback=request.rejection_feedback,
            approved_summary=approved_summary,
        )
        + "\n\n"
        + parser.get_format_instructions()
    )

    try:
        response = client.chat.completions.create(
            model=model_name,
            messages=[{"role": "user", "content": formatted_prompt}],
            temperature=0.2,
            max_completion_tokens=_MAX_COMPLETION_TOKENS,
            response_format={"type": "json_object"},
        )
    except Exception as e:
        raise RuntimeError(f"Stack component regeneration failed during model API call: {_sanitize_error_message(str(e))}") from e

    if not response or not getattr(response, "choices", None):
        raise RuntimeError("Model returned an empty response with no completion choices.")

    choice = response.choices[0]
    finish_reason = getattr(choice, "finish_reason", None)
    message = getattr(choice, "message", None)
    response_text = getattr(message, "content", None) if message else None

    if not response_text or not response_text.strip():
        if finish_reason == "length":
            raise RuntimeError(
                f"Model output was truncated at the max_completion_tokens limit "
                f"({_MAX_COMPLETION_TOKENS}) before any content was produced."
            )
        raise RuntimeError("Model returned an empty content body.")

    # Parse response as JSON to extract the component
    try:
        component_data = json.loads(response_text)
    except json.JSONDecodeError as e:
        if finish_reason == "length":
            raise ValueError(
                f"Model output was truncated at the max_completion_tokens limit "
                f"({_MAX_COMPLETION_TOKENS}); the component JSON is incomplete. ({e})"
            ) from e
        raise ValueError(f"Failed to parse model output as JSON: {e}") from e

    # Validate and parse the regenerated component
    try:
        regenerated_component = StackComponent(**component_data)
    except Exception as e:
        raise ValueError(f"Failed to parse and validate regenerated component: {e}") from e

    # Validate the regenerated component
    if regenerated_component.component_id != target_id:
        raise ValueError(f"Regenerated component ID mismatch: expected '{target_id}', got '{regenerated_component.component_id}'")

    if regenerated_component.status != "Proposed":
        raise ValueError(f"Regenerated component must have status 'Proposed', got '{regenerated_component.status}'")

    if regenerated_component.rejection_feedback is not None:
        raise ValueError("Regenerated component must have rejection_feedback = null")

    new_components = [
        regenerated_component if c.component_id == target_id else c
        for c in current_stack.components
    ]

        # Create the updated stack and keep the existing IDs.
    regenerated_stack = TechnologyStack(
        stack_id=current_stack.stack_id,
        prd_id=current_stack.prd_id,
        components=new_components,
        project_constraints=(
            request.project_constraints
            if request.project_constraints is not None
            else current_stack.project_constraints
        ),
        generated_at=datetime.now(timezone.utc).isoformat(),
        notes=None,
    )

    return regenerated_stack


def _make_stack_parser() -> PydanticOutputParser:
    """Create a PydanticOutputParser for TechnologyStack."""
    return PydanticOutputParser(pydantic_object=TechnologyStack)


def generate_technology_stack(
    prd: Union[PRD, dict],
    constraints: Optional[Union[ProjectConstraints, dict]] = None,
    *,
    prd_id: str,
) -> TechnologyStack:
    """
    Generate a technology stack recommendation for the given PRD and constraints.

    Args:
        prd: Validated PRD object or equivalent dictionary.
        constraints: Optional project constraints (budget, timeline, team skills, etc.).
        prd_id: Required identifier tying this stack to a specific PRD document.

    Returns:
        TechnologyStack with Proposed recommendations for each relevant component.

    Raises:
        ValueError: If PRD is invalid, prd_id is missing/empty, or constraints are malformed.
        RuntimeError: If the model API call fails or returns invalid output.
    """
    if prd is None:
        raise ValueError("PRD cannot be None")

    if not prd_id or not str(prd_id).strip():
        raise ValueError("prd_id is required to generate a technology stack.")

    prd_id = str(prd_id).strip()

    if isinstance(prd, dict):
        try:
            prd = PRD.model_validate(prd)
        except Exception as e:
            raise ValueError(f"Invalid PRD dictionary provided: {e}") from e

    if isinstance(constraints, dict):
        try:
            constraints = ProjectConstraints.model_validate(constraints)
        except Exception as e:
            raise ValueError(f"Invalid ProjectConstraints dictionary provided: {e}") from e

    client, model_name = get_llm()
    parser = _make_stack_parser()

    prd_json = json.dumps(prd.model_dump(), ensure_ascii=False)
    constraints_json = _build_constraints_json(constraints)

    formatted_prompt = (
        stack_prompt.format(prd_json=prd_json, constraints_json=constraints_json)
        + "\n\n"
        + parser.get_format_instructions()
    )

    try:
        response = client.chat.completions.create(
            model=model_name,
            messages=[{"role": "user", "content": formatted_prompt}],
            temperature=0.2,
            max_completion_tokens=_MAX_COMPLETION_TOKENS,
            response_format=_STACK_RESPONSE_FORMAT,
        )
    except Exception as e:
        raise RuntimeError(f"Technology stack generation failed during model API call: {_sanitize_error_message(str(e))}") from e

    if not response or not getattr(response, "choices", None):
        raise RuntimeError("Model returned an empty response with no completion choices.")

    choice = response.choices[0]
    finish_reason = getattr(choice, "finish_reason", None)
    message = getattr(choice, "message", None)
    response_text = getattr(message, "content", None) if message else None

    if not response_text or not response_text.strip():
        if finish_reason == "length":
            raise RuntimeError(
                f"Model output was truncated at the max_completion_tokens limit "
                f"({_MAX_COMPLETION_TOKENS}) before any content was produced."
            )
        raise RuntimeError("Model returned an empty content body.")

    # Parse response as JSON first to add missing required fields that strict schema requires
    try:
        response_data = json.loads(response_text)
    except json.JSONDecodeError as e:
        if finish_reason == "length":
            raise ValueError(
                f"Model output was truncated at the max_completion_tokens limit "
                f"({_MAX_COMPLETION_TOKENS}); the stack JSON is incomplete. ({e})"
            ) from e
        raise ValueError(f"Failed to parse model output as JSON: {e}") from e

    # Ensure required fields that strict schema requires are present
    # Use the PRD ID provided by the backend/caller.
    response_data["prd_id"] = prd_id
    if "project_constraints" not in response_data:
        if constraints:
            response_data["project_constraints"] = constraints.model_dump(exclude_none=True)
        else:
            response_data["project_constraints"] = None
    if "notes" not in response_data:
        response_data["notes"] = None
    if "generated_at" not in response_data:
        response_data["generated_at"] = datetime.now(timezone.utc).isoformat()
    if "stack_id" not in response_data:
        response_data["stack_id"] = _generate_stack_id()

    try:
        stack = parser.parse(json.dumps(response_data))
    except Exception as e:
        if finish_reason == "length":
            raise ValueError(
                f"Model output was truncated at the max_completion_tokens limit "
                f"({_MAX_COMPLETION_TOKENS}); the stack JSON is incomplete. ({e})"
            ) from e
        raise ValueError(f"Failed to parse and validate technology stack from model output: {e}") from e

    # Ensure project_constraints is set on the returned stack
    if constraints:
        stack.project_constraints = constraints

    return stack


def apply_component_decision(
    stack: Union[TechnologyStack, dict],
    decision: Union[ComponentDecision, dict],
) -> TechnologyStack:
    """
    Apply an approval or rejection decision to a stack component.

    Args:
        stack: Current technology stack (TechnologyStack or dict).
        decision: ComponentDecision (or dict) with component_id, action, and optional feedback.

    Returns:
        Updated TechnologyStack with the decision applied.

    Raises:
        ValueError: If component_id not found, or invalid action/feedback.
    """
    if isinstance(stack, dict):
        stack_dict = dict(stack)
        if "generated_at" not in stack_dict:
            stack_dict["generated_at"] = datetime.now(timezone.utc).isoformat()
        if "stack_id" not in stack_dict:
            stack_dict["stack_id"] = "stack-auto"
        stack = TechnologyStack.model_validate(stack_dict)
    if isinstance(decision, dict):
        decision = ComponentDecision.model_validate(decision)

    if decision.action == "approve":
        return _approve_component(stack, decision.component_id)
    elif decision.action == "reject":
        return _reject_component(stack, decision.component_id, decision.feedback or "")
    else:
        raise ValueError(f"Invalid action '{decision.action}': must be 'approve' or 'reject'")


def regenerate_rejected_component(
    request: Union[StackRegenerationRequest, dict],
) -> TechnologyStack:
    """
    Regenerate a single rejected component while preserving all approved components.

    Args:
        request: StackRegenerationRequest (or dict) with current stack, component to regenerate,
                 rejection feedback, and optional constraints.

    Returns:
        New TechnologyStack with the rejected component regenerated and approved
        components preserved unchanged.

    Raises:
        ValueError: If component not found, not rejected, or regeneration fails validation.
        RuntimeError: If the model API call fails.
    """
    if isinstance(request, dict):
        request = StackRegenerationRequest.model_validate(request)

    client, model_name = get_llm()
    return _regenerate_component(request, client, model_name)


def get_approved_components(stack: TechnologyStack) -> list[StackComponent]:
    """Return all components with status 'Approved'."""
    return [c for c in stack.components if c.status == "Approved"]


def get_rejected_components(stack: TechnologyStack) -> list[StackComponent]:
    """Return all components with status 'Rejected'."""
    return [c for c in stack.components if c.status == "Rejected"]


def get_pending_components(stack: TechnologyStack) -> list[StackComponent]:
    """Return all components with status 'Proposed'."""
    return [c for c in stack.components if c.status == "Proposed"]


def is_stack_fully_approved(stack: TechnologyStack) -> bool:
    """Check if all components in the stack are approved."""
    return all(c.status == "Approved" for c in stack.components)