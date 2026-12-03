"""
Data helpers and table formatting shared by the assistant page (app.py)
and the chat engine (chat_engine.py).

Nothing in here touches Streamlit, so it is easy to test.
"""

from datetime import date, datetime, timedelta

import sys

from database import (
    get_connection,
    get_teachers,
    get_teacher_schedule,
    is_teacher_on_leave,
    get_leave_records,
)

from schema_migration import migrate_if_needed

try:
    migrate_if_needed()
except Exception as error:          # never stop the app because of this
    print(f"Timetable rules update skipped: {error}", file=sys.stderr)


# --------------------------------------------------
# CONSTANTS
# --------------------------------------------------

# (label, start_time, end_time) - times in 24h "HH:MM"
TIME_SLOTS = [
    ("8:00 – 9:00",    "08:00", "09:00"),
    ("9:00 – 10:00",   "09:00", "10:00"),
    ("10:00 – 11:00",  "10:00", "11:00"),
    ("11:00 – 12:00",  "11:00", "12:00"),
    ("12:00 – 1:00",   "12:00", "13:00"),
    ("1:30 – 2:30",    "13:30", "14:30"),
    ("2:30 – 3:30",    "14:30", "15:30"),
    ("3:30 – 4:30",    "15:30", "16:30"),
]

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]

# Classes (and makeup classes) start and end on this grid, any length in between.
START_TIMES = ["08:00", "09:00", "10:00", "11:00", "12:00", "13:30", "14:30", "15:30"]
END_TIMES = ["09:00", "10:00", "11:00", "12:00", "13:00", "14:30", "15:30", "16:30"]

# Older data may still use a 4:30 - 5:30 class.
LEGACY_START_TIMES = ["16:30"]
LEGACY_END_TIMES = ["17:30"]

# The break between the 12:00 - 1:00 and 1:30 - 2:30 classes. A longer class may
# run across it (the teacher simply continues afterwards); the break itself
# does not count as teaching time.
BREAK_START = "13:00"
BREAK_END = "13:30"


# --------------------------------------------------
# TIME / DATE HELPERS
# --------------------------------------------------

def normalize_time(value):
    """Turn '8:00', '08:00:00', datetime.time etc. into 'HH:MM'."""
    parts = str(value).strip().split(":")
    return f"{int(parts[0]):02d}:{parts[1][:2]}"


def times_overlap(start_a, end_a, start_b, end_b):
    start_a, end_a = normalize_time(start_a), normalize_time(end_a)
    start_b, end_b = normalize_time(start_b), normalize_time(end_b)
    return start_a < end_b and end_a > start_b


def _h12(value):
    hour, minute = map(int, normalize_time(value).split(":"))
    return f"{hour % 12 or 12}:{minute:02d}"


def range_label(start_time, end_time):
    """'09:00', '11:00' -> '9:00 – 11:00' (works for any length)."""
    return f"{_h12(start_time)} – {_h12(end_time)}"


def slot_label_for(start_time, end_time):
    return range_label(start_time, end_time)


def add_hours(start_time, hours):
    """'09:00' + 2 -> '11:00' (None if it runs past midnight)."""
    hour, minute = map(int, normalize_time(start_time).split(":"))
    total = hour * 60 + minute + int(hours * 60)

    if total >= 24 * 60:
        return None

    return f"{total // 60:02d}:{total % 60:02d}"


def _minutes(value):
    hour, minute = map(int, normalize_time(value).split(":"))
    return hour * 60 + minute


def teaching_hours(start_time, end_time):
    """Length of a class in hours, not counting the 1:00 - 1:30 break."""
    start, end = _minutes(start_time), _minutes(end_time)
    total = end - start

    cut_start = max(start, _minutes(BREAK_START))
    cut_end = min(end, _minutes(BREAK_END))

    if cut_end > cut_start:
        total -= cut_end - cut_start

    return total / 60


def add_teaching_hours(start_time, hours):
    """
    '09:00' + 2 -> '11:00'; '12:00' + 2 -> '14:30' (the break is skipped).
    Returns None if it runs past midnight.
    """
    start = _minutes(start_time)
    end = start + int(hours * 60)

    if start < _minutes(BREAK_END) and end > _minutes(BREAK_START):
        end += _minutes(BREAK_END) - _minutes(BREAK_START)

    if end >= 24 * 60:
        return None

    return f"{end // 60:02d}:{end % 60:02d}"


def valid_class_range(start_time, end_time, allow_legacy=True):
    """
    (ok, reason) - a class starts and ends on the time grid.
    allow_legacy keeps older 4:30 - 5:30 data valid; new bookings turn it off.
    """
    start, end = normalize_time(start_time), normalize_time(end_time)

    if start >= end:
        return False, "The end time must be after the start time."

    starts = START_TIMES + (LEGACY_START_TIMES if allow_legacy else [])
    ends = END_TIMES + (LEGACY_END_TIMES if allow_legacy else [])

    if start not in starts or end not in ends:
        return False, (
            "Classes start at 8, 9, 10, 11, 12, 1:30, 2:30 or 3:30 and end at "
            "9, 10, 11, 12, 1, 2:30, 3:30 or 4:30."
        )

    return True, ""


def has_ended(date_value, end_time, now=None):
    """True if a class on that date finishes at or before the current time."""
    now = now or datetime.now()
    day = str(date_value)
    today = now.date().isoformat()

    if day < today:
        return True

    if day > today:
        return False

    return normalize_time(end_time) <= now.strftime("%H:%M")


def next_weekdays(count=7, start=None):
    """The next `count` working days (Mon-Fri), starting today."""
    day = start or date.today()
    days = []

    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)

    return days


def get_week_monday(today=None, offset_weeks=0, now=None):
    """
    Monday of the week to show. That is the current week, except at the weekend
    and on Friday after the last class has finished (4:30 PM): then it is the
    coming week.
    """
    now = now or datetime.now()
    today = today or now.date()
    monday = today - timedelta(days=today.weekday())

    after_hours = today.weekday() == 4 and now.strftime("%H:%M") >= END_TIMES[-1]

    if today.weekday() >= 5 or after_hours:
        monday += timedelta(days=7)

    return monday + timedelta(weeks=offset_weeks)


def week_note(monday):
    """' (next week)' when the shown week is not the current calendar week."""
    this_monday = date.today() - timedelta(days=date.today().weekday())
    return " (next week)" if monday > this_monday else ""


def pretty_date(value):
    """'2026-11-09' -> '09 Nov 2026'."""
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").strftime("%d %b %Y")
    except ValueError:
        return str(value)


def date_label(value):
    """'2026-11-09' (or a date) -> 'Monday, 09 Nov 2026'."""
    if isinstance(value, str):
        value = datetime.strptime(value, "%Y-%m-%d").date()
    return value.strftime("%A, %d %b %Y")


# --------------------------------------------------
# TEACHERS
# --------------------------------------------------

def teacher_name_for(teacher_id, fallback=""):
    for teacher in get_teachers():
        if teacher["teacher_id"] == teacher_id:
            return teacher["teacher_name"]
    return fallback


def check_teacher_availability(teacher_id, date_value, start_time, end_time):
    """Return (is_free, reason). reason explains why the teacher is not free."""
    if is_teacher_on_leave(teacher_id, date_value):
        return False, "is on leave on this date"

    schedule = get_teacher_schedule(teacher_id, date_value) or []

    for entry in schedule:
        if entry.get("status") != "OCCUPIED":
            continue

        if times_overlap(
            start_time, end_time,
            entry.get("start_time", "00:00"),
            entry.get("end_time", "00:00")
        ):
            return False, (
                f"already has a {str(entry.get('class_type', '')).lower()} class "
                f"({entry.get('start_time')} - {entry.get('end_time')}) at that time"
            )

    return True, ""


# --------------------------------------------------
# TEACHER TIMETABLE TABLES
# --------------------------------------------------

def entry_cells(entry):
    """One timetable entry -> (time, room, type, status) table cells."""
    start = entry.get("start_time", "")
    end = entry.get("end_time", "")
    room = entry.get("classroom_id", "")

    if str(entry.get("class_type", "")).lower() == "makeup":
        type_label = "**Makeup**"
    else:
        type_label = "Regular"

    status = str(entry.get("status", ""))

    if "LEAVE" in status.upper():
        status_label = "🟢 Free (teacher on leave)"
    elif status.upper() == "OCCUPIED":
        status_label = "🔴 Occupied"
    else:
        status_label = status

    return f"{start} – {end}", str(room), type_label, status_label


def format_schedule(teacher_name, date_value, schedule):
    """One day's timetable as a table."""
    try:
        date_text = date_label(str(date_value))
    except ValueError:
        date_text = str(date_value)

    if not schedule:
        return (
            f"No timetable entries were found for "
            f"**{teacher_name}** on **{date_text}**."
        )

    result = f"### Timetable for {teacher_name}\n"
    result += f"**Date:** {date_text}\n\n"
    result += "| Time | Room | Type | Status |\n"
    result += "|---|---|---|---|\n"

    for entry in schedule:
        time_cell, room, type_label, status_label = entry_cells(entry)
        result += f"| {time_cell} | {room} | {type_label} | {status_label} |\n"

    return result


def format_week_schedule(teacher_name, teacher_id, monday=None):
    """Monday-Friday timetable as one table."""
    monday = monday or get_week_monday()
    friday = monday + timedelta(days=4)
    today = date.today()

    result = f"### Weekly timetable for {teacher_name}\n"
    result += (
        f"**Week:** {monday.strftime('%d %b')} – "
        f"{friday.strftime('%d %b %Y')}{week_note(monday)}\n\n"
    )
    result += "| Day | Time | Room | Type | Status |\n"
    result += "|---|---|---|---|---|\n"

    for offset in range(5):
        day = monday + timedelta(days=offset)
        schedule = get_teacher_schedule(teacher_id, day.isoformat()) or []

        day_label = f"**{day.strftime('%a %d %b')}**"
        if day == today:
            day_label += " (today)"

        if not schedule:
            result += f"| {day_label} | — | — | — | No classes |\n"
            continue

        for index, entry in enumerate(schedule):
            time_cell, room, type_label, status_label = entry_cells(entry)
            label = day_label if index == 0 else ""
            result += (
                f"| {label} | {time_cell} | {room} | "
                f"{type_label} | {status_label} |\n"
            )

    return result


# --------------------------------------------------
# LEAVES
# --------------------------------------------------

def current_leaves(today=None):
    """Leaves that are ongoing or still to come (nothing that has finished)."""
    today_text = (today or date.today()).isoformat()

    records = [
        record for record in get_leave_records()
        if str(record["end_date"]) >= today_text
    ]

    records.sort(key=lambda r: (str(r["start_date"]), r["leave_id"]))

    for record in records:
        start = str(record["start_date"])
        record["status"] = "Ongoing" if start <= today_text else "Upcoming"

    return records


def leaves_on(day_text):
    """Leaves covering one specific date."""
    records = [
        record for record in get_leave_records()
        if str(record["start_date"]) <= day_text <= str(record["end_date"])
    ]

    records.sort(key=lambda r: (str(r["teacher_name"]), r["leave_id"]))

    for record in records:
        record["status"] = "On leave"

    return records


def format_leaves(records, title="Current and upcoming leaves", empty="There are no leaves to show."):
    if not records:
        return empty

    result = f"### {title}\n\n"
    result += "| Teacher | From | To | Status |\n"
    result += "|---|---|---|---|\n"

    for record in records:
        status = record.get("status", "")
        result += (
            f"| {record['teacher_name']} | {pretty_date(record['start_date'])} | "
            f"{pretty_date(record['end_date'])} | {status} |\n"
        )

    return result


# --------------------------------------------------
# CLASSROOM WEEKLY STATUS
# --------------------------------------------------

def classroom_week_status(room_id, monday):
    """
    For one classroom and one Monday-Friday week, work out each slot of
    each day: free, regular class, or makeup class.

    Returns a list of rows: (slot_label, [cell, cell, cell, cell, cell])
    where each cell is (kind, teacher_name) and kind is one of
    'free', 'leave', 'regular', 'makeup'.
    """
    friday = monday + timedelta(days=4)

    connection = get_connection()

    try:
        regular = [
            dict(row) for row in connection.execute(
                """
                SELECT t.teacher_id, tr.teacher_name, t.day_of_week,
                       t.start_time, t.end_time
                FROM timetable t
                LEFT JOIN teachers tr ON tr.teacher_id = t.teacher_id
                WHERE t.classroom_id = ?
                  AND COALESCE(t.is_makeup, 0) = 0
                  AND t.specific_date IS NULL
                """,
                (room_id,)
            ).fetchall()
        ]

        makeup = [
            dict(row) for row in connection.execute(
                """
                SELECT t.teacher_id, tr.teacher_name, t.specific_date,
                       t.start_time, t.end_time
                FROM timetable t
                LEFT JOIN teachers tr ON tr.teacher_id = t.teacher_id
                WHERE t.classroom_id = ?
                  AND t.is_makeup = 1
                  AND t.specific_date BETWEEN ? AND ?
                """,
                (room_id, monday.isoformat(), friday.isoformat())
            ).fetchall()
        ]

        leaves = [
            dict(row) for row in connection.execute(
                "SELECT teacher_id, start_date, end_date FROM leave_records"
            ).fetchall()
        ]
    finally:
        connection.close()

    def on_leave(teacher_id, day_text):
        return any(
            leave["teacher_id"] == teacher_id
            and leave["start_date"] <= day_text <= leave["end_date"]
            for leave in leaves
        )

    rows = []

    for label, slot_start, slot_end in TIME_SLOTS:

        cells = []

        for offset in range(5):
            day = monday + timedelta(days=offset)
            day_text = day.isoformat()
            day_name = DAY_NAMES[offset]

            cell = ("free", "")

            # a makeup class on this exact date wins
            booked = [
                m for m in makeup
                if m["specific_date"] == day_text
                and times_overlap(slot_start, slot_end, m["start_time"], m["end_time"])
            ]

            if booked:
                cell = ("makeup", booked[0]["teacher_name"] or booked[0]["teacher_id"])

            else:
                leave_name = None

                for row in regular:
                    if row["day_of_week"] != day_name:
                        continue

                    if not times_overlap(slot_start, slot_end, row["start_time"], row["end_time"]):
                        continue

                    name = row["teacher_name"] or row["teacher_id"]

                    if on_leave(row["teacher_id"], day_text):
                        leave_name = name
                    else:
                        cell = ("regular", name)
                        break

                if cell[0] == "free" and leave_name:
                    cell = ("leave", leave_name)

            cells.append(cell)

        rows.append((label, cells))

    return rows


def format_room_week(room_id, monday=None):
    """A classroom's weekly status as a table."""
    monday = monday or get_week_monday()
    friday = monday + timedelta(days=4)
    rows = classroom_week_status(room_id, monday)

    headers = [
        (monday + timedelta(days=offset)).strftime("%a %d %b")
        for offset in range(5)
    ]

    result = f"### Weekly status for {room_id}\n"
    result += (
        f"**Week:** {monday.strftime('%d %b')} – {friday.strftime('%d %b %Y')}"
        f"{week_note(monday)}\n\n"
    )
    result += "| Time | " + " | ".join(headers) + " |\n"
    result += "|---|" + "---|" * 5 + "\n"

    for label, cells in rows:
        parts = []

        for kind, name in cells:
            if kind == "free":
                parts.append("🟢 Free")
            elif kind == "leave":
                parts.append("🟢 Free (leave)")
            elif kind == "makeup":
                parts.append(f"🟠 **Makeup** · {name}")
            else:
                parts.append(f"🔴 Regular · {name}")

        result += f"| {label} | " + " | ".join(parts) + " |\n"

    result += "\n🟢 Free  ·  🔴 Regular class  ·  🟠 Makeup class"

    return result


# --------------------------------------------------
# MAKEUP CLASSES
# --------------------------------------------------

def current_makeups(now=None, teacher_id=None, day_text=None):
    """
    Makeup classes that are happening now or still to come
    (nothing that has already finished).
    """
    now = now or datetime.now()
    today = now.date().isoformat()

    sql = """
        SELECT t.schedule_id, t.teacher_id, tr.teacher_name, t.classroom_id,
               t.specific_date, t.start_time, t.end_time
        FROM timetable t
        LEFT JOIN teachers tr ON tr.teacher_id = t.teacher_id
        WHERE t.is_makeup = 1 AND t.specific_date >= ?
    """
    params = [today]

    if teacher_id:
        sql += " AND t.teacher_id = ?"
        params.append(teacher_id)

    if day_text:
        sql += " AND t.specific_date = ?"
        params.append(day_text)

    sql += " ORDER BY t.specific_date, t.start_time, t.classroom_id"

    connection = get_connection()

    try:
        rows = [dict(row) for row in connection.execute(sql, params).fetchall()]
    finally:
        connection.close()

    result = []
    now_text = now.strftime("%H:%M")

    for row in rows:
        if has_ended(row["specific_date"], row["end_time"], now):
            continue

        ongoing = (
            row["specific_date"] == today
            and normalize_time(row["start_time"]) <= now_text
        )

        row["status"] = "Ongoing" if ongoing else "Upcoming"
        result.append(row)

    return result


def format_makeups(records, title="Ongoing and upcoming makeup classes",
                   empty="There are no ongoing or upcoming makeup classes."):
    if not records:
        return empty

    result = f"### {title}\n\n"
    result += "| Date | Time | Teacher | Classroom | Status |\n"
    result += "|---|---|---|---|---|\n"

    for record in records:
        try:
            day = datetime.strptime(record["specific_date"], "%Y-%m-%d").strftime("%a %d %b %Y")
        except ValueError:
            day = record["specific_date"]

        result += (
            f"| {day} | {range_label(record['start_time'], record['end_time'])} | "
            f"{record['teacher_name'] or record['teacher_id']} | {record['classroom_id']} | "
            f"{record['status']} |\n"
        )

    return result