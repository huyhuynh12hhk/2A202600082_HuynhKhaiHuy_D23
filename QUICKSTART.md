# LangGraph Agent Lab — Quick-Start & Feature Tour

> For coding agents: read this file top-to-bottom once, then execute each command block in order.  
> For humans: use the headings to jump to the feature you want to try.

---

## 1 · What was built

| Deliverable | File | Status |
|---|---|---|
| Core LangGraph workflow (6 routes) | `src/langgraph_agent_lab/` | ✅ |
| All 7 sample scenarios pass (100%) | `outputs/metrics.json` | ✅ |
| Lab report | `reports/lab_report.md` | ✅ |
| **Streamlit 4-tab demo app** | `scripts/demo_app.py` | ✅ bonus |
| HITL web UI (approve / reject) | tab 1 in demo_app | ✅ bonus |
| Crash recovery demo (SQLite) | tab 2 + `scripts/crash_recovery_demo.py` | ✅ bonus |
| Time travel demo (state history) | tab 3 + `scripts/time_travel_demo.py` | ✅ bonus |
| Scenario test (all 7 routes) | tab 4 in demo_app | ✅ bonus |

---

## 2 · Install

```bash
# From repo root — one-time setup
pip install -e ".[dev]"
pip install streamlit          # if not already installed
```

Verify:

```bash
python -c "import langgraph, streamlit; print('OK')"
```

---

## 3 · Run all scenarios (grading check)

```bash
make run-scenarios             # → outputs/metrics.json  (7 sample scenarios)
make grade-local               # validates schema — should print success_rate=100.00%

make run-hidden                # → outputs/hidden_metrics.json  (15 hidden scenarios)
```

Expected output in `outputs/metrics.json`:

```json
{ "success_rate": 1.0, "total_scenarios": 7, "passed": 7 }
```

---

## 4 · Run tests

```bash
make test                      # pytest — all tests should pass
make lint                      # ruff linter — zero errors
```

---

## 4a · Run hidden / extra scenarios

```bash
# Hidden grading scenarios (15 queries, all routes covered)
python -m langgraph_agent_lab.cli run-scenarios \
    --config configs/hidden.yaml \
    --output outputs/hidden_metrics.json

# Validate the hidden results
python -m langgraph_agent_lab.cli validate-metrics \
    --metrics outputs/hidden_metrics.json
# Expected: Metrics valid. success_rate=100.00%
```

Run both files together as one combined batch:

```bash
# Windows (PowerShell)
Get-Content data/sample/scenarios.jsonl, data/sample/scenarios_hidden.jsonl |
    Set-Content outputs/all_scenarios.jsonl

# macOS / Linux
cat data/sample/scenarios.jsonl data/sample/scenarios_hidden.jsonl \
    > outputs/all_scenarios.jsonl
```

Then create `configs/all.yaml`:

```yaml
scenarios_path: outputs/all_scenarios.jsonl
checkpointer: memory
```

```bash
python -m langgraph_agent_lab.cli run-scenarios \
    --config configs/all.yaml \
    --output outputs/all_metrics.json

python -m langgraph_agent_lab.cli validate-metrics \
    --metrics outputs/all_metrics.json
# Expected: 22 scenarios, success_rate=100.00%
```

What the hidden file adds (15 scenarios, `data/sample/scenarios_hidden.jsonl`):

| ID | Query (excerpt) | Expected route |
| --- | --- | --- |
| G01–G02 | "What are your business hours?" … | simple |
| G03–G05 | "Track my shipment…", "Search for invoice…", "Find tickets…" | tool |
| G06–G07 | "Please handle it", "Fix it now" | missing_info |
| G08–G11 | cancel orders, remove profile, revoke tokens, send bulk | risky |
| G12–G13 | "Service unavailable…", "Request failed…" | error |
| G14 | "Critical crash… unrecoverable" (max_attempts=1) | error → dead_letter |
| G15 | "Check **refund** status for order 456" (priority test) | risky |

> **G15** is the priority-test trap: contains both "check" (tool keyword) and "refund" (risky keyword).  
> Risky must win — the classifier checks risky keywords **first**.

---

## 5 · Streamlit demo app (all 4 features in one UI)

```bash
streamlit run scripts/demo_app.py
# Opens http://localhost:8501
```

### Tab 1 — HITL Approval

**Goal:** show the graph pausing mid-flow and waiting for a human decision.

1. Click **🔴 Refund + email** (or any red preset) — the graph runs classify → risky_action → approval and then **pauses**.
2. The approval card appears: risk level, proposed action.
3. Click **✅ Approve** → graph resumes, executes the action, shows final answer.
4. Click **❌ Reject** → graph resumes with rejection, shows clarification message.
5. Click **🟢 Password reset** to see the non-interrupt path (no approval gate, direct answer).
6. Use **🗑️ Clear chat** to reset and try again.

What to check:
- Chat bubbles appear for both user and assistant turns.
- Approval card is shown as an assistant bubble with `⚠️ Workflow paused`.
- After approve/reject the final answer appears as another bubble.
- The **🔗 Chain run details** expander shows each node that ran.

### Tab 2 — Crash Recovery

**Goal:** show SQLite state survives a simulated process crash.

1. Click **💥 Phase A — Run & crash before finalize** — graph runs to just before `finalize`, then the DB connection is closed (crash simulation).
2. The chat shows which nodes completed and that the next queued node is `finalize`.
3. Click **🔄 Phase B — Recover from checkpoint** — a new connection opens the same DB with the same `thread_id` and calls `graph.invoke(None, ...)`.
4. The chat shows the full event trace including `finalize` at the bottom (it ran only in Phase B).

What to check:
- Phase B button is **disabled** until Phase A completes.
- The `finalize` node appears only in Phase B's chain expander.
- Both phases use the same SQLite file: `outputs/crash_demo.db`.

### Tab 3 — Time Travel

**Goal:** show checkpoint history and replaying from any earlier point.

1. Click **▶ Run S05_error scenario** — the error/retry scenario generates 10+ checkpoints.
2. A table appears listing every checkpoint: index, next node, attempt count, events so far.
3. In the **Pick a checkpoint** dropdown, select any row where `next != (end)`.
4. Click **⏪ Replay** — the graph re-runs from that exact moment.
5. A comparison table shows the original run vs the replayed run (retries, nodes, final answer).

What to check:
- Checkpoint table has one row per node visit.
- Replaying from an earlier checkpoint re-runs the retry loop independently.
- The comparison table shows both runs side-by-side in the chat.

### Tab 4 — Scenario Test

**Goal:** interactively test all 7 routing scenarios and custom queries.

1. Click any colored button to run a preset scenario instantly:
   - 🟢 `S01_simple` — direct answer, no tools
   - 🔵 `S02_tool` — tool lookup
   - 🟡 `S03_missing` — asks for clarification
   - 🔴 `S04_risky` / `S06_delete` — risky route with mock approval
   - 🟠 `S05_error` — error + retry loop
   - ⚫ `S07_dead_letter` — exhausts retries → dead letter
2. Each result shows route badge, node count, retry count, and final answer.
3. Expand **🔗 Chain run details** to see the full node trace.
4. Expand **Run metrics** to see `success: true/false`, expected vs actual route.
5. Type any custom query in the chat input to test routing on new input.
6. Click **🔄 Reset** to clear history and start fresh.

What to check:
- `expected_route` matches `actual_route` for all 7 presets (`success: true`).
- Risky scenarios show `approval_observed: true` in metrics.
- Dead-letter scenario shows `dead_letter` route badge.

---

## 6 · Terminal-only demos (no browser needed)

```bash
# Crash recovery — prints phase A/B state to console
python scripts/crash_recovery_demo.py

# Time travel — prints checkpoint history + replay comparison
python scripts/time_travel_demo.py
```

Expected output landmarks:

**crash_recovery_demo.py**
```
PHASE A — ...
  Nodes completed : intake -> classify -> tool -> evaluate -> ...
  Next node queued: ['finalize']
!! Process crashed — connection closed.
PHASE B — ...
OK Recovery complete!
  Total events: <N>   ← higher than Phase A because finalize ran
```

**time_travel_demo.py**
```
STEP 1 — Run error/retry scenario
  Done. attempt=2, nodes visited=...
STEP 2 — Full checkpoint history
  <table with N rows>
STEP 3 — Time travel: rewind ...
  Found: next=['retry'], attempt=0, events=...
  << Replaying from this checkpoint...
  <comparison table: Original run vs Time-travel replay>
```

---

## 7 · File map

```
scripts/
  demo_app.py              ← Streamlit 4-tab chat UI  (main demo)
  crash_recovery_demo.py   ← terminal crash/resume demo
  time_travel_demo.py      ← terminal checkpoint history demo
  hitl_streamlit.py        ← single-demo HITL app (superseded by demo_app.py)

src/langgraph_agent_lab/
  state.py      ← AgentState TypedDict + Scenario model
  nodes.py      ← all 11 node functions
  routing.py    ← conditional edge functions
  graph.py      ← build_graph() — StateGraph wiring
  persistence.py← checkpointer factory (memory / sqlite)
  metrics.py    ← ScenarioMetric + aggregation
  report.py     ← render_report() for lab_report.md
  cli.py        ← make run-scenarios entry point

outputs/
  metrics.json         ← generated by make run-scenarios
  crash_demo.db        ← generated by crash recovery demo
  time_travel_demo.db  ← generated by time travel demo

reports/
  lab_report.md        ← architecture explanation + metrics analysis

data/sample/
  scenarios.jsonl      ← 7 routing scenarios (the test suite)
```

---

## 8 · Key routing rules (for coding agents verifying behavior)

| Keyword(s) in query | Route | HITL fires? |
|---|---|---|
| refund, delete, send, cancel, remove, revoke | `risky` | yes |
| status, order, lookup, check, track, find, search | `tool` | no |
| timeout, fail, error, crash, unavailable | `error` | no |
| Very short/vague (< 5 words with pronouns) | `missing_info` | no |
| Everything else | `simple` | no |

Priority order: **risky > tool > error > missing_info > simple**

Retry loop: `tool → evaluate → retry → tool` (max `max_attempts` times, then `dead_letter`).

---

## 9 · Environment variables

| Variable | Effect |
|---|---|
| `LANGGRAPH_INTERRUPT=true` | Enables real `interrupt()` in `approval_node` (used by HITL tab) |
| _(unset)_ | `approval_node` uses mock approval (used by Scenario Test tab) |

---

## 10 · Troubleshooting

| Symptom | Fix |
|---|---|
| `ModuleNotFoundError: langgraph_agent_lab` | Run `pip install -e ".[dev]"` from repo root |
| `ModuleNotFoundError: streamlit` | Run `pip install streamlit` |
| `sqlite3.OperationalError: no such table` | The demo script forgot `checkpointer.setup()` — already fixed |
| Phase B button stays disabled | Click Phase A first; it sets `cr_a_done = True` |
| Approval gate never appears | Query must contain a risky keyword (refund, delete, send, cancel, remove, revoke) |
| `success_rate < 1.0` in metrics.json | Re-run `make run-scenarios`; check `classify_node` keyword priorities |
