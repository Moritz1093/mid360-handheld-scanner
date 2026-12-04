#!/bin/bash
# Host setup of the scanner (Khadas VIM3, Ubuntu 22.04 Server, Khadas 1.7.3) – checks everything, applies it on request.
#   ./host_setup.sh                    check only, changes nothing
#   ./host_setup.sh --apply            apply what is missing (sudo); changed system files are backed up as *.bak-<date> first
#   ./host_setup.sh --apply --build    also build missing Docker images (takes long → run inside tmux)
# Runs as khadas on the VIM3. Requirement: the repo files are in ~/scanner (from the PC: scripts/deploy.sh).
# After re-flashing: first update the Khadas platform to 1.7.3 (RTC driver), then run this script.
# Every item here is explained in the README; please add any new manual host step here as well.
set -u
APPLY=0; BUILD=0
for a in "$@"; do
  case "$a" in
    --apply) APPLY=1 ;;
    --build) BUILD=1 ;;
    -h|--help) sed -n '2,8p' "$0"; exit 0 ;;
    *) echo "Unknown argument: $a"; exit 2 ;;
  esac
done
[ "$(id -un)" = khadas ] || { echo "Please run as khadas (not as root)."; exit 2; }

BASE=$HOME/scanner
STAMP=$(date +%Y%m%d-%H%M%S)
OKS=0; MISSING=0; FIXED=0; FAILED=0; REBOOT=0; RELOGIN=0

c_ok=$'\e[32m'; c_bad=$'\e[31m'; c_fix=$'\e[33m'; c_off=$'\e[0m'
section() { printf '\n== %s\n' "$1"; }
note()    { printf '   %s\n' "$1"; }

# item "description" test_function fix_function
#   test_function: return 0 = ok. fix_function: applies the item (only with --apply).
item() {
  local desc=$1 test=$2 fix=${3:-}
  if $test >/dev/null 2>&1; then printf '  %sOK%s       %s\n' "$c_ok" "$c_off" "$desc"; OKS=$((OKS+1)); return; fi
  if [ $APPLY = 1 ] && [ -n "$fix" ]; then
    if $fix && $test >/dev/null 2>&1; then
      printf '  %sFIXED%s    %s\n' "$c_fix" "$c_off" "$desc"; FIXED=$((FIXED+1))
    else
      printf '  %sERROR%s    %s (could not be applied)\n' "$c_bad" "$c_off" "$desc"; FAILED=$((FAILED+1))
    fi
  else
    printf '  %sMISSING%s  %s\n' "$c_bad" "$c_off" "$desc"; MISSING=$((MISSING+1))
  fi
}
backup() { [ -e "$1" ] && sudo cp -a "$1" "$1.bak-$STAMP" && note "Backup: $1.bak-$STAMP"; }
S() { if [ $APPLY = 1 ]; then sudo "$@"; else sudo -n "$@"; fi; }   # check without password prompt

# ---------------------------------------------------------------- platform (hints only)
section "Platform"
t_arch()   { [ "$(uname -m)" = aarch64 ]; }
t_khadas() { v=$(sed -n 's/^VERSION=//p' /etc/fenix-release 2>/dev/null); [ -n "$v" ] && dpkg --compare-versions "$v" ge 1.7.3; }
t_rtc()    { grep -q hym8563 /sys/class/rtc/rtc0/name; }
item "Architecture aarch64" t_arch
item "Khadas platform ≥ 1.7.3 ($(sed -n 's/^VERSION=//p' /etc/fenix-release 2>/dev/null))" t_khadas
item "Battery RTC HYM8563 as rtc0 (otherwise the time is 1970 without network → update the platform)" t_rtc

# ---------------------------------------------------------------- time
section "Time"
t_tz()  { [ "$(timedatectl show -p Timezone --value)" = Europe/Berlin ]; }
f_tz()  { sudo timedatectl set-timezone Europe/Berlin; }
t_ntp() { [ "$(timedatectl show -p NTP --value)" = yes ]; }
f_ntp() { sudo timedatectl set-ntp true; }
item "Time zone Europe/Berlin" t_tz f_tz
item "NTP active" t_ntp f_ntp

# ---------------------------------------------------------------- sudo
section "sudo"
t_sudo() { sudo -n true; }
f_sudo() {
  echo 'khadas ALL=(ALL) NOPASSWD:ALL' | sudo tee /tmp/90-setup >/dev/null &&
  sudo visudo -cf /tmp/90-setup && sudo install -m 0440 /tmp/90-setup /etc/sudoers.d/90-setup; }
item "sudo without password for khadas (/etc/sudoers.d/90-setup; backend: mount, poweroff, USB rescan)" t_sudo f_sudo

# ---------------------------------------------------------------- packages
section "Packages"
PKGS="tmux python3-venv sysstat curl hostapd dnsmasq-base"
t_pkgs() { for p in $PKGS; do dpkg -s "$p" 2>/dev/null | grep -q '^Status: install ok installed' || return 1; done; }
f_pkgs() { sudo apt-get update -qq && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq $PKGS; }
t_docker() { dpkg -s docker-ce docker-compose-plugin >/dev/null 2>&1; }
f_docker() {   # official Docker repository
  sudo install -m 0755 -d /etc/apt/keyrings &&
  sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc &&
  sudo chmod a+r /etc/apt/keyrings/docker.asc &&
  echo "deb [arch=arm64 signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu jammy stable" |
    sudo tee /etc/apt/sources.list.d/docker.list >/dev/null &&
  sudo apt-get update -qq &&
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq docker-ce docker-ce-cli containerd.io \
    docker-buildx-plugin docker-compose-plugin; }
t_dgroup() { id -nG khadas | tr ' ' '\n' | grep -qx docker; }
f_dgroup() { sudo usermod -aG docker khadas && RELOGIN=1; }
item "Packages: $PKGS" t_pkgs f_pkgs
item "Docker + Compose plugin (official repository)" t_docker f_docker
item "khadas in group docker" t_dgroup f_dgroup

# ---------------------------------------------------------------- network to the LiDAR
section "Network (LiDAR on eth0)"
nmget() { nmcli -g "$1" con show lidar 2>/dev/null; }
t_nm() {
  [ "$(nmget connection.interface-name)" = eth0 ] && [ "$(nmget ipv4.method)" = manual ] &&
  [ "$(nmget ipv4.addresses)" = 192.168.10.50/24 ] && [ -z "$(nmget ipv4.gateway)" ] &&
  [ "$(nmget ipv4.never-default)" = yes ] && [ "$(nmget ipv4.ignore-auto-dns)" = yes ] &&
  [ "$(nmget ipv6.method)" = disabled ] && [ "$(nmget connection.autoconnect)" = yes ]; }
f_nm() {
  nmcli -t -f NAME con show | grep -qx lidar || sudo nmcli con add type ethernet ifname eth0 con-name lidar >/dev/null
  sudo nmcli con mod lidar connection.interface-name eth0 connection.autoconnect yes \
    ipv4.method manual ipv4.addresses 192.168.10.50/24 ipv4.gateway "" ipv4.never-default yes \
    ipv4.ignore-auto-dns yes ipv4.dns "" ipv6.method disabled && sudo nmcli con up lidar >/dev/null; }
t_ping() { ping -c 2 -W 1 192.168.10.10; }
item "NetworkManager profile lidar: eth0 192.168.10.50/24, no gateway, never-default, no DNS, IPv6 off" t_nm f_nm
item "Mid-360 answers (192.168.10.10; hint only, the LiDAR must be on)" t_ping
# Wi-Fi power saving on wlan0 (home Wi-Fi): with the Broadcom driver the VIM3 then stops answering ARP/ssh
# after a while, although the router still lists it. Global NetworkManager setting (no SSID in the repo).
# The Broadcom dhd driver (BCM4359) switches power saving back on by itself about 25 s later, so the
# NetworkManager setting alone is not enough: PM=0 in the driver configuration keeps it off (active after
# a reboot). That file belongs to the Khadas board package; an update may reset it → this check reports it.
WIFI_PS=/etc/NetworkManager/conf.d/90-scanner-wifi-powersave.conf
DHD_CONF=/lib/firmware/brcm/config_bcm4359c0_ag.txt
t_wifi_ps() { grep -qx 'wifi.powersave = 2' "$WIFI_PS" 2>/dev/null &&
              { [ ! -f "$DHD_CONF" ] || grep -qx 'PM=0' "$DHD_CONF"; }; }
f_wifi_ps() { printf '[connection]\nwifi.powersave = 2\n' | sudo tee "$WIFI_PS" >/dev/null &&
              sudo systemctl reload NetworkManager &&
              { [ ! -f "$DHD_CONF" ] || grep -qx 'PM=0' "$DHD_CONF" ||
                { sudo cp -p "$DHD_CONF" "$DHD_CONF.bak-$(date +%Y%m%d-%H%M%S)" &&
                  echo 'PM=0' | sudo tee -a "$DHD_CONF" >/dev/null && REBOOT=1; }; } &&
              sudo iw dev wlan0 set power_save off; }
item "Wi-Fi power saving off on wlan0 (NetworkManager + dhd driver PM=0; otherwise the VIM3 drops out of the home Wi-Fi)" t_wifi_ps f_wifi_ps
t_wifi_ps_now() { ! iw dev wlan0 info >/dev/null 2>&1 || iw dev wlan0 get power_save | grep -q off; }
item "Wi-Fi power saving currently off (otherwise a reboot is needed after PM=0)" t_wifi_ps_now

# ---------------------------------------------------------------- eMMC write cache
section "eMMC (write cache, power loss)"
t_uenv()  { grep -q '^boot_user_args=.*rootflags=data=ordered' /boot/uEnv.txt; }
f_uenv()  {
  backup /boot/uEnv.txt
  if grep -q '^boot_user_args=$' /boot/uEnv.txt; then
    sudo sed -i 's/^boot_user_args=$/boot_user_args=rootflags=data=ordered/' /boot/uEnv.txt
  else  # other arguments already present → append
    sudo sed -i 's/^boot_user_args=\(.*\)$/boot_user_args=\1 rootflags=data=ordered/' /boot/uEnv.txt
  fi && REBOOT=1; }
t_fstab() { awk '$2=="/" && $4 ~ /(^|,)commit=5(,|$)/ && $4 !~ /data=/' /etc/fstab | grep -q .; }
f_fstab() {
  backup /etc/fstab
  sudo sed -i -E '/^[^#][^[:space:]]*[[:space:]]+\/[[:space:]]/ s/commit=[0-9]+/commit=5/' /etc/fstab &&
  sudo findmnt --verify --tab-file /etc/fstab >/dev/null && REBOOT=1; }
t_mount() { findmnt -no OPTIONS / | grep -q 'data=ordered'; }
item "/boot/uEnv.txt: boot_user_args with rootflags=data=ordered (otherwise U-Boot sets data=writeback)" t_uenv f_uenv
item "/etc/fstab: / with commit=5, without data=" t_fstab f_fstab
item "currently mounted with data=ordered (otherwise a reboot is needed)" t_mount

# ---------------------------------------------------------------- logind
section "logind"
LOGIND=/etc/systemd/logind.conf.d/10-scanner.conf
t_ipc() { systemd-analyze cat-config systemd/logind.conf 2>/dev/null | grep -qx 'RemoveIPC=no'; }
f_ipc() {
  sudo mkdir -p /etc/systemd/logind.conf.d &&
  printf '%s\n' '# Scanner: do not delete the Fast DDS shared memory of the driver (runs as khadas)' \
    '# when the last khadas session ends (e.g. ssh). See README.' '[Login]' 'RemoveIPC=no' |
    sudo tee "$LOGIND" >/dev/null && REBOOT=1; }
item "RemoveIPC=no (otherwise ROS 2 receives no more data after every ssh logout)" t_ipc f_ipc

# ---------------------------------------------------------------- folders + project files
section "Folders and project files"
t_dirs()  { [ -d "$HOME/logs" ] && [ -d "$BASE/bags" ] && [ -d "$BASE/state" ] && [ -d /mnt/stick ]; }
f_dirs()  { mkdir -p "$HOME/logs" "$BASE/bags" "$BASE/state" && sudo mkdir -p /mnt/stick; }
t_files() { for f in ros1/Dockerfile ros2/Dockerfile config/MID360_config.json config/livox_mid360.launch \
              config/livox_mid360_launch.py config/sensor_rate_ros1.py config/sensor_rate_ros2.py \
              scripts/container_common.sh scripts/ros1_container.sh scripts/ros2_container.sh \
              web/requirements.txt web/scanner-web.service web/stop_hook.sh web/app/main.py web/static/index.html \
              hotspot/hostapd.conf.in hotspot/scanner-hotspot.service hotspot/scanner-dhcp.service; do
              [ -f "$BASE/$f" ] || return 1; done; }
t_exec()  { [ -x "$BASE/scripts/ros1_container.sh" ] && [ -x "$BASE/scripts/ros2_container.sh" ] && [ -x "$BASE/web/stop_hook.sh" ]; }
f_exec()  { chmod +x "$BASE"/scripts/*.sh "$BASE/web/stop_hook.sh"; }
t_owner() { [ -z "$(find "$BASE/bags" "$BASE/state" ! -user khadas -print -quit 2>/dev/null)" ]; }
f_owner() { sudo chown -R khadas:khadas "$BASE/bags" "$BASE/state"; }
item "Folders ~/logs, ~/scanner/bags, ~/scanner/state, /mnt/stick" t_dirs f_dirs
item "Project files in ~/scanner (otherwise from the PC: scripts/deploy.sh)" t_files
item "Scripts executable" t_exec f_exec
item "Bags/state owned by khadas" t_owner f_owner

# ---------------------------------------------------------------- Docker images
section "Docker images"
t_img1() { docker image inspect scanner-ros1:noetic; }
t_img2() { docker image inspect scanner-ros2:humble; }
f_img1() { [ $BUILD = 1 ] && docker build -t scanner-ros1:noetic "$BASE/ros1/" > "$HOME/logs/build-ros1.log" 2>&1; }
f_img2() { [ $BUILD = 1 ] && docker build -t scanner-ros2:humble "$BASE/ros2/" > "$HOME/logs/build-ros2.log" 2>&1; }
item "Image scanner-ros1:noetic (build with --build, log ~/logs/build-ros1.log)" t_img1 f_img1
item "Image scanner-ros2:humble (build with --build, log ~/logs/build-ros2.log)" t_img2 f_img2

# ---------------------------------------------------------------- web interface
section "Web interface"
VENV=$BASE/web/.venv
t_venv() {
  [ -x "$VENV/bin/python" ] || return 1
  local have; have=$("$VENV/bin/pip" freeze 2>/dev/null)
  grep -vE '^\s*(#|$)' "$BASE/web/requirements.txt" | while read -r req; do
    echo "$have" | grep -qix "$req" || exit 1; done; }
f_venv() { python3 -m venv "$VENV" && "$VENV/bin/pip" install -q --upgrade pip &&
           "$VENV/bin/pip" install -q -r "$BASE/web/requirements.txt"; }
UNIT=/etc/systemd/system/scanner-web.service
t_unit()   { cmp -s "$BASE/web/scanner-web.service" "$UNIT"; }
f_unit()   { backup "$UNIT"; sudo cp "$BASE/web/scanner-web.service" "$UNIT" && sudo systemctl daemon-reload; }
t_enable() { systemctl is-enabled -q scanner-web; }
f_enable() { sudo systemctl enable scanner-web; }
t_active() { systemctl is-active -q scanner-web && curl -sf -m 5 localhost:8080/api/status; }
f_active() { sudo systemctl restart scanner-web && sleep 8; }
item "venv ~/scanner/web/.venv with the versions from requirements.txt" t_venv f_venv
item "systemd unit /etc/systemd/system/scanner-web.service = repo version" t_unit f_unit
item "Service scanner-web enabled (starts at boot)" t_enable f_enable
item "Service running and answering on :8080" t_active f_active

# ---------------------------------------------------------------- hotspot
section "Hotspot (wlan1, in parallel to the home Wi-Fi on wlan0)"
HS_ENV=$BASE/state/hotspot.env           # HOTSPOT_SSID=… / HOTSPOT_PSK=… (only on the VIM3, never in Git)
HS_CONF=/etc/hostapd/scanner-hotspot.conf
HS_DIR=$BASE/hotspot
hs_render() {   # fill the template with SSID/password (safe for special characters, hence Python instead of sed)
  ( set -a; . "$HS_ENV"; set +a
    python3 -c 'import os,sys; t=open(sys.argv[1]).read(); sys.stdout.write(t.replace("@SSID@", os.environ["HOTSPOT_SSID"]).replace("@PSK@", os.environ["HOTSPOT_PSK"]))' \
      "$HS_DIR/hostapd.conf.in" ); }
t_hs_env()   { [ -f "$HS_ENV" ] && ( . "$HS_ENV"; [ -n "${HOTSPOT_SSID:-}" ] && [ ${#HOTSPOT_PSK} -ge 8 ] && [ ${#HOTSPOT_PSK} -le 63 ] ); }
t_hs_conf()  { t_hs_env && cmp -s <(hs_render) <(S cat "$HS_CONF" 2>/dev/null); }
f_hs_conf()  { t_hs_env && hs_render > /tmp/scanner-hotspot.conf && sudo install -m 600 -o root -g root /tmp/scanner-hotspot.conf "$HS_CONF"; rm -f /tmp/scanner-hotspot.conf; }
UDEV=/etc/udev/rules.d/90-scanner-wlan1-unmanaged.rules
t_hs_udev()  { cmp -s "$HS_DIR/90-scanner-wlan1-unmanaged.rules" "$UDEV"; }
f_hs_udev()  { sudo cp "$HS_DIR/90-scanner-wlan1-unmanaged.rules" "$UDEV" && sudo udevadm control --reload && sudo nmcli dev set wlan1 managed no; }
t_hs_nm()    { ! nmcli -t -f NAME con show | grep -qx hotspot; }
f_hs_nm()    { sudo nmcli con delete hotspot >/dev/null; }   # old NetworkManager hotspot attempt (WPA2 fails with bcmdhd)
t_hs_units() { cmp -s "$HS_DIR/scanner-hotspot.service" /etc/systemd/system/scanner-hotspot.service &&
               cmp -s "$HS_DIR/scanner-dhcp.service" /etc/systemd/system/scanner-dhcp.service; }
f_hs_units() { sudo cp "$HS_DIR/scanner-hotspot.service" "$HS_DIR/scanner-dhcp.service" /etc/systemd/system/ &&
               sudo systemctl daemon-reload; }
t_hs_en()    { systemctl is-enabled -q scanner-hotspot && systemctl is-enabled -q scanner-dhcp; }
f_hs_en()    { sudo systemctl enable scanner-hotspot scanner-dhcp; }
t_hs_up()    { systemctl is-active -q scanner-hotspot && systemctl is-active -q scanner-dhcp &&
               iw dev wlan1 info | grep -q 'type AP' && ip -br addr show wlan1 | grep -q 10.42.0.1/24; }
f_hs_up()    { sudo systemctl stop test-hostapd test-dhcp 2>/dev/null; sudo systemctl restart scanner-hotspot scanner-dhcp && sleep 8; }
t_hs_port()  { S iptables -t nat -C PREROUTING -p tcp --dport 80 -j REDIRECT --to-ports 8080; }
item "Credentials $HS_ENV (SSID, password 8–63 characters) – create manually, chmod 600" t_hs_env
item "hostapd configuration $HS_CONF = template + credentials" t_hs_conf f_hs_conf
item "udev rule: NetworkManager leaves wlan1 alone" t_hs_udev f_hs_udev
item "no NetworkManager profile \"hotspot\" (WPA2 fails there with the Broadcom driver)" t_hs_nm f_hs_nm
item "Services scanner-hotspot + scanner-dhcp = repo version" t_hs_units f_hs_units
item "Services enabled (start at boot)" t_hs_en f_hs_en
item "Hotspot running: wlan1 in AP mode, 10.42.0.1/24" t_hs_up f_hs_up
item "Port 80 → 8080 (set by scanner-web on start; page at http://10.42.0.1)" t_hs_port

# ---------------------------------------------------------------- result
printf '\n== Result: %d ok' "$OKS"
[ $FIXED -gt 0 ] && printf ', %s%d fixed%s' "$c_fix" "$FIXED" "$c_off"
[ $MISSING -gt 0 ] && printf ', %s%d missing%s' "$c_bad" "$MISSING" "$c_off"
[ $FAILED -gt 0 ] && printf ', %s%d failed%s' "$c_bad" "$FAILED" "$c_off"
printf '\n'
[ $MISSING -gt 0 ] && echo "   → apply with --apply (images additionally with --build)."
[ $RELOGIN = 1 ] && echo "   → group docker only takes effect after logging in again (reconnect ssh)."
[ $REBOOT = 1 ] && echo "   → reboot needed (uEnv/fstab/logind/Wi-Fi driver): sudo systemctl reboot"
[ $MISSING -eq 0 ] && [ $FAILED -eq 0 ]
