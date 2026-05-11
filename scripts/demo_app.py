"""Unified LangGraph Agent Lab — chat UI with live graph panel.

Run:  streamlit run scripts/demo_app.py
"""

import json
import os
import sqlite3
from collections import Counter
from pathlib import Path

import streamlit as st

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.errors import GraphInterrupt
from langgraph.types import Command

from langgraph_agent_lab.graph import build_graph
from langgraph_agent_lab.state import Route, Scenario, initial_state

# ── paths ──────────────────────────────────────────────────────────────────────
OUTPUTS        = Path(__file__).parent.parent / "outputs"
OUTPUTS.mkdir(exist_ok=True)
CRASH_DB       = str(OUTPUTS / "crash_demo.db")
TT_DB          = str(OUTPUTS / "time_travel_demo.db")
SCENARIOS_FILE = Path(__file__).parent.parent / "data" / "sample" / "scenarios.jsonl"

RISKY_KWS = ("refund", "delete", "send", "cancel", "remove", "revoke")

ROUTE_BADGE = {
    "simple":       "🟢 simple",
    "tool":         "🔵 tool",
    "missing_info": "🟡 missing_info",
    "risky":        "🔴 risky",
    "error":        "🟠 error",
    "dead_letter":  "⚫ dead_letter",
}

# ── page ───────────────────────────────────────────────────────────────────────
st.set_page_config(page_title="LangGraph Agent Lab", page_icon="🤖", layout="wide")
st.title("🤖 LangGraph Agent Lab")

# Scale every graphviz SVG to container width, cap height so it fits without scrolling
st.markdown("""
<style>
[data-testid="stGraphVizChart"] svg {
    max-height: 340px !important;
    width: 100% !important;
    height: auto !important;
}
</style>
""", unsafe_allow_html=True)

tab_hitl, tab_crash, tab_time, tab_sc = st.tabs([
    "🔐 HITL Approval",
    "💾 Crash Recovery",
    "⏱️ Time Travel",
    "🧪 Scenario Test",
])


# ── shared helpers ─────────────────────────────────────────────────────────────
def chain_expander(events: list, label: str = "🔗 Chain run details") -> None:
    if not events:
        return
    with st.expander(label, expanded=False):
        for e in events:
            icon = "✅" if e["event_type"] == "completed" else "⏳"
            st.caption(f"{icon} `{e['node']}` → **{e['event_type']}**: {e['message']}")


@st.dialog("Execution Graph", width="large")
def _graph_dialog(events: list, label: str) -> None:
    """Full-size graph modal — opens on button click, unaffected by column width."""
    if label:
        st.caption(label)
    # Override the global max-height cap inside the dialog
    st.markdown(
        "<style>[data-testid='stGraphVizChart'] svg"
        "{ max-height: 580px !important; width:100% !important; height:auto !important; }</style>",
        unsafe_allow_html=True,
    )
    st.graphviz_chart(build_dot(events), use_container_width=True)


def render_messages(msgs: list, key_prefix: str = "msg") -> None:
    for i, m in enumerate(msgs):
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("events"):
                chain_expander(m["events"], m.get("chain_label", "🔗 Chain run details"))
                if st.button("🔍 View execution graph", key=f"{key_prefix}_g_{i}",
                             help="Open full-size graph in a popup"):
                    _graph_dialog(m["events"], m.get("chain_label", ""))
            if m.get("approval"):
                with st.expander("Approval record", expanded=False):
                    st.json(m["approval"])
            if m.get("df") is not None:
                st.dataframe(m["df"], use_container_width=True, hide_index=True)
            if m.get("metrics"):
                with st.expander("Run metrics", expanded=False):
                    st.json(m["metrics"])


def build_dot(events: list) -> str:
    """Generate a graphviz DOT string for a single run's event list.

    Visited nodes are colored green/amber/red; walked edges are
    highlighted in red+bold so the actual execution path is visible.
    """
    counts: Counter = Counter(e["node"] for e in events)
    seq = [e["node"] for e in events]
    # Every consecutive pair of nodes in the event log is a walked edge
    walked: set[tuple[str, str]] = set(zip(seq, seq[1:]))

    def nfill(n: str) -> str:
        if n not in counts:
            return "#2a2a2a"         # not yet visited — dark gray
        if n == "dead_letter":
            return "#922b21"         # terminal failure — red
        if n in {"retry", "risky_action", "approval"}:
            return "#7d6608"         # caution path — amber
        return "#1a6b30"             # normal path — green

    def nlbl(n: str, disp: str) -> str:
        c = counts.get(n, 0)
        return f"{disp}\\nx{c}" if c > 1 else disp

    def edge(u: str, v: str, lbl: str = "") -> str:
        hot = (u, v) in walked
        color  = '"#ff4b4b"' if hot else '"#4a4a4a"'
        pw     = "2.5"       if hot else "1.0"
        style  = '"bold"'    if hot else '"solid"'
        lpart  = f'label="{lbl}" ' if lbl else ""
        return f"  {u} -> {v} [{lpart}color={color} penwidth={pw} style={style}]"

    # Node rows: (id, display label)
    node_rows = [
        ("intake",       "intake"),
        ("classify",     "classify"),
        ("answer",       "answer"),
        ("tool",         "tool"),
        ("evaluate",     "evaluate"),
        ("clarify",      "clarify"),
        ("risky_action", "risky_action"),
        ("approval",     "approval"),
        ("retry",        "retry"),
        ("dead_letter",  "dead_letter"),
        ("finalize",     "finalize"),
    ]

    nd = "\n".join(
        f'  {n} [label="{nlbl(n, d)}" fillcolor="{nfill(n)}"]'
        for n, d in node_rows
    )

    edges = "\n".join([
        edge("START",        "intake"),
        edge("intake",       "classify"),
        edge("classify",     "answer",       "simple"),
        edge("classify",     "tool",         "tool"),
        edge("classify",     "clarify",      "miss.info"),
        edge("classify",     "risky_action", "risky"),
        edge("classify",     "retry",        "error"),
        edge("tool",         "evaluate"),
        edge("evaluate",     "answer",       "success"),
        edge("evaluate",     "retry",        "needs_retry"),
        edge("retry",        "tool",         "loop"),
        edge("retry",        "dead_letter",  "exhausted"),
        edge("risky_action", "approval"),
        edge("approval",     "tool",         "approved"),
        edge("approval",     "clarify",      "rejected"),
        edge("answer",       "finalize"),
        edge("clarify",      "finalize"),
        edge("dead_letter",  "finalize"),
        edge("finalize",     "END"),
    ])

    return f"""digraph G {{
  rankdir=TB
  bgcolor="#0e1117"
  nodesep=0.1
  ranksep=0.18
  node [fontname="Helvetica" fontsize=7 fontcolor=white shape=box style="filled,rounded" margin="0.04,0.02" width=0.45 height=0.18]
  edge [fontname="Helvetica" fontsize=6 fontcolor="#888888" arrowsize=0.4]

  {{ rank=same; answer; clarify; risky_action }}
  {{ rank=same; tool; approval }}
  {{ rank=same; evaluate }}
  {{ rank=same; retry }}
  {{ rank=same; dead_letter }}

  START [shape=circle       fillcolor="#16213e" label="START" width=0.3 height=0.3 fontsize=6]
  END   [shape=doublecircle fillcolor="#16213e" label="END"   width=0.28 height=0.28 fontsize=6]
{nd}

{edges}
}}"""


def node_panel(msgs: list) -> None:
    """Right-side panel: cumulative session summary across all runs."""
    all_events: list[dict] = []
    for m in msgs:
        all_events.extend(m.get("events", []))

    counts: Counter = Counter(e["node"] for e in all_events)

    c1, c2 = st.columns(2)
    c1.metric("Total visits", sum(counts.values()))
    c2.metric("Nodes hit", len(counts))

    st.divider()
    st.caption("Session node activity:")

    NODE_META = [
        ("intake",       "📥", "neutral"),
        ("classify",     "🔀", "neutral"),
        ("answer",       "💬", "success"),
        ("tool",         "🔧", "neutral"),
        ("evaluate",     "🔍", "neutral"),
        ("clarify",      "❓", "success"),
        ("risky_action", "⚠️", "warn"),
        ("approval",     "🔐", "warn"),
        ("retry",        "🔄", "warn"),
        ("dead_letter",  "💀", "error"),
        ("finalize",     "✅", "success"),
    ]

    for node_name, icon, hint in NODE_META:
        count = counts.get(node_name, 0)
        if count > 0:
            dot = "🔴" if node_name == "dead_letter" else ("🟡" if hint in ("warn",) else "🟢")
            suffix = f" ×{count}" if count > 1 else ""
            st.markdown(f"{dot} {icon} `{node_name}`{suffix}")
        else:
            st.caption(f"○ {icon} {node_name}")

    if all_events:
        st.divider()
        last = all_events[-1]
        st.caption(f"Last: **{last['node']}**")
        st.caption("↑ Expand any bubble")
        st.caption("to see its graph")


# ══════════════════════════════════════════════════════════════════════════════
# TAB 1 — HITL APPROVAL
# ══════════════════════════════════════════════════════════════════════════════
with tab_hitl:
    if "h_cp" not in st.session_state:
        st.session_state.h_cp   = MemorySaver()
        st.session_state.h_msgs = []
        st.session_state.h_wait = False
        st.session_state.h_iv   = None
        st.session_state.h_tid  = None

    col_chat, col_nodes = st.columns([3, 1], gap="medium")

    with col_nodes:
        node_panel(st.session_state.h_msgs)

    with col_chat:
        HITL_PRESETS = [
            ("🔴 Refund + email",  "Refund this customer and send confirmation email"),
            ("🔴 Delete account",  "Delete customer account after support verification"),
            ("🔴 Cancel & notify", "Cancel subscription and send cancellation notice"),
            ("🟢 Password reset",  "How do I reset my password?"),
        ]
        st.caption("Quick presets — click to send instantly:")
        preset_cols = st.columns(len(HITL_PRESETS))
        for col, (label, query) in zip(preset_cols, HITL_PRESETS):
            if col.button(label, key=f"h_pre_{label}", use_container_width=True,
                          help=query, disabled=st.session_state.h_wait):
                st.session_state.h_msgs.append({"role": "user", "content": query})
                os.environ["LANGGRAPH_INTERRUPT"] = "true"
                g = build_graph(checkpointer=st.session_state.h_cp)
                expected = Route.RISKY if any(kw in query.lower() for kw in RISKY_KWS) else Route.SIMPLE
                sc    = Scenario(id=f"h-{abs(hash(query)) % 9999}", query=query,
                                 expected_route=expected, requires_approval=(expected == Route.RISKY))
                state = initial_state(sc)
                st.session_state.h_tid = state["thread_id"]
                cfg = {"configurable": {"thread_id": state["thread_id"]}}
                with st.spinner("Thinking…"):
                    try:
                        r = g.invoke(state, config=cfg)
                        st.session_state.h_msgs.append({
                            "role":    "assistant",
                            "content": f"**Route:** {ROUTE_BADGE.get(r.get('route', ''), r.get('route', ''))}\n\n{r.get('final_answer') or r.get('pending_question') or 'Done.'}",
                            "events":  r.get("events", []),
                            "approval": r.get("approval"),
                        })
                    except GraphInterrupt as exc:
                        ints = exc.args[0] if exc.args else ()
                        st.session_state.h_iv   = ints[0].value if ints and hasattr(ints[0], "value") else {}
                        st.session_state.h_wait = True
                st.rerun()

        st.divider()
        render_messages(st.session_state.h_msgs, key_prefix="h")

        if st.session_state.h_wait:
            iv  = st.session_state.h_iv or {}
            cfg = {"configurable": {"thread_id": st.session_state.h_tid}}
            g   = build_graph(checkpointer=st.session_state.h_cp)
            with st.chat_message("assistant"):
                st.warning("⚠️ **Workflow paused — human approval required**")
                ca, cb = st.columns(2)
                ca.metric("Risk level", iv.get("risk_level", "?").upper())
                cb.metric("Status", "PENDING")
                st.info(f"**Proposed action:** {iv.get('proposed_action', '—')}")
                chain_expander(g.get_state(cfg).values.get("events", []), "Nodes completed before pause")
                note = st.text_input("Reviewer comment:", key="h_note", placeholder="Optional")
                cy, cn = st.columns(2)
                with cy:
                    if st.button("✅ Approve", type="primary", use_container_width=True, key="h_yes"):
                        os.environ["LANGGRAPH_INTERRUPT"] = "true"
                        result = g.invoke(Command(resume={"approved": True, "reviewer": "human-operator", "comment": note or "approved"}), config=cfg)
                        st.session_state.h_wait = False
                        st.session_state.h_msgs.append({
                            "role": "assistant",
                            "content": f"✅ **Approved and executed.**\n\n{result.get('final_answer', '')}",
                            "events": result.get("events", []),
                            "approval": result.get("approval"),
                        })
                        st.rerun()
                with cn:
                    if st.button("❌ Reject", use_container_width=True, key="h_no"):
                        os.environ["LANGGRAPH_INTERRUPT"] = "true"
                        result = g.invoke(Command(resume={"approved": False, "reviewer": "human-operator", "comment": note or "rejected"}), config=cfg)
                        st.session_state.h_wait = False
                        st.session_state.h_msgs.append({
                            "role": "assistant",
                            "content": f"❌ **Rejected.**\n\n{result.get('pending_question') or result.get('final_answer', '')}",
                            "events": result.get("events", []),
                            "approval": result.get("approval"),
                        })
                        st.rerun()

        if not st.session_state.h_wait:
            if q := st.chat_input("Type a support query…", key="h_in"):
                st.session_state.h_msgs.append({"role": "user", "content": q})
                os.environ["LANGGRAPH_INTERRUPT"] = "true"
                g = build_graph(checkpointer=st.session_state.h_cp)
                expected = Route.RISKY if any(kw in q.lower() for kw in RISKY_KWS) else Route.SIMPLE
                sc    = Scenario(id=f"h-{abs(hash(q)) % 9999}", query=q,
                                 expected_route=expected, requires_approval=(expected == Route.RISKY))
                state = initial_state(sc)
                st.session_state.h_tid = state["thread_id"]
                cfg = {"configurable": {"thread_id": state["thread_id"]}}
                with st.spinner("Thinking…"):
                    try:
                        r = g.invoke(state, config=cfg)
                        st.session_state.h_msgs.append({
                            "role":    "assistant",
                            "content": f"**Route:** {ROUTE_BADGE.get(r.get('route', ''), r.get('route', ''))}\n\n{r.get('final_answer') or r.get('pending_question') or 'Done.'}",
                            "events":  r.get("events", []),
                            "approval": r.get("approval"),
                        })
                    except GraphInterrupt as exc:
                        ints = exc.args[0] if exc.args else ()
                        st.session_state.h_iv   = ints[0].value if ints and hasattr(ints[0], "value") else {}
                        st.session_state.h_wait = True
                st.rerun()

        if st.session_state.h_msgs or st.session_state.h_wait:
            st.divider()
            if st.button("🗑️ Clear chat", key="h_clr"):
                st.session_state.h_cp   = MemorySaver()
                st.session_state.h_msgs = []
                st.session_state.h_wait = False
                st.session_state.h_iv   = None
                st.session_state.h_tid  = None
                st.rerun()


# ══════════════════════════════════════════════════════════════════════════════
# TAB 2 — CRASH RECOVERY
# ══════════════════════════════════════════════════════════════════════════════
with tab_crash:
    if "cr_msgs" not in st.session_state:
        st.session_state.cr_msgs   = []
        st.session_state.cr_a_done = False
        st.session_state.cr_a_tid  = None

    col_chat, col_nodes = st.columns([3, 1], gap="medium")

    with col_nodes:
        node_panel(st.session_state.cr_msgs)

    with col_chat:
        render_messages(st.session_state.cr_msgs, key_prefix="cr")
        st.divider()
        col_a, col_b, col_rst = st.columns([2, 2, 1])

        with col_a:
            if st.button("💥 Phase A — Run & crash before finalize",
                         type="primary", key="cr_a",
                         help="Runs graph with interrupt_before=[finalize], then closes the connection"):
                Path(CRASH_DB).unlink(missing_ok=True)
                conn = sqlite3.connect(CRASH_DB, check_same_thread=False)
                cp   = SqliteSaver(conn=conn); cp.setup()
                g    = build_graph(checkpointer=cp, interrupt_before=["finalize"])
                sc   = Scenario(id="S02_tool", query="Please lookup order status for order 12345",
                                expected_route=Route.TOOL)
                state = initial_state(sc)
                cfg   = {"configurable": {"thread_id": state["thread_id"]}}
                g.invoke(state, config=cfg)
                partial = g.get_state(cfg)
                events  = partial.values.get("events", [])
                conn.close()
                st.session_state.cr_msgs += [
                    {"role": "user", "content": "Please lookup order status for order 12345"},
                    {"role": "assistant",
                     "content": f"Completed nodes: **{' → '.join(e['node'] for e in events)}**\n\nNext node queued: `{list(partial.next)}`\n\n💥 **Process crashed** — connection closed.",
                     "events": events, "chain_label": "🔗 Phase A — nodes before crash"},
                ]
                st.session_state.cr_a_done = True
                st.session_state.cr_a_tid  = state["thread_id"]
                st.rerun()

        with col_b:
            if st.button("🔄 Phase B — Recover from checkpoint",
                         type="primary", key="cr_b",
                         disabled=not st.session_state.cr_a_done):
                tid  = st.session_state.cr_a_tid
                cfg  = {"configurable": {"thread_id": tid}}
                conn = sqlite3.connect(CRASH_DB, check_same_thread=False)
                cp   = SqliteSaver(conn=conn); cp.setup()
                g    = build_graph(checkpointer=cp)
                recovered = g.invoke(None, config=cfg)
                events    = recovered.get("events", [])
                conn.close()
                st.session_state.cr_msgs.append({
                    "role":    "assistant",
                    "content": f"✅ **Recovery complete!** {len(events)} total nodes.\n\n_{recovered.get('final_answer')}_\n\n**`finalize`** appears below — it ran only in Phase B.",
                    "events":      events,
                    "chain_label": "🔗 Phase B — full trace after recovery",
                })
                st.rerun()

        with col_rst:
            if st.button("🗑️ Reset", key="cr_rst"):
                st.session_state.cr_msgs   = []
                st.session_state.cr_a_done = False
                st.session_state.cr_a_tid  = None
                st.rerun()


# ══════════════════════════════════════════════════════════════════════════════
# TAB 3 — TIME TRAVEL
# ══════════════════════════════════════════════════════════════════════════════
with tab_time:
    import pandas as pd

    if "tt_msgs" not in st.session_state:
        st.session_state.tt_msgs     = []
        st.session_state.tt_history  = None
        st.session_state.tt_original = None

    col_chat, col_nodes = st.columns([3, 1], gap="medium")

    with col_nodes:
        node_panel(st.session_state.tt_msgs)

    with col_chat:
        render_messages(st.session_state.tt_msgs, key_prefix="tt")
        st.divider()
        col_run, col_rst = st.columns([4, 1])

        with col_run:
            if st.button("▶ Run S05_error scenario (generates checkpoints)",
                         type="primary", key="tt_run",
                         disabled=st.session_state.tt_history is not None):
                Path(TT_DB).unlink(missing_ok=True)
                conn = sqlite3.connect(TT_DB, check_same_thread=False)
                cp   = SqliteSaver(conn=conn); cp.setup()
                g    = build_graph(checkpointer=cp)
                sc   = Scenario(id="S05_error", query="Timeout failure while processing request",
                                expected_route=Route.ERROR, max_attempts=3)
                state = initial_state(sc)
                cfg   = {"configurable": {"thread_id": state["thread_id"]}}
                with st.spinner("Running…"):
                    result  = g.invoke(state, config=cfg)
                    history = list(g.get_state_history(cfg))
                conn.close()
                rows = [{"#": i, "Next node(s)": ", ".join(s.next) if s.next else "(end)",
                         "attempt": s.values.get("attempt", 0),
                         "events so far": len(s.values.get("events", []))}
                        for i, s in enumerate(history)]
                st.session_state.tt_history  = history
                st.session_state.tt_original = result
                st.session_state.tt_msgs += [
                    {"role": "user", "content": "Timeout failure while processing request"},
                    {"role": "assistant",
                     "content": f"Done. **{result['attempt']} retries**, {len(result.get('events', []))} nodes visited.\n\n{len(history)} checkpoints saved — one per node visit:",
                     "events": result.get("events", []),
                     "df": pd.DataFrame(rows)},
                ]
                st.rerun()

        with col_rst:
            if st.button("🗑️ Reset", key="tt_rst"):
                st.session_state.tt_msgs     = []
                st.session_state.tt_history  = None
                st.session_state.tt_original = None
                st.rerun()

        if st.session_state.tt_history:
            history  = st.session_state.tt_history
            playable = [(i, s) for i, s in enumerate(history) if s.next]
            labels   = [
                f"[{i}]  next={list(s.next)}  |  attempt={s.values.get('attempt', 0)}  |  events={len(s.values.get('events', []))}"
                for i, s in playable
            ]
            col_sel, col_rep = st.columns([4, 1])
            with col_sel:
                sel = st.selectbox("Pick a checkpoint to replay from:", labels, key="tt_sel")
            with col_rep:
                st.write(""); st.write("")
                if st.button("⏪ Replay", key="tt_rep"):
                    idx      = labels.index(sel)
                    snap     = playable[idx][1]
                    original = st.session_state.tt_original
                    conn = sqlite3.connect(TT_DB, check_same_thread=False)
                    cp   = SqliteSaver(conn=conn); cp.setup()
                    g    = build_graph(checkpointer=cp)
                    with st.spinner("Replaying…"):
                        replayed = g.invoke(None, config=snap.config)
                    conn.close()
                    comp_df = pd.DataFrame([
                        {"Run": "Original", "Retries": original["attempt"],
                         "Total nodes": len(original.get("events", [])),
                         "Final answer": (original.get("final_answer") or "")[:65]},
                        {"Run": f"Replay from {sel[:18]}…", "Retries": replayed["attempt"],
                         "Total nodes": len(replayed.get("events", [])),
                         "Final answer": (replayed.get("final_answer") or "")[:65]},
                    ])
                    st.session_state.tt_msgs.append({
                        "role":    "assistant",
                        "content": f"Replayed from **{sel[:30]}** — graph re-ran retry loop independently:",
                        "events":  replayed.get("events", []),
                        "chain_label": "🔗 Replayed run",
                        "df": comp_df,
                    })
                    st.rerun()


# ══════════════════════════════════════════════════════════════════════════════
# TAB 4 — SCENARIO TEST
# ══════════════════════════════════════════════════════════════════════════════
with tab_sc:
    scenarios_data: list[dict] = []
    if SCENARIOS_FILE.exists():
        for raw in SCENARIOS_FILE.read_text(encoding="utf-8").splitlines():
            raw = raw.strip()
            if raw:
                scenarios_data.append(json.loads(raw))

    if "sc_cp" not in st.session_state:
        st.session_state.sc_cp   = MemorySaver()
        st.session_state.sc_g    = build_graph(checkpointer=st.session_state.sc_cp)
        st.session_state.sc_msgs = []

    col_chat, col_nodes = st.columns([3, 1], gap="medium")

    with col_nodes:
        node_panel(st.session_state.sc_msgs)

    with col_chat:
        BADGE = {"simple": "🟢", "tool": "🔵", "missing_info": "🟡",
                 "risky": "🔴", "error": "🟠", "dead_letter": "⚫"}
        st.caption("Click a scenario to run it instantly, or type a custom query below.")
        btn_cols = st.columns(len(scenarios_data))
        for col, sc_data in zip(btn_cols, scenarios_data):
            badge = BADGE.get(sc_data["expected_route"], "⚪")
            if col.button(f"{badge} {sc_data['id']}", key=f"sc_{sc_data['id']}",
                          use_container_width=True, help=sc_data["query"]):
                os.environ.pop("LANGGRAPH_INTERRUPT", None)
                sc    = Scenario(**{k: v for k, v in sc_data.items() if k in Scenario.model_fields})
                state = initial_state(sc)
                cfg   = {"configurable": {"thread_id": state["thread_id"]}}
                st.session_state.sc_msgs.append({"role": "user", "content": sc_data["query"]})
                with st.spinner(f"Running {sc_data['id']}…"):
                    result = st.session_state.sc_g.invoke(state, config=cfg)
                route  = result.get("route", "?")
                events = result.get("events", [])
                answer = result.get("final_answer") or result.get("pending_question") or "—"
                ap     = result.get("approval")
                ap_txt = f"\n\n**Approval:** {'✅' if ap and ap.get('approved') else '❌'} by `{ap.get('reviewer')}`" if ap else ""
                st.session_state.sc_msgs.append({
                    "role":    "assistant",
                    "content": (f"**Route:** {ROUTE_BADGE.get(route, route)} &nbsp;|&nbsp; "
                                f"**Nodes:** {len(events)} &nbsp;|&nbsp; "
                                f"**Retries:** {result.get('attempt', 0)}{ap_txt}\n\n{answer}"),
                    "events":  events,
                    "metrics": {
                        "scenario_id":       sc_data["id"],
                        "expected_route":    sc_data["expected_route"],
                        "actual_route":      route,
                        "success":           route == sc_data["expected_route"],
                        "nodes_visited":     len(events),
                        "retry_count":       result.get("attempt", 0),
                        "approval_required": sc_data.get("requires_approval", False),
                        "approval_observed": ap is not None,
                    },
                })
                st.rerun()

        st.divider()
        render_messages(st.session_state.sc_msgs, key_prefix="sc")

        if q := st.chat_input("Or type any query to test routing…", key="sc_in"):
            os.environ.pop("LANGGRAPH_INTERRUPT", None)
            expected = Route.RISKY if any(kw in q.lower() for kw in RISKY_KWS) else Route.SIMPLE
            sc    = Scenario(id=f"custom-{abs(hash(q)) % 9999}", query=q,
                             expected_route=expected, requires_approval=(expected == Route.RISKY))
            state = initial_state(sc)
            cfg   = {"configurable": {"thread_id": state["thread_id"]}}
            st.session_state.sc_msgs.append({"role": "user", "content": q})
            with st.spinner("Thinking…"):
                result = st.session_state.sc_g.invoke(state, config=cfg)
            route  = result.get("route", "?")
            events = result.get("events", [])
            st.session_state.sc_msgs.append({
                "role":    "assistant",
                "content": (f"**Route:** {ROUTE_BADGE.get(route, route)} &nbsp;|&nbsp; "
                            f"**Nodes:** {len(events)}\n\n"
                            f"{result.get('final_answer') or result.get('pending_question') or '—'}"),
                "events":  events,
            })
            st.rerun()

        if st.session_state.sc_msgs:
            st.divider()
            if st.button("🔄 Reset — clear chat & try again", key="sc_rst"):
                st.session_state.sc_cp   = MemorySaver()
                st.session_state.sc_g    = build_graph(checkpointer=st.session_state.sc_cp)
                st.session_state.sc_msgs = []
                st.rerun()
