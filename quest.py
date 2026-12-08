"""Checks the laptop's Quest 3 Link setup before play over Link; it only looks"""

import glob
import json
import os
import re
import subprocess
import time

try:
    import winreg
except ImportError:                                    # not Windows
    winreg = None

KIT = os.path.dirname(os.path.abspath(__file__))
SET_ROOT = os.path.dirname(os.path.dirname(KIT))       # Quest3
GROUP = os.path.dirname(SET_ROOT)                      # the group project folder
UNITY_PROJECT = os.path.join(GROUP, "02_Unity", "XR_GroupProject_Quest3")
VIVE_PROJECT = os.path.join(GROUP, "02_Unity", "XR_GroupProject")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

LINK_KEY = r"Software\Oculus VR, LLC\Oculus"
SWITCHES = [("ExperimentalExtensions", "Developer runtime features", True),
            ("PassthroughOverLink", "Passthrough over Meta Quest Link", True),
            ("PassthroughCameraAccessOverLink", "the headset camera over Link (passthrough camera access)", True),
            ("SpatialDataOverLink", "Spatial data over Meta Quest Link", False)]
VIVE_LAYERS = ("DISABLE_XR_APILAYER_VIVE_HAND_TRACKING_1", "DISABLE_XR_APILAYER_VIVE_FACIAL_TRACKING_1",
               "DISABLE_XR_APILAYER_VIVE_SRWORKS_1", "DISABLE_XR_APILAYER_VIVE_XRTRACKER_1")
STEAMVR = ("vrserver.exe", "vrmonitor.exe", "vrcompositor.exe")
PLAY_LINK_SCRIPT = "QuestLinkRuntime.cs"
STATE_LINE = "[xrstreaming_xrs_state] {"


def reg_values(root, path):
    if winreg is None:
        return {}
    out = {}
    try:
        with winreg.OpenKey(root, path) as k:
            i = 0
            while True:
                try:
                    name, value, _ = winreg.EnumValue(k, i)
                except OSError:
                    break
                out[name] = value
                i += 1
    except OSError:
        pass
    return out


def link_base():
    """The Link app's folder, from Meta's own registry entry"""
    if winreg is None:
        return ""
    for view in (r"SOFTWARE\WOW6432Node\Oculus VR, LLC\Oculus", r"SOFTWARE\Oculus VR, LLC\Oculus"):
        base = reg_values(winreg.HKEY_LOCAL_MACHINE, view).get("Base", "")
        if base:
            return base.rstrip("\\")
    return ""


def switches(values=None):
    """The Link app's developer switches"""
    if values is None:
        values = reg_values(winreg.HKEY_CURRENT_USER, LINK_KEY) if winreg else {}
    return [{"name": n, "label": label, "on": values.get(n) == 1, "needed": needed} for n, label, needed in SWITCHES]


def vive_layers_on():
    if winreg is None:
        return []
    vals = reg_values(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Khronos\OpenXR\1\ApiLayers\Implicit")
    return [p for p, v in vals.items() if "vive" in p.lower() and v == 0]


# processes and USB
PROBE = r"""$ErrorActionPreference = 'SilentlyContinue'
$usb = @(Get-CimInstance Win32_PnPEntity -Filter "DeviceID LIKE 'USB\\VID_2833%'" | ForEach-Object { [ordered]@{ name = $_.Name; status = $_.Status } })
$img = @(Get-Process -Name OVRServer_x64, OculusClient, vrserver, vrmonitor, vrcompositor | ForEach-Object { $_.ProcessName + '.exe' } | Sort-Object -Unique)
$unity = @(Get-CimInstance Win32_Process -Filter "Name='Unity.exe'" | Where-Object { $_.CommandLine -notmatch '-batchMode' } | ForEach-Object { $_.CommandLine })
$svc = (Get-CimInstance Win32_Service -Filter "Name='OVRService'").State
$audio = @(Get-CimInstance Win32_PnPEntity -Filter "PNPClass='AudioEndpoint'" | Where-Object { $_.Name -like '*Oculus*' } | ForEach-Object { [ordered]@{ name = $_.Name; status = $_.Status } })
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
[ComImport, Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")] class XreMMDeviceEnumerator {}
[InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("A95664D2-9614-4F35-A746-DE8DB63617E6")]
interface IXreMMDeviceEnumerator { int EnumAudioEndpoints(); [PreserveSig] int GetDefaultAudioEndpoint(int flow, int role, out IXreMMDevice device); }
[InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("D666063F-1587-4E43-81F1-B948E807363F")]
interface IXreMMDevice { int Activate(); [PreserveSig] int OpenPropertyStore(int access, out IXrePropertyStore store); }
[InterfaceType(ComInterfaceType.InterfaceIsIUnknown), Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")]
interface IXrePropertyStore { int GetCount(out int n); int GetAt(int i, out XreKey k); [PreserveSig] int GetValue(ref XreKey k, out XreVariant v); }
[StructLayout(LayoutKind.Sequential)] struct XreKey { public Guid fmtid; public int pid; }
[StructLayout(LayoutKind.Explicit)] struct XreVariant { [FieldOffset(0)] public short vt; [FieldOffset(8)] public IntPtr p; }
public static class XreDefaultSound {
    public static string Name(int flow, int role) {
        try {
            var e = (IXreMMDeviceEnumerator)new XreMMDeviceEnumerator();
            IXreMMDevice d; if (e.GetDefaultAudioEndpoint(flow, role, out d) != 0 || d == null) return "";
            IXrePropertyStore s; if (d.OpenPropertyStore(0, out s) != 0 || s == null) return "";
            var k = new XreKey { fmtid = new Guid("a45c254e-df1c-4efd-8020-67d146a850e0"), pid = 14 };
            XreVariant v; if (s.GetValue(ref k, out v) != 0 || v.vt != 31) return "";
            return Marshal.PtrToStringUni(v.p);
        } catch { return ""; }
    }
}
'@
$mic = [XreDefaultSound]::Name(1, 0); $out = [XreDefaultSound]::Name(0, 0)
[ordered]@{ usb = $usb; images = $img; unity = $unity; service = [string]$svc; audio = $audio; default_mic = [string]$mic; default_out = [string]$out } | ConvertTo-Json -Compress -Depth 3"""
# Windows' default sound devices come from its own sound API, read only


def probe():
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command", PROBE], capture_output=True, timeout=40,
                           creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
        out = json.loads(r.stdout.decode(errors="replace").strip() or "{}")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {"usb": [], "images": [], "unity": [], "service": "", "audio": [], "default_mic": "", "default_out": ""}
    for k in ("usb", "images", "unity", "audio"):
        v = out.get(k) or []
        out[k] = v if isinstance(v, list) else [v]
    out["service"] = out.get("service") or ""
    return out


def headset_on_usb(usb):
    """Whether a Quest is on USB with its Link interface working"""
    return any("xrsp" in (d.get("name") or "").lower() and d.get("status") == "OK" for d in usb)


SPEAKERS, MICROPHONE = "Headphones (Oculus Virtual Audio Device)", "Headset Microphone (Oculus Virtual Audio Device)"


def headset_audio(audio):
    ok = {d.get("name") for d in audio if d.get("status") == "OK"}
    return SPEAKERS in ok, MICROPHONE in ok


# Link's state
class LinkLog:
    """Link's connection state from its service log, read a little at a time"""

    def __init__(self, folder=None, first_read=64 << 20):
        self.folder = folder or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Oculus")
        self.first_read = first_read
        self.path, self.offset, self.clients, self.last = "", 0, {}, ""

    def newest(self):
        files = sorted(glob.glob(os.path.join(self.folder, "Service_*.txt")))
        return files[-1] if files else ""

    def read(self):
        path = self.newest()
        if not path:
            return {"state": "unknown", "message": "Link's service log was not found.", "since": ""}
        if path != self.path:
            self.path, self.offset, self.clients, self.last = path, 0, {}, ""
        try:
            size = os.path.getsize(path)
            if size < self.offset:
                self.offset, self.clients = 0, {}
            with open(path, "rb") as f:
                start = self.offset if self.offset else max(0, size - self.first_read)
                f.seek(start)
                data = f.read(size - start)
        except OSError as e:
            return {"state": "unknown", "message": f"Link's service log could not be read ({e}).", "since": ""}
        end = data.rfind(b"\n")
        if end < 0:
            return self.state()
        self.offset = start + end + 1
        for line in data[:end].decode("utf-8", errors="replace").splitlines():
            i = line.find(STATE_LINE)
            if i < 0:
                continue
            try:
                j = json.loads(line[i + len(STATE_LINE) - 1:])
            except ValueError:
                continue
            self.clients[str(j.get("client_id"))] = j.get("to_state", "")
            self.last = line[:18]
        return self.state()

    def state(self):
        on = [c for c, s in self.clients.items() if s == "SessionStarted"]
        return {"state": "on" if on else "off", "since": self.last,
                "message": "Link is on." if on else "Link is not on in the headset."}


LINK_LOG = LinkLog()


def scripts(folder):
    out = []
    for here, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d not in ("Library", "Temp", "Logs", "obj")]
        out += [os.path.join(here, f) for f in files if f.endswith(".cs")]
    return out


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return ""


def project_pieces(project=UNITY_PROJECT):
    """The Quest project's Link pieces"""
    found = {"layers": "", "play_link": ""}
    assets = os.path.join(project, "Assets")
    for path in scripts(assets):
        text = read(path)
        if not found["layers"] and all(v in text for v in VIVE_LAYERS) and "RuntimeInitializeOnLoadMethod" in text:
            found["layers"] = path
        if not found["play_link"] and os.path.basename(path) == PLAY_LINK_SCRIPT and "XR_SELECTED_RUNTIME_JSON" in text \
                and "InitializeOnLoad" in text:
            found["play_link"] = path
    return found


def link_runtime_file(base=None):
    base = link_base() if base is None else base
    path = os.path.join(base, "Support", "oculus-runtime", "oculus_openxr_64.json") if base else ""
    return path if path and os.path.exists(path) else ""


def unity_projects(cmdlines):
    def opened(project, cl):
        m = re.search(r'-projectpath\s+"?([^"]+?)"?(\s+-|\s*$)', cl, re.I)
        return bool(m) and os.path.normcase(os.path.normpath(m.group(1))) == os.path.normcase(os.path.normpath(project))
    return {"quest": any(opened(UNITY_PROJECT, c) for c in cmdlines), "vive": any(opened(VIVE_PROJECT, c) for c in cmdlines)}


def checks(p=None, link=None, sw=None, pieces=None, layers_on=None, runtime=None):
    """The rows for Start and the status page"""
    p = probe() if p is None else p
    link = LINK_LOG.read() if link is None else link
    sw = switches() if sw is None else sw
    pieces = project_pieces() if pieces is None else pieces
    layers_on = vive_layers_on() if layers_on is None else layers_on
    runtime = link_runtime_file() if runtime is None else runtime
    images = {i.lower() for i in p.get("images", [])}
    rows = []

    def row(key, name, ok, line="", fix=""):
        rows.append({"key": key, "name": name, "ok": ok, "line": line, "fix": fix if ok is not True else ""})

    server = "ovrserver_x64.exe" in images
    row("link_app", "Link app", server and p.get("service") == "Running" and bool(runtime),
        "running" if server else ("Link's service runs, the Link app does not" if p.get("service") == "Running" else ""),
        "Meta's Link software is not installed here (its OpenXR runtime is missing)." if not runtime else
        "Open the Meta Quest Link app on this laptop (Start presentation opens it too).")
    missing = [s["label"] for s in sw if s["needed"] and not s["on"]]
    row("link_switches", "Link's developer switches", not missing,
        "on: " + ", ".join(s["label"] for s in sw if s["on"]) if not missing else "off: " + ", ".join(missing),
        "In the Link app, open Settings, Beta, and switch on: " + "; ".join(missing) + ". Then press Play in Unity again.")
    usb = headset_on_usb(p.get("usb", []))
    on = link.get("state") == "on"
    row("headset", "Headset", usb and on,
        "on USB, Link on" if usb and on else "on USB, Link off" if usb else "Link on, not on USB (Air Link)" if on else "",
        "Plug the Quest into this laptop with its USB-C cable, put it on, and choose Link in its Quick Settings." if not usb and not on
        else "Put the headset on and choose Link in its Quick Settings (or accept Link's prompt in the headset)." if usb
        else "The trainer is set up for the cable: plug the Quest in with its USB-C cable.")
    spk, mic = headset_audio(p.get("audio", []))
    row("audio", "Headset speakers and microphone", spk and mic,
        "both there" if spk and mic else "missing: " + ", ".join(n for n, there in ((SPEAKERS, spk), (MICROPHONE, mic)) if not there),
        "Link brings them to Windows: put the headset on and choose Link in its Quick Settings. If Link is on and they are "
        "still missing, close the Link app and open it again.")
    mic = p.get("default_mic") or ""
    row("default_mic", "Windows' microphone", True if mic == MICROPHONE else None, mic or "no default microphone",
        f"Windows listens to {mic or 'no microphone'}: make the headset's microphone the default in Windows' Sound settings.")
    if layers_on:
        row("layers", "VIVE's OpenXR layers", bool(pieces.get("layers")),
            "off inside the Quest Unity (" + os.path.basename(pieces["layers"]) + ")" if pieces.get("layers") else "on",
            "The Quest project has no LinkOpenXRLayers.cs: with VIVE's layers on, Link shows nothing. Put "
            "Assets\\GroupProject\\Quest3Tests\\LinkOpenXRLayers.cs back from the backup.")
    else:
        row("layers", "VIVE's OpenXR layers", True, "not on this laptop")
    row("play_link", "Play over Link", True if pieces.get("play_link") else None,
        "picked when Unity opens (" + os.path.basename(pieces["play_link"]) + ")" if pieces.get("play_link") else
        "to be chosen in Unity after each start",
        "In Unity, each time it opens: Edit, Project Settings, XR Plug-in Management, OpenXR, Windows tab, "
        "Play Mode OpenXR Runtime: Oculus.")
    steam = sorted(images & set(STEAMVR))
    row("steamvr", "SteamVR", True if not steam else None, "closed" if not steam else "open",
        "The Quest set does not use SteamVR: close it (SteamVR's menu, Exit).")
    u = unity_projects(p.get("unity", []))
    row("unity", "Unity", True if u["quest"] and not u["vive"] else None,
        ("the Quest project is open" if u["quest"] else "not open") + ("; the VIVE project is open too" if u["vive"] else ""),
        "Close the VIVE project: the Quest set's services are running." if u["vive"] else
        "Open 02_Unity\\XR_GroupProject_Quest3 from Unity Hub (Unity 6000.3.23f1).")
    return rows


def open_link_app(base=None):
    """Opens the Meta Quest Link app"""
    base = link_base() if base is None else base
    exe = os.path.join(base, "Support", "oculus-client", "OculusClient.exe") if base else ""
    if not exe or not os.path.exists(exe):
        return False
    subprocess.Popen([exe], cwd=os.path.dirname(exe), creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
    return True


def wait_link_app(seconds=30):
    end = time.time() + seconds
    while time.time() < end:
        if "OVRServer_x64.exe".lower() in {i.lower() for i in probe().get("images", [])}:
            return True
        time.sleep(2)
    return False


if __name__ == "__main__":
    print(json.dumps(checks(), indent=2))
