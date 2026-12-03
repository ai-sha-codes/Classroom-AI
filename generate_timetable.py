"""
Random timetable generator.

Reads the teachers and classrooms from the database and writes a CSV that
the Admin page can import (Import / Export -> Timetable).

    python generate_timetable.py                 # new_timetable.csv, random each time
    python generate_timetable.py --seed 7        # repeatable result
    python generate_timetable.py --out sem2.csv  # choose the file name

Rules it follows
  * the 8 college slots (8-9 ... 12-1, 1:30-2:30 ... 3:30-4:30), no class in the break
  * a teacher is never in two places at once, a room never holds two classes at once
  * every teacher teaches several classes a day on all five days (doctors a bit fewer,
    Fridays a bit lighter), never more than 4 in a row, and keeps free slots free
  * rooms are spread out so every classroom gets used; a teacher tends to stay in the
    same room for back-to-back classes
  * most classes are one hour; some back-to-back pairs in the same room become 2-hour
    classes (a 12:00 - 2:30 class simply continues after the break)
  * it stays clear of makeup classes that are still to come
"""

import argparse
import csv
import random
import sqlite3
from collections import defaultdict
from datetime import date
from pathlib import Path

SLOTS = [
    ("08:00", "09:00"), ("09:00", "10:00"), ("10:00", "11:00"), ("11:00", "12:00"),
    ("12:00", "13:00"), ("13:30", "14:30"), ("14:30", "15:30"), ("15:30", "16:30"),
]
BREAK_AFTER = 4          # index of the 12:00-13:00 slot; the next slot starts after the break
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]


def load_people(db_path):
    """Teachers, classrooms, and what existing makeup classes already hold."""
    connection = sqlite3.connect(db_path)

    try:
        teachers = connection.execute(
            "SELECT teacher_id, teacher_name FROM teachers ORDER BY teacher_id"
        ).fetchall()
        rooms = [
            row[0] for row in connection.execute(
                "SELECT classroom_id FROM classrooms ORDER BY classroom_id"
            )
        ]

        # makeup classes that are still to come already use their teacher and room
        teacher_held, room_held = set(), set()

        try:
            for tid, room, day, start, end in connection.execute(
                "SELECT teacher_id, classroom_id, day_of_week, start_time, end_time "
                "FROM timetable WHERE is_makeup = 1 AND specific_date >= ?",
                (date.today().isoformat(),)
            ):
                for position, (slot_start, slot_end) in enumerate(SLOTS):
                    if start < slot_end and end > slot_start:
                        teacher_held.add((tid, day, position))
                        room_held.add((room, day, position))
        except sqlite3.OperationalError:
            pass    # older database without makeup columns
    finally:
        connection.close()

    return teachers, rooms, teacher_held, room_held


def pick_slots(rng, how_many, allowed):
    """Random slot positions for one teacher on one day (no run longer than 4)."""
    how_many = min(how_many, len(allowed))

    for _ in range(300):
        chosen = sorted(rng.sample(allowed, how_many))

        run = best = 1
        for before, after in zip(chosen, chosen[1:]):
            run = run + 1 if after == before + 1 else 1
            best = max(best, run)

        if best <= 4:
            return chosen

    return chosen


def build(teachers, rooms, rng, teacher_held=frozenset(), room_held=frozenset()):
    homes = {tid: rng.sample(rooms, min(3, len(rooms))) for tid, _ in teachers}
    is_doctor = {tid: str(name).strip().lower().startswith("dr") for tid, name in teachers}

    # (teacher, day) -> sorted slot positions
    plan = {}

    for tid, _ in teachers:
        for day in DAYS:
            if is_doctor[tid]:
                count = rng.choices([3, 4, 5], weights=[2, 5, 3])[0]
            else:
                count = rng.choices([4, 5, 6], weights=[1, 4, 5])[0]

            if day == "Friday":
                count = max(3, count - 1)

            allowed = [
                position for position in range(len(SLOTS))
                if (tid, day, position) not in teacher_held
            ]

            plan[(tid, day)] = pick_slots(rng, count, allowed)

    # give every class a room, slot by slot, so no room is used twice at once
    room_of = {}

    for day in DAYS:
        for position in range(len(SLOTS)):
            busy = {
                room for room in rooms
                if (room, day, position) in room_held
            }
            teaching = [tid for tid, _ in teachers if position in plan[(tid, day)]]
            rng.shuffle(teaching)

            for tid in teaching:
                choice = None

                # stay in the same room for back-to-back classes
                previous = room_of.get((tid, day, position - 1))
                if previous and previous not in busy and position != BREAK_AFTER + 1 and rng.random() < 0.7:
                    choice = previous

                if choice is None:
                    free_homes = [r for r in homes[tid] if r not in busy]
                    if free_homes and rng.random() < 0.6:
                        choice = rng.choice(free_homes)

                if choice is None:
                    choice = rng.choice([r for r in rooms if r not in busy])

                busy.add(choice)
                room_of[(tid, day, position)] = choice

    # one row per class; a few back-to-back pairs in the same room become 2-hour classes
    rows = []

    for tid, _ in teachers:
        for day in DAYS:
            positions = plan[(tid, day)]
            index = 0

            while index < len(positions):
                here = positions[index]
                start, end = SLOTS[here]
                room = room_of[(tid, day, here)]
                step = 1

                if index + 1 < len(positions):
                    nxt = positions[index + 1]

                    can_merge = (
                        nxt == here + 1
                        and room_of[(tid, day, nxt)] == room
                        and rng.random() < 0.3
                    )

                    if can_merge:
                        end = SLOTS[nxt][1]
                        step = 2

                rows.append((tid, room, day, start, end))
                index += step

    rows.sort(key=lambda r: (r[0], DAYS.index(r[2]), r[3]))
    return rows


def main():
    here = Path(__file__).resolve().parent

    parser = argparse.ArgumentParser(description="Generate a random timetable CSV.")
    parser.add_argument("--db", default=str(here / "database" / "classroom_database.db"))
    parser.add_argument("--out", default="new_timetable.csv")
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args()

    teachers, rooms, teacher_held, room_held = load_people(args.db)

    if not teachers or not rooms:
        raise SystemExit("The database has no teachers or no classrooms.")

    seed = args.seed if args.seed is not None else random.SystemRandom().randrange(10**6)
    rng = random.Random(seed)

    rows = build(teachers, rooms, rng, teacher_held, room_held)

    with open(args.out, "w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file)
        writer.writerow(["teacher_id", "classroom_id", "day_of_week", "start_time", "end_time"])
        writer.writerows(rows)

    hours = defaultdict(float)
    for tid, _, _, start, end in rows:
        h1, m1 = map(int, start.split(":"))
        h2, m2 = map(int, end.split(":"))
        hours[tid] += (h2 * 60 + m2 - h1 * 60 - m1) / 60

    print(f"Seed {seed}: wrote {len(rows)} classes for {len(teachers)} teachers "
          f"in {len(rooms)} classrooms -> {args.out}")
    print("Teaching hours per week:",
          ", ".join(f"{tid} {hours[tid]:.0f}" for tid, _ in teachers))


if __name__ == "__main__":
    main()