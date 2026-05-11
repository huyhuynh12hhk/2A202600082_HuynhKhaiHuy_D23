"""Crash recovery demo — SQLite checkpointer preserves state across process restarts."""

import sqlite3
from pathlib import Path

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from langgraph.checkpoint.sqlite import SqliteSaver

from langgraph_agent_lab.graph import build_graph
from langgraph_agent_lab.state import Route, Scenario, initial_state

console = Console()
DB_PATH = "outputs/crash_demo.db"

# ── Setup ────────────────────────────────────────────────────────────────────
console.rule("[bold blue]CRASH RECOVERY DEMO[/bold blue]")
console.print("[dim]SQLite checkpointer saves every node's state to disk.[/dim]")
console.print("[dim]If the process dies mid-run, a new process can resume from the last checkpoint.[/dim]\n")

Path(DB_PATH).unlink(missing_ok=True)  # fresh DB for each demo run

scenario = Scenario(
    id="S02_tool",
    query="Please lookup order status for order 12345",
    expected_route=Route.TOOL,
)
state = initial_state(scenario)
cfg = {"configurable": {"thread_id": state["thread_id"]}}

# ── PHASE A: Run until just before finalize ───────────────────────────────────
console.print(Panel("[bold]PHASE A — Run scenario, stop before finalize[/bold]\n"
                    "interrupt_before=[\"finalize\"] pauses the graph after all real work is done\n"
                    "but before the final audit event — simulating a crash mid-flight."))

conn_a = sqlite3.connect(DB_PATH, check_same_thread=False)
checkpointer_a = SqliteSaver(conn=conn_a)
checkpointer_a.setup()  # create checkpoint tables (required on first use)

# interrupt_before stops the graph BEFORE "finalize" runs and checkpoints state to SQLite
graph_a = build_graph(checkpointer=checkpointer_a, interrupt_before=["finalize"])
graph_a.invoke(state, config=cfg)

partial = graph_a.get_state(cfg)
events_done = partial.values.get("events", [])

console.print(f"\n  Nodes completed : [cyan]{' ->'.join(e['node'] for e in events_done)}[/cyan]")
console.print(f"  Next node queued: [yellow]{list(partial.next)}[/yellow]")
console.print(f"  Final answer    : {partial.values.get('final_answer')}")

conn_a.close()  # simulate process termination

console.print("\n[bold red]!! Process crashed — connection closed.[/bold red]")
console.print(f"[dim]State is frozen in {DB_PATH}. The finalize node never ran.[/dim]\n")

# ── PHASE B: New process, recover from SQLite ─────────────────────────────────
console.print(Panel("[bold]PHASE B — New process, recover from checkpoint[/bold]\n"
                    "Open the same DB file, same thread_id.\n"
                    "graph.invoke(None, ...) reads the last checkpoint and resumes."))

conn_b = sqlite3.connect(DB_PATH, check_same_thread=False)
checkpointer_b = SqliteSaver(conn=conn_b)
checkpointer_b.setup()  # idempotent — tables already exist, no data lost

graph_b = build_graph(checkpointer=checkpointer_b)  # no interrupt_before — run to completion
recovered = graph_b.invoke(None, config=cfg)  # None = resume from last checkpoint

console.print("\n[bold green]OK Recovery complete![/bold green]")
console.print(f"  Final answer: {recovered.get('final_answer')}")
console.print(f"  Total events: {len(recovered.get('events', []))}")

table = Table(title="Full event trace after recovery", show_lines=True)
table.add_column("Node", style="cyan")
table.add_column("Event type")
table.add_column("Message")
for e in recovered.get("events", []):
    table.add_row(e["node"], e["event_type"], e["message"])
console.print(table)

console.print("\n[dim]Note: finalize node now appears — it ran only in Phase B after recovery.[/dim]")

conn_b.close()
