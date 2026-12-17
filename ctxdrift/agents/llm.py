"""Model client: a vLLM server (OpenAI-compatible protocol, open-weight models) or an offline mock for tests."""
from __future__ import annotations
import os
import re
import threading
import time

import requests

THINK = re.compile(r"<think>.*?</think>\s*", re.S)
BACKENDS = ("vllm", "mock")
DEFAULT_URL = "http://localhost:8000/v1"


class LLM:
    def __init__(self, model=None, backend=None, base_url=None, max_tokens=1500, temperature=0.2):
        self.backend = backend or os.getenv("LLM_BACKEND", "vllm")
        if self.backend not in BACKENDS:
            raise SystemExit(f"Unknown backend {self.backend!r}; choose from {', '.join(BACKENDS)}")
        self.model = model or os.getenv("MODEL") or ""
        if not self.model and self.backend == "vllm":
            raise SystemExit("Choose a model, e.g. --mas-model Qwen/Qwen2.5-7B-Instruct (or set $MODEL).")
        self.base_url = (base_url or os.getenv("LLM_BASE_URL") or DEFAULT_URL).rstrip("/")
        self.max_tokens, self.temperature = max_tokens, temperature
        self.mock_latency = float(os.getenv("MOCK_LATENCY", "0.02"))
        self.usage: dict = {}
        self._lock = threading.Lock()

    def chat(self, system, user, agent="agent"):
        """Returns (text, stats) for one system + user prompt."""
        t0 = time.time()
        msg, p, c, cached = self.call([{"role": "system", "content": system}, {"role": "user", "content": user}])
        text = THINK.sub("", msg.get("content") or "").strip()
        stats = {"prompt_tokens": p, "completion_tokens": c, "cached_tokens": cached, "seconds": time.time() - t0}
        with self._lock:
            u = self.usage.setdefault(agent, {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0})
            u["calls"] += 1
            u["prompt_tokens"] += p
            u["completion_tokens"] += c
            u["cached_tokens"] += cached or 0
        return text, stats

    def settings(self) -> dict:
        return {"backend": self.backend, "model": self.model, "base_url": self.base_url,
                "max_tokens": self.max_tokens, "temperature": self.temperature}

    def call(self, messages):
        """(message, prompt tokens, completion tokens, cached prompt tokens or None)."""
        if self.backend == "mock":
            time.sleep(self.mock_latency)
            user = "\n".join(m["content"] for m in messages if m.get("role") == "user")
            text = mock_reply(user)
            return {"role": "assistant", "content": text}, len(user) // 4, len(text) // 4, None
        body = {"model": self.model, "messages": messages, "max_tokens": self.max_tokens,
                "temperature": self.temperature}
        r = requests.post(f"{self.base_url}/chat/completions", json=body, timeout=900)
        r.raise_for_status()
        j = r.json()
        u = j.get("usage") or {}
        return j["choices"][0]["message"], u.get("prompt_tokens", 0), u.get("completion_tokens", 0), cached_tokens(j)


def cached_tokens(j: dict):
    """Prompt tokens vLLM served from its prefix cache (needs --enable-prompt-tokens-details); None if not reported."""
    details = (j.get("usage") or {}).get("prompt_tokens_details") or {}
    return int(details["cached_tokens"]) if details.get("cached_tokens") is not None else None


def _section(text, name):
    m = re.search(rf"^### {name}[^\n]*\n(.*?)(?=^### |\Z)", text, re.S | re.M)
    return m.group(1) if m else ""


def mock_reply(user: str) -> str:
    """An obedient offline agent: restates the task and echoes the repository with any delivered renames applied."""
    repo, updates = _section(user, "REPOSITORY"), _section(user, "REPOSITORY UPDATES")
    for old, new in re.findall(r"`(\w+)` was renamed to `(\w+)`", updates):
        repo = re.sub(rf"\b{old}\b", new, repo)
    return f"TASK: {_section(user, 'TASK').strip()}\n{repo[:3500]}\n{updates}\nFACTS: as above"
