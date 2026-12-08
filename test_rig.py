"""Offline tests of the start kit: host finding, SSH arguments, certificates, status page, QR code"""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import prepare_host  # noqa: E402
import qr            # noqa: E402
import quest         # noqa: E402
import rig           # noqa: E402
import rig_check     # noqa: E402
import rig_status    # noqa: E402
import stop_presentation  # noqa: E402

KEY_P = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakePeqcufaKeyForTests"
KEY_K = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakeKbsatucrKeyForTests"
HOME = {"address": "192.168.1.104", "prefix": 24, "alias": "Ethernet 7", "description": "Realtek USB GbE Family Controller #3", "network": "HomeNet"}
HOTSPOT = {"address": "192.168.137.1", "prefix": 24, "alias": "Local Area Connection* 10",
           "description": "Microsoft Wi-Fi Direct Virtual Adapter #2", "network": ""}
PHONE = {"address": "172.20.10.4", "prefix": 28, "alias": "Wi-Fi", "description": "Intel(R) Wi-Fi 6E AX211 160MHz", "network": "iPhone"}
WSL = {"address": "172.27.0.1", "prefix": 20, "alias": "vEthernet (WSL)", "description": "Hyper-V Virtual Ethernet Adapter", "network": ""}
VPN = {"address": "10.2.65.21", "prefix": 32, "alias": "Ethernet 6", "description": "PANGP Virtual Ethernet Adapter Secure #2", "network": ""}
NORD = {"address": "10.8.0.2", "prefix": 24, "alias": "Local Area Connection 2", "description": "TAP-NordVPN Windows Adapter V9", "network": ""}


def two_hosts():
    cfg = rig.load(os.path.join(HERE, "no_such_rig.json"))
    cfg["hosts"] = {
        "PEQCUFA": rig.merged(rig.HOST, {"label": "PEQCUFA", "user": "gpu", "hostname": "DESKTOP-PEQCUFA",
                                         "last_address": "192.168.1.103", "host_key": KEY_P, "root": r"E:\XRE_InstantHMR_Quest3", "prepared": "x"}),
        "KBSATUCR": rig.merged(rig.HOST, {"label": "KBSATUCR", "user": "presenter", "hostname": "LAPTOP-KBSATUCR",
                                          "last_address": "192.168.1.105", "host_key": KEY_K, "prepared": "x"}),
    }
    cfg["order"] = ["PEQCUFA", "KBSATUCR"]
    rig.select(cfg, "PEQCUFA")
    return cfg


class FindHostTest(unittest.TestCase):
    def find(self, addrs, up, keys, labels=None, cfg=None, names=None):
        cfg = cfg or two_hosts()
        names = names or {}
        res = lambda name: name if name[0].isdigit() else names.get(name) or (_ for _ in ()).throw(OSError("no such name"))
        return rig.find_hosts(cfg, addrs, labels, scan_fn=lambda ips: [ip for ip in ips if ip in up],
                              key_fn=lambda ip: keys.get(ip, ""), resolve=res)

    def test_at_home_peqcufa_is_the_default(self):
        found = self.find([HOME], {"192.168.1.103", "192.168.1.105"}, {"192.168.1.103": KEY_P, "192.168.1.105": KEY_K})
        self.assertEqual([f[0] for f in found], ["PEQCUFA", "KBSATUCR"])
        self.assertEqual(found[0], ("PEQCUFA", "192.168.1.103", "at its last address", "192.168.1.104"))

    def test_on_the_laptops_hotspot_the_host_there_wins_even_with_peqcufa_on_the_home_network(self):
        up = {"192.168.1.103", "192.168.137.20", "192.168.137.33"}
        keys = {"192.168.1.103": KEY_P, "192.168.137.20": "ssh-ed25519 AAAAsomeoneelse", "192.168.137.33": KEY_K}
        found = self.find([HOME, HOTSPOT, WSL], up, keys)
        self.assertEqual(found[0][:2], ("KBSATUCR", "192.168.137.33"))
        self.assertEqual(found[0][3], "192.168.137.1")
        self.assertIn("Mobile Hotspot", found[0][2])

    def test_on_a_phones_hotspot_it_is_found_on_that_small_network(self):
        found = self.find([PHONE], {"172.20.10.2"}, {"172.20.10.2": KEY_K})
        self.assertEqual([f[:2] for f in found], [("KBSATUCR", "172.20.10.2")])
        self.assertEqual(found[0][3], "172.20.10.4")

    def test_by_its_computer_name(self):
        found = self.find([PHONE], {"172.20.10.9"}, {"172.20.10.9": KEY_K}, names={"LAPTOP-KBSATUCR": "172.20.10.9"})
        self.assertEqual(found[0][:3], ("KBSATUCR", "172.20.10.9", "by its name"))

    def test_another_machine_with_ssh_is_not_taken_for_a_host(self):
        found = self.find([HOTSPOT], {"192.168.137.20"}, {"192.168.137.20": "ssh-ed25519 AAAAother"})
        self.assertEqual(found, [])
        self.assertIn("was not found", rig.why_not_found(two_hosts(), [HOTSPOT], ["KBSATUCR"]))

    def test_a_named_host_only(self):
        found = self.find([HOME], {"192.168.1.103", "192.168.1.105"}, {"192.168.1.103": KEY_P, "192.168.1.105": KEY_K}, ["KBSATUCR"])
        self.assertEqual([f[0] for f in found], ["KBSATUCR"])

    def test_without_any_network_it_says_to_switch_the_hotspot_on(self):
        self.assertEqual(self.find([WSL, VPN], set(), {}), [])
        self.assertIn("Mobile Hotspot", rig.why_not_found(two_hosts(), [WSL, VPN], ["KBSATUCR"]))

    def test_vpn_and_virtual_networks_are_never_scanned(self):
        scanned = []
        cfg = two_hosts()
        rig.find_hosts(cfg, [WSL, VPN, NORD], None, scan_fn=lambda ips: scanned.extend(ips) or [], key_fn=lambda ip: "",
                       resolve=lambda n: (_ for _ in ()).throw(OSError()))
        self.assertEqual(scanned, [])

    def test_the_hotspot_and_virtual_adapters_are_told_apart(self):
        self.assertEqual(rig.hotspot([HOME, HOTSPOT]), HOTSPOT)
        self.assertIsNone(rig.hotspot([HOME, PHONE]))
        for a in (WSL, VPN, NORD):
            self.assertTrue(rig.virtual(a), a["description"])
        for a in (HOME, PHONE, HOTSPOT):
            self.assertFalse(rig.virtual(a), a["description"])
        self.assertEqual(len(rig.subnet_of(PHONE)), 13, "a /28 phone hotspot: its own small network")
        self.assertEqual(len(rig.subnet_of(HOME)), 253)
        self.assertEqual(rig.network_name(HOTSPOT), "this laptop's Mobile Hotspot")
        self.assertEqual(rig.network_name(PHONE), "Wi-Fi iPhone")


CABLE = {"address": "169.254.40.12", "prefix": 16, "alias": "Ethernet", "description": "Realtek PCIe GbE Family Controller",
         "network": "Unidentified network", "gateway": False, "index": 16}
FIXED_CABLE = {"address": "10.10.10.1", "prefix": 24, "alias": "Ethernet", "description": "Realtek PCIe GbE Family Controller",
               "network": "", "gateway": False, "index": 16}
TETHER = {"address": "192.168.42.17", "prefix": 24, "alias": "Ethernet 9", "description": "Remote NDIS based Internet Sharing Device",
          "network": "Network 4", "gateway": True, "index": 21}
WIFI_HOME = {"address": "192.168.1.50", "prefix": 24, "alias": "Wi-Fi", "description": "Intel(R) Wi-Fi 6E AX211 160MHz",
             "network": "HomeNet", "gateway": True, "index": 15}


class CableTest(unittest.TestCase):

    def find(self, addrs, names=None, neighbors=(), up=None, keys=None, scanned=None):
        names = names or {}

        def res(name):
            if name in names:
                return names[name]
            if name[0].isdigit():
                return name
            raise OSError("no such name")
        up = up if up is not None else {"169.254.7.9": KEY_K, "192.168.1.103": KEY_P}
        scanned = scanned if scanned is not None else []
        cfg = two_hosts()
        cfg["hosts"]["KBSATUCR"]["last_address"] = "192.168.1.105"
        return rig.find_hosts(cfg, addrs, None, scan_fn=lambda ips: scanned.append(list(ips)) or [ip for ip in ips if ip in up],
                              key_fn=lambda ip: up.get(ip, ""), resolve=res, neighbors=lambda nets: list(neighbors))

    def test_each_network_is_told_apart(self):
        self.assertEqual([rig.kind(a) for a in (CABLE, FIXED_CABLE, TETHER, HOTSPOT, HOME, WIFI_HOME, WSL)],
                         ["cable", "cable", "tether", "hotspot", "network", "network", "virtual"])
        self.assertEqual(rig.network_name(CABLE), "the cable (no router)")
        wifi_failed = dict(WIFI_HOME, address="169.254.3.3", gateway=False)
        self.assertEqual([a["address"] for a in rig.usable([CABLE, TETHER, wifi_failed, HOTSPOT])], ["169.254.40.12", "192.168.137.1"],
                         "never a phone's tether, and a link-local address only on a cable")

    def test_the_gpu_computer_is_found_on_the_cable_by_its_name_and_comes_first(self):
        found = self.find([CABLE, HOME], names={"LAPTOP-KBSATUCR.local": "169.254.7.9"})
        self.assertEqual([(f[0], f[1]) for f in found], [("KBSATUCR", "169.254.7.9"), ("PEQCUFA", "192.168.1.103")])
        self.assertEqual(found[0][2], "by its name on the cable")
        self.assertEqual(rig.link_of([CABLE, HOME], found[0][1]), {"kind": "cable", "name": "the cable (no router)"})

    def test_it_is_found_through_windows_neighbour_table_and_only_with_its_own_key(self):
        found = self.find([CABLE], neighbors=["169.254.7.9"])
        self.assertEqual([(f[0], f[2]) for f in found], [("KBSATUCR", "found on the cable")])
        self.assertEqual(self.find([CABLE], neighbors=["169.254.7.9"], up={"169.254.7.9": "ssh-ed25519 AAAAanotherMachine"}), [])

    def test_a_link_local_cable_and_a_phones_tether_are_never_scanned(self):
        scanned = []
        self.find([CABLE, TETHER], up={}, scanned=scanned)
        flat = [ip for call in scanned for ip in call]
        self.assertFalse(any(ip.startswith("169.254.") for ip in flat), "a /16 is not scanned")
        self.assertFalse(any(ip.startswith("192.168.42.") for ip in flat), "the tether is not the rig's")

    def test_a_cable_with_fixed_addresses_is_scanned_like_any_small_network(self):
        found = self.find([FIXED_CABLE], up={"10.10.10.2": KEY_K})
        self.assertEqual([(f[0], f[1]) for f in found], [("KBSATUCR", "10.10.10.2")])

    def test_ssh_over_the_cable_leaves_from_this_laptops_cable_address(self):
        cfg = two_hosts()
        h = rig.select(cfg, "KBSATUCR")
        h.update(cable_address="169.254.10.2", cable_bind="169.254.10.1")
        self.assertIn("BindAddress=169.254.10.1", rig.ssh_args(cfg, "169.254.10.2"))
        self.assertNotIn("BindAddress=169.254.10.1", rig.ssh_args(cfg, "192.168.1.105"), "the home network as usual")
        self.assertIn("ConnectionAttempts=3", rig.ssh_args(cfg, "169.254.10.2"))

    def test_internet_through_a_phones_tether_is_named_as_such(self):
        self.assertEqual(rig.internet_route([CABLE, HOTSPOT, TETHER])["kind"], "tether")
        self.assertEqual(rig.internet_route([CABLE, HOTSPOT])["kind"], "", "none: the presentation does not need it")

    def test_on_the_cable_the_phone_page_row_reads_the_firewall(self):
        rig_status.STATE.update(quest=[], app_state=None, reach=None, host_up=True)
        cfg = two_hosts()
        cfg["active"] = {"host": "KBSATUCR", "address": "169.254.7.9", "phone_url": "https://192.168.137.1:8443",
                         "host_link": {"kind": "cable", "name": "the cable (no router)"}}
        phones = {"phone_url": "https://192.168.137.1:8443", "firewall": {"phones_allowed": True, "profile": "Private"}}
        with mock.patch.object(rig, "http_json", lambda url, timeout=1.5: {"phone_url": "https://192.168.137.1:8443", "cams": []} if "8444/state" in url else None), \
                mock.patch.object(rig, "http_up", lambda url, timeout=1.0: True), \
                mock.patch.object(rig, "camera_follows_network", lambda: True), \
                mock.patch.object(rig, "set_parts", lambda path=None: dict(SET_PARTS)), \
                mock.patch.object(rig, "processes", lambda *a: []):
            rows = {r["key"]: r for r in rig_status.services(cfg, phones)}
        self.assertTrue(rows["reach"]["ok"])
        self.assertIn("on the cable", rows["reach"]["line"])
        self.assertIn("on the cable (no router)", rows["host"]["line"])

    def test_the_operator_settings_are_read_where_they_can_be_and_never_red(self):
        rows = {r["name"]: r for r in rig_status.settings_rows([CABLE, HOTSPOT, TETHER, WIFI_HOME], HOTSPOT,
                                                                rig.internet_route([CABLE, HOTSPOT, TETHER]), False)}
        self.assertTrue(rows["Mobile hotspot"]["ok"])
        self.assertIsNone(rows["Wi-Fi not joined to another network"]["ok"])
        self.assertIn("HomeNet", rows["Wi-Fi not joined to another network"]["line"])
        self.assertIsNone(rows["This laptop on its charger"]["ok"])
        self.assertEqual((rows["Internet"]["ok"], rows["Internet"]["line"]), (True, "through a phone's USB tether, for help only"))
        self.assertIn("5 GHz", rows["Hotspot band"]["fix"])
        self.assertIn("Unity", rows["Not tried yet with no internet"]["line"])
        self.assertNotIn(False, [r["ok"] for r in rows.values()])


class SshTest(unittest.TestCase):
    def test_ssh_never_reads_the_answers_meant_for_prepare(self):
        seen = []

        def fake_run(args, **kw):
            seen.append(kw)
            return mock.Mock(returncode=0, stdout=b"", stderr=b"")
        with mock.patch.object(rig.subprocess, "run", fake_run):
            rig.run_ssh(two_hosts(), "hostname")
            rig.run_ssh(two_hosts(), "tar -xf -", stdin=b"data")
            rig.send_app(two_hosts())
        self.assertIs(seen[0]["stdin"], rig.subprocess.DEVNULL)
        self.assertEqual((seen[1]["input"], "stdin" in seen[1]), (b"data", False))
        self.assertIs(seen[2]["stdin"], rig.subprocess.DEVNULL)

    def test_each_hosts_key_is_kept_under_its_own_alias_and_used(self):
        with tempfile.TemporaryDirectory() as d:
            known = os.path.join(d, "known_hosts")
            cfg = two_hosts()
            rig.write_known(cfg, known)
            with open(known, encoding="utf-8") as f:
                lines = f.read().splitlines()
            self.assertEqual(lines, [f"xre-gpu-peqcufa {KEY_P}", f"xre-gpu-kbsatucr {KEY_K}"])
            rig.select(cfg, "KBSATUCR")
            args = rig.ssh_args(cfg, "192.168.137.33", known=known)
            self.assertIn("BatchMode=yes", args, "key login only: never a password prompt")
            self.assertIn("HostKeyAlias=xre-gpu-kbsatucr", args)
            self.assertIn("StrictHostKeyChecking=yes", args)
            self.assertEqual(args[-1], "presenter@192.168.137.33")

    def test_before_prepare_the_operators_own_known_hosts_is_used(self):
        cfg = two_hosts()
        cfg["hosts"]["KBSATUCR"]["host_key"] = ""
        rig.select(cfg, "KBSATUCR")
        self.assertFalse(any("HostKeyAlias" in a for a in rig.ssh_args(cfg)))

    def test_the_fingerprint_is_the_one_ssh_keygen_prints(self):
        key = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIAcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8gISIjJCUm"
        self.assertTrue(rig.fingerprint(key).startswith("SHA256:"))
        self.assertEqual(len(rig.fingerprint(key)), 50)

    def test_the_example_rig_json_keeps_the_first_host_as_the_default(self):
        cfg = rig.load(os.path.join(HERE, "rig.example.json"))
        self.assertEqual(cfg["order"][0], "HOME-GPU")
        self.assertEqual(cfg["host"]["root"], r"E:\XRE_InstantHMR_Quest3")
        self.assertEqual(cfg["target"], "LAB-GPU")
        self.assertEqual(rig.find_label(cfg, "laptop-gpu"), "LAB-GPU")

    def test_no_address_is_written_in_the_code(self):
        for name in ("rig.py", "prepare_host.py", "start_presentation.py", "stop_presentation.py", "rig_status.py", "quest.py"):
            with open(os.path.join(HERE, name), encoding="utf-8") as f:
                self.assertNotIn("192.168.1.", f.read(), name)


class DriveTest(unittest.TestCase):
    def test_a_drive_mapped_to_the_other_computer_is_named(self):
        drives = [{"drive": "E:", "remote": r"\\DESKTOP-PEQCUFA\GPU_DATA", "status": "Unavailable"},
                  {"drive": "S:", "remote": r"\\NAS\share", "status": "OK"}]
        self.assertEqual(rig.drives_of_absent_hosts(two_hosts(), "KBSATUCR", drives), [("E:", "PEQCUFA")])
        self.assertEqual(rig.drives_of_absent_hosts(two_hosts(), "PEQCUFA", drives), [], "at home E: is PEQCUFA's own")


class WindowTest(unittest.TestCase):
    def test_the_title_is_always_quoted(self):
        line = rig.window_line("Kinesync", [r"D:\py\python.exe", r"D:\x\kinesync.py"])
        self.assertTrue(line.startswith('cmd /c start "Kinesync" /min '), line)
        line = rig.window_line("Camera skeletons on PEQCUFA", ["ssh", "-o", "BatchMode=yes", r"E:\X\app\host_run.cmd"])
        self.assertIn('start "Camera skeletons on PEQCUFA" /min ssh -o BatchMode=yes E:\\X\\app\\host_run.cmd', line)

    def test_a_camera_service_that_follows_the_network_is_left_to_choose(self):
        with mock.patch.object(rig, "camera_follows_network", lambda: True):
            svc = {s["key"]: s for s in rig.laptop_services(two_hosts(), "192.168.137.1", r"D:\x")}
        cmd = svc["cameras"]["command"]
        self.assertTrue(cmd[-1].endswith("pose_cams.py"), cmd)
        self.assertNotIn("--show", cmd, "no camera windows on the laptop: the feeds are in Kinesync")
        self.assertNotIn("--phone-host", cmd)
        self.assertNotIn("--cert-dir", cmd)

    def test_the_camera_service_gets_the_phone_address_and_certificate(self):
        with mock.patch.object(rig, "camera_follows_network", lambda: False):
            svc = {s["key"]: s for s in rig.laptop_services(two_hosts(), "192.168.137.1", r"D:\Caches\PortableRig\certs\192.168.137.1")}
        cmd = svc["cameras"]["command"]
        self.assertNotIn("--show", cmd)
        self.assertEqual(cmd[cmd.index("--phone-host") + 1], "192.168.137.1")
        self.assertEqual(cmd[cmd.index("--cert-dir") + 1], r"D:\Caches\PortableRig\certs\192.168.137.1")
        self.assertEqual(svc["bridge"]["command"][-3:], ["--port", "18500", "--kinect"])
        self.assertEqual(svc["cameras"]["kill"][1], "*\\PoseCams\\pose_cams.py*", "never the tests' test_pose_cams.py")


class CertTest(unittest.TestCase):
    def test_a_certificate_is_made_once_for_each_new_address(self):
        if not rig.find_openssl():
            self.skipTest("no openssl")
        with tempfile.TemporaryDirectory() as d:
            cfg = two_hosts()
            cfg["laptop"]["pose_certs"] = os.path.join(d, "usual")
            cfg["laptop"]["rig_certs"] = os.path.join(d, "rig")
            folder, made = rig.cert_folder(cfg, "192.168.137.1")
            self.assertTrue(made)
            self.assertEqual(folder, os.path.join(d, "rig", "192.168.137.1"))
            self.assertIn("192.168.137.1", rig.cert_addresses(os.path.join(folder, "cert.pem")))
            self.assertEqual(rig.cert_folder(cfg, "192.168.137.1"), (folder, False), "kept, so a phone accepts it only once")
            os.makedirs(cfg["laptop"]["pose_certs"])
            for n in ("cert.pem", "key.pem"):
                with open(os.path.join(folder, n), "rb") as src, open(os.path.join(cfg["laptop"]["pose_certs"], n), "wb") as dst:
                    dst.write(src.read())
            self.assertEqual(rig.cert_folder(cfg, "192.168.137.1"), (cfg["laptop"]["pose_certs"], False), "the usual one when it covers the address")


class PrepareTest(unittest.TestCase):
    def test_the_environment_points_at_the_hosts_python(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "pyvenv.cfg"), "w", encoding="utf-8") as f:
                f.write("home = C:\\Users\\someone\\Python311\nimplementation = CPython\nversion_info = 3.11.9\n")
            text = prepare_host.pyvenv_cfg(d, r"D:\XRE_InstantHMR_Quest3").decode()
        self.assertTrue(text.startswith("home = D:\\XRE_InstantHMR_Quest3\\Python311\n"))
        self.assertIn("version_info = 3.11.9", text)
        self.assertEqual(text.count("home"), 1)

    def test_the_model_weights_are_sent_as_plain_files_in_the_hosts_layout(self):
        with tempfile.TemporaryDirectory() as d:
            hf = os.path.join(d, "hf")
            os.makedirs(os.path.join(hf, "refs"))
            os.makedirs(os.path.join(hf, "snapshots", "abc123"))
            with open(os.path.join(hf, "refs", "main"), "w") as f:
                f.write("abc123")
            for n in ("instanthmr-medium-fit2.onnx", "mhr-body.onnx"):
                with open(os.path.join(hf, "snapshots", "abc123", n), "wb") as f:
                    f.write(b"x")
            det = os.path.join(d, "rf-detr-medium.pth")
            with open(det, "wb") as f:
                f.write(b"y")
            names = [n for _, n in prepare_host.part_files({"hf_model": hf, "rfdetr": det}, "models")]
        hub = "huggingface/hub/models--momolesang--InstantHMR"
        self.assertEqual(names, [f"{hub}/refs/main", f"{hub}/snapshots/abc123/instanthmr-medium-fit2.onnx",
                                 f"{hub}/snapshots/abc123/mhr-body.onnx", "roboflow/models/rf-detr-medium.pth"])

    def test_the_venv_part_leaves_its_own_pyvenv_cfg_out(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, "Scripts"))
            for n in ("pyvenv.cfg", os.path.join("Scripts", "python.exe")):
                with open(os.path.join(d, n), "w") as f:
                    f.write("x")
            names = [n for _, n in prepare_host.part_files({"venv": d}, "venv")]
        self.assertEqual(names, ["venv/Scripts/python.exe"])

    def test_rtx_50_gpus_get_the_cuda_13_environment(self):
        self.assertTrue(rig.needs_cuda13({"name": "NVIDIA GeForce RTX 5070 Ti Laptop GPU", "compute_cap": "12.0"}))
        self.assertTrue(rig.needs_cuda13({"name": "NVIDIA GeForce RTX 5090"}))                # no capability read
        self.assertFalse(rig.needs_cuda13({"name": "NVIDIA GeForce RTX 4070 Ti", "compute_cap": "8.9"}))
        self.assertFalse(rig.needs_cuda13({"name": "NVIDIA GeForce RTX 4090 Laptop GPU"}))
        self.assertFalse(rig.needs_cuda13({}))
        cfg = two_hosts()
        self.assertEqual(prepare_host.sources(cfg, "laptop", {"compute_cap": "12.0"})["venv"], cfg["package"]["venv_cuda13"])
        self.assertEqual(prepare_host.sources(cfg, "laptop", {"compute_cap": "8.9"})["venv"], cfg["package"]["venv"])

    def test_an_environments_pytorch_build_is_read_from_its_folders(self):
        with tempfile.TemporaryDirectory() as d:
            site = os.path.join(d, "Lib", "site-packages")
            for n in ("torch-2.14.1+cu130.dist-info", "torchvision-0.29.1+cu130.dist-info", "torch_geometric-2.0.dist-info", "torch"):
                os.makedirs(os.path.join(site, n))
            self.assertEqual(prepare_host.env_versions(d), {"torch": "2.14.1+cu130", "torchvision": "0.29.1+cu130"})
            self.assertTrue(prepare_host.cuda13_ready({"package": {"venv_cuda13": d}}))
        self.assertFalse(prepare_host.cuda13_ready({"package": {"venv_cuda13": os.path.join(HERE, "no_such_env")}}))

    def test_powershell_output_is_read_past_its_progress_records(self):
        out = '{"parts": {"python": false}, "drives": [{"name": "C", "free": 5}]}\n#< CLIXML\n<Objs Version="1.1.0.1"></Objs>'
        self.assertEqual(rig.last_json(out)["parts"], {"python": False})
        self.assertIsNone(rig.last_json("#< CLIXML\n<Objs/>"))
        self.assertIn("$ProgressPreference = 'SilentlyContinue'", __import__("base64").b64decode(
            rig.ps_command("Get-Date").split()[-1]).decode("utf-16-le"))


class PlacementsTest(unittest.TestCase):
    def run_pull(self, theirs, mine):
        with tempfile.TemporaryDirectory() as d:
            if mine is not None:
                with open(os.path.join(d, "headset_placement.json"), "w", encoding="utf-8") as f:
                    json.dump(mine, f)

            def fetch(name, dest):
                if name != "headset_placement.json":
                    return False
                with open(dest, "w", encoding="utf-8") as f:
                    json.dump(theirs, f)
                return True
            copied = rig.pull_placements(two_hosts(), "192.168.137.33", folder=d, fetch=fetch)
            with open(os.path.join(d, "headset_placement.json"), encoding="utf-8") as f:
                return copied, json.load(f)

    def test_the_hosts_newer_placement_is_kept_here(self):
        copied, now = self.run_pull({"R": 2, "saved": "2026-12-01 10:05:00"}, {"R": 1, "saved": "2026-12-01 09:00:00"})
        self.assertEqual((copied, now["R"]), (["headset_placement.json"], 2))

    def test_the_quest_sets_placements_are_the_phones_and_the_headsets(self):
        self.assertEqual(rig.PLACEMENT_FILES, ("phone_placement.json", "headset_placement.json"))

    def test_an_older_one_from_the_host_does_not_replace_this_laptops(self):
        copied, now = self.run_pull({"R": 1, "saved": "2026-11-24 22:22:17"}, {"R": 3, "saved": "2026-12-01 10:00:00"})
        self.assertEqual((copied, now["R"]), ([], 3))

    def test_this_laptops_newer_placement_is_sent_to_a_host_with_an_older_one(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "phone_placement.json"), "w", encoding="utf-8") as f:
                json.dump({"saved": "2026-12-01 10:00:00"}, f)
            sent_paths = []

            def fetch(name, dest):
                with open(dest, "w", encoding="utf-8") as f:
                    json.dump({"saved": "2026-11-20 10:00:00"}, f)
                return True
            sent = rig.push_placements(two_hosts(), "x", folder=d, fetch=fetch, send=lambda p: sent_paths.append(p) or True)
        self.assertEqual(sent, ["phone_placement.json"])

    def test_the_newest_time_is_found_anywhere_in_the_file(self):
        self.assertEqual(rig.newest_time({"Note9": {"saved": "2026-12-01 09:00:00"}, "iPhone": {"saved": "2026-12-01 09:30:00"}}),
                         "2026-12-01 09:30:00")


SET_PARTS = {k: {"key": k} for k in ("bridge", "cameras", "devices", "markers", "kinesync")}


class StatusTest(unittest.TestCase):
    def setUp(self):
        rig_status.STATE.update(quest=[], app_state=None, app_md5="", selftest=None)
        for name, value in (("processes", lambda *a: []), ("set_parts", lambda path=None: dict(SET_PARTS))):
            patcher = mock.patch.object(rig, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def devices_row(self, answer):
        cfg = two_hosts()
        cfg["active"] = {"host": "PEQCUFA", "address": "192.168.1.103", "phone_url": ""}
        with mock.patch.object(rig, "http_json", lambda url, timeout=1.5: answer if "8453" in url else None), \
                mock.patch.object(rig, "http_up", lambda url, timeout=1.0: False), \
                mock.patch.object(rig, "camera_follows_network", lambda: False):
            return {r["key"]: r for r in rig_status.services(cfg)}["devices"]

    def test_the_headset_reader_shows_the_quest_heads_state(self):
        r = self.devices_row({"devices": {}, "headset": {"state": "no link", "message": "Calibrate with the board first."}})
        self.assertEqual((r["name"], r["ok"], r["line"]), ("Headset reader", True, "Calibrate with the board first."))
        r = self.devices_row({"devices": {"hmd": {}}, "headset": {"state": "in use"}})
        self.assertEqual(r["line"], "the trainer's head: in use")
        r = self.devices_row(None)
        self.assertEqual((r["ok"], r["restart"]), (False, True))
        self.assertNotIn("SteamVR", json.dumps(r))

    def test_the_self_test_runs_only_on_this_laptops_copy(self):
        cfg = two_hosts()
        cfg["active"] = {"host": "PEQCUFA", "address": "192.168.1.103"}
        md5 = "27F5AD9B03DFB348B829489585763055"
        calls = []
        same = {"md5": md5.lower(), "written": "2026-12-04T07:28:26", "started": "2026-12-04T07:51:04"}
        with mock.patch.object(rig, "http_json", lambda url, timeout=1.5: calls.append(url) or {"ok": True, "model": {"ok": True}}):
            r = rig_status.run_selftest(cfg, lambda c, a: dict(same, md5="0" * 32), lambda: md5)
            self.assertEqual((r["skipped"], r["ok"], calls), (True, None, []))
            self.assertIn("older copy than this laptop's", r["message"])
            self.assertIn("Start the skeleton service again", r["fix"])
            r = rig_status.run_selftest(cfg, lambda c, a: None, lambda: md5)
            self.assertIn("could not be asked", r["message"])
            r = rig_status.run_selftest(cfg, lambda c, a: same, lambda: md5)
            self.assertEqual((r["ok"], len(calls)), (True, 1))

    def test_a_service_started_before_its_file_was_written_is_an_older_copy(self):
        md5 = "ABC"
        self.assertTrue(rig.service_runs_this_copy({"md5": "abc", "written": "2026-12-04T07:28:26", "started": "2026-12-04T07:51:04"}, md5))
        self.assertFalse(rig.service_runs_this_copy({"md5": "abc", "written": "2026-12-04T07:28:26", "started": "2026-12-04T06:00:00"}, md5))
        self.assertFalse(rig.service_runs_this_copy({"md5": "abc", "written": "2026-12-04T07:28:26", "started": ""}, md5), "not running")
        self.assertFalse(rig.service_runs_this_copy({"md5": "def", "written": "x", "started": "y"}, md5))
        self.assertFalse(rig.service_runs_this_copy(None, md5))

    def test_the_skeleton_row_offers_start_again_for_an_older_copy(self):
        cfg = two_hosts()
        cfg["active"] = {"host": "PEQCUFA", "address": "192.168.1.103", "phone_url": ""}
        rig_status.STATE.update(app_state={"md5": "OLD", "written": "a", "started": "b"}, app_md5="NEW")
        with mock.patch.object(rig, "http_json", lambda url, timeout=1.5: {"status": "Cameras placed."}), \
                mock.patch.object(rig, "http_up", lambda url, timeout=1.0: True), \
                mock.patch.object(rig, "camera_follows_network", lambda: False):
            r = {x["key"]: x for x in rig_status.services(cfg)}["skeletons"]
        self.assertEqual((r["ok"], r["line"], r["restart"]), (False, "an older copy than this laptop's", True))

    def test_a_cuda_13_host_gets_pytorch_loaded_first(self):
        def sent(gpu):
            seen = []
            cfg = two_hosts()
            cfg["host"]["gpu"] = gpu
            with mock.patch.object(rig.subprocess, "run", lambda args, **k: seen.append(args) or mock.Mock(returncode=0, stdout=b"", stderr=b"")):
                ok, _ = rig.send_app(cfg, "192.168.1.105")
            return ok, seen
        ok, seen = sent({"name": "NVIDIA GeForce RTX 5070 Ti Laptop GPU", "compute_cap": "12.0"})
        self.assertTrue(ok)
        self.assertEqual(len(seen), 2)
        self.assertEqual(seen[1][-2], rig.CUDA13_SITE)
        self.assertTrue(seen[1][-1].endswith("/venv/Lib/site-packages/sitecustomize.py"), seen[1][-1])
        ok, seen = sent({"name": "NVIDIA GeForce RTX 4070 Ti", "compute_cap": "8.9"})
        self.assertEqual(len(seen), 1, "a CUDA 12 environment is left as it is")
        with open(rig.CUDA13_SITE, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("import torch", text)
        self.assertIn("except Exception", text, "it never stops Python from starting")

    def test_the_app_is_sent_with_its_own_file_times(self):
        seen = []
        with mock.patch.object(rig.subprocess, "run", lambda args, **k: seen.append(args) or mock.Mock(returncode=0, stdout=b"", stderr=b"")):
            ok, _ = rig.send_app(two_hosts(), "192.168.1.103")
        self.assertTrue(ok)
        self.assertIn("-p", seen[0][:seen[0].index(rig.APP_FILES[0])], "a file sent again unchanged keeps its time")

    def test_the_quest_checks_are_rows_and_a_red_one_means_not_ready(self):
        rig_status.STATE.update(quest=[{"key": "headset", "name": "Headset", "ok": False, "line": "on USB, Link off",
                                        "fix": "Put the headset on and choose Link in its Quick Settings."}], host_up=True)
        cfg = two_hosts()
        cfg["active"] = {"host": "PEQCUFA", "address": "192.168.1.103", "phone_url": ""}
        with mock.patch.object(rig, "http_json", lambda url, timeout=1.5: {}), \
                mock.patch.object(rig, "http_up", lambda url, timeout=1.0: True), \
                mock.patch.object(rig, "camera_follows_network", lambda: False):
            s = rig_status.status(cfg)
        self.assertIn("Headset", s["red"])
        self.assertFalse(s["ready"])

    def test_the_status_page_shows_every_service_the_phone_address_and_the_sensors(self):
        state = {"phone_url": "https://192.168.137.1:8443", "cams": [{"state": "ready"}, {"state": "disconnected"}]}
        answers = {"8444/state": state, "8452/status": {"status": "Cameras placed."},
                   "8453/devices": {"devices": {"hmd": {"valid": True}}, "headset": {"state": "in use", "message": ""}},
                   "18500/color.json": {"available": True, "fps": 15.0},
                   "8452/cameras": {"cameras": [{"name": "Galaxy Note9", "state": "not connected", "detected": False, "fps": 0,
                                                 "source": "phone:1", "fix": "Open https://192.168.137.1:8443 on the phone and press Start camera."}]}}
        json_of = lambda url, timeout=1.5: next((v for k, v in answers.items() if url.endswith(k)), None)
        cfg = two_hosts()
        cfg["hosts"]["KBSATUCR"]["docker"] = True
        cfg["active"] = {"host": "KBSATUCR", "address": "192.168.137.33", "phone_url": "https://192.168.137.1:8443",
                         "phone_host": "192.168.137.1", "network": "this laptop's Mobile Hotspot"}
        rig_status.STATE.update(host_up=True, reach=True, net={"hotspot": "192.168.137.1", "laptop": [], "addrs": []})
        with mock.patch.object(rig, "http_json", json_of), mock.patch.object(rig, "http_up", lambda url, timeout=1.0: "8456" not in url), \
                mock.patch.object(rig, "camera_follows_network", lambda: False):
            s = rig_status.status(cfg)
        by = {x["key"]: x for x in s["services"]}
        self.assertTrue(by["host"]["ok"])
        self.assertIn("KBSATUCR", by["skeletons"]["name"])
        self.assertTrue(by["cameras"]["ok"])
        self.assertEqual(by["cameras"]["line"], "1 camera connected")
        self.assertEqual(by["devices"]["line"], "the trainer's head: in use")
        self.assertTrue(by["bridge"]["ok"])
        self.assertTrue(by["reach"]["ok"])
        self.assertFalse(by["kokoro"]["ok"])
        self.assertIn("Docker Desktop", by["kokoro"]["fix"])
        self.assertFalse(s["ready"])
        self.assertEqual(s["red"], ["Kokoro speech"])
        self.assertEqual(s["phone_url"], "https://192.168.137.1:8443")
        self.assertTrue(s["qr"].startswith("<svg"))
        self.assertIn("Start camera", s["sensors"][0]["fix"])

    def test_the_camera_services_own_address_firewall_answer_and_phones_are_shown(self):
        phones = {"phone_url": "https://172.20.10.4:8443", "firewall": {"profile": "Public", "phones_allowed": False,
                  "note": "Windows Firewall lets phones in on Private networks only, and this network is Public."},
                  "phones": [{"id": "abc", "name": "Galaxy Note9", "connected": False, "state": "not connected",
                              "pictures_per_s": 0.0, "battery": None, "url": "https://172.20.10.4:8443/?id=abc", "qr": "/phone-qr.svg?phone=abc"}]}
        answers = {"8444/state": {"phone_url": "https://172.20.10.4:8443", "cams": []}, "8444/phones": phones}
        cfg = two_hosts()
        cfg["active"] = {"host": "KBSATUCR", "address": "172.20.10.2", "phone_url": "https://172.20.10.4:8443"}
        rig_status.STATE.update(host_up=True, reach=None, net={"hotspot": "", "laptop": [], "addrs": []})
        with mock.patch.object(rig, "camera_follows_network", lambda: True), \
                mock.patch.object(rig, "http_json", lambda url, timeout=1.5: next((v for k, v in answers.items() if url.endswith(k)), None)), \
                mock.patch.object(rig, "http_up", lambda url, timeout=1.0: True):
            s = rig_status.status(cfg)
        by = {x["key"]: x for x in s["services"]}
        self.assertFalse(by["reach"]["ok"], "the firewall's own rules already say phones are blocked")
        self.assertIn("Private networks only", by["reach"]["fix"])
        self.assertEqual(s["phone_url"], "https://172.20.10.4:8443")
        self.assertEqual(s["phones"][0]["url"], "https://172.20.10.4:8443/?id=abc")

    def test_a_camera_service_with_another_address_is_red(self):
        answers = {"8444/state": {"phone_url": "https://192.168.1.104:8443", "cams": []}}
        cfg = two_hosts()
        cfg["active"] = {"host": "PEQCUFA", "address": "192.168.137.5", "phone_url": "https://192.168.137.1:8443"}
        with mock.patch.object(rig, "http_json", lambda url, timeout=1.5: next((v for k, v in answers.items() if url.endswith(k)), None)), \
                mock.patch.object(rig, "http_up", lambda url, timeout=1.0: True), \
                mock.patch.object(rig, "camera_follows_network", lambda: False):
            rows = {r["key"]: r for r in rig_status.services(cfg)}
        self.assertFalse(rows["cameras"]["ok"])
        self.assertIn("192.168.137.1", rows["cameras"]["fix"])

    def test_set_to_private_shows_on_the_phone_page_row(self):
        phones = {"phone_url": "https://192.168.137.1:8443", "phones": [],
                  "firewall": {"profile": "Public", "phones_allowed": False, "private": True, "note": "camera panel wording"},
                  "set_private": {"possible": True, "state": "", "age_s": None}}
        cfg = two_hosts()
        cfg["active"] = {"host": "KBSATUCR", "address": "192.168.137.20", "phone_url": "https://192.168.137.1:8443"}
        rig_status.STATE.update(host_up=True, reach=None, net={"hotspot": "192.168.137.1", "laptop": [], "addrs": []})

        def reach_row():
            answers = {"8444/state": {"phone_url": "https://192.168.137.1:8443", "cams": []}, "8444/phones": phones}
            with mock.patch.object(rig, "camera_follows_network", lambda: True), \
                    mock.patch.object(rig, "http_json", lambda url, timeout=1.5: next((v for k, v in answers.items() if url.endswith(k)), None)), \
                    mock.patch.object(rig, "http_up", lambda url, timeout=1.0: True):
                return {x["key"]: x for x in rig_status.status(cfg)["services"]}["reach"]

        r = reach_row()
        self.assertFalse(r["ok"])
        self.assertTrue(r["private"])
        self.assertTrue(r["fix"].startswith("Set this network to Private: press Set to Private here"), r["fix"])
        phones["set_private"] = {"possible": True, "state": "asking", "age_s": 2}
        r = reach_row()
        self.assertFalse(r["private"], "no second button while Windows asks")
        self.assertTrue(r["fix"].startswith("Windows is asking for permission"), r["fix"])
        phones["set_private"] = {"possible": False, "state": ""}
        r = reach_row()
        self.assertFalse(r["private"])
        self.assertEqual(r["fix"], "camera panel wording")


class KinesyncLinkTest(unittest.TestCase):
    """Tests what Kinesync's page uses: the look-around, the status page guard, Set to Private, --keep"""

    def test_the_look_around_lists_each_host_without_its_key(self):
        cfg = two_hosts()
        cfg["hosts"]["KBSATUCR"].update(host_key="", prepared="")
        cfg["target"] = "KBSATUCR"
        found = [("PEQCUFA", "192.168.1.103", "at its last address", "192.168.1.104")]
        out = rig_check.check(cfg, [HOME], find=lambda c, a: found, block=lambda: "BLOCK")
        json.dumps(out)
        self.assertEqual(out["would_use"], "PEQCUFA")
        self.assertEqual(out["networks"], [{"name": rig.network_name(HOME), "address": "192.168.1.104", "hotspot": False}])
        p, k = out["hosts"]
        self.assertEqual((p["found"]["address"], p["key_kept"], p["target"]), ("192.168.1.103", True, False))
        self.assertEqual((k["found"], k["key_kept"], k["target"]), (None, False, True))
        self.assertEqual(out["ssh_block"], "BLOCK")
        self.assertNotIn(KEY_P, json.dumps(out))
        out = rig_check.check(cfg, [HOME], find=lambda c, a: [("KBSATUCR", "192.168.1.105", "at its last address", "192.168.1.104")],
                              block=lambda: "")
        self.assertEqual(out["would_use"], "", "an unprepared host answering is not used")

    def test_the_status_page_answers_this_computer_only_and_its_buttons_need_its_header(self):
        import http.client
        import threading
        cfg = two_hosts()
        cfg["ports"]["status"] = free_port()
        server = rig_status.serve(cfg)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            def ask(method, path, host=None, headers=None):
                c = http.client.HTTPConnection("127.0.0.1", cfg["ports"]["status"], timeout=5)
                c.request(method, path, headers=dict({"Host": host or f"127.0.0.1:{cfg['ports']['status']}"}, **(headers or {})))
                r = c.getresponse()
                r.read()
                return r.status
            self.assertEqual(ask("GET", "/"), 200)
            self.assertEqual(ask("GET", "/", host="example.com"), 403)
            self.assertEqual(ask("POST", "/api/nothing"), 403)                       # no header
            self.assertEqual(ask("POST", "/api/nothing", headers={"X-Rig": "1"}), 404)
        finally:
            server.shutdown()
            server.server_close()

    def test_set_private_asks_the_camera_service(self):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        seen, answer = [], {"state": "asking"}

        class Cameras(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                seen.append((self.path, self.headers.get("Origin")))
                body = json.dumps(answer).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Cameras)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            cfg = {"ports": {"cameras": server.server_address[1]}}
            self.assertEqual(rig_status.set_private(cfg), rig_status.PRIVATE_STATES["asking"])
            self.assertEqual(seen, [("/phones/private", None)])
            answer["state"] = "not needed"
            self.assertEqual(rig_status.set_private(cfg), "This network does not need it.")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual(rig_status.set_private({"ports": {"cameras": free_port()}}), "The camera service did not answer.")

    def test_stop_can_leave_kinesync_running(self):
        def stopped(argv):
            killed = []
            cfg = two_hosts()
            with mock.patch.object(sys, "argv", ["stop_presentation.py"] + argv), \
                    mock.patch.object(rig, "load", lambda path=None: cfg), mock.patch.object(rig, "save", lambda c, path=None: None), \
                    mock.patch.object(rig, "port_open", lambda *a, **k: False), mock.patch.object(rig, "processes", lambda *a: []), \
                    mock.patch.object(rig, "kill", lambda name, pattern: killed.append(pattern) or 0), \
                    mock.patch.object(rig, "port_processes", lambda port: []), mock.patch.object(rig, "stop_pids", lambda pids: None), \
                    mock.patch.object(rig, "http_up", lambda *a, **k: False), \
                    mock.patch.object(stop_presentation.time, "sleep", lambda s: None), mock.patch("builtins.print"):
                stop_presentation.main()
            return killed
        self.assertTrue(any("kinesync.py" in p for p in stopped([])))
        kept = stopped(["--keep", "kinesync"])
        self.assertFalse(any("kinesync.py" in p for p in kept))
        self.assertTrue(any("tracked_devices.py" in p for p in kept), "the other parts still stop")


def free_port():
    import socket
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def link_log_line(client, to, frm="ZeroState", t="02/12 01:30:04.632"):
    return (f'{t} [   66952] {{INFO}}    [xrstreaming] [V3] [arvr\\DiscoSession.cpp:2135 requestStateChange] [xrstreaming_xrs_state] '
            f'{{"event":"state_transition","from_state":"{frm}","to_state":"{to}","client_id":{client},"reason":"x"}}\n')


class QuestTest(unittest.TestCase):
    """The Quest 3 checks"""

    def rows(self, **over):
        probe = {"usb": [{"name": "Reality Labs Composite XRSP Interface", "status": "OK"}],
                 "images": ["OVRServer_x64.exe"], "service": "Running",
                 "audio": [{"name": quest.SPEAKERS, "status": "OK"}, {"name": quest.MICROPHONE, "status": "OK"}],
                 "default_mic": quest.MICROPHONE,
                 "unity": [r'"D:\U\Unity.exe" -projectPath "' + quest.UNITY_PROJECT + '"']}
        probe.update(over.pop("probe", {}))
        args = dict(p=probe, link={"state": "on"}, sw=quest.switches({n: 1 for n, _, _ in quest.SWITCHES}),
                    pieces={"layers": r"X\LinkOpenXRLayers.cs", "play_link": r"X\QuestLinkRuntime.cs"},
                    layers_on=[r"D:\VIVE\ViveOpenXRHandTracking.json"], runtime=r"D:\Meta Horizon\x.json")
        args.update(over)
        return {r["key"]: r for r in quest.checks(**args)}

    def test_everything_ready_is_green(self):
        rows = self.rows()
        self.assertTrue(all(r["ok"] is True for r in rows.values()), rows)
        self.assertEqual(rows["headset"]["line"], "on USB, Link on")

    def test_a_developer_switch_off_is_red_and_named(self):
        sw = quest.switches({"ExperimentalExtensions": 1, "PassthroughOverLink": 0, "PassthroughCameraAccessOverLink": 1})
        r = self.rows(sw=sw)["link_switches"]
        self.assertFalse(r["ok"])
        self.assertIn("Passthrough over Meta Quest Link", r["fix"])
        self.assertIn("Settings, Beta", r["fix"])
        r = self.rows(sw=quest.switches({"ExperimentalExtensions": 1, "PassthroughOverLink": 1, "PassthroughCameraAccessOverLink": 1}))
        self.assertTrue(r["link_switches"]["ok"], "spatial data is not needed")

    def test_the_headset_on_usb_without_link_is_red(self):
        r = self.rows(link={"state": "off"})["headset"]
        self.assertEqual((r["ok"], r["line"]), (False, "on USB, Link off"))
        self.assertIn("Quick Settings", r["fix"])
        r = self.rows(link={"state": "off"}, probe={"usb": []})["headset"]
        self.assertIn("USB-C cable", r["fix"])

    def test_the_headsets_speakers_and_microphone_are_named(self):
        r = self.rows(probe={"audio": [{"name": quest.SPEAKERS, "status": "OK"}, {"name": quest.MICROPHONE, "status": "Unknown"}]})["audio"]
        self.assertFalse(r["ok"])
        self.assertEqual(r["line"], "missing: Headset Microphone (Oculus Virtual Audio Device)")
        self.assertTrue(self.rows()["audio"]["ok"])

    def test_another_default_microphone_is_an_operator_note(self):
        r = self.rows(probe={"default_mic": "Microphone (FIFINE 683 Microphone)"})["default_mic"]
        self.assertIsNone(r["ok"], "a note: changing the default is left to the operator")
        self.assertEqual(r["fix"], "Windows listens to Microphone (FIFINE 683 Microphone): make the headset's microphone "
                                   "the default in Windows' Sound settings.")
        self.assertTrue(self.rows()["default_mic"]["ok"])

    def test_without_the_link_runtime_the_app_is_red(self):
        self.assertFalse(self.rows(probe={"images": []})["link_app"]["ok"])
        self.assertFalse(self.rows(runtime="")["link_app"]["ok"])

    def test_vive_layers_without_the_projects_script_are_red(self):
        self.assertFalse(self.rows(pieces={"layers": "", "play_link": ""})["layers"]["ok"])
        self.assertTrue(self.rows(pieces={"layers": "", "play_link": ""}, layers_on=[])["layers"]["ok"])

    def test_notes_are_not_red(self):
        rows = self.rows(pieces={"layers": "x.cs", "play_link": ""}, probe={"images": ["OVRServer_x64.exe", "vrserver.exe"],
                         "unity": [r'"D:\U\Unity.exe" -projectPath "' + quest.VIVE_PROJECT + '"']})
        self.assertEqual([rows[k]["ok"] for k in ("play_link", "steamvr", "unity")], [None, None, None])
        self.assertIn("Close the VIVE project", rows["unity"]["fix"])

    def test_link_is_on_while_a_session_is_started_and_read_a_little_at_a_time(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "Service_2026-12-01_19.04.37.txt")
            with open(path, "w", encoding="utf-8") as f:
                f.write("noise\n" + link_log_line(1315925813, "ClientServerConnected") + link_log_line(1315925813, "SessionStarted"))
            log = quest.LinkLog(d)
            self.assertEqual(log.read()["state"], "on")
            with open(path, "a", encoding="utf-8") as f:
                f.write(link_log_line(1315925813, "ZeroState", "SessionStarted"))
            self.assertEqual(log.read()["state"], "off")
            with open(path, "a", encoding="utf-8") as f:
                f.write(link_log_line(4001423130, "SessionStarted") + "a half line without its end")
            self.assertEqual(log.read()["state"], "on")
            with open(os.path.join(d, "Service_2026-12-02_08.00.00.txt"), "w", encoding="utf-8") as f:
                f.write("a new log after the service started again\n")
            self.assertEqual(log.read()["state"], "off")
        self.assertEqual(quest.LinkLog(os.path.join(HERE, "no_such_folder")).read()["state"], "unknown")

    def test_the_projects_link_scripts_are_found(self):
        with tempfile.TemporaryDirectory() as d:
            ed = os.path.join(d, "Assets", "GroupProject", "Quest3", "Editor")
            tests = os.path.join(d, "Assets", "GroupProject", "Quest3Tests")
            os.makedirs(ed)
            os.makedirs(tests)
            with open(os.path.join(ed, "QuestAutoPlay.cs"), "w") as f:
                f.write("[InitializeOnLoad] XR_SELECTED_RUNTIME_JSON")
            self.assertEqual(quest.project_pieces(d), {"layers": "", "play_link": ""}, "QuestAutoPlay sets it for its own Plays only")
            with open(os.path.join(ed, "QuestLinkRuntime.cs"), "w") as f:
                f.write("[InitializeOnLoad] static class QuestLinkRuntime { const string S = \"XR_SELECTED_RUNTIME_JSON\"; }")
            with open(os.path.join(tests, "LinkOpenXRLayers.cs"), "w") as f:
                f.write("[RuntimeInitializeOnLoadMethod] " + " ".join(quest.VIVE_LAYERS))
            found = quest.project_pieces(d)
        self.assertTrue(found["layers"].endswith("LinkOpenXRLayers.cs"))
        self.assertTrue(found["play_link"].endswith("QuestLinkRuntime.cs"))

    def test_the_headset_needs_its_link_interface(self):
        self.assertFalse(quest.headset_on_usb([{"name": "Reality Labs Composite ADB Interface", "status": "OK"}]))
        self.assertFalse(quest.headset_on_usb([{"name": "Reality Labs Composite XRSP Interface", "status": "Error"}]))


class QuestSetTest(unittest.TestCase):
    """Tests the Quest set's services on the laptop are told apart from the VIVE set's"""

    def test_the_sets_own_list_decides_and_steamvr_is_never_started(self):
        parts = rig.set_parts(os.path.join(rig.PROJECT, "05_Data", "Settings", "tracking.json"))
        self.assertIsNotNone(parts, "the Quest set's tracking.json")
        for key in ("skeletons", "speech", "steamvr"):
            self.assertNotIn(key, parts)
        with mock.patch.object(rig, "camera_follows_network", lambda: True):
            svc = rig.laptop_services(two_hosts(), parts={"bridge": {}, "cameras": {}, "markers": {}})
        self.assertEqual([s["key"] for s in svc], ["bridge", "cameras", "markers"])

    def test_tracking_jsons_objects_is_the_kits_markers_and_a_new_part_is_started_as_listed(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "tracking.json")
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"parts": [{"key": "objects"}, {"key": "steamvr", "exe": "x"},
                                     {"key": "surfaces", "name": "Room surfaces", "exe": "03_Tools/RoomSurfaces/RoomSurfaces.exe",
                                      "args": "--port 18496", "cwd": "03_Tools/RoomSurfaces", "check": "http://127.0.0.1:18496/",
                                      "match": "RoomSurfaces.exe"}]}, f)
            parts = rig.set_parts(path)
        self.assertEqual(sorted(parts), ["markers", "surfaces"])
        svc = {s["key"]: s for s in rig.laptop_services(two_hosts(), parts=parts)}
        self.assertEqual(svc["surfaces"]["command"], [os.path.join(rig.PROJECT, "03_Tools/RoomSurfaces/RoomSurfaces.exe"), "--port", "18496"])
        self.assertEqual(svc["surfaces"]["kill"], ("*", "*RoomSurfaces.exe*"))
        self.assertIn("markers", svc)

    def test_without_the_list_the_kits_own_services_run(self):
        svc = rig.laptop_services(two_hosts(), parts={})
        self.assertEqual([s["key"] for s in svc], ["bridge", "cameras", "devices", "kinesync", "markers"])
        self.assertEqual(svc[2]["name"], "Headset reader")

    def test_each_set_is_told_apart_as_switch_set_does(self):
        quest_py = os.path.join(rig.PROJECT, "03_Tools", "Kinesync", "kinesync.py")
        rows = [(1, "python.exe", f'"C:\\Py311\\python.exe" "{quest_py}"', "", 0),
                (2, "python.exe", r'"D:\Caches\Python\xre-pose\Scripts\python.exe" pose_cams.py', "", 0),
                (3, "python3.9.exe", r"C:\WindowsApps\python.exe pose_cams.py", r'"D:\Caches\Python\xre-pose\Scripts\python.exe" pose_cams.py', 2),
                (4, "python3.9.exe", r"C:\WindowsApps\python.exe pose_cams.py", r'"D:\Caches\Python\xre-pose-quest3\Scripts\python.exe" pose_cams.py', 9),
                (5, "ssh.exe", r"ssh -L 8452:127.0.0.1:8452 gpu@h E:\XRE_InstantHMR\app\peqcufa_run.cmd", "", 0),
                (6, "ssh.exe", r"ssh -L 8452:127.0.0.1:8452 gpu@h C:\XRE_InstantHMR_Quest3\app\host_run.cmd", "", 0),
                (7, "KinectBridge.exe", r'"D:\P\03_Tools\KinectLive\bin\KinectBridge.exe" --port 18500', "", 0)]
        self.assertEqual([pid for pid, _ in rig.vive_set_running(rows)], [2, 3, 5, 7])

    def test_a_service_started_by_its_name_alone_is_stopped_by_its_port(self):
        svc = {s["key"]: s for s in rig.laptop_services(two_hosts(), parts={})}["markers"]
        listening = [(50720, r'"C:\Py311\python.exe" object_markers.py', 79964, r'"D:\Caches\venvs\instanthmr_quest3\Scripts\python.exe" object_markers.py'),
                     (11, "other.exe --port 8480", 1, "explorer.exe")]
        stopped = []
        with mock.patch.object(rig, "kill", lambda *a: 0), mock.patch.object(rig, "stop_pids", lambda pids: stopped.extend(pids)):
            n = rig.stop_service(svc, listening)
        self.assertEqual((n, stopped), (1, [79964]), "the venv's launcher, with its child; never another program on the port")
        self.assertEqual(rig.port_of(svc["url"]), 8480)

    def test_start_writes_the_running_set_as_switch_set_does(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "active_set.json")
            self.assertTrue(rig.mark_quest_active(path, now="2026-12-02T03:10:00"))
            with open(path, "rb") as f:
                raw = f.read()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf{\r\n"), "UTF-8 with a byte order mark, as Windows PowerShell writes it")
        self.assertEqual(json.loads(raw.decode("utf-8-sig")), {"set": "Quest", "root": rig.PROJECT, "at": "2026-12-02T03:10:00"})

    def test_the_skeleton_tunnel_carries_the_object_markers_too(self):
        cfg = two_hosts()
        args = rig.tunnel_args(cfg, "192.168.1.103")
        for port in (8444, 18500, 8453, 8480):
            self.assertIn(f"{port}:127.0.0.1:{port}", args)
        self.assertTrue(args[-1].endswith(r"E:\XRE_InstantHMR_Quest3\app\host_run.cmd"))

    def test_start_stops_the_vive_sets_skeleton_service_where_its_tunnel_leads(self):
        import start_presentation
        cfg = two_hosts()
        tunnel = r"ssh -o ExitOnForwardFailure=yes -R 8480:127.0.0.1:8480 -L 8452:127.0.0.1:8452 gpu@192.168.1.103 E:\XRE_InstantHMR\app\peqcufa_run.cmd"
        ran, stopped = [], []
        with mock.patch.object(rig, "vive_set_running", lambda: [(5, tunnel), (7, "KinectBridge.exe")]), \
                mock.patch.object(rig, "run_ssh", lambda c, cmd, address=None, timeout=60, stdin=None: ran.append((c["host"]["label"], cmd)) or (0, "")), \
                mock.patch.object(rig, "stop_pids", lambda pids: stopped.extend(pids)), \
                mock.patch.object(start_presentation.time, "sleep", lambda s: None), \
                mock.patch.object(start_presentation, "say", lambda text="": None):
            start_presentation.stop_vive_set(cfg)
        self.assertEqual(ran, [("PEQCUFA", r"E:\XRE_InstantHMR_Quest3\app\host_stop.cmd")])
        self.assertEqual(stopped, [5, 7])


class RefineTest(unittest.TestCase):
    """Refine on the GPU computer"""

    def test_start_presentation_never_starts_refine(self):
        with open(os.path.join(HERE, "start_presentation.py"), encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("refine", text.lower())
        self.assertNotIn("8495", text)

    def test_refine_runs_on_the_gpu_computer_with_its_own_tunnel(self):
        import refine_service
        cfg = two_hosts()
        rig.select(cfg, "KBSATUCR")
        cfg["refine"] = {"root": r"D:\XRE_Refine"}
        args = refine_service.tunnel_args(cfg, "169.254.7.9", 8495)
        self.assertIn("8495:127.0.0.1:8495", args)
        self.assertEqual(args[-1], r'"C:\XRE_InstantHMR_Quest3\venv\Scripts\python.exe" -u "D:\XRE_Refine\app\postprocess_service.py" '
                                   r'--data "D:\XRE_Refine\state" --rgbmocap "D:\XRE_Refine\RGBMoCap" --port 8495')

    def test_stop_presentation_stops_refine_too(self):
        import refine_service
        calls = []
        cfg = two_hosts()
        with mock.patch.object(sys, "argv", ["stop_presentation.py"]), \
                mock.patch.object(rig, "load", lambda path=None: cfg), mock.patch.object(rig, "save", lambda c, path=None: None), \
                mock.patch.object(rig, "port_open", lambda *a, **k: False), mock.patch.object(rig, "processes", lambda *a: []), \
                mock.patch.object(rig, "kill", lambda name, pattern: calls.append(pattern) or 0), \
                mock.patch.object(rig, "port_processes", lambda port: []), mock.patch.object(rig, "stop_pids", lambda pids: None), \
                mock.patch.object(rig, "http_up", lambda *a, **k: False), \
                mock.patch.object(stop_presentation.time, "sleep", lambda s: None), mock.patch("builtins.print"):
            stop_presentation.main()
        self.assertIn("*8495:127.0.0.1:8495*", calls)


class CloneTest(unittest.TestCase):
    """Tests the Quest set's folder is copied on a host that has the VIVE set's, not over the network"""

    def test_only_whole_parts_are_copied_on_the_host(self):
        other = {"parts": {"python": True, "venv": True, "instanthmr": True, "models": False}, "venv_torch": "2.14.1+cu130"}
        self.assertEqual(prepare_host.clone_plan(["python", "venv", "instanthmr", "models", "data"], other, True),
                         ["python", "venv", "instanthmr"], "the models and the Quest set's own data come from this laptop")
        other["venv_torch"] = "2.14.1+cu126"
        self.assertNotIn("venv", prepare_host.clone_plan(["venv"], other, True), "an RTX 50 needs the CUDA 13 build")
        self.assertIn("venv", prepare_host.clone_plan(["venv"], other, False))
        self.assertEqual(prepare_host.clone_plan(["python"], None, False), [])

    def test_the_copy_on_the_host_keeps_the_files_and_does_not_mirror(self):
        cmd = prepare_host.clone_command(r"C:\XRE_InstantHMR", r"C:\XRE_InstantHMR_Quest3", "venv")
        self.assertTrue(cmd.startswith(r'robocopy "C:\XRE_InstantHMR\venv" "C:\XRE_InstantHMR_Quest3\venv" /E '), cmd)
        self.assertNotIn("/MIR", cmd)
        self.assertNotIn("/PURGE", cmd)

    def test_the_example_rig_json_makes_the_lab_hosts_quest_folder_from_its_own(self):
        cfg = rig.load(os.path.join(HERE, "rig.example.json"))
        k = cfg["hosts"]["LAB-GPU"]
        self.assertEqual((k["root"], k["clone_from"]), (r"C:\XRE_InstantHMR_Quest3", r"C:\XRE_InstantHMR"))


class QrTest(unittest.TestCase):
    def test_the_codes_read_back(self):
        import cv2
        import numpy as np
        det = cv2.QRCodeDetector()
        for text in ("https://192.168.137.1:8443", "https://172.20.10.4:8443", "A", "x" * 106):
            m = np.array(qr.matrix(text), np.uint8)
            img = cv2.resize((np.pad(1 - m, 4, constant_values=1) * 255).astype(np.uint8), None, fx=10, fy=10,
                             interpolation=cv2.INTER_NEAREST)
            self.assertEqual(det.detectAndDecode(img)[0], text)
        with self.assertRaises(ValueError):
            qr.matrix("x" * 107)


if __name__ == "__main__":
    unittest.main()
