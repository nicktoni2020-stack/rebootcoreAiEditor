"""Cross-platform queue worker for ping and media planning."""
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

def plan_assets(payload):
    clips = [(clip, {tag.casefold() for tag in clip["tags"]}) for clip in payload["clips"]]
    scenes = []
    for scene in payload["scenes"]:
        duration = scene["duration_seconds"]
        wanted = {tag.casefold() for tag in scene["tags"]}
        candidates = []
        for clip, tags in clips:
            matched = wanted & tags
            if clip["duration_seconds"] >= duration and (matched or not wanted):
                candidates.append((-len(matched), clip["duration_seconds"], clip["id"], matched))

        row = {"scene_id": scene["id"], "duration_seconds": duration}
        if candidates:
            _, _, clip_id, matched = min(candidates, key=lambda candidate: candidate[:3])
            row.update(status="matched", clip_id=clip_id, in_seconds=0, matched_tags=sorted(matched))
        else:
            row.update(status="unmatched", reason="no_eligible_clip")
        scenes.append(row)
    return {"scenes": scenes}


def main():
    call("POST", "/workers/register", {"worker_id": WORKER, "capabilities": ["ping", "asset_planner"]})
    print(f"Connected: {WORKER} -> {SERVER}", flush=True)
    while True:
        try:
            call("POST", f"/workers/{WORKER}/heartbeat", {})
            job = call("POST", f"/workers/{WORKER}/claim", {})["job"]
            if job:
                print(f"Executing {job['kind']} {job['id']}", flush=True)
                status = "completed"
                if job["kind"] == "ping":
                    result = {"message": "pong", "hostname": socket.gethostname(), "payload": job["payload"]}
                elif job["kind"] == "asset_planner":
                    result = plan_assets(job["payload"])
                else:
                    status, result = "failed", {"error": "Unsupported job"}
                call("POST", f"/jobs/{job['id']}/complete", {
                    "worker_id": WORKER, "attempt": job["attempt"], "status": status, "result": result,
                })
        except (urllib.error.URLError, TimeoutError, OSError, KeyError, ValueError) as e:
            print(f"Connection error: {e}", flush=True)
        time.sleep(5)
if __name__ == "__main__": main()
