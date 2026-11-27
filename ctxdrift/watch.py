"""Live watch mode: follow one MAS run while it happens.

For every subagent the watcher records what changed in the repository since the previous subagent (the
contributors' commits, issues and PRs), what V delivered and why (count / time / correction trigger), what the
output check caught, the retention score against ground truth, and an excerpt of the output. It writes this

  * to the terminal (one line per subagent),
  * to a Markdown transcript, runs/<timestamp>/watch/<scenario>-<mode>-run<k>.md (in-memory runs too), and
  * on GitHub (--github --watch), as comments on a tracking issue opened for the run, next to the commits,
    issues and PRs the contributors push, so the whole timeline can be read in one place while it runs.

Tracking issues carry WATCH_MARKER, so neither V nor the agents ever treat them as repository facts.
These transcripts are meant as qualitative case studies for the paper (e.g. "a rename landed between the coder and
the reviewer; V told the reviewer; the regular system's reviewer kept the old name").
"""
from __future__ import annotations
import threading
from pathlib import Path


def _event_line(e: dict) -> str:
    who = f" ({e['author']})" if e.get("author") else ""
    k = e["kind"]
    if k == "commit":
        return f"commit: {e.get('message', '')}{who}"
    if k == "issue_open":
        return f"issue #{e['number']} opened: {e.get('title', '')}{who}"
    if k == "issue_close":
        return f"issue #{e['number']} closed: {e.get('title', '')}"
    if k == "pr_open":
        return f"PR #{e['number']} opened: {e.get('title', '')}{who}"
    if k == "pr_merge":
        return f"PR #{e['number']} merged: {e.get('title', '')}"
    if k == "pr_close":
        return f"PR #{e['number']} closed: {e.get('title', '')}"
    return k


class Watcher:
    def __init__(self, repo, task, scenario, mode, run, out_dir=None, github=False):
        self.repo, self.task, self.scenario, self.mode, self.run = repo, task, scenario, mode, run
        self.github = github and hasattr(repo, "open_tracking_issue")
        self.issue = None
        self.pending = []                      # repository events since the previous subagent
        self.lock = threading.Lock()
        self.lines = []
        self.path = None
        if out_dir:
            d = Path(out_dir) / "watch"
            d.mkdir(parents=True, exist_ok=True)
            self.path = d / f"{scenario}-{mode}-run{run}.md"
        repo.subscribe(self._on_event)

    # --- repository events (the contributors) ----------------------------------------------------
    def _on_event(self, e):
        if e.get("author") in ("taskbox-mas",):
            return
        with self.lock:
            self.pending.append(e)

    # --- the MAS --------------------------------------------------------------------------------
    def __call__(self, event, data):
        getattr(self, "_" + event)(data)

    def _start(self, d):
        title = f"ctxdrift live run: {self.task.name} | {self.scenario} | mode={self.mode} | run {self.run}"
        body = (f"**Task:** {d['task']}\n\n**Subagents:** {' -> '.join(d['roles'])}\n\n"
                f"**Mode:** `{self.mode}`  **Scenario:** `{self.scenario}`\n\n"
                "One comment per subagent: repository changes since the previous subagent, what the source of truth V "
                "delivered, what the output check caught, and the retention score against ground truth.")
        self._write(f"# {title}\n\n{body}\n")
        if self.github:
            self.issue = self.repo.open_tracking_issue(title, body)
            print(f"[watch] tracking issue: {self.repo.url}/issues/{self.issue}")

    def _stage(self, r):
        with self.lock:
            events, self.pending = self.pending, []
        retained = 1 - r["info_loss"]
        head = (f"{r['hop']}/{r['of']} {r['role']} ({r['role_class']}) | retained {retained:.2f} | "
                f"unseen relevant changes {r['unseen_relevant']} | prompt {r['prompt_tokens']} tok")
        sync = (f"V refreshed this subagent (trigger: {r['trigger']})" if r["refreshed"] else
                "no V update delivered" if self.mode not in ("none", "full") else
                "re-read the whole repository" if self.mode == "full" else "no synchronization (regular system)")
        print(f"[watch] {head} | {sync}" + (f" | {len(events)} repo change(s)" if events else ""))
        md = [f"## {head}", ""]
        md += ["**Repository changes since the previous subagent:**"] + ([f"- {_event_line(e)}" for e in events] or ["- none"])
        md += ["", f"**Synchronization:** {sync}."]
        if r.get("updates"):
            md += ["", "<details><summary>What V delivered</summary>", "", "```", r["updates"].strip()[:3000], "```", "</details>"]
        if r.get("divergent"):
            md += ["", "**Output check (code, against V):**"] + [f"- {t}" for t in r["divergent"][:8]]
        if r.get("code_fixes"):
            md.append(f"- {r['code_fixes']} stale name(s) fixed by code")
        if r.get("failed_facts") or r.get("stale_mentions"):
            md += ["", f"**Ground truth check:** missing facts: {', '.join(r['failed_facts']) or 'none'}; "
                       f"stale names used: {', '.join(r['stale_mentions']) or 'none'}"]
        md += ["", "<details><summary>Output excerpt</summary>", "", "```", (r.get("text") or "")[:2500], "```", "</details>", ""]
        text = "\n".join(md)
        self._write(text)
        if self.issue:
            self.repo.comment(self.issue, text[:60000])

    def _end(self, d):
        rows = d["rows"]
        avg = sum(1 - r["info_loss"] for r in rows) / max(1, len(rows))
        text = (f"## Done\n\nMean retained {avg:.2f}, final subagent {1 - rows[-1]['info_loss']:.2f}, "
                f"{sum(r['prompt_tokens'] for r in rows)} prompt tokens over {len(rows)} subagents.\n")
        self._write(text)
        if self.issue:
            self.repo.comment(self.issue, text)

    def pull_request(self, number, merged, tests_pass, ci=None):
        """Called by run_one after the MAS's PR is opened (and merged, if auto-merge is on)."""
        link = f"{self.repo.url}/pull/{number}" if self.github else f"#{number}"
        text = (f"## The MAS's pull request: {link}\n\nmerged: {merged}, tests: {tests_pass}"
                + (f", CI first pass: {ci.get('first_pass')}" if ci else "") + "\n")
        self._write(text)
        print(f"[watch] PR {link} merged={merged} tests={tests_pass}")
        if self.issue:
            self.repo.comment(self.issue, text)
            self.repo.close_tracking_issue(self.issue)

    def no_pull_request(self):
        text = "## No pull request\n\nNo subagent wrote files in the expected format, so the MAS opened no PR.\n"
        self._write(text)
        print("[watch] no PR (no files in the subagents' answers)")
        if self.issue:
            self.repo.comment(self.issue, text)
            self.repo.close_tracking_issue(self.issue)

    def _write(self, text):
        self.lines.append(text)
        if self.path:
            self.path.write_text("\n".join(self.lines))
