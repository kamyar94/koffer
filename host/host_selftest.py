"""On the GPU host"""
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("HF_HOME", os.path.join(ROOT, "huggingface"))
os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("RF_HOME", os.path.join(ROOT, "roboflow", "models"))
sys.path.insert(0, os.path.join(ROOT, "InstantHMR"))
os.chdir(os.path.join(ROOT, "InstantHMR"))          # as the service runs
DEMO_BOX = (0, 56, 320, 252)


def picture():
    import cv2
    import numpy as np
    ref = os.path.join(ROOT, "data", "selftest_reference.jpg")
    if os.path.exists(ref):
        img = cv2.imread(ref)
        if img is not None:
            return img, "the kept reference picture"
    try:
        from PIL import Image
        gif = Image.open(os.path.join(ROOT, "InstantHMR", "assets", "demo_desktop.gif"))
        gif.seek(min(10, gif.n_frames - 1))
        rgb = np.asarray(gif.convert("RGB").crop(DEMO_BOX))
        img = cv2.resize(cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR), None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
        return img, "a frame of InstantHMR's demonstration"
    except Exception:
        return None, ""


out = {"ok": False, "gpu": "", "picture": "", "message": ""}
try:
    import cv2
    import numpy as np
    import torch
    out["gpu"] = torch.cuda.get_device_name(0) if torch.cuda.is_available() else ""
    if not out["gpu"]:
        raise RuntimeError("No CUDA GPU is available to the skeleton service's Python.")
    t0 = time.time()
    from instanthmr import PosePipeline
    pipe = PosePipeline("medium", fit=2, device="cuda", detector="medium", detector_stride=1)
    out["load_s"] = round(time.time() - t0, 1)
    out["provider"] = getattr(pipe.hmr, "provider", "")
    img, out["picture"] = picture()
    if img is None:
        img, out["picture"] = np.full((540, 960, 3), 128, np.uint8), "a plain grey picture"
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    h, w = rgb.shape[:2]
    pipe(rgb)
    times = []
    for _ in range(5):
        t1 = time.perf_counter()
        result = pipe(rgb)
        times.append((time.perf_counter() - t1) * 1000)
    out["picture_ms"] = round(sorted(times)[len(times) // 2], 1)
    out["persons"] = len(result.persons)
    if result.persons:
        uv = np.asarray(result.persons[0].joints_2d, dtype=np.float64)
        out["joints_in_picture"] = int(np.sum((uv[:, 0] >= 0) & (uv[:, 0] < w) & (uv[:, 1] >= 0) & (uv[:, 1] < h)))
    on_gpu = "CPU" not in out["provider"]
    found = out["persons"] >= 1 or out["picture"] == "a plain grey picture"
    out["ok"] = bool(on_gpu and found)
    out["message"] = (f"The posture model loads in {out['load_s']} s on {out['gpu']} and finds the person in {out['picture']} "
                      f"in {out['picture_ms']} ms." if out["ok"] else
                      f"The model runs on the CPU ({out['provider']}), not the GPU." if not on_gpu else
                      f"The model found nobody in {out['picture']}.")
except Exception as e:
    out["error"] = f"{type(e).__name__}: {e}"
    out["message"] = out["message"] or f"The posture model did not run: {out['error']}"
print("SELFTEST " + json.dumps(out), flush=True)
