import serial
import struct
import time

SERIAL_PORT = "COM3"  # adjust to your port (e.g. /dev/ttyUSB0)
BAUD_RATE = 115200


def read_tfluna(ser):
    # Wait for 0x59 0x59 header
    while True:
        b0 = ser.read(1)
        if b0 == b"\x59":
            b1 = ser.read(1)
            if b1 == b"\x59":
                break

    payload = ser.read(7)
    if len(payload) != 7:
        return None

    frame = b"\x59\x59" + payload

    # Verify checksum (lower 8 bits of sum of first 8 bytes)
    checksum = sum(frame[:8]) & 0xFF
    if checksum != frame[8]:
        return None

    # Parse little endian
    dist_cm = struct.unpack("<H", payload[0:2])[0]
    amp = struct.unpack("<H", payload[2:4])[0]
    temp_raw = struct.unpack("<H", payload[4:6])[0]
    temp_c = (temp_raw / 8.0) - 256.0

    return {
        "distance_m": dist_cm / 100.0,
        "signal_amp": amp,
        "temperature_c": temp_c,
    }


def main():
    ser = serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=1.0)
    print("Listening for TF-Luna data...\n")
    try:
        while True:
            data = read_tfluna(ser)
            if data:
                reliability = "OK" if data["signal_amp"] >= 100 else "WEAK"
                print(
                    f"Dist: {data['distance_m']:5.2f} m | "
                    f"Amp: {data['signal_amp']:5d} | "
                    f"Temp: {data['temperature_c']:5.1f} C | "
                    f"Status: {reliability}"
                )
            time.sleep(0.05)
    except KeyboardInterrupt:
        print("\nStopping.")
    finally:
        ser.close()


if __name__ == "__main__":
    main()
