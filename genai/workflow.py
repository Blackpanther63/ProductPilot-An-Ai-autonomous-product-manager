"""
Agentic Workflow using LangGraph (Task 4).

This module builds a state-based workflow for customer feedback analysis.
It coordinates LLM analysis, output validation, and conditional retries
so that incomplete results can be analyzed again within a fixed attempt limit.
"""

from typing import Dict, Any, TypedDict  # Provides type hints for the data stored and passed between workflow nodes.
from langgraph.graph import StateGraph, START, END  # Imports LangGraph components to create and connect workflow nodes.

from .chains import get_llm  # Imports the function that creates the Groq client and selects the model.
from app.models.schemas import AllInsights  # Imports the schema defining the expected feedback-analysis output.
from .report import LLMStatsTracker  # Imports the class that tracks API calls, tokens, latency, and errors.
from .analyzer import run_groq_and_measure  # Reuses the existing measured LLM-call helper instead of duplicating its logic.


# ==============================================================================
# WORKFLOW STATE
# ==============================================================================

class GraphState(TypedDict):
    """
    Define the data structure shared by nodes in the LangGraph workflow.

    Each node reads the values it needs from this state and returns updates
    that LangGraph uses for the next step.

    retry_count records the number of analysis attempts made so far.
    is_valid stores the validation result used by the conditional router.
    """

    feedback: str  # Stores the original customer feedback that the model must analyze.
    prompt: str  # Stores the instructions given to the model for the analysis.
    system_prompt: str  # Stores system-level instructions, or an empty string when they are disabled.
    parsed_output: Dict[str, Any]  # Stores the analysis result as a Python dictionary.
    stats: LLMStatsTracker  # Shares the metrics tracker so calls across retries contribute to the same totals.
    retry_count: int  # Records how many analysis attempts have been made.
    is_valid: bool  # Records whether the latest output passed the required-field checks.


# ==============================================================================
# NODE 1 — ANALYZE FEEDBACK
# ==============================================================================

def analyze_node(state: GraphState) -> dict:
    """
    Run one feedback-analysis attempt using the configured Groq model.

    The function retrieves the current configuration, calls the existing
    analyzer helper, converts a successful Pydantic result to a dictionary,
    and updates the workflow state with the output and attempt count.

    Args:
        state: The current workflow state.

    Returns:
        dict: State updates containing parsed output, metrics, and retry count.
    """

    # Initialize the Groq client and retrieve the configured model name.
    # Keeping configuration in get_llm() avoids repeating setup code here.
    llm_client, model_name = get_llm()

    # Reuse the existing tracker so metrics from earlier attempts are preserved.
    # A new tracker is created only if the state does not contain one.
    stats = state.get("stats", LLMStatsTracker())

    # Increment the attempt number because this node is about to make an analysis attempt.
    attempt = state.get("retry_count", 0) + 1

    # Display a message only when this is a later attempt rather than the first one.
    if attempt > 1:
        print(f"  [Workflow] Retrying analysis... (attempt {attempt})")

    # Call the shared analyzer helper to send the feedback and instructions to Groq.
    # Passing the schema allows the helper to validate the response as structured output.
    result = run_groq_and_measure(
        client=llm_client,  # Supplies the initialized Groq client.
        model_name=model_name,  # Selects the model configured for this project.
        instruction_text=state["prompt"],  # Supplies the analysis instructions from the workflow state.
        feedback_text=state["feedback"],  # Supplies the feedback that needs to be analyzed.
        schema=AllInsights,  # Requires the response to match the project's AllInsights schema.
        # Convert an empty system-prompt string to None so no system message is added in that case.
        system_prompt=state.get("system_prompt") or None,
        stats=stats,  # Records API usage and timing in the shared tracker.
    )

    # Convert the validated Pydantic model to a regular dictionary.
    # If the helper returns None, use an empty dictionary so downstream nodes receive a dictionary.
    output = result.model_dump() if result else {}

    # Return only the values this node updates; LangGraph carries them into the workflow state.
    return {
        "parsed_output": output,  # Makes the latest analysis result available to the validation node.
        "stats": stats,  # Preserves the accumulated metrics for later attempts and reporting.
        "retry_count": attempt,  # Saves the current attempt number for retry routing.
    }


# ==============================================================================
# NODE 2 — VALIDATE OUTPUT
# ==============================================================================

def validate_node(state: GraphState) -> dict:
    """
    Check whether the analysis output contains all four required fields.

    An empty list is accepted for pain points and competitor mentions because
    the feedback may contain no supported items for either field.

    Args:
        state: The current workflow state, including parsed_output.

    Returns:
        dict: An update containing the is_valid result.
    """

    # Read the most recent output; use an empty dictionary if it is missing.
    output = state.get("parsed_output", {})

    # A sentiment value must be present and truthy; an empty value fails this check.
    has_sentiment = bool(output.get("sentiment"))

    # Check for None rather than truthiness because [] is a valid result when no pain points are found.
    has_pain_points = output.get("pain_points") is not None

    # An empty competitor list is allowed when the feedback does not mention competitors.
    has_competitors = output.get("competitor_mentions") is not None

    # Require a non-empty summary so the output includes an overall description of the feedback.
    has_summary = bool(output.get("summary"))

    # The output passes only when all four field checks succeed.
    is_valid = has_sentiment and has_pain_points and has_competitors and has_summary

    if is_valid:
        # Confirm that all required fields passed the current validation rules.
        print("  [Workflow] Validation PASSED — all required fields present.")
    else:
        # Build a list containing only fields that failed their checks.
        # This helps identify which required fields are absent or empty.
        missing = [
            field for field, ok in [
                ("sentiment", has_sentiment),  # Check whether sentiment is present.
                ("pain_points", has_pain_points),  # Check whether pain_points is not None.
                ("competitor_mentions", has_competitors),  # Check whether competitor_mentions is not None.
                ("summary", has_summary),  # Check whether summary is non-empty.
            ] if not ok  # Include a field only when its validation check fails.
        ]

        # Display the failed fields to make workflow behavior easier to troubleshoot.
        print(f"  [Workflow] Validation FAILED — missing fields: {missing}")

    # Update the shared state so the conditional router can choose the next step.
    return {"is_valid": is_valid}


# ==============================================================================
# CONDITIONAL ROUTER — CHOOSE THE NEXT STEP
# ==============================================================================

def route_after_validate(state: GraphState) -> str:
    """
    Select the next workflow destination based on validation and attempt count.

    Routing rules:
        - Valid output: finish the workflow.
        - Invalid output with fewer than two attempts: analyze again.
        - Invalid output after two attempts: finish with the available output.

    Returns:
        str: A routing key used by the conditional edges in build_workflow().
    """

    # End the workflow immediately when the latest output passes validation.
    if state.get("is_valid"):
        return "end"

    # Retry only while fewer than two analysis attempts have been recorded.
    # The attempt counter is incremented by analyze_node().
    if state.get("retry_count", 0) < 2:
        return "analyze_node"  # Routes execution back to the analysis node.

    # Stop further attempts to prevent an unlimited retry loop.
    # The current output may be incomplete, but the workflow ends safely.
    print("  [Workflow] Max retries reached. Ending workflow with partial output.")
    return "end"


# ==============================================================================
# BUILD AND COMPILE THE LANGGRAPH WORKFLOW
# ==============================================================================

def build_workflow():
    """
    Create and compile the LangGraph feedback-analysis workflow.

    The graph starts with analyze_node, moves to validate_node, and then
    either finishes or returns to analyze_node when another attempt is allowed.

    Returns:
        A compiled LangGraph workflow that can be executed with invoke().
    """

    # Create a state graph whose data structure is defined by GraphState.
    graph = StateGraph(GraphState)

    # Register the analysis and validation functions as graph nodes.
    graph.add_node("analyze_node", analyze_node)  # Performs an LLM analysis attempt.
    graph.add_node("validate_node", validate_node)  # Checks whether required fields are present.

    # Define the normal forward path: workflow start, then analysis, then validation.
    graph.add_edge(START, "analyze_node")
    graph.add_edge("analyze_node", "validate_node")

    # Let the validation result determine whether the workflow retries or finishes.
    graph.add_conditional_edges(
        "validate_node",  # Evaluate routing after the validation node completes.
        route_after_validate,  # Use this function to choose the next destination.
        {
            "analyze_node": "analyze_node",  # Send invalid output back for another analysis attempt.
            "end": END,  # Finish when output is valid or the attempt limit is reached.
        },
    )

    # Compile the graph into a runnable workflow that can be invoked with an initial state.
    return graph.compile()