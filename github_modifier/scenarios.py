"""Scenarios: how hard the repository changes while the MAS works.

rate    expected events per MAS stage (wait times scale with the measured stage duration)
weights mix of operations:
  rename       rename a public symbol everywhere (breaking)
  cosmetic     harmless edit from the task file (title, tagline, colour)
  issue        open an issue that changes a requirement
  close_issue  withdraw a requirement
  revert       undo an earlier rename
  pr_open      open a PR proposing a rename (not on main yet)
  pr_merge     merge an open PR (closed on conflict)
  pr_reject    close an open PR unmerged
  add_helper   add a shared helper module, sometimes with a new rule
  behavior     change what a function does, keeping its name
"""
from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class Level:
    name: str
    rate: float
    weights: dict = field(default_factory=dict)
    max_events: int = 12
    description: str = ""


LEVELS = {
    "static": Level("static", 0.0, {}, 0, "control: nobody touches the repository"),
    "light": Level("light", 0.3, {"cosmetic": 0.6, "rename": 0.2, "issue": 0.2}, 4,
                   "occasional changes, mostly cosmetic"),
    "moderate": Level("moderate", 0.6, {"cosmetic": 0.25, "rename": 0.35, "issue": 0.2, "close_issue": 0.05,
                                        "revert": 0.05, "pr_open": 0.05, "pr_merge": 0.05, "add_helper": 0.05}, 8,
                      "a steady stream of mixed changes"),
    "heavy": Level("heavy", 1.2, {"rename": 0.45, "issue": 0.2, "cosmetic": 0.1, "close_issue": 0.05,
                                  "revert": 0.05, "pr_open": 0.1, "pr_merge": 0.05, "add_helper": 0.05}, 12,
                   "frequent breaking renames and requirement changes"),
    "churn": Level("churn", 1.0, {"rename": 0.2, "revert": 0.25, "issue": 0.15, "close_issue": 0.2,
                                  "pr_open": 0.1, "pr_reject": 0.1}, 12,
                   "state reconciliation stress: reverts, withdrawn issues, rejected PRs"),
    "stress": Level("stress", 1.2, {"rename": 0.25, "behavior": 0.2, "issue": 0.15, "close_issue": 0.1,
                                    "revert": 0.05, "pr_open": 0.1, "pr_reject": 0.05, "add_helper": 0.1}, 16,
                    "ledger stress test: many changes of every kind, incl. behaviour changes that keep the name"),
}
