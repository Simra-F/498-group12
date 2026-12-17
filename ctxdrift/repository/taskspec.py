"""Load a task file (tasks/*.yaml) into a Task.

The task file is hand-written: the task text, the graded facts, the requirement issues, helpers, behaviour changes,
cosmetic edits and the status line. Fields it leaves out (rules file, test command, focus files, keywords) are
derived from the seed files. Graded facts stay hand-written so the system under test never grades itself.
"""
from __future__ import annotations
import importlib.util
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ctxdrift.repository.repo import is_text
from ctxdrift.scoring import Fact, Requirement
from ctxdrift.repository.symbols import extract

ROOT = Path(__file__).resolve().parents[2]
TASKS_DIR = ROOT / "tasks"

RULES_CANDIDATES = ("CONTRIBUTING.md", ".github/CONTRIBUTING.md", "docs/CONTRIBUTING.md", "CONTRIBUTING.rst")

STOPWORDS = set("""that this with from into each every file files task tasks will must should their there which when
where what your only also than then them they have make makes using used uses read reads write writes complete
existing function functions keep keeping output edited test tests repository add adds feature""".split())

IGNORED_FOLDERS = {".git", "build", "__pycache__", ".pytest_cache"}


@dataclass
class Cosmetic:
    """A harmless edit: each (file, regex) finds the text around the value; `validate` checks LLM suggestions."""
    name: str
    edits: list
    choices: list
    validate: str = ""


@dataclass
class Helper:
    """A shared module a contributor adds mid-run; its optional rule becomes a graded fact."""
    path: str
    symbol: str
    files: dict
    rule: str = ""
    fact: Fact = None
    register: dict = None


@dataclass
class Behavior:
    """A change to what a function does that keeps its name and signature."""
    file: str
    symbol: str
    pattern: str
    replacement: str
    description: str


@dataclass
class Task:
    name: str
    language: str
    display_name: str
    description: str
    seed_dir: Path
    text: str
    repo: str = ""
    focus: list = field(default_factory=list)
    keywords: list = field(default_factory=list)
    rules_file: str = "CONTRIBUTING.md"
    test_command: str = ""
    test_requires: list = field(default_factory=list)
    status: dict = None
    cosmetic: list = field(default_factory=list)
    cosmetic_message: str = "style: update {names}"
    facts: list = field(default_factory=list)
    requirements: list = field(default_factory=list)
    helpers: list = field(default_factory=list)
    behaviors: list = field(default_factory=list)
    contributors: list = field(default_factory=lambda: ["maintainer-bot"])
    feature_title: str = "Feature A"
    path: str = ""

    def seed(self) -> dict:
        """{path: text} of the starting project."""
        root = self.seed_dir
        return {
            str(p.relative_to(root)): p.read_text()
            for p in sorted(root.rglob("*"))
            if p.is_file() and is_text(p.name)
            and not IGNORED_FOLDERS & set(p.parts)
        }

    @property
    def system_prompt(self) -> str:
        return (f"You are a member of a multi-agent software team working on the {self.display_name} GitHub repository, "
                f"{self.description}. Be concise. Use names exactly as they exist in the repository now.")

    def tests_available(self) -> bool:
        if not self.test_command:
            return False
        for req in self.test_requires:
            if req.startswith("python:"):
                if importlib.util.find_spec(req[7:]) is None:
                    return False
            elif not shutil.which(req):
                return False
        return True

    def shell_test_command(self) -> str:
        """The test command, run with this Python (the one that has pytest)."""
        return re.sub(r"^python3?(?=\s)", lambda m: sys.executable, self.test_command)


def detect_rules_file(files: dict) -> str:
    return next((p for p in RULES_CANDIDATES if p in files), "")


def detect_test_command(files: dict) -> tuple:
    if "run-tests.sh" in files:
        return "sh run-tests.sh", []
    if "package.json" in files:
        return "node --test", ["node"]
    if "pyproject.toml" in files or "pytest.ini" in files or any(p.startswith("tests/test_") for p in files):
        return "python -m pytest -q", ["python:pytest"]
    if "pom.xml" in files:
        return "mvn -q test", ["mvn"]
    if "CMakeLists.txt" in files:
        return "cmake -B build -S . && cmake --build build && ctest --test-dir build", ["cmake"]
    return "", []


def detect_focus(text: str, files: dict, rules_file: str) -> list:

    named = [p for p in files if p in text]

    symbols = extract(files)
    named += [symbols[n] for n in re.findall(r"[A-Za-z_]\w+", text) if n in symbols]

    if rules_file:
        named.append(rules_file)

    return list(dict.fromkeys(named))


def detect_keywords(text: str, limit: int = 6) -> list:
    words = [w for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in STOPWORDS]
    return list(dict.fromkeys(words))[:limit]


def _fact(data) -> Fact:
    return Fact(data["name"], data.get("description", data["name"]),
                list(data.get("any_of", [])), list(data.get("none_of", [])))


def available() -> list:
    return sorted(p.stem for p in TASKS_DIR.glob("*.yaml"))


def load_task(name_or_path: str = "javascript") -> Task:
    """A task by name ("python") or path ("tasks/python.yaml")."""

    path = Path(name_or_path)
    if not path.suffix:
        path = TASKS_DIR / f"{name_or_path}.yaml"
    if not path.exists():
        raise SystemExit(f"No task file {path}. Available: {', '.join(available())}")

    data = yaml.safe_load(path.read_text())

    seed_dir = (ROOT / data["seed_dir"]).resolve()
    task = Task(
        name=data.get("name", path.stem),
        language=data["language"],
        display_name=data.get("display_name", data.get("name", path.stem)),
        description=data.get("description", f"an open-source {data['language']} project"),
        seed_dir=seed_dir,
        text=" ".join(data["task"].split()),
        repo=data.get("repo", ""),
        path=str(path),
    )

    files = task.seed()
    task.rules_file = data.get("rules_file", detect_rules_file(files))
    cmd, req = detect_test_command(files)
    task.test_command = data.get("test_command", cmd)
    task.test_requires = list(data.get("test_requires", req))
    task.focus = list(data.get("focus") or detect_focus(task.text, files, task.rules_file))
    task.keywords = list(data.get("keywords") or detect_keywords(task.text))

    task.status = data.get("status")
    task.cosmetic = [Cosmetic(c["name"], [(e["file"], e["pattern"]) for e in c["edits"]],
                              list(c["choices"]), c.get("validate", ""))
                     for c in data.get("cosmetic", [])]
    task.cosmetic_message = data.get("cosmetic_message", task.cosmetic_message)
    task.facts = [_fact(f) for f in data.get("facts", [])]

    task.requirements = [Requirement(r["title"], " ".join(r["body"].split()), _fact(r["fact"]))
                         for r in data.get("requirements", [])]

    task.helpers = [Helper(h["path"], h["symbol"], dict(h["files"]), h.get("rule", ""),
                           _fact(h["fact"]) if h.get("fact") else None, h.get("register"))
                    for h in data.get("helpers", [])]
    task.behaviors = [Behavior(b["file"], b["symbol"], b["pattern"], b["replacement"], b["description"])
                      for b in data.get("behaviors", [])]
    task.contributors = list(data.get("contributors", task.contributors))
    task.feature_title = data.get("feature_title", task.feature_title)

    missing = [p for p in task.focus if p not in files]
    if missing:
        raise SystemExit(f"{path}: focus files not in {task.seed_dir}: {missing}")
    return task


def add_rule(text: str, rule: str) -> str:
    """Append a rule to the "## Rules" section of a contributing guide."""
    m = re.search(r"^## Rules\s*$", text, re.M)
    if m:
        nxt = text.find("\n\n## ", m.end())
        if nxt != -1:
            return text[:nxt] + f"\n{rule}" + text[nxt:]
    return text.rstrip("\n") + f"\n{rule}\n"
