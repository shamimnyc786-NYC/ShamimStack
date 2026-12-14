# ShamimStack runtime

Native services store their databases, runtime configuration, logs and task state under
`%USERPROFILE%\.shamimstack`. Set `SHAMIMSTACK_DATA_DIR` consistently for a different
installation. Compose uses its own persistent volume mounted at `/data`. On first native
startup in the default root, the services import missing legacy files. SQLite's backup API
includes committed WAL data. Existing destinations take precedence and originals remain
available for recovery. To relocate an existing installation to a custom root, copy its
canonical state directory with the services stopped before setting the override.

Each completed delegation has a row in the `task_context` view in `orchestrator.sqlite3`.
Query it by `task_id` for status, backend, token count and compaction. The terminal state
and snapshot commit together. Schema initialization imports the last legacy `context.json`
when it matches a task in the ledger.

## Access and diagnostics

The native HUD and stdio MCP client use a local-trust policy for `/telemetry`, `/history`,
`/ask-status/<id>` and `/metrics`. A direct IPv4 loopback client with a loopback Host
and no Origin header may read these endpoints, including chat history. Any process on
the workstation can use this privilege. Browser-origin requests and forwarded clients
must supply `Authorization: Bearer <SHAMIMSTACK_API_TOKEN>`. Control actions always
require this token. Health and readiness probes are public.

For the published Docker port 8772, Compose accepts a separate
`SHAMIMSTACK_CONTAINER_API_TOKEN` and falls back to `SHAMIMSTACK_API_TOKEN`.

The relay on 8773 requires `Authorization: Bearer <SHAMIMSTACK_RELAY_TOKEN>` on both
POST routes and on `GET /metrics`. Configure the same environment variable for the
relay and its callers. The Windows supervisor reads it from its process or user
environment and passes it to the relay. Missing credentials disable forwarding.
The relay accepts JSON objects up to 512 KiB and serves up to three concurrent
connections. Saturation returns HTTP 503 with `Retry-After: 1`.

Each service's `/metrics` counts responses by method, endpoint and HTTP status since
process start. Unknown paths share a single label. Relay requests rejected before a
worker reads their route count under `other`. Rotating `*-errors.jsonl` files in the
state directory record status codes and exception types without prompts, credentials
or raw request paths.
