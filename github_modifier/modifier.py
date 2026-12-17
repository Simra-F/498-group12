"""The people changing the repository while the MAS works.

The scenario decides when and what kind of change happens; the LLM (optional) picks the specifics: which symbol,
the new name, the cosmetic values, the commit message. Invalid or missing LLM output falls back to a rule.
Everything repository-specific comes from the task file. With `verify`, a commit only lands if the repository's
tests still pass. Truth is the exact record of what was done; scoring grades the MAS against it."""
from __future__ import annotations
import html
import json
import random
import re
import threading

from ctxdrift.repository.symbols import identifiers, rename, renameable, valid_new_name
from ctxdrift.repository.taskspec import add_rule

SYNONYMS = {"load": "fetch", "fetch": "read", "read": "get", "get": "load", "save": "persist", "persist": "store",
            "store": "write", "write": "save", "add": "create", "create": "insert", "insert": "add",
            "toggle": "flip", "flip": "switch", "switch": "toggle", "render": "draw", "draw": "paint",
            "paint": "render", "handle": "on", "on": "handle", "mount": "build", "build": "setup", "setup": "mount"}
PROMPT = """You are a developer working on the {repo} repository ({language}), pushing a change straight to main.
Change type: {op}
Current public symbols: {symbols}
You are: {author}
Reply with ONLY a JSON object:
- for "rename": {{"symbol": "<one of the symbols above>", "new_name": "<new identifier in the same naming style>", "message": "<commit message>"}}
- for "cosmetic": {{{cosmetic}, "message": "<commit message>"}}"""


class Truth:
    """Current name of every tracked symbol, names that are no longer (or never were) on main, open requirements."""

    def __init__(self, symbols, base_facts):
        self.current = {s: s for s in symbols}
        self.history = set(symbols)
        self.proposed = set()
        self.requirements = {}
        self.base_facts = list(base_facts)
        self.extra_facts = []
        self.lock = threading.RLock()

    def add_symbol(self, name, fact=None):
        with self.lock:
            self.current[name] = name
            self.history.add(name)
            if fact:
                self.extra_facts.append(fact)

    def rename(self, old, new):
        with self.lock:
            for sid, name in self.current.items():
                if name == old:
                    self.current[sid] = new
            self.history.add(new)
            self.proposed.discard(new)

    def snapshot(self) -> dict:
        with self.lock:
            names = set(self.current.values())
            facts = {f.name: f for f in self.base_facts + self.extra_facts}
            for req in self.requirements.values():
                facts[req.fact.name] = req.fact
            return {"current": names, "stale": (self.history | self.proposed) - names,
                    "facts": [f.resolve(self.current) for f in facts.values()]}


class Modifier:
    def __init__(self, repo, truth, level, task, llm=None, seed=0, clock=None, verify=None, tag="modifier"):
        self.repo, self.truth, self.level, self.task, self.llm = repo, truth, level, task, llm
        self.tag = tag
        self.reqs, self.helpers, self.contributors = list(task.requirements), list(task.helpers), list(task.contributors)
        self.verify = verify
        self.author = self.contributors[0]
        self.rng = random.Random(seed)
        self.clock = clock
        self.log: list[dict] = []
        self.renames: list[tuple] = []
        self.open_prs: dict = {}
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        """Act at exponential intervals (mean = one MAS stage / rate), in parallel with the MAS."""
        if self.level.rate > 0:
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join()

    def _loop(self):
        while not self._stop.wait(self.rng.expovariate(self.level.rate / self.clock.hop_seconds)):
            self.act()

    def step(self):
        """Lockstep: act Poisson(rate) times, before each MAS stage."""
        k, t = 0, self.rng.expovariate(1.0) if self.level.rate > 0 else 2.0
        while self.level.rate > 0 and t < self.level.rate:
            k += 1
            t += self.rng.expovariate(1.0)
        for _ in range(k):
            self.act()

    def act(self):
        if len(self.log) >= self.level.max_events:
            return None
        ops = {op: w for op, w in self.level.weights.items() if self._feasible(op)}
        if not ops:
            return None
        op = self.rng.choices(list(ops), weights=list(ops.values()))[0]
        self.author = self.rng.choice(self.contributors)
        with self.truth.lock:
            try:
                rec = getattr(self, "_" + op)()
            except Exception as e:
                rec = {"op": op, "error": str(e)[:200]}
        rec.update(op=op, author=self.author, repo_version=self.repo.version, actor=self.tag)
        self.log.append(rec)
        print(f"[{self.tag}] {rec.get('summary', rec)}")
        return rec

    def _feasible(self, op):
        return {"issue": len(self.truth.requirements) < len(self.reqs),
                "close_issue": bool(self.truth.requirements),
                "revert": bool(self._revertable()),
                "pr_merge": bool(self.open_prs), "pr_reject": bool(self.open_prs),
                "add_helper": bool(self._missing_helpers()),
                "behavior": bool(self._open_behaviors())}.get(op, True)

    def _ask(self, op, symbols):
        if not self.llm or self.llm.backend == "mock":
            return {}
        try:
            cosmetic = ", ".join(f'"{c.name}": "<new {c.name}>"' for c in self.task.cosmetic) or '"note": "<text>"'
            prompt = PROMPT.format(repo=self.task.display_name, language=self.task.language, op=op,
                                   symbols=", ".join(symbols), author=self.author, cosmetic=cosmetic)
            text, _ = self.llm.chat("You output only JSON.", prompt, agent="modifier")
            return json.loads(text[text.index("{"): text.rindex("}") + 1])
        except Exception:
            return {}

    def _pick_rename(self):
        files = self.repo.files()
        symbols = sorted(renameable(files) & set(self.truth.current.values()))
        taken = self.truth.history | self.truth.proposed | identifiers(files)
        p = self._ask("rename", symbols)
        old, new = p.get("symbol"), p.get("new_name")
        if old not in symbols or not valid_new_name(new, taken):
            old = self.rng.choice(symbols)
            new, source = self._fallback_name(old, taken), "rule"
        else:
            source = "llm"
        msg = p.get("message") if source == "llm" and isinstance(p.get("message"), str) else f"refactor: rename {old} to {new}"
        return files, old, new, msg[:100], source

    def _fallback_name(self, old, taken):
        m = re.match(r"([a-z]+)(.*)", old)
        if m and m.group(1) in SYNONYMS:
            cand = SYNONYMS[m.group(1)] + m.group(2)
        elif old.isupper():
            cand = self.rng.choice(["APP_", "TASKBOX_", "UI_"]) + old
        elif "_" in old:
            cand = "new_" + old
        else:
            cand = "new" + old[0].upper() + old[1:]
        while cand in taken:
            cand += "2"
        return cand

    def _commit(self, message, changes, files):
        """Commit, also updating the task's status line so each change is visible on GitHub."""
        st = self.task.status
        if st and (st["file"] in changes or st["file"] in files):
            text = changes.get(st["file"], files[st["file"]])
            line = f"{message} (by {self.author})".replace("\n", " ")
            line = html.escape(line) if st["file"].endswith(".html") else line
            changes[st["file"]] = re.sub(st["pattern"], lambda m: m.group(1) + line + m.group(2), text, count=1, flags=re.S)
        self.repo.commit(message, changes, author=self.author)

    def _passes(self, files, changes) -> bool:
        """Tests pass on main + changes (True when no test runner is available)."""
        if not self.verify:
            return True
        merged = {**files, **changes}
        return self.verify({p: t for p, t in merged.items() if t is not None}) is not False

    def _rename(self):
        files, old, new, msg, source = self._pick_rename()
        changes = rename(files, old, new)
        if not self._passes(files, changes):
            return {"old": old, "new": new, "skipped": True, "summary": f"skipped {msg} (tests failed)"}
        self._commit(msg, changes, files)
        self.truth.rename(old, new)
        self.renames.append((old, new))
        return {"old": old, "new": new, "source": source, "summary": f"commit  {msg}"}

    def _cosmetic(self):
        """A harmless edit from the task file (title, tagline, colour): no fact changes."""
        files = self.repo.files()
        p = self._ask("cosmetic", [])
        values, changes = {}, {}
        for c in self.task.cosmetic:
            v = p.get(c.name)
            ok = isinstance(v, str) and v.strip() and (not c.validate or re.fullmatch(c.validate, v))
            values[c.name] = (v.strip()[:60] if ok else self.rng.choice(c.choices))
            for path, pattern in c.edits:
                if path not in files:
                    continue
                text = changes.get(path, files[path])
                value = html.escape(values[c.name]) if path.endswith(".html") else values[c.name]
                changes[path] = re.sub(pattern, lambda m: m.group(1) + value + m.group(2), text, count=0, flags=re.S)
        if not changes:
            return {"skipped": True, "summary": "skipped cosmetic change (nothing configured)"}
        shown = {k: (html.escape(v) if self.task.status and self.task.status["file"].endswith(".html") else v) for k, v in values.items()}
        default = self.task.cosmetic_message.format(names=", ".join(values), **shown)
        msg = p.get("message") if isinstance(p.get("message"), str) else default
        self._commit(msg[:100], changes, files)
        return {**values, "source": "llm" if p else "rule", "summary": f"commit  {msg[:100]}"}

    def _issue(self):
        open_titles = {r.title for r in self.truth.requirements.values()}
        req = self.rng.choice([r for r in self.reqs if r.title not in open_titles])
        n = self.repo.open_issue(req.title, req.body, author=self.author)
        self.truth.requirements[n] = req
        return {"number": n, "summary": f"issue   #{n} opened: {req.title}"}

    def _close_issue(self):
        n = self.rng.choice(sorted(self.truth.requirements))
        self.repo.close_issue(n)
        req = self.truth.requirements.pop(n)
        return {"number": n, "summary": f"issue   #{n} closed (withdrawn): {req.title}"}

    def _revertable(self):
        names = set(self.truth.current.values())
        return [(o, n) for o, n in self.renames if n in names and o not in names]

    def _revert(self):
        old, new = self._revertable()[-1]
        files = self.repo.files()
        msg = f"revert: rename {old} to {new}"
        changes = rename(files, new, old)
        if not self._passes(files, changes):
            return {"old": new, "new": old, "skipped": True, "summary": f"skipped {msg} (tests failed)"}
        self._commit(msg, changes, files)
        self.truth.rename(new, old)
        self.renames.remove((old, new))
        return {"old": new, "new": old, "summary": f"commit  {msg}"}

    def _pr_open(self):
        files, old, new, msg, source = self._pick_rename()
        n = self.repo.open_pr(msg, f"Proposal: rename `{old}` to `{new}`.", rename(files, old, new), author=self.author)
        self.open_prs[n] = (old, new)
        self.truth.proposed.add(new)
        return {"number": n, "old": old, "new": new, "source": source, "summary": f"PR      #{n} opened: {msg}"}

    def _pr_merge(self):
        n = self.rng.choice(sorted(self.open_prs))
        old, new = self.open_prs.pop(n)
        if old in self.truth.current.values() and self.repo.merge_pr(n):
            self.truth.rename(old, new)
            self.renames.append((old, new))
            return {"number": n, "merged": True, "summary": f"PR      #{n} merged: {old} -> {new}"}
        self.repo.close_pr(n)
        return {"number": n, "merged": False, "summary": f"PR      #{n} conflicted, closed"}

    def _pr_reject(self):
        n = self.rng.choice(sorted(self.open_prs))
        self.open_prs.pop(n)
        self.repo.close_pr(n)
        return {"number": n, "summary": f"PR      #{n} rejected"}

    def _open_behaviors(self):
        files = self.repo.files()
        return [b for b in self.task.behaviors if b.file in files and re.search(b.pattern, files[b.file])]

    def _behavior(self):
        """Change what a function does, keeping its name and signature."""
        b = self.rng.choice(self._open_behaviors())
        files = self.repo.files()
        changes = {b.file: re.sub(b.pattern, lambda m: b.replacement, files[b.file], count=1)}
        if not self._passes(files, changes):
            return {"symbol": b.symbol, "skipped": True, "summary": f"skipped {b.description} (tests failed)"}
        self._commit(b.description, changes, files)
        return {"symbol": b.symbol, "summary": f"commit  {b.description}"}

    def _missing_helpers(self):
        files = self.repo.files()
        return [h for h in self.helpers if h.path not in files]

    def _add_helper(self):
        """Add a shared helper module, possibly with a rule that new code must use it."""
        h = self.rng.choice(self._missing_helpers())
        files = self.repo.files()
        changes = dict(h.files)
        if h.register and h.register["file"] in files:
            reg = h.register
            changes[reg["file"]] = files[reg["file"]].replace(reg["before"], reg["text"] + reg["before"], 1)
        rules = self.task.rules_file
        if h.rule and rules in files:
            changes[rules] = add_rule(files[rules], h.rule)
        msg = f"feat: add {h.symbol}() helper in {h.path}"
        if not self._passes(files, changes):
            return {"path": h.path, "skipped": True, "summary": f"skipped {msg} (tests failed)"}
        self._commit(msg, changes, files)
        self.truth.add_symbol(h.symbol, h.fact)
        return {"path": h.path, "summary": f"commit  {msg}"}


class Crowd:
    """Several people changing the repository at once, each an independent Modifier with its own seed and event
    budget. They share the repository and the Truth (its lock makes each write atomic). A crowd of one is exactly
    the single Modifier."""

    def __init__(self, n, repo, truth, level, task, llm=None, seed=0, clock=None, verify=None):
        self.people = [Modifier(repo, truth, level, task, llm, seed=seed if i == 0 else seed + 7919 * i,
                                clock=clock, verify=verify, tag="modifier" if n == 1 else f"person {i + 1}")
                       for i in range(max(1, n))]

    def start(self):
        for p in self.people:
            p.start()

    def stop(self):
        for p in self.people:
            p.stop()

    def step(self):
        for p in self.people:
            p.step()

    @property
    def log(self) -> list:
        return sorted((r for p in self.people for r in p.log), key=lambda r: r.get("repo_version", 0))


class HopClock:
    """Running average of one MAS stage's duration; scales the modifiers' waiting times."""

    def __init__(self, hop_seconds=20.0):
        self.hop_seconds = hop_seconds
        self._n = 0

    def update(self, seconds):
        self._n += 1
        seconds = max(seconds, 0.01)
        self.hop_seconds = seconds if self._n == 1 else 0.7 * self.hop_seconds + 0.3 * seconds
