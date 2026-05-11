"""Time travel demo — list all checkpoints and replay graph from any earlier point."""

import sqlite3
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from langgraph.checkpoint.sqlite import SqliteSaver

from langgraph_agent_lab.graph import build_graph
from langgraph_agent_lab.state import Route, Scenario, initial_state

console = Console()
DB_PATH = "outputs/time_travel_demo.db"

console.rule("[bold blue]TIME TRAVEL DEMO[/bold blue]")
console.print("[dim]LangGraph checkpoints state after every node.[/dim]")
console.print("[dim]get_state_history() lists them all. Replay any checkpoint to branch the timeline.[/dim]\n")

Path(DB_PATH).unlink(missing_ok=True)

conn = sqlite3.connect(DB_PATH, check_same_thread=False)
checkpointer = SqliteSaver(conn=conn)
checkpointer.setup()
graph = build_graph(checkpointer=checkpointer)

# ── STEP 1: Run full error/retry scenario ─────────────────────────────────────
# S05 is ideal: error route generates 3 tool calls + 2 retries = many checkpoints
scenario = Scenario(
    id="S05_error",
    query="Timeout failure while processing request",
    expected_route=Route.ERROR,
    max_attempts=3,
)
state = initial_state(scenario)
cfg = {"configurable": {"thread_id": state["thread_id"]}}

console.print(Panel("[bold]STEP 1 — Run error/retry scenario[/bold]\n"
                    "This generates ~11 checkpoints (one per node visit)."))
result = graph.invoke(state, config=cfg)
console.print(f"  Done. attempt={result['attempt']}, nodes visited={len(result['events'])}\n")

# ── STEP 2: Print full checkpoint history ────────────────────────────────────
console.print(Panel("[bold]STEP 2 — Full checkpoint history (newest ->oldest)[/bold]"))

history = list(graph.get_state_history(cfg))

table = Table(title=f"{len(history)} checkpoints saved to {DB_PATH}", show_lines=False)
table.add_column("#", style="dim", width=3)
table.add_column("Next node(s)", style="cyan")
table.add_column("attempt", justify="right")
table.add_column("events so far", justify="right")

for i, snap in enumerate(history):
    next_str = ", ".join(snap.next) if snap.next else "(end)"
    table.add_row(
        str(i),
        next_str,
        str(snap.values.get("attempt", 0)),
        str(len(snap.values.get("events", []))),
    )
console.print(table)

# ── STEP 3: Time travel — find and replay an earlier checkpoint ───────────────
console.print(Panel("[bold]STEP 3 — Time travel: rewind to right after classify, before any retry[/bold]\n"
                    "snap.next == ('retry',) and attempt == 0 means:\n"
                    "  classify has run, but no retry has happened yet.\n"
                    "Replaying from here re-runs the full retry loop from scratch."))

# Find the first checkpoint where the graph is about to enter the retry node
# (attempt=0 means no retry has incremented it yet)
target = next(
    (s for s in reversed(history) if s.next == ("retry",) and s.values.get("attempt", 0) == 0),
    None,
)

if target is None:
    console.print("[red]Could not find target checkpoint — skipping time travel step.[/red]")
else:
    console.print(
        f"  Found: next={list(target.next)}, attempt={target.values.get('attempt', 0)}, "
        f"events={len(target.values.get('events', []))}"
    )
    console.print("\n  << Replaying from this checkpoint...\n")

    # graph.invoke(None, config=target.config) replays from that exact checkpoint
    replayed = graph.invoke(None, config=target.config)

    table2 = Table(title="Original run vs time-traveled replay", show_lines=True)
    table2.add_column("Run", style="bold")
    table2.add_column("Retries", justify="right")
    table2.add_column("Total nodes", justify="right")
    table2.add_column("Final answer (truncated)")
    table2.add_row(
        "Original",
        str(result["attempt"]),
        str(len(result["events"])),
        (result.get("final_answer") or "")[:55],
    )
    table2.add_row(
        "Time-travel replay",
        str(replayed["attempt"]),
        str(len(replayed["events"])),
        (replayed.get("final_answer") or "")[:55],
    )
    console.print(table2)
    console.print("\n[dim]The replay re-ran the retry loop independently — same logic, fresh execution.[/dim]")

conn.close()
