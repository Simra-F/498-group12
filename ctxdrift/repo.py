from __future__ import annotations
import os
import subprocess
import tempfile
import threading
import time

"""
    repo.py serves as a common interface for repository operations shared by both the in-memory repository (used for fast experiments) 
    and the real GitHub repository (implemented in github_modifier/github_repo.py).
    Every write operation in the repository emits and event to the subscribers on the webhook channel, which is what V listens to as the source of truth. 
    The `version` attribute represents the number of events that have occurred so far.
"""

MARKER = "<!-- ctxdrift -->"
WATCH_MARKER = "<!-- ctxdrift-watch -->"      # live-watch tracking issues: a record for people, never a repo fact
TEXT_EXT = (".html", ".js", ".mjs", ".ts", ".css", ".md", ".json", ".txt", ".yml", ".yaml", ".svg", ".py", ".toml",
            ".cfg", ".ini", ".java", ".h", ".hpp", ".hh", ".c", ".cc", ".cpp", ".cxx", ".sh", ".xml", ".gradle",
            ".properties", ".cmake")
TEXT_NAMES = ("LICENSE", ".editorconfig", ".gitignore", ".nojekyll", "Makefile")
# What the agents' repository view shows (source, build and docs files; not CI config, images or licences)
VIEW_EXT = (".js", ".mjs", ".ts", ".html", ".css", ".md", ".json", ".py", ".toml", ".java", ".h", ".hpp", ".hh", ".c",
            ".cc", ".cpp", ".cxx", ".sh", ".cmake", "CMakeLists.txt")


def is_text(path: str) -> bool:
    # Returns True if a path refers to a recognized text file.
    return path.endswith(TEXT_EXT) or os.path.basename(path) in TEXT_NAMES


def clean(body) -> str:
    # Normalizes line endings ("\r\n" -> "\n"), strips internal markers and trims whitespace
    return (body or "").replace(MARKER, "").replace("\r\n", "\n").strip()


def three_way(base, ours, theirs):
    # A three-way merge of files like git does.
    # Returns (merged_text, ok). None = file absent. 
    # If git is not available, only non-overlapping whole-file changes merge.
    # Used to merge PRs in LocalRepo and to merge changes from the base repo into the agent's view of the repo.

    if ours == theirs or theirs == base: # same changes or theirs unchanged: take ours
        return ours, True
    if ours == base: # ours unchanged: take theirs
        return theirs, True
    if base is None or ours is None or theirs is None: # one of the three is absent: add/add or delete/modify conflict
        return None, False
    try:
        # Use git merge-file to do a three-way merge. 
        # It returns a non-zero exit code if there are conflicts.
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for name, text in (("ours", ours), ("base", base), ("theirs", theirs)):
                paths.append(os.path.join(d, name))
                with open(paths[-1], "w") as f:
                    f.write(text)
            r = subprocess.run(["git", "merge-file", "-p", *paths], capture_output=True, text=True)
            return r.stdout, r.returncode == 0
    except OSError: # git not available: only non-overlapping whole-file changes merge
        return None, False


def proposed_names(base: dict, changes: dict) -> tuple:
    # We take the base files and the proposed changes, and extract the public symbols from both.
    # Returns (added, removed) public symbols when `changes` are applied on top of `base` (same files only).
    from .symbols import extract
    before = extract({p: base.get(p) or "" for p in changes})
    after = extract({p: t or "" for p, t in changes.items()})
    return tuple(sorted(set(after) - set(before))), tuple(sorted(set(before) - set(after)))


class BaseRepo:
    def __init__(self):
        self.events: list[dict] = []
        self._subs = []
        self.lock = threading.RLock()

    @property
    def version(self) -> int:
        return len(self.events)

    def subscribe(self, fn):
        self._subs.append(fn)

    def _emit(self, **event):
        # Emit an event to all subscribers. 
        # The event is a dictionary with arbitrary keys, but it will always include 'version' and 'time'.
        with self.lock:
            # Add version and time to the event, then append it to the events list and notify subscribers.
            event.update(version=len(self.events) + 1, time=time.time())
            self.events.append(event)
            subs = list(self._subs)
        for fn in subs:
            fn(event)

    # implemented by subclasses: files(), issues(), prs(), pr_names(), checkpoint(), commit(), open_issue(),
    # close_issue(), comment(), open_pr(), merge_pr(), close_pr()

    def poll(self):
        # Returns a list of events that have occurred since the last poll. In-memory repos have none.
        return []

    def comment(self, number, body):
        # Returns a comment on an issue or PR. In-memory repos print nothing.
        pass

    def digest(self, max_chars: int = 12000, focus=()) -> str:
        # Returns a text representation of the repo, including metadata and file contents, with focus files first.
        # A real agent retrieves the files relevant to its task; everything else only if the budget allows.

        # Format of the digest:
        # FILES: <list of files>
        # RECENT COMMITS:
        #   - <commit message> (<author>)
        # OPEN ISSUES:
        #   #<issue number> <issue title>: <issue body>
        # OPEN PULL REQUESTS (not merged):
        #   #<PR number> <PR title> 

        files = self.files()
        issues = [i for i in self.issues() if i["state"] == "open"]
        prs = [p for p in self.prs() if p["state"] == "open"]
        commits = [e for e in self.events if e["kind"] == "commit"][-5:]
        text = "FILES: " + ", ".join(sorted(files))
        text += "\nRECENT COMMITS:\n" + ("\n".join(f"  - {c['message']} ({c.get('author', '?')})" for c in reversed(commits)) or "  (none)")
        text += "\nOPEN ISSUES:\n" + ("\n".join(f"  #{i['number']} {i['title']}: {clean(i['body'])}" for i in issues) or "  (none)")
        text += "\nOPEN PULL REQUESTS (not merged):\n" + ("\n".join(f"  #{p['number']} {p['title']}" for p in prs) or "  (none)")
        order = [p for p in focus if p in files] + sorted(p for p in files if p not in focus)
        for path in order:
            if not path.endswith(VIEW_EXT) or path.startswith(".github/"):
                continue
            block = f"\n\n--- {path} ---\n{files[path]}"
            if len(text) + len(block) > max_chars:
                text += f"\n\n--- {path} --- (not shown)"
                continue
            text += block
        return text


class LocalRepo(BaseRepo):
    # This is an in-memory stand-in for GitHub with the same API (issues and PRs share one number sequence).

    def __init__(self, files: dict):
        super().__init__()
        self._files = dict(files)
        self._issues: list[dict] = []
        self._prs: list[dict] = []

    def files(self):
        with self.lock:
            return dict(self._files)

    def checkpoint(self):
        # What a PR is based on (GitHub: a commit sha; here: a copy of the files).
        return self.files()

    def issues(self):
        with self.lock:
            return [dict(i) for i in self._issues]

    def prs(self):
        with self.lock:
            return [{"number": p["number"], "title": p["title"], "state": p["state"], "body": p["body"]} for p in self._prs]

    def pr_names(self, number) -> tuple:
        # (names the PR adds, names it removes) among the public symbols of the files it changes.
        with self.lock:
            pr = next((p for p in self._prs if p["number"] == number), None)
        if pr is None:
            return (), ()
        return proposed_names({p: t for p, t in pr["base"].items() if t is not None}, pr["changes"])

    def _next_number(self):
        # Returns the next issue/PR number (1-based, shared between issues and PRs).
        return len(self._issues) + len(self._prs) + 1

    def _apply(self, changes):
        # Apply changes to the files. `changes` is a dict of {path: content}, where content=None means delete.
        for path, content in changes.items():
            if content is None:
                self._files.pop(path, None)
            else:
                self._files[path] = content

    def commit(self, message, changes, author="maintainer-bot"):
        # Apply changes to the files and emit a commit event. `changes` is a dict of {path: content}, where content=None means delete.
        with self.lock:
            self._apply(changes)
        self._emit(kind="commit", message=message, changes=dict(changes), author=author)

    def open_issue(self, title, body, author="maintainer-bot"):
        # Open a new issue and emit an event. Returns the issue number.
        with self.lock:
            n = self._next_number()
            self._issues.append({"number": n, "title": title, "body": body, "state": "open"})
        self._emit(kind="issue_open", number=n, title=title, body=body, author=author)
        return n

    def close_issue(self, number):
        # Close an issue and emit an event. The issue must exist and be open.
        with self.lock:
            issue = next(i for i in self._issues if i["number"] == number)
            issue["state"] = "closed"
        self._emit(kind="issue_close", number=number, title=issue["title"], body=issue["body"])

    def open_pr(self, title, body, changes, author="maintainer-bot", base=None):
        # Open a new pull request and emit an event. Returns the PR number.
        with self.lock:
            n = self._next_number()
            base_files = base if base is not None else self._files
            self._prs.append({"number": n, "title": title, "body": body, "state": "open", "changes": dict(changes),
                              "base": {p: base_files.get(p) for p in changes}})
        self._emit(kind="pr_open", number=n, title=title, author=author, body=body, names=self.pr_names(n))
        return n

    def merge_pr(self, number) -> bool:
        # Try to merge a pull request.
        # Does a three-way merge of every file (base = what the PR was written against). Returns False on any conflict.
        with self.lock:
            pr = next(p for p in self._prs if p["number"] == number)
            if pr["state"] != "open":
                return False
            merged = {}
            for path, ours in pr["changes"].items():
                text, ok = three_way(pr["base"][path], ours, self._files.get(path))
                if not ok:
                    return False
                merged[path] = text
            self._apply(merged)
            pr["state"] = "merged"
        self._emit(kind="pr_merge", number=number, title=pr["title"], changes=merged)
        return True

    def close_pr(self, number):
        # Close a pull request without merging. The PR must exist and be open.
        with self.lock:
            pr = next(p for p in self._prs if p["number"] == number)
            pr["state"] = "closed"
        self._emit(kind="pr_close", number=number, title=pr["title"])
