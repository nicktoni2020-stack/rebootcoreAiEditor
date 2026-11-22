# rebootcore AI Server v1.0 — Foundation MVP

Separate Linux Docker orchestration server and a Windows worker. **Does not change Premiere, CEP, or the existing `plan.json`.** Only a safe `ping` job is enabled. No remote command execution or media upload.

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

## API endpoints

- `GET /health` public
- `POST /workers/register`, `GET /workers`, `POST /workers/{id}/heartbeat`
- `POST /jobs`, `GET /jobs`, `POST /workers/{id}/claim`, `POST /jobs/{id}/complete`
- All endpoints except `/health` require Bearer token.

## Scope and caveats

- This is an MVP foundation, not production-ready: one shared token, no UI, migrations, audit log, TLS, backup scheduling, worker identity verification or task cancellation yet.
- PostgreSQL `FOR UPDATE SKIP LOCKED` ensures atomic job claims; expired leases can be reclaimed up to 3 attempts. Long-running jobs will need lease renewal before enabling FFmpeg/AI tasks. Stale jobs after three attempts require operator intervention (not yet implemented).
- Database is persistent in a Docker volume. Add tested database backups before storing important projects.
- `ping` is intentionally the only accepted job type. Existing Premiere/AI scripts are not touched. Later integrate a carefully allowlisted `asset_planner` job after end-to-end testing.
