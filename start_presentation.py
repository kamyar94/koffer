"""Starts the Quest set's services on the laptop and GPU host and opens the status page"""

import argparse
import os
import sys
import time
import webbrowser

import quest
import rig


def say(text=""):
    print(text, flush=True)


def tunnel_to(pattern):
    return [cmd for _, cmd in rig.processes("ssh.exe", f"*{pattern}*")]


def stop_elsewhere(cfg, cmds, address):
    for cmd in cmds:
        for label, h in cfg["hosts"].items():
            if h.get("last_address") and f"@{h['last_address']}" in cmd and h["last_address"] != address:
                keep = cfg["host"]
                rig.select(cfg, label)
                rig.run_ssh(cfg, f"{h['root']}\\app\\host_stop.cmd", timeout=20)
                cfg["host"] = keep


def quest_side():
    """The Quest 3 checks, with the Link app opened when it is not running"""
    say("Quest 3")
    rows = quest.checks()
    app = next(r for r in rows if r["key"] == "link_app")
    if app["ok"] is not True and quest.link_runtime_file():
        if quest.open_link_app():
            say("  Link app: opened.")
            if quest.wait_link_app(30):
                rows = quest.checks()
    todo = []
    for r in rows:
        mark = "ok" if r["ok"] is True else "TO DO" if r["ok"] is False else "note"
        say(f"  {r['name']}: {r['line'] or mark}" + ("" if r["ok"] is True else f"  [{mark}]"))
        if r["ok"] is not True and r["fix"]:
            say(f"    {r['fix']}")
            todo.append(r["fix"])
    return todo


def stop_vive_set(cfg):
    found = rig.vive_set_running()
    if not found:
        return
    say("The VIVE set")
    sk = "{0}:127.0.0.1:{0}".format(cfg["ports"]["skeletons"])
    stop_elsewhere(cfg, [what for _, what in found if sk in what], None)
    for pid, what in found:
        say(f"  stopped: {rig.short(what)}")
    rig.stop_pids([pid for pid, _ in found])
    time.sleep(2.0)                                     # let the ports close


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", help="use only this GPU host (its label, computer name or address in rig.json)")
    args = ap.parse_args()
    cfg = rig.load()
    p = cfg["ports"]
    if not cfg["hosts"]:
        say("rig.json names no GPU host. Run \"Prepare GPU host.cmd\" first.")
        return 1
    labels = cfg["order"]
    if args.host:
        label = rig.find_label(cfg, args.host)
        if not label:
            say(f"rig.json knows no GPU host called {args.host} (it knows {', '.join(cfg['order'])}).")
            return 1
        labels = [label]

    say("Network")
    addrs = rig.laptop_addresses()
    nets = rig.usable(addrs)
    hs = rig.hotspot(nets, cfg["laptop"]["hotspot_prefix"])
    say(f"  Mobile Hotspot: {'on, ' + hs['address'] if hs else 'off'}")
    for a in nets:
        if a is not hs:
            say(f"  {rig.network_name(a)}: {a['address']}")
    route = rig.internet_route(addrs)
    say("  Internet: " + ("none (the presentation does not need it)" if not route["kind"] else
                          f"through {route['name']}, only for help: nothing of the presentation goes through it"
                          if route["kind"] == "tether" else f"through {route['name']}"))

    say("GPU computer")
    t0 = time.time()
    found = rig.find_hosts(cfg, addrs, labels)
    if not found:
        say("  " + rig.why_not_found(cfg, addrs, labels))
        if not hs:
            say("  If the presentation uses this laptop's hotspot: switch on Mobile hotspot in Quick Settings, connect the GPU")
            say("  computer and the phones to it, and press Start presentation again.")
        say("  The skeleton model runs only on the GPU computer, never on this laptop, so nothing was started.")
        return 1
    label, address, how, mine = found[0]
    h = rig.select(cfg, label)
    link = rig.link_of(addrs, address)
    say(f"  {label} at {address} on {link['name'] or 'this network'} ({how}, {time.time() - t0:.1f} s); this laptop is {mine} there.")
    for other in found[1:]:
        say(f"  ({other[0]} is on the network too, at {other[1]}; not used.)")
    if not h.get("prepared"):
        say(f"  {label} has not been prepared: run \"Prepare GPU host.cmd\" for it first.")
        return 1
    code, out = rig.run_ssh(cfg, "nvidia-smi --query-gpu=name --format=csv,noheader", address, timeout=20)
    if code != 0:
        say(f"  {label} answers, but its GPU does not ({out.splitlines()[-1] if out else 'no answer'}). Nothing was started:")
        say("  the skeleton model never runs on this laptop instead.")
        return 1
    say(f"  GPU: {out.splitlines()[0].strip()}")
    h["last_address"] = address
    if link["kind"] == "cable":
        h["cable_address"] = address
        h["cable_bind"] = mine                      # this laptop's own cable address
    for drive, other in rig.drives_of_absent_hosts(cfg, label):
        there = cfg["hosts"][other].get("last_address", "")
        if not any(f[0] == other for f in found) and not (there and rig.port_open(there, 445, 1.0)):
            say(f"  Note: {drive} is mapped to {other}, which is not on this network. The trainer and the board reader look")
            say(f"  there first, and Windows can pause while it waits for {other}. For the day, disconnect {drive} in File")
            say("  Explorer (This PC, right-click it, Disconnect), and map it again at home.")

    other = next((a["address"] for a in nets if rig.kind(a) == "network"), mine)
    phone_host = hs["address"] if hs else (other if link["kind"] == "cable" else mine)
    phone_url = f"https://{phone_host}:{p['phone']}"
    follows = rig.camera_follows_network()
    cert_dir, made = "", False
    if not follows:
        try:
            cert_dir, made = rig.cert_folder(cfg, phone_host)
        except OSError as e:
            say(f"  The phone page cannot be served on {phone_host}: {e}.")
            return 1
    net = next((a for a in nets if a["address"] == phone_host), None)
    cfg["active"] = {"host": label, "address": address, "phone_host": phone_host, "phone_url": phone_url, "cert_dir": cert_dir,
                     "network": rig.network_name(net) if net else "", "host_link": link, "started": rig.now_text()}
    rig.save(cfg)

    todo = quest_side()
    stop_vive_set(cfg)

    say("This laptop's services")
    if made:
        say(f"  The phone page has a new certificate for {phone_host}: each phone accepts it once.")
    services = rig.laptop_services(cfg, phone_host, cert_dir)
    for svc in services:
        if svc["key"] == "cameras" and not follows:
            state = rig.http_json(svc["url"])
            if state is not None and (state.get("phone_url") or "") != phone_url:
                say(f"  {svc['name']}: running for {state.get('phone_url') or 'no address'}; started again for {phone_url}.")
                rig.kill(*svc["kill"])
                time.sleep(1.5)
        if svc["url"] and rig.http_up(svc["url"]):
            say(f"  {svc['name']}: already running.")
            continue
        if svc["key"] == "devices" and rig.processes("python*.exe", "*tracked_devices.py*"):
            rig.kill("python*.exe", "*tracked_devices.py*")
            time.sleep(1.0)
        rig.start_service(svc)
        say(f"  {svc['name']}: started.")
    for svc in services:
        if svc["key"] in ("bridge", "cameras", "devices") and svc["url"] and not rig.wait_for(svc["url"], 25):
            say(f"  {svc['name']}: not answering yet (see its window).")
    say("  This laptop runs the Quest set." if rig.mark_quest_active() else "  The running set could not be written down.")
    by = {s["key"]: s for s in services}
    if follows:
        for _ in range(10):
            told = (rig.http_json(by["cameras"]["url"]) or {}).get("phone_url") or ""
            if told:
                break
            time.sleep(1.0)
        if told and told != phone_url:
            say(f"  The camera service tells phones {told} (this kit expected {phone_url}).")
            phone_url = told
            phone_host = told.split("//")[-1].rsplit(":", 1)[0]
            net = next((a for a in nets if a["address"] == phone_host), net)
        cfg["active"].update(phone_url=phone_url, phone_host=phone_host, network=rig.network_name(net) if net else "")
        rig.save(cfg)
    if "devices" in by:
        head = rig.http_json(f"http://127.0.0.1:{p['devices']}/headset") or {}
        if head.get("message"):
            say(f"  Headset reader: {head['message']}")

    say(f"{label}'s services")
    ok, out = rig.send_app(cfg, address)
    say("  app and host scripts sent." if ok else f"  app not sent ({out[-200:]}); the copy already there is used.")
    verticals = os.path.join(rig.DATA, rig.VERTICALS)
    if os.path.exists(verticals) and rig.send_file(cfg, address, verticals):
        say("  board reading sent.")
    sent = rig.push_placements(cfg, address)
    if sent:
        say("  placements sent: " + ", ".join(sent))

    sk = f"{p['skeletons']}:127.0.0.1:{p['skeletons']}"
    old = tunnel_to(sk)
    root = h["root"].lower()
    running = rig.http_up(f"http://127.0.0.1:{p['skeletons']}/cameras", 3.0) and old and \
        all(f"@{address}" in c and root + "\\app\\" in c.lower() for c in old)          # this set's folder there
    if running and not rig.service_runs_this_copy(rig.host_app_state(cfg, address), rig.laptop_app_md5()):
        say("  skeleton service: an older copy was running there; it starts again with this laptop's.")
        running = False
    if running:
        say("  skeleton service: already running there, with this laptop's copy.")
    else:
        stop_elsewhere(cfg, old, address)
        rig.kill("ssh.exe", f"*{sk}*")
        time.sleep(1.0)
        rig.window(f"Camera skeletons on {label}", rig.tunnel_args(cfg, address), rig.KIT)
        say("  skeleton service: starting (the model loads when the first camera connects).")

    if h.get("docker"):
        code, state = rig.kokoro(cfg, "start", address)
        sp = f"{p['kokoro']}:127.0.0.1:{p['kokoro_host']}"
        if state == "RUNNING":
            old = tunnel_to(sp)
            if rig.http_up(f"http://127.0.0.1:{p['kokoro']}/health") and old and all(f"@{address}" in c for c in old):
                say("  Kokoro speech: already running there.")
            else:
                rig.kill("ssh.exe", f"*{sp}*")
                rig.window(f"Kokoro speech on {label}", rig.speech_tunnel_args(cfg, address), rig.KIT)
                say("  Kokoro speech: started.")
        else:
            say({"DOCKER_NOT_RUNNING": f"  Kokoro speech: Docker Desktop is not running on {label}. Open it there and press Start again;",
                 "DOCKER_MISSING": f"  Kokoro speech: {label} has no Docker;",
                 "IMAGE_MISSING": f"  Kokoro speech: the image is not on {label} (run Prepare for it again);"}.get(
                state, f"  Kokoro speech: did not start ({state or 'no answer'});") + " the trainer speaks with the Windows voice meanwhile.")
    else:
        say(f"  Kokoro speech: not set up on {label}; the trainer speaks with the Windows voice.")

    say("Status page")
    rig.kill("python*.exe", "*\\PortableRig\\rig_status.py*")
    rig.window("Presentation status", [sys.executable, os.path.join(rig.KIT, "rig_status.py")], rig.KIT)
    status = f"http://127.0.0.1:{p['status']}/"
    if rig.wait_for(status, 20):
        webbrowser.open(status)
        say(f"  {status}")
    else:
        say("  did not open (see its window, \"Presentation status\").")

    say("Waiting for the skeleton service...")
    if rig.wait_for(f"http://127.0.0.1:{p['skeletons']}/cameras", 120):
        say("  answering.")
    else:
        say(f"  not answering after 2 minutes; see its window, \"Camera skeletons on {label}\".")
    if link["kind"] == "cable":
        say(f"Phone page: {label} is on the cable, not on the phones' network, so it cannot try the page. The status page")
        say("  shows what Windows Firewall's own rules allow for the phones' network instead.")
    elif net and rig.same_network(address, net):
        reach = rig.phone_page_reachable(cfg, address, phone_url)
        say("Phone page: " + ("reachable from the network." if reach else "not checked." if reach is None else
                              "NOT reachable from the network. Windows Firewall may block it on this network; see the status page."))
    say()
    say(f"Phones: join the same network, open  {phone_url}  and press Start camera.")
    if todo:
        say("Before pressing Play in Unity:")
        for fix in todo:
            say(f"  - {fix}")
    say("Then open the Quest project in Unity and press Play; the headset shows the trainer over Link.")
    say("Everything else is on the status page.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
