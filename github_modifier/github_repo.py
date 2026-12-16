"""The real GitHub repository, behind the same interface as ctxdrift.repo.LocalRepo.
Writes go through the Git Data API (one atomic commit per change), so GitHub Pages redeploys on every commit.
Live watch mode adds: a tracking issue the MAS comments on after every subagent, and polling (`poll()`) that turns
changes made by anyone else (a person on github.com) into events, so V hears about them like a webhook would.
Token: $GITHUB_TOKEN, else `gh auth token`."""
from __future__ import annotations
import base64
import os
import subprocess
import uuid

import requests

from ctxdrift.repo import MARKER, WATCH_MARKER, BaseRepo, clean, is_text, proposed_names
from ctxdrift.symbols import extract


def _gh_token():
    try:
        return subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        raise SystemExit("No GitHub token: set GITHUB_TOKEN or run `gh auth login`.")


class GitHubRepo(BaseRepo):
    def __init__(self, full_name: str, branch: str = "main", token: str | None = None):
        super().__init__()
        self.full_name, self.branch = full_name, branch
        self.api = f"https://api.github.com/repos/{full_name}"
        self.s = requests.Session()
        self.s.headers.update({"Authorization": f"Bearer {token or os.getenv('GITHUB_TOKEN') or _gh_token()}",
                               "Accept": "application/vnd.github+json"})
        self._blobs: dict = {}   # blob sha -> text (so re-reading the repo only downloads changed files)
        self._pr_names: dict = {}
        self._expected = None    # live watch: what main should look like given our own writes (for poll())
        self._known_issues: dict = {}
        self._known_prs: dict = {}

    @property
    def url(self):
        return f"https://github.com/{self.full_name}"

    @property
    def pages_url(self):
        owner, name = self.full_name.split("/")
        return f"https://{owner.lower()}.github.io/{name}/"

    def _req(self, method, path, ok=(200, 201, 204), **kw):
        r = self.s.request(method, self.api + path, timeout=60, **kw)
        if r.status_code not in ok:
            raise RuntimeError(f"GitHub {method} {path} -> {r.status_code}: {r.text[:300]}")
        return r.json() if r.content else {}

    # --- reads --------------------------------------------------------------------------------
    def _head(self, branch):
        return self._req("GET", f"/git/ref/heads/{branch}")["object"]["sha"]

    def files(self):
        tree = self._req("GET", f"/git/trees/{self.branch}", params={"recursive": "1"})["tree"]
        out = {}
        for t in tree:
            if t["type"] != "blob" or not is_text(t["path"]):
                continue
            if t["sha"] not in self._blobs:
                b = self._req("GET", f"/git/blobs/{t['sha']}")
                self._blobs[t["sha"]] = base64.b64decode(b["content"]).decode("utf-8", "replace")
            out[t["path"]] = self._blobs[t["sha"]]
        return out

    def issues(self):
        items = self._req("GET", "/issues", params={"state": "all", "per_page": 100})
        # reason: GitHub's state_reason ("completed" / "not_planned"), so a finished issue is not treated as withdrawn
        return [{"number": i["number"], "title": i["title"], "body": clean(i.get("body")), "state": i["state"],
                 "reason": i.get("state_reason")}
                for i in items if "pull_request" not in i and WATCH_MARKER not in (i.get("body") or "")]

    def prs(self):
        items = self._req("GET", "/pulls", params={"state": "all", "per_page": 100})
        return [{"number": p["number"], "title": p["title"], "state": "merged" if p.get("merged_at") else p["state"],
                 "body": clean(p.get("body"))} for p in items]

    def pr_names(self, number) -> tuple:
        """(added, removed) public symbols, read from the PR's diff (cached: a PR's content rarely changes)."""
        if number not in self._pr_names:
            added, removed = {}, {}
            for f in self._req("GET", f"/pulls/{number}/files", params={"per_page": 100}):
                lines = (f.get("patch") or "").splitlines()
                added[f["filename"]] = "\n".join(l[1:] for l in lines if l.startswith("+") and not l.startswith("+++"))
                removed[f["filename"]] = "\n".join(l[1:] for l in lines if l.startswith("-") and not l.startswith("---"))
            plus, minus = set(extract(added)), set(extract(removed))
            self._pr_names[number] = (tuple(sorted(plus - minus)), tuple(sorted(minus - plus)))
        return self._pr_names[number]

    # --- writes -------------------------------------------------------------------------------
    def checkpoint(self):
        """The commit a PR is based on."""
        return self._head(self.branch)

    def _commit(self, branch, message, changes, base=True, author=None, parent=None):
        head = parent or self._head(branch)
        entries = [{"path": p, "mode": "100644", "type": "blob", **({"sha": None} if c is None else {"content": c})}
                   for p, c in changes.items()]
        body = {"tree": entries}
        if base:
            body["base_tree"] = self._req("GET", f"/git/commits/{head}")["tree"]["sha"]
        tree = self._req("POST", "/git/trees", json=body)["sha"]
        body = {"message": message, "tree": tree, "parents": [head]}
        if author:   # contributor persona as the commit author (example.com: reserved, reaches nobody)
            body["author"] = {"name": author, "email": f"{author}@users.noreply.example.com"}
        sha = self._req("POST", "/git/commits", json=body)["sha"]
        self._req("PATCH", f"/git/refs/heads/{branch}", json={"sha": sha})
        return sha

    def commit(self, message, changes, author="maintainer-bot"):
        with self.lock:
            sha = self._commit(self.branch, message, changes, author=author)
            if self._expected is not None:
                self._expected.update({p: c for p, c in changes.items() if c is not None})
                for p in [p for p, c in changes.items() if c is None]:
                    self._expected.pop(p, None)
        self._emit(kind="commit", message=message, changes=dict(changes), author=author, sha=sha[:7])

    def open_issue(self, title, body, author="maintainer-bot"):
        j = self._req("POST", "/issues", json={"title": title, "body": f"{body}\n\n(by {author})\n{MARKER}"})
        self._known_issues[j["number"]] = "open"
        self._emit(kind="issue_open", number=j["number"], title=title, body=clean(j["body"]), author=author)
        return j["number"]

    def close_issue(self, number):
        j = self._req("PATCH", f"/issues/{number}", json={"state": "closed"})
        self._known_issues[number] = "closed"
        self._emit(kind="issue_close", number=number, title=j["title"], body=clean(j.get("body")))

    def comment(self, number, body):
        self._req("POST", f"/issues/{number}/comments", json={"body": body})

    def open_tracking_issue(self, title, body) -> int:
        """Live watch: an issue that records one MAS run (not a repo fact: V and the agents never see it)."""
        j = self._req("POST", "/issues", json={"title": title, "body": f"{body}\n\n{WATCH_MARKER}"})
        return j["number"]

    def close_tracking_issue(self, number):
        self._req("PATCH", f"/issues/{number}", json={"state": "closed"})

    def open_pr(self, title, body, changes, author="maintainer-bot", base=None):
        """base = the commit the changes were written against (so GitHub does a real three-way merge)."""
        branch = f"ctxdrift/{uuid.uuid4().hex[:8]}"
        with self.lock:
            start = base or self._head(self.branch)
            self._req("POST", "/git/refs", json={"ref": f"refs/heads/{branch}", "sha": start})
            self._commit(branch, title, changes, author=author)
        j = self._req("POST", "/pulls", json={"title": title, "head": branch, "base": self.branch,
                                              "body": f"{body}\n\n(by {author})\n{MARKER}"})
        names = proposed_names(self._files_at(start, changes), changes)
        self._pr_names[j["number"]] = names
        self._known_prs[j["number"]] = "open"
        self._emit(kind="pr_open", number=j["number"], title=title, author=author, url=j["html_url"], body=body, names=names)
        return j["number"]

    def _files_at(self, sha, paths):
        """Contents of `paths` at commit `sha` (None if absent)."""
        tree = {t["path"]: t["sha"] for t in self._req("GET", f"/git/trees/{sha}", params={"recursive": "1"})["tree"]
                if t["type"] == "blob"}
        out = {}
        for p in paths:
            if p in tree:
                if tree[p] not in self._blobs:
                    b = self._req("GET", f"/git/blobs/{tree[p]}")
                    self._blobs[tree[p]] = base64.b64decode(b["content"]).decode("utf-8", "replace")
                out[p] = self._blobs[tree[p]]
        return out

    def merge_pr(self, number) -> bool:
        with self.lock:
            r = self.s.put(f"{self.api}/pulls/{number}/merge", json={"merge_method": "squash"}, timeout=60)
        if r.status_code != 200:
            return False            # merge conflict / not mergeable
        title = self._req("GET", f"/pulls/{number}")["title"]
        self._known_prs[number] = "merged"
        if self._expected is not None:
            self._expected = self.files()
        self._emit(kind="pr_merge", number=number, title=title, changes=None)   # V re-reads the repo
        return True

    def close_pr(self, number):
        j = self._req("PATCH", f"/pulls/{number}", json={"state": "closed"})
        self._known_prs[number] = "closed"
        self._emit(kind="pr_close", number=number, title=j["title"])

    # --- live watch: changes made by anyone else --------------------------------------------------
    def start_watch(self):
        """Remember the current state; from now on poll() reports anything this tool did not do."""
        self._expected = self.files()
        self._known_issues = {i["number"]: i["state"] for i in self.issues()}
        self._known_prs = {p["number"]: p["state"] for p in self.prs()}

    def poll(self) -> list:
        """Emit events for external changes since the last poll (what a webhook would deliver). Returns them."""
        if self._expected is None:
            return []
        found = []
        with self.lock:
            files = self.files()
            changed = {p: files.get(p) for p in set(files) | set(self._expected) if files.get(p) != self._expected.get(p)}
            self._expected = files
        if changed:
            found.append(dict(kind="commit", message=f"external change to {', '.join(sorted(changed)[:3])}",
                              changes=changed, author="external"))
        for i in self.issues():
            if self._known_issues.get(i["number"]) != i["state"]:
                self._known_issues[i["number"]] = i["state"]
                found.append(dict(kind="issue_open" if i["state"] == "open" else "issue_close", number=i["number"],
                                  title=i["title"], body=i["body"], author="external"))
        for pr in self.prs():
            if self._known_prs.get(pr["number"]) != pr["state"]:
                self._known_prs[pr["number"]] = pr["state"]
                kind = {"open": "pr_open", "merged": "pr_merge", "closed": "pr_close"}[pr["state"]]
                found.append(dict(kind=kind, number=pr["number"], title=pr["title"], body=pr["body"], author="external",
                                  **({"changes": None} if kind == "pr_merge" else {})))
        for e in found:
            self._emit(**e)
        return found

    def reset(self, seed_files: dict, label: str = "seed"):
        """Restore main to the seed files with one normal (non-force) commit, close everything this tool opened
        and delete its branches. Run before each experiment run so every run starts from the same state.
        Live-watch tracking issues stay open: they are the record of earlier runs."""
        with self.lock:
            self._commit(self.branch, f"reset: restore {label} state (ctxdrift)", seed_files, base=False)
        for item in self._req("GET", "/issues", params={"state": "open", "per_page": 100}):
            if MARKER in (item.get("body") or ""):
                self._req("PATCH", f"/issues/{item['number']}", json={"state": "closed"})
        for pr in self._req("GET", "/pulls", params={"state": "all", "per_page": 100}):
            ref = pr["head"]["ref"]
            if ref.startswith("ctxdrift/"):
                self._req("DELETE", f"/git/refs/heads/{ref}", ok=(204, 404, 422))
        self.events.clear()
