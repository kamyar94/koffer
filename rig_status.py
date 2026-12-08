"""The rig's status page: readiness, phone page address with QR code, service states, self-test"""

import json
import os
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import qr
import quest
import rig

PRIVATE_STATES = {"asking": "Windows is asking for permission on this laptop: choose Yes (if no prompt shows, it is the "
                            "blinking shield in the taskbar).",
                  "refused": "Set to Private was not allowed.", "failed": "Set to Private did not work.",
                  "done": "This network is set to Private."}
STATE = {"sync": "", "pushed": 0.0, "net": None, "host_up": None, "reach": None, "reach_t": 0.0, "selftest": None,
         "auto_selftest": False, "lock": threading.Lock()}


def active(cfg):
    a = cfg.get("active") or {}
    label = a.get("host") if a.get("host") in cfg["hosts"] else (cfg["order"][0] if cfg["order"] else "")
    h = rig.select(cfg, label) if label else rig.merged(rig.HOST, {"label": "GPU computer"})
    return h, a.get("address") or h.get("last_address", ""), a


def phone_now(cfg, a, cams=None):
    if rig.camera_follows_network():
        cams = cams if cams is not None else rig.http_json(f"http://127.0.0.1:{cfg['ports']['cameras']}/state")
        return (cams or {}).get("phone_url") or a.get("phone_url", "")
    return a.get("phone_url", "")


def settings_rows(addrs, hs, route, charger):
    rows = []

    def row(name, ok, line="", fix=""):
        rows.append({"name": name, "ok": ok, "line": line, "fix": fix if ok is not True else ""})

    row("Mobile hotspot", True if hs else None, f"on, {hs['address']}" if hs else "off",
        "For the phones: Quick Settings, Mobile hotspot.")
    row("Hotspot band", None, "5 GHz (not read by the rig)",
        "Settings, Network & internet, Mobile hotspot, Properties, Edit: Network band 5 GHz. Both phones support it, "
        "not 6 GHz.")
    row("Hotspot power saving", None, "off (not read by the rig)",
        "Settings, Network & internet, Mobile hotspot: Power saving off. Otherwise Windows switches the hotspot off "
        "while no phone is connected.")
    row("This laptop on its charger", True if charger else None,
        "on the charger" if charger else "on battery" if charger is False else "not read",
        "Plug in the charger: on battery, Windows may slow the Wi-Fi and the GPU.")
    joined = [a for a in addrs if rig.wifi(a) and not rig.hotspot([a]) and a.get("gateway")]
    row("Wi-Fi not joined to another network", None if joined else True,
        f"joined to {joined[0]['network'] or 'a network'}" if joined else "not joined to another network",
        "During the session, leave other Wi-Fi networks: the laptop's one Wi-Fi radio also runs the hotspot.")
    row("Internet", True if route["kind"] in ("", "tether") else None,
        "none (not needed)" if not route["kind"] else f"through {route['name']}, for help only" if route["kind"] == "tether"
        else f"through {route['name']}",
        "Nothing of the presentation needs the internet. For help, share a phone's internet over USB (USB tethering).")
    row("Galaxy Note9: Switch to mobile data off", None, "on the phone (not read by the rig)",
        "Settings, Connections, Wi-Fi, Advanced (or Intelligent Wi-Fi): Switch to mobile data off, so the Note9 stays "
        "on the hotspot that has no internet.")
    row("Phones: stay connected", None, "on each phone (not read by the rig)",
        "When a phone says the hotspot has no internet, choose to stay connected (Keep Wi-Fi connection, or Use without "
        "internet).")
    row("Not tried yet with no internet", None, "the Link app starting, and Unity opening the project",
        "Try both once with the laptops' internet off before the day (Link may ask to sign in, Unity checks its licence).")
    return rows


def quest_rows():
    """The Quest 3 checks, read by checks_loop every 15 s, off the page's path"""
    return STATE.get("quest") or []


def services(cfg, phones=None):
    p = cfg["ports"]
    h, address, a = active(cfg)
    j = rig.http_json
    label = h["label"]
    rows = []

    def row(key, name, ok, line="", fix="", restart=False):
        rows.append({"key": key, "name": name, "ok": ok, "line": line, "fix": fix if ok is not True else "", "restart": restart})

    up = STATE["host_up"]
    link = (a.get("host_link") or {}).get("name", "")
    row("host", f"GPU computer {label}", up,
        f"{address}{' on ' + link if link else ''}, {h['gpu'].get('name', '')}".strip(", ") if up else "",
        f"Switch {label} on, sign in and join it to the same network as this laptop (or plug in the cable), then press "
        "Start presentation again.")
    sk = j(f"http://127.0.0.1:{p['skeletons']}/status", 2.0)
    older = sk is not None and STATE.get("app_state") is not None and \
        not rig.service_runs_this_copy(STATE["app_state"], STATE.get("app_md5", ""))
    row("skeletons", f"Skeleton service on {label}", sk is not None and not older,
        "an older copy than this laptop's" if older else (sk or {}).get("status", ""),
        "Start it again here: it then runs this laptop's copy." if older else
        f"Its window is \"Camera skeletons on {label}\". Start it again here.", True)
    if h.get("docker"):
        speech = rig.http_up(f"http://127.0.0.1:{p['kokoro']}/health", 1.5)
        row("kokoro", "Kokoro speech", speech, "", f"Open Docker Desktop on {label}, then start it again here. "
            "Until then the trainer speaks with the Windows voice.", True)
    else:
        row("kokoro", "Kokoro speech", None, f"not set up on {label}: the trainer speaks with the Windows voice")
    col = j(f"http://127.0.0.1:{p['bridge']}/color.json")
    row("bridge", "Kinect", bool(col and col.get("available")),
        f"{col.get('fps', 0):.0f} colour pictures a second" if col and col.get("available") else ("on, but no picture" if col else ""),
        "Plug the Kinect into this laptop (directly or through the powered extension) and start it again here.", True)
    cams = j(f"http://127.0.0.1:{p['cameras']}/state")
    want = phone_now(cfg, a, cams)
    if cams is None:
        row("cameras", "Camera service", False, "", "Start it again here.", True)
    else:
        n = sum(1 for c in cams.get("cams", []) if c.get("state") not in ("disconnected", None))
        right = not want or cams.get("phone_url") == want
        row("cameras", "Camera service", True if right else False, f"{n} camera{'s' if n != 1 else ''} connected",
            f"It tells phones {cams.get('phone_url')}, not {want}: start it again here.", True)
    reach = STATE["reach"]
    wall = (phones or {}).get("firewall") or {}
    cable = (a.get("host_link") or {}).get("kind") == "cable"
    if reach is None and wall.get("phones_allowed") is False:
        reach = False
    if reach is None and cable:
        reach = wall.get("phones_allowed")
    if want:
        sp = (phones or {}).get("set_private") or {}
        private = PRIVATE_STATES.get(sp.get("state", ""), "")
        row("reach", "Phone page from the network", reach,
            "answers from another computer" if STATE["reach"] else
            f"Windows Firewall: {wall.get('profile', '').lower()} network" if reach is False and wall.get("profile") else
            "Windows Firewall lets phones in (the GPU computer is on the cable, so it cannot try the page)" if reach and cable else
            "not checked yet" if reach is None else "",
            (private + " " if private else "") +
            ("Set this network to Private: press Set to Private here (Windows asks for permission on this laptop), or "
             "open this network's properties in Windows Settings (Network & internet)." if sp.get("possible") else
             wall.get("note") or "Windows Firewall blocks the phone page on this network. Set this network to Private "
             "in Windows Settings (Network & internet, this network's properties)."))
        rows[-1]["private"] = bool(sp.get("possible")) and sp.get("state") != "asking"
    keys = {s["key"] for s in rig.laptop_services(cfg)}
    if "devices" in keys:
        dev = j(f"http://127.0.0.1:{p['devices']}/devices")
        head = (dev or {}).get("headset") or {}
        line = ("the trainer's head: " + head.get("state", "")) if head.get("state") == "in use" else \
            head.get("message") or head.get("state") or ("running" if dev is not None else "")
        row("devices", "Headset reader", dev is not None, line, "Start it again here.", True)
    if "kinesync" in keys:
        row("kinesync", "Kinesync", rig.http_up(f"http://127.0.0.1:{p['kinesync']}/api/config"), f"http://127.0.0.1:{p['kinesync']}",
            "Start it again here.", True)
    if "markers" in keys:
        row("markers", "Object markers", rig.http_up(f"http://127.0.0.1:{p['markers']}/status"), "", "Start it again here.", True)
    for s in rig.laptop_services(cfg):
        if s["key"] not in ("bridge", "cameras", "devices", "kinesync", "markers"):
            row(s["key"], s["name"], rig.http_up(s["url"]) if s["url"] else None, "", "Start it again here.", bool(s["url"]))
    rows += quest_rows()
    return rows


def status(cfg):
    h, address, a = active(cfg)
    phones = rig.http_json(f"http://127.0.0.1:{cfg['ports']['cameras']}/phones", 2.0) if rig.camera_follows_network() else None
    rows = services(cfg, phones)
    phone = (phones or {}).get("phone_url") or phone_now(cfg, a) or \
        (rig.http_json(f"http://127.0.0.1:{cfg['ports']['cameras']}/state") or {}).get("phone_url", "")
    sensors = (rig.http_json(f"http://127.0.0.1:{cfg['ports']['skeletons']}/cameras", 3.0) or {}).get("cameras", [])
    if sensors and not STATE["auto_selftest"] and any(c.get("fps", 0) > 0 and c.get("source") != "kinect:body" for c in sensors):
        STATE["auto_selftest"] = True
        threading.Thread(target=run_selftest, args=(cfg,), daemon=True).start()
    red = [r["name"] for r in rows if r["ok"] is False]
    net = STATE["net"] or {}
    return {"time": rig.now_text(), "ready": not red, "red": red,
            "network": {"name": a.get("network", ""), "hotspot": net.get("hotspot", ""), "laptop": net.get("laptop", []),
                        "host": address, "host_label": h["label"], "gpu": h["gpu"].get("name", ""),
                        "host_link": (a.get("host_link") or {}).get("name", ""), "internet": net.get("internet", "")},
            "settings": STATE.get("settings") or [],
            "services": rows, "phone_url": phone, "qr": qr.svg(phone, module=6) if phone else "", "sensors": sensors,
            "phones": [{k: x.get(k) for k in ("id", "name", "connected", "state", "pictures_per_s", "battery", "url")}
                       for x in (phones or {}).get("phones", [])], "cameras_port": cfg["ports"]["cameras"],
            "prepared": h.get("prepared", ""), "prepared_selftest": h.get("selftest", {}), "speech_test": h.get("speech_test", {}),
            "selftest": STATE["selftest"], "sync": STATE["sync"]}


def selftest_allowed(cfg, state_of=None, md5_of=None):
    h, address, _ = active(cfg)
    state = (state_of or rig.host_app_state)(cfg, address)
    md5 = (md5_of or rig.laptop_app_md5)()
    if state is None:
        return False, f"{h['label']} could not be asked which copy of the skeleton service it runs."
    if not rig.service_runs_this_copy(state, md5):
        return False, f"The skeleton service on {h['label']} runs an older copy than this laptop's."
    return True, ""


def run_selftest(cfg, state_of=None, md5_of=None):
    ok, why = selftest_allowed(cfg, state_of, md5_of)
    if not ok:
        STATE["selftest"] = {"ok": None, "skipped": True, "message": f"Not run: {why}",
                             "fix": "Start the skeleton service again (its row under Services), then run the self-test."}
        return STATE["selftest"]
    r = rig.http_json(f"http://127.0.0.1:{cfg['ports']['skeletons']}/selftest", 30.0)
    STATE["selftest"] = r or {"ok": False, "message": "The skeleton service did not answer."}
    return STATE["selftest"]


def checks_loop():
    """Slower checks, off the page's path"""
    last_net = last_quest = 0.0
    while True:
        try:
            cfg = rig.load()
            h, address, a = active(cfg)
            now = time.time()
            if now - last_quest > 15:
                STATE["quest"] = quest.checks()
                last_quest = now
            if now - STATE.get("app_t", 0.0) > 60 and address and rig.port_open(address, 22, 1.5):
                STATE["app_state"], STATE["app_md5"], STATE["app_t"] = rig.host_app_state(cfg, address), rig.laptop_app_md5(), now
            if now - last_net > 15:
                every = rig.laptop_addresses()
                addrs = rig.usable(every)
                hs = rig.hotspot(addrs, cfg["laptop"]["hotspot_prefix"])
                route = rig.internet_route(every)
                STATE["net"] = {"hotspot": hs["address"] if hs else "", "laptop": [f"{rig.network_name(x)} {x['address']}" for x in addrs],
                                "addrs": addrs, "internet": route["name"]}
                STATE["settings"] = settings_rows(every, hs, route, rig.on_charger())
                last_net = now
            STATE["host_up"] = rig.port_open(address, 22, 1.5) if address else False
            url = phone_now(cfg, a)
            phone_host = url.split("//")[-1].rsplit(":", 1)[0] if url else ""
            same = any(x["address"] == phone_host and rig.same_network(address, x) for x in (STATE["net"] or {}).get("addrs", []))
            if url != STATE.get("reach_url"):
                STATE.update(reach=None, reach_t=0.0, reach_url=url)
            if url and STATE["host_up"] and same and now - STATE["reach_t"] > 60:
                STATE["reach"] = rig.phone_page_reachable(cfg, address, url)
                STATE["reach_t"] = now
        except Exception as e:
            STATE["sync"] = f"checks: {e}"
        time.sleep(10)


def sync_loop():
    """Every 10 s"""
    verticals = os.path.join(rig.DATA, rig.VERTICALS)
    while True:
        try:
            cfg = rig.load()
            h, address, _ = active(cfg)
            if address and rig.port_open(address, 22, 1.0):
                copied = rig.pull_placements(cfg, address)
                if copied:
                    STATE["sync"] = f"{rig.now_text()[11:]}: {', '.join(copied)} copied from {h['label']}"
                mtime = os.path.getmtime(verticals) if os.path.exists(verticals) else 0.0
                if mtime > STATE["pushed"] and rig.send_file(cfg, address, verticals):
                    if STATE["pushed"]:
                        STATE["sync"] = f"{rig.now_text()[11:]}: the new board reading sent to {h['label']}"
                    STATE["pushed"] = mtime
        except Exception as e:
            STATE["sync"] = f"file sync: {e}"
        time.sleep(10)


def start_again(cfg, key):
    h, address, a = active(cfg)
    p = cfg["ports"]
    with STATE["lock"]:
        for svc in rig.laptop_services(cfg, a.get("phone_host", ""), a.get("cert_dir", "")):
            if svc["key"] == key:
                rig.stop_service(svc)
                time.sleep(1.0)
                rig.start_service(svc)
                return f"{svc['name']} started again."
        if key == "skeletons":
            rig.run_ssh(cfg, f"{h['root']}\\app\\host_stop.cmd", address, timeout=20)
            rig.kill("ssh.exe", f"*{p['skeletons']}:127.0.0.1:{p['skeletons']}*")
            ok, out = rig.send_app(cfg, address)
            time.sleep(1.0)
            rig.window(f"Camera skeletons on {h['label']}", rig.tunnel_args(cfg, address), rig.KIT)
            STATE["auto_selftest"] = False
            STATE.update(app_state=None, app_t=time.time() - 45)
            return "The skeleton service is starting again." + ("" if ok else " (This laptop's copy could not be sent.)")
        if key == "kokoro":
            code, state = rig.kokoro(cfg, "start", address)
            if state != "RUNNING":
                return {"DOCKER_NOT_RUNNING": f"Docker Desktop is not running on {h['label']}: open it there first."}.get(
                    state, f"Kokoro did not start ({state or 'no answer'}).")
            rig.kill("ssh.exe", f"*{p['kokoro']}:127.0.0.1:{p['kokoro_host']}*")
            rig.window(f"Kokoro speech on {h['label']}", rig.speech_tunnel_args(cfg, address), rig.KIT)
            return "Kokoro speech is starting again."
    return "No such service."


def stop_one(cfg, key):
    """Stops one service"""
    h, address, a = active(cfg)
    p = cfg["ports"]
    with STATE["lock"]:
        if key == "skeletons":
            rig.run_ssh(cfg, f"{h['root']}\\app\\host_stop.cmd", address, timeout=20)
            rig.kill("ssh.exe", f"*{p['skeletons']}:127.0.0.1:{p['skeletons']}*")
            return f"The skeleton service on {h['label']} is stopped."
        if key == "kokoro":
            rig.kokoro(cfg, "stop", address, timeout=60)
            rig.kill("ssh.exe", f"*{p['kokoro']}:127.0.0.1:{p['kokoro_host']}*")
            return "Kokoro speech is stopped."
        for svc in rig.laptop_services(cfg):
            if svc["key"] == key:
                rig.stop_service(svc)
                return f"{svc['name']} is stopped."
    return "No such service."


def set_private(cfg):
    """Asks the camera service to set the phones' network to Private"""
    req = urllib.request.Request(f"http://127.0.0.1:{cfg['ports']['cameras']}/phones/private", data=b"", method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            state = (json.loads(r.read() or b"{}") or {}).get("state", "")
    except Exception:
        return "The camera service did not answer."
    return PRIVATE_STATES.get(state) or ("This network does not need it." if state in ("not needed", "not public") else
                                         f"Set to Private: {state or 'no answer'}.")


def speak(cfg):
    """One sentence from Kokoro through the tunnel, as WAV bytes"""
    try:
        with open(os.path.join(rig.PROJECT, "05_Data", "Settings", "speech.json"), encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    body = json.dumps({"model": "kokoro", "input": "The trainer's voice is ready.", "voice": s.get("voice", "af_heart"),
                       "response_format": "wav", "speed": s.get("speed", 1.0)}).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{cfg['ports']['kokoro']}/v1/audio/speech", data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.read()
    except Exception:
        return None


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Presentation status</title>
<style>
:root { --bg: #f4f6f8; --card: #ffffff; --text: #17202a; --muted: #5c6875; --line: #dde3e9; --ok: #1f9d55; --bad: #d64545;
        --warn: #b7791f; --accent: #2563a6; color-scheme: light; }
@media (prefers-color-scheme: dark) { :root { --bg: #0e1318; --card: #161d24; --text: #e7edf3; --muted: #93a1af; --line: #26313c;
        --ok: #3fcf8e; --bad: #ff6b6b; --warn: #f5b942; --accent: #6aa8f0; color-scheme: dark; } }
* { box-sizing: border-box; }
body { margin: 0; background: var(--bg); color: var(--text); font: 15px/1.45 "Segoe UI", system-ui, sans-serif; padding: 20px 16px 40px; }
main { max-width: 1280px; margin: 0 auto; }
h1 { font-size: 20px; margin: 0; } h2 { font-size: 13px; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); margin: 0 0 10px; }
.banner { margin-top: 12px; padding: 12px 16px; border-radius: 12px; font-weight: 600; font-size: 17px; border: 1px solid var(--line); background: var(--card); }
.banner.ok { border-color: var(--ok); color: var(--ok); } .banner.bad { border-color: var(--bad); color: var(--bad); }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 380px), 1fr)); gap: 14px; margin-top: 14px; }
.card { background: var(--card); border: 1px solid var(--line); border-radius: 12px; padding: 16px; min-width: 0; }
.row { display: flex; gap: 10px; align-items: flex-start; padding: 8px 0; border-top: 1px solid var(--line); }
.row:first-child { border-top: 0; padding-top: 0; }
.dot { width: 12px; height: 12px; border-radius: 50%; flex: none; margin-top: 5px; background: var(--bad); }
.dot.ok { background: var(--ok); } .dot.warn { background: var(--warn); }
.body { min-width: 0; flex: 1; } .name { font-weight: 600; } .line { color: var(--muted); font-size: 13.5px; overflow-wrap: anywhere; }
.fix { font-size: 13.5px; margin-top: 2px; }
.phones { container-type: inline-size; }
.phone.waiting { font: 600 17px/1.4 "Segoe UI", system-ui, sans-serif; white-space: normal; color: var(--muted); }
.phone { font: 700 clamp(15px, 6.2cqi, 48px)/1.15 ui-monospace, "Cascadia Mono", Consolas, monospace; white-space: nowrap;
         color: var(--accent); margin: 6px 0 8px; }
.qr { background: #fff; display: inline-block; border-radius: 8px; padding: 6px; margin-top: 10px; }
.qr svg { width: 230px; height: 230px; display: block; }
button { font: inherit; font-size: 13.5px; padding: 6px 12px; border-radius: 8px; border: 1px solid var(--line); background: var(--card);
         color: var(--text); cursor: pointer; } button:hover { border-color: var(--accent); } button:disabled { opacity: .5; cursor: default; }
.small { flex: none; margin-left: auto; }
.muted { color: var(--muted); font-size: 13.5px; } p { margin: 8px 0; }
</style></head><body><main>
<h1>Presentation status</h1><div class="muted" id="net">Reading the services</div>
<div class="banner" id="banner">Checking every service</div>
<div class="grid">
  <section class="card phones"><h2>Phones</h2><div class="muted">Join the same network, open this address and press Start camera.</div>
    <div class="phone waiting" id="phone">Waiting for the camera service</div><div class="qr" id="qr" hidden></div>
    <div id="phones"></div></section>
  <section class="card"><h2>Services</h2><div id="services"></div><p class="muted" id="action"></p></section>
  <section class="card"><h2>Sensors</h2><div id="sensors" class="muted">Waiting for the skeleton service</div></section>
  <section class="card"><h2>Checks</h2><div id="checks"></div>
    <p><button id="run">Run the self-test</button> <button id="speak">Say a test sentence</button></p>
    <div id="selftest"></div><p class="muted" id="sync"></p></section>
  <section class="card"><h2>Your settings for the day</h2><div class="muted">The rig reads what it can and changes none of these.</div>
    <div id="settings"></div></section>
</div></main>
<script>
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;'}[c]));
function row(state, name, line, fix, button) {
  const dot = state === true ? 'ok' : state === false ? '' : 'warn';
  return `<div class="row"><span class="dot ${dot}"></span><div class="body"><div class="name">${esc(name)}</div>` +
    (line ? `<div class="line">${esc(line)}</div>` : '') + (fix ? `<div class="fix">${esc(fix)}</div>` : '') + `</div>${button || ''}</div>`;
}
let lastQr = '';
async function poll() {
  try {
    const s = await (await fetch('/api/status', {cache: 'no-store'})).json();
    const n = s.network;
    $('net').textContent = [`GPU computer ${n.host_label} at ${n.host}` + (n.host_link ? ` on ${n.host_link}` : '') + (n.gpu ? `, ${n.gpu}` : ''),
      n.name ? `phones: ${n.name}` : '', `Mobile Hotspot ${n.hotspot ? 'on' : 'off'}`, n.internet ? `internet: ${n.internet}` : 'no internet']
      .filter(Boolean).join(' · ');
    $('settings').innerHTML = (s.settings || []).map(x => row(x.ok, x.name, x.line, x.fix)).join('');
    $('banner').className = 'banner ' + (s.ready ? 'ok' : 'bad');
    $('banner').textContent = s.ready ? 'Everything is ready.' : `Needs attention: ${s.red.join(', ')}.`;
    $('phone').textContent = s.phone_url || 'Waiting for the camera service';
    $('phone').className = 'phone' + (s.phone_url ? '' : ' waiting');
    if (s.qr !== lastQr) { $('qr').innerHTML = s.qr; $('qr').hidden = !s.qr; lastQr = s.qr; }
    const ph = s.phones || [];
    const phonesHtml = ph.length ? '<p class="muted">A phone used before keeps its calibration through its own link:</p>' +
      ph.map(x => row(x.connected ? true : null, x.name, (x.connected ? `${x.state}, ${x.pictures_per_s} pictures a second` : 'not connected') +
        (x.battery != null ? `, battery ${Math.round(x.battery * (x.battery <= 1 ? 100 : 1))}%` : ''), x.url,
        x.connected ? '' : `<img class="small" width="96" height="96" alt="" src="http://127.0.0.1:${s.cameras_port}/phone-qr.svg?phone=${encodeURIComponent(x.id)}">`)).join('') : '';
    if ($('phones').dataset.html !== phonesHtml) { $('phones').innerHTML = phonesHtml; $('phones').dataset.html = phonesHtml; }
    $('services').innerHTML = s.services.map(x => row(x.ok, x.name, x.line, x.fix,
      x.private ? '<button class="small" data-private="1">Set to Private</button>' :
      x.restart && x.ok !== true ? `<button class="small" data-key="${esc(x.key)}">Start again</button>` : '')).join('');
    $('sensors').innerHTML = s.sensors.length ? s.sensors.map(c => row(c.detected ? true :
      ['paused', 'starting', 'no person in view', 'someone else in view'].includes(c.state) ? null : false, c.name,
      c.detected ? `detected, ${c.fps} pictures a second` + (c.placed_by ? `, placed from the ${c.placed_by}` : '') : c.state, c.fix)).join('')
      : 'Waiting for the skeleton service';
    const t = s.prepared_selftest || {}, k = s.speech_test || {};
    $('checks').innerHTML = (s.prepared ? row(t.ok === undefined ? null : !!t.ok, `Posture model on ${n.host_label} (prepared ${s.prepared})`,
      t.message || t.error || 'not checked') : row(false, `${n.host_label} has not been prepared`, '', 'Run "Prepare GPU host.cmd" for it.')) +
      (k.message || k.error ? row(!!k.ok, 'Kokoro speech with no internet', k.message || k.error) : '') +
      (s.selftest ? row(s.selftest.skipped ? null : s.selftest.model ? !!s.selftest.model.ok : false, 'Self-test now',
        s.selftest.message, s.selftest.fix || '') : '');
    $('sync').textContent = s.sync || '';
  } catch (e) { $('banner').className = 'banner bad'; $('banner').textContent = 'The status page lost its connection; it tries again.'; }
  setTimeout(poll, 2000);
}
document.addEventListener('click', async e => {
  const p = e.target.closest('button[data-private]');
  if (p) {
    p.disabled = true;
    try { $('action').textContent = (await (await fetch('/api/private', {method: 'POST', headers: {'X-Rig': '1'}})).json()).message; }
    catch (err) { $('action').textContent = 'The status page did not answer.'; }
    return;
  }
  const b = e.target.closest('button[data-key]');
  if (!b) return;
  b.disabled = true; $('action').textContent = 'Starting again…';
  try { $('action').textContent = (await (await fetch('/api/start?key=' + encodeURIComponent(b.dataset.key), {method: 'POST', headers: {'X-Rig': '1'}})).json()).message; }
  catch (err) { $('action').textContent = 'The status page did not answer.'; }
});
$('run').addEventListener('click', async () => {
  $('run').disabled = true; $('selftest').innerHTML = '<p class="muted">Running on the GPU computer…</p>';
  try {
    const r = await (await fetch('/api/selftest', {method: 'POST', headers: {'X-Rig': '1'}})).json();
    $('selftest').innerHTML = r.gpu && r.gpu.name ? `<p class="muted">${esc(r.gpu.name)}, ${r.gpu.memory_free_mb} of ${r.gpu.memory_total_mb} MB free</p>` : '';
  } catch (err) { $('selftest').innerHTML = '<p class="muted">The skeleton service did not answer.</p>'; }
  $('run').disabled = false;
});
$('speak').addEventListener('click', async () => {
  $('speak').disabled = true;
  try {
    const r = await fetch('/api/speak', {method: 'POST', headers: {'X-Rig': '1'}});
    if (!r.ok) throw new Error();
    new Audio(URL.createObjectURL(await r.blob())).play();
  } catch (err) { $('action').textContent = 'Kokoro did not answer.'; }
  $('speak').disabled = false;
});
poll();
</script></body></html>"""


def serve(cfg):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, code, body, kind):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def allowed(self, write=False):
            """This computer only, and the buttons only from this page or Kinesync's server"""
            port = cfg["ports"]["status"]
            if self.headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
                self.send(403, b'{"error": "The status page answers only on this computer."}', "application/json")
                return False
            if write and self.headers.get("X-Rig") != "1":
                self.send(403, b'{"error": "Requests must come from the status page or Kinesync."}', "application/json")
                return False
            return True

        def do_GET(self):
            if not self.allowed():
                return
            path = urlparse(self.path).path
            if path == "/":
                return self.send(200, PAGE.encode(), "text/html; charset=utf-8")
            if path == "/api/status":
                return self.send(200, json.dumps(status(rig.load())).encode(), "application/json")
            self.send(404, b"{}", "application/json")

        def do_POST(self):
            if not self.allowed(write=True):
                return
            url = urlparse(self.path)
            if url.path == "/api/selftest":
                return self.send(200, json.dumps(run_selftest(rig.load())).encode(), "application/json")
            if url.path == "/api/private":
                return self.send(200, json.dumps({"message": set_private(rig.load())}).encode(), "application/json")
            if url.path == "/api/speak":
                wav = speak(rig.load())
                return self.send(200, wav, "audio/wav") if wav else self.send(503, b"{}", "application/json")
            if url.path in ("/api/start", "/api/stop"):
                key = parse_qs(url.query).get("key", [""])[0]
                do = start_again if url.path == "/api/start" else stop_one
                return self.send(200, json.dumps({"message": do(rig.load(), key)}).encode(), "application/json")
            self.send(404, b"{}", "application/json")

    class Server(ThreadingHTTPServer):
        daemon_threads = True
        allow_reuse_address = False

    return Server(("127.0.0.1", cfg["ports"]["status"]), Handler)


def main():
    cfg = rig.load()
    try:
        server = serve(cfg)
    except OSError as e:
        print(f"The status page's port {cfg['ports']['status']} is taken (is it running already?): {e}", flush=True)
        return
    threading.Thread(target=checks_loop, daemon=True).start()
    threading.Thread(target=sync_loop, daemon=True).start()
    print(f"Presentation status: http://127.0.0.1:{cfg['ports']['status']}/", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
