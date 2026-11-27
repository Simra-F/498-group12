"""Task specification: everything that is specific to one experiment on one repository, in a YAML file (tasks/).

Two layers:
  * the REPO PROFILE is derived automatically from the seed files when the task file leaves a field out: rules
    file (CONTRIBUTING.md and friends), test command (package.json, pyproject.toml, run-tests.sh, pom.xml, ...),
    focus files (paths and symbols the task text names), keywords (distinctive words of the task text);
  * the TASK FILE is written by hand: the task, the facts the tracker grades against, the requirement issues the
    modifier may open, helper modules contributors may add, harmless cosmetic edits and the status line.

The graded facts must stay hand-written: if V or an LLM produced them, the system under test would grade itself.
See tasks/README.md for the format and how to add a repository.
"""
from __future__ import annotations
import importlib.util
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from .repo import is_text
from .symbols import extract
from .tracker import Fact, Requirement

ROOT = Path(__file__).resolve().parents[1]
TASKS_DIR = ROOT / "tasks"
RULES_CANDIDATES = ("CONTRIBUTING.md", ".github/CONTRIBUTING.md", "docs/CONTRIBUTING.md", "CONTRIBUTING.rst")
STOPWORDS = set("""that this with from into each every file files task tasks will must should their there which when
where what your only also than then them they have make makes using used uses read reads write writes complete
existing function functions keep keeping output edited test tests repository add adds feature""".split())


@dataclass
class Cosmetic:
    """A harmless edit (no fact changes): `pattern` has two groups, the text before and after the value."""
    name: str
    edits: list                       # [(file, pattern)]
    choices: list
    validate: str = ""                # regex an LLM-proposed value must match


@dataclass
class Helper:
    """A module a contributor adds mid-task. If it comes with a rule, the rule becomes a required fact."""
    path: str                         # main file (used to see whether it was added already)
    symbol: str
    files: dict                       # {path: content}
    rule: str = ""
    fact: Fact = None
    register: dict = None             # optional {file, before, text}: e.g. a <script> tag in index.html


@dataclass
class Task:
    name: str
    language: str
    display_name: str
    description: str
    seed_dir: Path
    text: str
    repo: str = ""                    # GitHub sandbox OWNER/NAME for --github
    focus: list = field(default_factory=list)
    keywords: list = field(default_factory=list)
    rules_file: str = "CONTRIBUTING.md"
    test_command: str = ""
    test_requires: list = field(default_factory=list)
    status: dict = None               # {file, pattern}: where each commit writes "last change"
    cosmetic: list = field(default_factory=list)
    cosmetic_message: str = "style: update {names}"
    facts: list = field(default_factory=list)
    requirements: list = field(default_factory=list)
    helpers: list = field(default_factory=list)
    contributors: list = field(default_factory=lambda: ["maintainer-bot"])
    feature_title: str = "Feature A"
    path: str = ""

    def seed(self) -> dict:
        root = self.seed_dir
        return {str(p.relative_to(root)): p.read_text() for p in sorted(root.rglob("*"))
                if p.is_file() and is_text(p.name) and not {".git", "build", "__pycache__", ".pytest_cache"} & set(p.parts)}

    @property
    def system_prompt(self) -> str:
        return (f"You are a member of a multi-agent software team working on the {self.display_name} GitHub repository, "
                f"{self.description}. Be concise. Use names exactly as they exist in the repository now.")

    def tests_available(self) -> bool:
        """Whether this machine can run the repository's tests (e.g. no JDK -> Java tests are skipped)."""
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
        """The test command with `python` pointing at this interpreter (the one that has pytest installed)."""
        return re.sub(r"^python3?(?=\s)", lambda m: sys.executable, self.test_command)


# --- the repo profile: defaults derived from the seed files --------------------------------------------------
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
    """Files the task names, files defining symbols the task names, and the rules file."""
    named = [p for p in files if p in text]
    symbols = extract(files)
    named += [symbols[n] for n in re.findall(r"[A-Za-z_]\w+", text) if n in symbols]
    if rules_file:
        named.append(rules_file)
    return list(dict.fromkeys(named))


def detect_keywords(text: str, limit: int = 6) -> list:
    words = [w for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in STOPWORDS]
    return list(dict.fromkeys(words))[:limit]


# --- loading ---------------------------------------------------------------------------------------------------
def _fact(d) -> Fact:
    return Fact(d["name"], d.get("description", d["name"]), list(d.get("any_of", [])), list(d.get("none_of", [])))


def available() -> list:
    return sorted(p.stem for p in TASKS_DIR.glob("*.yaml"))


def load_task(name_or_path: str = "javascript") -> Task:
    path = Path(name_or_path)
    if not path.suffix:
        path = TASKS_DIR / f"{name_or_path}.yaml"
    if not path.exists():
        raise SystemExit(f"No task file {path}. Available: {', '.join(available())}")
    d = yaml.safe_load(path.read_text())
    seed_dir = (ROOT / d["seed_dir"]).resolve()
    task = Task(name=d.get("name", path.stem), language=d["language"], display_name=d.get("display_name", d.get("name", path.stem)),
                description=d.get("description", f"an open-source {d['language']} project"), seed_dir=seed_dir,
                text=" ".join(d["task"].split()), repo=d.get("repo", ""), path=str(path))
    files = task.seed()
    task.rules_file = d.get("rules_file", detect_rules_file(files))
    cmd, req = detect_test_command(files)
    task.test_command = d.get("test_command", cmd)
    task.test_requires = list(d.get("test_requires", req))
    task.focus = list(d.get("focus") or detect_focus(task.text, files, task.rules_file))
    task.keywords = list(d.get("keywords") or detect_keywords(task.text))
    task.status = d.get("status")
    task.cosmetic = [Cosmetic(c["name"], [(e["file"], e["pattern"]) for e in c["edits"]], list(c["choices"]), c.get("validate", ""))
                     for c in d.get("cosmetic", [])]
    task.cosmetic_message = d.get("cosmetic_message", task.cosmetic_message)
    task.facts = [_fact(f) for f in d.get("facts", [])]
    task.requirements = [Requirement(r["title"], " ".join(r["body"].split()), _fact(r["fact"])) for r in d.get("requirements", [])]
    task.helpers = [Helper(h["path"], h["symbol"], dict(h["files"]), h.get("rule", ""), _fact(h["fact"]) if h.get("fact") else None,
                           h.get("register")) for h in d.get("helpers", [])]
    task.contributors = list(d.get("contributors", task.contributors))
    task.feature_title = d.get("feature_title", task.feature_title)
    missing = [p for p in task.focus if p not in files]
    if missing:
        raise SystemExit(f"{path}: focus files not in {task.seed_dir}: {missing}")
    return task


def add_rule(text: str, rule: str) -> str:
    """Append a rule to the '## Rules' list of a contributing guide (or to the end if there is none)."""
    m = re.search(r"^## Rules\s*$", text, re.M)
    if m:
        nxt = text.find("\n\n## ", m.end())
        if nxt != -1:
            return text[:nxt] + f"\n{rule}" + text[nxt:]
    return text.rstrip("\n") + f"\n{rule}\n"
