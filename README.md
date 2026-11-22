# rebootcore AI Server v1.0 — Foundation MVP

Linux Docker orchestration server and a cross-platform worker. Supported jobs are `ping` and `asset_planner`. The planner works with media metadata and returns a JSON result through the queue.

## Ubuntu (Linux laptop)

1. Install Docker Engine + Docker Compose plugin (official Docker instructions for your Ubuntu release).
2. Copy this folder to Linux, e.g. `~/rebootcore-ai-server`.
3. `cp .env.example .env`
4. Generate secrets using `python3 -c 'import secrets; print(secrets.token_hex(32))'` **twice**, put results into `POSTGRES_PASSWORD` and `API_TOKEN` (different values). Avoid URL special characters in the DB password.
5. Initial localhost test: `docker compose up -d --build` and `curl http://127.0.0.1:8766/health`.
6. To connect from Windows on a **trusted LAN**, set `BIND_IP` in `.env` to the laptop's LAN IP (`hostname -I`), then `docker compose up -d`. Allow TCP 8766 from the Windows PC IP in the firewall only. **HTTP Bearer token is not encrypted on LAN**; use Tailscale/WireGuard with HTTPS reverse proxy or a secure tunnel for untrusted networks, never expose port 8766 to the internet. Do not expose PostgreSQL port 5432.

## Windows (Premiere PC)

Copy `worker/worker.py` to a new folder on Windows. In PowerShell:

```powershell
$env:REBOOTCORE_SERVER = "http://192.168.1.100:8766" # replace with laptop LAN IP
$env:REBOOTCORE_TOKEN = "PASTE_API_TOKEN_FROM_LINUX_ENV"
$env:REBOOTCORE_WORKER_ID = "premiere-pc"
py -3.12 .\worker.py
```

Keep the terminal running. This worker polls server every 5 seconds; it does not need inbound Windows ports.

## Create a test job from Linux

```bash
set -a; source .env; set +a
curl -sS -X POST "http://127.0.0.1:8766/jobs" \
  -H "Authorization: Bearer $API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"kind":"ping","payload":{"test":"hello from Linux"}}'
curl -sS "http://127.0.0.1:8766/jobs" -H "Authorization: Bearer $API_TOKEN"
curl -sS "http://127.0.0.1:8766/workers" -H "Authorization: Bearer $API_TOKEN"
```

Expected job status: `completed`, result message: `pong` and Windows hostname.

## Plan assets on Linux

Start the worker from the repository root using the server's existing `.env`:

```bash
set -a; source .env; set +a
REBOOTCORE_TOKEN="$API_TOKEN" REBOOTCORE_WORKER_ID=linux-planner python3 worker/worker.py
```

In another terminal, load `.env` the same way and submit a job:

```bash
curl -fsS http://127.0.0.1:8766/jobs \
  -H "Authorization: Bearer $API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "kind": "asset_planner",
    "payload": {
      "clips": [{"id": "city-wide", "duration_seconds": 12, "tags": ["city", "wide"]}],
      "scenes": [{"id": "intro", "duration_seconds": 5, "tags": ["city"]}]
    }
  }'
```

Find the submitted ID in the authenticated `GET /jobs` response. The result lists scenes in request order. Each matched entry gives the clip ID, an in-point of zero seconds, the requested duration, and the matching tags. Clips must cover the requested duration and share at least one tag for a tagged scene. Matching ignores case. The planner prefers more shared tags, then the shortest eligible clip, then the lexicographically smallest clip ID. Clips can be reused. Scenes without an eligible clip are marked `unmatched` in the completed plan.

## API endpoints

- `GET /health` public
- `POST /workers/register`, `GET /workers`, `POST /workers/{id}/heartbeat`
- `POST /jobs`, `GET /jobs`, `POST /workers/{id}/claim`, `POST /jobs/{id}/complete`
- All endpoints except `/health` require Bearer token.

## Scope and caveats

- This is an MVP foundation, not production-ready: one shared token, no UI, migrations, audit log, TLS, backup scheduling, worker identity verification or task cancellation yet.
- PostgreSQL row locks serialize claims and completion. An expired lease can be reclaimed until the job reaches three attempts. The server checks every five seconds and marks expired third attempts `failed` with result code `lease_expired`. Completion requires a valid lease and the attempt returned by claim. Older clients may omit the attempt for the first claim. Long-running jobs still need lease renewal.
- Database is persistent in a Docker volume. Add tested database backups before storing important projects.
