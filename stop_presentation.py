"""Stops everything the start script started and keeps the placements the skeleton service found"""

import argparse
import sys
import time

import refine_service
import rig


def say(text=""):
    print(text, flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--keep", default="", help="this laptop's services to leave running, by key, comma separated "
                                               "(bridge, cameras, devices, kinesync, markers)")
    args = ap.parse_args()
    keep = {k.strip() for k in args.keep.split(",") if k.strip()}
    cfg = rig.load()
    p = cfg["ports"]
    active = cfg.get("active") or {}
    label = active.get("host") if active.get("host") in cfg["hosts"] else (cfg["order"][0] if cfg["order"] else "")
    if label:
        h = rig.select(cfg, label)
        address = active.get("address") or h["last_address"]
        say(f"GPU computer ({label}, {address})")
        if rig.port_open(address, 22, 3.0):
            copied = rig.pull_placements(cfg, address)
            say("  placements kept: " + (", ".join(copied) if copied else "this laptop's copies were already the newest"))
            code, out = rig.run_ssh(cfg, f"{h['root']}\\app\\host_stop.cmd", address, timeout=30)
            say("  " + (out.splitlines()[-1] if out else "skeleton service: no answer"))
            if h.get("docker"):
                code, state = rig.kokoro(cfg, "stop", address, timeout=60)
                say("  Kokoro speech: stopped." if state == "STOPPED" else f"  Kokoro speech: {state.replace('_', ' ').lower() or 'no answer'}.")
        else:
            say("  not reachable. Its skeleton service stops when its SSH session ends or the computer is switched off;")
            say("  the next Start stops an old copy first.")
        say("  " + refine_service.stop(cfg, address, p.get("refine", 8495)))
    say("This laptop")
    stops = [("tunnel to the skeleton service", "ssh.exe", f"*{p['skeletons']}:127.0.0.1:{p['skeletons']}*"),
             ("tunnel to Kokoro speech", "ssh.exe", f"*{p['kokoro']}:127.0.0.1:{p['kokoro_host']}*")]
    services = [s for s in rig.laptop_services(cfg) if s["key"] not in keep]
    for s in rig.laptop_services(cfg):
        if s["key"] in keep:
            say(f"  {s['name']}: left running.")
    for title, name, pattern in stops:
        n = rig.kill(name, pattern)
        say(f"  {title}: {'stopped' if n else 'was not running'}.")
    for s in services:
        n = rig.stop_service(s)
        say(f"  {s['name']}: {'stopped' if n else 'was not running'}.")
    n = rig.kill("python*.exe", "*\\PortableRig\\rig_status.py*")
    say(f"  status page: {'stopped' if n else 'was not running'}.")
    time.sleep(1.0)
    left = [title for title, name, pattern in stops if rig.processes(name, pattern)]
    left += [s["name"] for s in services if s.get("url") and rig.http_up(s["url"])]
    if left:
        say("  Still running: " + ", ".join(left) + ".")
    cfg["active"] = {}
    rig.save(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
