"""Fault injection for simulated tool-call and schema fault runs."""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any, Callable, Optional


FAULT_TYPES = ["timeout", "server_error", "missing_file", "empty_result", "schema_error", "malformed_json"]


@dataclass
class FaultInjector:
    seed: int = 0
    rate: float = 0.15
    rng: random.Random = field(init=False)
    injected: list = field(default_factory=list)

    def __post_init__(self):
        self.rng = random.Random(self.seed)

    def maybe_fault(self, tool_name: str) -> Optional[str]:
        """Return a fault type string or None."""
        if self.rng.random() < self.rate:
            ft = self.rng.choice(FAULT_TYPES)
            self.injected.append({"tool": tool_name, "fault": ft})
            return ft
        return None

    def wrap(self, tool_name: str, fn: Callable, *args, **kwargs) -> Any:
        ft = self.maybe_fault(tool_name)
        if ft is not None:
            if ft == "timeout":
                raise TimeoutError(f"{tool_name}: simulated timeout")
            if ft == "server_error":
                raise RuntimeError(f"{tool_name}: simulated 500 server error")
            if ft == "missing_file":
                raise FileNotFoundError(f"{tool_name}: /data/findings.txt not found")
            if ft == "empty_result":
                return None
            if ft == "schema_error":
                return {"unexpected": "shape", "value": 123}
            if ft == "malformed_json":
                return "{not: valid json"
        return fn(*args, **kwargs)

    def reset(self):
        self.injected.clear()
        self.rng = random.Random(self.seed)
