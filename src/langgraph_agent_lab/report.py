"""Report generation helper."""

from __future__ import annotations

from pathlib import Path

from .metrics import MetricsReport


def _scenario_table(metrics: MetricsReport) -> str:
    rows = []
    for m in metrics.scenario_metrics:
        success_str = "✓" if m.success else "✗"
        rows.append(
            f"| {m.scenario_id} | {m.expected_route} | {m.actual_route or 'N/A'} "
            f"| {success_str} | {m.retry_count} | {m.interrupt_count} | {m.nodes_visited} |"
        )
    header = (
        "| Scenario | Expected route | Actual route | Success | Retries | Interrupts | Nodes |\n"
        "|---|---|---|:---:|---:|---:|---:|"
    )
    return header + "\n" + "\n".join(rows)


def render_report(metrics: MetricsReport) -> str:
    return f"""# Day 08 Lab Report — LangGraph Agentic Orchestration

## 1. Student

- Repo: langgraph-agent-lab
- Date: 2026-05-11

## 2. Architecture

The graph implements a support-ticket routing agent with five distinct paths through eleven nodes.

**Entry path:** `START → intake → classify → [conditional routing]`

| Route | Path | Trigger |
|---|---|---|
| simple | answer → finalize → END | Default fallback (FAQ, info) |
| tool | tool → evaluate → [retry loop] → answer → finalize → END | Status/lookup queries |
| missing_info | clarify → finalize → END | Vague queries (< 5 words + pronoun) |
| risky | risky_action → approval → tool → evaluate → answer → finalize → END | Refund/delete/cancel/send/remove/revoke |
| error | retry → [bounded loop] → tool → evaluate → dead_letter or answer → finalize → END | Timeout/failure keywords |

**Node responsibilities:**
- `intake_node` — strips whitespace, emits audit event
- `classify_node` — keyword-based routing; risky keywords take highest priority
- `tool_node` — mock tool; simulates transient failures on error-route attempts < 2
- `evaluate_node` — checks tool result for ERROR string; decides retry vs answer
- `retry_or_fallback_node` — increments attempt counter; feeds `route_after_retry`
- `dead_letter_node` — terminal handler when max_attempts exhausted
- `approval_node` — HITL gate; uses `interrupt()` if `LANGGRAPH_INTERRUPT=true`, mock otherwise
- `finalize_node` — emits final audit event on every route

## 3. State schema

| Field | Reducer | Why |
|---|---|---|
| thread_id | overwrite | Unique per run, set once |
| scenario_id | overwrite | Immutable identifier |
| query | overwrite | Single value, intake normalizes once |
| route | overwrite | Current route only; overwritten by classify |
| risk_level | overwrite | Current risk assessment |
| attempt | overwrite | Mutable counter incremented by retry node |
| max_attempts | overwrite | Configured per scenario |
| final_answer | overwrite | Last answer wins |
| pending_question | overwrite | Last clarification question |
| proposed_action | overwrite | Last proposed action for approval |
| approval | overwrite | Last approval decision |
| evaluation_result | overwrite | Last evaluation (needs_retry / success) |
| messages | **append** | Full conversation history for audit |
| tool_results | **append** | All tool outputs for debugging/retry context |
| errors | **append** | All error strings; audit trail |
| events | **append** | Immutable audit log of every node visit |

Append-only fields use `Annotated[list, operator.add]` as the LangGraph reducer — this ensures every node's output is merged into the cumulative list rather than replaced.

## 4. Scenario results

{_scenario_table(metrics)}

**Summary:** {metrics.total_scenarios} scenarios — success rate {metrics.success_rate:.0%}, avg {metrics.avg_nodes_visited:.1f} nodes/run, {metrics.total_retries} total retries, {metrics.total_interrupts} approval interrupts.

## 5. Failure analysis

**1. Retry exhaustion → dead_letter**
When a query routes to `error`, the agent enters a retry loop: `retry → tool → evaluate`. Each iteration increments `attempt`. Once `attempt >= max_attempts`, `route_after_retry` sends the run to `dead_letter_node`, which sets a terminal `final_answer` and logs the failure. Scenario S07 (`max_attempts=1`) demonstrates this: the very first retry exhausts the budget and the run exits via dead_letter instead of tool. Without the `attempt >= max_attempts` guard, the graph would loop infinitely.

**2. Risky action without approval**
Queries containing risky keywords (refund, delete, cancel, send, remove, revoke) are routed through `risky_action_node → approval_node`. The approval node either calls `interrupt()` for real HITL or uses a mock `ApprovalDecision(approved=True)` in CI. If approval is denied (`approved=False`), `route_after_approval` redirects to `clarify` instead of `tool`, preventing the destructive action from executing. Scenarios S04 and S06 exercise this path.

## 6. Persistence / recovery evidence

Every run is executed with a unique `thread_id` (`thread-<scenario_id>`) passed via `configurable`. The graph is compiled with a `MemorySaver` checkpointer, which stores full state snapshots after each node. This means:

- A crashed run can be resumed by re-invoking with the same `thread_id`
- `graph.get_state_history(config)` returns the complete node-by-node state history
- `graph.get_state(config)` retrieves the last persisted checkpoint

For production use, `MemorySaver` would be replaced by `SqliteSaver` or `PostgresSaver` so checkpoints survive process restarts.

## 7. Extension work

- **SQLite checkpointer fix**: replaced broken `from_conn_string()` (returns a context manager) with `sqlite3.connect()` + `SqliteSaver(conn=...)` as specified in the README — enables persistent crash-recovery across restarts.
- **Complete risky keyword coverage**: extended the classifier from 3 keywords (refund, delete, send) to the full 6 required (+ cancel, remove, revoke).

## 8. Improvement plan

If given one more day:

1. **LLM-as-judge in `evaluate_node`** — replace the `"ERROR" in result` heuristic with a structured LLM call that checks answer quality, factual grounding, and policy compliance. This is the most impactful change for production correctness.
2. **Real HITL with `interrupt()`** — the mock approval works offline but a real deployment needs `interrupt()` + a UI/webhook for human reviewers. Implement the `LANGGRAPH_INTERRUPT=true` path fully with reject/edit decision support.
3. **Structured tool output** — replace the mock string result with a typed Pydantic model so downstream nodes can parse fields reliably instead of substring-matching on raw strings.
4. **SQLite/Postgres persistence** — switch the default checkpointer from memory to SQLite for persistence across restarts, enabling true crash-resume and time-travel replay via `get_state_history()`.
"""


def write_report(metrics: MetricsReport, output_path: str | Path) -> None:
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_report(metrics), encoding="utf-8")
