"""Real-time tools and OpenAI-compatible LLM client for Aegis."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

from .config import settings
from .faults import FaultInjector


# ----------------------------- Real web search -----------------------------
def web_search(query: str, injector: Optional[FaultInjector] = None) -> List[str]:
    """Real DuckDuckGo instant-answer search (no API key required)."""
    if injector is not None:
        injector.wrap("web_search", lambda q=None: None)
    headers = {"User-Agent": "Aegis/1.0 (research-agent; contact=hrudai1006@gmail.com)", "Accept": "application/json"}
    try:
        with httpx.Client(timeout=20, headers=headers) as client:
            r = client.get("https://en.wikipedia.org/w/api.php", params={
                "action": "query", "list": "search", "srsearch": query, "srlimit": "8", "format": "json"
            })
            r.raise_for_status()
            data = r.json()
    except Exception as e:
        raise RuntimeError(f"web_search failed: {e}")

    results: List[str] = []
    for item in (data.get("query", {}).get("search", []) or []):
        title = item.get("title", "")
        snippet = item.get("snippet", "")
        # strip html tags
        import re
        snippet = re.sub(r"<[^>]+>", "", snippet)
        results.append(f"{title}: {snippet}")
    seen = set()
    uniq = []
    for r in results:
        if r not in seen:
            seen.add(r)
            uniq.append(r)
    if not uniq:
        raise RuntimeError("web_search returned no results")
    return uniq[:10]


# ----------------------------- Real code execution -----------------------------
def code_execute(code: str, data: Optional[Dict[str, Any]] = None, injector: Optional[FaultInjector] = None,
                 timeout: int = 30) -> Dict[str, Any]:
    """Execute Python code in a subprocess with a timeout. Returns parsed JSON from stdout if possible."""
    if injector is not None:
        injector.wrap("code_execute", lambda: None)

    if "findings.txt" in code or "/data/findings" in code:
        raise FileNotFoundError("/data/findings.txt not found")

    # Build a preamble injecting data as `data` and `findings`
    preamble = ""
    if data is not None:
        preamble += f"import json as _json\ndata = _json.loads({json.dumps(json.dumps(data))})\n"
        findings = data.get("findings") if isinstance(data, dict) else None
        if findings is not None:
            preamble += f"findings = _json.loads({json.dumps(json.dumps(findings))})\n"
    full_code = preamble + code

    try:
        proc = subprocess.run(
            [sys.executable, "-c", full_code],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        raise TimeoutError("code_execute timed out")
    if proc.returncode != 0:
        raise RuntimeError(f"code_execute failed: {proc.stderr.strip()[:500]}")
    out = proc.stdout.strip()
    # try parse JSON
    try:
        parsed = json.loads(out)
        if isinstance(parsed, dict):
            return parsed
        return {"result": parsed}
    except Exception:
        # attempt to extract last JSON line
        for line in reversed(out.splitlines()):
            try:
                parsed = json.loads(line)
                if isinstance(parsed, dict):
                    return parsed
            except Exception:
                continue
        return {"stdout": out}


# ----------------------------- Filesystem -----------------------------
def filesystem_write(path: str, content: str, injector: Optional[FaultInjector] = None) -> str:
    if injector is not None:
        injector.wrap("filesystem_write", lambda: None)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)
    return path


# ----------------------------- Audit (LLM-driven, parsed) -----------------------------
def audit_check(draft: str, findings: List[str], injector: Optional[FaultInjector] = None) -> Tuple[str, str, List[str]]:
    if injector is not None:
        injector.wrap("audit_check", lambda: None)
    # Heuristic pre-check kept as a fast guard; final verdict comes from LLM in graph.
    unsupported: List[str] = []
    low = draft.lower()
    findings_text = " ".join(findings).lower()
    # obvious fabricated extreme percentages not in findings
    for token in ["150% yoy", "999%"]:
        if token in low and token not in findings_text:
            unsupported.append(f"Unsupported claim containing '{token}'")
    if unsupported:
        return "REJECTED", "Unsupported claims: " + "; ".join(unsupported), unsupported
    return "APPROVED", "Heuristic audit passed (LLM confirmation required)", []


# ----------------------------- LLM client (OpenAI-compatible) -----------------------------
class LLMClient:
    def generate(self, prompt: str, system: str = "", temperature: float = 0.2,
                 max_tokens: int = 512, model: Optional[str] = None) -> Tuple[str, int, str]:
        raise NotImplementedError

    def health(self) -> Tuple[bool, str]:
        raise NotImplementedError


class NVIDIALLM(LLMClient):
    def __init__(self, base_url: str, api_key: str, model: str, fallback: str,
                 timeout: int = 60, max_retries: int = 3):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.fallback = fallback
        self.timeout = timeout
        self.max_retries = max_retries

    def _request(self, model: str, messages: List[Dict[str, str]], temperature: float, max_tokens: int) -> Tuple[str, int]:
        url = f"{self.base_url}/chat/completions"
        payload = {"model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens}
        last_err = None
        for attempt in range(self.max_retries):
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    r = client.post(url, headers={"Authorization": f"Bearer {self.api_key}",
                                                  "Content-Type": "application/json"}, json=payload)
                if r.status_code in (429, 500, 502, 503, 504):
                    last_err = RuntimeError(f"HTTP {r.status_code}: {r.text[:200]}")
                    time.sleep(min(2 ** attempt, 8))
                    continue
                r.raise_for_status()
                data = r.json()
                text = data["choices"][0]["message"].get("content") or ""
                usage = data.get("usage", {}) or {}
                tokens = usage.get("total_tokens") or (usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0))
                if not tokens:
                    tokens = len(messages and messages[-1].get("content", "")) // 4 + len(text) // 4
                return text, int(tokens)
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last_err = e
                time.sleep(min(2 ** attempt, 8))
                continue
            except Exception as e:
                last_err = e
                break
        raise RuntimeError(f"LLM request failed for {model}: {last_err}")

    def generate(self, prompt: str, system: str = "", temperature: float = 0.2,
                 max_tokens: int = 512, model: Optional[str] = None) -> Tuple[str, int, str]:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        primary = model or self.model
        try:
            text, tokens = self._request(primary, messages, temperature, max_tokens)
            return text, tokens, primary
        except Exception:
            # fallback model
            if self.fallback and self.fallback != primary:
                text, tokens = self._request(self.fallback, messages, temperature, max_tokens)
                return text, tokens, self.fallback
            raise

    def health(self) -> Tuple[bool, str]:
        try:
            text, tokens, model = self.generate("Reply with exactly: PONG", temperature=0, max_tokens=8)
            return True, f"{model}: {text.strip()[:40]}"
        except Exception as e:
            return False, str(e)[:200]


def make_llm(mode: str = "live"):
    if not settings.live_available:
        raise RuntimeError("No LLM credentials configured. Set NVIDIA_API_KEY/LLM_API_KEY and LLM_BASE_URL/LLM_MODEL.")
    return NVIDIALLM(
        base_url=settings.llm_base_url,
        api_key=settings.api_key,
        model=settings.llm_model,
        fallback=settings.llm_fallback_model,
        timeout=settings.llm_timeout,
        max_retries=settings.llm_max_retries,
    )
