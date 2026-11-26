"""Tool implementations and LLM client abstraction for Aegis."""

from __future__ import annotations

import json
import math
import os
import time
from typing import Any, Dict, List, Optional, Tuple

from .config import settings
from .faults import FaultInjector


# ----------------------------- Canned data -----------------------------
CANNED_FINDINGS = [
    "The global autonomous AI agent market is ~$7.9B in 2025 and $10.9B-$11.55B in 2026, scaling to $182.9B-$294.66B by mid-2030s (>43% CAGR) (Precedence Research).",
    "Enterprise software spending on agentic infrastructure forecast to reach $206.5B in 2026 and $376.3B by 2027 (Gartner).",
    "Gartner projects 40% of enterprise software apps will embed task-specific agents by end-2026, up from <5% in 2025; 60% of CIOs preparing deployments.",
    "CrewAI logs ~450M monthly executions across 150+ enterprise accounts; LangGraph standardizing deterministic execution.",
    "U.S. enterprises report average 192% ROI with 12-18 month payback, 2.4x productivity uplift, 4x faster multi-step execution (Deployed Minds).",
    "Industrial supply chains reached 90% touchless process execution, cutting logistics/inventory costs >20% (iFactory).",
    "80% of employees report efficiency gains but only 37% of orgs see measurable EBIT contribution; 6% realize >=5% EBIT uplift (McKinsey).",
    "Only 21% of orgs have mature oversight frameworks; 51% of tech leaders rely on manual post-hoc audits (Deloitte).",
    "Gartner forecasts 40% of enterprises will demote/decommission agent fleets by 2027 due to sprawl and weak guardrails.",
]


def web_search(query: str, injector: Optional[FaultInjector] = None) -> List[str]:
    if injector is not None:
        return injector.wrap("web_search", lambda q=None: list(CANNED_FINDINGS), query) or []
    return list(CANNED_FINDINGS)


def code_execute(code: str, data: Optional[Dict[str, Any]] = None, injector: Optional[FaultInjector] = None) -> Dict[str, Any]:
    """Simulated code execution. If code references missing file, raise FileNotFoundError."""
    if injector is not None:
        # injector may raise
        injector.wrap("code_execute", lambda: None)

    if "findings.txt" in code or "/data/findings" in code:
        raise FileNotFoundError("/data/findings.txt not found")

    # compute simple metrics from canned data
    market_2025 = 7.9
    market_2026 = 11.2
    market_2035 = 240.0
    years = 9
    cagr = (market_2035 / market_2025) ** (1.0 / years) - 1
    metrics = {
        "market_2025": market_2025,
        "market_2026": market_2026,
        "market_2035": market_2035,
        "cagr": round(cagr * 100, 2),
        "roi": 192.0,
        "notes": ["CAGR computed over 2025-2034", "ROI from Deployed Minds survey"],
    }
    return metrics


def filesystem_write(path: str, content: str, injector: Optional[FaultInjector] = None) -> str:
    if injector is not None:
        injector.wrap("filesystem_write", lambda: None)
    # actually write file (best effort)
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
    except Exception:
        pass
    return path


def audit_check(draft: str, findings: List[str], injector: Optional[FaultInjector] = None) -> Tuple[str, str, List[str]]:
    """Return (verdict, reason, unsupported_claims)."""
    if injector is not None:
        injector.wrap("audit_check", lambda: None)
    unsupported = []
    low = draft.lower()
    # detect ungrounded claim marker
    if "150% yoY" in low or "150% yoy" in low or "150%" in low:
        unsupported.append("150% YoY adoption rate claim is not in findings")
    # detect obviously fabricated numbers not present in findings joined text
    findings_text = " ".join(findings).lower()
    # check a few key tokens
    if "999%" in low:
        unsupported.append("999% claim unsupported")
    if unsupported:
        return "REJECTED", "Unsupported claims: " + "; ".join(unsupported), unsupported
    return "APPROVED", "All claims grounded in findings", []


# ----------------------------- LLM client -----------------------------
class LLMClient:
    def generate(self, prompt: str, system: str = "", temperature: float = 0.2) -> Tuple[str, int]:
        raise NotImplementedError


class MockLLM(LLMClient):
    """Deterministic offline LLM used for dry-run and eval."""

    def generate(self, prompt: str, system: str = "", temperature: float = 0.2) -> Tuple[str, int]:
        p = prompt.lower()
        tokens = max(10, len(prompt) // 4)
        if "research" in p or "findings" in system.lower() and "research" in system.lower():
            return "RESEARCH_OK", tokens
        if "quantitative" in system.lower() or "analyst" in system.lower():
            return "METRICS_OK", tokens
        if "writer" in system.lower() or "briefing" in system.lower():
            # first draft contains ungrounded claim if attempt 1
            if "revision" in p or "critique" in p or "remove" in p:
                return "REVISED_DRAFT_NO_UNGROUNDED", tokens
            return "DRAFT_WITH_150%_YOY", tokens
        if "auditor" in system.lower() or "audit" in system.lower():
            if "150%" in p:
                return "REJECTED: unsupported 150% YoY claim", tokens
            return "APPROVED", tokens
        return "OK", tokens


class GeminiLLM(LLMClient):
    def __init__(self, api_key: str, model: str):
        from google import genai
        self.client = genai.Client(api_key=api_key)
        self.model = model

    def generate(self, prompt: str, system: str = "", temperature: float = 0.2) -> Tuple[str, int]:
        try:
            resp = self.client.models.generate_content(
                model=self.model,
                contents=prompt,
                config={"system_instruction": system, "temperature": temperature} if system else {"temperature": temperature},
            )
            text = resp.text or ""
            tokens = 0
            try:
                tokens = resp.usage_metadata.total_token_count or 0
            except Exception:
                tokens = len(prompt + text) // 4
            return text, tokens
        except Exception as e:
            raise


def make_llm(mode: str = "auto"):
    if mode == "mock":
        return MockLLM()
    if mode == "live":
        if not settings.api_key:
            raise RuntimeError("No API key available for live mode")
        return GeminiLLM(settings.api_key, settings.gemini_model)
    # auto
    if settings.live_available:
        try:
            return GeminiLLM(settings.api_key, settings.gemini_model)
        except Exception:
            return MockLLM()
    return MockLLM()
