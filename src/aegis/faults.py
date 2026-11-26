"""Real-time fault injection for Aegis."""

from __future__ import annotations

import random
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple


FAULT_TYPES = ["timeout", "server_error", "missing_file", "empty_result", "schema_error", "malformed_json", "latency_spike"]


@dataclass
class FaultInjector:
    seed: int = 0
    rate: float = 0.15
    forced: List[Tuple[str, str]] = field(default_factory=list)  # (tool_name, fault_type)
    rng: random.Random = field(init=False)
    injected: List[Dict[str, Any]] = field(default_factory=list)
    _forced_idx: Dict[str, int] = field(default_factory=dict, init=False)

    def __post_init__(self):
        self.rng = random.Random(self.seed)
        self._forced_idx = {}

    def _next_forced(self, tool_name: str) -> Optional[str]:
        # return forced fault for this tool if any remaining
        candidates = [f for f in self.forced if f[0] == tool_name]
        i = self._forced_idx.get(tool_name, 0)
        if i < len(candidates):
            self._forced_idx[tool_name] = i + 1
            return candidates[i][1]
        return None

    def maybe_fault(self, tool_name: str) -> Optional[str]:
        forced = self._next_forced(tool_name)
        if forced is not None:
            self.injected.append({"tool": tool_name, "fault": forced, "forced": True})
            return forced
        if self.rng.random() < self.rate:
            ft = self.rng.choice(FAULT_TYPES)
            self.injected.append({"tool": tool_name, "fault": ft, "forced": False})
            return ft
        return None

    def wrap(self, tool_name: str, fn: Callable, *args, **kwargs) -> Any:
        ft = self.maybe_fault(tool_name)
        if ft is not None:
            if ft == "timeout":
                time.sleep(0.2)
                raise TimeoutError(f"{tool_name}: injected timeout")
            if ft == "server_error":
                raise RuntimeError(f"{tool_name}: injected 500 server error")
            if ft == "missing_file":
                raise FileNotFoundError(f"{tool_name}: /data/findings.txt not found")
            if ft == "empty_result":
                return None
            if ft == "schema_error":
                return {"unexpected": "shape", "value": 123}
            if ft == "malformed_json":
                return "{not: valid json"
            if ft == "latency_spike":
                time.sleep(0.5)
                return fn(*args, **kwargs)
        return fn(*args, **kwargs)

    def reset(self):
        self.injected.clear()
        self.rng = random.Random(self.seed)
        self._forced_idx.clear()
