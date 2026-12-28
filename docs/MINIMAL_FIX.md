# Minimum changes for the two chat problems

The smallest set of changes to `main` (commit `b84dd5d`) that fixes:

1. Chat timed out, for normal and web search questions.
2. A chat server produced only one reply at a time.

This branch contains more than this (reorganised folders, Go workers, dashboard
and so on). None of that is needed for these two fixes. Paths below are the
ones on `main`, under `apps/chat-service/app/`; the last column is where the
same code lives on this branch.

| # | Change | File on `main` | File here |
|---|---|---|---|
| 1 | Add `bind_tools`, so the agent can be built | `services/langgraph_agent.py` | `services/llm/agent.py` |
| 2 | Pass streamed tool calls to the agent, so web search runs | `services/langgraph_agent.py` | `services/llm/agent.py` |
| 3 | Stream even when tools are offered | `services/langgraph_agent.py` | `services/llm/agent.py` |
| 4 | Report token usage from the stream | `services/langgraph_agent.py` | `services/llm/agent.py` |
| 5 | Run each job as its own task | `services/chat_worker.py` | `services/chat/worker.py` |
| 6 | Limit replies at once (`chat_worker_concurrency = 10`) | `services/chat_worker.py`, `config.py` | `services/chat/worker.py`, `config.py` |
| 7 | Heartbeat (`touch`), so a long reply is not run twice | `services/chat_worker.py`, `services/job_queue.py` | `services/chat/worker.py`, `services/chat/job_queue.py` |
| 8 | Finish running replies before shutting down | `services/chat_worker.py` | `services/chat/worker.py` |

## Tests

`apps/chat-service/tests/test_required_fixes.py` has one test per row, with the
same number. Each fails if its change is removed. They use a fake model and a
fake Redis, so they need no API key.

```bash
cd apps/chat-service
python -m pytest tests/test_required_fixes.py -v
```
