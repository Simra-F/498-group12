"""The ledger: what the earlier stages said, kept consistent with the repository (mode `aware`, every engine).

ctxdrift's core idea: V reads the repository and keeps an up-to-date record of it; each role gets either V's brief
or the relevant files; when something changes, what the NEXT agent receives is brought up to date. `aware` applies
that to the agents' own outputs too: every agent sees what the earlier stages did, and every earlier answer is
checked against V before it is handed on. To keep this short without losing core information, answers are split
into items that are sorted into priority buckets by code (no LLM), and only the lowest buckets are shortened.

Items (one per labelled line, code piece or prose sentence/bullet) record what they refer to (names, files,
issues, rules, task requirements), the part of the code they are about (component) and their bucket + reason:

  outdated  refers to something V says is removed / withdrawn / rejected   -> a one-line marker, never deleted
  done      refers to an issue that was closed as completed                -> kept with a [DONE] marker
  P0        labelled DECISIONS / FACTS / OPEN QUESTIONS / NAMES / FILES line, or refers to an open issue, a rule,
            a task requirement or a name of the feature's code               -> never shortened
  P1        latest code of a feature file, rationale linked to a component, or "linked" to the core
  P2        other referenced content, and unsure content (kept while there is room, else its first sentence)
  P3        proven repetition (snapshot / brief / task text, or a newer identical item) -> dropped
  superseded / duplicate   an older copy of code or of an item a later stage repeated -> signature / pointer only

Unsure items (no clear bucket) go through a cheapest-first sorting step: borrow references from their heading,
paragraph or neighbouring code block; compare their distinctive words with the core; use their position (plan
sections); keep a short form; and only as a last resort one LLM call per handoff that LABELS them (the text is
never rewritten), when more than RULES["llm_unsure_tokens"] of unsure text would otherwise be cut.

Behaviour changes (a symbol keeps its name but its definition changes): signature changes are marked by code;
body-only changes are judged by one small LLM call per changed symbol, only when `behavior_check` is on.

When: an answer is added (fill) after it passed V's output check; at every handoff the items that refer to something
that changed are re-resolved (update), then each role gets its slice (select). Every rule lives in RULES.
"""
from __future__ import annotations
import hashlib
import re
from dataclasses import dataclass, field

from .roles import role_class
from .symbols import extract, language, mentions

RULES = {
    "recent": 2,                    # the most recent earlier answers passed in full
    "budget_floor": 4000,           # earlier-stages budget (chars) is max(floor, size of the role's repo view)
    "p0_cap": 2.0,                  # P0 may use up to this multiple of the budget before the oldest is shortened
    "short_chars": 220,             # the short form of an item (first sentence, at most this long)
    "link_overlap": 0.3,            # share of an item's distinctive words that must appear in the core -> P1 linked
    "llm_unsure_tokens": 300,       # last-resort labelling call only above this much unsure text that would be cut
    "behavior_calls": 3,            # at most this many behaviour checks per handoff
    "changelog_lines": 12,          # P0 note lines kept after the snapshot is re-taken
    "many_files": 30,               # above this many files, a component is a top-level folder instead of a file
    "requirement_cues": ("must", "should", "shall", "required", "requires", "need to", "needs to", "do not",
                         "don't", "never", "always", "only"),
    "rationale_cues": ("because", "so that", "to avoid", "instead of", "we chose", "in order to", "since ",
                       "otherwise", "trade-off", "tradeoff"),
    "plan_headings": ("plan", "steps", "approach", "requirements", "design", "tasks", "overview"),
    "labels": ("DECISIONS", "FILES CHANGED", "NAMES USED", "OPEN QUESTIONS", "FACTS"),
}
AWARE_TAIL = (" End with these short sections, one line per entry: DECISIONS: (what you decided and why), "
              "FILES CHANGED:, NAMES USED: (exact function/variable names), OPEN QUESTIONS:, and FACTS: (the exact "
              "names, files and requirements the next stage must rely on).")
STOP = set("""this that with from have will when then there which into only also each make sure need used using
your they them their what where while about above below after before should would could must shall these those
been being were does done just more most some such than very here other same both like into over under upon
function value return true false null file files code line lines stage answer agent next task""".split())
FENCE = re.compile(r"```[\w-]*\n(.*?)```", re.S)
LABEL_LINE = re.compile(r"^\s*[#>*_\s-]*(" + "|".join(RULES["labels"]) + r")\b\s*[*_]*\s*:?\s*[*_]*\s*(.*)$", re.I)
PATH = re.compile(r"[\w./-]+\.(?:js|mjs|ts|html|css|md|json|py|toml|java|hpp|hh|h|cpp|cc|cxx|c|sh|txt|cmake)\b")
IDENT = re.compile(r"[A-Za-z_$][\w$]*")
DEF_LINE = re.compile(r"^(?:export\s+)?(?:async\s+)?(?:def|class|function\s*\*?|const|let|var)\s+([A-Za-z_$][\w$]*)"
                      r"|^([A-Za-z_]\w*)\s*(?::[^=\n]+)?=(?!=)", re.M)
BULLET = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z`])")


def words(text: str) -> set:
    return set(re.findall(r"[a-z]{4,}", text.lower())) - STOP


def norm(text: str) -> str:
    return re.sub(r"\W+", " ", BULLET.sub("", text).lower()).strip()


def pieces(path: str, body: str) -> list:
    """A code block split into top-level definitions: [(name or None, text)]. JS/TS/Python only; other languages
    (indented members) stay one piece per file."""
    if language(path or "") not in ("javascript", "typescript", "python"):
        return [(None, body)]
    starts = [(m.start(), m.group(1) or m.group(2)) for m in DEF_LINE.finditer(body)]
    if not starts:
        return [(None, body)]
    out = [(None, body[:starts[0][0]])] if body[:starts[0][0]].strip() else []
    for i, (pos, name) in enumerate(starts):
        out.append((name, body[pos:starts[i + 1][0] if i + 1 < len(starts) else len(body)]))
    return out


def definitions(files: dict) -> dict:
    """{name: (path, definition text)} of the top-level definitions in the repository's source files."""
    out = {}
    for path, body in files.items():
        if body and extract({path: body}):
            for name, text in pieces(path, body):
                if name:
                    out[name] = (path, text)
    return out


def fingerprint(text: str) -> str:
    return hashlib.sha1(re.sub(r"\s+", " ", text).strip().encode()).hexdigest()[:12]


def short(text: str, limit: int) -> str:
    first = SENTENCE.split(text.strip(), 1)[0]
    return first if len(first) <= limit else first[:limit].rsplit(" ", 1)[0] + " [...]"


def _sub(text: str, old: str, new: str) -> str:
    return re.sub(rf"(?<![\w$]){re.escape(old)}(?![\w$])", new, text)


@dataclass
class Item:
    id: int
    stage: int
    role: str
    kind: str                       # label | code | prose
    text: str
    label: str = ""                 # labelled section name
    file: str = ""                  # code: its file; prose: the code block it sits next to
    func: str = ""                  # code: the top-level definition
    heading: str = ""               # prose: the heading / paragraph it belongs to (inherited references)
    order: int = 0
    names: set = field(default_factory=set)
    files: set = field(default_factory=set)
    issues: set = field(default_factory=set)
    rules: set = field(default_factory=set)
    comps: set = field(default_factory=set)
    bucket: str = "unsure"
    reason: str = ""
    status: str = "active"          # active | superseded | duplicate
    marker: str = ""                # [OUTDATED: ...] / [DONE: ...] / [CHANGED: ...]
    also: list = field(default_factory=list)


class Ledger:
    def __init__(self, v, repo, task, keywords=(), llm=None, behavior_check=False, label_fallback=True):
        self.v, self.repo, self.task, self.llm = v, repo, task, llm
        self.behavior_check, self.label_fallback = behavior_check, label_fallback
        files = repo.files()
        df = {}
        for body in files.values():
            for w in words(body or ""):
                df[w] = df.get(w, 0) + 1
        common = {w for w, n in df.items() if n > max(2, 0.4 * len(files))}   # words in most files say nothing
        self.common = common
        self.task_words = words(task) - common
        self.keywords = {k.lower() for k in keywords if k and k.lower() not in common}
        self.items, self.answers, self.next_id = [], {}, 0
        self.feature_names = set()
        self.ever_symbols = {k[7:] for k in v.facts if k.startswith("symbol:")}
        self.version = v.version
        self.fps = {n: fingerprint(t) for n, (_, t) in definitions(files).items()}
        self.sigs = {n: t.strip().splitlines()[0] for n, (_, t) in definitions(files).items() if t.strip()}
        self.llm_stats = {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0}
        self.stats = {}
        self.many = len(files) > RULES["many_files"]

    # --- what an item refers to ---------------------------------------------------------------------------------
    def _known_names(self) -> set:
        facts = self.v.facts
        names = {k[7:] for k in facts if k.startswith("symbol:")} | self.ever_symbols | self.feature_names
        names |= set(self.v.renamed) | set(self.v.renamed.values())
        for k, val in facts.items():
            if k.startswith("pr:"):
                names |= set(val[3]) | set(val[4])
        return names

    def _resolve(self, it: Item, known: set):
        text = it.text + (" " + it.heading if it.kind == "prose" else "")
        it.names = set(IDENT.findall(text)) & known
        it.files = set(PATH.findall(text)) | ({it.file} if it.file else set())
        it.issues = {int(n) for n in re.findall(r"#(\d+)", text)}
        w = words(text)
        for k, val in self.v.facts.items():
            if k.startswith("issue:"):
                d = words(val[0]) - self.task_words - self.common
                if d and len(d & w) >= min(2, len(d)):
                    it.issues.add(int(k[6:]))
            elif k.startswith("rule:"):
                d = words(k[5:]) - self.task_words - self.common
                if d and len(d & w) >= min(2, len(d)):
                    it.rules.add(k[5:])
        sym = {k[7:]: p for k, p in self.v.facts.items() if k.startswith("symbol:")}
        paths = it.files | {sym[n] for n in it.names if n in sym}
        it.comps = {p.split("/")[0] if self.many and "/" in p else p for p in paths} or {"general"}

    # --- fill: split an accepted answer into items ----------------------------------------------------------------
    def ingest(self, stage: int, role: str, text: str, focus=(), context_texts=()):
        from .pipeline import parse_files
        self.answers[stage] = (role, text)
        labelled_at = None
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if LABEL_LINE.match(line):
                labelled_at = sum(len(x) + 1 for x in lines[:i])
                break
        head, tail = (text, "") if labelled_at is None else (text[:labelled_at], text[labelled_at:])
        new, order = [], 0

        def add(**kw):
            nonlocal order
            order += 1
            self.next_id += 1
            new.append(Item(id=self.next_id, stage=stage, role=role, order=order, **kw))

        files = parse_files(head)
        bodies = {body: path for path, body in files.items()}
        pos, heading = 0, ""
        for m in FENCE.finditer(head):
            heading = self._prose(head[pos:m.start()], heading, add, near=bodies.get(m.group(1), ""))
            path = bodies.get(m.group(1), "")
            for name, piece in pieces(path, m.group(1)):
                if piece.strip():
                    add(kind="code", text=piece.rstrip(), file=path, func=name or "")
                    if name:
                        self.feature_names.add(name)
            pos = m.end()
        self._prose(head[pos:], heading, add, near="")
        label = ""
        for line in tail.splitlines():
            m = LABEL_LINE.match(line)
            if m:
                label, line = m.group(1).upper(), m.group(2)
            line = BULLET.sub("", line).strip()
            if line and line.lower() not in ("none", "n/a", "-"):
                add(kind="label", text=line, label=label)
        self.stats["labelled"] = bool(tail)

        known = self._known_names()
        older = {norm(it.text): it for it in self.items if it.status == "active" and it.kind != "code"}
        for it in new:
            self._resolve(it, known)
            if it.kind == "code" and it.file:                           # a newer copy supersedes the older one
                for old in self.items:
                    if old.kind == "code" and old.file == it.file and old.func == it.func and old.status == "active":
                        old.status, old.reason = "superseded", f"superseded by stage {stage}"
            elif norm(it.text) in older and len(norm(it.text)) > 12:     # repeated by a later stage: keep the newest
                old = older[norm(it.text)]
                old.status, old.reason = "duplicate", f"repeated by stage {stage}"
                it.also = old.also + [old.stage]
        self.items += new
        self._classify(new, focus, context_texts)

    def _prose(self, chunk, heading, add, near):
        """Bullets and sentences of a prose chunk; headings are not items, their references are inherited."""
        for raw in chunk.splitlines():
            line = raw.strip()
            if not line:
                continue
            if line.startswith("#") or (line.endswith(":") and len(line) < 80) or re.fullmatch(r"\*\*[^*]+\*\*:?", line):
                heading = line.strip("#*: ")
                continue
            parts = [line] if BULLET.match(line) else SENTENCE.split(line)
            for p in parts:
                if p.strip():
                    add(kind="prose", text=BULLET.sub("", p).strip(), heading=heading, file=near)
        return heading

    # --- buckets ----------------------------------------------------------------------------------------------------
    def _core_words(self) -> set:
        core = set(self.task_words) | self.keywords
        for k, val in self.v.facts.items():
            if k.startswith("issue:") and val[2] == "open":
                core |= words(val[0]) - self.common
        for it in self.items:
            if it.bucket == "P0" and it.kind != "code":
                core |= words(it.text) - self.common
        return core

    def _classify(self, items, focus=(), context_texts=()):
        facts, focus = self.v.facts, set(focus)
        feature = self.feature_names | {k[7:] for k, p in facts.items() if k.startswith("symbol:") and p in focus}
        seen = {norm(line) for t in context_texts for line in t.splitlines() if len(norm(line)) > 12}
        latest_code = {}
        for it in self.items:
            if it.kind == "code" and it.status == "active":
                latest_code[(it.file, it.func)] = it
        core = None
        for it in items:
            low, b, why = it.text.lower(), None, ""
            open_issues = [n for n in it.issues if (facts.get(f"issue:{n}") or ("", "", ""))[2] == "open"]
            req = any(c in low for c in RULES["requirement_cues"])
            refs = it.names or it.files or it.issues or it.rules
            if it.kind == "label":
                b, why = "P0", f"labelled {it.label or 'section'}"
            elif it.kind == "code":
                if it.status == "superseded":
                    b, why = "P1", it.reason
                elif it.file in focus or it.func in feature or (it.file and latest_code.get((it.file, it.func)) is it):
                    b, why = "P1", f"latest code of {it.file or it.func or 'a feature file'}"
                else:
                    b, why = "P2", "code outside the feature files"
            elif open_issues:
                b, why = "P0", f"refers to open issue #{open_issues[0]}"
            elif it.rules:
                b, why = "P0", "refers to a contributing rule"
            elif words(it.text) & self.keywords and (req or refs):
                b, why = "P0", "task requirement"
            elif it.names & feature:
                b, why = "P0", f"uses feature name {sorted(it.names & feature)[0]}"
            elif req and refs:
                b, why = "P0", "requirement wording with a reference"
            elif any(c in low for c in RULES["rationale_cues"]) and (refs or it.file):
                b, why = "P1", "rationale linked to a component"
            elif refs:
                b, why = "P2", "refers to " + ", ".join(sorted(map(str, list(it.names | it.files)[:2] or it.issues)))
            elif len(norm(it.text)) > 12 and norm(it.text) in seen:
                b, why = "P3", "repeats the snapshot / brief / task"
            else:                                                       # the sorting step for unsure items
                core = self._core_words() if core is None else core
                w = words(it.text) - self.common
                if it.file:
                    b, why = "P1", f"explains the code of {it.file}"
                elif w and len(w & core) / len(w) >= RULES["link_overlap"]:
                    b, why = "P1", "linked to the task's core wording"
                elif any(h in it.heading.lower() for h in RULES["plan_headings"]) or (
                        role_class(it.role) == "plan" and it.order <= 3):
                    b, why = "P1", "part of the plan"
                else:
                    b, why = "unsure", "no reference found"
            it.bucket, it.reason = b, why

    # --- update: bring every carried item up to date with V -----------------------------------------------------------
    def update(self, base: int, focus=(), force=False) -> int:
        """Re-resolve the items that refer to something that changed (all of them when `force`). Returns the number
        of name fixes made. Also fixes the stored full answers, so the recent answers are passed on corrected."""
        v = self.v
        files = self.repo.files()
        changed_repo = v.version != self.version
        if not (changed_repo or force or self.behavior_check):
            return 0
        facts = v.facts
        symbols = {k[7:] for k in facts if k.startswith("symbol:")}
        changes = v.diff(self.version) if changed_repo else []
        touched = set()
        for c in changes:
            touched |= set(c.names) | {c.about}
            for n in re.findall(r"#(\d+)", c.text):
                touched.add(f"#{n}")
        fixes = 0
        renames = {}
        for old in set(v.renamed):
            cur, seen = old, set()
            while cur in v.renamed and cur not in seen:
                seen.add(cur)
                cur = v.renamed[cur]
            if cur != old and cur in symbols and old not in symbols:
                renames[old] = cur
        pr_only = {}
        for k, val in facts.items():
            if k.startswith("pr:") and val[1] != "merged":
                for i, n in enumerate(val[3]):
                    if n not in symbols and n not in self.feature_names:
                        pr_only[n] = (int(k[3:]), val[4][0] if len(val[3]) == 1 and val[4] and val[4][0] in symbols else "")
        known = self._known_names()
        gone = self.ever_symbols - symbols
        affected = []
        for it in self.items:
            refs = it.names | it.files | {f"#{n}" for n in it.issues} | it.rules
            # net diffs hide things that appeared and went between two handoffs (an issue opened and closed), so
            # items that refer to issues, rules or names no longer on main are always re-checked (cheap)
            if not (force or refs & touched or it.issues or it.rules or it.names & (set(renames) | set(pr_only) | gone)):
                continue
            affected.append(it)
            for old, new in renames.items():
                if old in it.names:
                    it.text, fixes = _sub(it.text, old, new), fixes + 1
            for n, (num, main) in pr_only.items():
                if n in it.names and main:
                    it.text, fixes = _sub(it.text, n, main), fixes + 1
            self._resolve(it, known)
            it.marker = self._marker(it, symbols, pr_only)
        for stage, (role, text) in self.answers.items():          # the stored full answers get the same fixes
            for old, new in list(renames.items()) + [(n, m) for n, (_, m) in pr_only.items() if m]:
                if mentions(old, text):
                    text = _sub(text, old, new)
            self.answers[stage] = (role, text)
        if self.behavior_check and changed_repo:
            self._behaviour(files, symbols)
        self.ever_symbols |= symbols
        self.version = v.version
        self._classify(affected, focus)
        return fixes

    def _marker(self, it: Item, symbols: set, pr_only: dict) -> str:
        facts = self.v.facts
        for n in sorted(it.names):
            if n in pr_only and not pr_only[n][1]:
                return f"[OUTDATED: `{n}` only exists in PR #{pr_only[n][0]}, not on main]"
            # still mentioned after the rename fixes above -> nothing on main replaces it
            if n in self.ever_symbols and n not in symbols and n not in self.feature_names:
                return f"[OUTDATED: `{n}` was removed from main]"
        for num in sorted(it.issues):
            val = facts.get(f"issue:{num}")
            if val and val[2] == "closed":
                if self._closed_as_completed(num):
                    return f"[DONE: issue #{num} was completed]"
                return f"[OUTDATED: issue #{num} was withdrawn; do not follow this]"
        for rule in sorted(it.rules):
            if f"rule:{rule}" not in facts:
                return "[OUTDATED: this contributing rule was removed]"
        return it.marker if it.marker.startswith("[CHANGED") or it.marker.startswith("[BEHAVIOUR") else ""

    def _closed_as_completed(self, num: int) -> bool:
        for i in self.repo.issues():
            if i["number"] == num:
                return i.get("reason") == "completed"
        return False

    def _behaviour(self, files: dict, symbols: set):
        """A symbol kept its name but its definition changed: signature changes are marked by code, body-only changes
        are judged by one small LLM call each (only with behavior_check, at most RULES['behavior_calls'])."""
        defs = definitions(files)
        calls = 0
        for name, (path, text) in defs.items():
            fp, old_fp = fingerprint(text), self.fps.get(name)
            self.fps[name] = fp
            if old_fp is None or fp == old_fp:
                continue
            users = [it for it in self.items if name in it.names and it.kind != "code" and it.status == "active"]
            sig = text.strip().splitlines()[0] if text.strip() else ""
            old_sig, self.sigs[name] = self.sigs.get(name, ""), sig
            if not users:
                continue
            if sig != old_sig:
                for it in users:
                    it.marker = f"[CHANGED: `{name}` is now `{sig[:120]}`]"
                continue
            if not self.llm or calls >= RULES["behavior_calls"]:
                continue
            calls += 1
            notes = "\n".join(f"- {it.text[:200]}" for it in users[:5])
            prompt = (f"A function kept its name but its code changed.\nNEW definition of `{name}` in {path}:\n"
                      f"{text[:1500]}\n\nNotes written before the change:\n{notes}\n\nDo these notes rely on behaviour "
                      f"that changed? Answer YES or NO on the first line. If YES, describe the change in one short line.")
            reply = self._ask(prompt, "behaviour-check")
            if reply.strip().upper().startswith("YES"):
                line = (reply.strip().splitlines()[1:] or [f"`{name}` behaves differently now"])[0].strip()
                for it in users:
                    it.marker = f"[BEHAVIOUR CHANGED: {line[:160]}]"

    def _ask(self, prompt: str, agent: str) -> str:
        text, st = self.llm.chat("You check notes against code changes. Be brief.", prompt, agent=agent)
        self.llm_stats["prompt_tokens"] += st.get("prompt_tokens", 0)
        self.llm_stats["completion_tokens"] += st.get("completion_tokens", 0)
        self.llm_stats["calls"] += 1
        return text or ""

    # --- select: one role's slice of the ledger -----------------------------------------------------------------------
    def select(self, role: str, focus=(), view_chars: int = 0) -> str:
        """The EARLIER STAGES section for `role`: older stages as bucketed items (oldest first), the most recent
        RULES['recent'] answers in full (already corrected)."""
        if not self.answers:
            self.stats.update(p0_total=0, p0_shown=0, dropped=0, budget=0, used=0, overflow=0, unsure_labelled=0)
            return ""
        cls, focus = role_class(role), set(focus)
        stages = sorted(self.answers)
        recent = set(stages[-RULES["recent"]:])
        budget = max(RULES["budget_floor"], view_chars)
        mine = lambda it: bool(it.comps & (focus | {"general"}))
        pool = [it for it in self.items if it.stage not in recent and it.status != "duplicate" and it.bucket != "P3"]

        def rank(it):
            if it.marker.startswith("[OUTDATED") or it.marker.startswith("[DONE"):
                tier = 0
            else:
                tier = {"P0": 1, "P1": 2, "P2": 3, "unsure": 4}.get(it.bucket, 5)
            if it.kind == "code" and cls == "plan":
                tier = max(tier, 3)
            if it.bucket == "P2" and cls in ("plan", "integrate"):
                tier = 4
            return (tier, 0 if mine(it) else 1, -it.stage, it.order)

        chosen, used, unsure_left = {}, 0, []
        p0_total = sum(1 for it in pool if it.bucket == "P0")
        for it in sorted(pool, key=rank):
            text = self._render(it, cls)
            tier = rank(it)[0]
            limit = budget * (RULES["p0_cap"] if tier <= 1 else 1)
            if used + len(text) <= limit:
                chosen[it.id], used = text, used + len(text)
            elif tier <= 1:                                     # P0 over its cap: keep a short form, never drop it
                text = short(it.text, RULES["short_chars"]) + (" " + it.marker if it.marker else "")
                chosen[it.id], used = text, used + len(text)
                self.stats["overflow"] = self.stats.get("overflow", 0) + 1
            elif it.bucket == "unsure":
                unsure_left.append(it)
        labelled = 0
        if unsure_left and self.label_fallback and self.llm and \
                sum(len(it.text) for it in unsure_left) // 4 > RULES["llm_unsure_tokens"]:
            labelled = self._label(unsure_left)
            for it in unsure_left:                               # core ones come back in short form
                if it.bucket == "P1":
                    chosen[it.id] = short(it.text, RULES["short_chars"])
        elif unsure_left:
            for it in unsure_left:                               # no labelling: a short form if it still fits
                s = short(it.text, RULES["short_chars"] // 2)
                if used + len(s) <= budget * 1.1:
                    chosen[it.id], used = s, used + len(s)
        self.stats.update(p0_total=p0_total, p0_shown=sum(1 for it in pool if it.bucket == "P0" and it.id in chosen),
                          dropped=sum(1 for it in pool if it.id not in chosen), budget=budget, used=used,
                          unsure_labelled=labelled, outdated=sum(1 for it in pool if it.marker.startswith("[OUTDATED")))
        parts = []
        for stage in stages:
            role_s, text = self.answers[stage]
            if stage in recent:
                parts.append(f"--- stage {stage}: {role_s} ---\n{self._mark_full(stage, text)}")
                continue
            lines = [chosen[it.id] for it in self.items if it.stage == stage and it.id in chosen]
            if lines:
                parts.append(f"--- stage {stage}: {role_s} (shortened: core items kept) ---\n" + "\n".join(lines))
        return ("### EARLIER STAGES (checked against the current repository; [OUTDATED] marks what no longer holds)\n"
                + "\n\n".join(parts) + "\n\n")

    def _render(self, it: Item, cls: str) -> str:
        mark = (" " + it.marker) if it.marker else ""
        if it.marker.startswith("[OUTDATED"):
            return f"- {short(it.text, RULES['short_chars'])}{mark}"
        if it.kind == "code":
            sig = it.text.strip().splitlines()[0] if it.text.strip() else ""
            if it.status == "superseded" or cls == "plan":
                return f"- {it.file or 'code'}: `{sig[:160]}` ({it.reason or 'signature only'}){mark}"
            return f"```\n// {it.file}\n{it.text}\n```{mark}"
        prefix = f"{it.label}: " if it.kind == "label" and it.label else "- "
        also = f" (also stage {', '.join(map(str, it.also))})" if it.also else ""
        return f"{prefix}{it.text}{also}{mark}"

    def _mark_full(self, stage: int, text: str) -> str:
        """A recent answer passed in full, with each marked item's marker placed right after the line it is on."""
        for it in self.items:
            if it.stage == stage and it.marker:
                frag = it.text.splitlines()[0][:80] if it.text else ""
                if frag and frag in text and it.marker not in text:
                    i = text.index(frag)
                    end = text.find("\n", i)
                    end = len(text) if end < 0 else end
                    text = text[:end] + " " + it.marker + text[end:]
        return text

    def _label(self, items) -> int:
        """Last resort: one LLM call that only LABELS unsure items (core / support / redundant), never rewrites them."""
        listing = "\n".join(f"{it.id}: {short(it.text, 300)}" for it in items[:40])
        prompt = (f"Task: {self.task}\n\nLabel each numbered note for someone continuing this task. Reply one line per "
                  f"note as `<number>: core` (needed to finish the task), `<number>: support` (useful background) or "
                  f"`<number>: redundant`.\n\n{listing}")
        reply = self._ask(prompt, "ledger-label")
        by_id = {it.id: it for it in items}
        n = 0
        for num, label in re.findall(r"(\d+)\s*[:\-]\s*(core|support|redundant)", reply, re.I):
            it = by_id.get(int(num))
            if it:
                it.bucket = {"core": "P1", "support": "P2", "redundant": "P3"}[label.lower()]
                it.reason, n = f"labelled {label.lower()} (last resort)", n + 1
        return n

    def take_llm_stats(self) -> dict:
        st, self.llm_stats = self.llm_stats, {"prompt_tokens": 0, "completion_tokens": 0, "calls": 0}
        return st


class Aware:
    """Everything mode `aware` adds, for any engine: lean2's per-role repository view, bounded notes (one line per
    changed thing, P0 notes survive a snapshot re-take in a change log) and the ledger of earlier stages."""

    def __init__(self, v, repo, task, keywords=(), focus=(), llm=None, behavior_check=False, label_fallback=True):
        self.v, self.repo, self.task = v, repo, task
        self.v0, self.files = v.version, repo.files()
        self.brief = v.brief(self.v0, self.files)
        self.changelog, self.rebuilds = [], 0
        self.ledger = Ledger(v, repo, task, keywords, llm, behavior_check, label_fallback)

    def view(self, role, focus) -> str:
        from .pipeline import BRIEF_ONLY
        text = self.brief
        if role_class(role) not in BRIEF_ONLY["lean2"]:
            text += "".join(f"\n\n--- {p} ---\n{self.files[p]}" for p in focus if p in self.files)
        return text

    def log(self) -> str:
        return ("### CHANGES ALREADY IN THE SNAPSHOT ABOVE\n" + "\n".join(f"- {c}" for c in self.changelog) + "\n\n"
                if self.changelog else "")

    def notes(self, net, focus) -> tuple:
        """Bucketed notes for the relevant net changes since the snapshot: (P0 changes, rendered text).
        P0 = anything the task, the focus files or a carried item relies on; the rest is collapsed if it is long."""
        from .source_of_truth import Change, render_updates
        relied = set().union(*(it.names for it in self.ledger.items)) if self.ledger.items else set()
        relied |= self.ledger.feature_names
        p0, rest = [], []
        for c in net:
            text = c.text
            if c.kind == "rename":                         # keep the names it had along the way
                chain, cur, seen = [c.names[0]], c.names[0], set()
                while cur in self.v.renamed and cur not in seen and cur != c.names[1]:
                    seen.add(cur)
                    cur = self.v.renamed[cur]
                    chain.append(cur)
                mid = [n for n in chain[1:-1] if n != c.names[1]]
                if mid:
                    text += f" (it was briefly called {', '.join(f'`{n}`' for n in mid)})"
            core = (c.tier <= 1 or c.about in focus or set(c.names) & relied or c.kind.startswith(("issue", "rule")))
            (p0 if core else rest).append(Change(c.kind, text, c.names, c.about, c.tier))
        if len(rest) > 3:                                  # collapse the non-core changes into one line
            where = sorted({c.about for c in rest if c.about and PATH.fullmatch(c.about)})[:5]
            rest = [Change("other", f"{len(rest)} other changes outside the feature ({', '.join(where) or 'various'}).")]
        changes = p0 + rest
        return p0, (render_updates(self.task, changes, self.v0, self.v.version) if changes else "")

    def maybe_rebuild(self, notes_text, p0, role, focus) -> bool:
        """Notes longer than the view they amend -> re-take the snapshot; P0 note lines stay in the change log."""
        if len(notes_text) <= len(self.view("coder", focus)):
            return False
        self.changelog = (self.changelog + [c.text for c in p0])[-RULES["changelog_lines"]:]
        self.v0, self.files = self.v.version, self.repo.files()
        self.brief = self.v.brief(self.v0, self.files)
        self.rebuilds += 1
        return True

    def stats(self) -> dict:
        s = self.ledger.stats
        return {"ledger_items": len(self.ledger.items), "p0_total": s.get("p0_total", 0),
                "p0_shown": s.get("p0_shown", 0), "ledger_dropped": s.get("dropped", 0),
                "ledger_budget": s.get("budget", 0) // 4, "ledger_used": s.get("used", 0) // 4,
                "p0_overflow": s.pop("overflow", 0), "labelled_sections": int(bool(s.get("labelled"))),
                "unsure_labelled": s.get("unsure_labelled", 0), "outdated_marked": s.get("outdated", 0),
                "rebuilds": self.rebuilds}
