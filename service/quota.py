"""Persistent, conservative cloud budget. A call reserves its estimate before it is sent."""

from __future__ import annotations

import json
import math
import threading
import time
from pathlib import Path

from service.errors import CallError


class Quota:
    """Rolling 60 s / 24 h ledger in one JSONL file shared by pilot and main runs."""

    def __init__(self, limits: dict, ledger: Path) -> None:
        self.limits = limits
        self.ledger = ledger
        self.lock = threading.Lock()

    def usage(self) -> dict:
        now = time.time()
        try:
            rows = (
                [json.loads(line) for line in self.ledger.read_text().splitlines()]
                if self.ledger.exists()
                else []
            )
        except (OSError, ValueError) as error:
            # An unreadable ledger means unknown spending, so stop instead of guessing zero.
            raise CallError("quota_guard", f"ledger unreadable: {error}") from error
        day = [r for r in rows if 0 <= now - r["ts"] < 86400]
        minute = [r for r in day if now - r["ts"] < 60]
        return {
            "rpd": sum(not r.get("adjustment") for r in day),
            "rpm": sum(not r.get("adjustment") for r in minute),
            "tpd": sum(r["tokens"] for r in day),
            "tpm": sum(r["tokens"] for r in minute),
        }

    def check_run(self, calls: int, interval_s: float) -> None:
        """Refuse to start a condition whose worst case cannot finish inside the budget."""
        used, est, frac = (
            self.usage(),
            self.limits["estimated_tokens_per_call"],
            self.limits["budget_fraction"],
        )
        if used["rpd"] + calls > math.floor(self.limits["rpd"] * frac) or used[
            "tpd"
        ] + calls * est > math.floor(self.limits["tpd"] * frac):
            raise CallError("quota_guard", "daily budget cannot cover a full condition")
        per_minute = math.ceil(60 / interval_s)
        if per_minute > self.limits["rpm"] or per_minute * est > self.limits["tpm"]:
            raise CallError("quota_guard", "arrival rate exceeds the minute budget")

    def reserve(self) -> float:
        with self.lock:
            used, est, frac = (
                self.usage(),
                self.limits["estimated_tokens_per_call"],
                self.limits["budget_fraction"],
            )
            for key, add in (("rpd", 1), ("rpm", 1), ("tpd", est), ("tpm", est)):
                cap = self.limits[key] * (frac if key in ("rpd", "tpd") else 1)
                if used[key] + add > cap:
                    raise CallError("quota_guard", key)
            ts = time.time()
            self._append({"ts": ts, "tokens": est})
            return ts

    def settle(self, ts: float, actual) -> None:
        """Record tokens above the estimate. Never refund: cached tokens are not assumed."""
        est = self.limits["estimated_tokens_per_call"]
        if actual is not None and actual > est:
            with self.lock:
                self._append({"ts": ts, "tokens": actual - est, "adjustment": True})

    def _append(self, row: dict) -> None:
        try:
            with open(self.ledger, "a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
        except OSError as error:
            raise CallError("quota_guard", f"ledger not writable: {error}") from error
