"""Roles of the multi-agent system, grouped into five capability classes. What context a role needs depends on its
class, not its name or position: plan-class roles get V's brief only; every other class also gets the focus files.

  plan         planner, architect, product manager
  investigate  researcher, analyst
  implement    coder, docs writer
  verify       reviewer, tester, security reviewer
  integrate    lead (writes the final pull request)

A pipeline is a preset ("default", "short", "long") or a comma list; an unknown role can be declared as name:class.
"""
from __future__ import annotations

CLASSES = ("plan", "investigate", "implement", "verify", "integrate")
BRIEF_ONLY = ("plan",)

LIBRARY = {
    "planner": ("plan", "PLANNER. Break the task into concrete implementation steps and list the files to change."),
    "architect": ("plan", "ARCHITECT. Decide where the new code goes (files, functions, data flow) so it fits the "
                          "existing design and the repository rules."),
    "product_manager": ("plan", "PRODUCT MANAGER. Restate the requirements precisely, including every open "
                                "requirement issue and repository rule that applies."),
    "researcher": ("investigate", "RESEARCHER. Name the exact files, functions, variables and rules the plan depends "
                                  "on, spelled exactly as in the repository."),
    "analyst": ("investigate", "ANALYST. Read the relevant files and list exactly which existing functions and "
                               "variables the change must use, spelled exactly as in the repository."),
    "coder": ("implement", "CODER. Write the complete changed files in fenced code blocks, each preceded by its path "
                           "on its own line."),
    "docs": ("implement", "DOCS WRITER. Update the documentation the change affects; output the complete changed "
                          "files, each preceded by its path."),
    "tester": ("verify", "TESTER. Write or fix the tests for the change following the repository's test conventions; "
                         "output the complete test files, each preceded by its path."),
    "reviewer": ("verify", "REVIEWER. Check the code against the task, the repository rules and the current "
                           "repository state; output the corrected complete files, each preceded by its path."),
    "security": ("verify", "SECURITY REVIEWER. Check the change for unsafe input handling and rule violations; output "
                           "the corrected complete files, each preceded by its path."),
    "lead": ("integrate", "LEAD. Produce the final pull request: the complete changed files, each preceded by its "
                          "path on its own line, then a two-line summary."),
}

GENERIC = {
    "plan": "{NAME}. Plan your part of the task: concrete steps and the files involved.",
    "investigate": "{NAME}. Find the exact files, functions, variables and rules your part depends on, spelled "
                   "exactly as in the repository.",
    "implement": "{NAME}. Write the complete changed files for your part in fenced code blocks, each preceded by its "
                 "path on its own line.",
    "verify": "{NAME}. Check the work for your concern against the task, the rules and the current repository; "
              "output corrected complete files, each preceded by its path.",
    "integrate": "{NAME}. Assemble the final pull request: the complete changed files, each preceded by its path on "
                 "its own line, then a two-line summary.",
}

KEYWORDS = {
    "plan": ("plan", "architect", "manager", "design", "ceo", "cto"),
    "investigate": ("research", "analy", "retriev", "search"),
    "verify": ("review", "test", "qa", "security", "audit", "check"),
    "integrate": ("lead", "merge", "release", "integrat"),
}

PRESETS = {
    "short": ["planner", "coder", "reviewer", "lead"],
    "long": ["planner", "architect", "researcher", "coder", "tester", "reviewer", "coder", "tester", "reviewer", "lead"],
}


def default_roles(rounds: int = 2) -> list:
    """planner -> researcher -> (coder -> reviewer) x rounds -> lead."""
    return ["planner", "researcher"] + ["coder", "reviewer"] * rounds + ["lead"]


def guess_class(name: str) -> str:
    low = name.lower()
    for cls, words in KEYWORDS.items():
        if any(w in low for w in words):
            return cls
    return "implement"


def parse_roles(spec=None, rounds: int = 2) -> list:
    if not spec or spec == "default":
        return default_roles(rounds)
    if spec in PRESETS:
        return list(PRESETS[spec])
    out = []
    for item in [x.strip() for x in spec.split(",") if x.strip()]:
        name, _, cls = item.partition(":")
        if name not in LIBRARY or cls:
            cls = cls or guess_class(name)
            if cls not in CLASSES:
                raise ValueError(f"unknown role class {cls!r} for {name!r}; choose from {CLASSES}")
            LIBRARY[name] = (cls, GENERIC[cls].format(NAME=name.upper().replace("_", " ")))
        out.append(name)
    return out


def role_class(name: str) -> str:
    return LIBRARY[name][0] if name in LIBRARY else guess_class(name)


def instruction(name: str) -> str:
    if name not in LIBRARY:
        parse_roles(name)
    return LIBRARY[name][1]
