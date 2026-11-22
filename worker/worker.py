"""Safe Windows worker MVP. Only 'ping' supported; no arbitrary command execution."""
import json, os, socket, time, urllib.request, urllib.error
SERVER = os.environ.get("REBOOTCORE_SERVER", "http://127.0.0.1:8766").rstrip("/")
TOKEN = os.environ.get("REBOOTCORE_TOKEN", "")
WORKER = os.environ.get("REBOOTCORE_WORKER_ID", socket.gethostname().replace(".", "-"))
if len(TOKEN) < 24: raise SystemExit("Set REBOOTCORE_TOKEN")

def call(method, path, data=None):
    body = json.dumps(data).encode() if data is not None else None
    req = urllib.request.Request(SERVER + path, data=body, method=method,
        headers={"Authorization": "Bearer " + TOKEN, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=20) as r: return json.load(r)

def main():
    call("POST", "/workers/register", {"worker_id": WORKER, "capabilities": ["ping"]})
    print(f"Connected: {WORKER} -> {SERVER}", flush=True)
    while True:
        try:
            call("POST", f"/workers/{WORKER}/heartbeat", {})
            job = call("POST", f"/workers/{WORKER}/claim", {})["job"]
            if job:
                print(f"Executing {job['kind']} {job['id']}", flush=True)
                if job["kind"] == "ping":
                    result = {"message": "pong", "hostname": socket.gethostname(), "payload": job["payload"]}
                    call("POST", f"/jobs/{job['id']}/complete", {"worker_id": WORKER, "status": "completed", "result": result})
                else:
                    call("POST", f"/jobs/{job['id']}/complete", {"worker_id": WORKER, "status": "failed", "result": {"error": "Unsupported job"}})
        except (urllib.error.URLError, TimeoutError, OSError, KeyError, ValueError) as e:
            print(f"Connection error: {e}", flush=True)
        time.sleep(5)
if __name__ == "__main__": main()
