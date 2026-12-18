"""V's work around each agent of one chain, shared by every engine (manual pipeline, LangGraph, LangChain).

  begin()  before an agent: the people's turn (lockstep), periodic reconcile, the agent's repository view, and V's
           update notes when the agent has missed more than `s` relevant changes
  check()  after it: stale names fixed by code; if the output still contradicts V, the stage runs once more with
           V's corrections (recheck() then fixes names in the re-run's answer)
  end()    score the output against the ground truth and record the stage's row (raw_* = the same score before
           V fixed any names, so we can tell what the model wrote apart from what V corrected)

Modes
  none      the snapshot taken when the task started, for every agent
  full      re-read the whole repository before every agent
  lean2     V: plan roles get V's brief, the others the brief + focus files; update notes; output check
  aware     lean2 + the ledger of earlier stages, kept up to date with V (ledger.py)
  restart   restart the chain from the first agent on a relevant change (at most `max_restarts` times)
  interval  deliver V's updates every `sync_every` agents
  commit    deliver every change, unfiltered, whenever the repository changed
The stress-test variants aware@N (ledger budget N tokens) and cut@N (same budget, no buckets) run as `aware`.
"""
from __future__ import annotations
import re

from ctxdrift.sync.ledger import Aware
from ctxdrift.repository.repo import parse_files
from ctxdrift.agents.roles import BRIEF_ONLY, role_class
from ctxdrift.scoring import evaluate
from ctxdrift.sync.source_of_truth import SourceOfTruth, render_updates

MODES = ("none", "full", "lean2", "aware", "restart", "interval", "commit")
FRAMEWORK_MODES = ("none", "full", "lean2", "aware")
CHECKED = ("lean2", "aware")


def ledger_variant(mode: str) -> tuple:
    """Mode label -> (mode, ledger budget in tokens or None, cut). aware@300 / cut@300 are the stress-test variants."""
    name, _, budget = mode.partition("@")
    if name not in ("aware", "cut"):
        return mode, None, False
    return "aware", (int(budget) if budget else None), name == "cut"


def fix_names(text, changes):
    """Replace stale names (renamed, or proposed only in a PR) with the name on main. No LLM call."""
    for c in changes:
        text = re.sub(rf"(?<![\w$]){re.escape(c.names[0])}(?![\w$])", c.names[1], text)
    return text


def fixable(changes):
    return [c for c in changes if c.kind in ("rename", "pr") and len(c.names) == 2]


def common_prefix(a: str, b: str) -> int:
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


class Sync:
    def __init__(self, llm, repo, task, truth, pipeline, keywords=(), focus=(), mode="none", s=0, lockstep=None,
                 clock=None, rules_file="CONTRIBUTING.md", behavior_check=False, label_fallback=True,
                 ledger_budget=None, ledger_cut=False, sync_every=2, max_restarts=2, reconcile_every=3):
        if mode not in MODES:
            raise ValueError(f"unknown mode {mode!r}; choose from {MODES}")
        self.llm, self.repo, self.task, self.truth, self.pipeline = llm, repo, task, truth, list(pipeline)
        self.mode, self.s, self.lockstep, self.clock = mode, s, lockstep, clock
        self.sync_every, self.max_restarts, self.reconcile_every = sync_every, max_restarts, reconcile_every
        self.v = SourceOfTruth(repo, keywords, rules_file)
        self.focus = list(focus)
        self.snapshot, self.v0 = repo.digest(focus=self.focus), self.v.version
        self.snapshot_files = repo.files()
        self.brief0 = self.v.brief(self.v0, self.snapshot_files) if mode in CHECKED else ""
        self.synced = (self.v0, repo.version)          # V version / repo version the delivered updates reach
        self.aw = Aware(self.v, repo, task, keywords, llm, behavior_check, label_fallback, ledger_budget, ledger_cut) \
            if mode == "aware" else None
        self.updates, self.context, self.log, self.earlier = "", task, "", ""
        self.prev_role, self.prev_text = None, ""
        self.hop, self.restarts, self.rows, self.calls_per_role = 0, 0, [], {}

    def begin(self) -> str:
        """Prepare the next agent; returns its role. Sets repo_text, header, updates, log and earlier."""
        self.hop += 1
        role = self.pipeline[self.hop - 1]
        v, repo = self.v, self.repo
        if self.lockstep:
            self.lockstep.step()
        if self.hop % self.reconcile_every == 0:
            v.reconcile()
        refreshed, trigger = False, ""
        if (self.mode == "restart" and self.hop > 1 and self.restarts < self.max_restarts
                and v.relevant(v.diff(self.synced[0]), self.context, self.focus)):
            self.restarts += 1
            self.snapshot, self.v0 = repo.digest(focus=self.focus), v.version
            self.synced, refreshed, trigger = (self.v0, repo.version), True, "restart"
            self.context, self.prev_role, self.prev_text = self.task, None, ""
            self.hop, role = 1, self.pipeline[0]
        if self.mode == "full":
            self.repo_text, self.header = repo.digest(focus=self.focus), f"v{v.version}"
            self.synced = (v.version, repo.version)
        else:
            self.repo_text, self.header = self.snapshot, f"v{self.v0}"
            if self.mode == "lean2":
                self.repo_text = self.brief0 + self._focus_files(role, self.snapshot_files)
            if self.aw:
                self.repo_text, self.header = self.aw.view(role, self.focus), f"v{self.aw.v0}"
            if self.mode in CHECKED and len(v.relevant(v.diff(self.synced[0]), self.context, self.focus)) > self.s:
                trigger, refreshed = "count", True
                self.synced = (v.version, repo.version)
                net = v.relevant(v.diff(self.aw.v0 if self.aw else self.v0), self.context, self.focus)
                self.updates = render_updates(self.task, net, self.v0, v.version) if net else ""
                if self.aw:
                    p0, self.updates = self.aw.notes(net, self.focus)
                    if self.aw.maybe_rebuild(self.updates, p0, self.focus):
                        self.repo_text, self.header = self.aw.view(role, self.focus), f"v{self.aw.v0}"
                        p0, self.updates = self.aw.notes(v.relevant(v.diff(self.aw.v0), self.context, self.focus), self.focus)
            elif self.mode == "interval" and self.hop > 1 and (self.hop - 1) % max(1, self.sync_every) == 0:
                trigger, refreshed, self.synced = "interval", True, (v.version, repo.version)
                net = v.relevant(v.diff(self.v0), self.context, self.focus)
                self.updates = render_updates(self.task, net, self.v0, v.version) if net else ""
            elif self.mode == "commit" and repo.version > self.synced[1]:
                trigger, refreshed, self.synced = "commit", True, (v.version, repo.version)
                net = v.diff(self.v0)
                self.updates = render_updates(self.task, net, self.v0, v.version) if net else ""
        history_fixes = 0
        if self.aw:
            history_fixes = self.aw.ledger.update(self.focus, force=self.hop % self.reconcile_every == 0)
            self.log, self.earlier = self.aw.log(), self.aw.ledger.select(role, self.focus, len(self.repo_text))
        self.role = role
        self.stage = {"refreshed": refreshed, "trigger": trigger, "corrected": False, "divergent": [], "code_fixes": 0,
                      "history_fixes": history_fixes,
                      "unseen_relevant": len(v.relevant(v.diff(self.synced[0]), self.context, self.focus)),
                      "unseen_events": repo.version - self.synced[1],
                      "truth": self.truth.snapshot()}       # graded against what was true when the agent started
        return role

    def _focus_files(self, role, files) -> str:
        if role_class(role) in BRIEF_ONLY:
            return ""
        return "".join(f"\n\n--- {p} ---\n{files[p]}" for p in self.focus if p in files)

    def check(self, text) -> tuple:
        """(text with stale names fixed, re-run?). On a re-run, self.updates holds V's corrections."""
        if self.mode not in CHECKED:
            return text, False
        v, st = self.v, self.stage
        divergent = v.divergence(text, self.v0, self.task)
        st["raw"] = evaluate(text, st["truth"])
        fixes = fixable(divergent)
        text = fix_names(text, fixes)
        st["code_fixes"] = len(fixes)
        st["divergent"] = [c for c in divergent if c not in fixes]
        if not st["divergent"]:
            return text, False
        st["corrected"], st["trigger"] = True, "drift"
        net = v.relevant(v.diff(self.aw.v0 if self.aw else self.v0), self.context + "\n" + text, self.focus)
        net += [c for c in st["divergent"] if c not in net]
        self.updates = self.aw.notes(net, self.focus)[1] if self.aw else render_updates(self.task, net, self.v0, v.version)
        return text, True

    def recheck(self, text) -> str:
        self.stage["raw"] = evaluate(text, self.stage["truth"])     # the re-run's answer is the one that counts now
        return fix_names(text, fixable(self.v.divergence(text, self.v0, self.task)))

    def end(self, text, stats, **extra) -> dict:
        """Score the accepted output and record its row. stats: prompt/completion/cached tokens, seconds, recomputed."""
        st, role = self.stage, self.role
        if self.aw:
            self.aw.ledger.ingest(self.hop, role, text, self.focus, context_texts=(self.repo_text, self.task))
            ls = self.aw.ledger.take_llm_stats()
            stats = {**stats, "prompt_tokens": stats["prompt_tokens"] + ls["prompt_tokens"],
                     "completion_tokens": stats["completion_tokens"] + ls["completion_tokens"]}
            extra.update(self.aw.stats(), history_fixes=st["history_fixes"], ledger_llm_calls=ls["calls"],
                         label_calls=ls["ledger-label"], behaviour_calls=ls["behaviour-check"])
        if self.clock:
            self.clock.update(stats["seconds"])
        self.calls_per_role[role] = self.calls_per_role.get(role, 0) + 1
        score = evaluate(text, st["truth"])
        raw = st.get("raw", score)                      # modes without the output check: nothing was fixed
        row = {"hop": self.hop, "role": role, "role_call": self.calls_per_role[role], "role_class": role_class(role),
               **score, "raw_info_loss": raw["info_loss"], "raw_stale_rate": raw["stale_rate"],
               "raw_stale_mentions": raw["stale_mentions"],
               "unseen_relevant": st["unseen_relevant"], "unseen_events": st["unseen_events"],
               "refreshed": st["refreshed"] or st["corrected"], "trigger": st["trigger"],
               "update_tokens": len(self.updates) // 4, "divergence": len(st["divergent"]),
               "extra_calls": int(st["corrected"]), "code_fixes": st["code_fixes"], "restarts": self.restarts,
               "repo_version": self.repo.version, "v_version": self.v.version,
               "prompt_tokens": stats["prompt_tokens"], "completion_tokens": stats["completion_tokens"],
               "recomputed_tokens": stats["recomputed"], "cached_tokens": stats.get("cached_tokens"),
               "seconds": round(stats["seconds"], 2), "text": text, **extra}
        self.rows.append(row)
        for path in parse_files(text, self.repo.files()):
            if path not in self.focus:
                self.focus.append(path)
        self.context += "\n" + text
        self.prev_role, self.prev_text = role, text
        return row
