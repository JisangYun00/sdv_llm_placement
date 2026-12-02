"""The simulated vehicle software's computation. No CAN, ECU or actuator access.

Both functions do a fixed amount of work for a given `iterations`, so load depends only on config.
Replace their bodies to swap in real vehicle code; keep the signatures and the return dict.
"""

import struct


def periodic_work(iterations: int) -> dict:
    """One periodic cycle: decode sensor frames, check range, low-pass filter, bound a control target."""
    speed, temperature, checksum = 0.0, 24.0, 0
    for i in range(iterations):
        frame = struct.pack("<HHH", (i * 37 + 1200) % 13001, 1800 + (i * 13) % 1401, 5000)
        raw_speed, raw_temp, target = struct.unpack("<HHH", frame)
        if raw_speed <= 13000 and 1800 <= raw_temp <= 3200:
            speed += 0.125 * (raw_speed / 100 - speed)
            temperature += 0.0625 * (raw_temp / 100 - temperature)
        control = max(-1.0, min(1.0, (target / 100 - speed) / 50))
        checksum = (
            checksum * 31 + int(speed * 100) + int(temperature * 100) + int(control * 100)
        ) & 0xFFFFFFFF
    return {
        "checksum": checksum,
        "speed_kmh": round(speed, 3),
        "temperature_c": round(temperature, 3),
    }


def background_work(iterations: int, sequence: int) -> dict:
    """One background vehicle-service job: decode command frames, range-check, update a local state.

    `sequence` makes every job's frames different but reproducible. Some frames are out of range on purpose.
    """
    state = [24, 2, 0, 0, 30]  # cabin temperature, fan, seat heat, window, volume
    limits = [(16, 30), (0, 5), (0, 3), (0, 100), (0, 100)]
    accepted = rejected = checksum = 0
    for i in range(iterations):
        field = (sequence + i) % 5
        lo, hi = limits[field]
        frame = struct.pack("<BH", field, lo + (sequence * 7 + i * 3) % (hi - lo + 2))
        key, value = struct.unpack("<BH", frame)
        if limits[key][0] <= value <= limits[key][1]:
            state[key] = value
            accepted += 1
        else:
            rejected += 1
        checksum = (checksum * 31 + sum(state) + value) & 0xFFFFFFFF
    return {"checksum": checksum, "accepted": accepted, "rejected": rejected}
