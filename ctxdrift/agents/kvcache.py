"""KV-cache measurements: our estimate of what a prefix cache must recompute, and vLLM's own counters.

A prefix cache reuses only the part of a new prompt that is identical, character for character, to the start of the
previous one; everything after the first difference is recomputed. vLLM's /metrics page reports time to first
token and prefix-cache hits; these helpers clear the cache before each chain and record what changed during it.
"""
from __future__ import annotations
import os
import re
import subprocess

import requests

HEADING = re.compile(r"^### (TASK|REPOSITORY UPDATES|REPOSITORY|YOUR ROLE|PREVIOUS STAGE)", re.M)
WANTED = ("time_to_first_token_seconds", "request_prefill_time_seconds", "prefix_cache_queries", "prefix_cache_hits",
          "num_preemptions")
_warned = set()


def recomputed_by_section(prompt: str, previous: str) -> dict:
    """Characters of each prompt section that come after the first difference with the previous prompt."""
    reused = 0
    for a, b in zip(prompt, previous):
        if a != b:
            break
        reused += 1
    heads = list(HEADING.finditer(prompt))
    out = {}
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(prompt)
        out[h.group(1)] = max(0, end - max(h.start(), reused))
    return out


def _root(llm):
    return llm.base_url.removesuffix("/v1")


def _warn_once(key, message):
    if key not in _warned:
        _warned.add(key)
        print(f"[kv] warning: {message}")


def reset_cache(llm):
    """Empty vLLM's prefix cache so a chain cannot reuse the previous chain's work (needs VLLM_SERVER_DEV_MODE=1)."""
    if llm.backend != "vllm":
        return
    try:
        ok = requests.post(f"{_root(llm)}/reset_prefix_cache", timeout=30).ok
    except requests.RequestException:
        ok = False
    if not ok:
        _warn_once("reset", "could not clear the vLLM prefix cache (start vLLM with VLLM_SERVER_DEV_MODE=1).")


def read_metrics(llm) -> dict:
    """Running totals from vLLM's /metrics page, summed over labels."""
    if llm.backend != "vllm":
        return {}
    try:
        text = requests.get(f"{_root(llm)}/metrics", timeout=30).text
    except requests.RequestException:
        _warn_once("metrics", "could not read vLLM's /metrics page.")
        return {}
    values = {}
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        name_part, _, value = line.rpartition(" ")
        name = name_part.split("{")[0]
        if not name.endswith(("_sum", "_count", "_total")) or not any(w in name for w in WANTED):
            continue
        try:
            values[name] = values.get(name, 0.0) + float(value)
        except ValueError:
            pass
    return values


def metrics_change(before, after) -> dict:
    return {name: round(value - before.get(name, 0.0), 4) for name, value in after.items()}


def summary(changes) -> tuple:
    """(mean time to first token in seconds, server cache hit rate); None where nothing was recorded."""
    total = {}
    for change in changes:
        for name, value in change.items():
            total[name] = total.get(name, 0.0) + value
    find = lambda part: sum(value for name, value in total.items() if part in name)
    count, queries = find("time_to_first_token_seconds_count"), find("prefix_cache_queries")
    ttft = find("time_to_first_token_seconds_sum") / count if count else None
    hit_rate = find("prefix_cache_hits") / queries if queries else None
    return ttft, hit_rate


def server_info(llm) -> dict:
    """vLLM version, served models and GPUs, saved with the results."""
    if llm.backend != "vllm":
        return {}
    info = {"start_command": os.getenv("VLLM_START_COMMAND", "not given (set $VLLM_START_COMMAND)")}
    try:
        info["vllm_version"] = requests.get(f"{_root(llm)}/version", timeout=30).json().get("version")
        models = requests.get(f"{llm.base_url}/models", timeout=30).json().get("data", [])
        info["models"] = [{"id": m.get("id"), "max_model_len": m.get("max_model_len")} for m in models]
    except (requests.RequestException, ValueError):
        _warn_once("info", "could not read the vLLM version or model list.")
    try:
        gpu = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"],
                             capture_output=True, text=True, timeout=30)
        info["gpus"] = gpu.stdout.strip().splitlines()
    except (OSError, subprocess.SubprocessError):
        pass
    return info
