from __future__ import annotations

"""
There are five classes of roles in our swe multi-agent system: plan, investigate, implement, verify, integrate. 
Each class has a set of instructions and context requirements for the subagents that take on those roles. 

Most roles in multi-agent software-engineering systems (MetaGPT: product manager, architect, engineer, QA;
ChatDev: CEO, CTO, programmer, reviewer, tester) fall into one of five classes, and what context a subagent needs
depends on its class, not on its name or position in the pipeline:

  plan         planner, architect, product manager   decides what to do         -> V's code-built brief is enough
  investigate  researcher, analyst                   finds what the plan uses   -> brief + the code it investigates
  implement    coder, docs writer                    writes files               -> full focus files + V's updates
  verify       reviewer, tester, security reviewer   checks and fixes files     -> full focus files + V's updates
  integrate    lead                                  assembles the final PR     -> everything, strictest checks

Beyond the above mentioned classes, there are other roles that can be added to the library: lean and lean2.
Lean and lean2 are used to test the effect of giving subagents less context. The lean modes use the class to decide 
who gets only V's brief (lean: plan + investigate; lean2: plan). Measured on qwen2.5:7b/14b, investigate-class
roles lost facts when given the brief alone, which is why lean2 gives them code. 

A pipeline is a list of role names: a preset ("default", "short", "long") or a comma list. A role that is not in
the library can be declared as name:class, e.g. "planner,data_engineer:implement,reviewer,lead".
"""

CLASSES = ("plan", "investigate", "implement", "verify", "integrate")

LIBRARY = {
    "planner": (
        "plan",
        "PLANNER. Break the task into concrete implementation steps and list the files to change.",
    ),
    "architect": (
        "plan",
        "ARCHITECT. Decide where the new code goes (files, functions, data flow) so it fits the existing "
        "design and the repository rules.",
    ),
    "product_manager": (
        "plan",
        "PRODUCT MANAGER. Restate the requirements precisely, including every open requirement issue "
        "and repository rule that applies.",
    ),
    "researcher": (
        "investigate",
        "RESEARCHER. Name the exact files, functions, variables and rules the plan depends on, "
        "spelled exactly as in the repository.",
    ),
    "analyst": (
        "investigate",
        "ANALYST. Read the relevant files and list exactly which existing functions and variables the "
        "change must use, spelled exactly as in the repository.",
    ),
    "coder": (
        "implement",
        "CODER. Write the complete changed files in fenced code blocks, each preceded by its path on its own line.",
    ),
    "docs": (
        "implement",
        "DOCS WRITER. Update the documentation the change affects; output the complete changed files, each "
        "preceded by its path.",
    ),
    "tester": (
        "verify",
        "TESTER. Write or fix the tests for the change following the repository's test conventions; output "
        "the complete test files, each preceded by its path.",
    ),
    "reviewer": (
        "verify",
        "REVIEWER. Check the code against the task, the repository rules and the current repository state; "
        "output the corrected complete files, each preceded by its path.",
    ),
    "security": (
        "verify",
        "SECURITY REVIEWER. Check the change for unsafe input handling and rule violations; output the "
        "corrected complete files, each preceded by its path.",
    ),
    "lead": (
        "integrate",
        "LEAD. Produce the final pull request: the complete changed files, each preceded by its path on its "
        "own line, then a two-line summary.",
    ),
}

GENERIC = {  # instructions for roles declared as name:class
    "plan": "{NAME}. Plan your part of the task: concrete steps and the files involved.",
    "investigate": (
        "{NAME}. Find the exact files, functions, variables and rules your part depends on, "
        "spelled exactly as in the repository."
    ),
    "implement": (
        "{NAME}. Write the complete changed files for your part in fenced code blocks, each "
        "preceded by its path on its own line."
    ),
    "verify": (
        "{NAME}. Check the work for your concern against the task, the rules and the current "
        "repository; output corrected complete files, each preceded by its path."
    ),
    "integrate": (
        "{NAME}. Assemble the final pull request: the complete changed files, each preceded by "
        "its path on its own line, then a two-line summary."
    ),
}

KEYWORDS = {
    "plan": ("plan", "architect", "manager", "design", "ceo", "cto"),
    "investigate": ("research", "analy", "retriev", "search"),
    "verify": ("review", "test", "qa", "security", "audit", "check"),
    "integrate": ("lead", "merge", "release", "integrat"),
}

PRESETS = {
    "short": ["planner", "coder", "reviewer", "lead"],
    "long": [
        "planner",
        "architect",
        "researcher",
        "coder",
        "tester",
        "reviewer",
        "coder",
        "tester",
        "reviewer",
        "lead",
    ],
}


def default_roles(rounds: int = 2) -> list:
    # The pipeline that is used in all experiments so far: 
    #   planner -> researcher -> (coder -> reviewer) x rounds -> lead.
    return ["planner", "researcher"] + ["coder", "reviewer"] * rounds + ["lead"]


def guess_class(name: str) -> str:
    # Guess the class of a role based on its name. If unknown, return "implement" (the most context).
    low = name.lower()
    for cls, words in KEYWORDS.items():
        if any(w in low for w in words):
            return cls
    return "implement"


def parse_roles(spec=None, rounds: int = 2) -> list:
    # Parse a role specification into a list of role names.
    # 'default' | 'short' | 'long' | 'a,b:class,c' -> list of role names (unknown roles are registered).
    if not spec or spec == "default":
        return default_roles(rounds)
    if spec in PRESETS:
        return list(PRESETS[spec])

    out = []
    for item in [x.strip() for x in spec.split(",") if x.strip()]:
        # Parse a role name, optionally with a class (name:class). Register unknown roles in the library.
        name, _, cls = item.partition(":")
        if name not in LIBRARY or cls:
            cls = cls or guess_class(name)
            if cls not in CLASSES:
                raise ValueError(f"unknown role class {cls!r} for {name!r}; choose from {CLASSES}")
            LIBRARY[name] = (cls, GENERIC[cls].format(NAME=name.upper().replace("_", " ")))
        out.append(name)
    return out


def role_class(name: str) -> str:
    # Return the class of a role. If unknown, register it in the library with a guessed class.
    return LIBRARY[name][0] if name in LIBRARY else guess_class(name)


def instruction(name: str) -> str:
    # Return the instructions for a role. If unknown, register it in the library with a guessed class.
    if name not in LIBRARY:
        parse_roles(name)
    return LIBRARY[name][1]
