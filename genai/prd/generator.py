from genai.chains import get_llm
from genai.prd.schema import PRD
from genai.prd.quality_check import check_prd_quality
from genai.prd.prompt import prd_prompt
from genai.prd.text_utils import normalize_prd_text
from langchain_core.output_parsers import PydanticOutputParser

prd_parser = PydanticOutputParser(pydantic_object=PRD)#AI ke text response ko Python object mein badalta hai.


def _make_strict_schema(schema: dict) -> dict:
    """
    Convert a Pydantic-generated JSON Schema into Groq strict-mode form.

    Groq's strict mode (constrained decoding) requires every object to set
    "additionalProperties" to false and to list every property in "required".
    Pydantic marks fields that have defaults (such as open_questions) as
    optional and can emit "default", so both are normalised here. The schema
    is mutated in place and returned.
    """
    if isinstance(schema, dict):
        properties = schema.get("properties") #Schema ke andar jitni bhi fields hain, unki dictionary ko properties variable mein nikalta hai.
        if isinstance(properties, dict): #Agar properties ek dictionary hai, toh aage ke rules apply honge.
            schema["required"] = list(properties.keys())
            schema["additionalProperties"] = False
        # Strict mode guarantees the model always emits the field, so a
        # schema-level default would be inconsistent with that guarantee.
        schema.pop("default", None)
        for value in schema.values(): #Loop chala kar nested objects ke andar bhi recursively yeh rules apply karta hai.
            _make_strict_schema(value)
    elif isinstance(schema, list):
        for item in schema:
            _make_strict_schema(item)
    return schema


# Prebuilt request payload describing the exact PRD structure the model must fill.
# Strict mode prevents missing sections or partial requirements (for example a
# functional requirement missing its priority, status, or source).
_PRD_RESPONSE_FORMAT = {
    "type": "json_schema",
    "json_schema": {
        "name": "prd",
        "strict": True,
        "schema": _make_strict_schema(PRD.model_json_schema()),
    },
}


# Caps the generated response length. The gpt-oss-120b server default was too
# low and produced a truncated PRD (an incomplete final requirement and missing
# trailing sections), so an explicit limit is set. The model supports up to
# 65,536 completion tokens; 16,384 leaves headroom for a full PRD plus the
# model's internal reasoning tokens without approaching that hard ceiling.
_MAX_COMPLETION_TOKENS = 16384 #isliye rakha gaya hai taaki agar bada PRD generate ho, toh achanak beech mein cut (truncate) na ho jaye.
#Lines 1-7: Yeh function ka docstring (explanation) hai jo batata hai ki yeh PRD ke andar ke saare string fields ko normalize (saaf) karta hai, Pydantic ke model_fields use karke field by field chalta hai, aur model_copy se data ko immutable (safe) rakhta hai.

def _normalize_prd(prd: PRD) -> PRD:
    """
    Apply text normalization to every string field in the PRD.

    The function uses model_fields to walk only the fields declared on each
    Pydantic model, so it stays correct if fields are added or renamed.
    It rebuilds the PRD in place via model_copy to preserve immutability.
    """
    def _clean(value):
        """Recursively normalize strings, lists, and requirement objects."""
        if isinstance(value, str):
            return normalize_prd_text(value) #Ek helper function _clean(value) banaya gaya hai. Agar value ek string (str) hai, toh yeh normalize_prd_text(value) function ko call karke text ke ajeeb unicode dashes aur spacing bugs ko theek kar deta hai.
        if isinstance(value, list): #Agar value ek List hai (jaise requirements ki list ya strings ki list), toh yeh list ke har ek item par loop (_clean(item)) chala kar sabko clean karta hai.
            return [_clean(item) for item in value]
        # Normalize string fields on nested Pydantic requirement models.
        # Access model_fields on the class, not the instance, as required
        # by Pydantic V2.11+.
        if hasattr(type(value), "model_fields"):
            updates = {
                field: _clean(getattr(value, field))
                for field in type(value).model_fields
                if isinstance(getattr(value, field), (str, list))
            }
            return value.model_copy(update=updates)
        return value

    normalized_prd = _clean(prd)

    # model_copy skips Pydantic validators, so normalization could collapse two
    # distinct raw IDs (for example "FR\u20111" and "FR-1") into the same value,
    # producing a PRD that violates the schema's unique-ID invariant. Re-check
    # uniqueness on the normalized values before returning.
    normalized_ids = [
        requirement.id
        for requirement in (
            normalized_prd.functional_requirements
            + normalized_prd.non_functional_requirements
        )
    ]
    if len(normalized_ids) != len(set(normalized_ids)):
        raise ValueError(
            "Text normalization produced duplicate requirement IDs; the model "
            "output uses inconsistent ID formatting."
        )

    return normalized_prd


def generate_prd(problem_statement: str) -> PRD:
    if not problem_statement.strip():
        raise ValueError("Problem statement cannot be empty.")

    client, model_name = get_llm()

    formatted_prompt = (
        prd_prompt.format(problem_statement=problem_statement)
        + "\n\n"
        + prd_parser.get_format_instructions() #User ke problem statement ko prompt template mein dalta hai aur parser ki format instructions jodd deta hai.
    )

    try:
        response = client.chat.completions.create(
            model=model_name,
            messages=[
                {
                    "role": "user",
                    "content": formatted_prompt,
                }
            ],
            temperature=0.2,
            max_completion_tokens=_MAX_COMPLETION_TOKENS,
            response_format=_PRD_RESPONSE_FORMAT,
        )
    except Exception as e:
        raise RuntimeError(f"PRD generation failed during model API call: {e}") from e

    if not response or not getattr(response, "choices", None):
        raise RuntimeError("Model returned an empty response with no completion choices.")

    choice = response.choices[0]
    # finish_reason distinguishes output cut off by the token cap ("length")
    # from other failures, so truncation is not misreported as malformed output.
    finish_reason = getattr(choice, "finish_reason", None)
    message = getattr(choice, "message", None)
    response_text = getattr(message, "content", None) if message else None

    if not response_text or not response_text.strip():
        if finish_reason == "length":
            raise RuntimeError(
                "Model output was truncated at the max_completion_tokens limit "
                f"({_MAX_COMPLETION_TOKENS}) before any content was produced. "
                "Increase max_completion_tokens or shorten the response."
            )
        raise RuntimeError("Model returned an empty content body.")

    try:
        validated_prd = prd_parser.parse(response_text)
    except Exception as e:
        if finish_reason == "length":
            raise ValueError(
                "Model output was truncated at the max_completion_tokens limit "
                f"({_MAX_COMPLETION_TOKENS}); the PRD JSON is incomplete. "
                f"Increase max_completion_tokens or shorten the response. ({e})"
            ) from e
        raise ValueError(
            f"Failed to parse and validate PRD from model output: {e}"
        ) from e

    # Normalizes Unicode dashes and spacing artefacts in all string fields.
    # This runs before the quality check so warnings reflect clean text.
    validated_prd = _normalize_prd(validated_prd)

    # Checks for possible content-quality issues.
    # Passes the original problem statement so confirmed NFRs that are
    # explicitly backed by numerical values in the input are not warned about.
    quality_issues = check_prd_quality(validated_prd, problem_statement)

    # Displays warnings without changing the existing PRD return type.
    if quality_issues:
        print("\nPRD Quality Warnings:")
        for issue in quality_issues:
            print(f"- {issue}")
    else:
        print("\nNo issues detected by the basic quality checker.")

    return validated_prd
