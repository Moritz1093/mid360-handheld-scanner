# MID360 Handheld Scanner

A mobile LiDAR scanner built from a **Livox Mid-360** and a **Khadas VIM3 Pro**. It records point cloud and IMU
as a **ROS 1 or ROS 2 bag** and is operated entirely from a **web page on your phone** – no laptop in the field.
Finished scans are copied to a USB stick with checksum verification and processed on a PC (e.g. with FAST-LIO2).

<p align="center">
  <img src="images/scanner-front.jpg" width="45%" alt="Scanner, front">
  <img src="images/scanner-back.jpg" width="45%" alt="Scanner, back with on/off switch and USB stick">
</p>

> **Status:** in use since November 2026 (recordings processed with FAST-LIO2 / FAST-LIVO2).
> Not tested yet: recovery after a real power loss, and a full 30-minute recording in the field.

The hardware is split into three repositories, because the sensor head and the compute box are also used on
other platforms:

| Repository | What | License |
|---|---|---|
| [mid360-sensor-head](https://github.com/Moritz1093/mid360-sensor-head) | Mid-360 with roll cage, M12 breakout board, mounting plate | CC BY 4.0 |
| [vim3-compute-box](https://github.com/Moritz1093/vim3-compute-box) | VIM3 + UBEC + RTC battery in a case (closed by the sensor head plate) | GPL-3.0 (case) / CC BY 4.0 |
| **mid360-handheld-scanner** (this repo) | Grip with battery, software, complete guide | MIT (code) / CC BY 4.0 (CAD, docs) |

**Contents**
0. [At a glance](#at-a-glance)
1. [Hardware](#1-hardware)
2. [Wiring and power](#2-wiring-and-power)
3. [Software setup](#3-software-setup)
4. [Operation on the phone](#4-operation-on-the-phone)
5. [Recommended settings and storage](#5-recommended-settings-and-storage)
6. [Data on the PC](#6-data-on-the-pc)
7. [Troubleshooting](#7-troubleshooting)
8. [Maintenance and updates](#8-maintenance-and-updates)
9. [Repository layout](#9-repository-layout)
10. [License and credits](#10-license-and-credits)

---

## At a glance

**What you control on the phone** – and what the scanner does by itself:

```mermaid
flowchart TB
  H["📱 Phone<br/>Wi-Fi of the scanner → http://10.42.0.1"]

  subgraph A["Tab “Record”"]
    direction TB
    A1["Switch<br/>ROS 1 / ROS 2"]
    A2["Settings<br/>format · compression · file format<br/>ⓘ recommendation + space needed"]
    A3["Check sensors<br/>LiDAR 10 Hz · IMU 200 Hz"]
    A4["Storage<br/>free · enough for … min"]
    A5["● Start / ■ stop recording<br/>name · duration · size · MB/s"]
    A6["Shut down"]
  end

  subgraph B["Tab “Stick & scans”"]
    direction TB
    B1["USB stick<br/>status · progress · eject safely"]
    B2["To stick<br/>copy + SHA-256 verification"]
    B3["Recover (reindex)<br/>interrupted recording"]
    B4["Delete<br/>only after a verified copy"]
  end

  subgraph S["🖥️ Scanner (VIM3) – automatic"]
    direction TB
    S1["Container ROS 1 or ROS 2<br/>+ Livox driver"]
    S2["Recorder<br/>closes every recording cleanly"]
    S3["Watchdog<br/>stop at 1.5 GB left<br/>alarm “no data”"]
    S4["Transfer<br/>runs in the background"]
  end

  L["Livox Mid-360"]
  E[("eMMC<br/>recordings")]
  U[("USB stick exFAT<br/>scans/‹name›/")]

  H --> A
  H --> B
  A1 --> S1
  A2 --> S1
  A3 --> S1
  A5 --> S2
  A6 --> S2
  B2 --> S4
  B3 --> E
  B4 --> E
  L -- Ethernet --> S1
  S1 --> S2
  S2 --> E
  S3 -. watches .-> S2
  E --> S4
  S4 --> U
```

**A scan from start to finish:**

```mermaid
flowchart LR
  P1["Switch ON,<br/>then plug in battery"] --> P2["Connect phone<br/>http://10.42.0.1"]
  P2 --> P3{"Sensors<br/>green?"}
  P3 -- no --> P9["Check cable/power"] --> P3
  P3 -- yes --> P4["● Start<br/>max. ~30 min"]
  P4 --> P5["■ Stop"]
  P5 --> P6{"Transfer<br/>to stick?"}
  P6 -- yes --> P7["copy + verify<br/>eject stick"]
  P7 --> P8{"Delete from<br/>the eMMC?"}
  P6 -- no --> P10["stays on the scanner"]
  P8 --> P11["next scan<br/>or shut down"]
  P10 --> P11
```

## 1. Hardware

| Part | Details | Note |
|---|---|---|
| Sensor head | [mid360-sensor-head](https://github.com/Moritz1093/mid360-sensor-head): **Livox Mid-360**, roll cage, M12 breakout board | 10 Hz point cloud (~20,000 points/scan), 200 Hz IMU, Ethernet (100 Mbit/s) |
| Compute box | [vim3-compute-box](https://github.com/Moritz1093/vim3-compute-box): **Khadas VIM3 Pro** (Amlogic A311D, 4 GB RAM, 32 GB eMMC), **Matek UBEC Duo**, RTC battery | Ubuntu 22.04 Server; the eMMC stores the system **and** the recordings |
| Clock | RTC battery on the VIM3 (HYM8563 clock chip) | correct date/time without internet |
| Battery | **Turnigy 3S LiPo, 5000 mAh, 20–30C**, inside the grip | the battery compartment of the grip is sized for this pack (see `hardware/grip.step`); a 12 V power supply works as well |
| Voltage converter | UBEC Duo: 12 V (via on/off switch) → Mid-360, 5 V → VIM3 power input (not USB-C) | see the wiring diagram below |
| Grip | `hardware/grip.step`, 3D printed, holds the battery | see [License and credits](#10-license-and-credits) |
| USB stick | e.g. SanDisk USB 3.2 Gen 1, 32 GB, **exFAT** | for taking scans home; FAT32 does **not** work (files > 4 GB) |
| Phone | any, with a browser | operation via the web page |

**Wiring** (also in the sensor head and compute box repositories):

![Wiring and pinout](images/wiring-and-pinout.svg)

**Why this way?** The microSD slot of the VIM3 only does ~16 MB/s and is more sensitive to power loss. The eMMC
writes ~109 MB/s, plenty for the 3–5 MB/s of the LiDAR. The stick is only used to take the data home.
An SSD does not fit into the case.

## 2. Wiring and power

- Mid-360 directly to the VIM3 via Ethernet (through the breakout board of the sensor head). Fixed addresses:

  | Device | Address |
  |---|---|
  | Mid-360 | 192.168.10.10 |
  | VIM3 (eth0) | 192.168.10.50 |

  This is a separate subnet for the LiDAR only; the addresses are set in `config/MID360_config.json` and by
  `host_setup.sh`.
- The scanner **always opens its own Wi-Fi** (hotspot, 2.4 GHz) for the phone – also outdoors without internet.
  At the same time it can be connected to your normal home Wi-Fi (for updates/ssh). Ethernet is only for the LiDAR.
- ⚠️ **Power-on order:** set the LiDAR switch to **ON first, then plug in the battery** – LiDAR and VIM3 then start
  together. Do **not** switch the LiDAR on while the VIM3 is already running: the inrush current reboots the VIM3.
  The switch is only meant for working on the VIM3 without the LiDAR (e.g. during setup).
- ⚠️ **Never just pull the power** – always shut down via the web page (see 4.7). A running recording can usually
  be recovered after a power loss, but the last seconds are missing.

## 3. Software setup

Only needed the first time or after re-flashing. All steps are collected in `scripts/host_setup.sh`; it checks
35 items and fixes missing ones on request.

**What runs on the VIM3**

| Part | Job |
|---|---|
| Ubuntu 22.04 Server (Khadas 1.7.3) | system, Docker, Wi-Fi |
| Container `scanner-ros1` (ROS 1 Noetic) | Livox driver + `rosbag` |
| Container `scanner-ros2` (ROS 2 Humble) | Livox driver + `ros2 bag` |
| Service `scanner-web` | web page + control (port 80/8080), starts at boot |
| Services `scanner-hotspot`, `scanner-dhcp` | the scanner's own Wi-Fi (hostapd), address 10.42.0.1 |

Only **one** container runs at a time; the web page does the switching.
The containers bring their own Ubuntu (Noetic: 20.04, Humble: 22.04), so the Ubuntu version of the VIM3 does
not matter for ROS. ROS 2 **Jazzy** is only needed on the PC for processing; it reads the Humble bags directly
(see [6.](#6-data-on-the-pc)).

**Steps**
1. Flash the Khadas image *Ubuntu 22.04 Server* to the VIM3, update the Khadas platform to **version 1.7.3**
   (older versions lack the RTC driver). Connect the VIM3 to your home Wi-Fi – the server image has no desktop,
   so use `sudo nmtui` (*Activate a connection*) or `nmcli device wifi connect "<name>" --ask`.
   Then set up ssh access with a key and a short name, so that `ssh vim3` works. On the PC, in `~/.ssh/config`:
   ```
   Host vim3
       HostName <address of the VIM3>   # e.g. from your router, or `ip addr` on the VIM3
       User khadas
   ```
   and copy your key once with `ssh-copy-id vim3` (in Git Bash on Windows as well).
2. Allow sudo without password once by hand (the setup script and the web page need this):
   ```bash
   echo 'khadas ALL=(ALL) NOPASSWD:ALL' | sudo tee /etc/sudoers.d/90-setup && sudo chmod 440 /etc/sudoers.d/90-setup
   ```
3. On the PC in the repo folder (Linux/macOS terminal, or Git Bash on Windows – it only needs `ssh` and `scp`):
   `scripts/deploy.sh` – copies all project files to `~/scanner/`.
   Without the `vim3` name from step 1: `HOST=khadas@<address of the VIM3> scripts/deploy.sh`.
   Then set the **Wi-Fi name and password of the hotspot** on the VIM3 (stored only there, never in the repo):
   ```bash
   mkdir -p ~/scanner/state
   printf 'HOTSPOT_SSID=MID360Scanner\nHOTSPOT_PSK=your-password\n' > ~/scanner/state/hotspot.env
   chmod 600 ~/scanner/state/hotspot.env
   ```
4. On the VIM3, preferably inside `tmux` (building the images takes 30–60 min):
   ```bash
   ~/scanner/scripts/host_setup.sh --apply --build
   ```
   Then log in again and reboot: `sudo systemctl reboot`.
5. Check: `~/scanner/scripts/host_setup.sh` must report **OK** everywhere.

> **Regional settings:** the hotspot uses `country_code=DE` (`hotspot/hostapd.conf.in`) and the setup sets the
> time zone to `Europe/Berlin` (`scripts/host_setup.sh`). Change both to your country before running the setup.

Among other things the script sets items that are easy to forget and otherwise silently lose data:
- **eMMC write cache** (`data=ordered`, `commit=5`): with the factory settings up to 10 min of data could be lost
  on a power loss.
- **`RemoveIPC=no`**: by default Ubuntu deletes shared memory on logout (e.g. of an ssh session) that the ROS 2
  driver needs – no more data would arrive after that.

## 4. Operation on the phone

1. Connect the phone to the scanner's Wi-Fi (name and password as set up in 3.).
2. The phone usually reports **“No internet access”** → choose **“Stay connected”**. If the page still does not load,
   turn off mobile data briefly (some phones otherwise send everything over the mobile network).
3. Open **`http://10.42.0.1`** in the browser – best saved as a bookmark or on the home screen.

In the home Wi-Fi the page is also reachable at `http://<address of the VIM3>`. It needs no internet.

<p align="center">
  <img src="images/app-record.jpg" width="32%" align="top" alt="Record tab">
  <img src="images/app-stick.jpg" width="32%" align="top" alt="Stick &amp; scans tab">
</p>

There are two tabs at the top:
- **Record** – everything for the scan
- **Stick & scans** – transfer, recover, delete. The number on the tab shows how many scans are not yet saved on
  the stick; during a transfer it shows the progress in %.

A green dot at the top right means: connected to the scanner. Red = no connection.

### 4.1 Before starting: check the sensors
The **Scanner** card shows e.g. **“LiDAR 10.0 Hz ✓ / IMU 200.0 Hz ✓”**. Green = data is arriving.
Without a recording the display measures every 20 s by itself; “Check” measures right away.
If a value is red, do **not** record – check cable/power of the LiDAR first (see 7.).

### 4.2 ROS version and settings
- Switching **ROS 1 / ROS 2** takes about 10 s (locked during a recording).
- Choose **format**, **compression** and, for ROS 2, the **file format**. The default is preselected and marked
  as recommended (★). The **ⓘ** shows the reasons and the space needed per setting.
- If your choice differs from the default, the page shows what changes (e.g. “9.5 GB instead of 5.9 GB per 30 min”).

### 4.3 Storage
The **Storage** card shows the free space and **how long it will last**. A scan takes at most about 30 min.
If the space is not enough for 30 min, the page suggests transferring old scans to the stick and deleting them
first. You can still start – the recording then stops automatically before the storage is full
(1.5 GB stay free for the system).

### 4.4 Recording
1. Optionally enter a **name** (e.g. `forest1`). Below it you see what the scan will be called:
   `2026-11-21_1430_ros2_custom_forest1` (date, time, ROS version, format, name).
2. **● Start recording**. A large clock, progress up to 30 min, size and data rate appear.
3. **■ Stop recording** → confirm. The scan is closed cleanly (1–2 s).

If the red message **“Recording has received no data for … s”** appears, the LiDAR no longer delivers data –
stop, find the cause (see 7.), start again.

### 4.5 Transfer to the stick
- After stopping, the page asks **“Transfer to the stick?”**.
- The transfer runs **in the background**: you may close the page, and a new recording is allowed meanwhile.
  A 30-minute scan takes about **6–7 min**.
- Every copy is compared with the original using a **checksum (SHA-256)** – read back from the stick, not from
  the cache. Only then does it count as saved.
- Afterwards the stick is **ejected safely** and can be unplugged.
- **Next scan with the same stick:** you do not have to re-plug it. The scanner looks for an ejected stick again
  by itself when you transfer the next scan; on the **Stick & scans** tab there is also a button
  **“Search for stick again”**.
- Once the copy is verified, the page asks **“Delete it from the eMMC?”**. Nothing is ever deleted automatically.
- All of this is also possible later on the **Stick & scans** tab: “To stick” or “Delete” per scan.
  A scan that is **not** saved on the stick can only be deleted after an extra warning.

### 4.6 Recovering an interrupted recording
If a scan is marked **“⚠ interrupted – recover”** (e.g. after a crash or power loss), tap **“Recover (reindex)”**
on **Stick & scans**. After that it is readable again; only the last seconds are missing (in a crash test:
ROS 1 nothing, ROS 2 0.3 s). An interrupted scan can only be transferred after recovery.

### 4.7 Shutting down
**Shut down scanner** (Record tab, at the bottom) → confirm. A running recording is stopped cleanly first and
the stick is unmounted. The page then counts down – **only disconnect the power when it says “Powered off. You can
disconnect the power now.”** At the next power-on everything starts by itself, with the ROS version used last.

## 5. Recommended settings and storage

| | Recommendation | Reasons |
|---|---|---|
| **ROS 2** | CustomMsg + compression (zstd) + **mcap** | direct input for FAST-LIO2/Point-LIO, can be converted to PointCloud2 without loss, mcap is the default under Jazzy and needs little CPU |
| **ROS 1** | CustomMsg + compression (**lz4**) | smallest ROS 1 format, hardly any CPU load |

**Space needed per 30-minute scan** (measured on the VIM3):

| | ROS 2 sqlite3 | ROS 2 mcap | ROS 1 .bag |
|---|---|---|---|
| PointCloud2 uncompressed | 9.6 GB | 9.5 GB | 9.5 GB |
| PointCloud2 compressed | 4.9 GB | 5.5 GB | 6.0 GB |
| CustomMsg uncompressed | 7.4 GB | 7.4 GB | 7.0 GB |
| CustomMsg compressed | 5.5 GB | **6.5 GB** ★ | **5.9 GB** ★ |

★ = default. About 13–17 GB are free on the eMMC, i.e. room for 2 scans with the default. In the measurements
not a single message was lost; the CPU load is only 6–8 %.

## 6. Data on the PC

**On the stick** every scan is in its own folder:
```
scans/
└── 2026-11-21_1430_ros2_custom_forest1/
    ├── 2026-11-21_1430_ros2_custom_forest1_0.mcap   (ROS 2)  or  ….bag  (ROS 1)
    ├── metadata.yaml                                (ROS 2 only)
    ├── record.log                                   (recorder log)
    └── SHA256SUMS                                   (checksums)
```
- A folder ending in **`.partial`** is an **interrupted** transfer and incomplete – ignore it.
- Verify the data on the PC (Linux/macOS, Git Bash): in the scan folder run `sha256sum -c SHA256SUMS`.
- Every scan is **one** file over its full length (up to ~10 GB) – that is why the stick must be exFAT.

**Processing under ROS 2 Jazzy**
- *Inspecting and converting* works without extra packages: the message definition is stored in the bag
  (`ros2 bag info`, Python package `rosbags`).
- *Playing back* (`ros2 bag play`) and *FAST-LIO* need the message package of **livox_ros_driver2**
  (type `livox_ros_driver2/msg/CustomMsg`).
- **ROS 1 bags** can be converted to ROS 2 on the PC with `rosbags` (`rosbags-convert`).
- Topics: `/livox/lidar` (10 Hz) and `/livox/imu` (200 Hz).

## 7. Troubleshooting

| Problem | Cause / solution |
|---|---|
| Sensors red (0 Hz) | LiDAR without power or cable loose? Check the LiDAR LED. If nothing helps: switch the ROS version once and back (restarts the driver). |
| “Recording has received no data for … s” | as above; stop the recording, fix the cause, start again. |
| Red dot / “No connection to the scanner” | Phone in the scanner's Wi-Fi? Scanner on? Wait about 1 min after power-on. Confirm the “no internet” message with “stay connected”, turn off mobile data if needed. |
| Phone does not connect to the scanner Wi-Fi | Check the password; “forget network” on the phone and connect again. On the VIM3: `~/scanner/scripts/host_setup.sh` must report OK for the hotspot. |
| Stick does not appear | Tap “Search for stick again” on Stick & scans, or re-plug it. If it shows “File system vfat”: format it as **exFAT** on a PC. |
| “Stick too full” | Copy the scans from the stick to the PC and delete them there, or use another stick. |
| “Checksum mismatch” | The copy is corrupt (stick defective or pulled too early). The scan stays on the scanner – transfer it again with another stick. |
| Scan “⚠ interrupted” | “Recover (reindex)” on Stick & scans (see 4.6). |
| Page looks outdated / behaves oddly | Reload the page. |
| VIM3 reboots when the LiDAR is switched on | Expected: switch ON first, then plug in the battery (see 2.). |

**Logs** on the VIM3: `~/logs/scanner-web.log` (web page/control), plus `record.log` in every scan folder.

## 8. Maintenance and updates

- **Deploy a new version** (on the PC, in the repo folder): `scripts/deploy.sh --restart`
- **Check the setup** (on the VIM3): `~/scanner/scripts/host_setup.sh` → everything OK?
  Especially after Khadas updates: an update can overwrite `/boot/uEnv.txt` (then the write-cache protection is
  missing); `host_setup.sh --apply` sets it again.
- **Rebuild the Docker images** (only after changes in `ros1/` or `ros2/`): `host_setup.sh --apply --build` or
  `docker build -t scanner-ros2:humble ~/scanner/ros2/` – driver and SDK are pinned to fixed commits.
- **Full backup (optional):** needs a microSD card, an HDMI screen and a USB keyboard. When the scanner is in a good state – and **always before risky tests** such as deliberately
  pulling the power – back up the whole eMMC as an image. The tool is Khadas **OOWOW** (successor of Krescue):
  1. Write `vim3-oowow-latest-sd.img.gz` from dl.khadas.com (section *oowow/system*) to a microSD with balenaEtcher.
  2. Connect microSD, HDMI screen and USB keyboard to the VIM3 and start OOWOW (if needed *Keys Mode*: hold POWER,
     press RESET briefly, release POWER after 2–3 s).
  3. Menu *Dump image from eMMC* → target USB disk or the OOWOW SD → start (about 30 min, image `.img.zst`).
  4. Copy the image to the PC and keep a second copy.

  Restore: OOWOW menu *Write image to eMMC* (overwrites the eMMC completely).
- **Rescue** if the VIM3 no longer boots: restore the full backup; or boot from the OOWOW microSD, mount the eMMC
  and copy back the backups `*.bak-<date>` of `/boot/uEnv.txt` or `/etc/fstab`; or re-flash and go through section 3.

## 9. Repository layout

| Path | What |
|---|---|
| `web/` | FastAPI backend (`app/`), phone UI (`static/`), systemd service, tests (`cd web && python3 -m unittest discover -s tests -v`) |
| `config/` | Livox config, launch files for ROS 1/2, sensor rate check (mounted into the containers) |
| `ros1/`, `ros2/` | Dockerfiles (Livox-SDK2 + livox_ros_driver2, pinned commits) |
| `hotspot/` | hostapd template, DHCP and hotspot services, udev rule |
| `scripts/` | `host_setup.sh` (setup/check), `deploy.sh`, container scripts, bag and crash tests |
| `hardware/grip.step` | grip with battery compartment (STEP, opens in common CAD programs) |

## 10. License and credits

- **Software** (everything except `hardware/`): [MIT](LICENSE).
- **CAD and documentation** (`hardware/` and this guide): [CC BY 4.0](hardware/LICENSE).
  You may build, modify and sell it; please credit **Moritz1093** and link to this repository.
- **Grip:** the grip body is derived from a model found on GrabCAD (product name in the file: “RAR Ergo Grip for AK”)
  and was heavily modified (battery compartment, mounting). The original author could not be identified.
  If you are the author, please contact me via a GitHub issue and I will add proper credit or remove the part.
- Sensor head and compute box, including their third-party models (Livox, Khadas, Matek UBEC, Electr0lyte case),
  are credited in their own repositories.
- Built on [Livox-SDK2](https://github.com/Livox-SDK/Livox-SDK2) and
  [livox_ros_driver2](https://github.com/Livox-SDK/livox_ros_driver2) (fetched at build time, not included here).
