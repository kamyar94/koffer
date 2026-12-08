"""Puts Refine's software on the GPU computer, prepared but not started"""

import argparse
import json
import os
import subprocess
import sys
import time

import rig

MAMMA_ID = "9870e446087708fdd6c8-fd6f7e72"
SOURCE = {"rgbmocap": r"D:\RGBMoCap", "mamma": r"E:\RGBMoCap_runtime_mamma", "app": r"D:\XRE_PostProcess\app"}
SKIP = (".setup", "runtime_mamma")
APP = ("postprocess_service.py", "postprocess.py")
SETUP_STATE = ("camera-alignment.json", "git-components.json", "git-runtime-state.json", "mamma-install-report.json",
               "mamma-runtime.json", "runtime-verification")


def say(text=""):
    print(text, flush=True)


def folders(cfg):
    root = (cfg.get("refine") or {}).get("root") or r"D:\XRE_Refine"
    return {"root": root, "rgbmocap": root + r"\RGBMoCap", "app": root + r"\app", "state": root + r"\state"}


def entries(peq):
    code, out = rig.run_ssh(peq, rig.ps_command(f"(Get-ChildItem -Force '{SOURCE['rgbmocap']}').Name -join '|'"), timeout=60)
    names = [n for n in (out.strip().splitlines() or [""])[-1].split("|") if n]
    return [n for n in names if n not in SKIP] if code == 0 else []


FAST = ["-c", "aes128-gcm@openssh.com", "-o", "Compression=no"]


def stream(peq, host, src_cmd, dest_cmd, label):
    t0 = time.time()
    a = subprocess.Popen(rig.ssh_args(peq, None, FAST) + [src_cmd], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         stdin=subprocess.DEVNULL, creationflags=rig.NO_WINDOW)
    b = subprocess.Popen(rig.ssh_args(host, None, FAST) + [dest_cmd], stdin=a.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         creationflags=rig.NO_WINDOW)
    a.stdout.close()
    b_out, b_err = b.communicate()
    a_err = a.stderr.read()
    a.wait()
    ok = a.returncode == 0 and b.returncode == 0
    say(f"  {label}: {'copied' if ok else 'NOT copied whole'} in {(time.time() - t0) / 60:.1f} min")
    if not ok:
        say("    " + (a_err + b_err).decode(errors="replace").strip()[-400:])
    return ok


def check(host, f):
    """Read-only checks on the GPU computer"""
    probe = ("import torch, json; ok = torch.cuda.is_available(); x = (torch.ones(256, 256, device='cuda') @ torch.ones(256, 256, "
             "device='cuda')).sum().item() if ok else None; print(json.dumps({'torch': torch.__version__, 'cuda': torch.version.cuda, "
             "'archs': torch.cuda.get_arch_list(), 'gpu': torch.cuda.get_device_name(0) if ok else '', "
             "'capability': list(torch.cuda.get_device_capability(0)) if ok else [], 'matmul_ok': x == 256.0 * 65536}))")
    out = {}
    for name, py in (("cli", f["rgbmocap"] + r"\runtime\python.exe"),
                     ("mamma", f["rgbmocap"] + rf"\runtime_mamma\{MAMMA_ID}\python.exe")):
        code, text = rig.run_ssh(host, f'"{py}" -c "{probe}"', timeout=300)
        out[name] = rig.last_json(text) or {"error": text.strip()[-300:]}
    ps = (f"$m = Get-ChildItem -Recurse -File '{f['rgbmocap']}\\models\\mamma' -ErrorAction SilentlyContinue | ForEach-Object {{ $_.Name }}\n"
          f"$s = (Get-ChildItem -Force -Recurse -File '{f['root']}' -ErrorAction SilentlyContinue | Measure-Object Length -Sum)\n"
          "[ordered]@{ models = @($m); gb = [math]::Round($s.Sum / 1GB, 2); files = $s.Count } | ConvertTo-Json -Compress")
    code, text = rig.run_ssh(host, rig.ps_command(ps), timeout=600)
    out["folder"] = rig.last_json(text) or {}
    code, text = rig.run_ssh(host, f'{f["rgbmocap"]}\\RGBMoCapCLI.cmd check --model mamma --json', timeout=360)
    out["rgbmocap"] = rig.last_json(text) or {"error": text.strip()[-300:]}
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", help="the GPU computer (default: rig.json's target)")
    ap.add_argument("--only", choices=["copy", "check"])
    ap.add_argument("--address", help="the GPU computer's address to copy over (its cable's, for one); its key is checked")
    args = ap.parse_args()
    cfg = rig.load()
    label = rig.find_label(cfg, args.host) if args.host else cfg["target"]
    if not label or label == "PEQCUFA":
        say("Name the GPU computer to copy Refine to (not PEQCUFA, where it comes from).")
        return 1
    host = rig.load()
    rig.select(host, label)
    if args.address:
        good, end = 0, time.time() + 60
        while good < 3 and time.time() < end:
            good = good + 1 if rig.port_open(args.address, 22, 2.0) else 0
            time.sleep(0.3)
        code, out = rig.run_ssh(host, "hostname", args.address, timeout=40)
        if code != 0:
            say(f"The computer at {args.address} is not {label}, or does not answer ({(out.strip().splitlines() or [''])[-1]}).")
            return 1
        host["host"]["last_address"] = args.address
    peq = rig.load()
    rig.select(peq, "PEQCUFA")
    f = folders(cfg)
    if args.only != "check":
        say(f"Refine to {label}, in {f['root']} (from PEQCUFA, through this laptop as a stream)")
        mk = f"New-Item -ItemType Directory -Force '{f['rgbmocap']}\\runtime_mamma','{f['app']}','{f['state']}' | Out-Null"
        if rig.run_ssh(host, rig.ps_command(mk), timeout=60)[0] != 0:
            say("  The folders could not be made there.")
            return 1
        names = entries(peq)
        if not names:
            say("  PEQCUFA's RGB MoCap folder could not be read.")
            return 1
        quoted = " ".join(f'"{n}"' for n in names)
        ok = stream(peq, host, f'tar -cf - -C {SOURCE["rgbmocap"]} {quoted}', f'tar -xf - -C {f["rgbmocap"]}', "RGB MoCap (without .setup)")
        ok = ok and stream(peq, host, f'tar -cf - -C {SOURCE["mamma"]} {MAMMA_ID}', f'tar -xf - -C {f["rgbmocap"]}\\runtime_mamma',
                           "MAMMA's runtime")
        ok = ok and stream(peq, host, f'tar -cf - -C {SOURCE["app"]} {" ".join(APP)}', f'tar -xf - -C {f["app"]}', "the postprocess service")
        ok = ok and stream(peq, host, f'tar -cf - -C {SOURCE["rgbmocap"]}\\.setup {" ".join(SETUP_STATE)}',
                           f'cmd /c "if not exist {f["rgbmocap"]}\\.setup mkdir {f["rgbmocap"]}\\.setup && tar -xf - -C {f["rgbmocap"]}\\.setup"',
                           "RGB MoCap's setup state")
        if not ok:
            say("Stopped. Running it again copies everything again (tar overwrites).")
            return 1
        receipts = os.path.join(rig.KIT, "host", "refine_receipt_times.py")
        subprocess.run(rig.scp_args(host) + [receipts, rig.remote_path(host, None, "app") + "/"], capture_output=True,
                       timeout=60, stdin=subprocess.DEVNULL, creationflags=rig.NO_WINDOW)
        code, out = rig.run_ssh(host, f'{host["host"]["root"]}\\Python311\\python.exe {host["host"]["root"]}\\app\\refine_receipt_times.py '
                                      f'{f["rgbmocap"]}\\models', timeout=900)
        say("  models checked against their receipts: " + "; ".join(out.strip().splitlines()[-8:]))
    say("Checks on " + label + " (read only; no model is loaded)")
    res = check(host, f)
    for name in ("cli", "mamma"):
        r = res[name]
        say(f"  {name}: " + (f"torch {r['torch']} (CUDA {r['cuda']}), sm_120 {'in' if 'sm_120' in r['archs'] else 'NOT in'} its build, "
                             f"{r['gpu']} compute {'.'.join(map(str, r['capability']))}, a GPU sum {'works' if r['matmul_ok'] else 'FAILED'}"
                             if "torch" in r else r.get("error", "no answer")))
    fo = res["folder"]
    say(f"  {f['root']}: {fo.get('gb')} GB in {fo.get('files')} files; MAMMA models: {', '.join(fo.get('models') or []) or 'none'}")
    rm = res.get("rgbmocap") or {}
    say("  RGB MoCap's check: " + (f"ok, runtime {rm.get('runtime')}; models it lacks: {', '.join(rm.get('missing_models') or []) or 'none'}"
                                   if rm.get("ok") else str(rm.get("error") or rm)))
    cfg = rig.load()
    cfg["refine"] = dict(cfg.get("refine") or {}, root=f["root"], copied=rig.now_text(), host=label, check=res)
    rig.save(cfg)
    return 0


if __name__ == "__main__":
    sys.exit(main())
