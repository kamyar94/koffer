"""Reports what the rig kit sees: networks, GPU computers and where they answer; changes nothing"""

import json
import sys
import time

import prepare_host
import rig


def check(cfg=None, addrs=None, find=rig.find_hosts, block=prepare_host.ssh_block):
    cfg = cfg or rig.load()
    addrs = rig.laptop_addresses() if addrs is None else addrs
    nets = rig.usable(addrs)
    hs = rig.hotspot(nets, cfg["laptop"]["hotspot_prefix"])
    t0 = time.time()
    order = find(cfg, addrs) if cfg["hosts"] else []
    found = {f[0]: f for f in order}
    hosts = []
    for label in cfg["order"]:
        h = cfg["hosts"][label]
        f = found.get(label)
        hosts.append({
            "label": label, "hostname": h.get("hostname", ""), "user": h.get("user", ""),
            "last_address": h.get("last_address", ""), "root": h.get("root", ""), "gpu": h.get("gpu") or {},
            "docker": bool(h.get("docker")), "prepared": h.get("prepared", ""), "selftest": h.get("selftest") or {},
            "speech_test": h.get("speech_test") or {}, "key_kept": bool(h.get("host_key")),
            "target": label == cfg.get("target"),
            "found": {"address": f[1], "how": f[2], "laptop": f[3], "hotspot": bool(hs and f[3] == hs["address"])}
            if f else None,
        })
    usable_first = next((f[0] for f in order if cfg["hosts"][f[0]].get("prepared")), "")
    return {"time": rig.now_text(), "seconds": round(time.time() - t0, 1),
            "hotspot": hs["address"] if hs else "",
            "networks": [{"name": rig.network_name(a), "address": a["address"], "hotspot": a is hs} for a in nets],
            "hosts": hosts, "would_use": usable_first, "active": cfg.get("active") or {},
            "why_not_found": "" if order else rig.why_not_found(cfg, addrs, cfg["order"]),
            "ssh_block": block()}


def main():
    try:
        out = check()
    except Exception as e:
        out = {"error": f"{type(e).__name__}: {e}"}
    print("CHECK " + json.dumps(out), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
