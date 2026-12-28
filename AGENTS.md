# Notes for coding agents

Read `README.md` first: services, request flow and test commands.

## Where things are
- `apps/chat-service/app/services/`: `chat/`, `llm/`, `tools/`. SQL stays in `repositories/`, HTTP in `api/`.
- The pipeline workers are Go (`apps/*-service-go`); the other services are Python.
- `packages/sdk` records model calls; `packages/shared` holds schemas, redaction and migrations.

## Before calling a change done
- `ruff check apps packages` and `python -m pytest` in `apps/chat-service`.
- `npm run lint && npm test && npm run build` in `apps/frontend`.
- `gofmt -l .`, `go vet ./...`, `go test ./...` in a changed Go service.
- A bug fix comes with a test that fails without it.
- Try user-facing changes in a browser.

## Rules
- Never commit `.env` or any key. New settings go in `.env.example` with an empty value.
- Redact personal data before it reaches Kafka or a log table.
- Commit messages: `type: what changed` (`fix:`, `feat:`, `test:`, `docs:`, `ci:`, `refactor:`).
- Work on a branch and open a pull request.
