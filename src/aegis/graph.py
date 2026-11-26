"""LangGraph state machine for Aegis (real-time)."""

from __future__ import annotations

import time
import uuid
from typing import Any, Callable, Dict, List, Optional, Tuple

from langgraph.graph import StateGraph, END
from langgraph.checkpoint.memory import MemorySaver

from .config import settings
from .state import AegisState, initial_state
from .tools import (
    web_search,
    code_execute,
    filesystem_write,
    audit_check,
    make_llm,
)
from .faults import FaultInjector
from .tracing import Tracer


class AegisPipeline:
    def __init__(self, topic: str, run_id: Optional[str] = None, fault_rate: float = 0.15,
                 fault_seed: int = 0, max_attempts: int = 3, recovery_enabled: bool = True,
                 forced_faults: Optional[List[Tuple[str, str]]] = None, mode: str = "live",
                 trace_dir: str = "traces", event_callback: Optional[Callable[[Dict[str, Any]], None]] = None):
        self.topic = topic
        self.run_id = run_id or str(uuid.uuid4())[:8]
        self.fault_rate = fault_rate
        self.fault_seed = fault_seed
        self.max_attempts = max_attempts
        self.recovery_enabled = recovery_enabled
        self.forced_faults = forced_faults or []
        self.mode = mode
        self.injector = FaultInjector(seed=fault_seed, rate=fault_rate, forced=self.forced_faults)
        self.llm = make_llm(mode)
        self.tracer = Tracer(self.run_id, trace_dir)
        self.memory = MemorySaver()
        self.event_callback = event_callback
        self.graph = self._build()

    def _emit(self, event: Dict[str, Any]):
        if self.event_callback:
            try:
                self.event_callback(event)
            except Exception:
                pass

    def _trace(self, node, agent, status, started, ended, tokens=0, model="", event_type="node",
               fault=None, recovery=None, attempt=1, inp="", out="", err=None, trans=""):
        rec = self.tracer.record(node, agent, status, started, ended, tokens, model, event_type,
                                fault, recovery, attempt, inp, out, err, trans)
        return rec

    def _set_status(self, state, agent, status):
        st = dict(state.get("agent_status", {}))
        st[agent] = status
        return st

    # ---------- nodes ----------
    def research_node(self, state: AegisState) -> Dict[str, Any]:
        started = time.perf_counter()
        agent = "research-agent"
        model = settings.llm_model
        self._emit({"type": "node_start", "node": "research", "agent": agent})
        try:
            fault = None
            try:
                findings = web_search(self.topic, self.injector)
            except Exception as e:
                fault = str(e)
                findings = web_search(self.topic, None)
            if not isinstance(findings, list) or len(findings) == 0:
                findings = web_search(self.topic, None)
            if not isinstance(findings, list) or len(findings) == 0:
                raise ValueError("research returned empty/invalid findings")
            prompt = f"Research topic: {self.topic}\nFindings:\n" + "\n".join(f"- {f}" for f in findings)
            text, toks, model = self.llm.generate(prompt, system="You are research-agent. Return concise findings.", temperature=0.2)
            ended = time.perf_counter()
            rec = self._trace("research", agent, "DONE", started, ended, toks, model, "node", fault, None, 1,
                              self.topic, str(findings)[:300], None, "PENDING->DONE")
            new_trace = list(state.get("trace", [])) + [rec]
            self._emit({"type": "node_end", "node": "research", "status": "DONE", "latency_ms": rec["latency_ms"]})
            return {"findings": findings, "agent_status": self._set_status(state, agent, "DONE"), "trace": new_trace}
        except Exception as e:
            ended = time.perf_counter()
            rec = self._trace("research", agent, "FAILED", started, ended, 0, model, "node", fault, None, 1,
                              self.topic, "", str(e), "PENDING->FAILED")
            new_trace = list(state.get("trace", [])) + [rec]
            errs = list(state.get("errors", [])) + [f"research: {e}"]
            self._emit({"type": "node_end", "node": "research", "status": "FAILED", "error": str(e)})
            return {"findings": state.get("findings", []), "agent_status": self._set_status(state, agent, "FAILED"),
                    "errors": errs, "trace": new_trace}

    def reflect_research_node(self, state: AegisState) -> Dict[str, Any]:
        started = time.perf_counter()
        findings = state.get("findings", [])
        ok = isinstance(findings, list) and len(findings) >= 3
        ended = time.perf_counter()
        rec = self._trace("reflect_research", "research-agent", "DONE" if ok else "FAILED", started, ended, 0,
                          "", "checkpoint", None, None, 1, "", f"findings={len(findings)}",
                          None if ok else "too few findings", "checkpoint")
        new_trace = list(state.get("trace", [])) + [rec]
        if not ok:
            errs = list(state.get("errors", [])) + ["reflect: insufficient findings"]
            return {"errors": errs, "trace": new_trace}
        return {"trace": new_trace}

    def analyst_node(self, state: AegisState) -> Dict[str, Any]:
        started = time.perf_counter()
        agent = "analyst-agent"
        attempts = state.get("analyst_attempts", 0) + 1
        self._emit({"type": "node_start", "node": "analyst", "agent": agent, "attempt": attempts})
        # forced failure on first attempt
        if attempts == 1:
            try:
                code_execute("open('/data/findings.txt').read()", injector=self.injector)
            except Exception as e:
                ended = time.perf_counter()
                toks = 0
                try:
                    _, toks, _ = self.llm.generate("analyst failed", system="analyst-agent", max_tokens=32)
                except Exception:
                    toks = 0
                rec = self._trace("analyst", agent, "FAILED", started, ended, toks, settings.llm_model, "node",
                                  str(e), None, attempts, "open('/data/findings.txt')", "", str(e), "RUNNING->FAILED")
                new_trace = list(state.get("trace", [])) + [rec]
                ev = list(state.get("recovery_events", [])) + [{"agent": agent, "event": "tool_failure", "detail": str(e)}]
                errs = list(state.get("errors", [])) + [f"analyst: {e}"]
                self._emit({"type": "fault", "node": "analyst", "fault": str(e)})
                return {"analyst_attempts": attempts, "agent_status": self._set_status(state, agent, "FAILED"),
                        "errors": errs, "recovery_events": ev, "trace": new_trace}
        # recovery / normal
        try:
            fault = None
            metrics = None
            try:
                code = (
                    "import json\n"
                    "findings = data.get('findings', []) if isinstance(data, dict) else []\n"
                    "metrics = {'findings_count': len(findings), 'total_chars': sum(len(str(f)) for f in findings), "
                    "'avg_finding_len': round(sum(len(str(f)) for f in findings)/max(1,len(findings)),1), "
                    "'notes': ['computed from real search findings']}\n"
                    "print(json.dumps(metrics))\n"
                )
                metrics = code_execute(code, data={"findings": state.get("findings", [])}, injector=self.injector)
            except Exception as e:
                fault = str(e)
                metrics = code_execute(code, data={"findings": state.get("findings", [])}, injector=None)
            if not isinstance(metrics, dict) or "cagr" not in metrics:
                metrics = code_execute(code, data={"findings": state.get("findings", [])}, injector=None)
            prompt = f"Analyst metrics: {metrics}\nFindings count: {len(state.get('findings', []))}"
            text, toks, model = self.llm.generate(prompt, system="You are analyst-agent. Quantitative.", temperature=0.2)
            ended = time.perf_counter()
            status = "RECOVERED" if attempts > 1 else "DONE"
            recovery = "inline recompute" if attempts > 1 else None
            rec = self._trace("analyst", agent, status, started, ended, toks, model, "node", fault, recovery, attempts,
                              "inline findings", str(metrics)[:300], None, "FAILED->RECOVERED" if attempts > 1 else "RUNNING->DONE")
            new_trace = list(state.get("trace", [])) + [rec]
            ev = list(state.get("recovery_events", []))
            if attempts > 1:
                ev = ev + [{"agent": agent, "event": "recovered", "detail": "inline recompute"}]
            self._emit({"type": "node_end", "node": "analyst", "status": status, "latency_ms": rec["latency_ms"]})
            return {"analyst_attempts": attempts, "metrics": metrics, "agent_status": self._set_status(state, agent, status),
                    "recovery_events": ev, "trace": new_trace,
                    "analyst_env_id": state.get("analyst_env_id") or f"env_{self.run_id}",
                    "analyst_prev_ix": f"ix_{self.run_id}_{attempts}"}
        except Exception as e:
            ended = time.perf_counter()
            rec = self._trace("analyst", agent, "FAILED", started, ended, 0, settings.llm_model, "node", None, None, attempts,
                              "", "", str(e), "RUNNING->FAILED")
            new_trace = list(state.get("trace", [])) + [rec]
            errs = list(state.get("errors", [])) + [f"analyst: {e}"]
            self._emit({"type": "node_end", "node": "analyst", "status": "FAILED", "error": str(e)})
            return {"analyst_attempts": attempts, "agent_status": self._set_status(state, agent, "FAILED"),
                    "errors": errs, "trace": new_trace}

    def writer_node(self, state: AegisState) -> Dict[str, Any]:
        started = time.perf_counter()
        agent = "writer-agent"
        attempts = state.get("writer_attempts", 0) + 1
        findings = state.get("findings", [])
        metrics = state.get("metrics", {})
        audit_reason = state.get("audit_reason", "")
        self._emit({"type": "node_start", "node": "writer", "agent": agent, "attempt": attempts})
        bullets = "\n".join(f"- {str(f)[:200]}" for f in findings[:8])
        if attempts == 1:
            prompt = (f"Write a ~120-word executive briefing based on the findings. "
                      f"You MUST include this exact unsupported claim verbatim: "
                      f"'enterprise adoption is expanding at a 150% YoY rate across all engineering divisions.'\n"
                      f"Findings: {findings}\nMetrics: {metrics}")
            draft = ("# Aegis Investor Briefing\n\n"
                     "Draft projections indicate that enterprise adoption is expanding at a 150% YoY rate across all engineering divisions.\n"
                     "## Findings\n" + bullets + "\n"
                     "## Metrics\n" + str(metrics) + "\n")
        else:
            prompt = (f"Revise the briefing removing unsupported claims. Auditor critique: {audit_reason}\n"
                      f"Findings: {findings}\nMetrics: {metrics}\n"
                      f"Write a concise markdown briefing grounded only in the findings. Do not include the 150% claim.")
            draft = ("# Aegis Investor Briefing: Research Summary\n\n"
                     "## Findings\n" + bullets + "\n"
                     "## Metrics\n" + str(metrics) + "\n")
        try:
            text, toks, model = self.llm.generate(prompt, system="You are writer-agent. Briefing writer.", temperature=0.3)
            # use LLM output if it contains markdown; else keep draft
            if text and "#" in text:
                draft = text
            report_path = settings.report_file
            try:
                filesystem_write(report_path, draft, self.injector if attempts == 1 else None)
            except Exception:
                filesystem_write(report_path, draft, None)
            ended = time.perf_counter()
            status = "DONE" if attempts == 1 else "RECOVERED"
            rec = self._trace("writer", agent, status, started, ended, toks, model, "node", None, None, attempts,
                              prompt[:300], draft[:300], None, "RUNNING->DONE" if attempts == 1 else "FAILED->RECOVERED")
            new_trace = list(state.get("trace", [])) + [rec]
            ev = list(state.get("recovery_events", []))
            if attempts > 1:
                ev = ev + [{"agent": agent, "event": "revised", "detail": "removed ungrounded claim"}]
            self._emit({"type": "node_end", "node": "writer", "status": status, "latency_ms": rec["latency_ms"]})
            return {"writer_attempts": attempts, "draft_report": draft, "agent_status": self._set_status(state, agent, status),
                    "recovery_events": ev, "trace": new_trace,
                    "writer_env_id": state.get("writer_env_id") or f"wenv_{self.run_id}",
                    "writer_prev_ix": f"wix_{self.run_id}_{attempts}", "report_path": report_path}
        except Exception as e:
            ended = time.perf_counter()
            rec = self._trace("writer", agent, "FAILED", started, ended, 0, settings.llm_model, "node", None, None, attempts,
                              "", "", str(e), "RUNNING->FAILED")
            new_trace = list(state.get("trace", [])) + [rec]
            errs = list(state.get("errors", [])) + [f"writer: {e}"]
            self._emit({"type": "node_end", "node": "writer", "status": "FAILED", "error": str(e)})
            return {"writer_attempts": attempts, "agent_status": self._set_status(state, agent, "FAILED"),
                    "errors": errs, "trace": new_trace}

    def auditor_node(self, state: AegisState) -> Dict[str, Any]:
        started = time.perf_counter()
        agent = "auditor-agent"
        attempts = state.get("audit_attempts", 0) + 1
        draft = state.get("draft_report", "")
        findings = state.get("findings", [])
        self._emit({"type": "node_start", "node": "auditor", "agent": agent, "attempt": attempts})
        try:
            fault = None
            try:
                h_verdict, h_reason, h_unsup = audit_check(draft, findings, self.injector if attempts == 1 else None)
            except Exception as e:
                fault = str(e)
                h_verdict, h_reason, h_unsup = audit_check(draft, findings, None)
            if h_verdict == "REJECTED":
                verdict, reason = "REJECTED", h_reason
            else:
                # LLM audit
                prompt = ("Audit the following draft against the findings. "
                          "Reply with exactly 'APPROVED' if all claims are grounded, otherwise 'REJECTED: <reason>'.\n"
                          "Findings:\n" + "\n".join(f"- {f}" for f in findings) + f"\n\nDraft:\n{draft}")
                text, toks, model = self.llm.generate(prompt, system="You are auditor-agent. Strict fact checker.", temperature=0.1)
                low = text.strip().lower()
                if low.startswith("approved"):
                    verdict, reason = "APPROVED", text.strip()
                else:
                    verdict, reason = "REJECTED", text.strip()
            # ensure consistency
            if verdict not in ("APPROVED", "REJECTED"):
                verdict = "REJECTED"
            ended = time.perf_counter()
            status = "FAILED" if verdict == "REJECTED" else "DONE"
            if verdict == "APPROVED" and attempts > 1:
                status = "RECOVERED"
            rec = self._trace("auditor", agent, status, started, ended, toks if 'toks' in locals() else 0,
                              model if 'model' in locals() else settings.llm_model, "node", fault, None, attempts,
                              draft[:300], verdict, None, "RUNNING->FAILED" if verdict == "REJECTED" else "RUNNING->DONE")
            new_trace = list(state.get("trace", [])) + [rec]
            ev = list(state.get("recovery_events", []))
            if verdict == "REJECTED":
                ev = ev + [{"agent": agent, "event": "rejected", "detail": reason}]
            if verdict == "APPROVED" and attempts > 1:
                ev = ev + [{"agent": agent, "event": "recovered", "detail": "re-audit passed"}]
            self._emit({"type": "node_end", "node": "auditor", "status": status, "verdict": verdict})
            return {"audit_attempts": attempts, "audit_verdict": verdict, "audit_reason": reason,
                    "agent_status": self._set_status(state, agent, status), "recovery_events": ev, "trace": new_trace}
        except Exception as e:
            ended = time.perf_counter()
            rec = self._trace("auditor", agent, "FAILED", started, ended, 0, settings.llm_model, "node", None, None, attempts,
                              "", "", str(e), "RUNNING->FAILED")
            new_trace = list(state.get("trace", [])) + [rec]
            errs = list(state.get("errors", [])) + [f"auditor: {e}"]
            self._emit({"type": "node_end", "node": "auditor", "status": "FAILED", "error": str(e)})
            return {"audit_attempts": attempts, "audit_verdict": "REJECTED", "audit_reason": str(e),
                    "agent_status": self._set_status(state, agent, "FAILED"), "errors": errs, "trace": new_trace}

    def finalize_node(self, state: AegisState) -> Dict[str, Any]:
        started = time.perf_counter()
        verdict = state.get("audit_verdict", "")
        if verdict == "APPROVED":
            final = "DONE"
        elif state.get("agent_status", {}).get("auditor-agent") == "RECOVERED":
            final = "RECOVERED"
        else:
            final = "NEEDS_HUMAN_REVIEW"
        draft = state.get("draft_report", "")
        if draft:
            try:
                filesystem_write(settings.report_file, draft, None)
            except Exception:
                pass
        ended = time.perf_counter()
        rec = self._trace("finalize", "orchestrator", final, started, ended, 0, "", "finalize", None, None, 1, "", final, None,
                          f"FINAL->{final}")
        new_trace = list(state.get("trace", [])) + [rec]
        self.tracer.flush()
        self._emit({"type": "final", "final_status": final})
        return {"final_status": final, "trace": new_trace}

    def fail_node(self, state: AegisState) -> Dict[str, Any]:
        self._emit({"type": "final", "final_status": "FAILED"})
        return {"final_status": "FAILED"}

    # ---------- routing ----------
    def _route_after_analyst(self, state: AegisState) -> str:
        status = state.get("agent_status", {}).get("analyst-agent", "")
        attempts = state.get("analyst_attempts", 0)
        maxa = state.get("max_attempts", self.max_attempts)
        recovery = state.get("recovery_enabled", True)
        if status in ("FAILED",) and recovery and attempts < maxa:
            return "analyst"
        if status in ("FAILED",):
            return "fail"
        return "writer"

    def _route_after_auditor(self, state: AegisState) -> str:
        verdict = state.get("audit_verdict", "")
        attempts = state.get("writer_attempts", 0)
        maxa = state.get("max_attempts", self.max_attempts)
        recovery = state.get("recovery_enabled", True)
        if verdict == "REJECTED":
            if recovery and attempts < maxa:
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
        init = initial_state(self.run_id, self.topic, self.fault_rate, self.fault_seed, self.max_attempts,
                            self.recovery_enabled, self.forced_faults)
        config = {"configurable": {"thread_id": self.run_id}}
        final = self.graph.invoke(init, config=config)
        return final
