"""The same multi-agent system built with LangGraph and with LangChain, the way their docs and tutorials build one
(the "default" setup), so the manual pipeline (pipeline.run_chain) can be compared with real frameworks.

Core problem: while one or more people keep changing the repository, a multi-agent system building ONE feature
must keep up. Every engine runs the same roles in the same order on the same model, and returns the same per-stage
rows as run_chain, so statistics/analyze.py and statistics/compare.py work unchanged.

What "default" means here (what both frameworks do out of the box):
  * one SHARED message history: every agent sees the task + repository message and every earlier agent's answer
    (run_chain only passes the previous stage's answer);
  * the role instruction is the agent's system prompt (so it comes first, before the shared history).

How the source of truth V gets in (modes hybrid / lean2; none and full use no V):
  langgraph  a StateGraph with three nodes per stage: sync (V's staleness check, rewrites the shared task+repo
             message in place by its id), agent (the model call), check (V's output check: stale names are fixed in
             the stored answer by replacing that message by id; a divergent answer is removed and the agent re-run
             through a conditional edge).
  langchain  one create_agent per role, chained over the shared history. V is middleware (wrap_model_call): it
             gives the model the current task+repo view, then checks the answer, fixes stale names or calls the
             model once more with V's corrections before the answer is stored.
  none       no V hook at all (pure framework default). full: the hook only re-reads the repository every stage.
  aware      the V-aware setup (same as the manual pipeline's mode aware, ledger.py): every agent sees what the
             earlier stages did, brought up to date with V; the role comes last after one constant system prompt.
             The framework still keeps its history; V decides what the model is shown from it.

Both engines talk to the model through ChatBridge, a LangChain chat model that wraps ctxdrift.llm.LLM, so every
backend (vllm, ollama, llamacpp, mock, sim) works and token / cache counts are measured exactly like run_chain's.
Requires:  pip install -r requirements-frameworks.txt   (langgraph, langchain; Python >= 3.10)
"""
from __future__ import annotations
import time
from typing import Any

from .ledger import AWARE_TAIL, Aware
from .llm import THINK
from .pipeline import BRIEF_ONLY, FACTS_TAIL, RERUN_ANY, SYSTEM, _fix_names, _lcp, parse_files, stages
from .roles import instruction, role_class
from .source_of_truth import SourceOfTruth, render_updates
from .tracker import evaluate

ENGINES = ("manual", "langgraph", "langchain")
FRAMEWORK_MODES = ("none", "full", "hybrid", "lean2", "aware")
PARITY_MODES = ("none", "full", "hybrid", "lean2", "aware")   # score exactly like the manual pipeline on mock
LEAN_VIEW = ("lean2", "aware")
HEAD = "ctxdrift-task-repo"          # id of the shared task + repository message (replaced in place by V)


def require_frameworks(engine):
    try:
        if engine == "langgraph":
            import langgraph  # noqa: F401
        import langchain_core  # noqa: F401
        if engine == "langchain":
            import langchain.agents  # noqa: F401
    except ImportError as e:
        raise SystemExit(f"--engine {engine} needs LangGraph/LangChain (Python >= 3.10): "
                         f"pip install -r requirements-frameworks.txt  ({e})")


# --- measurement: every model call of a stage -----------------------------------------------------------------
class Meter:
    """Counts what run_chain counts per stage: prompt/completion tokens, server-reported cached tokens, seconds and
    the tokens a prefix cache would have to recompute (prompt minus its common prefix with the previous prompt)."""

    def __init__(self, llm):
        self.llm, self.prev = llm, ""
        self.reset()

    def reset(self):
        self.st = {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": None, "seconds": 0.0,
                   "recomputed": 0, "calls": 0, "tool_calls": 0}

    def record(self, messages, p, c, cached, seconds):
        text = "\n".join(f"{m['role']}: {m['content']}" for m in messages)
        self.st["recomputed"] += (len(text) - _lcp(text, self.prev)) // 4
        self.prev = text
        self.st["prompt_tokens"] += p
        self.st["completion_tokens"] += c
        self.st["seconds"] += seconds
        self.st["calls"] += 1
        if cached is not None:
            self.st["cached_tokens"] = (self.st["cached_tokens"] or 0) + cached

    def take(self) -> dict:
        st = self.st
        self.reset()
        return st


def _role_of(m) -> str:
    return {"system": "system", "human": "user", "ai": "assistant", "tool": "tool"}.get(m.type, "user")


def _text(m) -> str:
    return m.content if isinstance(m.content, str) else m.text


def make_chat_model(llm, meter):
    """A LangChain chat model on top of ctxdrift.llm.LLM (so no provider-specific client is needed)."""
    from langchain_core.language_models.chat_models import BaseChatModel
    from langchain_core.messages import AIMessage
    from langchain_core.outputs import ChatGeneration, ChatResult

    class ChatBridge(BaseChatModel):
        model_config = {"arbitrary_types_allowed": True}
        llm: Any
        meter: Any

        @property
        def _llm_type(self) -> str:
            return f"ctxdrift-{self.llm.backend}"

        def bind_tools(self, tools, **kwargs):          # the agents here use no tools
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            dicts = [{"role": _role_of(m), "content": _text(m)} for m in messages]
            t0 = time.time()
            msg, p, c, cached = self.llm._call(dicts, None)
            self.meter.record(dicts, p, c, cached, time.time() - t0)
            text = THINK.sub("", msg.get("content") or "").strip()
            ai = AIMessage(content=text, usage_metadata={"input_tokens": p, "output_tokens": c, "total_tokens": p + c})
            return ChatResult(generations=[ChatGeneration(message=ai)])

    return ChatBridge(llm=llm, meter=meter)


# --- V and the per-stage bookkeeping, shared by both engines --------------------------------------------------
class Guard:
    """run_chain's V logic for the modes none / full / hybrid / lean2, split into begin (before the agent),
    check (after it) and end (score the stage), so a framework can call it from its own hooks."""

    def __init__(self, llm, meter, repo, task, truth, keywords, focus, mode, s, t_max, clock, lockstep, roles,
                 system, rules_file, poll, engine, reconcile_every=3, drift_threshold=0, behavior_check=False,
                 label_fallback=True):
        if mode not in FRAMEWORK_MODES:
            raise ValueError(f"engine {engine} supports modes {FRAMEWORK_MODES}, not {mode!r}")
        self.llm, self.meter, self.repo, self.task, self.truth = llm, meter, repo, task, truth
        self.mode, self.s, self.t_max, self.clock, self.lockstep = mode, s, t_max, clock, lockstep
        self.system, self.poll, self.engine = system, poll, engine
        self.reconcile_every, self.drift_threshold = reconcile_every, drift_threshold
        self.hop = 0
        if lockstep:
            self.clock_fn, self.to_calls = (lambda: self.hop), (lambda dt: dt)
        else:
            self.clock_fn = time.time
            self.to_calls = lambda dt: dt / (clock.hop_seconds if clock else 20.0)
        self.v = SourceOfTruth(repo, keywords, self.clock_fn, rules_file)
        self.focus = list(focus)
        self.snapshot, self.v0, r0 = repo.digest(focus=self.focus), self.v.version, repo.version
        self.snapshot_files = repo.files()
        self.brief0 = self.v.brief(self.v0, self.snapshot_files) if mode in LEAN_VIEW else ""
        self.synced = (self.v0, r0)
        self.updates, self.context = "", task
        self.rows, self.calls_per_role, self.history_chars = [], {}, 0
        self.aw = Aware(self.v, repo, task, keywords, focus, llm, behavior_check, label_fallback) \
            if mode == "aware" else None
        self.earlier = ""

    def system_prompt(self, role) -> str:
        if self.aw:                                   # constant, so the shared start is cached; the role goes last
            return self.system
        return f"{self.system}\n\n### YOUR ROLE\n{instruction(role)}{FACTS_TAIL}"

    def head(self) -> str:
        log = self.aw.log() if self.aw else ""
        return (f"### TASK\n{self.task}\n\n### REPOSITORY (snapshot at {self.header})\n{self.repo_text}\n\n"
                f"{log}{self.updates}").rstrip() + "\n"

    def role_message(self) -> str:
        """aware: the earlier stages (ledger slice) and then the role, as the last message."""
        return f"{self.earlier}### YOUR ROLE\n{instruction(self.role)}{AWARE_TAIL}\n"

    def begin(self, role) -> str:
        """Before the agent: the modifier's turn (lockstep), V's staleness check, the task + repo view."""
        self.hop += 1
        self.role, self.llm._agent = role, role
        if self.lockstep:
            self.lockstep.step()
        if self.poll:
            self.repo.poll()
        if self.hop % self.reconcile_every == 0:
            self.v.reconcile()
        v, refreshed, trigger = self.v, False, ""
        if self.mode == "full":
            self.repo_text = self.repo.digest(focus=self.focus)
            self.synced, self.header = (v.version, self.repo.version), f"v{v.version}"
        else:
            self.repo_text, self.header = self.snapshot, f"v{self.v0}"
            if self.mode == "lean2":
                self.repo_text = self.brief0
                if role_class(role) not in BRIEF_ONLY["lean2"]:
                    self.repo_text += "".join(f"\n\n--- {p} ---\n{self.snapshot_files[p]}"
                                              for p in self.focus if p in self.snapshot_files)
            if self.aw:
                self.repo_text, self.header = self.aw.view(role, self.focus), f"v{self.aw.v0}"
            if self.mode in ("hybrid",) + LEAN_VIEW:
                pending = v.relevant(v.diff(self.synced[0]), self.context, self.focus)
                oldest = (v.oldest_pending(self.synced[0], self.context, self.focus)
                          if pending and self.t_max is not None else None)
                if len(pending) > self.s:
                    trigger = "count"
                elif oldest is not None and self.to_calls(self.clock_fn() - oldest) >= self.t_max:
                    trigger = "time"
                if trigger:
                    self.synced, refreshed = (v.version, self.repo.version), True
                    net = v.relevant(v.diff(self.aw.v0 if self.aw else self.v0), self.context, self.focus)
                    self.updates = render_updates(self.task, net, self.v0, v.version) if net else ""
                    if self.aw:                       # bounded notes; re-take the snapshot when they outgrow it
                        p0, self.updates = self.aw.notes(net, self.focus)
                        if self.aw.maybe_rebuild(self.updates, p0, role, self.focus):
                            self.repo_text, self.header = self.aw.view(role, self.focus), f"v{self.aw.v0}"
                            p0, self.updates = self.aw.notes(
                                v.relevant(v.diff(self.aw.v0), self.context, self.focus), self.focus)
        history_fixes = 0
        if self.aw:                                   # earlier stages: up to date with V, then this role's slice
            history_fixes = self.aw.ledger.update(self.v0, self.focus, force=self.hop % self.reconcile_every == 0)
            self.earlier = self.aw.ledger.select(role, self.focus, len(self.repo_text))
        self.stage = {"history_fixes": history_fixes, "refreshed": refreshed, "trigger": trigger, "corrected": False, "divergent": [],
                      "code_fixes": 0, "retried": False,
                      "unseen_relevant": len(v.relevant(v.diff(self.synced[0]), self.context, self.focus)),
                      "unseen_events": self.repo.version - self.synced[1],
                      "truth": self.truth.snapshot()}          # grade against what was true when the agent started
        return self.head()

    def check(self, text) -> tuple:
        """After the agent: V's output check. Returns (text, re_run?). A re-run happens at most once per stage."""
        v, st = self.v, self.stage
        if self.mode not in ("hybrid",) + LEAN_VIEW:
            return text, False
        if st["retried"]:                                  # the re-run's answer: lean2 still fixes names by code
            if self.mode in RERUN_ANY:
                text = _fix_names(text, [c for c in v.divergence(text, self.v0, self.task) if c.kind in ("rename", "pr")])
            return text, False
        divergent = v.divergence(text, self.v0, self.task)
        if self.mode in RERUN_ANY:
            fixable = [c for c in divergent if c.kind in ("rename", "pr") and len(c.names) == 2]
            text = _fix_names(text, fixable)
            st["code_fixes"] = len(fixable)
            divergent = [c for c in divergent if c not in fixable]
        st["divergent"] = divergent
        if len(divergent) > (self.drift_threshold if self.mode == "hybrid" else 0):
            if self.mode == "hybrid":
                self.synced = (v.version, self.repo.version)
            st["corrected"] = st["retried"] = True
            st["trigger"] = "drift"
            net = v.relevant(v.diff(self.aw.v0 if self.aw else self.v0), self.context + "\n" + text, self.focus)
            net += [c for c in divergent if c not in net]
            self.updates = (self.aw.notes(net, self.focus)[1] if self.aw
                            else render_updates(self.task, net, self.v0, v.version))
            return text, True
        return text, False

    def end(self, text) -> dict:
        """Score the stage and record the same row run_chain records."""
        role, st, m = self.role, self.stage, self.meter.take()
        extra = {}
        if self.aw:                # fill: the accepted answer joins the ledger; its LLM checks count as this stage's
            self.aw.ledger.ingest(self.hop, role, text, self.focus, context_texts=(self.repo_text, self.task))
            ls = self.aw.ledger.take_llm_stats()
            m["prompt_tokens"] += ls["prompt_tokens"]
            m["completion_tokens"] += ls["completion_tokens"]
            extra = {**self.aw.stats(), "history_fixes": st["history_fixes"], "ledger_llm_calls": ls["calls"]}
        if self.clock:
            self.clock.update(m["seconds"])
        self.calls_per_role[role] = self.calls_per_role.get(role, 0) + 1
        row = {
            "hop": self.hop, "role": role, "role_call": self.calls_per_role[role],
            **evaluate(text, st["truth"]),
            "unseen_relevant": st["unseen_relevant"], "unseen_events": st["unseen_events"],
            "refreshed": st["refreshed"] or st["corrected"], "trigger": st["trigger"],
            "update_tokens": len(self.updates) // 4, "divergence": len(st["divergent"]),
            "extra_calls": max(0, m["calls"] - 1), "code_fixes": st["code_fixes"], "deferred": 0,
            # default frameworks hand over the whole history; aware hands over the ledger slice
            "handoff_tokens": (len(self.earlier) if self.aw else self.history_chars) // 4,
            "repo_version": self.repo.version, "v_version": self.v.version,
            "prompt_tokens": m["prompt_tokens"], "completion_tokens": m["completion_tokens"],
            "recomputed_tokens": m["recomputed"], "cached_tokens": m["cached_tokens"], "role_class": role_class(role),
            "tool_calls": 0, "seconds": round(m["seconds"], 2), "text": text, "engine": self.engine, **extra,
        }
        self.rows.append(row)
        for path in parse_files(text, self.repo.files()):    # focus grows with the files the agents write
            if path not in self.focus:
                self.focus.append(path)
        self.context += "\n" + text
        self.history_chars += len(text)
        return row


# --- the two engines ------------------------------------------------------------------------------------------
def _langgraph(guard, chat, pipeline):
    from typing import Annotated, TypedDict
    from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, SystemMessage
    from langgraph.graph import END, START, StateGraph
    from langgraph.graph.message import add_messages

    # functional TypedDict: real objects, not string annotations (this module uses `from __future__ import annotations`)
    State = TypedDict("State", {"messages": Annotated[list, add_messages], "rerun": bool})
    g = StateGraph(State)
    names = []
    for i, role in enumerate(pipeline):
        out_id = f"answer-{i}"

        def sync(state, role=role):
            # V (or a re-read) rewrites the shared task+repo message IN PLACE: same id -> replaced, not appended
            return {"messages": [HumanMessage(content=guard.begin(role), id=HEAD)], "rerun": False}

        def agent(state, role=role, out_id=out_id):
            if guard.aw:       # V decides what the model sees: task + repo + notes, earlier stages, role last
                shown = [m for m in state["messages"] if m.id == HEAD] + [HumanMessage(content=guard.role_message())]
            else:
                shown = state["messages"]
            reply = chat.invoke([SystemMessage(content=guard.system_prompt(role))] + shown)
            return {"messages": [AIMessage(content=reply.content, id=out_id, name=role)]}

        def check(state, out_id=out_id):
            text, rerun = guard.check(_text(state["messages"][-1]))
            if rerun:          # drop the divergent answer, show V's corrections, run the agent again
                return {"messages": [RemoveMessage(id=out_id), HumanMessage(content=guard.head(), id=HEAD)],
                        "rerun": True}
            guard.end(text)    # store the checked answer (stale names fixed) under the same id
            return {"messages": [AIMessage(content=text, id=out_id, name=guard.role)], "rerun": False}

        n = f"{i}_{role}"
        g.add_node(f"{n}_sync", sync)
        g.add_node(f"{n}_agent", agent)
        g.add_node(f"{n}_check", check)
        g.add_edge(f"{n}_sync", f"{n}_agent")
        g.add_edge(f"{n}_agent", f"{n}_check")
        names.append(n)
    g.add_edge(START, f"{names[0]}_sync")
    for i, n in enumerate(names):
        nxt = f"{names[i + 1]}_sync" if i + 1 < len(names) else END
        g.add_conditional_edges(f"{n}_check", lambda s, n=n, nxt=nxt: f"{n}_agent" if s["rerun"] else nxt,
                                [f"{n}_agent", nxt])
    g.compile().invoke({"messages": [], "rerun": False}, config={"recursion_limit": 10 * len(pipeline) + 10})


def _langchain(guard, chat, pipeline):
    from langchain.agents import create_agent
    from langchain.agents.middleware import AgentMiddleware, ModelResponse
    from langchain_core.messages import AIMessage, HumanMessage

    class SourceOfTruthMiddleware(AgentMiddleware):
        """V as LangChain middleware: current view in, checked (and if needed re-run) answer out."""

        def wrap_model_call(self, request, handler):
            def view():
                if guard.aw:   # V decides what the model sees: task + repo + notes, earlier stages, role last
                    return [HumanMessage(content=guard.head(), id=HEAD), HumanMessage(content=guard.role_message())]
                return [HumanMessage(content=guard.head(), id=HEAD)] + [m for m in request.messages if m.id != HEAD]
            text = _text(handler(request.override(messages=view())).result[-1])
            text, rerun = guard.check(text)
            if rerun:
                text, _ = guard.check(_text(handler(request.override(messages=view())).result[-1]))
            return ModelResponse(result=[AIMessage(content=text, name=guard.role)])

    messages = []
    for role in pipeline:
        head = guard.begin(role)
        if not messages:
            messages = [HumanMessage(content=head, id=HEAD)]
        middleware = [] if guard.mode == "none" else [SourceOfTruthMiddleware()]
        agent = create_agent(chat, tools=None, system_prompt=guard.system_prompt(role), middleware=middleware)
        messages = agent.invoke({"messages": messages})["messages"]
        guard.end(_text(messages[-1]))


def run_framework_chain(engine, llm, repo, task, truth, keywords=(), focus=(), mode="none", s=0, t_max=None,
                        rounds=2, clock=None, lockstep=None, roles=None, system=SYSTEM, rules_file="CONTRIBUTING.md",
                        poll=False, drift_threshold=0, behavior_check=False, label_fallback=True):
    """Same contract as pipeline.run_chain: returns (rows, final_text)."""
    require_frameworks(engine)
    meter = Meter(llm)
    chat = make_chat_model(llm, meter)
    pipeline = list(roles) if roles else stages(rounds)
    guard = Guard(llm, meter, repo, task, truth, keywords, focus, mode, s, t_max, clock, lockstep, pipeline, system,
                  rules_file, poll, engine, drift_threshold=drift_threshold, behavior_check=behavior_check,
                  label_fallback=label_fallback)
    (_langgraph if engine == "langgraph" else _langchain)(guard, chat, pipeline)
    return guard.rows, guard.rows[-1]["text"] if guard.rows else ""
