"""Stand-in for the ESP32 sensors: writes cold-room readings to the database.

Run:  python -m factorymind.simulator                 24 hours of past readings
      python -m factorymind.simulator --live          one reading every 5 s (Ctrl+C stops)
      python -m factorymind.simulator --fault R1      make room R1 warm up, to test alerts
"""

import argparse
import random
import time
from datetime import datetime, timedelta, timezone

from . import db


class RoomSimulator:
    def __init__(self, room, rng: random.Random, faulty: bool = False):
        self.room_id = room["room_id"]
        self.setpoint_c = room["setpoint_c"]
        self.setpoint_rh = room["setpoint_rh"]
        self.temp_c = self.setpoint_c
        self.rh = self.setpoint_rh
        self.rng = rng
        self.faulty = faulty

    def step(self, minutes: float, metered_minutes: float = None) -> dict:
        """Advance the room by `minutes` and return what its sensors would read.

        `metered_minutes` is the real time the energy meter covers, when the room
        is simulated faster than real time.
        """
        door_open = self.rng.random() < 0.05
        # A working cooler pulls the room back to its setpoint; a faulty one does not.
        if self.faulty:
            self.temp_c += 0.3 * minutes
        else:
            self.temp_c += (self.setpoint_c - self.temp_c) * min(1.0, 0.15 * minutes)
        self.temp_c = min(35.0, self.temp_c + self.rng.gauss(0, 0.1) + (1.5 if door_open else 0))
        self.rh += (self.setpoint_rh - self.rh) * 0.5 + self.rng.gauss(0, 0.8)
        self.rh = max(0.0, min(100.0, self.rh - (4 if door_open else 0)))
        # Rough load: colder rooms and open doors draw more power.
        power_kw = 1.5 + max(0, 15 - self.setpoint_c) * 0.12 + (1.0 if door_open else 0)
        return {
            "temp_c": round(self.temp_c, 2),
            "rh": round(self.rh, 1),
            "door_open": int(door_open),
            "energy_kwh": round(power_kw * (minutes if metered_minutes is None else metered_minutes) / 60, 5),
        }


def save_reading(conn, room_id: str, ts: datetime, reading: dict) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO readings (room_id, ts, temp_c, rh, door_open, energy_kwh)"
        " VALUES (:room_id, :ts, :temp_c, :rh, :door_open, :energy_kwh)",
        {"room_id": room_id, "ts": ts.isoformat(timespec="seconds"), **reading},
    )


def make_simulators(conn, fault: str = None, seed: int = None) -> list:
    rooms = conn.execute(
        "SELECT * FROM rooms WHERE kind <> 'garbage' ORDER BY room_id").fetchall()
    if not rooms:
        raise SystemExit("No rooms yet. Run: python -m factorymind.seed")
    if fault and fault not in [r["room_id"] for r in rooms]:
        raise SystemExit(f"Room {fault} not found")
    rng = random.Random(seed)
    return [RoomSimulator(r, rng, faulty=r["room_id"] == fault) for r in rooms]


def backfill(conn, hours: int = 24, every_min: int = 5, fault: str = None, seed: int = None) -> int:
    """Write past readings ending now. A fault starts two hours before the end."""
    sims = make_simulators(conn, seed=seed)
    now = datetime.now(timezone.utc)
    steps = hours * 60 // every_min
    with conn:
        for i in range(steps):
            ago = timedelta(minutes=(steps - 1 - i) * every_min)
            for sim in sims:
                sim.faulty = sim.room_id == fault and ago <= timedelta(hours=2)
                save_reading(conn, sim.room_id, now - ago, sim.step(every_min))
    return steps * len(sims)


def run_live(conn, interval_s: float, fault: str = None) -> None:
    sims = make_simulators(conn, fault=fault)
    print("Writing live readings. Ctrl+C to stop.")
    try:
        while True:
            now = datetime.now(timezone.utc)
            with conn:
                for sim in sims:
                    reading = sim.step(1, interval_s / 60)
                    save_reading(conn, sim.room_id, now, reading)
                    print(f"{now:%H:%M:%S}  {sim.room_id}  {reading['temp_c']:6.2f} C"
                          f"  {reading['rh']:5.1f} %RH  door={reading['door_open']}")
            time.sleep(interval_s)
    except KeyboardInterrupt:
        print("Stopped.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Cold-room sensor simulator")
    parser.add_argument("--live", action="store_true", help="keep writing readings")
    parser.add_argument("--interval", type=float, default=5, help="seconds between live readings")
    parser.add_argument("--hours", type=int, default=24, help="hours of past readings")
    parser.add_argument("--fault", metavar="ROOM", help="room whose cooling fails")
    args = parser.parse_args()

    conn = db.connect()
    if args.fault:
        make_simulators(conn, fault=args.fault)  # fail early on an unknown room
    if args.live:
        run_live(conn, max(1.0, args.interval), args.fault)
    else:
        print(f"Wrote {backfill(conn, args.hours, fault=args.fault)} readings")
    conn.close()


if __name__ == "__main__":
    main()
