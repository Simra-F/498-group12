# agents

The multi-agent system itself. The same roles, model and scoring are used in every engine, so the engines can be
compared fairly.

| file | what it does |
|---|---|
| `roles.py` | the roles and their instructions, grouped into classes (plan, investigate, implement, verify, integrate) |
| `pipeline.py` | **manual engine:** our own orchestrator and the order of each prompt |
| `frameworks.py` | **LangGraph and LangChain engines:** each framework's default setup, with V attached through its hooks |
| `llm.py` | the model client: a vLLM server, or a mock model for tests |
| `kvcache.py` | measures how many prompt tokens had to be recomputed, both our estimate and vLLM's own count |

## The manual chain

```
planner → researcher → coder → reviewer → coder → reviewer → lead
```

The planner only gets V's brief (a short summary of the repository). The other roles also get the feature's files.

## How V fits into the frameworks

- **LangGraph:** each role is three nodes, `sync_<role> → agent_<role> → check_<role>`. If the check fails, it goes
  back to the agent node once.
- **LangChain:** V is middleware (`wrap_model_call`) around each agent's model call. Before the call it updates the
  repository message, after the call it runs the check.

The framework engines need `pip install -r requirements-frameworks.txt` (Python 3.10 or newer).
