"""The same multi-agent system built the default way in LangGraph and in LangChain, with V attached through each
framework's own hooks (pip install -r requirements-frameworks.txt; Python >= 3.10).

Default setup in both: one shared message history (every agent sees the task + repository message and every earlier
answer) and the role as the agent's system prompt.
  langgraph  a StateGraph with three nodes per role: sync (V rewrites the shared task + repository message in place,
             by its id), agent (the model call) and check (V's output check; a divergent answer is removed and the
             agent re-runs through a conditional edge)
  langchain  one create_agent per role over the shared history; V is middleware around the model call
In mode aware, V decides what the model is shown: task + repository + notes, the ledger slice, then the role.
Both engines call the model through ChatBridge (a LangChain chat model over ctxdrift.agents.llm.LLM), so tokens and cache
hits are measured exactly as in the manual engine.
"""
from __future__ import annotations
import time
from typing import Any

from ctxdrift.sync.ledger import AWARE_TAIL
from ctxdrift.agents.llm import THINK
from ctxdrift.agents.pipeline import FACTS_TAIL, SYSTEM
from ctxdrift.agents.roles import default_roles, instruction
from ctxdrift.sync.handoff import FRAMEWORK_MODES, Sync, common_prefix

ENGINES = ("manual", "langgraph", "langchain")
HEAD = "ctxdrift-task-repo"          # id of the shared task + repository message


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


class Meter:
    """Tokens, cached tokens, seconds and estimated recomputed tokens of every model call in one stage."""

    def __init__(self):
        self.prev = ""
        self.reset()

    def reset(self):
        self.st = {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": None, "seconds": 0.0, "recomputed": 0}

    def record(self, messages, p, c, cached, seconds):
        text = "\n".join(f"{m['role']}: {m['content']}" for m in messages)
        self.st["recomputed"] += (len(text) - common_prefix(text, self.prev)) // 4
        self.prev = text
        self.st["prompt_tokens"] += p
        self.st["completion_tokens"] += c
        self.st["seconds"] += seconds
        if cached is not None:
            self.st["cached_tokens"] = (self.st["cached_tokens"] or 0) + cached

    def take(self) -> dict:
        st = self.st
        self.reset()
        return st


def _text(m) -> str:
    return m.content if isinstance(m.content, str) else m.text


def make_chat_model(llm, meter):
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

        def bind_tools(self, tools, **kwargs):
            return self

        def _generate(self, messages, stop=None, run_manager=None, **kwargs):
            roles = {"system": "system", "human": "user", "ai": "assistant", "tool": "tool"}
            dicts = [{"role": roles.get(m.type, "user"), "content": _text(m)} for m in messages]
            t0 = time.time()
            msg, p, c, cached = self.llm.call(dicts)
            self.meter.record(dicts, p, c, cached, time.time() - t0)
            text = THINK.sub("", msg.get("content") or "").strip()
            ai = AIMessage(content=text, usage_metadata={"input_tokens": p, "output_tokens": c, "total_tokens": p + c})
            return ChatResult(generations=[ChatGeneration(message=ai)])

    return ChatBridge(llm=llm, meter=meter)


class Hooks:
    """Sync, called from inside a framework: prompts in the framework's message shape, and the per-stage re-run."""

    def __init__(self, sync: Sync, meter: Meter, system: str, engine: str):
        self.sync, self.meter, self.system, self.engine = sync, meter, system, engine
        self.history_chars, self.retried = 0, False

    def begin(self) -> str:
        self.role, self.retried = self.sync.begin(), False
        return self.head()

    def system_prompt(self) -> str:
        if self.sync.aw:
            return self.system
        return f"{self.system}\n\n### YOUR ROLE\n{instruction(self.role)}{FACTS_TAIL}"

    def head(self) -> str:
        s = self.sync
        return (f"### TASK\n{s.task}\n\n### REPOSITORY (snapshot at {s.header})\n{s.repo_text}\n\n"
                f"{s.log}{s.updates}").rstrip() + "\n"

    def role_message(self) -> str:
        return f"{self.sync.earlier}### YOUR ROLE\n{instruction(self.role)}{AWARE_TAIL}\n"

    def check(self, text) -> tuple:
        if self.retried:
            return self.sync.recheck(text) if self.sync.mode in ("lean2", "aware") else text, False
        text, rerun = self.sync.check(text)
        self.retried = rerun
        return text, rerun

    def end(self, text):
        s = self.sync
        handoff = (len(s.earlier) if s.aw else self.history_chars) // 4
        s.end(text, self.meter.take(), handoff_tokens=handoff, engine=self.engine)
        self.history_chars += len(text)


def _langgraph(hooks, chat, pipeline):
    from typing import Annotated, TypedDict
    from langchain_core.messages import AIMessage, HumanMessage, RemoveMessage, SystemMessage
    from langgraph.graph import END, START, StateGraph
    from langgraph.graph.message import add_messages

    State = TypedDict("State", {"messages": Annotated[list, add_messages], "rerun": bool})
    g = StateGraph(State)
    names = []
    for i, role in enumerate(pipeline):
        out_id = f"answer-{i}"

        def sync(state):
            return {"messages": [HumanMessage(content=hooks.begin(), id=HEAD)], "rerun": False}

        def agent(state, out_id=out_id):
            if hooks.sync.aw:
                shown = [m for m in state["messages"] if m.id == HEAD] + [HumanMessage(content=hooks.role_message())]
            else:
                shown = state["messages"]
            reply = chat.invoke([SystemMessage(content=hooks.system_prompt())] + shown)
            return {"messages": [AIMessage(content=reply.content, id=out_id, name=hooks.role)]}

        def check(state, out_id=out_id):
            text, rerun = hooks.check(_text(state["messages"][-1]))
            if rerun:
                return {"messages": [RemoveMessage(id=out_id), HumanMessage(content=hooks.head(), id=HEAD)], "rerun": True}
            hooks.end(text)
            return {"messages": [AIMessage(content=text, id=out_id, name=hooks.role)], "rerun": False}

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


def _langchain(hooks, chat, pipeline):
    from langchain.agents import create_agent
    from langchain.agents.middleware import AgentMiddleware, ModelResponse
    from langchain_core.messages import AIMessage, HumanMessage

    class SourceOfTruthMiddleware(AgentMiddleware):
        def wrap_model_call(self, request, handler):
            def view():
                if hooks.sync.aw:
                    return [HumanMessage(content=hooks.head(), id=HEAD), HumanMessage(content=hooks.role_message())]
                return [HumanMessage(content=hooks.head(), id=HEAD)] + [m for m in request.messages if m.id != HEAD]
            text, rerun = hooks.check(_text(handler(request.override(messages=view())).result[-1]))
            if rerun:
                text, _ = hooks.check(_text(handler(request.override(messages=view())).result[-1]))
            return ModelResponse(result=[AIMessage(content=text, name=hooks.role)])

    messages = []
    for _ in pipeline:
        head = hooks.begin()
        if not messages:
            messages = [HumanMessage(content=head, id=HEAD)]
        middleware = [] if hooks.sync.mode == "none" else [SourceOfTruthMiddleware()]
        agent = create_agent(chat, tools=None, system_prompt=hooks.system_prompt(), middleware=middleware)
        messages = agent.invoke({"messages": messages})["messages"]
        hooks.end(_text(messages[-1]))


def run_framework_chain(engine, llm, repo, task, truth, keywords=(), focus=(), mode="none", s=0, rounds=2,
                        roles=None, system=SYSTEM, **sync_options):
    """Same contract as pipeline.run_chain: returns (rows, final_text)."""
    if mode not in FRAMEWORK_MODES:
        raise ValueError(f"engine {engine} supports modes {FRAMEWORK_MODES}, not {mode!r}")
    require_frameworks(engine)
    meter = Meter()
    pipeline = list(roles) if roles else default_roles(rounds)
    sync = Sync(llm, repo, task, truth, pipeline, keywords, focus, mode, s, **sync_options)
    hooks = Hooks(sync, meter, system, engine)
    (_langgraph if engine == "langgraph" else _langchain)(hooks, make_chat_model(llm, meter), pipeline)
    return sync.rows, sync.rows[-1]["text"] if sync.rows else ""
