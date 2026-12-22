"""
This module executes Groq API calls and measures LLM performance.
It tracks token usage, response time, and errors for R&D experiments.
"""
import time  # Provides timing functions to measure how long an API call takes.
import re  # Provides regular-expression functions to replace Unicode dash characters.
import json  # Converts Python data into JSON format for the model request.
from typing import Any
from .report import LLMStatsTracker  # Imports the tracker that stores API-call metrics.


def analyze_text(source_type: str, text: str) -> dict[str, Any]:
    """Analyze a document and return the fields persisted by the API."""
    from app.models.schemas import AllInsights
    from genai.chains import get_llm

    client, model_name = get_llm()
    stats = LLMStatsTracker()
    result = run_groq_and_measure(
        client=client,
        model_name=model_name,
        instruction_text=(
            "Analyze the provided product research document. Return its overall "
            "sentiment, key themes, pain points, feature requests, competitor "
            "mentions, and a concise summary. Do not infer unsupported details."
        ),
        feedback_text=f"Document type: {source_type}\n\n{text}",
        schema=AllInsights,
        system_prompt=None,
        stats=stats,
    )

    if result is None:
        detail = stats.errors[-1] if stats.errors else "No valid result was returned"
        raise RuntimeError(f"Document analysis failed: {detail}")

    return normalize_llm_output(result.model_dump())


def normalize_llm_output(data):
    """
    Normalize Unicode dash characters throughout the model output.

    Args:
        data: A string, dictionary, list, or another Python value.

    Returns:
        The same data structure with supported Unicode dashes replaced in strings.
    """
    if isinstance(data, str):  # Check whether the current value is text before replacing characters.
        # Standardize unusual Unicode dashes to avoid inconsistent text in analysis results.
        return re.sub(r'[\u2010-\u2015]', '-', data)

    elif isinstance(data, dict):  # Handle dictionaries so nested values are normalized too.
        # Preserve the dictionary keys while processing each value recursively.
        return {k: normalize_llm_output(v) for k, v in data.items()}

    elif isinstance(data, list):  # Handle lists that may contain strings or nested structures.
        # Normalize each item while keeping the original list structure.
        return [normalize_llm_output(item) for item in data]

    else:  # Handle numbers, booleans, None, and other values not covered above.
        # Return unsupported data types unchanged to avoid altering their meaning.
        return data


def run_groq_and_measure(
    client, model_name, instruction_text, feedback_text,
    schema, system_prompt, stats: LLMStatsTracker
):
    """
    Send a request to the Groq chat-completions API and track its performance.

    The function optionally adds a system prompt, requests JSON output,
    validates the response against a Pydantic schema, and records metrics.

    Returns:
        The validated Pydantic object, or None if an exception occurs.
    """
    # Start a high-resolution timer before preparing and sending the request.
    start_time = time.perf_counter()

    # Keep an empty error message unless an exception occurs.
    error_message = ""

    # Use None as the default when no valid result has been produced.
    parsed_result = None

    # Initialize token counters so they remain available even if the request fails.
    total_t, input_t, output_t = 0, 0, 0

    # Build the list of messages expected by the chat-completions API.
    messages = []

    if system_prompt:  # Add system-level instructions only when a non-empty prompt is provided.
        # This allows the experiment to compare requests with and without a system prompt.
        messages.append({"role": "system", "content": system_prompt})

    # Convert the Pydantic schema into JSON so the model can see the required output structure.
    schema_json = json.dumps(schema.model_json_schema(), indent=2)

    # Combine the task instructions, required JSON structure, and customer feedback into one prompt.
    prompt = (
        f"{instruction_text}\n\n"
        f"You must return your response as a valid JSON object matching this JSON schema:\n"
        f"{schema_json}\n\n"
        f"Feedback:\n{feedback_text}"
    )

    # Add the complete task as the user message in the API request.
    messages.append({"role": "user", "content": prompt})

    try:
        # Send the request to Groq with the selected model and prepared messages.
        response = client.chat.completions.create(
            model=model_name,  # Selects which LLM processes the feedback.
            messages=messages,  # Supplies the system and user messages.
            temperature=0,  # Reduces randomness to support more consistent experimental comparisons.
            response_format={"type": "json_object"}  # Requests a JSON-formatted response.
        )

        # Read the usage information returned by the API, if it is available.
        usage = response.usage

        if usage:  # Token metrics may be unavailable for some responses.
            total_t = usage.total_tokens  # Records the combined input and output token count.
            input_t = usage.prompt_tokens  # Records the tokens sent to the model.
            output_t = usage.completion_tokens  # Records the tokens generated by the model.

        # Extract the text content from the first response choice.
        content = response.choices[0].message.content

        # Parse and validate the returned JSON against the provided Pydantic schema.
        parsed_result = schema.model_validate_json(content)

    except Exception as e:
        # Capture API, parsing, or validation errors so they can be recorded in the experiment metrics.
        error_message = str(e)

    # Stop the timer and calculate elapsed time, including request preparation and processing.
    time_taken = time.perf_counter() - start_time

    # Record token counts, elapsed time, and any captured error in the statistics tracker.
    stats.add_call(total_t, input_t, output_t, time_taken, error_message)

    # Return the validated result; this remains None if processing failed.
    return parsed_result