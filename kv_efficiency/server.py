import os
import subprocess

import requests

"""
Talks to the vLLM server around each chain of agents.
  reset_cache    : empties vLLM's prefix cache, so one chain can't reuse the last chain's work
  read_metrics   : reads the server's /metrics page (time to first token, prefix-cache hits)
  metrics_change : the difference between two readings, i.e. what the server did during one chain
  summary        : mean time to first token and server cache hit rate over several chains
  server_info    : vLLM version, model, GPU and start command, saved with the results
For any backend other than vllm these functions do nothing.
"""

# Parts of metric names we keep. Names differ a little between vLLM versions, so we match by part of the name.
WANTED = ("time_to_first_token_seconds", "request_prefill_time_seconds", "prefix_cache_queries", "prefix_cache_hits",
          "num_preemptions")   # preemptions: vLLM ran out of cache memory and paused a request

_warned = set()


def _root(llm):
    # Chat requests go to http://host:port/v1, but these pages are at http://host:port/
    return llm.base_url.removesuffix("/v1")


def _warn_once(key, message):
    if key not in _warned:
        _warned.add(key)
        print(f"[kv] warning: {message}")


def reset_cache(llm):
    # Only works if vLLM was started with VLLM_SERVER_DEV_MODE=1
    if llm.backend != "vllm":
        return
    try:
        ok = requests.post(f"{_root(llm)}/reset_prefix_cache", timeout=30).ok
    except requests.RequestException:
        ok = False
    if not ok:
        _warn_once("reset", "could not clear the vLLM prefix cache (start vLLM with VLLM_SERVER_DEV_MODE=1). "
                            "Chains may reuse each other's cache.")


def read_metrics(llm):
    # Returns {metric name: value}, added up over all labels. Empty if not vLLM or the page can't be read.
    if llm.backend != "vllm":
        return {}
    try:
        text = requests.get(f"{_root(llm)}/metrics", timeout=30).text
    except requests.RequestException:
        _warn_once("metrics", "could not read vLLM's /metrics page, so there are no time-to-first-token numbers.")
        return {}
    values = {}
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        name_part, _, value = line.rpartition(" ")
        name = name_part.split("{")[0]
        # Keep only running totals (_sum, _count, _total), not histogram buckets
        if not name.endswith(("_sum", "_count", "_total")) or not any(w in name for w in WANTED):
            continue
        try:
            values[name] = values.get(name, 0.0) + float(value)
        except ValueError:
            pass
    return values


def metrics_change(before, after):
    return {name: round(value - before.get(name, 0.0), 4) for name, value in after.items()}


def summary(changes):
    # Returns (mean time to first token in seconds, server cache hit rate). None where nothing was recorded.
    total = {}
    for change in changes:
        for name, value in change.items():
            total[name] = total.get(name, 0.0) + value

    def find(part):
        return sum(value for name, value in total.items() if part in name)

    count = find("time_to_first_token_seconds_count")
    queries = find("prefix_cache_queries")
    ttft = find("time_to_first_token_seconds_sum") / count if count else None
    hit_rate = find("prefix_cache_hits") / queries if queries else None
    return ttft, hit_rate


def server_info(llm):
    # What someone needs to repeat the run. Parts we can't read are left out.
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
        pass   # no nvidia-smi on this machine
    return info
