"""
Main Entry Point for the PM Automation R&D interactive CLI.

This script orchestrates three R&D experiments and compares different LLM
prompting techniques. Results are appended to RnD_Testing_Logs.csv.

Configuration switch (edit here, not at runtime):
    USE_SYSTEM_PROMPT = True   → applies the fixed SYSTEM_PROMPT to every chain.
    USE_SYSTEM_PROMPT = False  → no system message is passed to any chain.

Why a code-level switch instead of an interactive choice?
    Running the same feedback + prompts twice — once with and once without the
    System Prompt — produces a fair head-to-head comparison. A code-level switch
    avoids accidentally toggling the mode mid-session and makes the logged CSV
    rows clearly separable by the 'System Prompt Enabled' column.
"""

import sys  # Enables clean program termination and access to standard-output settings.
import json  # Serializes Python dictionaries into readable JSON for display and logging.
import time  # Measures elapsed time with a high-resolution performance counter.
import concurrent.futures  # Provides thread-pool tools for running independent prompt calls concurrently.
from colorama import init, Fore, Style  # Initializes terminal colors used to distinguish prompt labels in the CLI.

# Import the Pydantic schemas used to validate combined and field-specific LLM outputs.
from app.models.schemas import (
    AllInsights, SentimentModel, PainPointsModel,
    CompetitorMentionsModel, SummaryModel
)
from genai.chains import get_llm  # Retrieves the configured Groq client and model name.
from genai.analyzer import run_groq_and_measure, normalize_llm_output  # Sends measured LLM requests and normalizes unusual dash characters in results.
# Import the shared tracker, row builder, CSV logger, and standard column definitions.
from genai.report import (
    LLMStatsTracker, build_experiment_row, log_to_csv, DEFAULT_HEADERS
)
from genai.workflow import build_workflow, GraphState  # Builds and runs the graph-based analysis workflow.
# Fixed system prompt — never entered at runtime.
# Defined once here so a single import keeps Single and Separate prompts identical.
from genai.prompts.feedback.system_prompt import SYSTEM_PROMPT

init(autoreset=True)  # Enables automatic reset of terminal colors after colored output.

if hasattr(sys.stdout, "reconfigure"):  # Check whether this Python stream supports explicit encoding configuration.
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # Helps avoid Unicode display problems in supported terminals.

# Keep configuration in one clearly marked place for repeatable with/without-system runs.
# =============================================================================
# CONFIGURATION SWITCH
# Change this value, then re-run the program. Do NOT alter it at runtime.
# True  → Both Single and Separate Prompt chains receive SYSTEM_PROMPT.
# False → Neither chain receives a system message (no-system baseline run).
# All other inputs (feedback, prompts, model, temperature, schema) remain
# identical between runs so the comparison is fair.
# =============================================================================
USE_SYSTEM_PROMPT = False  # Set True to include SYSTEM_PROMPT; False runs the no-system baseline.


def _active_system_prompt():
    """
    Returns SYSTEM_PROMPT when USE_SYSTEM_PROMPT is True, otherwise None.
    Centralises the switch logic so every experiment reads from one place.
    """
    return SYSTEM_PROMPT if USE_SYSTEM_PROMPT else None  # Centralizes system-prompt selection so experiments use the same setting.


def get_user_prompt(prompt_name):
    """Prompts the user for a single text input and strips whitespace."""
    user_input = input(f"{Fore.RED}{prompt_name}:{Style.RESET_ALL}\n> ")  # Ask the user for the requested prompt and display its label in red.
    return user_input.strip()  # Remove leading/trailing whitespace before the prompt is used.


# Experiment 1 compares one model completion against the separate-prompt approach.
# ---------------------------------------------------------------------------
# EXPERIMENT 1: Single Prompt Analysis
# ---------------------------------------------------------------------------
def run_experiment_1(feedback_input, snippet, prompt_single, llm_client, model_name):
    """
    R&D EXPERIMENT 1: Single Prompt Analysis

    Sends the user's Single Prompt (plus the fixed SYSTEM_PROMPT when enabled)
    to the LLM and extracts all four fields (sentiment, pain points, competitor
    mentions, summary) in one completion.
    """
    sys_prompt = _active_system_prompt()  # Resolve the active system prompt from the configuration switch.
    mode_label = "With-System" if USE_SYSTEM_PROMPT else "No-System"  # Label the run so console output and CSV records identify the configuration.

    print(f"\n[A] SINGLE PROMPT ANALYSIS  [{mode_label}]")  # Mark the start of Experiment 1 in the console output.
    stats = LLMStatsTracker()  # Keep this experiment’s metrics separate from other experiments.

    print("  Running Single Prompt Analysis...")
    result = run_groq_and_measure(  # Reuse the shared helper to call the model and measure its performance.
        client=llm_client,  # Pass the already-created client to avoid reinitializing it for this call.
        model_name=model_name,  # Select the model configured for this run.
        instruction_text=prompt_single,  # Provide the combined instructions for the single-prompt approach.
        feedback_text=feedback_input,  # Supply the customer feedback being analyzed.
        schema=AllInsights,  # Require the combined four-field output schema.
        system_prompt=sys_prompt,  # Include system instructions only when the switch enables them.
        stats=stats  # Collect this call’s tokens, duration, and error information.
    )

    if result:  # Continue formatting only when the analyzer returned a validated result.
        normalized = normalize_llm_output(result.model_dump())  # Convert the Pydantic model to a dictionary, then normalize its text values.
        json_out = json.dumps(normalized, indent=2, ensure_ascii=False)  # Format the result as readable JSON while preserving non-ASCII characters.
    else:
        json_out = ""  # Keep the output blank if the analysis helper returned no result.

    print(  # Print the key performance metrics collected for this experiment.
        f"  Time : {stats.response_time:.2f}s  |  "
        f"Tokens: {stats.total_tokens}  |  Errors: {stats.error_count}"
    )
    print(json_out)  # Display the model output for visual inspection during R&D testing.

    row = build_experiment_row(  # Convert this experiment and its metrics into the standard CSV-row format.
        approach=f"Single-Prompt ({mode_label})",  # Label the method and system-prompt configuration in the report.
        model=model_name,  # Record the model used for this experiment.
        use_system_prompt=USE_SYSTEM_PROMPT,  # Store the configuration switch value for later comparisons.
        prompts=prompt_single,  # Preserve the exact prompt supplied for the single-prompt approach.
        stats=stats,  # Attach this experiment’s collected performance metrics.
        feedback=feedback_input,  # Save the original feedback text in the experiment row.
        snippet=feedback_input,  # Pass the feedback through the compatibility parameter used by the report helper.
        json_out=json_out,  # Store the serialized model output.
    )
    return [row]  # Return a list so the caller can combine rows from multiple experiments.


# Experiment 2 runs four field-specific requests concurrently to reduce wall-clock time.
# ---------------------------------------------------------------------------
# EXPERIMENT 2: Separate / Concurrent Prompts Analysis
# ---------------------------------------------------------------------------
def run_experiment_2(feedback_input, snippet, prompts_dict, llm_client, model_name):
    """
    R&D EXPERIMENT 2: Separate / Concurrent Prompts Analysis

    Runs four independent prompts concurrently.
    Each prompt targets exactly one field (sentiment, pain points, competitors,
    summary), and each chain receives the same fixed SYSTEM_PROMPT (when enabled).
    """
    sys_prompt = _active_system_prompt()  # Select the same system-prompt mode used by the other experiments.
    mode_label = "With-System" if USE_SYSTEM_PROMPT else "No-System"  # Make the current configuration visible in console output and CSV labels.

    print(f"\n[B] SEPARATE / CONCURRENT PROMPTS ANALYSIS  [{mode_label}]")  # Mark the start of Experiment 2 in the console output.
    stats = LLMStatsTracker()  # Track all four sub-calls as one experiment-level metric collection.
    
    tasks = [  # Pair each output field with its dedicated prompt and validation schema.
        ("sentiment", prompts_dict["sentiment"], SentimentModel),  # This prompt asks only for sentiment.
        ("pain_points", prompts_dict["pain_points"], PainPointsModel),  # This prompt asks only for pain points.
        ("competitor", prompts_dict["competitor"], CompetitorMentionsModel),  # This prompt asks only for competitor mentions.
        ("summary", prompts_dict["summary"], SummaryModel)  # This prompt asks only for a concise summary.
    ]

    print("  Running Separate / Concurrent Prompts Analysis...")  # Tell the user that the four independent analyses are about to run.
    
    wall_clock_start = time.perf_counter()  # Start wall-clock timing to measure the concurrent group as the user experiences it.
    results = {}  # Initialize the result container; it is populated after the tasks finish.
    
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as executor:  # Run up to four independent API calls at the same time to reduce wall-clock delay.
        future_to_key = {  # Map each submitted task back to its output-field name.
            executor.submit(  # Submit one analyzer call to the thread pool for each prompt/schema pair.
                run_groq_and_measure,  # Reuse the measured analyzer helper in each worker thread.
                llm_client,  # Share the configured client with each call.
                model_name,  # Use the same model across the separate-prompt comparison.
                prompt_text,  # Supply the prompt for the current field.
                feedback_input,  # Analyze the same feedback in every sub-call.
                schema,  # Validate each sub-call against the schema for its field.
                sys_prompt,  # Apply the configured system prompt consistently across the calls.
                stats  # Share the tracker so token and call metrics accumulate together.
            ): key 
            for key, prompt_text, schema in tasks  # Keep the mapping between each submitted future and its result key.
        }
        
        # Initialize flat results with sensible defaults
        results = {  # Provide safe fallback values if a sub-call returns no usable result.
            "sentiment": "Neutral",  # Neutral is the fallback when sentiment is unavailable.
            "pain_points": [],  # An empty list means no pain points were returned.
            "competitor_mentions": [],  # An empty list means no competitor mentions were returned.
            "summary": ""  # An empty string means no summary was returned.
        }
        
        for future in concurrent.futures.as_completed(future_to_key):  # Process each task as soon as it finishes, rather than waiting in submission order.
            key = future_to_key[future]  # Identify which output field belongs to the completed task.
            try:
                res = future.result()  # Retrieve the worker result; exceptions raised in the worker surface here.
                if res:  # Only map values from a non-empty validated result.
                    res_dict = res.model_dump()  # Convert the Pydantic response into a dictionary for field extraction.
                    if key == "sentiment":
                        results["sentiment"] = res_dict.get("sentiment", "Neutral")  # Extract sentiment while retaining the neutral fallback if the key is absent.
                    elif key == "pain_points":
                        results["pain_points"] = res_dict.get("pain_points", [])  # Extract pain points, defaulting to an empty list if the key is absent.
                    elif key == "competitor":
                        results["competitor_mentions"] = res_dict.get("competitor_mentions", [])  # Extract competitor mentions, defaulting to an empty list if the key is absent.
                    elif key == "summary":
                        results["summary"] = res_dict.get("summary", "")  # Extract the summary, defaulting to an empty string if the key is absent.
            except Exception as exc:
                print(f"    Sub-chain {key} generated an exception: {exc}")  # Report a failed sub-call without immediately stopping the other completed results.
                
    wall_clock_end = time.perf_counter()  # Stop the wall-clock timer after all submitted tasks have been handled.
    
    # Fix wall-clock time for concurrent runs (stats currently sums them sequentially)
    stats.response_time = wall_clock_end - wall_clock_start  # Use elapsed concurrent time rather than summing individual call durations.

    normalized_combined = normalize_llm_output(results)  # Normalize all combined text values before they are printed or logged.
    json_out = json.dumps(normalized_combined, indent=2, ensure_ascii=False)  # Serialize the combined output as readable JSON.

    print(  # Show the elapsed time, token usage, and captured errors for Experiment 2.
        f"  Time : {stats.response_time:.2f}s  |  "
        f"Tokens: {stats.total_tokens}  |  Errors: {stats.error_count}"
    )
    print(json_out)  # Display the combined four-field output.

    prompts_text = (  # Store all four prompts in one readable string for the CSV report.
        f"Sentiment: {prompts_dict['sentiment']} | "  # Record the sentiment prompt.
        f"Pain Points: {prompts_dict['pain_points']} | "  # Record the pain-points prompt.
        f"Competitor: {prompts_dict['competitor']} | "  # Record the competitor-mentions prompt.
        f"Summary: {prompts_dict['summary']}"  # Record the summary prompt.
    )
    row = build_experiment_row(  # Build the standard experiment row using the combined metrics and output.
        approach=f"Separate-Prompts-Concurrent ({mode_label})",  # Identify the concurrent separate-prompt approach.
        model=model_name,  # Record the selected model.
        use_system_prompt=USE_SYSTEM_PROMPT,  # Record whether the fixed system prompt was enabled.
        prompts=prompts_text,  # Preserve all four prompt instructions in the report.
        stats=stats,  # Attach the aggregate metrics from the four calls.
        feedback=feedback_input,  # Record the feedback analyzed by all four prompts.
        snippet=feedback_input,  # Keep compatibility with the report helper’s snippet parameter.
        json_out=json_out,  # Save the combined JSON output.
    )
    return [row]  # Return the experiment row in list form for aggregation by main().


# Experiment 3 delegates analysis and validation routing to the LangGraph state machine.
# ---------------------------------------------------------------------------
# EXPERIMENT 3: LangGraph Agentic Workflow
# ---------------------------------------------------------------------------
def run_experiment_3(feedback_input, snippet, prompt_single, model_name):
    """
    R&D EXPERIMENT 3: LangGraph Agentic Workflow

    Executes feedback analysis through an orchestrated LangGraph state machine.
    """
    sys_prompt = _active_system_prompt()  # Select the active system-prompt configuration for this run.
    mode_label = "With-System" if USE_SYSTEM_PROMPT else "No-System"  # Label the workflow run so its output can be distinguished in reports.

    print(f"\n[C] LANGGRAPH AGENTIC WORKFLOW  [{mode_label}]")  # Announce the LangGraph experiment in the console.
    workflow = build_workflow()  # Build the compiled state graph defined in workflow.py.
    stats = LLMStatsTracker()  # Create a tracker dedicated to this workflow run and its retries.

    initial_state = GraphState(  # Prepare the initial values that LangGraph passes between its nodes.
        feedback=feedback_input,  # Provide the feedback to analyze.
        prompt=prompt_single,  # Use the same single-prompt instruction for the workflow experiment.
        system_prompt=sys_prompt if sys_prompt else "",  # LangGraph state expects a string, so use an empty string when disabled.
        parsed_output={},  # Start with no parsed result; the analysis node will populate it.
        stats=stats,  # Share the tracker with the workflow so retries contribute to the metrics.
    )

    print("  Running LangGraph Workflow...")  # Tell the user that workflow execution is starting.
    final_state = workflow.invoke(initial_state)  # Run the graph from the initial state through its configured nodes and routing.

    stats_out = final_state["stats"]  # Retrieve the tracker updated by the workflow nodes.
    normalized_parsed = normalize_llm_output(final_state["parsed_output"])  # Normalize the workflow output before display and logging.
    json_out = json.dumps(normalized_parsed, indent=2, ensure_ascii=False)  # Convert the result to readable JSON text.

    print(  # Display the workflow’s measured time, token usage, and error count.
        f"  Time : {stats_out.response_time:.2f}s  |  "
        f"Tokens: {stats_out.total_tokens}  |  Errors: {stats_out.error_count}"
    )
    print(json_out)  # Print the final workflow output for inspection.

    row = build_experiment_row(  # Convert the workflow result and metrics into the standard CSV row.
        approach=f"LangGraph-Workflow ({mode_label})",  # Label this row as a LangGraph workflow result.
        model=model_name,  # Record the model selected for the run.
        use_system_prompt=USE_SYSTEM_PROMPT,  # Store the system-prompt configuration used by the workflow.
        prompts=prompt_single,  # Record the prompt used to guide the analysis.
        stats=stats_out,  # Include metrics accumulated during workflow execution.
        feedback=feedback_input,  # Preserve the feedback analyzed by the workflow.
        snippet=feedback_input,  # Supply the compatibility snippet argument.
        json_out=json_out,  # Store the serialized workflow output.
    )
    return [row]  # Return the row in the same list format used by the other experiments.


# The main loop coordinates user input, experiments, and persistence of results.
# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------
def main():
    llm_client, model_name = get_llm()  # Initialize the shared Groq client and obtain the model name once per session.

    mode_label = "WITH System Prompt" if USE_SYSTEM_PROMPT else "WITHOUT System Prompt"  # Display a readable label for the active system-prompt mode.

    print("\n" + "=" * 60)  # Print a visual separator for the session header.
    print("  GROQ AI  |  PM Automation R&D Testing Session")  # Identify the application and the current testing session.
    print(f"  Model    : {model_name}")  # Show which model will process the feedback.
    print(f"  Mode     : {mode_label}  (USE_SYSTEM_PROMPT = {USE_SYSTEM_PROMPT})")  # Show the active configuration switch value.
    print("=" * 60)  # Close the session header.

    for run_number in range(1, 9999):  # Allow repeated feedback runs until the user exits or the range ends.
        print(f"\n--- [Run #{run_number}] Enter Feedback ---")  # Label the current run number.
        print("Paste feedback below. (Press Enter to submit, type EXIT to quit)")  # Explain how to submit feedback or exit the program.

        try:  # Handle terminal end-of-input and keyboard interruption gracefully.
            feedback_input = input("> ").strip()  # Read the feedback and remove surrounding whitespace.
        except (EOFError, KeyboardInterrupt):
            sys.exit(0)  # Exit cleanly if the input stream closes or the user interrupts the session.

        if feedback_input.upper() == "EXIT":  # Make the EXIT command case-insensitive.
            sys.exit(0)  # End the program immediately when the user requests exit.

        if not feedback_input:  # Reject blank feedback so the experiments do not run on empty text.
            print("Feedback cannot be empty. Please try again.")  # Tell the user why this input cannot be processed.
            continue  # Skip the remaining steps and ask for feedback again.

        feedback_clean = feedback_input.strip()  # Keep a trimmed version of feedback for all experiment calls.

        print(f"\n--- [Run #{run_number}] Enter Prompts ---")  # Indicate that the program is now collecting prompt instructions.

        print(f"\n{Fore.RED}==================== SINGLE PROMPT ===================={Style.RESET_ALL}")  # Visually separate the single-prompt input section.
        prompt_single = get_user_prompt("Single Prompt")  # Collect the one instruction intended to request all output fields.

        print(f"\n{Fore.RED}================ SEPARATE PROMPTS ===================={Style.RESET_ALL}")  # Visually separate the four-prompt input section.
        prompt_sentiment = get_user_prompt("1. Sentiment")  # Collect the instruction for sentiment analysis.
        prompt_pain      = get_user_prompt("2. Pain Points")  # Collect the instruction for pain-point extraction.
        prompt_comp      = get_user_prompt("3. Competitor Mentions")  # Collect the instruction for competitor-mention extraction.
        prompt_summary   = get_user_prompt("4. Summary")  # Collect the instruction for summary generation.

        if not all([prompt_single, prompt_sentiment, prompt_pain, prompt_comp, prompt_summary]):  # Ensure every prompt is provided before launching any experiment.
            print("\n  [!] All prompts are required. Please try again.")  # Explain that at least one required prompt is missing.
            continue  # Return to the next input cycle instead of running incomplete experiments.

        print("\n" + "=" * 60)  # Separate user input from experiment output.

        all_rows = []  # Collect rows from each experiment before writing them to CSV.

        all_rows.extend(run_experiment_1(feedback_clean, feedback_clean, prompt_single, llm_client, model_name))  # Run Experiment 1 and add its returned row(s) to the collection.
        print("\n" + "-" * 60)  # Visually separate the results of the first experiment.

        prompts_dict = {  # Associate each separate prompt with the key expected by Experiment 2.
            "sentiment":   prompt_sentiment,  # Map the sentiment prompt to its field.
            "pain_points": prompt_pain,  # Map the pain-points prompt to its field.
            "competitor":  prompt_comp,  # Map the competitor prompt to its field.
            "summary":     prompt_summary,  # Map the summary prompt to its field.
        }
        all_rows.extend(run_experiment_2(feedback_clean, feedback_clean, prompts_dict, llm_client, model_name))  # Run the four concurrent sub-calls and collect the resulting experiment row(s).
        print("\n" + "-" * 60)  # Separate the second experiment from the logging section.

        # LangGraph Workflow omitted for prompt comparisons as requested.
        
        total_written = log_to_csv(all_rows, headers=DEFAULT_HEADERS)  # Append all collected experiment rows using the standard CSV headers.
        print(f"\n  Logged -> RnD_Testing_Logs.csv (appended {total_written} rows)")  # Report how many rows the logger says it appended.
        print("=" * 60)  # Close the output section for this feedback run.


if __name__ == "__main__":  # Run main() only when this file is executed directly, not when imported as a module.
    main()  # Start the interactive R&D session.
