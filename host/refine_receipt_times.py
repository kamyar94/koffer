"""Run by refine_copy.py on the GPU computer"""
import glob
import hashlib
import json
import os

import sys
root = sys.argv[1] if len(sys.argv) > 1 else r"D:\XRE_Refine\RGBMoCap\models"
for receipt in sorted(glob.glob(os.path.join(root, "**", "*.receipt.json"), recursive=True)):
    path = receipt[: -len(".receipt.json")]
    name = os.path.relpath(path, root)
    with open(receipt, encoding="utf-8") as f:
        r = json.load(f)
    if not os.path.exists(path):
        print("MISSING", name)
        continue
    size = os.path.getsize(path)
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 22), b""):
            h.update(block)
    stat = r.get("stat") or []
    want = r.get("bytes") if r.get("bytes") is not None else (stat[0] if stat else None)
    ok = size == want and h.hexdigest() == r.get("sha256")
    if ok and len(stat) == 2:
        st = os.stat(path)
        os.utime(path, ns=(st.st_atime_ns, int(stat[1])))
        print("verified, time restored:", name, size)
    else:
        print("DIFFERS (left as it is):", name, size, r.get("bytes"))
