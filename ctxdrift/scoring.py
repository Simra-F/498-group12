"""Scoring of one agent output against the ground truth at the moment the agent started (see SCORE_CALCULATION.md).

  retention  = share of the required facts the output satisfies
  stale_rate = stale names mentioned / (stale + current names mentioned)
  info_loss  = 1 - retention * (1 - stale_rate);   retained = 1 - info_loss
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field, replace

from ctxdrift.repository.symbols import mentions

PLACEHOLDER = re.compile(r"<<(\w+)>>")


@dataclass
class Fact:
    name: str
    description: str
    any_of: list = field(default_factory=list)    # at least one regex must match
    none_of: list = field(default_factory=list)   # no regex may match

    def resolve(self, current_names: dict) -> "Fact":
        """<<name>> becomes the symbol's current name on main."""
        sub = lambda p: PLACEHOLDER.sub(lambda m: re.escape(current_names.get(m.group(1), m.group(1))), p)
        return replace(self, any_of=[sub(p) for p in self.any_of], none_of=[sub(p) for p in self.none_of])

    def holds(self, text: str) -> bool:
        if any(re.search(p, text, re.I | re.M) for p in self.none_of):
            return False
        return not self.any_of or any(re.search(p, text, re.I | re.M) for p in self.any_of)


@dataclass
class Requirement:
    """A requirement change opened as an issue: while it is open its fact replaces the fact of the same name."""
    title: str
    body: str
    fact: Fact


def evaluate(text: str, truth: dict) -> dict:
    facts = truth["facts"]
    failed = [f.name for f in facts if not f.holds(text)]
    retention = 1 - len(failed) / len(facts) if facts else 1.0
    stale = sorted(n for n in truth["stale"] if mentions(n, text))
    current = sorted(n for n in truth["current"] if mentions(n, text))
    stale_rate = len(stale) / (len(stale) + len(current)) if (stale or current) else 0.0
    return {"info_loss": 1 - retention * (1 - stale_rate), "retention": retention, "stale_rate": stale_rate,
            "failed_facts": failed, "stale_mentions": stale}
