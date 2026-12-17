"""The manual engine: our own orchestrator runs the roles in order (planner -> researcher -> (coder -> reviewer) x
rounds -> lead) and builds each agent's prompt, with V's work around every agent done by sync.handoff.Sync.

Prompt layout (what rarely changes comes first, so vLLM's prefix cache can reuse it):
  none/full/lean2/baselines:  TASK | REPOSITORY | REPOSITORY UPDATES | YOUR ROLE | PREVIOUS STAGE
  aware:                      TASK | REPOSITORY | CHANGE LOG | REPOSITORY UPDATES | EARLIER STAGES | YOUR ROLE
"""
from __future__ import annotations
from collections import Counter

from ctxdrift.agents.kvcache import recomputed_by_section
from ctxdrift.sync.ledger import AWARE_TAIL
from ctxdrift.agents.roles import default_roles, instruction
from ctxdrift.sync.handoff import Sync, common_prefix

SYSTEM = "You are a member of a multi-agent software team. Be concise. Use names exactly as they exist in the repository now."
FACTS_TAIL = " End with a 'FACTS:' list of the exact function/variable names, files and requirements the next stage must rely on."


def build_prompt(sync: Sync, role: str) -> str:
    head = f"### TASK\n{sync.task}\n\n### REPOSITORY (snapshot at {sync.header})\n{sync.repo_text}\n\n"
    if sync.aw:
        return f"{head}{sync.log}{sync.updates}{sync.earlier}### YOUR ROLE\n{instruction(role)}{AWARE_TAIL}\n"
    prompt = f"{head}{sync.updates}### YOUR ROLE\n{instruction(role)}{FACTS_TAIL}\n\n"
    return prompt + (f"### PREVIOUS STAGE ({sync.prev_role})\n{sync.prev_text}\n" if sync.prev_role else "")


def run_chain(llm, repo, task, truth, keywords=(), focus=(), mode="none", s=0, rounds=2, roles=None, system=SYSTEM,
              **sync_options):
    """Run every agent in order. Returns (rows, final_text): one row per agent with its scores and costs."""
    pipeline = list(roles) if roles else default_roles(rounds)
    sync = Sync(llm, repo, task, truth, pipeline, keywords, focus, mode, s, **sync_options)
    prev_prompt, text = "", ""
    while sync.hop < len(pipeline):
        role = sync.begin()
        prompt = build_prompt(sync, role)
        text, st = llm.chat(system, prompt, agent=role)
        recomputed = (len(prompt) - common_prefix(prompt, prev_prompt)) // 4
        sections = Counter(recomputed_by_section(prompt, prev_prompt))
        text, rerun = sync.check(text)
        if rerun:
            retry = build_prompt(sync, role)
            recomputed += (len(retry) - common_prefix(retry, prompt)) // 4
            sections.update(recomputed_by_section(retry, prompt))
            text, st2 = llm.chat(system, retry, agent=role)
            st = _add(st, st2)
            text = sync.recheck(text)
            prompt = retry
        sync.end(text, {**st, "recomputed": recomputed},
                 handoff_tokens=(len(sync.earlier) if sync.aw else len(sync.prev_text)) // 4,
                 recomputed_by_section={name: chars // 4 for name, chars in sections.items() if chars})
        prev_prompt = prompt
    return sync.rows, text


def _add(a, b):
    out = {k: a.get(k, 0) + b.get(k, 0) for k in ("prompt_tokens", "completion_tokens", "seconds")}
    cached = [x.get("cached_tokens") for x in (a, b) if x.get("cached_tokens") is not None]
    out["cached_tokens"] = sum(cached) if cached else None
    return out
