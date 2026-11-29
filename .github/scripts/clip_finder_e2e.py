"""End-to-end check against a running Clip Finder: real YouTube search + trimmed download.
No AI is available on the build machine, so ranking falls back to search order and the
moment is found by matching the spoken line in the captions."""
import json, sys, time, urllib.request

base, out = sys.argv[1], sys.argv[2]

def call(path, body=None):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)

def wait(job):
    while True:
        time.sleep(2)
        j = call(f"/api/job/{job}")
        if j["status"] != "running":
            print("\n".join(j["log"]))
            if j["status"] == "error":
                sys.exit("job failed: " + j["error"])
            return j["result"]

call("/api/settings", {"output_dir": out, "max_height": 360, "max_clip_seconds": 30})
print(json.dumps(call("/api/status"), indent=2))
scene = {"title": "You shall not pass", "description": "Gandalf faces the Balrog on the bridge",
         "source": "The Lord of the Rings", "quote": "You shall not pass",
         "search_queries": ["gandalf you shall not pass scene"]}
res = wait(call("/api/find", {"scenes": [scene]})["job"])
cands = res["results"][0]["candidates"]
assert cands, "no search results"
for c in cands[:5]:
    print(" -", c["title"], c["duration"])
video = next((c for c in cands if c["duration"] and 120 < c["duration"] < 1200), cands[0])
r = wait(call("/api/download", {"project": "CI test", "items": [
    {"scene_index": 0, "scene": scene, "trim": True, "video": video}]})["job"])
print(json.dumps(r, indent=2))
assert all(i["ok"] for i in r["items"]), "download failed"
