# GUIDED-mode takeoff, hover, land via MAVLink on the Pi Zero 2W.
# Runs over TELEM 2 (SERIAL2) at 921600 baud.
#
# The connection is opened inside main(), not at import: importing this module
# must not touch hardware, so that the command sequence can be unit-tested with
# a fake link.

import time

try:
    from pymavlink import mavutil
except ImportError:  # pragma: no cover - only without pymavlink
    # Importing this module must not fail on a machine without pymavlink:
    # the command sequence is testable with a fake link, and main() is the
    # only caller that actually needs the real one.
    mavutil = None

DEVICE = "/dev/serial0"
BAUD = 921600
TAKEOFF_ALT_M = 5.0


def connect(device=DEVICE, baud=BAUD):
    """Open the MAVLink link and wait for a heartbeat. Hardware, not tested."""
    master = mavutil.mavlink_connection(device, baud=baud)
    master.wait_heartbeat()
    return master


def set_guided(master):
    mode_id = master.mode_mapping()["GUIDED"]
    master.mav.set_mode_send(
        master.target_system,
        mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
        mode_id,
    )


def arm(master):
    master.mav.command_long_send(
        master.target_system, master.target_component,
        mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM, 0,
        1, 0, 0, 0, 0, 0, 0,
    )


def takeoff(master, alt_m=TAKEOFF_ALT_M):
    master.mav.command_long_send(
        master.target_system, master.target_component,
        mavutil.mavlink.MAV_CMD_NAV_TAKEOFF, 0,
        0, 0, 0, 0, 0, 0, alt_m,
    )


def land(master):
    master.mav.command_long_send(
        master.target_system, master.target_component,
        mavutil.mavlink.MAV_CMD_NAV_LAND, 0,
        0, 0, 0, 0, 0, 0, 0,
    )


def main():
    if mavutil is None:
        raise SystemExit("pymavlink missing:  pip3 install pymavlink")
    master = connect()
    set_guided(master)
    time.sleep(1)
    arm(master)
    master.motors_armed_wait()
    takeoff(master)
    time.sleep(10)
    land(master)


if __name__ == "__main__":
    main()
