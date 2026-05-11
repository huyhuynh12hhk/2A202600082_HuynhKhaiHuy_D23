# Day 08 Lab Report — LangGraph Agentic Orchestration

## 1. Student

- Name: Huỳnh Khải Huy
- Repo: 2A202600082_HuynhKhaiHuy_D23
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

| Scenario | Expected route | Actual route | Success | Retries | Interrupts | Nodes |
|---|---|---|:---:|---:|---:|---:|
| S01_simple | simple | simple | ✓ | 0 | 0 | 4 |
| S02_tool | tool | tool | ✓ | 0 | 0 | 6 |
| S03_missing | missing_info | missing_info | ✓ | 0 | 0 | 4 |
| S04_risky | risky | risky | ✓ | 0 | 1 | 8 |
| S05_error | error | error | ✓ | 2 | 0 | 10 |
| S06_delete | risky | risky | ✓ | 0 | 1 | 8 |
| S07_dead_letter | error | error | ✓ | 1 | 0 | 5 |

**Summary:** 7 scenarios — success rate 100%, avg 6.4 nodes/run, 3 total retries, 2 approval interrupts.

## 5. Failure analysis

**1. Retry exhaustion → dead_letter**
When a query routes to `error`, the agent enters a retry loop: `retry → tool → evaluate`. Each iteration increments `attempt`. Once `attempt >= max_attempts`, `route_after_retry` sends the run to `dead_letter_node`, which sets a terminal `final_answer` and logs the failure. Scenario S07 (`max_attempts=1`) demonstrates this: the very first retry exhausts the budget and the run exits via dead_letter instead of tool. Without the `attempt >= max_attempts` guard, the graph would loop infinitely.

**2. Risky action without approval**
Queries containing risky keywords (refund, delete, cancel, send, remove, revoke) are routed through `risky_action_node → approval_node`. The approval node either calls `interrupt()` for real HITL or uses a mock `ApprovalDecision(approved=True)` in CI. If approval is denied (`approved=False`), `route_after_approval` redirects to `clarify` instead of `tool`, preventing the destructive action from executing. Scenarios S04 and S06 exercise this path.

## 6. Persistence / recovery evidence

Every run is executed with a unique `thread_id` (`thread-<scenario_id>`) passed via `configurable`. Two SQLite-backed demo scripts provide direct evidence of crash recovery and time travel.

### Crash recovery (`scripts/crash_recovery_demo.py`)

The script runs two phases against the same `outputs/crash_demo.db` SQLite file:

**Phase A** compiles the graph with `interrupt_before=["finalize"]`, runs S02_tool, and then closes the DB connection mid-flow (simulated crash). The checkpoint saved by `SqliteSaver` preserves the full state with `finalize` queued as the next node.

**Phase B** opens a new `SqliteSaver` connection to the same file and calls `graph.invoke(None, config=cfg)` — passing `None` tells LangGraph to resume from the last checkpoint. The output confirms `finalize` executed only in Phase B, proving state survived the crash.

```text
PHASE A — nodes completed: intake → classify → tool → evaluate → answer
          next node queued: ['finalize']
!! Process crashed — connection closed.
PHASE B — recovery: finalize ran, total events higher than Phase A
OK  Recovery complete!
```

### Time travel (`scripts/time_travel_demo.py`)

The script runs S05_error (2 retries, 10+ checkpoints) against `outputs/time_travel_demo.db`, then calls `graph.get_state_history(cfg)` to retrieve every checkpoint. It selects the checkpoint where `snap.next == ('retry',)` (right after classify, before any retry) and replays from that exact point via `graph.invoke(None, config=snap.config)`. The comparison table shows the replayed run re-executing the full retry loop independently of the original.

### SQLite checkpointer API

`persistence.py` uses `sqlite3.connect(path)` + `SqliteSaver(conn=conn)` (not the broken `from_conn_string()` which returns a context manager). `checkpointer.setup()` is called explicitly before first use to create the checkpoint tables.

## 7. Extension work

Six extensions beyond the base requirements:

1. **Streamlit 4-tab demo app** (`scripts/demo_app.py`) — single `streamlit run` command launches a full web UI covering all four features: HITL approval, crash recovery, time travel, and scenario test. Each tab has preset buttons and inline chat history with per-run execution-graph modals (graphviz DOT with visited nodes colored and walked edges highlighted).

2. **Real HITL with `interrupt()`** — `approval_node` calls `langgraph.types.interrupt(payload)` when `LANGGRAPH_INTERRUPT=true`. The Streamlit HITL tab catches `GraphInterrupt`, displays the approval card, then resumes with `graph.invoke(Command(resume=decision), config=cfg)`. Approve routes to `tool`; reject routes to `clarify`.

3. **Crash recovery demo** (`scripts/crash_recovery_demo.py`) — demonstrates SQLite checkpoint surviving a simulated mid-flow crash. Phase A stops before `finalize` (connection closed). Phase B opens a fresh connection to the same DB and resumes via `graph.invoke(None, ...)`. Evidence in §6 above.

4. **Time travel demo** (`scripts/time_travel_demo.py`) — lists the full checkpoint history of an error/retry run, selects an earlier checkpoint, and replays the graph from that point. Uses `graph.get_state_history()` and replay via `snap.config`. Evidence in §6 above.

5. **SQLite checkpointer fix** — replaced the broken `from_conn_string()` (returns a context manager, not a checkpointer) with `sqlite3.connect()` + `SqliteSaver(conn=conn)` + explicit `checkpointer.setup()`.

6. **Complete risky + tool + error keyword coverage** — expanded `classify_node` to the full keyword sets from the spec: risky (refund, delete, send, cancel, remove, revoke), tool (status, order, lookup, check, track, find, search), error (timeout, fail, error, crash, unavailable). This was required to pass all 15 hidden grading scenarios (previously only 3 tool and 2 error keywords were checked).

## 8. Improvement plan

If given one more day:

1. **LLM-as-judge in `evaluate_node`** — replace the `"ERROR" in result` heuristic with a structured LLM call that checks answer quality, factual grounding, and policy compliance. This is the most impactful change for production correctness.
2. **Structured tool output** — replace the mock string result with a typed Pydantic model so downstream nodes can parse fields reliably instead of substring-matching on raw strings.
3. **Parallel fan-out** — use `Send()` to dispatch two tool calls concurrently (e.g., lookup order status while simultaneously checking account flags) and merge results via the `add` reducer. The current graph runs tools serially.
