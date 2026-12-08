"""On the GPU host"""
import json
import os
import shutil
import subprocess
import sys
import time

IMAGE = sys.argv[1] if len(sys.argv) > 1 else "ghcr.io/remsky/kokoro-fastapi-gpu:latest"
NAME = "ite-kokoro-offline-test"
DOCKER = shutil.which("docker") or os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Docker", "Docker",
                                                 "resources", "bin", "docker.exe")
HEALTH = "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8880/health', timeout=3)"
SPEAK = ("import json, urllib.request; r = urllib.request.Request('http://127.0.0.1:8880/v1/audio/speech', "
         "data=json.dumps({'model': 'kokoro', 'input': 'Bend your knees and keep your back straight.', 'voice': 'af_heart', "
         "'response_format': 'wav'}).encode(), headers={'Content-Type': 'application/json'}); "
         "print(len(urllib.request.urlopen(r, timeout=90).read()))")


def docker(*args, timeout=60):
    r = subprocess.run([DOCKER, *args], capture_output=True, text=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


out = {"ok": False, "message": ""}
t0 = time.time()
try:
    docker("rm", "-f", NAME)
    code, msg = docker("run", "-d", "--name", NAME, "--gpus", "all", "--network", "none", IMAGE, timeout=180)
    if code:
        raise RuntimeError("the speech image did not start: " + msg[-300:])
    py = None
    for _ in range(30):
        for cand in ("python", "python3", "/app/.venv/bin/python"):
            if docker("exec", NAME, cand, "-c", "print(1)", timeout=30)[0] == 0:
                py = cand
                break
        if py:
            break
        time.sleep(2)
    if not py:
        raise RuntimeError("no Python was found inside the speech image")
    deadline = time.time() + 240
    while docker("exec", NAME, py, "-c", HEALTH, timeout=30)[0] != 0:
        if docker("inspect", "-f", "{{.State.Running}}", NAME)[1] != "true":
            raise RuntimeError("the speech service stopped: " + docker("logs", "--tail", "15", NAME)[1][-400:])
        if time.time() > deadline:
            raise RuntimeError("the speech service did not answer within 4 minutes")
        time.sleep(3)
    out["ready_s"] = round(time.time() - t0, 1)
    t1 = time.time()
    code, n = docker("exec", NAME, py, "-c", SPEAK, timeout=120)
    if code:
        raise RuntimeError("no speech came back: " + n[-300:])
    out["wav_bytes"] = int(n.split()[-1])
    out["speak_s"] = round(time.time() - t1, 1)
    out["ok"] = out["wav_bytes"] > 10000
    out["message"] = (f"Kokoro speaks with no internet: ready in {out['ready_s']} s, one sentence in {out['speak_s']} s."
                      if out["ok"] else "Kokoro answered, but with almost no sound.")
except Exception as e:
    out["error"] = f"{type(e).__name__}: {e}"
    out["message"] = f"Kokoro did not work offline: {e}"
finally:
    try:
        docker("rm", "-f", NAME, timeout=90)
    except Exception:
        pass
print("SPEECHTEST " + json.dumps(out), flush=True)
