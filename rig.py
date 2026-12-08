"""Shared parts of the start kit: settings, SSH to GPU hosts, network finding, certificates"""

import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

KIT = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(KIT)
PROJECT = os.path.dirname(TOOLS)
RIG_FILE = os.path.join(KIT, "rig.json")
KNOWN = os.path.join(KIT, "known_hosts")
DATA = os.path.join(PROJECT, "05_Data", "InstantHMR_Test")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SYSTEM_SSH = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "OpenSSH")

# Settings that are not addresses
DEFAULT = {
    "order": [],
    "target": "",
    "hosts": {},
    "active": {},                 # written by Start
    "kokoro": {"image": "ghcr.io/remsky/kokoro-fastapi-gpu:latest", "container": "ite-kokoro"},
    "ports": {"phone": 8443, "cameras": 8444, "bridge": 18500, "skeletons": 8452, "devices": 8453, "kokoro_host": 8880,
              "kokoro": 8456, "kinesync": 8470, "markers": 8480, "status": 8490, "refine": 8495},
    "laptop": {"pose_python": r"D:\Caches\Python\xre-pose-quest3\Scripts\python.exe",
               "model_python": r"D:\Caches\venvs\instanthmr_quest3\Scripts\python.exe",
               "pose_certs": r"D:\Caches\PoseCams",               # the phone page's usual certificate
               "rig_certs": r"D:\Caches\PortableRig\certs",
               "hotspot_prefix": "192.168.137."},                 # Windows Mobile Hotspot's own network
    "package": {"python": os.path.expandvars(r"%LOCALAPPDATA%\Programs\Python\Python311"),
                "venv": r"D:\Caches\venvs\instanthmr_quest3",
                "instanthmr": r"D:\Caches\InstantHMR",
                "hf_model": r"D:\Caches\huggingface\hub\models--momolesang--InstantHMR",
                "rfdetr": os.path.join(os.path.expanduser("~"), ".roboflow", "models", "rf-detr-medium.pth"),
                "venv_cuda13": r"D:\Caches\venvs\instanthmr-cu130"},
}
HOST = {"label": "", "user": "", "hostname": "", "last_address": "", "host_key": "", "root": r"C:\XRE_InstantHMR_Quest3",
        "gpu": {"name": "", "memory_mb": 0, "driver": ""}, "docker": False, "prepared": "", "selftest": {},
        "speech_test": {},
        "clone_from": ""}


def merged(base, over):
    out = dict(base)
    for k, v in (over or {}).items():
        out[k] = merged(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) and base.get(k) else v
    return out


def load(path=RIG_FILE):
    """rig.json over the defaults, each host over the host defaults"""
    try:
        with open(path, encoding="utf-8") as f:
            cfg = merged(DEFAULT, json.load(f))
    except (OSError, ValueError):
        cfg = json.loads(json.dumps(DEFAULT))
    cfg["hosts"] = {label: merged(HOST, dict(h, label=label)) for label, h in cfg["hosts"].items()}
    cfg["order"] = [x for x in cfg["order"] if x in cfg["hosts"]] + [x for x in cfg["hosts"] if x not in cfg["order"]]
    if cfg["order"]:
        select(cfg, cfg["order"][0])
    if path == RIG_FILE:
        write_known(cfg)
    return cfg


def select(cfg, label):
    """Makes the host with this label the one the SSH helpers use"""
    cfg["host"] = cfg["hosts"][label]
    return cfg["host"]


def save(cfg, path=RIG_FILE):
    out = {k: v for k, v in cfg.items() if k != "host"}
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(out, f, indent=2)
    os.replace(path + ".tmp", path)
    if path == RIG_FILE:
        write_known(cfg)


def find_label(cfg, name):
    """The host label for a label, host name or address, or None"""
    name = (name or "").strip().lower()
    for label, h in cfg["hosts"].items():
        if name in (label.lower(), h.get("hostname", "").lower(), h.get("last_address", "")):
            return label
    return None


def tool(name):
    """Windows' own OpenSSH tool, else the one on the path"""
    exe = os.path.join(SYSTEM_SSH, name + ".exe")
    return exe if os.path.exists(exe) else name


def alias(h):
    return "xre-gpu-" + re.sub(r"[^a-z0-9-]+", "-", h["label"].lower()).strip("-")


def write_known(cfg, known=KNOWN):
    """This folder's known_hosts, from the host keys in rig.json"""
    lines = [f"{alias(h)} {h['host_key']}\n" for h in cfg["hosts"].values() if h.get("host_key")]
    try:
        with open(known, encoding="utf-8") as f:
            if f.readlines() == lines:
                return
    except OSError:
        pass
    with open(known, "w", encoding="utf-8") as f:
        f.writelines(lines)


def ssh_options(h, known=KNOWN):
    """Key login only"""
    opts = ["-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "ConnectionAttempts=3"]
    if h.get("host_key"):
        opts += ["-o", f"UserKnownHostsFile={known.replace(os.sep, '/')}", "-o", f"HostKeyAlias={alias(h)}",
                 "-o", "StrictHostKeyChecking=yes"]
    return opts


def ssh_args(cfg, address=None, extra=(), known=KNOWN):
    h = cfg["host"]
    to = address or h["last_address"]
    bind = []
    if to.startswith("169.254.") and h.get("cable_bind"):
        bind = ["-o", f"BindAddress={h['cable_bind']}"]
    return [tool("ssh")] + ssh_options(h, known) + bind + list(extra) + [f"{h['user']}@{to}"]


def scp_args(cfg, known=KNOWN):
    return [tool("scp"), "-q"] + ssh_options(cfg["host"], known)


def remote_path(cfg, address, *parts):
    """user@address:E:/root/part/part for scp to a Windows host"""
    h = cfg["host"]
    return f"{h['user']}@{address or h['last_address']}:" + "/".join([h["root"].replace("\\", "/")] + list(parts))


def run_ssh(cfg, command, address=None, timeout=60, stdin=None):
    """Runs a command on the GPU host"""
    try:
        r = subprocess.run(ssh_args(cfg, address) + [command], capture_output=True, timeout=timeout, creationflags=NO_WINDOW,
                           **({"input": stdin} if stdin is not None else {"stdin": subprocess.DEVNULL}))
        out = (r.stdout + r.stderr).decode("utf-8", errors="replace").strip()
        return r.returncode, out
    except (OSError, subprocess.TimeoutExpired) as e:
        return 255, str(e)


def ps_command(script):
    """A PowerShell script as one command line any Windows shell runs unchanged"""
    import base64
    script = "$ProgressPreference = 'SilentlyContinue'\n" + script
    return "powershell -NoProfile -NonInteractive -EncodedCommand " + base64.b64encode(script.encode("utf-16-le")).decode()


def needs_cuda13(gpu):
    cap = str((gpu or {}).get("compute_cap") or "")
    try:
        return float(cap) >= 10.0
    except ValueError:
        return bool(re.search(r"RTX\s*50\d\d", (gpu or {}).get("name", "")))


def last_json(out):
    """The last line of a command's output that is a JSON object, or None"""
    import json
    for line in reversed((out or "").splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                continue
    return None


def scan_key(address, timeout=2, tries=2):
    """The host's ed25519 SSH key as "ssh-ed25519 AAAA...", or "" when it does not answer"""
    for _ in range(max(1, tries)):
        try:
            r = subprocess.run([tool("ssh-keyscan"), "-T", str(timeout), "-t", "ed25519", address], capture_output=True,
                               timeout=timeout + 3, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        except (OSError, subprocess.TimeoutExpired):
            continue
        for line in r.stdout.decode(errors="replace").splitlines():
            parts = line.split()
            if len(parts) >= 3 and not line.startswith("#") and parts[1] == "ssh-ed25519":
                return f"{parts[1]} {parts[2]}"
    return ""


def fingerprint(key):
    """SHA256 fingerprint of an "ssh-ed25519 AAAA..." key, as ssh-keygen -l prints it"""
    import base64
    import hashlib
    blob = base64.b64decode(key.split()[1])
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def laptop_addresses():
    """The laptop's IPv4 addresses that are up, loopback left out"""
    ps = ("$ad = @{}; Get-NetAdapter -IncludeHidden -ErrorAction SilentlyContinue | ForEach-Object { $ad[[int]$_.ifIndex] = $_.InterfaceDescription }; "
          "$pr = @{}; Get-NetConnectionProfile -ErrorAction SilentlyContinue | ForEach-Object { $pr[[int]$_.InterfaceIndex] = $_.Name }; "
          "$gw = @{}; Get-NetRoute -AddressFamily IPv4 -DestinationPrefix 0.0.0.0/0 -ErrorAction SilentlyContinue | ForEach-Object { $gw[[int]$_.InterfaceIndex] = $true }; "
          "@(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.AddressState -eq 'Preferred' } | ForEach-Object { "
          "[pscustomobject]@{IPAddress=$_.IPAddress; PrefixLength=[int]$_.PrefixLength; InterfaceAlias=$_.InterfaceAlias; "
          "Description=[string]$ad[[int]$_.InterfaceIndex]; Network=[string]$pr[[int]$_.InterfaceIndex]; "
          "Gateway=[bool]$gw[[int]$_.InterfaceIndex]; Index=[int]$_.InterfaceIndex} }) | ConvertTo-Json -Compress")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=30, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        rows = json.loads(r.stdout.decode(errors="replace") or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    rows = rows if isinstance(rows, list) else [rows]
    out = []
    for row in rows:
        a = str(row.get("IPAddress", ""))
        if not a or a.startswith("127."):
            continue
        out.append({"address": a, "prefix": int(row.get("PrefixLength") or 24), "alias": str(row.get("InterfaceAlias", "")),
                    "description": str(row.get("Description") or ""), "network": str(row.get("Network") or ""),
                    "gateway": bool(row.get("Gateway")), "index": int(row.get("Index") or 0)})
    return out


TETHER = ("remote ndis", "rndis", "apple mobile device ethernet", "iphone usb", "android usb ethernet", "usb tethering")


def link_local(a):
    return a["address"].startswith("169.254.")


def wifi(a):
    return bool(re.search(r"wi-?fi|wireless|wlan|802\.11", (a["alias"] + " " + a.get("description", "")).lower()))


def kind(a):
    """What a laptop network is for the rig"""
    if hotspot([a]):
        return "hotspot"
    text = (a["alias"] + " " + a.get("description", "")).lower()
    if any(w in text for w in TETHER):
        return "tether"
    if virtual(a):
        return "virtual"
    if not wifi(a) and (link_local(a) or not a.get("gateway", True)):
        return "cable"
    return "network"


def hotspot(addrs, prefix="192.168.137."):
    """The laptop's address on its own Mobile Hotspot, or None while the hotspot is off"""
    for a in addrs:
        desc = a.get("description", "").lower()
        if "wi-fi direct virtual" in desc or (a["address"].startswith(prefix) and a["alias"].startswith("Local Area Connection")):
            return a
    return None


VIRTUAL = ("vethernet", "wsl", "docker", "hyper-v", "virtualbox", "vmware", "loopback", "tailscale", "zerotier", "pangp",
           "globalprotect", "tap-", "tap adapter", "openvpn", "nordvpn", "wireguard", "anyconnect", "fortinet", "wintun",
           "bluetooth", "npcap", "virtual ethernet")


def virtual(a):
    if hotspot([a]):
        return False
    text = (a["alias"] + " " + a.get("description", "")).lower()
    return any(w in text for w in VIRTUAL)


def usable(addrs):
    return [a for a in addrs if not virtual(a) and kind(a) != "tether" and (not link_local(a) or kind(a) == "cable")]


def network_name(a):
    """How a network is named on the status page"""
    k = kind(a)
    if k == "hotspot":
        return "this laptop's Mobile Hotspot"
    if k == "cable":
        return "the cable (no router)"
    if k == "tether":
        return "a phone's USB tether"
    name = "Wi-Fi" if wifi(a) else "Ethernet"
    return f"{name} {a['network']}".strip() if a.get("network") else name


def subnet_of(a):
    """The /24 around an address, as a list of the other addresses"""
    net = ipaddress.ip_network(f"{a['address']}/{max(24, a['prefix'])}", strict=False)
    return [str(h) for h in net.hosts() if str(h) != a["address"]]


def same_network(ip, a):
    try:
        return ipaddress.ip_address(ip) in ipaddress.ip_network(f"{a['address']}/{a['prefix']}", strict=False)
    except ValueError:
        return False


def port_open(address, port, timeout=0.4):
    try:
        with socket.create_connection((address, port), timeout=timeout):
            return True
    except OSError:
        return False


def scan(addresses, port=22, timeout=0.4):
    """The addresses with the port open, scanned in parallel"""
    with ThreadPoolExecutor(64) as ex:
        hits = ex.map(lambda ip: (ip, port_open(ip, port, timeout)), addresses)
    return [ip for ip, ok in hits if ok]


def resolve_name(name, timeout=3.0):
    """A computer name to an IPv4 address on the local network, or raises OSError"""
    ex = ThreadPoolExecutor(1)
    fut = ex.submit(socket.gethostbyname, name)
    try:
        return fut.result(timeout)
    except Exception as e:
        raise OSError(str(e))
    finally:
        ex.shutdown(wait=False)


def cable_neighbors(nets):
    """The addresses Windows has seen on the laptop's cable networks"""
    idx = sorted({a.get("index") for a in nets if kind(a) == "cable" and a.get("index")})
    if not idx:
        return []
    ps = (f"@(Get-NetNeighbor -AddressFamily IPv4 -InterfaceIndex {','.join(map(str, idx))} -ErrorAction SilentlyContinue | "
          "Where-Object { $_.State -in 'Reachable','Stale','Delay','Probe','Permanent' } | ForEach-Object { $_.IPAddress }) | ConvertTo-Json -Compress")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=20, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        ips = json.loads(r.stdout.decode(errors="replace") or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    ips = ips if isinstance(ips, list) else [ips]
    out = []
    for ip in ips:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if a.is_multicast or str(a).endswith(".255") or a.is_unspecified:
            continue
        out.append(str(a))
    return out


def find_hosts(cfg, addrs, labels=None, scan_fn=scan, key_fn=scan_key, resolve=resolve_name, neighbors=cable_neighbors):
    labels = [x for x in (labels or cfg["order"]) if x in cfg["hosts"]]
    nets = usable(addrs)
    hs = hotspot(nets, cfg["laptop"]["hotspot_prefix"])
    cables = [a for a in nets if kind(a) == "cable"]
    keys = {cfg["hosts"][x]["host_key"]: x for x in labels if cfg["hosts"][x].get("host_key")}
    found, tried = {}, set()

    def laptop_side(ip):
        return next((a for a in nets if same_network(ip, a)), None)

    def check(label):
        h, seen = cfg["hosts"][label], []
        names = [(h.get("last_address"), "at its last address"), (h.get("cable_address"), "at its cable address"),
                 (h.get("hostname"), "by its name")]
        if cables:                                  # a cable first
            names = [(h.get("cable_address"), "at its cable address")] + \
                    ([(h["hostname"] + ".local", "by its name on the cable")] if h.get("hostname") else []) + \
                    [n for n in names if n[1] != "at its cable address"]
        for name, how in names:
            if not name:
                continue
            try:
                ip = resolve(name)
            except OSError:
                continue
            if ip in seen:
                continue
            seen.append(ip)
            side = laptop_side(ip)
            if side and scan_fn([ip]) and (key_fn(ip) == h["host_key"] if h.get("host_key") else True):
                return (label, ip, how, side["address"]), seen
        return None, seen

    if labels:
        with ThreadPoolExecutor(len(labels)) as ex:
            for hit, seen in ex.map(check, labels):
                tried.update(seen)
                if hit:
                    found[hit[0]] = hit
    on_cable = lambda: any(kind(laptop_side(f[1]) or {"address": "", "alias": ""}) == "cable" for f in found.values())
    if keys and cables and not on_cable():
        ips = [ip for ip in neighbors(cables) if ip not in tried and laptop_side(ip) in cables]
        open_ips = (scan_fn(ips) or scan_fn(ips)) if ips else []
        tried.update(ips)
        for ip, key in zip(open_ips, map(key_fn, open_ips)):
            label = keys.get(key)
            if label:
                found[label] = (label, ip, "found on the cable", laptop_side(ip)["address"])
    if keys and not on_cable() and not (hs and any(f[3] == hs["address"] for f in found.values())):
        for a in sorted(nets, key=lambda n: n is not hs):
            if found and a is not hs:
                break                                       # something found already
            if link_local(a):
                continue                                    # a /16 is too large to scan
            open_ips = scan_fn([ip for ip in subnet_of(a) if ip not in tried])
            with ThreadPoolExecutor(max(1, min(16, len(open_ips)))) as ex:
                for ip, key in zip(open_ips, ex.map(key_fn, open_ips)):
                    label = keys.get(key)
                    if label and label not in found:
                        found[label] = (label, ip, f"found on {network_name(a)}", a["address"])
    rank = {x: i for i, x in enumerate(labels)}

    def place(f):
        side = laptop_side(f[1])
        return (0 if side and kind(side) == "cable" else 1 if hs and f[3] == hs["address"] else 2, rank[f[0]])
    return sorted(found.values(), key=place)


def link_of(addrs, ip):
    """The laptop network a host address is on, with its kind"""
    side = next((a for a in usable(addrs) if same_network(ip, a)), None)
    return {"kind": kind(side), "name": network_name(side)} if side else {"kind": "", "name": ""}


def internet_route(addrs):
    up = [a for a in addrs if a.get("gateway") and not virtual(a)]
    a = next((x for x in up if kind(x) == "tether"), None) or (up[0] if up else None)
    return {"kind": kind(a), "name": network_name(a)} if a else {"kind": "", "name": ""}


def why_not_found(cfg, addrs, labels):
    nets = usable(addrs)
    names = " or ".join(labels) or "the GPU host"
    if not nets:
        return ("This laptop is on no network. Switch on Mobile Hotspot in Quick Settings (or join the phone's hotspot), "
                f"connect {names} and the phones to it, and start again.")
    return (f"{names} was not found on " + ", ".join(f"{network_name(a)} ({a['address']})" for a in nets) +
            f". Check it is switched on, awake, signed in and joined to the same network as this laptop.")


def on_charger():
    """Whether this laptop runs on its charger"""
    ps = ("$b = @(Get-CimInstance -Namespace root/wmi -ClassName BatteryStatus -ErrorAction SilentlyContinue | Select-Object -First 1); "
          "if ($b) { [string]$b[0].PowerOnline } else { $w = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1; "
          "if ($w) { [string]($w.BatteryStatus -ne 1) } else { '' } }")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=20, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        text = r.stdout.decode(errors="replace").strip().lower()
    except (OSError, subprocess.TimeoutExpired):
        return None
    return True if text == "true" else False if text == "false" else None


def mapped_drives():
    """The laptop's mapped network drives"""
    ps = ("@(Get-SmbMapping -ErrorAction SilentlyContinue | ForEach-Object { [pscustomobject]@{drive=$_.LocalPath; "
          "remote=$_.RemotePath; status=[string]$_.Status} }) | ConvertTo-Json -Compress")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=20, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        rows = json.loads(r.stdout.decode(errors="replace") or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    return rows if isinstance(rows, list) else [rows]


def drives_of_absent_hosts(cfg, using, drives=None):
    """Mapped drives that lead to a known GPU computer other than the one in use"""
    out = []
    for d in (mapped_drives() if drives is None else drives):
        remote = str(d.get("remote", "")).lower()
        for label, h in cfg["hosts"].items():
            name = h.get("hostname", "").lower()
            if label != using and name and remote.startswith(f"\\\\{name}\\"):
                out.append((str(d.get("drive", "")), label))
    return out


def find_openssl():
    for candidate in (shutil.which("openssl"), r"C:\Program Files\Git\usr\bin\openssl.exe", r"C:\Program Files\Git\mingw64\bin\openssl.exe"):
        if candidate and os.path.exists(candidate):
            return candidate
    return None


def cert_addresses(cert):
    """The IP addresses a certificate covers"""
    openssl = find_openssl()
    if not openssl or not os.path.exists(cert):
        return []
    r = subprocess.run([openssl, "x509", "-in", cert, "-noout", "-text"], capture_output=True, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    return re.findall(r"IP Address:([0-9.]+)", r.stdout.decode(errors="replace"))


def cert_folder(cfg, ip):
    """The folder of the phone page's certificate for this address"""
    usual = cfg["laptop"]["pose_certs"]
    if ip in cert_addresses(os.path.join(usual, "cert.pem")):
        return usual, False
    folder = os.path.join(cfg["laptop"]["rig_certs"], ip)
    cert, key = os.path.join(folder, "cert.pem"), os.path.join(folder, "key.pem")
    if os.path.exists(cert) and os.path.exists(key) and ip in cert_addresses(cert):
        return folder, False
    openssl = find_openssl()
    if openssl is None:
        raise OSError("openssl was not found, so no certificate can be made for the phone page")
    os.makedirs(folder, exist_ok=True)
    r = subprocess.run([openssl, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", key, "-out", cert, "-days", "3650",
                        "-subj", "/CN=Lift Trainer cameras", "-addext", f"subjectAltName=IP:{ip},IP:127.0.0.1,DNS:localhost"],
                       capture_output=True, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    if r.returncode != 0 or not os.path.exists(cert):
        raise OSError("the phone page's certificate was not made: " + r.stderr.decode(errors="replace")[-200:])
    return folder, True


def http_json(url, timeout=1.5):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except Exception:
        return None


def http_up(url, timeout=1.0):
    """Whether anything answers HTTP at url"""
    try:
        urllib.request.urlopen(url, timeout=timeout).close()
        return True
    except urllib.error.HTTPError:
        return True
    except Exception:
        return False


def processes(name_like, cmd_like):
    """The processes whose name and command line match the PowerShell -like patterns"""
    ps = (f"@(Get-CimInstance Win32_Process | Where-Object {{ $_.Name -like '{name_like}' -and $_.CommandLine -like '{cmd_like}' }} | "
          "Select-Object ProcessId, CommandLine) | ConvertTo-Json -Compress")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=30, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        rows = json.loads(r.stdout.decode(errors="replace") or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    rows = rows if isinstance(rows, list) else [rows]
    return [(int(x["ProcessId"]), x.get("CommandLine") or "") for x in rows if x]


def kill(name_like, cmd_like):
    found = processes(name_like, cmd_like)
    for pid, _ in found:
        subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"], capture_output=True, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    return len(found)


def window_line(title, command):
    """The cmd line that starts a command in its own minimised window"""
    return f'cmd /c start "{title}" /min ' + subprocess.list2cmdline(list(command))


def window(title, command, cwd):
    """Starts a command in its own minimised window, as the project's start files do"""
    subprocess.Popen(window_line(title, command), cwd=cwd, creationflags=NO_WINDOW)


def now_text():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def camera_follows_network():
    return os.path.exists(os.path.join(TOOLS, "PoseCams", "phone_network.py"))


SET_FILE = os.path.join(PROJECT, "05_Data", "Settings", "tracking.json")
# The set's own parts the kit does not run on this laptop
NOT_ON_LAPTOP = ("skeletons", "speech", "steamvr")
SET_KEYS = {"objects": "markers"}


def set_parts(path=SET_FILE):
    """The Quest set's own list of services"""
    try:
        with open(path, encoding="utf-8") as f:
            parts = json.load(f).get("parts") or []
    except (OSError, ValueError):
        return None
    return {SET_KEYS.get(x.get("key"), x.get("key")): x for x in parts if x.get("key") and x.get("key") not in NOT_ON_LAPTOP}


def laptop_services(cfg, phone_host="", cert_dir="", parts=None):
    """This laptop's services"""
    p, lap = cfg["ports"], cfg["laptop"]
    t = lambda *parts: os.path.join(TOOLS, *parts)
    cams = [lap["pose_python"], t("PoseCams", "pose_cams.py")]       # no --show
    if phone_host and not camera_follows_network():
        cams += ["--phone-host", phone_host]
        if cert_dir:
            cams += ["--cert-dir", cert_dir]
    known = [
        {"key": "bridge", "name": "Kinect", "command": [t("KinectLive", "bin", "KinectBridge.exe"), "--port", str(p["bridge"]), "--kinect"],
         "cwd": t("KinectLive"), "url": f"http://127.0.0.1:{p['bridge']}/color.json", "kill": ("KinectBridge.exe", "*")},
        {"key": "cameras", "name": "Camera service", "command": cams, "cwd": t("PoseCams"),
         "url": f"http://127.0.0.1:{p['cameras']}/state", "kill": ("python*.exe", "*\\PoseCams\\pose_cams.py*")},
        {"key": "devices", "name": "Headset reader", "command": [lap["model_python"], t("InstantHMR_Test", "tracked_devices.py")],
         "cwd": t("InstantHMR_Test"), "url": f"http://127.0.0.1:{p['devices']}/devices", "kill": ("python*.exe", "*\\tracked_devices.py*")},
        {"key": "kinesync", "name": "Kinesync", "command": [lap["model_python"], t("Kinesync", "kinesync.py")], "cwd": t("Kinesync"),
         "url": f"http://127.0.0.1:{p['kinesync']}/api/config", "kill": ("python*.exe", "*\\Kinesync\\kinesync.py*")},
        {"key": "markers", "name": "Object markers", "command": [lap["model_python"], t("ObjectMarkers", "object_markers.py")],
         "cwd": t("ObjectMarkers"), "url": f"http://127.0.0.1:{p['markers']}/status", "kill": ("python*.exe", "*\\object_markers.py*")},
    ]
    parts = set_parts() if parts is None else parts
    if not parts:
        return known                                   # no list to follow
    out = [s for s in known if s["key"] in parts]
    for key, x in parts.items():
        if any(s["key"] == key for s in known) or not x.get("exe"):
            continue
        exe = x["exe"] if os.path.isabs(x["exe"]) else os.path.join(PROJECT, x["exe"])
        cwd = x.get("cwd") or ""
        cwd = cwd if os.path.isabs(cwd) else os.path.join(PROJECT, cwd)
        match = x.get("match") or os.path.basename(exe)
        out.append({"key": key, "name": x.get("name") or key, "command": [exe] + (x.get("args") or "").split(), "cwd": cwd,
                    "url": x.get("check") or "", "kill": ("*", f"*{match}*")})
    return out


SET_NAMES = ("KinectBridge.exe", "pose_cams.py", "tracked_devices.py", "object_markers.py", "kinesync.py", "RoomSurfaces.exe",
             "8452:127.0.0.1:8452")
SET_PORTS = (18500, 8443, 8444, 8453, 8480, 8470, 18496, 8452)


def set_of(*command_lines):
    quest = os.path.normcase(PROJECT)
    for cl in command_lines:
        low = (cl or "").lower()
        if quest in os.path.normcase(low) or re.search(r"_quest3|-quest3", low):
            return "Quest"
    return "VIVE"


def set_processes():
    """The processes of either set, found by name or by a shared port they listen on"""
    names = " -or ".join(f"$_.CommandLine -like '*{n}*'" for n in SET_NAMES)
    ps = (f"$ports = @(Get-NetTCPConnection -State Listen -LocalPort {','.join(map(str, SET_PORTS))} -ErrorAction SilentlyContinue | "
          "Select-Object -ExpandProperty OwningProcess -Unique)\n"
          "$all = @(Get-CimInstance Win32_Process)\n$by = @{}; foreach ($p in $all) { $by[[int]$p.ProcessId] = $p }\n"
          f"@($all | Where-Object {{ $_.CommandLine -and (({names}) -or ($ports -contains [int]$_.ProcessId)) -and "
          "$_.CommandLine -notlike '*Get-CimInstance*' } | ForEach-Object { $pp = $by[[int]$_.ParentProcessId]; "
          "[ordered]@{pid = [int]$_.ProcessId; name = $_.Name; cmd = $_.CommandLine; parent = [int]$_.ParentProcessId; "
          "pcmd = $(if ($pp) { [string]$pp.CommandLine } else { '' })} }) | ConvertTo-Json -Compress")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=40, creationflags=NO_WINDOW,
                           stdin=subprocess.DEVNULL)
        rows = json.loads(r.stdout.decode(errors="replace") or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    rows = rows if isinstance(rows, list) else [rows]
    return [(int(x["pid"]), x.get("name") or "", x.get("cmd") or "", x.get("pcmd") or "", int(x.get("parent") or 0)) for x in rows if x]


def vive_set_running(rows=None):
    out = []
    for pid, name, cmd, pcmd, _ in (set_processes() if rows is None else rows):
        script = next((n for n in SET_NAMES if n in cmd), "")
        parent = pcmd if script and script in pcmd else ""
        if set_of(cmd, parent) == "VIVE":
            out.append((pid, re.sub(r"\s+", " ", cmd).strip()))
    return out


def short(text, n=140):
    return text if len(text) <= n else text[:n] + "..."


def stop_pids(pids):
    for pid in pids:
        subprocess.run(["taskkill", "/PID", str(pid), "/F", "/T"], capture_output=True, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)


ACTIVE_SET = os.path.join(PROJECT, "active_set.json")


def mark_quest_active(path=ACTIVE_SET, now=None):
    """Says the Quest set is the one running, in Switch-Set's own file and form"""
    data = {"set": "Quest", "root": PROJECT, "at": now or time.strftime("%Y-%m-%dT%H:%M:%S")}
    try:
        with open(path + ".tmp", "w", encoding="utf-8-sig", newline="\r\n") as f:
            json.dump(data, f, indent=4)
        os.replace(path + ".tmp", path)
        return True
    except OSError:
        return False


def port_of(url):
    m = re.match(r"https?://[^/:]+:(\d+)", url or "")
    return int(m.group(1)) if m else 0


def script_of(svc):
    """The file name of the script or program a service runs"""
    return os.path.basename(next((c for c in reversed(svc["command"]) if c.lower().endswith((".py", ".exe"))), ""))


def port_processes(port):
    """The processes listening on a port, each with the process that started it"""
    ps = (f"$ids = @(Get-NetTCPConnection -State Listen -LocalPort {int(port)} -ErrorAction SilentlyContinue | "
          "Select-Object -ExpandProperty OwningProcess -Unique)\n"
          "@($ids | ForEach-Object { $p = Get-CimInstance Win32_Process -Filter \"ProcessId=$_\"; if ($p) { "
          "$pp = Get-CimInstance Win32_Process -Filter \"ProcessId=$($p.ParentProcessId)\"; "
          "[ordered]@{pid = [int]$p.ProcessId; cmd = [string]$p.CommandLine; parent = [int]$p.ParentProcessId; "
          "pcmd = $(if ($pp) { [string]$pp.CommandLine } else { '' })} } }) | ConvertTo-Json -Compress")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=30, creationflags=NO_WINDOW,
                           stdin=subprocess.DEVNULL)
        rows = json.loads(r.stdout.decode(errors="replace") or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    rows = rows if isinstance(rows, list) else [rows]
    return [(int(x["pid"]), x.get("cmd") or "", int(x.get("parent") or 0), x.get("pcmd") or "") for x in rows if x]


def stop_service(svc, found=None):
    """Stops one of this laptop's services"""
    n = kill(*svc["kill"])
    port, name = port_of(svc.get("url", "")), script_of(svc).lower()
    if port and name:
        pids = [pp if pp and name in pcmd.lower() else pid
                for pid, cmd, pp, pcmd in (port_processes(port) if found is None else found) if name in cmd.lower()]
        stop_pids(sorted(set(pids)))
        n += len(pids)
    return n


def start_service(svc):
    window(svc["name"], svc["command"], svc["cwd"])


def wait_for(url, seconds, every=1.0):
    end = time.time() + seconds
    while time.time() < end:
        if http_up(url):
            return True
        time.sleep(every)
    return False


def tunnel_args(cfg, address):
    p = cfg["ports"]
    extra = ["-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=4",
             "-R", f"{p['cameras']}:127.0.0.1:{p['cameras']}", "-R", f"{p['bridge']}:127.0.0.1:{p['bridge']}",
             "-R", f"{p['devices']}:127.0.0.1:{p['devices']}", "-R", f"{p['markers']}:127.0.0.1:{p['markers']}",
             "-L", f"{p['skeletons']}:127.0.0.1:{p['skeletons']}"]
    return ssh_args(cfg, address, extra) + [f"{cfg['host']['root']}\\app\\host_run.cmd"]


def speech_tunnel_args(cfg, address):
    p = cfg["ports"]
    return ssh_args(cfg, address, ["-N", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=15",
                                   "-o", "ServerAliveCountMax=4", "-L", f"{p['kokoro']}:127.0.0.1:{p['kokoro_host']}"])


# The files sent to the host's app folder at every start
APP_FILES = [os.path.join(TOOLS, "InstantHMR_Test", "camera_skeletons.py"), os.path.join(TOOLS, "PoseCams", "board.py"),
             os.path.join(TOOLS, "InstantHMR_Test", "box_align.py")] + [
    os.path.join(KIT, "host", n) for n in ("host_run.cmd", "host_stop.cmd", "host_selftest.py", "host_kokoro.cmd", "host_speech_test.py")]


# For a GPU computer with the CUDA 13 environment
CUDA13_SITE = os.path.join(KIT, "host", "sitecustomize_cuda13.py")
CUDA13_SITE_AT = ("venv", "Lib", "site-packages", "sitecustomize.py")


def send_app(cfg, address=None):
    """The skeleton service's app and the host scripts, sent to <root>\\app"""
    try:
        r = subprocess.run(scp_args(cfg) + ["-p"] + APP_FILES + [remote_path(cfg, address, "app") + "/"], capture_output=True,
                           timeout=120, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        ok, out = r.returncode == 0, (r.stdout + r.stderr).decode(errors="replace").strip()
        if ok and needs_cuda13(cfg["host"].get("gpu")):
            r = subprocess.run(scp_args(cfg) + ["-p", CUDA13_SITE, remote_path(cfg, address, *CUDA13_SITE_AT)], capture_output=True,
                               timeout=60, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
            ok, out = r.returncode == 0, out + (r.stdout + r.stderr).decode(errors="replace").strip()
        return ok, out
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)


def laptop_app_md5(path=None):
    """The MD5 of this laptop's camera_skeletons.py, the copy Start sends"""
    import hashlib
    try:
        with open(path or APP_FILES[0], "rb") as f:
            return hashlib.md5(f.read()).hexdigest().upper()
    except OSError:
        return ""


def host_app_state(cfg, address=None):
    """What the GPU computer's skeleton service runs"""
    f = f"{cfg['host']['root']}\\app\\camera_skeletons.py"
    ps = (f"$f = '{f}'; $h = ''; $w = ''\n"
          "if (Test-Path $f) { $h = (Get-FileHash -Algorithm MD5 $f).Hash; $w = (Get-Item $f).LastWriteTimeUtc.ToString('yyyy-MM-ddTHH:mm:ss') }\n"
          "$p = @(Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { $_.CommandLine -like '*camera_skeletons.py*' } | "
          "Sort-Object CreationDate | Select-Object -First 1)\n"
          "$s = ''; if ($p) { $s = $p[0].CreationDate.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ss') }\n"
          "[ordered]@{ md5 = $h; written = $w; started = $s } | ConvertTo-Json -Compress")
    code, out = run_ssh(cfg, ps_command(ps), address, timeout=30)
    info = last_json(out)
    return info if code == 0 and isinstance(info, dict) else None


def service_runs_this_copy(state, md5):
    """Whether the GPU computer's running skeleton service is this laptop's current copy"""
    return bool(state and md5 and state.get("md5", "").upper() == md5 and state.get("started")
                and state.get("written") and state["started"] >= state["written"])


def kokoro(cfg, command, address=None, timeout=90):
    """host_kokoro.cmd on the host"""
    code, out = run_ssh(cfg, f'{cfg["host"]["root"]}\\app\\host_kokoro.cmd {command} {kokoro_image(cfg)}', address, timeout)
    return code, (out.split() or [""])[-1]


def kokoro_image(cfg):
    """The Kokoro image this GPU computer runs"""
    return cfg["host"].get("kokoro_image") or cfg["kokoro"]["image"]


def phone_page_reachable(cfg, address, phone_url):
    """Whether the phone page answers from another computer on the network"""
    code, out = run_ssh(cfg, f'curl.exe -sk -o NUL -w "%{{http_code}}" --max-time 6 {phone_url}/', address, timeout=20)
    if code == 255 or "not recognized" in out:
        return None
    return out.strip().endswith("200")


# The Quest set's placement files
PLACEMENT_FILES = ("phone_placement.json", "headset_placement.json")
VERTICALS = "verticals_2026-11-08.json"


def newest_time(data):
    """The newest "saved" or "updated" time anywhere in a placement file's JSON, as text"""
    found = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in ("saved", "updated") and isinstance(v, str):
                    found.append(v)
                else:
                    walk(v)
    walk(data)
    return max(found, default="")


def fetch_file(cfg, address, name, dest):
    return subprocess.run(scp_args(cfg) + [remote_path(cfg, address, "data", name), dest], capture_output=True, timeout=30,
                          creationflags=NO_WINDOW, stdin=subprocess.DEVNULL).returncode == 0


def send_file(cfg, address, path):
    return subprocess.run(scp_args(cfg) + [path, remote_path(cfg, address, "data") + "/"], capture_output=True, timeout=30,
                          creationflags=NO_WINDOW, stdin=subprocess.DEVNULL).returncode == 0


def pull_placements(cfg, address, folder=DATA, fetch=None):
    import tempfile
    fetch = fetch or (lambda name, dest: fetch_file(cfg, address, name, dest))
    copied = []
    with tempfile.TemporaryDirectory() as tmp:
        for name in PLACEMENT_FILES:
            got = os.path.join(tmp, name)
            try:
                if not fetch(name, got):
                    continue
                with open(got, encoding="utf-8") as f:
                    theirs = json.load(f)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                continue
            mine_path = os.path.join(folder, name)
            try:
                with open(mine_path, encoding="utf-8") as f:
                    mine = json.load(f)
            except (OSError, ValueError):
                mine = None
            if theirs != mine and (mine is None or newest_time(theirs) >= newest_time(mine)):
                with open(mine_path + ".tmp", "w", encoding="utf-8") as f:
                    json.dump(theirs, f, indent=2)
                os.replace(mine_path + ".tmp", mine_path)
                copied.append(name)
    return copied


def push_placements(cfg, address, folder=DATA, fetch=None, send=None):
    import tempfile
    fetch = fetch or (lambda name, dest: fetch_file(cfg, address, name, dest))
    send = send or (lambda path: send_file(cfg, address, path))
    sent = []
    with tempfile.TemporaryDirectory() as tmp:
        for name in PLACEMENT_FILES:
            mine_path = os.path.join(folder, name)
            try:
                with open(mine_path, encoding="utf-8") as f:
                    mine = json.load(f)
            except (OSError, ValueError):
                continue
            got = os.path.join(tmp, name)
            try:
                theirs = None
                if fetch(name, got):
                    with open(got, encoding="utf-8") as f:
                        theirs = json.load(f)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                theirs = None
            if theirs != mine and (theirs is None or newest_time(mine) > newest_time(theirs)) and send(mine_path):
                sent.append(name)
    return sent
