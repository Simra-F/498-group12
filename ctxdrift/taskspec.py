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

"""
A task file contains the human written instructions for one experiment. It includes what the AI agents must build, which
project they work on and how we grade them. This file reads that YAML file and turns it into a Task object.

There are two layers:
  * the REPO PROFILE is derived automatically from the seed files when the task file leaves a field out: rules file 
    (CONTRIBUTING.md and friends), test command (package.json, pyproject.toml, run-tests.sh, pom.xml, ...), focus files
    (paths and symbols the task text names), keywords (distinctive words of the task text);
  * the TASK FILE is written by hand: the task, the facts the tracker grades against, the requirement issues the
    modifier may open, helper modules contributors may add, harmless cosmetic edits and the status line.

The graded facts must stay hand-written: if V or an LLM produced them, the system under test would grade itself.
See tasks/README.md for the format and how to add a repository.
"""

# The main project folder, and the folder inside it that holds the task files
ROOT = Path(__file__).resolve().parents[1]
TASKS_DIR = ROOT / "tasks"

# Places where a project usually keeps its rules for contributors
RULES_CANDIDATES = ("CONTRIBUTING.md", ".github/CONTRIBUTING.md", "docs/CONTRIBUTING.md", "CONTRIBUTING.rst")

STOPWORDS = set("""that this with from into each every file files task tasks will must should their there which when
where what your only also than then them they have make makes using used uses read reads write writes complete
existing function functions keep keeping output edited test tests repository add adds feature""".split())

IGNORED_FOLDERS = {".git", "build", "__pycache__", ".pytest_cache"}

# A harmless edit like changing a title or a colour which doesnt affect the functionality or grading
@dataclass
class Cosmetic:
    name: str
    edits: list                       # list of (file, pattern): the pattern (regex) finds the text before and after the value
    choices: list                     # values to pick from
    validate: str = ""                # regex that a value suggested by the LLM must match


# A shared module (an extra code file) that a contributor adds while the agents are working
# If it comes with a rule, following that rule becomes one of the graded facts
@dataclass
class Helper:
    path: str                         # main file (used to see whether it was added already)
    symbol: str                       # name of the function it adds
    files: dict                       # {path: content}
    rule: str = ""
    fact: Fact = None
    register: dict = None             # optional {file, before, text}: e.g. a <script> tag in index.html


# Everything we know about the experiment
@dataclass
class Task:
    name: str
    language: str
    display_name: str                                  # project name shown to the agents
    description: str
    seed_dir: Path                                     # folder with the starting copy of the project
    text: str                                          # the instructions given to the agents
    repo: str = ""                                     # GitHub sandbox OWNER/NAME for --github
    focus: list = field(default_factory=list)          # the most important files for this task
    keywords: list = field(default_factory=list)       # words that show a change is about this task
    rules_file: str = "CONTRIBUTING.md"
    test_command: str = ""
    test_requires: list = field(default_factory=list)  # programs needed to run the tests
    status: dict = None                                # {file, pattern}: where each commit writes "last change"
    cosmetic: list = field(default_factory=list)
    cosmetic_message: str = "style: update {names}"
    facts: list = field(default_factory=list)          # what the agents' answers are graded on
    requirements: list = field(default_factory=list)   # issues that may change the task midway
    helpers: list = field(default_factory=list)
    contributors: list = field(default_factory=lambda: ["maintainer-bot"])
    feature_title: str = "Feature A"
    path: str = ""                                     # where the task file is

    def seed(self) -> dict:
        # Read the starting project into a dictionary: {file path: file text}.
        root = self.seed_dir
        return {
            str(p.relative_to(root)): p.read_text()
            for p in sorted(root.rglob("*"))

            if p.is_file() and is_text(p.name)
            and not IGNORED_FOLDERS & set(p.parts)
        }

    @property
    def system_prompt(self) -> str:
        # The introduction every agent gets: who it is and which project it works on.
        return (f"You are a member of a multi-agent software team working on the {self.display_name} GitHub repository, "
                f"{self.description}. Be concise. Use names exactly as they exist in the repository now.")

    def tests_available(self) -> bool:
        # Tells us whether this computer run the project's tests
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
        # If the command starts with "python" or "python3", use the exact Python that is running now.
        # A computer can have several Pythons, and this is the one that has pytest installed.
        return re.sub(r"^python3?(?=\s)", lambda m: sys.executable, self.test_command)


def detect_rules_file(files: dict) -> str:
    # Find the file with the project's rules. Returns "" (empty) if there is none.
    return next((p for p in RULES_CANDIDATES if p in files), "")


def detect_test_command(files: dict) -> tuple:
    # Guess how to run the tests. A package.json file, for example, means it is a JavaScript project.
    # Returns two things: the command, and a list of what must be installed to run it.
    if "run-tests.sh" in files:
        return "sh run-tests.sh", []
    if "package.json" in files:                                    # JavaScript
        return "node --test", ["node"]
    if "pyproject.toml" in files or "pytest.ini" in files or any(p.startswith("tests/test_") for p in files):
        return "python -m pytest -q", ["python:pytest"]
    if "pom.xml" in files:                                         # Java
        return "mvn -q test", ["mvn"]
    if "CMakeLists.txt" in files:                                  # C++
        return "cmake -B build -S . && cmake --build build && ctest --test-dir build", ["cmake"]
    return "", []


def detect_focus(text: str, files: dict, rules_file: str) -> list:
    # Pick the files that matter most for the task.

    # 1. Files that the task text mentions by name.
    named = [p for p in files if p in text]

    # 2. Files that define a symbol (such as a function) that the task text mentions.
    symbols = extract(files)
    named += [symbols[n] for n in re.findall(r"[A-Za-z_]\w+", text) if n in symbols]

    # 3. The rules file, if there is one.
    if rules_file:
        named.append(rules_file)

    return list(dict.fromkeys(named))


def detect_keywords(text: str, limit: int = 6) -> list:
    # Pick the first few useful words of the task text: at least 4 letters, and not a stopword.
    words = [w for w in re.findall(r"[a-z]{4,}", text.lower()) if w not in STOPWORDS]
    return list(dict.fromkeys(words))[:limit]


def _fact(data) -> Fact:
    # Build one graded fact. An answer passes if it matches something in any_of and nothing in none_of.
    return Fact(data["name"], data.get("description", data["name"]),
                list(data.get("any_of", [])), list(data.get("none_of", [])))


def available() -> list:
    # List the names of all task files, e.g. ["cpp", "java", "javascript", "python"].
    return sorted(p.stem for p in TASKS_DIR.glob("*.yaml"))


def load_task(name_or_path: str = "javascript") -> Task:
    # Read a task file and turn it into a Task. Accepts a name ("python") or a path ("tasks/python.yaml").

    # Step 1: find the file. If there is no ending such as ".yaml", it is a name, so look in tasks/.
    path = Path(name_or_path)
    if not path.suffix:
        path = TASKS_DIR / f"{name_or_path}.yaml"
    if not path.exists():
        raise SystemExit(f"No task file {path}. Available: {', '.join(available())}")

    # Step 2: read the file into a dictionary.
    data = yaml.safe_load(path.read_text())

    # Step 3: create the Task with the basic information.
    seed_dir = (ROOT / data["seed_dir"]).resolve()
    task = Task(
        name=data.get("name", path.stem),
        language=data["language"],
        display_name=data.get("display_name", data.get("name", path.stem)),
        description=data.get("description", f"an open-source {data['language']} project"),
        seed_dir=seed_dir,
        # Put the text on one line, with single spaces between the words.
        text=" ".join(data["task"].split()),
        repo=data.get("repo", ""),
        path=str(path),
    )

    # Step 4: use the task file's settings. If one is missing, work it out from the project's files.
    files = task.seed()
    task.rules_file = data.get("rules_file", detect_rules_file(files))
    cmd, req = detect_test_command(files)
    task.test_command = data.get("test_command", cmd)
    task.test_requires = list(data.get("test_requires", req))
    task.focus = list(data.get("focus") or detect_focus(task.text, files, task.rules_file))
    task.keywords = list(data.get("keywords") or detect_keywords(task.text))

    # Step 5: add the parts that control the changes and the grading.
    task.status = data.get("status")
    # Build one harmless edit.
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
    task.contributors = list(data.get("contributors", task.contributors))
    task.feature_title = data.get("feature_title", task.feature_title)

    # Step 6: stop with an error if a focus file does not exist (usually a typo in the task file).
    missing = [p for p in task.focus if p not in files]
    if missing:
        raise SystemExit(f"{path}: focus files not in {task.seed_dir}: {missing}")
    return task


def add_rule(text: str, rule: str) -> str:
    # Add a rule to the "## Rules" section of a contributing guide, and return the new text.
    m = re.search(r"^## Rules\s*$", text, re.M)
    if m:
        nxt = text.find("\n\n## ", m.end())
        if nxt != -1:
            return text[:nxt] + f"\n{rule}" + text[nxt:]
    return text.rstrip("\n") + f"\n{rule}\n"
