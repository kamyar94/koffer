"""Starts, stops and checks the postprocess service on the GPU computer apart from the rest"""

import argparse
import sys
import time

import rig


def say(text=""):
    print(text, flush=True)


def host_of(cfg):
    a = cfg.get("active") or {}
    label = a.get("host") if a.get("host") in cfg["hosts"] else cfg.get("target") or (cfg["order"][0] if cfg["order"] else "")
    h = rig.select(cfg, label)
    return label, a.get("address") or h.get("last_address", "")


def folders(cfg):
    root = (cfg.get("refine") or {}).get("root") or r"D:\XRE_Refine"
    return {"root": root, "rgbmocap": root + r"\RGBMoCap", "app": root + r"\app", "state": root + r"\state"}


def command(cfg, port):
    """The service's command on the GPU computer"""
    f = folders(cfg)
    py = cfg["host"]["root"] + r"\venv\Scripts\python.exe"
    return (f'"{py}" -u "{f["app"]}\\postprocess_service.py" --data "{f["state"]}" --rgbmocap "{f["rgbmocap"]}" '
            f"--port {port}")


def tunnel_args(cfg, address, port):
    return rig.ssh_args(cfg, address, ["-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=15",
                                       "-o", "ServerAliveCountMax=4", "-L", f"{port}:127.0.0.1:{port}"]) + [command(cfg, port)]


STOP = ("powershell -NoProfile -Command \"$p = Get-CimInstance Win32_Process -Filter \\\"Name='python.exe'\\\" | Where-Object "
        "{ $_.CommandLine -like '*postprocess_service.py*' }; $p | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }; "
        "if ($p) { 'Refine stopped.' } else { 'Refine was not running.' }\"")


def stop(cfg, address, port):
    out = ""
    if address and rig.port_open(address, 22, 2.0):
        out = (rig.run_ssh(cfg, STOP, address, timeout=30)[1].strip().splitlines() or [""])[-1]
    n = rig.kill("ssh.exe", f"*{port}:127.0.0.1:{port}*")
    return out or ("Refine's tunnel stopped." if n else "Refine was not running.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("do", choices=["start", "stop", "state"])
    args = ap.parse_args()
    cfg = rig.load()
    port = cfg["ports"].get("refine", 8495)
    label, address = host_of(cfg)
    if not label:
        say("rig.json names no GPU computer.")
        return 1
    url = f"http://127.0.0.1:{port}/status"
    if args.do == "state":
        st = rig.http_json(url, 3.0)
        say(f"Refine on {label}: " + ("answers." if st is not None else "not running."))
        return 0 if st is not None else 1
    if args.do == "stop":
        say(stop(cfg, address, port))
        return 0
    if not (address and rig.port_open(address, 22, 3.0)):
        say(f"{label} does not answer at {address or 'no address'}: start the presentation first.")
        return 1
    f = folders(cfg)
    code, out = rig.run_ssh(cfg, rig.ps_command(f"Test-Path '{f['app']}\\postprocess_service.py'"), address, timeout=30)
    if (out.strip().splitlines() or [""])[-1] != "True":
        say(f"Refine is not on {label} ({f['app']}): run refine_copy.py first.")
        return 1
    if rig.http_json(url, 2.0) is not None:
        say(f"Refine on {label}: already running.")
        return 0
    stop(cfg, address, port)
    time.sleep(1.0)
    rig.window(f"Refine on {label}", tunnel_args(cfg, address, port), rig.KIT)
    say(f"Refine on {label}: starting (its model loads only when a step is refined).")
    if rig.wait_for(url, 60):
        say("  answering.")
        return 0
    say(f"  not answering after a minute; see its window, \"Refine on {label}\".")
    return 1


if __name__ == "__main__":
    sys.exit(main())
