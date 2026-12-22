import json
import os
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from typing import Dict, List, Optional, Union

from genai.chains import get_llm
from genai.prd.schema import PRD
from genai.prd.text_utils import normalize_prd_text
from genai.stories.prompt import story_prompt
from genai.tech_stack.generator import _sanitize_error_message
from genai.tech_stack.schema import ProjectConstraints, TechnologyStack
from genai.stories.schema import (
    BacklogCoverageReport,
    ProductBacklog,
    RequirementCoverageItem,
    StoryValidationResult,
    UserStory,
)
from langchain_core.output_parsers import PydanticOutputParser


def _make_strict_schema(schema: dict) -> dict:
    """
    Convert a Pydantic-generated JSON Schema into Groq strict-mode form.

    Groq strict mode requires:
    - Every object specifies "additionalProperties": false
    - Every property is listed in "required"
    - No "default" keys remain in the schema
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


_STORY_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "product_backlog",
        "strict": True,
        "schema": _make_strict_schema(ProductBacklog.model_json_schema()),
    },
}

_MAX_COMPLETION_TOKENS = 16384

# How many times to ask the model for a backlog before giving up.
# The 2nd attempt tells the model which validation errors to fix.
_MAX_GENERATION_ATTEMPTS = 2

# Small words ignored when comparing a story title with its FR (Epic) title.
_TITLE_STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "for", "to", "in", "on", "with", "by",
    "as", "at", "from", "into", "their", "his", "her", "its", "my", "your",
    "user", "users", "feature", "features", "functionality", "system",
    "management", "manage", "managing", "module",
}


def _title_tokens(title: str) -> set:
    """
    Return the meaningful words of a title, lower-cased, with simple plural
    and "-ing" endings removed, so near-identical titles compare equal.
    Example: "Student Sign Up" and "Student Sign-Ups" -> {"student", "sign", "up"}.
    """
    words = re.findall(r"[a-z0-9]+", (title or "").lower())
    tokens = set()
    for word in words:
        if word in _TITLE_STOPWORDS:
            continue
        if len(word) > 5 and word.endswith("ing"):
            word = word[:-3]
        elif len(word) > 2 and word.endswith("s") and not word.endswith(("ss", "us")):
            word = word[:-1]
        tokens.add(word)
    return tokens


def _titles_too_similar(story_title: str, fr_title: str) -> bool:
    """
    True when a story title is the same as, or a near copy of, its FR title.
    Rules: same words, or the story title is mostly a subset of the FR title,
    or at least 80% word overlap (Jaccard).
    """
    story_tokens = _title_tokens(story_title)
    fr_tokens = _title_tokens(fr_title)
    if not story_tokens or not fr_tokens:
        return (story_title or "").strip().lower() == (fr_title or "").strip().lower()
    if story_tokens == fr_tokens:
        return True
    if story_tokens <= fr_tokens and len(story_tokens) / len(fr_tokens) >= 0.6:
        # Story title just repeats most of the Epic title (e.g. "Find Study Partners"
        # vs Epic "Find and Connect with Study Partners").
        return True
    overlap = len(story_tokens & fr_tokens) / len(story_tokens | fr_tokens)
    return overlap >= 0.8


def _build_constraints_json(constraints: Optional[ProjectConstraints]) -> str:
    """Serialize project constraints to JSON string for prompt."""
    if constraints is None:
        return "{}"
    return json.dumps(constraints.model_dump(exclude_none=True), ensure_ascii=False)


def _generate_backlog_id() -> str:
    """Generate a unique backlog ID based on timestamp."""
    return f"backlog-{int(time.time() * 1000)}"


def _build_prd_json(prd: PRD) -> str:
    """Serialize PRD to JSON string for prompt."""
    return json.dumps(prd.model_dump(), ensure_ascii=False)


def _build_stack_json(stack: TechnologyStack) -> str:
    """Serialize only Approved TechnologyStack components to JSON string for prompt."""
    stack_data = {
        "stack_id": stack.stack_id,
        "components": [c.model_dump() for c in stack.components if c.status == "Approved"],
    }
    return json.dumps(stack_data, ensure_ascii=False)


def _detect_circular_dependencies(stories: List[UserStory]) -> List[List[str]]:
    """
    Detect circular dependencies among user stories using DFS.

    Handles self-dependencies (e.g. US-1 -> US-1) and indirect cycles
    (e.g. US-1 -> US-2 -> US-3 -> US-1).
    """
    story_map = {s.id: s for s in stories}
    visited = set()
    rec_stack = set()
    cycles: List[List[str]] = []

    def dfs(node_id: str, path: List[str]):
        if node_id in rec_stack:
            cycle_start = path.index(node_id)
            cycle = path[cycle_start:] + [node_id]
            # Avoid duplicate representations of the same cycle
            if cycle not in cycles:
                cycles.append(cycle)
            return

        if node_id in visited:
            return

        visited.add(node_id)
        rec_stack.add(node_id)
        path.append(node_id)

        story = story_map.get(node_id)
        if story:
            for dep in story.dependencies:
                if dep == node_id:
                    self_cycle = [node_id, node_id]
                    if self_cycle not in cycles:
                        cycles.append(self_cycle)
                elif dep in story_map:
                    dfs(dep, path.copy())

        rec_stack.remove(node_id)
        path.pop()

    for story in stories:
        if story.id not in visited:
            dfs(story.id, [])

    return cycles


def _build_coverage_report(
    stories: List[UserStory],
    prd: PRD,
) -> BacklogCoverageReport:
    """Build coverage report showing which PRD requirements are covered by stories.

    The report tracks overall totals (all requirements) and also separately tracks
    Confirmed vs. Proposed/deferred requirements so stakeholders can clearly see
    confirmed-requirement coverage independently from proposed ones.
    """
    covered_map: Dict[str, List[str]] = defaultdict(list)
    for story in stories:
        for req_id in story.related_prd_requirements:
            covered_map[req_id].append(story.id)

    items: List[RequirementCoverageItem] = []
    for req_type, reqs in (("FR", prd.functional_requirements), ("NFR", prd.non_functional_requirements)):
        for req in reqs:
            story_ids = covered_map.get(req.id, [])
            items.append(RequirementCoverageItem(
                id=req.id,
                title=req.title,
                requirement_type=req_type,
                status=req.status,
                covered=len(story_ids) > 0,
                story_ids=story_ids,
            ))

    total = len(items)
    covered_count = sum(1 for item in items if item.covered)
    coverage_pct = round((covered_count / total) * 100, 1) if total > 0 else 100.0

    # Separate Confirmed vs Proposed/deferred breakdown.
    confirmed_items = [i for i in items if i.status == "Confirmed"]
    proposed_items = [i for i in items if i.status != "Confirmed"]

    confirmed_total = len(confirmed_items)
    confirmed_covered = sum(1 for i in confirmed_items if i.covered)
    confirmed_pct = round((confirmed_covered / confirmed_total) * 100, 1) if confirmed_total > 0 else 100.0

    proposed_total = len(proposed_items)
    proposed_covered = sum(1 for i in proposed_items if i.covered)

    return BacklogCoverageReport(
        total_requirements=total,
        covered_requirements=covered_count,
        coverage_percentage=coverage_pct,
        requirements=items,
        confirmed_total=confirmed_total,
        confirmed_covered=confirmed_covered,
        confirmed_coverage_percentage=confirmed_pct,
        proposed_total=proposed_total,
        proposed_covered=proposed_covered,
    )


def _normalize_backlog(backlog: ProductBacklog) -> ProductBacklog:
    """
    Apply text normalization to every string field in the ProductBacklog.
    Preserves model immutability via model_copy.
    """
    def _clean(value):
        if isinstance(value, str):
            return normalize_prd_text(value)
        if isinstance(value, list):
            return [_clean(item) for item in value]
        if hasattr(type(value), "model_fields"):
            updates = {
                field: _clean(getattr(value, field))
                for field in type(value).model_fields
                if isinstance(getattr(value, field), (str, list))
            }
            return value.model_copy(update=updates)
        return value

    normalized = _clean(backlog)

    # Re-verify unique IDs after normalization
    ids = [s.id for s in normalized.stories]
    if len(ids) != len(set(ids)):
        raise ValueError(
            "Text normalization produced duplicate story IDs; the model output uses inconsistent ID formatting."
        )
    return normalized


def _validate_backlog(
    backlog: ProductBacklog,
    prd: PRD,
    stack: TechnologyStack,
) -> StoryValidationResult:
    """
    Validate a ProductBacklog against PRD and approved TechnologyStack.

    Checks:
    - Unique story IDs (duplicate check)
    - Acceptance criteria presence and non-emptiness
    - Definition of Done presence and non-emptiness
    - Dependency references (valid target stories, no self-deps)
    - Circular dependencies
    - Stack component references (must be Approved components only)
    - PRD requirement references (valid IDs, flag unknown IDs as hard errors, Proposed as warnings)
    - PRD requirement coverage (flag missing Confirmed requirements as warnings)
    - Unresolved PRD open questions flagged for review
    - Epics consistency (existing epic IDs, story references)
    - Description format compliance
    """
    errors: List[str] = []
    warnings: List[str] = []

    story_ids_list = [s.id for s in backlog.stories]
    story_id_set = set(story_ids_list)

    # 1. Duplicate Story IDs
    id_counts = Counter(story_ids_list)
    duplicates = [sid for sid, count in id_counts.items() if count > 1]
    if duplicates:
        errors.append(f"Duplicate story IDs found: {duplicates}")

    # 2. Acceptance Criteria & Definition of Done
    stories_without_ac: List[str] = []
    stories_without_dod: List[str] = []
    for story in backlog.stories:
        if not story.acceptance_criteria or not any(c.strip() for c in story.acceptance_criteria):
            stories_without_ac.append(story.id)
        if not story.definition_of_done or not any(c.strip() for c in story.definition_of_done):
            stories_without_dod.append(story.id)

    if stories_without_ac:
        errors.append(f"Stories missing acceptance criteria: {stories_without_ac}")
    if stories_without_dod:
        errors.append(f"Stories missing Definition of Done: {stories_without_dod}")

    # 3. Dependency References & Self-Dependencies
    invalid_deps: List[str] = []
    for story in backlog.stories:
        for dep in story.dependencies:
            if dep == story.id:
                invalid_deps.append(f"Story {story.id} depends on itself")
            elif dep not in story_id_set:
                invalid_deps.append(f"Story {story.id} depends on non-existent story: {dep}")

    if invalid_deps:
        errors.append(f"Invalid dependency references: {invalid_deps}")

    # 4. Circular Dependencies
    circular_deps = _detect_circular_dependencies(backlog.stories)
    if circular_deps:
        errors.append(f"Circular dependencies detected: {circular_deps}")

    # 5. Technology Stack Component References
    approved_comp_ids = {c.component_id for c in stack.components if c.status == "Approved"}
    unapproved_stack_refs: List[str] = []
    for story in backlog.stories:
        for comp_id in story.related_stack_components:
            if comp_id not in approved_comp_ids:
                unapproved_stack_refs.append(
                    f"Story {story.id} references non-approved stack component: {comp_id}"
                )

    if unapproved_stack_refs:
        errors.append(f"Stories reference non-approved stack components: {unapproved_stack_refs}")

    # 6. PRD Requirement References (Orphan / Invalid References)
    all_prd_ids = {r.id for r in prd.functional_requirements} | {r.id for r in prd.non_functional_requirements}
    confirmed_prd_ids = (
        {r.id for r in prd.functional_requirements if r.status == "Confirmed"}
        | {r.id for r in prd.non_functional_requirements if r.status == "Confirmed"}
    )

    orphan_stories: List[str] = []
    for story in backlog.stories:
        for req_id in story.related_prd_requirements:
            if req_id not in all_prd_ids:
                orphan_stories.append(f"Story {story.id} references unknown PRD requirement: {req_id}")
                errors.append(f"Story {story.id} references unknown PRD requirement: {req_id}")
            elif req_id not in confirmed_prd_ids:
                warnings.append(f"Story {story.id} references Proposed (unconfirmed) PRD requirement: {req_id}")

        if story.source == "PRD" and not story.related_prd_requirements:
            orphan_stories.append(f"Story {story.id} has source 'PRD' but links to no PRD requirements")
            warnings.append(f"Story {story.id} has source 'PRD' but links to no PRD requirements")

    # 7. Confirmed Requirement Coverage
    confirmed_fr_ids = {fr.id for fr in prd.functional_requirements if fr.status == "Confirmed"}
    covered_req_ids = {
        req_id for story in backlog.stories for req_id in story.related_prd_requirements
    }
    missing_requirements = [
        fr_id for fr_id in sorted(confirmed_fr_ids) if fr_id not in covered_req_ids
    ]
    if missing_requirements:
        warnings.append(f"Confirmed PRD requirements with no stories: {missing_requirements}")

    coverage_report = _build_coverage_report(backlog.stories, prd)

    # 8. Flag Unresolved PRD Questions (Task 6)
    unresolved_questions = [q.strip() for q in prd.open_questions if q and q.strip()]
    if unresolved_questions:
        warnings.append(
            f"PRD contains {len(unresolved_questions)} unresolved open question(s): {unresolved_questions}. "
            "Review stories affecting these areas."
        )

    for story in backlog.stories:
        if story.uncertainty_notes:
            warnings.append(
                f"Story {story.id} notes unresolved PRD uncertainty: '{story.uncertainty_notes}'"
            )

    # 9. Epic Consistency
    if backlog.epics:
        epic_ids = {e.id for e in backlog.epics}
        for story in backlog.stories:
            if story.epic_id and story.epic_id not in epic_ids:
                warnings.append(f"Story {story.id} references unknown epic ID: {story.epic_id}")
        for epic in backlog.epics:
            for sid in epic.story_ids:
                if sid not in story_id_set:
                    warnings.append(f"Epic {epic.id} references non-existent story ID: {sid}")

    # 10. Description Format Check
    for story in backlog.stories:
        desc_lower = story.description.lower()
        if not ("as a" in desc_lower or "as an" in desc_lower) or "i want" not in desc_lower or "so that" not in desc_lower:
            warnings.append(
                f"Story {story.id} description does not follow standard 'As a <role>, I want <action>, so that <benefit>' format"
            )

    # 11. Story title must not copy its FR (Epic) title
    fr_titles = {fr.id: fr.title for fr in prd.functional_requirements}
    for story in backlog.stories:
        if story.source != "PRD":
            continue
        for req_id in story.related_prd_requirements:
            fr_title = fr_titles.get(req_id)
            if fr_title and _titles_too_similar(story.title, fr_title):
                errors.append(
                    f"Story {story.id} title '{story.title}' is the same as its Epic "
                    f"{req_id} title '{fr_title}'. Story titles must name one specific "
                    f"action inside the Epic, not repeat the Epic name"
                )
                break

    # 12. Each Confirmed FR should be split into more than one story (warning only)
    stories_per_fr: Dict[str, int] = Counter(
        story.related_prd_requirements[0]
        for story in backlog.stories
        if story.related_prd_requirements
    )
    for fr in prd.functional_requirements:
        if fr.status == "Confirmed" and stories_per_fr.get(fr.id, 0) == 1:
            warnings.append(
                f"Confirmed requirement {fr.id} ('{fr.title}') has only one story; "
                "consider splitting it into smaller stories"
            )

    return StoryValidationResult(
        is_valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        coverage_report=coverage_report,
        missing_requirements=missing_requirements,
        orphan_stories=orphan_stories,
        invalid_dependencies=invalid_deps,
        circular_dependencies=circular_deps,
        unapproved_stack_references=unapproved_stack_refs,
        stories_without_acceptance_criteria=stories_without_ac,
        stories_without_definition_of_done=stories_without_dod,
        unresolved_prd_questions=unresolved_questions,
    )


def _request_backlog(client, model_name, parser, formatted_prompt, prd, stack):
    """Free models fail often (429/empty/cut JSON), so retry and try fallback models."""
    fallbacks = os.environ.get("OPENROUTER_FALLBACK_MODELS", "")
    models = [model_name] + [m.strip() for m in fallbacks.split(",") if m.strip()]
    last_error = None
    for model in models:
        for attempt in range(4):
            try:
                return _request_backlog_once(client, model, parser, formatted_prompt, prd, stack)
            except (RuntimeError, ValueError) as e:
                last_error = e
                print(f"[stories] {model} attempt {attempt + 1} failed: {e}")
                msg = str(e)
                if "413" in msg or "429" in msg or "tokens per minute" in msg:
                    # Groq free tier: tokens-per-minute limit. Wait for the minute window to reset.
                    print("[stories] rate limit hit, waiting 65 seconds...")
                    time.sleep(65)
                else:
                    time.sleep(10 * (attempt + 1))
    raise last_error


def _request_backlog_once(
    client,
    model_name: str,
    parser: PydanticOutputParser,
    formatted_prompt: str,
    prd: PRD,
    stack: TechnologyStack,
) -> ProductBacklog:
    """Call the model once and return the parsed, normalized backlog (not yet validated)."""
    try:
        response = client.chat.completions.create(
            model=model_name,
            messages=[{"role": "user", "content": formatted_prompt}],
            temperature=0.2,
            max_completion_tokens=_MAX_COMPLETION_TOKENS,
            response_format=_STORY_RESPONSE_FORMAT,
        )
    except Exception as e:
        raise RuntimeError(
            f"Product backlog generation failed during model API call: {_sanitize_error_message(str(e))}"
        ) from e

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

    # Parse response as JSON first to ensure top-level defaults
    try:
        response_data = json.loads(response_text)
    except json.JSONDecodeError as e:
        if finish_reason == "length":
            raise ValueError(
                f"Model output was truncated at the max_completion_tokens limit "
                f"({_MAX_COMPLETION_TOKENS}); the backlog JSON is incomplete. ({e})"
            ) from e
        raise ValueError(f"Failed to parse model output as JSON: {e}") from e

    if "backlog_id" not in response_data:
        response_data["backlog_id"] = _generate_backlog_id()
    if "prd_id" not in response_data:
        response_data["prd_id"] = getattr(prd, "id", None) if hasattr(prd, "id") else None
    if "stack_id" not in response_data:
        response_data["stack_id"] = stack.stack_id
    if "generated_at" not in response_data:
        response_data["generated_at"] = datetime.now(timezone.utc).isoformat()
    if "notes" not in response_data:
        response_data["notes"] = None
    if "coverage_report" not in response_data:
        response_data["coverage_report"] = None
    if "epics" not in response_data:
        response_data["epics"] = []

    try:
        backlog = parser.parse(json.dumps(response_data))
    except Exception as e:
        if finish_reason == "length":
            raise ValueError(
                f"Model output was truncated at the max_completion_tokens limit "
                f"({_MAX_COMPLETION_TOKENS}); the backlog JSON is incomplete. ({e})"
            ) from e
        raise ValueError(f"Failed to parse and validate product backlog from model output: {e}") from e

    backlog = _normalize_backlog(backlog)

    # Deterministically enrich metadata and coverage report
    backlog.prd_id = getattr(prd, "id", None) if hasattr(prd, "id") else None
    backlog.stack_id = stack.stack_id
    backlog.coverage_report = _build_coverage_report(backlog.stories, prd)

    return backlog


def generate_product_backlog(
    prd: Union[PRD, dict],
    stack: Union[TechnologyStack, dict],
    constraints: Optional[Union[ProjectConstraints, dict]] = None,
) -> ProductBacklog:
    """
    Generate a product backlog from a validated PRD and approved TechnologyStack.

    Args:
        prd: Validated PRD object or equivalent dictionary.
        stack: TechnologyStack (or dict) with component approval decisions.
        constraints: Optional project constraints (or dict).

    Returns:
        ProductBacklog with validated user stories and coverage report.

    Raises:
        ValueError: If inputs are invalid or generated backlog fails validation.
        RuntimeError: If the model API call fails or returns invalid output.
    """
    if prd is None:
        raise ValueError("PRD cannot be None")
    if stack is None:
        raise ValueError("TechnologyStack cannot be None")

    if isinstance(prd, dict):
        try:
            prd = PRD.model_validate(prd)
        except Exception as e:
            raise ValueError(f"Invalid PRD dictionary provided: {e}") from e

    if isinstance(stack, dict):
        stack_dict = dict(stack)
        if "generated_at" not in stack_dict:
            stack_dict["generated_at"] = datetime.now(timezone.utc).isoformat()
        if "stack_id" not in stack_dict:
            stack_dict["stack_id"] = "stack-auto"
        try:
            stack = TechnologyStack.model_validate(stack_dict)
        except Exception as e:
            raise ValueError(f"Invalid TechnologyStack dictionary provided: {e}") from e

    if isinstance(constraints, dict):
        try:
            constraints = ProjectConstraints.model_validate(constraints)
        except Exception as e:
            raise ValueError(f"Invalid ProjectConstraints dictionary provided: {e}") from e

    approved_components = [c for c in stack.components if c.status == "Approved"]
    if not approved_components:
        raise ValueError("TechnologyStack must have at least one Approved component")

    client, model_name = get_llm()
    parser = PydanticOutputParser(pydantic_object=ProductBacklog)

    prd_json = _build_prd_json(prd)
    stack_json = _build_stack_json(stack)
    constraints_json = _build_constraints_json(constraints)

    formatted_prompt = story_prompt.format(
        prd_json=prd_json,
        stack_json=stack_json,
        constraints_json=constraints_json,
    )


    last_error: Optional[str] = None
    for attempt in range(1, _MAX_GENERATION_ATTEMPTS + 1):
        prompt_text = formatted_prompt
        if last_error:
            # Tell the model exactly what was wrong last time.
            prompt_text = (
                formatted_prompt
                + "\n\nYour previous answer failed validation with these errors. "
                "Fix ALL of them and return the complete corrected backlog:\n"
                + last_error
            )

        backlog = _request_backlog(client, model_name, parser, prompt_text, prd, stack)

        validation = _validate_backlog(backlog, prd, stack)
        if validation.is_valid:
            return backlog

        last_error = "; ".join(validation.errors)
        print(f"Backlog attempt {attempt} failed validation: {last_error}")

    raise ValueError(f"Generated backlog failed validation: {last_error}")


# Public convenience alias for backend integration
generate_user_stories = generate_product_backlog


def validate_product_backlog(
    backlog: Union[ProductBacklog, dict],
    prd: Union[PRD, dict],
    stack: Union[TechnologyStack, dict],
) -> StoryValidationResult:
    """
    Validate an existing ProductBacklog against PRD and TechnologyStack.

    Args:
        backlog: ProductBacklog (or dict) to validate.
        prd: Validated PRD object or equivalent dictionary.
        stack: TechnologyStack (or dict) with component approval decisions.

    Returns:
        StoryValidationResult with validation results.
    """
    if isinstance(backlog, dict):
        backlog = ProductBacklog.model_validate(backlog)
    if isinstance(prd, dict):
        prd = PRD.model_validate(prd)
    if isinstance(stack, dict):
        stack = TechnologyStack.model_validate(stack)

    return _validate_backlog(backlog, prd, stack)