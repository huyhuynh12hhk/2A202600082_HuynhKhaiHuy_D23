"""Streamlit HITL Demo — graph pauses at approval node for human intervention."""

import os

import streamlit as st

os.environ["LANGGRAPH_INTERRUPT"] = "true"

from langgraph.checkpoint.memory import MemorySaver  # noqa: E402
from langgraph.errors import GraphInterrupt  # noqa: E402
from langgraph.types import Command  # noqa: E402

from langgraph_agent_lab.graph import build_graph  # noqa: E402
from langgraph_agent_lab.state import Route, Scenario, initial_state  # noqa: E402

st.set_page_config(page_title="LangGraph HITL Demo", page_icon="🤖", layout="centered")
st.title("🤖 LangGraph HITL Demo")
st.caption("Human-in-the-Loop: the agent pauses for human approval before executing risky actions.")

# ── Persistent state across Streamlit reruns ──────────────────────────────────
# Streamlit reruns the whole script on every click. session_state keeps the
# checkpointer and graph object alive so the interrupt checkpoint is not lost.
if "checkpointer" not in st.session_state:
    st.session_state.checkpointer = MemorySaver()
    st.session_state.graph = build_graph(checkpointer=st.session_state.checkpointer)
    st.session_state.interrupted = False
    st.session_state.interrupt_value = None
    st.session_state.thread_id = None
    st.session_state.result = None
    st.session_state.events_before = []


def reset_state() -> None:
    st.session_state.interrupted = False
    st.session_state.interrupt_value = None
    st.session_state.thread_id = None
    st.session_state.result = None
    st.session_state.events_before = []


# ── Phase 1: Query input ──────────────────────────────────────────────────────
if not st.session_state.interrupted and st.session_state.result is None:
    st.subheader("Submit a support ticket")

    query = st.text_input(
        "Query:",
        value="Refund this customer and send confirmation email",
        help="Risky keywords: refund, delete, cancel, remove, revoke, send",
    )

    if st.button("▶ Submit to agent", type="primary"):
        _RISKY = ("refund", "delete", "send", "cancel", "remove", "revoke")
        expected = Route.RISKY if any(kw in query.lower() for kw in _RISKY) else Route.SIMPLE
        scenario = Scenario(
            id=f"hitl-{abs(hash(query)) % 9999}",
            query=query,
            expected_route=expected,
            requires_approval=(expected == Route.RISKY),
        )
        state = initial_state(scenario)
        st.session_state.thread_id = state["thread_id"]
        cfg = {"configurable": {"thread_id": st.session_state.thread_id}}

        with st.spinner("Running workflow…"):
            try:
                result = st.session_state.graph.invoke(state, config=cfg)
                st.session_state.result = result
            except GraphInterrupt as exc:
                interrupts = exc.args[0] if exc.args else ()
                iv = interrupts[0].value if interrupts and hasattr(interrupts[0], "value") else {}
                st.session_state.interrupt_value = iv
                st.session_state.interrupted = True
                partial = st.session_state.graph.get_state(cfg)
                st.session_state.events_before = partial.values.get("events", [])
        st.rerun()

# ── Phase 2: Human approval gate ─────────────────────────────────────────────
elif st.session_state.interrupted:
    iv = st.session_state.interrupt_value or {}

    if st.session_state.events_before:
        nodes_so_far = " → ".join(e["node"] for e in st.session_state.events_before)
        st.caption(f"Nodes completed: **{nodes_so_far}**")

    st.warning("⚠️ Workflow paused — human approval required before continuing")

    col_a, col_b = st.columns(2)
    col_a.metric("Risk level", iv.get("risk_level", "unknown").upper())
    col_b.metric("Status", "PENDING APPROVAL")

    st.info(f"**Proposed action:** {iv.get('proposed_action', 'N/A')}")
    st.divider()

    comment = st.text_input("Reviewer comment (optional):", placeholder="e.g. Verified with customer record")
    cfg = {"configurable": {"thread_id": st.session_state.thread_id}}

    col_yes, col_no = st.columns(2)
    with col_yes:
        if st.button("✅ Approve", type="primary", use_container_width=True):
            decision = {"approved": True, "reviewer": "human-operator", "comment": comment or "approved via UI"}
            with st.spinner("Resuming…"):
                st.session_state.result = st.session_state.graph.invoke(Command(resume=decision), config=cfg)
            st.session_state.interrupted = False
            st.rerun()

    with col_no:
        if st.button("❌ Reject", use_container_width=True):
            decision = {"approved": False, "reviewer": "human-operator", "comment": comment or "rejected via UI"}
            with st.spinner("Resuming…"):
                st.session_state.result = st.session_state.graph.invoke(Command(resume=decision), config=cfg)
            st.session_state.interrupted = False
            st.rerun()

# ── Phase 3: Final result ─────────────────────────────────────────────────────
elif st.session_state.result is not None:
    result = st.session_state.result
    approval = result.get("approval") or {}
    approved = approval.get("approved")

    if approved is True:
        st.success("✅ Workflow complete — action approved and executed")
    elif approved is False:
        st.error("❌ Workflow complete — action rejected, clarification requested")
    else:
        st.success("✅ Workflow complete")

    c1, c2, c3 = st.columns(3)
    c1.metric("Route", result.get("route", "—"))
    c2.metric("Nodes visited", len(result.get("events", [])))
    c3.metric("Retries", result.get("attempt", 0))

    st.subheader("Final answer")
    st.write(result.get("final_answer") or result.get("pending_question") or "—")

    if approval:
        st.subheader("Approval record")
        st.json(approval)

    with st.expander("Full event trace"):
        for e in result.get("events", []):
            st.caption(f"`{e['node']}` → **{e['event_type']}**: {e['message']}")

    if st.button("🔄 New query"):
        reset_state()
        st.rerun()
