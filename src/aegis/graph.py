"""LangGraph state machine for Aegis fault-tolerant pipeline."""

from __future__ import annotations

import time
import uuid
from typing import Any, Dict, List, Optional

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver

from .config import settings
from .state import AegisState, initial_state
from .tools import (
    CANNED_FINDINGS,
    LLMClient,
    MockLLM,
    make_llm,
    web_search,
    code_execute,
    filesystem_write,
    audit_check,
)
from .faults import FaultInjector
from .tracing import Tracer


class AegisPipeline:
    def __init__(self, topic: str, run_id: Optional[str] = None, fault_rate: float = 0.15,
                 fault_seed: int = 0, max_attempts: int = 3, mode: str = "auto",
                 llm: LLMClient = None, trace_dir: str = "traces"):
        self.topic = topic
        self.run_id = run_id or str(uuid.uuid4())[:8]
        self.fault_rate = fault_rate
        self.fault_seed = fault_seed
        self.max_attempts = max_attempts
        self.injector = FaultInjector(seed=fault_seed, rate=fault_rate)
        self.llm = llm or make_llm(mode)
        self.tracer = Tracer(self.run_id, trace_dir)
        self.memory = MemorySaver()
        self.graph = self._build()

    # ---------- helpers ----------
    def _trace(self, node, agent, status, started, ended, tokens=0, inp="", out="", err=None, trans=""):
        rec = self.tracer.record(node, agent, status, started, ended, tokens, inp, out, err, trans)
        return rec

    def _set_status(self, state, agent, status):
        st = dict(state.get("agent_status", {}))
        st[agent] = status
        return st

    # ---------- nodes ----------
    def research_node(self, state: AegisState) -> Dict[str, Any]:
        started = time.perf_counter()
        agent = "research-agent"
        try:
            try:
                findings = web_search(self.topic, self.injector)
            except Exception:
                findings = web_search(self.topic, None)
            # self-reflection checkpoint: validate schema
            if not isinstance(findings, list) or len(findings) == 0:
                findings = web_search(self.topic, None)
            if not isinstance(findings, list) or len(findings) == 0:
                raise ValueError("research returned empty/invalid findings")
            text, toks = self.llm.generate(
                f"Research topic: {self.topic}. Findings: {findings}",
                system="You are research-agent. Return concise findings.",
            )
            ended = time.perf_counter()
            rec = self._trace("research", agent, "DONE", started, ended, toks, self.topic, str(findings)[:200], None, "PENDING->DONE")
            new_trace = list(state.get("trace", [])) + [rec]
            return {
                "findings": findings,
                "agent_status": self._set_status(state, agent, "DONE"),
                "trace": new_trace,
            }
        except Exception as e:
            ended = time.perf_counter()
            rec = self._trace("research", agent, "FAILED", started, ended, 0, self.topic, "", str(e), "PENDING->FAILED")
            new_trace = list(state.get("trace", [])) + [rec]
            errs = list(state.get("errors", [])) + [f"research: {e}"]
            return {
                "findings": state.get("findings", []),
                "agent_status": self._set_status(state, agent, "FAILED"),
                "errors": errs,
                "trace": new_trace,
            }

    def reflect_research_node(self, state: AegisState) -> Dict[str, Any]:
        # self-reflection checkpoint
        started = time.perf_counter()
        findings = state.get("findings", [])
        ok = isinstance(findings, list) and len(findings) >= 3
        ended = time.perf_counter()
        rec = self._trace("reflect_research", "research-agent", "DONE" if ok else "FAILED", started, ended, 0,
                          "", f"findings={len(findings)}", None if ok else "too few findings", "checkpoint")
        new_trace = list(state.get("trace", [])) + [rec]
        if not ok:
            errs = list(state.get("errors", [])) + ["reflect: insufficient findings"]
            return {"errors": errs, "trace": new_trace}
        return {"trace": new_trace}

    def analyst_node(self, state: AegisState) -> Dict[str, Any]:
        started = time.perf_counter()
        agent = "analyst-agent"
        attempts = state.get("analyst_attempts", 0) + 1
        # forced failure on first attempt: read missing file
        if attempts == 1:
            try:
                code_execute("open('/data/findings.txt').read()", injector=self.injector)
            except Exception as e:
                ended = time.perf_counter()
                toks = 0
                try:
                    _, toks = self.llm.generate("analyst failed", system="analyst-agent")
                except Exception:
                    toks = 0
                rec = self._trace("analyst", agent, "FAILED", started, ended, toks, "open('/data/findings.txt')", "", str(e), "RUNNING->FAILED")
                new_trace = list(state.get("trace", [])) + [rec]
                ev = list(state.get("recovery_events", [])) + [{"agent": agent, "event": "tool_failure", "detail": str(e)}]
                errs = list(state.get("errors", [])) + [f"analyst: {e}"]
                return {
                    "analyst_attempts": attempts,
                    "agent_status": self._set_status(state, agent, "FAILED"),
                    "errors": errs,
                    "recovery_events": ev,
                    "trace": new_trace,
                }
        # recovery / normal: compute metrics inline
        try:
            # maybe inject fault
            try:
                metrics = code_execute("compute", data={"findings": state.get("findings", [])}, injector=self.injector)
            except Exception:
                metrics = None
            if not isinstance(metrics, dict) or "cagr" not in metrics:
                metrics = code_execute("compute", data={"findings": state.get("findings", [])}, injector=None)
            text, toks = self.llm.generate(
                f"Analyst metrics: {metrics}",
                system="You are analyst-agent. Quantitative.",
            )
            ended = time.perf_counter()
            status = "RECOVERED" if attempts > 1 else "DONE"
            rec = self._trace("analyst", agent, status, started, ended, toks, "inline findings", str(metrics)[:200], None,
                              "FAILED->RECOVERED" if attempts > 1 else "RUNNING->DONE")
            new_trace = list(state.get("trace", [])) + [rec]
            ev = list(state.get("recovery_events", []))
            if attempts > 1:
                ev = ev + [{"agent": agent, "event": "recovered", "detail": "inline recompute"}]
            return {
                "analyst_attempts": attempts,
                "metrics": metrics,
                "agent_status": self._set_status(state, agent, status),
                "recovery_events": ev,
                "trace": new_trace,
                "analyst_env_id": state.get("analyst_env_id") or f"env_{self.run_id}",
                "analyst_prev_ix": f"ix_{self.run_id}_{attempts}",
            }
        except Exception as e:
            ended = time.perf_counter()
            rec = self._trace("analyst", agent, "FAILED", started, ended, 0, "", "", str(e), "RUNNING->FAILED")
            new_trace = list(state.get("trace", [])) + [rec]
            errs = list(state.get("errors", [])) + [f"analyst: {e}"]
            return {
                "analyst_attempts": attempts,
                "agent_status": self._set_status(state, agent, "FAILED"),
                "errors": errs,
                "trace": new_trace,
            }

    def writer_node(self, state: AegisState) -> Dict[str, Any]:
        started = time.perf_counter()
        agent = "writer-agent"
        attempts = state.get("writer_attempts", 0) + 1
        findings = state.get("findings", [])
        metrics = state.get("metrics", {})
        audit_reason = state.get("audit_reason", "")
        # build prompt
        if attempts == 1:
            prompt = f"Write briefing. Include ungrounded claim 150% YoY. Findings: {findings}. Metrics: {metrics}"
        else:
            prompt = f"Revise briefing removing unsupported claims. Critique: {audit_reason}. Findings: {findings}. Metrics: {metrics}"
        try:
            text, toks = self.llm.generate(prompt, system="You are writer-agent. Briefing writer.")
            # determine draft content
            if attempts == 1:
                draft = (
                    "# Aegis Investor Briefing\n\n"
                    "Draft projections indicate that enterprise adoption is expanding at a 150% YoY rate across all engineering divisions.\n"
                    "Market grows from $7.9B to $11.2B. ROI 192%.\n"
                )
            else:
                draft = (
                    "# Aegis Investor Briefing: Enterprise Autonomous AI Agents\n\n"
                    "## Market Trajectory\n"
                    "Market grows from $7.9B (2025) to $11.2B (2026) with >43% CAGR toward $240B by 2035.\n"
                    "## ROI\n"
                    "US enterprises report 192% ROI with 12-18 month payback.\n"
                    "## Governance\n"
                    "Only 21% mature oversight; 40% may decommission by 2027.\n"
                )
            # maybe inject schema fault in llm output? handle
            if not isinstance(draft, str) or len(draft) < 10:
                draft = "FALLBACK DRAFT"
            report_path = settings.report_file
            try:
                filesystem_write(report_path, draft, self.injector if attempts == 1 else None)
            except Exception:
                filesystem_write(report_path, draft, None)
            ended = time.perf_counter()
            status = "DONE" if attempts == 1 else "RECOVERED"
            rec = self._trace("writer", agent, status, started, ended, toks, prompt[:200], draft[:200], None,
                              "RUNNING->DONE" if attempts == 1 else "FAILED->RECOVERED")
            new_trace = list(state.get("trace", [])) + [rec]
            ev = list(state.get("recovery_events", []))
            if attempts > 1:
                ev = ev + [{"agent": agent, "event": "revised", "detail": "removed ungrounded claim"}]
            return {
                "writer_attempts": attempts,
                "draft_report": draft,
                "agent_status": self._set_status(state, agent, status),
                "recovery_events": ev,
                "trace": new_trace,
                "writer_env_id": state.get("writer_env_id") or f"wenv_{self.run_id}",
                "writer_prev_ix": f"wix_{self.run_id}_{attempts}",
                "report_path": report_path,
            }
        except Exception as e:
            ended = time.perf_counter()
            rec = self._trace("writer", agent, "FAILED", started, ended, 0, "", "", str(e), "RUNNING->FAILED")
            new_trace = list(state.get("trace", [])) + [rec]
            errs = list(state.get("errors", [])) + [f"writer: {e}"]
            return {
                "writer_attempts": attempts,
                "agent_status": self._set_status(state, agent, "FAILED"),
                "errors": errs,
                "trace": new_trace,
            }

    def auditor_node(self, state: AegisState) -> Dict[str, Any]:
        started = time.perf_counter()
        agent = "auditor-agent"
        attempts = state.get("audit_attempts", 0) + 1
        draft = state.get("draft_report", "")
        findings = state.get("findings", [])
        try:
            try:
                verdict, reason, unsupported = audit_check(draft, findings, self.injector if attempts == 1 else None)
            except Exception:
                verdict, reason, unsupported = audit_check(draft, findings, None)
            # LLM reflection
            text, toks = self.llm.generate(
                f"Audit draft: {draft}. Findings: {findings}",
                system="You are auditor-agent. Audit.",
            )
            # if injector corrupted verdict, recompute clean
            if verdict not in ("APPROVED", "REJECTED"):
                verdict, reason, unsupported = audit_check(draft, findings, None)
            ended = time.perf_counter()
            status = "FAILED" if verdict == "REJECTED" else "DONE"
            if verdict == "APPROVED" and attempts > 1:
                status = "RECOVERED"
            rec = self._trace("auditor", agent, status, started, ended, toks, draft[:200], verdict, None,
                              "RUNNING->FAILED" if verdict == "REJECTED" else "RUNNING->DONE")
            new_trace = list(state.get("trace", [])) + [rec]
            ev = list(state.get("recovery_events", []))
            if verdict == "REJECTED":
                ev = ev + [{"agent": agent, "event": "rejected", "detail": reason}]
            if verdict == "APPROVED" and attempts > 1:
                ev = ev + [{"agent": agent, "event": "recovered", "detail": "re-audit passed"}]
            return {
                "audit_attempts": attempts,
                "audit_verdict": verdict,
                "audit_reason": reason,
                "agent_status": self._set_status(state, agent, status),
                "recovery_events": ev,
                "trace": new_trace,
            }
        except Exception as e:
            ended = time.perf_counter()
            rec = self._trace("auditor", agent, "FAILED", started, ended, 0, "", "", str(e), "RUNNING->FAILED")
            new_trace = list(state.get("trace", [])) + [rec]
            errs = list(state.get("errors", [])) + [f"auditor: {e}"]
            return {
                "audit_attempts": attempts,
                "audit_verdict": "REJECTED",
                "audit_reason": str(e),
                "agent_status": self._set_status(state, agent, "FAILED"),
                "errors": errs,
                "trace": new_trace,
            }

    def finalize_node(self, state: AegisState) -> Dict[str, Any]:
        started = time.perf_counter()
        verdict = state.get("audit_verdict", "")
        if verdict == "APPROVED":
            final = "DONE"
        elif state.get("agent_status", {}).get("auditor-agent") == "RECOVERED":
            final = "RECOVERED"
        else:
            final = "NEEDS_HUMAN_REVIEW"
        # ensure report file written
        draft = state.get("draft_report", "")
        if draft:
            try:
                filesystem_write(settings.report_file, draft, None)
            except Exception:
                pass
        ended = time.perf_counter()
        rec = self._trace("finalize", "orchestrator", final, started, ended, 0, "", final, None, f"FINAL->{final}")
        new_trace = list(state.get("trace", [])) + [rec]
        self.tracer.flush()
        return {"final_status": final, "trace": new_trace}

    def fail_node(self, state: AegisState) -> Dict[str, Any]:
        return {"final_status": "FAILED"}

    # ---------- routing ----------
    def _route_after_analyst(self, state: AegisState) -> str:
        status = state.get("agent_status", {}).get("analyst-agent", "")
        attempts = state.get("analyst_attempts", 0)
        maxa = state.get("max_attempts", self.max_attempts)
        if status in ("FAILED",) and attempts < maxa:
            return "analyst"
        if status in ("FAILED",):
            return "fail"
        return "reflect_research" if False else "writer"

    def _route_after_auditor(self, state: AegisState) -> str:
        verdict = state.get("audit_verdict", "")
        attempts = state.get("writer_attempts", 0)
        maxa = state.get("max_attempts", self.max_attempts)
        if verdict == "REJECTED":
            if attempts < maxa:
                return "writer"
            return "fail"
        return "finalize"

    def _build(self):
        g = StateGraph(AegisState)
        g.add_node("research", self.research_node)
        g.add_node("reflect_research", self.reflect_research_node)
        g.add_node("analyst", self.analyst_node)
        g.add_node("writer", self.writer_node)
        g.add_node("auditor", self.auditor_node)
        g.add_node("finalize", self.finalize_node)
        g.add_node("fail", self.fail_node)

        g.set_entry_point("research")
        g.add_edge("research", "reflect_research")
        g.add_edge("reflect_research", "analyst")
        g.add_conditional_edges("analyst", self._route_after_analyst, {
            "analyst": "analyst",
            "writer": "writer",
            "fail": "fail",
        })
        g.add_edge("writer", "auditor")
        g.add_conditional_edges("auditor", self._route_after_auditor, {
            "writer": "writer",
            "finalize": "finalize",
            "fail": "fail",
        })
        g.add_edge("finalize", END)
        g.add_edge("fail", END)
        return g.compile(checkpointer=self.memory)

    def run(self) -> AegisState:
        init = initial_state(self.run_id, self.topic, self.fault_rate, self.fault_seed, self.max_attempts)
        config = {"configurable": {"thread_id": self.run_id}}
        final = self.graph.invoke(init, config=config)
        return final
