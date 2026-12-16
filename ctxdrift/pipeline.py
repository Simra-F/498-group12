from __future__ import annotations
import re
import time
from collections import Counter

from kv_efficiency.prefix import recomputed_by_section

from .roles import default_roles, instruction, role_class
from .source_of_truth import SourceOfTruth, render_updates
from .symbols import mentions
from .tracker import evaluate

"""
This file runs the chain of AI agents and decides what each agent sees in its prompt.

Agent 1: the multi-agent system building Feature A (default chain, see roles.py for others):
  planner -> researcher -> (coder -> reviewer) x rounds -> lead (final PR content)

Different strategies on the MAS problem (`mode`):
  none = "regular system": the snapshot taken when the task started, for every stage
  full = re-read the whole repository before every stage (expensive, breaks prefix caching)
  v    = proposed: snapshot + net changes from the source of truth V. A refresh happens when EITHER backup fires:
           count: more than `s` relevant changes are unseen
           time : a relevant change has waited at least `t_max` agent calls
         Relevance prioritises the MAS's focus files (task files + files the agents edit). Agents can also call
         lookup() on V.
  drift = output-checked: a stage runs on the snapshot with no updates up front; its OUTPUT is compared with V
         (by code). Only if it diverges by more than `drift_threshold` facts is it re-run once with V's
         corrections; the corrections then stay in later prompts (V carries them on), else the chain continues.
  hybrid = v + drift: V's updates up front, and the output check as a safety net.
  lean   = the proposed system, cheaper: hybrid with
           #1 role briefs: plan- and investigate-class roles get V's code-generated fact list instead of raw
              files; the others get the fact list plus only the focus files
           #4 code-fixed corrections: stale or PR-only names in an output are replaced by code (0 tokens); other
              divergences (new/withdrawn issues and rules, removed symbols) are sent to the NEXT subagent; only the
              final lead is re-run if it still diverges
  lean2  = lean, but only plan-class roles get the brief alone and any stage that diverges is re-run (like hybrid)
  aware  = lean2, and every agent also sees what the EARLIER stages did, brought up to date with V before it is
           handed on (ledger.py): the 2 most recent answers in full, older ones as priority-bucketed items (core
           items are never shortened), stale names fixed and outdated items marked in place; notes are one line per
           changed thing and bounded (the snapshot is re-taken once they outgrow it); the role comes last.

Baselines from related practice (same V bookkeeping, different delivery policy):
  restart  = full workflow restart: when a relevant change arrives mid-task, the work so far is thrown away and the
             chain starts again from the first stage on a fresh snapshot (at most `max_restarts` times, so a run
             always finishes; the discarded stages stay in the rows, so their tokens are counted)
  interval = fixed-interval sync: V's relevant updates are delivered every `sync_every` stages, whether or not
             anything changed
  commit   = commit-triggered sync: whenever any repository event happened since the last sync, EVERY change is
             delivered, with no relevance filtering

Roles and pipeline shape (ctxdrift/roles.py): stages are role names grouped into capability classes (plan,
investigate, implement, verify, integrate). Who gets V's brief alone is decided by CLASS, not by name or position,
so a planner in the middle or a second researcher at the end is treated correctly; the final stage is the one whose
output leaves the system (the PR), so it gets the strictest check. Default: the 5-role chain used in the paper;
presets "short" and "long" (10 stages) test how drift compounds with chain length.

Pull requests (source_of_truth.py): a PR is a pending proposal until merged; names that exist only in a non-merged
PR (open, rejected or superseded) are flagged by the output check, and agents are told when a PR whose names they
used is rejected or replaced, so a withdrawn proposal is "forgotten" at the next handoff.

Prompt layout (stable parts first so a prefix cache can reuse them):
  TASK | REPOSITORY snapshot | REPOSITORY UPDATES (V only, changes only on refresh) | ROLE | PREVIOUS STAGE
  aware: TASK | REPOSITORY | CHANGE LOG | REPOSITORY UPDATES | EARLIER STAGES | ROLE
"""

# The default system prompt (the JavaScript Taskbox). Other repositories pass their own, built from the task file
# (Task.system_prompt: repository name + description), so nothing below is specific to one repository.
SYSTEM = ("You are a member of a multi-agent software team working on the Taskbox GitHub repository, an open-source "
          "static web app in plain HTML/CSS/JavaScript. Be concise. Use names exactly as they exist in the repository now.")
ROLES = {   # the default chain's instructions (the full library, with capability classes, is in roles.py)
    "planner": "PLANNER. Break the task into concrete implementation steps and list the files to change.",
    "researcher": "RESEARCHER. Name the exact files, functions, variables and rules the plan depends on, spelled exactly as in the repository.",
    "coder": "CODER. Write the complete changed files in fenced code blocks, each preceded by its path on its own line.",
    "reviewer": "REVIEWER. Check the code against the task, the repository rules and the current repository state; output the corrected complete files, each preceded by its path.",
    "lead": "LEAD. Produce the final pull request: the complete changed files, each preceded by its path on its own line, then a two-line summary.",
}
FACTS_TAIL = " End with a 'FACTS:' list of the exact function/variable names, files and requirements the next stage must rely on."
LOOKUP_HINT = " If you are not sure a name or requirement is still current, call the lookup tool."
LOOKUP_TOOL = {"type": "function", "function": {
    "name": "lookup",
    "description": "Look up the CURRENT state of a symbol name, file path, or issue/PR number (#n) in the repository's source of truth.",
    "parameters": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}}}
PATH = r"([\w./-]+\.(?:js|mjs|ts|html|css|md|json|py|toml|java|hpp|hh|h|cpp|cc|cxx|c|sh|txt|cmake))"
FILE_BLOCK = re.compile(r"(?:^|\n)[#*`>\s-]*(?:(?:file|path|filename|updated|new file)\s*[:=]?\s*)?[*`]*" + PATH
                        + r"[`*:)\s]*(?:\([^)\n]*\))?[`*:\s]*\n```[\w-]*\n(.*?)```", re.S | re.I)
# A fenced block that names its file in a first-line comment: // src/x.js, /* src/x.css */, <!-- index.html -->
COMMENT_BLOCK = re.compile(r"```[\w-]*\n\s*(?://|/\*|<!--|#)\s*(?:file:?\s*)?" + PATH + r"[^\n]*\n(.*?)```", re.S | re.I)


MODES = ("none", "full", "v", "drift", "hybrid", "lean", "lean2", "aware", "restart", "interval", "commit")
LEAN = ("lean", "lean2", "aware")
RERUN_ANY = ("lean2", "aware")   # re-run any stage that diverges (lean: only the final one)


def stages(rounds: int = 2) -> list:
    # The default list of agents, in order.
    return default_roles(rounds)


def parse_files(text: str, existing=()) -> dict:
    # Get the files an agent wrote in its answer: a path line followed by a code block.
    # A short path like `storage.js` becomes `src/storage.js` if only one file matches.
    out = {}
    found = FILE_BLOCK.findall(text or "")
    labelled = {path for path, _ in found}
    found += [(path, body) for path, body in COMMENT_BLOCK.findall(text or "") if path not in labelled]
    for path, body in found:
        path = path.lstrip("./")
        if existing and path not in existing:
            matches = [p for p in existing if p.endswith("/" + path)]
            path = matches[0] if len(matches) == 1 else path
        out[path] = body
    return out


BRIEF_ONLY = {"lean": ("plan", "investigate"), "lean2": ("plan",), "aware": ("plan",)}   # capability classes that get V's brief only


def _fix_names(text, changes):
    # Fix wrong names by code (no LLM call): old names and names that only exist in a PR
    # are replaced with the name that is on main now.
    for c in changes:
        wrong, right = c.names[0], c.names[1]
        text = re.sub(rf"(?<![\w$]){re.escape(wrong)}(?![\w$])", right, text)
    return text


def _lcp(a: str, b: str) -> int:
    # Number of characters that are the same at the start of a and b.
    n = min(len(a), len(b))
    i = 0
    while i < n and a[i] == b[i]:
        i += 1
    return i


def _build(task, header, repo_text, updates, role, mode, lookup, prev_role, prev_text):
    # Put one agent's prompt together. Parts that rarely change come first, so the cache can reuse them.
    prompt =(f"### TASK\n{task}\n\n### REPOSITORY (snapshot at {header})\n{repo_text}\n\n{updates}"
              f"### YOUR ROLE\n{instruction(role)}{FACTS_TAIL}{LOOKUP_HINT if mode == 'v' and lookup else ''}\n\n")
    return prompt + (f"### PREVIOUS STAGE ({prev_role})\n{prev_text}\n" if prev_role else "")


def _build_aware(task, header, repo_text, log, updates, earlier, role):
    from .ledger import AWARE_TAIL
    return (f"### TASK\n{task}\n\n### REPOSITORY (snapshot at {header})\n{repo_text}\n\n{log}{updates}{earlier}"
            f"### YOUR ROLE\n{instruction(role)}{AWARE_TAIL}\n")


def run_chain(llm, repo, task, truth, keywords=(), focus=(), mode="none", s=0, t_max=None, rounds=2, clock=None,
              lockstep=None, lookup=True, reconcile_every=3, drift_threshold=0, roles=None, system=SYSTEM,
              rules_file="CONTRIBUTING.md", observer=None, poll=False, sync_every=2, max_restarts=2,
              behavior_check=False, label_fallback=True):
    # Run every agent in order. Returns (rows, final_text): one row per agent with its scores and costs.
    #   roles: list of role names (default: the 5-role chain)
    #   system: the system prompt (Task.system_prompt)
    #   observer(event, data): live watch callback ("start", "stage", "end")
    #   poll: check the repo for outside changes (people editing on github.com) before every agent
    #   behavior_check / label_fallback: mode aware's optional LLM checks (ledger.py): judge body-only
    #   changes of symbols the earlier stages relied on / label unsure items
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; choose from {MODES}")
    hop = 0
    if lockstep:                 # reproducible runs measure time in agent calls
        clock_fn, to_calls = (lambda: hop), (lambda dt: dt)
    else:                        # parallel runs measure wall time, converted to "agent calls" by the stage clock
        clock_fn = time.time
        to_calls = lambda dt: dt / (clock.hop_seconds if clock else 20.0)
    v = SourceOfTruth(repo, keywords, clock_fn, rules_file)   # in none/full mode V only observes (to measure staleness)
    pipeline = list(roles) if roles else stages(rounds)
    if observer:
        observer("start", {"mode": mode, "roles": pipeline, "task": task})
    focus = list(focus)
    snapshot, v0, r0 = repo.digest(focus=focus), v.version, repo.version
    snapshot_files = repo.files()
    brief0 = v.brief(v0, snapshot_files) if mode in LEAN else ""
    carry, force_next = [], False                 # lean: corrections deferred to the next subagent
    synced = (v0, r0)                             # V version / repo version the delivered updates reach
    updates, context, prev_role, prev_text, prev_prompt = "", task, None, "", ""
    rows, calls_per_role = [], {}
    restarts = 0
    aw = None
    if mode == "aware":
        from .ledger import Aware
        aw = Aware(v, repo, task, keywords, focus, llm, behavior_check, label_fallback)
    log = earlier = ""

    # One loop = one agent. hop is the agent's position in the chain (1, 2, 3, ...).
    while hop < len(pipeline):
        hop += 1
        role = pipeline[hop - 1]
        if lockstep:
            lockstep.step()
        if poll:
            repo.poll()
        if hop % reconcile_every == 0:
            v.reconcile()

        # Step 1: decide what this agent sees, based on the mode.
        refreshed, trigger = False, ""
        if (mode == "restart" and hop > 1 and restarts < max_restarts
                and v.relevant(v.diff(synced[0]), context, focus)):
            # full workflow restart: drop the work so far and begin again from the first stage on a fresh snapshot
            restarts += 1
            snapshot, v0, r0 = repo.digest(focus=focus), v.version, repo.version
            synced, refreshed, trigger = (v0, r0), True, "restart"
            context, prev_role, prev_text = task, None, ""
            hop, role = 1, pipeline[0]
        if mode == "full":
            repo_text, synced, header = repo.digest(focus=focus), (v.version, repo.version), f"v{v.version}"
        else:
            repo_text, header = snapshot, f"v{v0}"
            if mode in LEAN:
                repo_text = brief0
                if role_class(role) not in BRIEF_ONLY[mode]:
                    repo_text += "".join(f"\n\n--- {p} ---\n{snapshot_files[p]}" for p in focus if p in snapshot_files)
            if aw:
                repo_text, header = aw.view(role, focus), f"v{aw.v0}"
            if mode in ("v", "hybrid") + LEAN:
                pending = v.relevant(v.diff(synced[0]), context, focus)
                oldest = v.oldest_pending(synced[0], context, focus) if pending and t_max is not None else None
                if force_next:
                    trigger, force_next = "correction", False
                elif len(pending) > s:
                    trigger = "count"
                elif oldest is not None and to_calls(clock_fn() - oldest) >= t_max:
                    trigger = "time"
                if trigger:
                    synced, refreshed = (v.version, repo.version), True
                    net = v.relevant(v.diff(aw.v0 if aw else v0), context, focus)   # net change since the snapshot
                    net += [c for c in carry if c not in net]
                    updates = render_updates(task, net, v0, v.version) if net else ""
                    if aw:                                  # bounded notes; re-take the snapshot when they outgrow it
                        p0, updates = aw.notes(net, focus)
                        if aw.maybe_rebuild(updates, p0, role, focus):
                            repo_text, header = aw.view(role, focus), f"v{aw.v0}"
                            p0, updates = aw.notes(v.relevant(v.diff(aw.v0), context, focus), focus)
            elif mode == "interval" and hop > 1 and (hop - 1) % max(1, sync_every) == 0:
                trigger, synced, refreshed = "interval", (v.version, repo.version), True
                net = v.relevant(v.diff(v0), context, focus)
                updates = render_updates(task, net, v0, v.version) if net else ""
            elif mode == "commit" and repo.version > synced[1]:
                trigger, synced, refreshed = "commit", (v.version, repo.version), True
                net = v.diff(v0)                                    # everything, no relevance filtering
                updates = render_updates(task, net, v0, v.version) if net else ""
        unseen_relevant = len(v.relevant(v.diff(synced[0]), context, focus))
        unseen_events = repo.version - synced[1]
        history_fixes = 0
        if aw:                     # earlier stages: brought up to date with V, then this role's slice of the ledger
            history_fixes = aw.ledger.update(v0, focus, force=hop % reconcile_every == 0)
            log, earlier = aw.log(), aw.ledger.select(role, focus, len(repo_text))

        # Step 2: build the prompt and call the model.
        def build(updates):
            if aw:
                return _build_aware(task, header, repo_text, log, updates, earlier, role)
            return _build(task, header, repo_text, updates, role, mode, lookup, prev_role, prev_text)

        prompt = build(updates)
        truth_now = truth.snapshot()              # grade against what was true when the agent started

        use_tool = mode == "v" and lookup
        text, st = llm.chat(system, prompt, agent=role, tools=[LOOKUP_TOOL] if use_tool else None,
                            tool_fn=(lambda name, args: v.lookup(args.get("name", ""))) if use_tool else None)
        recomputed = (len(prompt) - _lcp(prompt, prev_prompt)) // 4   # what a prefix cache must recompute
        # Same as above, but split by prompt section (in characters)
        section_chars = Counter(recomputed_by_section(prompt, prev_prompt))
        # Step 3: in the checking modes, compare the answer with V and fix it or run it again if needed.
        divergent, corrected = [], False
        if mode in ("drift", "hybrid"):
            divergent = v.divergence(text, v0, task)
            if len(divergent) > drift_threshold:              # only now: re-run this stage with V's corrections
                synced, corrected, trigger = (v.version, repo.version), True, "drift"
                net = v.relevant(v.diff(v0), context + "\n" + text, focus)
                net += [c for c in divergent if c not in net]
                updates = render_updates(task, net, v0, v.version)
                retry = build(updates)
                recomputed += (len(retry) - _lcp(retry, prompt)) // 4
                section_chars.update(recomputed_by_section(retry, prompt))   # the retry adds its own cost
                text, st2 = llm.chat(system, retry, agent=role)
                st = _add_stats(st, st2)
                prompt = retry
        code_fixes = deferred = 0
        if mode in LEAN:
            divergent = v.divergence(text, v0, task)
            fixable = [c for c in divergent if c.kind in ("rename", "pr") and len(c.names) == 2]
            text = _fix_names(text, fixable)
            code_fixes = len(fixable)
            rest = [c for c in divergent if c not in fixable]
            # lean: re-run only the lead (its output becomes the PR); lean2/aware: re-run any stage that diverges
            if rest and (mode in RERUN_ANY or hop == len(pipeline)):
                corrected, trigger = True, "drift"
                net = v.relevant(v.diff(aw.v0 if aw else v0), context + "\n" + text, focus)
                net += [c for c in carry + rest if c not in net]
                updates = aw.notes(net, focus)[1] if aw else render_updates(task, net, v0, v.version)
                retry = build(updates)
                recomputed += (len(retry) - _lcp(retry, prompt)) // 4
                section_chars.update(recomputed_by_section(retry, prompt))   # the retry adds its own cost
                text, st2 = llm.chat(system, retry, agent=role)
                st = _add_stats(st, st2)
                text = _fix_names(text, [c for c in v.divergence(text, v0, task) if c.kind in ("rename", "pr")])
                prompt = retry
            elif rest:                                       # tell the next subagent instead of re-running
                carry += [c for c in rest if c not in carry]
                force_next, deferred = True, len(rest)
            divergent = rest
        extra = {}
        if aw:                     # fill: the accepted answer joins the ledger; its LLM checks count as this stage's
            aw.ledger.ingest(hop, role, text, focus, context_texts=(repo_text, task))
            ls = aw.ledger.take_llm_stats()
            st = _add_stats(st, {"prompt_tokens": ls["prompt_tokens"], "completion_tokens": ls["completion_tokens"]})
            extra = {**aw.stats(), "history_fixes": history_fixes, "ledger_llm_calls": ls["calls"]}
        # Step 4: save the scores and costs for this agent, then pass its answer to the next one.
        if clock:
            clock.update(st["seconds"])
        calls_per_role[role] = calls_per_role.get(role, 0) + 1
        rows.append({
            "hop": hop, "role": role, "role_call": calls_per_role[role],
            **evaluate(text, truth_now),
            "unseen_relevant": unseen_relevant, "unseen_events": unseen_events,
            "refreshed": refreshed or corrected, "trigger": trigger, "update_tokens": len(updates) // 4,
            "divergence": len(divergent), "extra_calls": int(corrected), "restarts": restarts,
            "code_fixes": code_fixes, "deferred": deferred, 
            "handoff_tokens": (len(earlier) if aw else len(prev_text)) // 4,
            "repo_version": repo.version, "v_version": v.version,
            "prompt_tokens": st["prompt_tokens"], "completion_tokens": st["completion_tokens"],
            "recomputed_tokens": recomputed, "cached_tokens": st.get("cached_tokens"), "role_class": role_class(role),
            "recomputed_by_section": {name: chars // 4 for name, chars in section_chars.items() if chars},
            "tool_calls": st["tool_calls"], "seconds": round(st["seconds"], 2), "text": text, **extra,
        })
        if observer:
            observer("stage", {**rows[-1], "updates": updates if refreshed or corrected else "",
                               "divergent": [c.text for c in divergent], "of": len(pipeline)})
        # focus grows with the files the agents actually write
        for path in parse_files(text, repo.files()):
            if path not in focus:
                focus.append(path)
        context += "\n" + text
        prev_role, prev_text, prev_prompt = role, text, prompt
    if observer:
        observer("end", {"rows": rows, "final": text})
    return rows, text


def _add_stats(a, b):
    out = {k: a.get(k, 0) + b.get(k, 0) for k in ("prompt_tokens", "completion_tokens", "tool_calls", "seconds")}
    cached = [x.get("cached_tokens") for x in (a, b) if x.get("cached_tokens") is not None]
    out["cached_tokens"] = sum(cached) if cached else None
    return out
