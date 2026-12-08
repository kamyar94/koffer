# koffer

A presentation kit that starts and stops every Lift Trainer service with one click, runs the camera skeletons and the trainer's voice on a GPU computer over SSH, and shows a status page.

It is part of [konstruct](https://github.com/kamyar94/konstruct) and lives at `Quest3/03_Tools/PortableRig` there.

## What it does

- **Prepare GPU host** (once per GPU computer): checks SSH, keeps the computer's SSH host key, checks its NVIDIA GPU and driver, copies what the skeleton service needs into its folder, sets up Kokoro speech in Docker, and runs two checks there: the posture model on its GPU and Kokoro with no network. Anything that must be downloaded is listed with its size first and waits for a yes.
- **Start presentation** (on the day): runs the Quest 3 and Link checks (it opens the Link app when it is closed), finds the laptop's networks and the GPU computer, works out the phone page's address, and stops the VIVE set's copies of the services if they run. It then starts the laptop's services and sends the skeleton service's files, the board reading and the placements to the GPU computer. Last, it starts the skeleton service and Kokoro there through SSH tunnels and opens the status page.
- **Stop presentation**: copies the placements found during the day back to the laptop, then stops the skeleton service, Kokoro and Refine on the GPU computer, the tunnels, the laptop's services and the status page.
- **Status page** (`rig_status.py`, port 8490): one line saying whether everything is ready, the phone page's address with a QR code, every service with Start again, the laptop's network settings, the Quest 3 rows, the skeleton service's self-test and a test sentence. Every 10 s it copies newer placement files from the GPU computer and sends a new board reading to it.
- **Refine**: `refine_copy.py` copies the Refine service (kurate) with its RGB MoCap install from the home GPU computer to the presentation's GPU computer, as tar streams through the laptop, and checks it there without loading a model. `Start Refine.cmd` and `Stop Refine.cmd` start and stop it on purpose; Start presentation never starts it.

The kit keeps these rules:
- The skeleton model never runs on the laptop. If no prepared GPU computer is found, or its GPU does not answer, Start says why and starts nothing.
- SSH uses key login only; no password is stored. Each computer's host key is kept, so it is recognised at any address and another computer is never taken for it.
- It changes no Windows, Link, headset or Unity setting, and it never switches the Mobile Hotspot on; it says what to do instead.

## Requirements

- **The laptop:** Windows 10 or 11 and Python 3.9 or newer. The kit uses the standard library only.
- Windows' OpenSSH client (`ssh`, `scp`, `ssh-keyscan`), PowerShell, and an SSH key at `%USERPROFILE%\.ssh\id_ed25519.pub` (`ssh-keygen -t ed25519`).
- `openssl` (on the PATH or from Git for Windows), only when the camera service does not choose its own address and certificate.
- `uv`, only to make the CUDA 13 environment for a GPU with compute capability 10 or newer (RTX 50).
- **The GPU computer:** Windows with an NVIDIA GPU and driver 528 or newer (580 or newer for compute capability 10 and up), and the OpenSSH Server, which Prepare shows how to switch on. Docker Desktop is needed for Kokoro speech; without it the trainer speaks with the Windows voice.
- **Hardware:** the Kinect v2 on the laptop, the Quest 3 on its USB-C cable with the Meta Quest Link app, the phones, and one network that the laptop, the GPU computer and the phones join (such as the laptop's Mobile Hotspot), or a cable to the GPU computer.
- **konstruct's other tools** beside this folder: kamera (`PoseCams`), kinekt (`KinectLive`), korpus (`InstantHMR_Test`), kinescope (`Kinesync`), karton (`ObjectMarkers`) and, for Refine, kurate.

## Setup

1. Copy `rig.example.json` to `rig.json` and fill in your GPU computers: each one's `label`, `user`, `hostname`, `last_address` (its address) and `root` folder (see Configuration). `Prepare GPU host.cmd --host <user>@<gpu-host> --label <name>` can also add one.
2. On each GPU computer, switch on SSH with this laptop's key: run `Prepare GPU host.cmd --host <name> --only ssh`. When the computer does not answer on SSH, or refuses this laptop's key, it prints a PowerShell block to paste there as administrator. The block switches on the OpenSSH Server, opens port 22 in its firewall and adds this laptop's key. kinescope's Presentation page shows the same block with a Copy button.
3. Run `Prepare GPU host.cmd --host <name>`, and confirm the host key's fingerprint when asked.

`rig.json` and `known_hosts` hold your computers and their keys; they are never part of the repository.

## Run

The `.cmd` files run their script with the konstruct Python environment when it is installed, otherwise with `python` from the PATH, and keep their window open at the end.

| Command | Options |
|---|---|
| `Prepare GPU host.cmd` (`prepare_host.py`) | `--host` a label, computer name or address in `rig.json`, or `<user>@<gpu-host>` for a new one; `--label` a short name for a new one; `--root` its folder (no spaces); `--yes` copy without asking (downloads are still asked); `--only ssh\|copy\|app\|speech\|selftest` one step after the SSH checks; `--source laptop` (default) copies from this laptop's folders under `package`, the other choice from the home GPU computer's copy |
| `Start presentation.cmd` (`start_presentation.py`) | `--host` use only this GPU computer (label, computer name or address) |
| `Stop presentation.cmd` (`stop_presentation.py`) | `--keep` the laptop's services to leave running, comma separated: `bridge`, `cameras`, `devices`, `kinesync`, `markers` |
| `Start Refine.cmd`, `Stop Refine.cmd` | Run `refine_service.py start` and `stop`; `python refine_service.py state` says whether Refine answers |
| `python refine_copy.py` | `--host` the GPU computer (default: `target`); `--only copy\|check`; `--address` another address of it to copy over, such as its cable's |
| `python rig_status.py` | The status page alone (Start opens it) |
| `python rig_check.py` | Prints one line `CHECK <json>`: the networks, the GPU computers and where they answer; it changes nothing |
| `python quest.py` | Prints the Quest 3 and Link checks as JSON; it changes nothing |

When several GPU computers answer, one on a cable comes first, then one on the laptop's Mobile Hotspot, then the order in `rig.json`. A computer is looked for at its last address, its cable address and its name, then by its SSH host key on the laptop's networks.

### Ports

| Port | Where | What |
|---|---|---|
| 8443, 8444 | laptop | Phone page and camera service (kamera) |
| 18500 | laptop | Kinect bridge (kinekt) |
| 8453 | laptop | Headset reader (korpus) |
| 8470 | laptop | kinescope |
| 8480 | laptop | Object markers (karton) |
| 8490 | laptop | This kit's status page |
| 8452 | laptop, tunnelled to the GPU computer | Skeleton service (korpus); the same tunnel brings 8444, 18500, 8453 and 8480 to the GPU computer |
| 8456 | laptop, tunnelled to the GPU computer's 8880 | Kokoro speech (container `ite-kokoro`) |
| 8495 | laptop, tunnelled to the GPU computer | Refine (kurate) |
| 22 | GPU computer | SSH |

## HTTP endpoints

The status page on `http://127.0.0.1:8490`. A request must name `127.0.0.1:8490` or `localhost:8490` as its host, and every POST must carry the header `X-Rig: 1` (the page and kinescope send it).

| Method | Path | What it does |
|---|---|---|
| GET | `/` | The status page |
| GET | `/api/status` | Readiness, the network, the services, the phone page's address and QR code, the phones, the sensors and the checks |
| POST | `/api/start?key=<key>` | Starts a service again: a laptop service's key, `skeletons` or `kokoro` |
| POST | `/api/stop?key=<key>` | Stops one service |
| POST | `/api/selftest` | Runs the skeleton service's self-test, only when the GPU computer runs this laptop's copy |
| POST | `/api/private` | Asks the camera service to set the phones' network to Private (Windows asks for permission) |
| POST | `/api/speak` | One test sentence from Kokoro, as WAV |

## Configuration

`rig.json` (copied from `rig.example.json`) holds everything machine-specific. There are no environment variables.

```json
{
  "order": ["<name>"],
  "target": "<name>",
  "hosts": {
    "<name>": {"label": "<name>", "user": "<user>", "hostname": "<computer-name>",
               "last_address": "<gpu-host>", "root": "C:\\XRE_InstantHMR_Quest3"}
  }
}
```

| Key | Meaning |
|---|---|
| `order` | Host labels in the order they are tried |
| `target` | The host Prepare and `refine_copy.py` use by default; a whole Prepare sets it |
| `hosts.<name>.label`, `user`, `hostname`, `last_address`, `root` | The GPU computer's short name, Windows user, computer name, address and folder (default `C:\XRE_InstantHMR_Quest3`, no spaces); Start updates `last_address` |
| `hosts.<name>.clone_from` | Optional: a folder on that computer that already has the parts, copied there instead of over the network |
| `hosts.<name>.kokoro_image` | Optional: that computer's own Kokoro image, such as one built from `host/Dockerfile.kokoro-cu128` |
| `hosts.<name>.host_key`, `gpu`, `docker`, `prepared`, `selftest`, `speech_test` | Written by Prepare |
| `hosts.<name>.cable_address`, `cable_bind` | Written by Start when the computer is on a cable |
| `active` | The running presentation, written by Start and cleared by Stop |
| `kokoro` | `image` (default `ghcr.io/remsky/kokoro-fastapi-gpu:latest`) and `container` (`ite-kokoro`) |
| `ports` | The ports above |
| `laptop` | `pose_python`, `model_python` (the services' Python), `pose_certs`, `rig_certs` (certificate folders), `hotspot_prefix` |
| `package` | The laptop's folders Prepare copies from: `python`, `venv`, `instanthmr`, `hf_model`, `rfdetr`, `venv_cuda13` |
| `refine` | `root`, Refine's folder on the GPU computer (default `D:\XRE_Refine`); `refine_copy.py` writes the rest |

- `known_hosts` is written beside `rig.json` from its host keys, under the alias `xre-gpu-<label>`.
- konstruct files the kit reads: `Quest3/05_Data/Settings/tracking.json` (the laptop's services, when it lists them), `Quest3/05_Data/Settings/speech.json` (the test sentence's voice) and the placements and board reading in `Quest3/05_Data/InstantHMR_Test`. Start writes `Quest3/active_set.json`.
- On the GPU computer, `<root>` holds `Python311`, `venv`, `InstantHMR`, `huggingface`, `roboflow`, `data` and `app`. `host_run.cmd` sets `HF_HOME`, `HF_HUB_OFFLINE=1` and `RF_HOME` there, so nothing is downloaded.

## Files

| File | What it is |
|---|---|
| `Prepare GPU host.cmd`, `prepare_host.py` | Makes a GPU computer ready |
| `Start presentation.cmd`, `start_presentation.py` | Starts everything |
| `Stop presentation.cmd`, `stop_presentation.py` | Stops everything |
| `rig.py` | Shared parts: `rig.json`, SSH, finding networks and computers, certificates, the laptop's services, placements |
| `rig_status.py`, `qr.py` | The status page and its QR code maker (no packages needed) |
| `rig_check.py` | The read-only look-around used by kinescope |
| `quest.py` | Read-only Quest 3 and Link checks |
| `refine_copy.py` | Puts Refine on a GPU computer, prepared but not started |
| `refine_service.py`, `Start Refine.cmd`, `Stop Refine.cmd` | Starts, stops and checks Refine |
| `host/host_run.cmd`, `host/host_stop.cmd` | Run and stop the skeleton service on the GPU computer |
| `host/host_kokoro.cmd` | Kokoro's `start`, `stop` and `state` in Docker on the GPU computer |
| `host/host_selftest.py`, `host/host_speech_test.py` | Prepare's two checks on the GPU computer |
| `host/sitecustomize_cuda13.py` | Installed in a CUDA 13 environment so PyTorch loads first |
| `host/Dockerfile.kokoro-cu128` | Kokoro with PyTorch for CUDA 12.8, for RTX 50 GPUs |
| `host/refine_receipt_times.py` | Checks Refine's model files against their receipts |
| `rig.example.json` | Settings to copy to `rig.json` |
| `test_rig.py` | Tests |
| `LICENSE.md` | Licence |

## Tests

From this folder, with the folder in its place in konstruct:

```
python -m unittest test_rig
```

The tests use unittest and run offline: they use no SSH and start nothing on either computer, and the status page tests serve on a free local port. The QR code test needs `numpy` and `opencv-python`, the certificate test skips without `openssl`, and one test reads konstruct's `Quest3/05_Data/Settings/tracking.json`.

## Licence

All rights reserved. See LICENSE.md.
