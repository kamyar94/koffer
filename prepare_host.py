"""Prepare GPU host"""

import argparse
import io
import json
import os
import re
import subprocess
import sys
import shutil
import tarfile
import time
import urllib.request

import rig

PEQCUFA_SOURCE = r"E:\XRE_InstantHMR_Quest3"
HF_NAME = "models--momolesang--InstantHMR"
PARTS = ("python", "venv", "instanthmr", "models", "data")
PART_NAMES = {"python": "Python 3.11 for the skeleton service", "venv": "its Python environment (PyTorch, ONNX Runtime, CUDA libraries)",
              "instanthmr": "InstantHMR's code", "models": "model weights (InstantHMR and the person detector)",
              "data": "board reading and placements"}


def say(text=""):
    print(text, flush=True)


def ask(question, default_no=True):
    try:
        answer = input(question + (" [y/N] " if default_no else " [Y/n] ")).strip().lower()
    except EOFError:
        return False
    return answer == "y" if default_no else answer != "n"


def gb(n):
    return f"{n / 2 ** 20:,.0f} MB" if n < 2 ** 30 else f"{n / 2 ** 30:,.1f} GB"


CUDA13_INDEX = "https://download.pytorch.org/whl/cu130"


def env_versions(venv):
    out = {}
    for name in ("torch", "torchvision"):
        site = os.path.join(venv, "Lib", "site-packages")
        hits = sorted(f for f in (os.listdir(site) if os.path.isdir(site) else [])
                      if f.startswith(name + "-") and f.endswith(".dist-info") and f[len(name) + 1:][:1].isdigit())
        if hits:
            out[name] = hits[0][len(name) + 1:-len(".dist-info")]
    return out


def cuda13_ready(cfg):
    """Whether this laptop already has the environment with PyTorch for CUDA 13"""
    return env_versions(cfg["package"]["venv_cuda13"]).get("torch", "").endswith("+cu130")


def cuda13_wheels(cfg):
    tag = f"cp{sys.version_info.major}{sys.version_info.minor}"
    out = []
    for name, ver in env_versions(cfg["package"]["venv"]).items():
        want = f"{name}-{ver.split('+')[0]}%2Bcu130-{tag}-{tag}-win_amd64.whl"
        url, size = "", 0
        try:
            with urllib.request.urlopen(f"{CUDA13_INDEX}/{name}/", timeout=30) as r:
                page = r.read().decode("utf-8", "replace")
            m = re.search(r'href="([^"#]*' + re.escape(want) + r')', page)
            if m:
                url = m.group(1) if m.group(1).startswith("http") else "https://download.pytorch.org" + m.group(1)
                with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=30) as r:
                    size = int(r.headers.get("Content-Length") or 0)
        except (OSError, ValueError):
            pass
        out.append((name, ver.split("+")[0] + "+cu130", url, size))
    return out


def make_cuda13_env(cfg):
    """Makes the CUDA 13 environment on this laptop"""
    src, dst = cfg["package"]["venv"], cfg["package"]["venv_cuda13"]
    say(f"   copying this laptop's environment to {dst}...")
    code = subprocess.run(["robocopy", src, dst, "/MIR", "/NFL", "/NDL", "/NJH", "/NJS", "/NP", "/R:1", "/W:1"],
                          capture_output=True, text=True, stdin=subprocess.DEVNULL).returncode
    if code >= 8:
        say(f"   the copy did not work (robocopy {code}).")
        return False
    uv = shutil.which("uv") or os.path.join(os.path.expanduser("~"), ".local", "bin", "uv.exe")
    if not os.path.exists(uv):
        say("   uv is not on this laptop, so PyTorch for CUDA 13 cannot be put in.")
        return False
    pkgs = [f"{name}=={ver}" for name, ver in ((n, v.split("+")[0] + "+cu130") for n, v in env_versions(src).items())]
    say(f"   downloading and putting in {', '.join(pkgs)} (about 2 GB, a few minutes)...")
    env = dict(os.environ)
    env.setdefault("UV_CACHE_DIR", r"D:\Caches\uv")
    r = subprocess.run([uv, "pip", "install", "--python", os.path.join(dst, "Scripts", "python.exe"), "--no-deps",
                        "--index-url", CUDA13_INDEX, *pkgs], env=env, stdin=subprocess.DEVNULL)
    ok = r.returncode == 0 and cuda13_ready(cfg)
    if ok:
        chk = subprocess.run([os.path.join(dst, "Scripts", "python.exe"), "-c",
                              "import torch; print(torch.__version__, 'sm_120' in torch.cuda.get_arch_list())"],
                             capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
        say(f"   PyTorch there: {chk.stdout.strip() or chk.stderr.strip()[-200:]}")
        ok = chk.stdout.strip().endswith("True")
    say("   ready." if ok else "   PyTorch for CUDA 13 could not be put in; nothing was copied to the host.")
    return ok


def sources(cfg, source, gpu=None):
    """The package's folders"""
    if source == "peqcufa":
        r = PEQCUFA_SOURCE
        return {"python": os.path.join(r, "Python311"), "venv": os.path.join(r, "venv"), "instanthmr": os.path.join(r, "InstantHMR"),
                "hf_model": os.path.join(r, "huggingface", "hub", HF_NAME), "rfdetr": os.path.join(r, "roboflow", "models", "rf-detr-medium.pth"),
                "data": os.path.join(r, "data")}
    src = dict(cfg["package"], data=rig.DATA)
    if rig.needs_cuda13(gpu):
        src["venv"] = cfg["package"]["venv_cuda13"]
    return src


def walk(folder, prefix):
    out = []
    for here, dirs, files in os.walk(folder):
        dirs.sort()
        for f in sorted(files):
            path = os.path.join(here, f)
            out.append((path, prefix + "/" + os.path.relpath(path, folder).replace(os.sep, "/")))
    return out


def part_files(src, part):
    if part == "python":
        return walk(src["python"], "Python311")
    if part == "venv":
        return [x for x in walk(src["venv"], "venv") if x[1] != "venv/pyvenv.cfg"]       # written for the host instead
    if part == "instanthmr":
        return walk(src["instanthmr"], "InstantHMR")
    if part == "models":
        hf = src["hf_model"]
        with open(os.path.join(hf, "refs", "main"), encoding="utf-8") as f:
            snap = f.read().strip()
        base = f"huggingface/hub/{HF_NAME}"
        return ([(os.path.join(hf, "refs", "main"), f"{base}/refs/main")] + walk(os.path.join(hf, "snapshots", snap), f"{base}/snapshots/{snap}")
                + [(src["rfdetr"], "roboflow/models/rf-detr-medium.pth")])
    if part == "data":
        names = [rig.VERTICALS, *rig.PLACEMENT_FILES, "kinect_floor.json", "selftest_reference.jpg", "selftest_reference.json"]
        return [(os.path.join(src["data"], n), f"data/{n}") for n in names if os.path.exists(os.path.join(src["data"], n))]
    raise ValueError(part)


def source_ready(src, part):
    """Whether this laptop has the part to send"""
    try:
        files = part_files(src, part)
    except OSError:
        return False
    return bool(files) and all(os.path.exists(path) for path, _ in files[:3])


def files_size(files):
    total = 0
    for path, _ in files:
        try:
            total += os.stat(path).st_size                # follows links
        except OSError:
            pass
    return total


def pyvenv_cfg(src_venv, root):
    """The environment's pyvenv.cfg, pointing at the host's own copy of Python"""
    try:
        with open(os.path.join(src_venv, "pyvenv.cfg"), encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        lines = ["implementation = CPython", "version_info = 3.11.9", "include-system-site-packages = false"]
    lines = [ln for ln in lines if not ln.lower().startswith("home")]
    return ("\n".join([f"home = {root}\\Python311"] + lines) + "\n").encode("utf-8")


# the host side
def probe(cfg, root=None):
    """What the host's folder already has"""
    r = root or cfg["host"]["root"]
    ps = f"""$r = '{r}'
$t = [ordered]@{{
  python = Test-Path "$r\\Python311\\python.exe"
  venv = Test-Path "$r\\venv\\Scripts\\python.exe"
  instanthmr = Test-Path "$r\\InstantHMR\\instanthmr\\__init__.py"
  models = (Test-Path "$r\\roboflow\\models\\rf-detr-medium.pth") -and [bool](Get-ChildItem "$r\\huggingface\\hub\\{HF_NAME}\\snapshots" -Recurse -Filter 'instanthmr-medium-fit2.onnx' -ErrorAction SilentlyContinue)
  data = Test-Path "$r\\data\\{rig.VERTICALS}"
}}
foreach ($k in @($t.Keys)) {{ if (Test-Path "$r\\.rig\\$k.copying") {{ $t[$k] = $false }} }}
$vh = ''
if (Test-Path "$r\\venv\\pyvenv.cfg") {{ $m = Select-String -Path "$r\\venv\\pyvenv.cfg" -Pattern '^home\\s*=\\s*(.*)$'; if ($m) {{ $vh = $m.Matches[0].Groups[1].Value.Trim() }} }}
$vt = @(Get-ChildItem "$r\\venv\\Lib\\site-packages" -Directory -Filter 'torch-*.dist-info' -ErrorAction SilentlyContinue | ForEach-Object {{ $_.Name -replace '^torch-|\\.dist-info$','' }}) -join ' '
$d = @(Get-PSDrive -PSProvider FileSystem | Where-Object {{ $_.Free -gt 0 }} | ForEach-Object {{ [ordered]@{{name = $_.Name; free = [int64]$_.Free}} }})
[ordered]@{{parts = $t; venv_home = $vh; venv_torch = $vt; drives = $d}} | ConvertTo-Json -Compress -Depth 4"""
    code, out = rig.run_ssh(cfg, rig.ps_command(ps), timeout=60)
    info = rig.last_json(out)
    if not isinstance(info, dict):
        return None
    free = {d["name"].upper(): d["free"] for d in info.get("drives", [])}
    info["free"] = free.get(r[:1].upper(), 0)
    info["c_free"] = free.get("C", 0)
    info["drives"] = free
    return info


def remote_mark(cfg, part, state):
    """<root>\\.rig\\<part>.copying while a part is copied"""
    r = cfg["host"]["root"]
    if state == "copying":
        ps = f"New-Item -ItemType Directory -Force '{r}\\.rig' | Out-Null; Set-Content -Path '{r}\\.rig\\{part}.copying' -Value (Get-Date -Format s)"
    else:
        ps = f"Remove-Item -Force -ErrorAction SilentlyContinue '{r}\\.rig\\{part}.copying'; Set-Content -Path '{r}\\.rig\\{part}.done' -Value (Get-Date -Format s)"
    return rig.run_ssh(cfg, rig.ps_command(ps), timeout=30)[0] == 0


class Progress:
    """Counts the bytes written into the SSH pipe and says how far the copy is, every two seconds"""

    def __init__(self, pipe, total, label):
        self.pipe, self.total, self.label, self.n, self.t0, self.shown = pipe, max(total, 1), label, 0, time.time(), 0.0

    def write(self, data):
        self.pipe.write(data)
        self.n += len(data)
        now = time.time()
        if now - self.shown >= 2.0:
            self.shown = now
            rate = self.n / max(now - self.t0, 0.1)
            left = (self.total - self.n) / max(rate, 1)
            print(f"\r    {self.label}: {gb(self.n)} of {gb(self.total)} ({rate / 2 ** 20:,.0f} MB/s, about {left / 60:,.0f} min left)   ",
                  end="", flush=True)
        return len(data)

    def done(self):
        print(f"\r    {self.label}: {gb(self.n)} in {(time.time() - self.t0) / 60:,.1f} min" + " " * 30, flush=True)


def send_part(cfg, src, part):
    """One part as a tar stream over SSH into the host's folder"""
    root = cfg["host"]["root"]
    files = part_files(src, part)
    total = files_size(files)
    remote_mark(cfg, part, "copying")
    err = open(os.path.join(rig.KIT, "prepare_tar_errors.txt"), "w+b")
    proc = subprocess.Popen(rig.ssh_args(cfg) + [f"tar -xf - -C {root}"], stdin=subprocess.PIPE, stdout=err, stderr=err,
                            creationflags=rig.NO_WINDOW)
    meter = Progress(proc.stdin, total, PART_NAMES[part].split(" (")[0])
    ok = True
    try:
        with tarfile.open(fileobj=meter, mode="w|", format=tarfile.PAX_FORMAT, dereference=True, bufsize=1 << 20) as tar:
            for path, name in files:
                tar.add(path, arcname=name, recursive=False)
            if part == "venv":
                data = pyvenv_cfg(src["venv"], root)
                info = tarfile.TarInfo("venv/pyvenv.cfg")
                info.size, info.mtime = len(data), time.time()
                tar.addfile(info, io.BytesIO(data))
        proc.stdin.close()
    except (OSError, ValueError) as e:                  # the host's end closed
        ok = False
        say(f"\n    the copy stopped: {e}")
        try:
            proc.stdin.close()
        except OSError:
            pass
    proc.wait()
    meter.done()
    err.seek(0)
    message = err.read().decode(errors="replace").strip()
    err.close()
    try:
        os.remove(os.path.join(rig.KIT, "prepare_tar_errors.txt"))
    except OSError:
        pass
    if not ok or proc.returncode != 0:
        say(f"    not copied whole: {message[-400:] or 'the host gave no reason'}")
        return False
    remote_mark(cfg, part, "done")
    return True


CLONE_DIRS = {"python": ["Python311"], "venv": ["venv"], "instanthmr": ["InstantHMR"], "models": ["huggingface", "roboflow"]}


def clone_plan(need, other, cuda13):
    """The parts the host can copy from its other folder"""
    if not other:
        return []
    return [p for p in need if p in CLONE_DIRS and other["parts"].get(p)
            and (p != "venv" or not cuda13 or "+cu130" in other.get("venv_torch", ""))]


def clone_command(src_root, root, folder):
    return (f'robocopy "{src_root}\\{folder}" "{root}\\{folder}" /E /COPY:DAT /DCOPY:T /R:1 /W:1 /MT:16 '
            "/NP /NFL /NDL /NJH /NJS")


def clone_part(cfg, src_root, part):
    """One part copied on the host from its other folder"""
    root = cfg["host"]["root"]
    remote_mark(cfg, part, "copying")
    t0 = time.time()
    for folder in CLONE_DIRS[part]:
        code, out = rig.run_ssh(cfg, clone_command(src_root, root, folder), timeout=3600)
        if code >= 8 or code < 0:                    # robocopy
            say(f"    {PART_NAMES[part].split(' (')[0]}: not copied whole on the host (robocopy {code}): {out[-300:]}")
            return False
    if part == "venv" and not fix_venv_home(cfg):
        say("    the environment could not be pointed at the host's own Python.")
        return False
    remote_mark(cfg, part, "done")
    say(f"    {PART_NAMES[part].split(' (')[0]}: copied on the host in {(time.time() - t0) / 60:,.1f} min")
    return True


def fix_venv_home(cfg):
    root = cfg["host"]["root"]
    ps = (f"$f = '{root}\\venv\\pyvenv.cfg'; (Get-Content $f) -replace '^home\\s*=.*', 'home = {root}\\Python311' | "
          f"Set-Content -Encoding ascii $f")
    return rig.run_ssh(cfg, rig.ps_command(ps), timeout=30)[0] == 0


def local_docker_has(image):
    try:
        return subprocess.run(["docker", "image", "inspect", image], capture_output=True, timeout=30,
                              creationflags=rig.NO_WINDOW, stdin=subprocess.DEVNULL).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def image_size(image):
    try:
        r = subprocess.run(["docker", "image", "inspect", image, "--format", "{{.Size}}"], capture_output=True, timeout=30,
                           creationflags=rig.NO_WINDOW, stdin=subprocess.DEVNULL)
        return int(r.stdout.decode().strip())
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0


def send_image(cfg, source_cmd, label, total):
    """docker save into docker load on the host"""
    load_cmd = '(where docker >nul 2>&1 && docker load) || "%ProgramFiles%\\Docker\\Docker\\resources\\bin\\docker.exe" load'
    save = subprocess.Popen(source_cmd, stdout=subprocess.PIPE, creationflags=rig.NO_WINDOW)
    load = subprocess.Popen(rig.ssh_args(cfg) + [load_cmd], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=rig.NO_WINDOW)
    meter = Progress(load.stdin, total, label)
    try:
        while True:
            chunk = save.stdout.read(1 << 20)
            if not chunk:
                break
            meter.write(chunk)
        load.stdin.close()
    except OSError as e:
        say(f"\n    the copy stopped: {e}")
    out = load.stdout.read().decode(errors="replace")
    load.wait()
    save.wait()
    meter.done()
    ok = load.returncode == 0 and save.returncode == 0
    if not ok:
        say(f"    not copied: {out.strip()[-300:]}")
    return ok


def wait_for_docker(cfg):
    while True:
        code, state = rig.kokoro(cfg, "state", timeout=60)
        if state != "DOCKER_NOT_RUNNING":
            return code, state
        say(f"   Docker Desktop is installed on {cfg['host']['label']} but not running. Open it there (in its own signed-in")
        say("   session) and wait until it says the engine is running.")
        try:
            answer = input("   Press Enter to check again, or type S to set up speech later: ").strip().lower()
        except EOFError:
            answer = "s"
        if answer == "s":
            return code, state


def public_key():
    path = os.path.join(os.path.expanduser("~"), ".ssh", "id_ed25519.pub")
    try:
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return ""


def explain_ssh_server(h):
    say(f"""
   {h['label']} does not answer on the SSH port at {h['last_address']}. On {h['label']}, open PowerShell as administrator
   and paste the block below. It switches on the OpenSSH Server (Windows fetches it from Windows Update, a few MB, when
   it is not installed), lets SSH through the firewall on every network type (the hotspot counts as a public network),
   and adds this laptop's key, so the rig logs in with the key alone and no password is stored anywhere.
""")
    explain_block()


def explain_key(h, out):
    say(f"""
   {h['label']} answers, but not to this laptop's key ({out.splitlines()[-1] if out else 'no answer'}).
   On {h['label']}, open PowerShell as administrator and paste the block below, then run Prepare again.
""")
    explain_block()


def explain_block():
    block = ssh_block()
    say(block if block else
        "   This laptop has no SSH key yet (%USERPROFILE%\\.ssh\\id_ed25519.pub). Make one with: ssh-keygen -t ed25519")


def ssh_block():
    key = public_key()
    if not key:
        return ""
    return (f"""$key = '{key}'
if (-not (Get-Service sshd -ErrorAction SilentlyContinue)) {{ Add-WindowsCapability -Online -Name OpenSSH.Server~~~~0.0.1.0 | Out-Null }}
Set-Service sshd -StartupType Automatic; Start-Service sshd
if (Get-NetFirewallRule -Name OpenSSH-Server-In-TCP -ErrorAction SilentlyContinue) {{ Set-NetFirewallRule -Name OpenSSH-Server-In-TCP -Enabled True -Profile Any }} else {{ New-NetFirewallRule -Name OpenSSH-Server-In-TCP -DisplayName 'OpenSSH SSH Server (sshd)' -Direction Inbound -Protocol TCP -LocalPort 22 -Action Allow -Profile Any | Out-Null }}
$admin = [bool](whoami /groups | Select-String 'S-1-5-32-544')
if ($admin) {{ $f = "$env:ProgramData\\ssh\\administrators_authorized_keys" }} else {{ New-Item -ItemType Directory -Force "$env:USERPROFILE\\.ssh" | Out-Null; $f = "$env:USERPROFILE\\.ssh\\authorized_keys" }}
if (-not (Test-Path $f) -or -not (Select-String -Path $f -SimpleMatch $key -Quiet)) {{ Add-Content -Path $f -Value ("`r`n" + $key) -Encoding ascii }}
if ($admin) {{ icacls $f /inheritance:r /grant '*S-1-5-32-544:F' /grant '*S-1-5-18:F' | Out-Null }}
"Computer: $env:COMPUTERNAME   User: $env:USERNAME   SSH server: $((Get-Service sshd).Status)"
""")


def pick_host(cfg, args):
    """The host to prepare"""
    if args.host and "@" not in args.host:
        label = rig.find_label(cfg, args.host)
        if not label:
            say(f"rig.json knows no host called {args.host}. Name a new one as <user>@<address> with --label.")
            return None
        return rig.select(cfg, label)
    if args.host:
        user, _, address = args.host.rpartition("@")
        label = rig.find_label(cfg, address) or args.label or address
        if label not in cfg["hosts"]:
            cfg["hosts"][label] = rig.merged(rig.HOST, {"label": label})
            cfg["order"].append(label)
        h = rig.select(cfg, label)
        h.update(user=user or h["user"], last_address=address)
        return h
    label = cfg.get("target") or (cfg["order"][0] if cfg["order"] else "")
    if label not in cfg["hosts"]:
        say("No host to prepare: name one with --host <user>@<address> --label NAME.")
        return None
    return rig.select(cfg, label)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", help="a host rig.json knows (label, computer name or address), or <user>@<address> for a new one")
    ap.add_argument("--label", help="a short name for a new host, shown on the status page")
    ap.add_argument("--root", help="the folder on the host (no spaces; default: the one in rig.json)")
    ap.add_argument("--source", choices=["laptop", "peqcufa"], default="laptop",
                    help="copy from this laptop's own copies (default) or from PEQCUFA's E: drive")
    ap.add_argument("--yes", action="store_true", help="copy without asking (downloads are still asked for)")
    ap.add_argument("--only", choices=["ssh", "copy", "app", "speech", "selftest"], help="run one step (after the SSH checks)")
    args = ap.parse_args()

    cfg = rig.load()
    h = pick_host(cfg, args)
    if h is None:
        return 1
    if args.root:
        if " " in args.root:
            say("The host's folder may not contain spaces.")
            return 1
        h["root"] = args.root.rstrip("\\")
    if args.label and args.label != h["label"]:
        say("(A host's label is kept as it is in rig.json.)")
    if not h.get("user"):
        try:
            h["user"] = input(f"Windows user name on {h['label']}: ").strip()
        except EOFError:
            h["user"] = ""
        if not h["user"]:
            return 1
    steps = [args.only] if args.only else ["copy", "app", "speech", "selftest"]
    address = h["last_address"]

    say(f"1. SSH to {h['label']} ({h['user']}@{address})")
    if not rig.port_open(address, 22, 3.0):
        found = rig.find_hosts(cfg, rig.laptop_addresses(), [h["label"]]) if h.get("host_key") else []
        if found:
            address = h["last_address"] = found[0][1]
            say(f"   found at {address} ({found[0][2]}).")
        else:
            explain_ssh_server(h)
            return 1
    say("   the SSH port answers.")

    say("2. The host's SSH key")
    key = rig.scan_key(address)
    if not key:
        say("   The host's key could not be read (ssh-keyscan).")
        return 1
    if h.get("host_key") and key != h["host_key"]:
        say(f"   The computer at {address} has another key than the one kept for {h['label']} ({rig.fingerprint(h['host_key'])}).")
        say("   It may be another computer, or the host's SSH server was installed again. Nothing was changed.")
        return 1
    if not h.get("host_key"):
        say(f"   {rig.fingerprint(key)}")
        say(f"   (On {h['label']} the same line comes from: ssh-keygen -lf C:\\ProgramData\\ssh\\ssh_host_ed25519_key.pub)")
        if not args.yes and not ask(f"   Is this {h['label']}'s key?", default_no=False):
            say("   Not kept.")
            return 1
        h["host_key"] = key
        rig.write_known(cfg)
    say(f"   kept as {rig.alias(h)}; {h['label']} is recognised at any address.")

    say("3. Key login")
    code, out = rig.run_ssh(cfg, "hostname", address, timeout=20)
    if code != 0:
        explain_key(h, out)
        rig.save(cfg)
        return 1
    h["hostname"] = out.splitlines()[-1].strip()
    say(f"   logged in with this laptop's key; the computer is {h['hostname']}.")

    say("4. The GPU")
    code, out = rig.run_ssh(cfg, "nvidia-smi --query-gpu=name,memory.total,driver_version,compute_cap --format=csv,noheader,nounits",
                            address, 30)
    m = re.match(r"\s*(.+?),\s*(\d+),\s*([\d.]+)(?:,\s*([\d.]+))?", out.splitlines()[0] if out else "")
    if code != 0 or not m:
        say(f"   No NVIDIA GPU answered ({out.splitlines()[-1] if out else 'nvidia-smi gave nothing'}). The skeleton model")
        say("   needs one, and it never runs on this laptop instead. Install the NVIDIA driver there, or choose another computer.")
        rig.save(cfg)
        return 1
    h["gpu"] = {"name": m.group(1), "memory_mb": int(m.group(2)), "driver": m.group(3), "compute_cap": m.group(4) or ""}
    say(f"   {h['gpu']['name']}, {h['gpu']['memory_mb']:,} MB, driver {h['gpu']['driver']}"
        + (f", compute capability {m.group(4)}." if m.group(4) else "."))
    cuda13 = rig.needs_cuda13(h["gpu"])
    need_driver = 580 if cuda13 else 528
    if float(m.group(3).split(".")[0]) < need_driver:
        say(f"   This driver is older than the CUDA {'13' if cuda13 else '12'} libraries need ({need_driver} or newer): "
            "update the NVIDIA driver there.")
        rig.save(cfg)
        return 1
    if cuda13:
        say("   This GPU is newer than the environment's PyTorch build for CUDA 12.6 knows: it gets the same environment")
        say("   with PyTorch for CUDA 13 (made once on this laptop).")
        if args.source == "peqcufa":
            say("   PEQCUFA's copy has the CUDA 12.6 build only: run Prepare with --source laptop for this computer.")
            return 1
    h["last_address"] = address
    rig.save(cfg)

    src = sources(cfg, args.source, h["gpu"])
    root = h["root"]
    info = probe(cfg) or {"parts": {}, "venv_home": "", "free": 0, "drives": {}, "c_free": 0}
    if info["drives"] and root[:1].upper() not in info["drives"]:
        best = max(info["drives"], key=info["drives"].get)
        say(f"   {h['label']} has no {root[:2]} drive. Run Prepare again with --root {best}:\\XRE_InstantHMR_Quest3 "
            f"(free space: {', '.join(f'{k}: {gb(v)}' for k, v in info['drives'].items())}).")
        return 1
    if cuda13 and info["parts"].get("venv") and "+cu130" not in info.get("venv_torch", ""):
        say(f"   The environment on {h['label']} has PyTorch {info.get('venv_torch') or 'of another build'}: it is copied again.")
        info["parts"]["venv"] = False
    need = [p for p in PARTS if "copy" in steps and not info["parts"].get(p)]
    plan_copy, downloads = [], []
    other_root = h.get("clone_from", "")
    other = probe(cfg, other_root) if need and other_root and other_root.lower() != root.lower() else None
    plan_clone = clone_plan(need, other, cuda13)
    need = [p for p in need if p not in plan_clone]
    make_env = cuda13 and "venv" in need and not cuda13_ready(cfg)
    if make_env:
        wheels = cuda13_wheels(cfg)
        if not wheels or not all(url for _, _, url, _ in wheels):
            say(f"   PyTorch for CUDA 13 was not found on {CUDA13_INDEX} for this environment's versions "
                f"({', '.join(f'{n} {v}' for n, v, _, _ in wheels) or 'not read'}).")
            return 1
        size = sum(n for _, _, _, n in wheels)
        downloads.append(f"PyTorch for CUDA 13 ({', '.join(f'{n} {v}' for n, v, _, _ in wheels)}), {gb(size)} from "
                         f"download.pytorch.org, onto this laptop. It goes into a copy of this laptop's environment, "
                         f"{cfg['package']['venv_cuda13']} (about {gb(files_size(part_files(dict(src, venv=cfg['package']['venv']), 'venv')))} "
                         f"on {cfg['package']['venv_cuda13'][:2]}), which is then sent to {h['label']} in place of the usual one.")
    if need:
        missing_src = [p for p in need if not source_ready(src, p) and not (p == "venv" and make_env)]
        if missing_src:
            say(f"   The copies to send from are not all here ({', '.join(missing_src)}): " +
                ("map PEQCUFA's E: drive, or run with --source laptop." if args.source == "peqcufa" else
                 "check rig.json's \"package\" folders, or run with --source peqcufa."))
            return 1
        for p in need:
            from_src = dict(src, venv=cfg["package"]["venv"]) if p == "venv" and make_env else src    # its size, near enough
            plan_copy.append((p, files_size(part_files(from_src, p))))

    speech_plan = None
    if "speech" in steps or "copy" in steps:
        rig.run_ssh(cfg, rig.ps_command(f"New-Item -ItemType Directory -Force '{root}\\app','{root}\\data' | Out-Null"), timeout=30)
        rig.send_app(cfg)
        code, state = wait_for_docker(cfg)
        image = cfg["kokoro"]["image"]
        if state == "IMAGE_MISSING":
            peq = cfg["hosts"].get("PEQCUFA")
            if local_docker_has(image):
                speech_plan = ("laptop", image_size(image))
            elif peq and h is not peq and peq.get("last_address") and rig.port_open(peq["last_address"], 22, 2.0):
                speech_plan = ("peqcufa", 0)
            else:
                speech_plan = ("download", 0)
                downloads.append(f"the Kokoro speech image {image} from ghcr.io, about 7 GB, downloaded by {h['label']} itself")
        h["docker"] = state in ("RUNNING", "STOPPED", "IMAGE_MISSING", "DOCKER_NOT_RUNNING")
        speech_state = state
    else:
        speech_state = ""

    if args.only == "ssh":
        rig.save(cfg)
        say(f"Written to rig.json: {h['label']} answers with key login and its GPU works.")
        return 0
    say(f"5. What {h['label']} still needs, in {root}")
    for p in PARTS:
        if "copy" in steps and info["parts"].get(p):
            say(f"   {PART_NAMES[p]}: already there")
    clone_size = 0
    for p in plan_clone:
        try:
            n = files_size(part_files(src, p))       # the same files as this laptop's copy
        except OSError:
            n = 0
        clone_size += n
        say(f"   {PART_NAMES[p]}: {gb(n) + ', ' if n else ''}copied on {h['label']} itself from {other_root} (not over the network)")
    for p, n in plan_copy:
        say(f"   {PART_NAMES[p]}: {gb(n)}, copied from {'this laptop' if args.source == 'laptop' else 'PEQCUFA'}")
    if speech_state in ("RUNNING", "STOPPED"):
        say("   Kokoro speech image: already there")
    elif speech_state == "DOCKER_MISSING":
        say(f"   Kokoro speech: {h['label']} has no Docker Desktop, so speech is not set up there and the trainer speaks with the")
        say("   Windows voice. For Kokoro, install Docker Desktop on it (from docker.com, about 600 MB, your own step), open it,")
        say("   and run Prepare again.")
    elif speech_state == "DOCKER_NOT_RUNNING":
        say("   Kokoro speech: set up later (Docker Desktop was not running there).")
    elif speech_plan and speech_plan[0] == "laptop":
        say(f"   Kokoro speech image: about 7 GB sent (it takes {gb(speech_plan[1])} in Docker there), copied from this laptop's Docker")
    elif speech_plan and speech_plan[0] == "peqcufa":
        say("   Kokoro speech image: about 7 GB, copied from PEQCUFA's Docker")
    total = sum(n for _, n in plan_copy)
    if total:
        say(f"   In all {gb(total)} copied over the network, nothing from the internet." if not downloads else f"   {gb(total)} copied over the network.")
    if total or clone_size:
        if info["free"] and info["free"] < (total + clone_size) * 1.05:
            say(f"   Not enough room: {root[:2]} has {gb(info['free'])} free and this needs about {gb(total + clone_size)}. "
                f"Choose another folder with --root (free space: {', '.join(f'{k}: {gb(v)}' for k, v in info['drives'].items())}).")
            return 1
    if speech_plan and info.get("c_free") and info["c_free"] < 25 * 2 ** 30:
        say(f"   Docker keeps its images on C: there, which has {gb(info['c_free'])} free; the speech image needs about 19 GB.")
    if downloads:
        say("   Downloads (the only ones):")
        for d in downloads:
            say(f"     - {d}")
    if not plan_copy and not plan_clone and not speech_plan:
        say("   Nothing to copy.")
    elif (downloads or not args.yes) and not ask("   Go ahead" + (", with the download above?" if downloads else "?")):
        say("   Nothing copied or downloaded.")
        return 1

    say("6. Copying")
    if make_env and not make_cuda13_env(cfg):          # first, on this laptop
        rig.save(cfg)
        return 1
    if plan_clone:
        rig.run_ssh(cfg, rig.ps_command(f"New-Item -ItemType Directory -Force '{root}' | Out-Null"), timeout=30)
        say(f"   on {h['label']}, from {other_root} (several minutes, no progress shown)...")
    for p in plan_clone:
        if not clone_part(cfg, other_root, p):
            say("   Stopped. Run Prepare again to go on (parts already copied are kept).")
            rig.save(cfg)
            return 1
    for p, _ in plan_copy:
        if not send_part(cfg, src, p):
            say("   Stopped. Run Prepare again to go on (parts already copied are kept).")
            rig.save(cfg)
            return 1
    if "copy" in steps and info["parts"].get("venv") and info.get("venv_home") and info["venv_home"].lower() != f"{root}\\Python311".lower():
        say("   the environment pointed at the host's own Python." if fix_venv_home(cfg) else "   the environment could not be pointed at the host's Python.")
    if speech_plan:
        image = cfg["kokoro"]["image"]
        if speech_plan[0] == "laptop":
            ok = send_image(cfg, ["docker", "save", image], "Kokoro speech image", int(7 * 2 ** 30))
        elif speech_plan[0] == "peqcufa":
            pcfg = rig.load()
            rig.select(pcfg, "PEQCUFA")
            ok = send_image(cfg, rig.ssh_args(pcfg) + [f"docker save {image}"], "Kokoro speech image", int(7 * 2 ** 30))
        else:
            say("    downloading on the host (several minutes)...")
            code, out = rig.run_ssh(cfg, f"docker pull {image}", timeout=3600)
            ok = code == 0
            if not ok:
                say(f"    not downloaded: {out[-300:]}")
        if not ok:
            say("   Speech is not set up yet; run Prepare again to try once more. The rest goes on.")
    if not plan_copy and not plan_clone and not speech_plan:
        say("   nothing to copy.")

    if "app" in steps or "copy" in steps:
        say("7. The service's app and the rig's host scripts")
        rig.run_ssh(cfg, rig.ps_command(f"New-Item -ItemType Directory -Force '{root}\\app','{root}\\data' | Out-Null"), timeout=30)
        ok, out = rig.send_app(cfg)
        say("   sent." if ok else f"   not sent: {out}")
        if not ok:
            rig.save(cfg)
            return 1

    if "selftest" in steps:
        say("8. Checks on the host")
        say("   The posture model on its GPU (the first load takes a minute or two)...")
        code, out = rig.run_ssh(cfg, f'{root}\\venv\\Scripts\\python.exe {root}\\app\\host_selftest.py', timeout=900)
        result = parse_line(out, "SELFTEST ")
        result["time"] = rig.now_text()
        h["selftest"] = result
        say(f"   {'passed' if result.get('ok') else 'FAILED'}: {result.get('message') or result.get('error')}")
        if h.get("docker"):
            code, state = rig.kokoro(cfg, "state", timeout=60)
            if state in ("RUNNING", "STOPPED"):
                say("   Kokoro speech with no network (a throwaway copy; up to a few minutes)...")
                code, out = rig.run_ssh(cfg, f'{root}\\venv\\Scripts\\python.exe {root}\\app\\host_speech_test.py {rig.kokoro_image(cfg)}',
                                        timeout=900)
                result = parse_line(out, "SPEECHTEST ")
                result["time"] = rig.now_text()
                h["speech_test"] = result
                say(f"   {'passed' if result.get('ok') else 'FAILED'}: {result.get('message') or result.get('error')}")
            else:
                say(f"   Kokoro speech: not checked ({state.replace('_', ' ').lower() or 'no answer'}).")

    if not args.only:                                 # a whole Prepare
        h["prepared"] = rig.now_text()
        cfg["target"] = h["label"]
    rig.save(cfg)
    if args.only:
        say("Written to rig.json.")
        return 0
    ready = h["selftest"].get("ok") and (not h.get("docker") or h["speech_test"].get("ok"))
    say(f"9. Written to rig.json. {h['label']} is {'ready' if ready else 'not ready yet (see above)'}." +
        (" On the day, run \"Start presentation.cmd\"." if ready else ""))
    return 0 if ready else 1


def parse_line(out, prefix):
    line = next((ln for ln in reversed(out.splitlines()) if ln.startswith(prefix)), "")
    try:
        return json.loads(line[len(prefix):]) if line else {"ok": False, "error": out[-400:]}
    except ValueError:
        return {"ok": False, "error": out[-400:]}


if __name__ == "__main__":
    sys.exit(main())
