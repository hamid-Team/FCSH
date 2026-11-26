# GUIDED-mode takeoff, hover, land via MAVLink on the Pi Zero 2W.
# Runs over TELEM 2 (SERIAL2) at 921600 baud.

from pymavlink import mavutil
import time

master = mavutil.mavlink_connection("/dev/serial0", baud=921600)
master.wait_heartbeat()

# Set GUIDED mode
mode_id = master.mode_mapping()["GUIDED"]
master.mav.set_mode_send(
    master.target_system, mavutil.mavlink.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, mode_id
)
time.sleep(1)

# Arm
master.mav.command_long_send(
    master.target_system,
    master.target_component,
    mavutil.mavlink.MAV_CMD_COMPONENT_ARM_DISARM,
    0,
    1,
    0,
    0,
    0,
    0,
    0,
    0,
)
master.motors_armed_wait()

# Takeoff to 5 metres
master.mav.command_long_send(
    master.target_system,
    master.target_component,
    mavutil.mavlink.MAV_CMD_NAV_TAKEOFF,
    0,
    0,
    0,
    0,
    0,
    0,
    0,
    5.0,
)
time.sleep(10)

# Land
master.mav.command_long_send(
    master.target_system,
    master.target_component,
    mavutil.mavlink.MAV_CMD_NAV_LAND,
    0,
    0,
    0,
    0,
    0,
    0,
    0,
    0,
)
