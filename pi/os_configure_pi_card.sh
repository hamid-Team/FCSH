#!/usr/bin/env python3
"""os_configure_pi_card.sh -- configure the Pi Zero 2W SD card from the laptop.

The card is inserted in the laptop, so its boot (FAT) and root (ext4) partitions
are plain directories. This script runs INSIDE the card's root filesystem as
root, via systemd-nspawn with the host's Python. It makes the changes that do
not need the card to be reflashed:

  * removes the A7670/MQTT lte-telemetry.service (and its start_lte.sh fault),
    because this project's working link is mavlink-routerd, not MQTT;
  * installs /etc/mavlink-router/install.conf from /boot/firmware/mavlink-router.conf
    (the ground IP is what the laptop wrote in that file);
  * installs /usr/local/sbin/install-mavlink-router.sh and the one-shot
    pi-mavlink-router-install.service, enabled for first boot;
  * fixes config.txt so the CSI camera is detected on a Zero 2W;
  * fixes cmdline.txt: console must not be on the UART the Pixhawk uses;
  * ships verify_serial2_pi.py next to the existing pymavlink venv.

It does not touch the pymavlink venv, the SSH keys or the Wi-Fi config.
Every change is printed as ADD / REPLACE / REMOVE so the transcript is a record.
"""
import os
import shutil
import sys

# These default to the card-mounted-over-/model. Tests override them with
# --boot/--root to point at a copy of the card's files on the host.
BOOT = os.environ.get("CARD_BOOT", "/boot/firmware")
FEDORA_FW = os.environ.get("CARD_FEDORA_FW", "/boot")
ROOT = os.environ.get("CARD_ROOT", "/")
BACKUP_SUFFIX = ".bak-2026-12-18"

# One-shot, first-boot installer. Runs as root on the Pi after the rootfs is
# writable. mavlink-routerd is built from source in Debian natively so the
# systemd unit it installs is the Debian one, not a Fedora one.
def read_repo_installer():
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.path.join(here, "install-mavlink-router.sh")) as f:
        return f.read()



INSTALL_UNIT = """[Unit]
Description=First-boot install of mavlink-routerd and the companion service
After=network-online.target local-fs.target
Wants=network-online.target
ConditionPathExists=/boot/firmware/pi-mavlink-router-install.sh

[Service]
Type=oneshot
ExecStart=/bin/sh /boot/firmware/pi-mavlink-router-install.sh
RemainAfterExit=yes
TimeoutStartSec=1800

[Install]
WantedBy=multi-user.target
"""


def say(tag, path):
    print(f"{tag:8s} {path}")


def backup(path):
    if os.path.exists(path) and not os.path.exists(path + BACKUP_SUFFIX):
        shutil.copy2(path, path + BACKUP_SUFFIX)
        say("BACKUP", path + BACKUP_SUFFIX)


def write(path, text):
    """Write text to path, backing it up first. If path is a symlink, write
    through to its target so the symlink itself is replaced."""
    backup(path)
    target = os.path.realpath(path) if os.path.islink(path) else path
    with open(target, "w") as f:
        f.write(text)
    say("WRITE", path + (f" (-> {target})" if target != path else ""))


def main():
    if BOOT == "/boot/firmware" and os.getuid() != 0:
        sys.exit("run as root (inside the card's rootfs container), "
                 "or set CARD_BOOT/CARD_ROOT for a copy of the card")

    boot = BOOT if os.path.isdir(BOOT) else FEDORA_FW
    cfg_src = os.path.join(boot, "mavlink-router.conf")
    if not os.path.exists(cfg_src):
        sys.exit(f"missing {cfg_src}: write it on the laptop first "
                 "(nothing changed)")
    # Read everything we need up front, so a missing input exits before the
    # first change. (An earlier version deleted one service and then failed
    # because this file was absent: half-applied, which is worse than
    # not started.)
    installer = read_repo_installer()
    verifier = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "code", "verify_serial2_pi.py")
    for path in (verifier,):
        if not os.path.exists(path):
            sys.exit(f"missing {path} (nothing changed)")
    print(f"== card root at {ROOT}, boot at {boot} ==")

    # 1. Remove the A7670/MQTT path (this project uses mavlink-routerd).
    for p in (ROOT + "/etc/systemd/system/multi-user.target.wants/lte-telemetry.service",
              ROOT + "/etc/systemd/system/lte-telemetry.service"):
        if os.path.lexists(p):
            os.remove(p)
            say("REMOVE", p)
    start_lte = ROOT + "/home/pi/companion/start_lte.sh"
    if os.path.exists(start_lte):
        backup(start_lte)
        os.remove(start_lte)
        say("REMOVE", start_lte)

    # 2. Install the ground-side config and the one-shot installer.
    with open(cfg_src) as f:
        cfg = f.read()
    if "Address = 10.173.249.142" not in cfg:
        print("note: the boot file's ground address is not the bench one, "
              "check it")
    os.makedirs(ROOT + "/etc/mavlink-router", exist_ok=True)
    write(ROOT + "/etc/mavlink-router/install.conf", cfg)

    os.makedirs(ROOT + "/usr/local/sbin", exist_ok=True)
    inst = ROOT + "/usr/local/sbin/install-mavlink-router.sh"
    backup(inst)
    with open(inst, "w") as f:
        f.write(installer)
    os.chmod(inst, 0o755)
    say("WRITE", inst)
    # Also place a copy on the boot partition, where the unit's ExecStart looks
    # for it. Both are removed by the installer after a successful run.
    with open(os.path.join(boot, "pi-mavlink-router-install.sh"), "w") as f:
        f.write(installer)
    os.chmod(os.path.join(boot, "pi-mavlink-router-install.sh"), 0o755)
    say("WRITE", os.path.join(boot, "pi-mavlink-router-install.sh"))
    unit = ROOT + "/etc/systemd/system/pi-mavlink-router-install.service"
    write(unit, INSTALL_UNIT)
    wants = ROOT + "/etc/systemd/system/multi-user.target.wants"
    os.makedirs(wants, exist_ok=True)
    link = os.path.join(wants, "pi-mavlink-router-install.service")
    if os.path.lexists(link):
        os.remove(link)
    os.symlink("/etc/systemd/system/pi-mavlink-router-install.service", link)
    say("ENABLE", link)

    # 3. config.txt: let the CSI camera be detected on a Zero 2W. imx219 is a
    #    Zero 2W-supported sensor, but auto-detect is forced off on this card;
    #    with both off the camera is not probed. Enable detection and drop the
    #    hard-coded imx219 so the board's own probe decides.
    cfg_path = os.path.join(boot, "config.txt")
    backup(cfg_path)
    lines = open(cfg_path).read().splitlines()
    out = []
    for ln in lines:
        if ln.strip() == "camera_auto_detect=0":
            out.append("camera_auto_detect=1")
            say("REPLACE", cfg_path + " camera_auto_detect=0 -> 1")
            continue
        if ln.strip().startswith("dtoverlay=imx219"):
            say("REMOVE", cfg_path + " dtoverlay=imx219 (auto-detect will probe it)")
            continue
        out.append(ln)
    if not any(x.strip() == "camera_auto_detect=1" for x in out):
        out.append("camera_auto_detect=1")
        say("ADD", cfg_path + " camera_auto_detect=1")
    open(cfg_path, "w").write("\n".join(out) + "\n")

    # 4. cmdline.txt: console=tty1 is on the HDMI console, which is fine and
    #    does not touch the PL011. Leave the serial console off. We only warn
    #    if it is on, because that would fight with mavlink-routerd.
    cmd_path = os.path.join(boot, "cmdline.txt")
    cmd = open(cmd_path).read().strip()
    if "console=serial0" in cmd or "console=ttyAMA0" in cmd:
        backup(cmd_path)
        cmd2 = " ".join(p for p in cmd.split() if not p.startswith("console=serial"))
        open(cmd_path, "w").write(cmd2 + "\n")
        say("REPLACE", cmd_path + " removed serial console")
    else:
        print("ok      cmdline.txt has no serial console (good)")

    # 5. Free the PL011: hciuart and bluetooth would take the UART the
    #    Pixhawk uses. disable-bt in config.txt does this at the DT level; this
    #    also removes the units in the rootfs so they cannot race the overlay.
    for p in (ROOT + "/etc/systemd/system/dev-serial1.device.wants/hciuart.service",
              ROOT + "/etc/systemd/system/bluetooth.target.wants/bluetooth.service"):
        if os.path.lexists(p):
            os.remove(p)
            say("REMOVE", p + " (unit still on disk, only unlinked)")

    # 6. Verifier next to the venv, so the pymavlink in that venv is used.
    # Existence was checked before the first change.
    dst = ROOT + "/home/pi/verify_serial2_pi.py"
    backup(dst)
    shutil.copy2(verifier, dst)
    say("WRITE", dst)

    print("== done ==")


if __name__ == "__main__":
    main()
