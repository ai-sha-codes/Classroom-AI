"""
Admin-side database operations for the Classroom AI Assistant.

Everything the Admin page does to the database lives here, so the
student-facing app.py / database.py are left untouched.

Tables used (from your schema):
    teachers(teacher_id, teacher_name)
    classrooms(classroom_id)
    timetable(schedule_id, teacher_id, classroom_id, day_of_week,
              start_time, end_time, is_makeup, specific_date)
    leave_records(leave_id, teacher_id, start_date, end_date, created_at)
"""

import re
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime

import pandas as pd

from assistant_data import (
    START_TIMES,
    END_TIMES,
    BREAK_START,
    BREAK_END,
    valid_class_range,
    current_makeups,
    has_ended,
)

from schema_migration import migrate_if_needed

from database import (
    DATABASE_PATH,
    get_connection,
    ensure_makeup_columns,
    get_teachers,
    get_classrooms,
    add_teacher_leave,
    cancel_teacher_leave,
)


# ==================================================
# SETTINGS
# ==================================================

try:
    migrate_if_needed()
except Exception:          # never stop the admin page because of this
    pass

DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]

BACKUP_DIR = DATABASE_PATH.parent / "backups"

# Class start / end times offered in the admin forms (24h "HH:MM"), and the
# 1:00 - 1:30 break, come from assistant_data so every page agrees.
# A class can be any length between a start and an end on this grid.

TIMETABLE_COLUMNS = [
    "teacher_id",
    "classroom_id",
    "day_of_week",
    "start_time",
    "end_time",
]

TIMETABLE_TEMPLATE = (
    "teacher_id,classroom_id,day_of_week,start_time,end_time\n"
    "T001,LC-001,Monday,08:00,09:00\n"
    "T001,LC-002,Tuesday,13:30,14:30\n"
)

TEACHERS_TEMPLATE = (
    "teacher_id,teacher_name\n"
    "T001,Example Teacher\n"
)

CLASSROOMS_TEMPLATE = (
    "classroom_id\n"
    "LC-001\n"
    "LC-002\n"
)

_REGULAR = "COALESCE(is_makeup, 0) = 0 AND specific_date IS NULL"

_DAY_LOOKUP = {}
for _day in DAYS:
    _DAY_LOOKUP[_day.lower()] = _day
    _DAY_LOOKUP[_day[:3].lower()] = _day
    _DAY_LOOKUP[_day[:4].lower()] = _day


# ==================================================
# NORMALISING / VALIDATING INPUT
# ==================================================

def normalize_day(value):
    """'mon', 'Monday', 'MONDAY' -> 'Monday'. None if not a valid day."""
    return _DAY_LOOKUP.get(str(value).strip().lower())


def normalize_time_value(value):
    """
    '8:00', '08:00', '8 AM', '1:30 PM', '08:00:00' -> 'HH:MM' (24 hour).
    Returns None if it can't be understood.
    """
    text = str(value).strip().upper()

    if not text:
        return None

    # Excel / pandas sometimes give '1900-01-01 08:00:00'
    match = re.search(r"\d{4}-\d{2}-\d{2}[ T](\d{1,2}:\d{2}(?::\d{2})?)", text)
    if match:
        text = match.group(1)

    text = re.sub(r"(\d)\s*(AM|PM)$", r"\1 \2", text)

    for fmt in ("%H:%M", "%H:%M:%S", "%I:%M %p", "%I %p"):
        try:
            return datetime.strptime(text, fmt).strftime("%H:%M")
        except ValueError:
            continue

    return None


def _check_slot(day, start_time, end_time):
    """Return cleaned (day, start, end) or raise ValueError."""
    clean_day = normalize_day(day)
    if clean_day is None:
        raise ValueError(f"'{day}' is not a valid day. Use {', '.join(DAYS)}.")

    start = normalize_time_value(start_time)
    end = normalize_time_value(end_time)

    if start is None or end is None:
        raise ValueError("Times must look like 08:00 or 1:30 PM.")

    ok, reason = valid_class_range(start, end)

    if not ok:
        raise ValueError(reason)

    return clean_day, start, end


def time_label(value):
    """'13:30' -> '1:30 PM' (for display)."""
    try:
        return datetime.strptime(str(value), "%H:%M").strftime("%I:%M %p").lstrip("0")
    except ValueError:
        return str(value)


def _overlaps_break(start, end):
    return start < BREAK_END and end > BREAK_START


def _overlap(start_a, end_a, start_b, end_b):
    return start_a < end_b and end_a > start_b


@contextmanager
def transaction():
    ensure_makeup_columns()
    connection = get_connection()

    try:
        connection.execute("BEGIN IMMEDIATE")
        yield connection
        connection.commit()
    except sqlite3.IntegrityError as error:
        connection.rollback()
        raise ValueError(
            "The database rejected that change because it clashes with an existing "
            f"class or breaks a database rule ({str(error).splitlines()[0][:120]})."
        ) from error
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _query(sql, params=()):
    ensure_makeup_columns()
    connection = get_connection()

    try:
        return [dict(row) for row in connection.execute(sql, params).fetchall()]
    finally:
        connection.close()


# ==================================================
# TEACHERS
# ==================================================

def list_teachers_with_usage():
    return _query(
        """
        SELECT
            t.teacher_id,
            t.teacher_name,
            (SELECT COUNT(*) FROM timetable x
              WHERE x.teacher_id = t.teacher_id
                AND COALESCE(x.is_makeup, 0) = 0) AS regular_classes,
            (SELECT COUNT(*) FROM timetable x
              WHERE x.teacher_id = t.teacher_id
                AND x.is_makeup = 1) AS makeup_classes,
            (SELECT COUNT(*) FROM leave_records l
              WHERE l.teacher_id = t.teacher_id) AS leaves
        FROM teachers t
        ORDER BY t.teacher_name
        """
    )


def add_teacher(teacher_id, teacher_name):
    teacher_id = str(teacher_id).strip()
    teacher_name = str(teacher_name).strip()

    if not teacher_id or not teacher_name:
        raise ValueError("Please enter both a teacher ID and a name.")

    with transaction() as connection:
        existing = connection.execute(
            "SELECT 1 FROM teachers WHERE LOWER(teacher_id) = LOWER(?)",
            (teacher_id,)
        ).fetchone()

        if existing:
            raise ValueError(f"A teacher with ID '{teacher_id}' already exists.")

        connection.execute(
            "INSERT INTO teachers (teacher_id, teacher_name) VALUES (?, ?)",
            (teacher_id, teacher_name)
        )


def rename_teacher(teacher_id, new_name):
    new_name = str(new_name).strip()

    if not new_name:
        raise ValueError("The name can't be empty.")

    with transaction() as connection:
        cursor = connection.execute(
            "UPDATE teachers SET teacher_name = ? WHERE teacher_id = ?",
            (new_name, teacher_id)
        )

        if cursor.rowcount == 0:
            raise ValueError("Teacher not found.")


def delete_teacher(teacher_id):
    """Removes the teacher AND their classes and leaves."""
    with transaction() as connection:
        exists = connection.execute(
            "SELECT 1 FROM teachers WHERE teacher_id = ?", (teacher_id,)
        ).fetchone()

        if not exists:
            raise ValueError("Teacher not found.")

        connection.execute("DELETE FROM timetable WHERE teacher_id = ?", (teacher_id,))
        connection.execute("DELETE FROM leave_records WHERE teacher_id = ?", (teacher_id,))
        connection.execute("DELETE FROM teachers WHERE teacher_id = ?", (teacher_id,))


# ==================================================
# CLASSROOMS
# ==================================================

def list_classrooms_with_usage():
    return _query(
        """
        SELECT
            c.classroom_id,
            (SELECT COUNT(*) FROM timetable x
              WHERE x.classroom_id = c.classroom_id
                AND COALESCE(x.is_makeup, 0) = 0) AS regular_classes,
            (SELECT COUNT(*) FROM timetable x
              WHERE x.classroom_id = c.classroom_id
                AND x.is_makeup = 1) AS makeup_classes
        FROM classrooms c
        ORDER BY c.classroom_id
        """
    )


def add_classroom(classroom_id):
    classroom_id = str(classroom_id).strip()

    if not classroom_id:
        raise ValueError("Please enter a classroom ID.")

    with transaction() as connection:
        existing = connection.execute(
            "SELECT 1 FROM classrooms WHERE LOWER(classroom_id) = LOWER(?)",
            (classroom_id,)
        ).fetchone()

        if existing:
            raise ValueError(f"Classroom '{classroom_id}' already exists.")

        connection.execute(
            "INSERT INTO classrooms (classroom_id) VALUES (?)",
            (classroom_id,)
        )


def rename_classroom(old_id, new_id):
    new_id = str(new_id).strip()

    if not new_id:
        raise ValueError("The classroom ID can't be empty.")

    if new_id == old_id:
        return

    with transaction() as connection:
        clash = connection.execute(
            "SELECT 1 FROM classrooms WHERE LOWER(classroom_id) = LOWER(?)",
            (new_id,)
        ).fetchone()

        if clash:
            raise ValueError(f"Classroom '{new_id}' already exists.")

        connection.execute(
            "UPDATE classrooms SET classroom_id = ? WHERE classroom_id = ?",
            (new_id, old_id)
        )
        connection.execute(
            "UPDATE timetable SET classroom_id = ? WHERE classroom_id = ?",
            (new_id, old_id)
        )


def delete_classroom(classroom_id):
    """Removes the classroom AND every class held in it."""
    with transaction() as connection:
        exists = connection.execute(
            "SELECT 1 FROM classrooms WHERE classroom_id = ?", (classroom_id,)
        ).fetchone()

        if not exists:
            raise ValueError("Classroom not found.")

        connection.execute("DELETE FROM timetable WHERE classroom_id = ?", (classroom_id,))
        connection.execute("DELETE FROM classrooms WHERE classroom_id = ?", (classroom_id,))


# ==================================================
# TIMETABLE - REGULAR CLASSES
# ==================================================

def get_regular_classes(teacher_id=None, classroom_id=None, day=None):
    conditions = [
        "COALESCE(t.is_makeup, 0) = 0",
        "t.specific_date IS NULL",
    ]
    params = []

    if teacher_id:
        conditions.append("t.teacher_id = ?")
        params.append(teacher_id)

    if classroom_id:
        conditions.append("t.classroom_id = ?")
        params.append(classroom_id)

    if day:
        conditions.append("t.day_of_week = ?")
        params.append(day)

    rows = _query(
        f"""
        SELECT t.schedule_id, t.teacher_id, tr.teacher_name,
               t.classroom_id, t.day_of_week, t.start_time, t.end_time
        FROM timetable t
        LEFT JOIN teachers tr ON tr.teacher_id = t.teacher_id
        WHERE {' AND '.join(conditions)}
        """,
        params
    )

    def sort_key(row):
        day_index = DAYS.index(row["day_of_week"]) if row["day_of_week"] in DAYS else 99
        return (day_index, row["start_time"], row["classroom_id"])

    rows.sort(key=sort_key)
    return rows


def _check_class_clashes(connection, teacher_id, classroom_id, day, start, end, exclude_id):
    exclude = exclude_id if exclude_id is not None else -1

    teacher_clash = connection.execute(
        f"""
        SELECT classroom_id, start_time, end_time
        FROM timetable
        WHERE teacher_id = ? AND day_of_week = ? AND {_REGULAR}
          AND schedule_id != ? AND start_time < ? AND end_time > ?
        LIMIT 1
        """,
        (teacher_id, day, exclude, end, start)
    ).fetchone()

    if teacher_clash:
        raise ValueError(
            f"This teacher already has a class in {teacher_clash['classroom_id']} "
            f"from {teacher_clash['start_time']} to {teacher_clash['end_time']} on {day}."
        )

    room_clash = connection.execute(
        f"""
        SELECT teacher_id, start_time, end_time
        FROM timetable
        WHERE classroom_id = ? AND day_of_week = ? AND {_REGULAR}
          AND schedule_id != ? AND start_time < ? AND end_time > ?
        LIMIT 1
        """,
        (classroom_id, day, exclude, end, start)
    ).fetchone()

    if room_clash:
        raise ValueError(
            f"{classroom_id} is already used by teacher {room_clash['teacher_id']} "
            f"from {room_clash['start_time']} to {room_clash['end_time']} on {day}."
        )


def _check_makeup_hold(connection, teacher_id, classroom_id, day, start, end, exclude_id):
    """
    A makeup class that is still to come (ongoing or upcoming) already uses its
    teacher and room on that date, so a new weekly class must not overlap it.
    """
    exclude = exclude_id if exclude_id is not None else -1
    today = date.today().isoformat()

    held = connection.execute(
        """
        SELECT specific_date, teacher_id, classroom_id, start_time, end_time
        FROM timetable
        WHERE is_makeup = 1 AND specific_date >= ? AND day_of_week = ?
          AND schedule_id != ? AND (teacher_id = ? OR classroom_id = ?)
          AND start_time < ? AND end_time > ?
        LIMIT 1
        """,
        (today, day, exclude, teacher_id, classroom_id, end, start)
    ).fetchone()

    if held:
        who = "this teacher" if held["teacher_id"] == teacher_id else held["classroom_id"]
        raise ValueError(
            f"A makeup class on {held['specific_date']} "
            f"({time_label(held['start_time'])} - {time_label(held['end_time'])}) already uses "
            f"{who} at that time on {day}s. Cancel that makeup class first "
            "(Cancel a Makeup Class)."
        )


def _check_teacher_and_room(connection, teacher_id, classroom_id):
    if not connection.execute(
        "SELECT 1 FROM teachers WHERE teacher_id = ?", (teacher_id,)
    ).fetchone():
        raise ValueError("The selected teacher was not found.")

    if not connection.execute(
        "SELECT 1 FROM classrooms WHERE classroom_id = ?", (classroom_id,)
    ).fetchone():
        raise ValueError("The selected classroom was not found.")


def add_class(teacher_id, classroom_id, day, start_time, end_time):
    day, start, end = _check_slot(day, start_time, end_time)

    with transaction() as connection:
        _check_teacher_and_room(connection, teacher_id, classroom_id)
        _check_class_clashes(connection, teacher_id, classroom_id, day, start, end, None)
        _check_makeup_hold(connection, teacher_id, classroom_id, day, start, end, None)

        cursor = connection.execute(
            """
            INSERT INTO timetable
                (teacher_id, classroom_id, day_of_week, start_time, end_time,
                 is_makeup, specific_date)
            VALUES (?, ?, ?, ?, ?, 0, NULL)
            """,
            (teacher_id, classroom_id, day, start, end)
        )

        return cursor.lastrowid


def update_class(schedule_id, teacher_id, classroom_id, day, start_time, end_time):
    day, start, end = _check_slot(day, start_time, end_time)

    with transaction() as connection:
        existing = connection.execute(
            f"SELECT 1 FROM timetable WHERE schedule_id = ? AND {_REGULAR}",
            (schedule_id,)
        ).fetchone()

        if not existing:
            raise ValueError("That class no longer exists.")

        _check_teacher_and_room(connection, teacher_id, classroom_id)
        _check_class_clashes(connection, teacher_id, classroom_id, day, start, end, schedule_id)
        _check_makeup_hold(connection, teacher_id, classroom_id, day, start, end, schedule_id)

        connection.execute(
            """
            UPDATE timetable
            SET teacher_id = ?, classroom_id = ?, day_of_week = ?,
                start_time = ?, end_time = ?
            WHERE schedule_id = ?
            """,
            (teacher_id, classroom_id, day, start, end, schedule_id)
        )


def delete_class(schedule_id):
    """Deletes one timetable row (regular or makeup)."""
    with transaction() as connection:
        cursor = connection.execute(
            "DELETE FROM timetable WHERE schedule_id = ?", (schedule_id,)
        )

        if cursor.rowcount == 0:
            raise ValueError("That class no longer exists.")


# ==================================================
# TIMETABLE - MAKEUP CLASSES
# ==================================================

def get_makeup_classes():
    return _query(
        """
        SELECT t.schedule_id, t.teacher_id, tr.teacher_name,
               t.classroom_id, t.specific_date, t.start_time, t.end_time
        FROM timetable t
        LEFT JOIN teachers tr ON tr.teacher_id = t.teacher_id
        WHERE t.is_makeup = 1
        ORDER BY t.specific_date, t.start_time
        """
    )


_PAST_MAKEUP = (
    "is_makeup = 1 AND (specific_date < ? "
    "OR (specific_date = ? AND end_time <= ?))"
)


def _past_params():
    now = datetime.now()
    return (now.date().isoformat(), now.date().isoformat(), now.strftime("%H:%M"))


def count_past_makeup_classes():
    rows = _query(f"SELECT COUNT(*) AS n FROM timetable WHERE {_PAST_MAKEUP}", _past_params())
    return rows[0]["n"]


def delete_past_makeup_classes():
    with transaction() as connection:
        cursor = connection.execute(
            f"DELETE FROM timetable WHERE {_PAST_MAKEUP}", _past_params()
        )
        return cursor.rowcount


def get_current_makeups():
    """Ongoing and upcoming makeup classes (for the Cancel a Makeup Class page)."""
    ensure_makeup_columns()
    return current_makeups()


# ==================================================
# LEAVES
# ==================================================

def get_all_leaves():
    return _query(
        """
        SELECT l.leave_id, l.teacher_id, tr.teacher_name,
               l.start_date, l.end_date, l.created_at
        FROM leave_records l
        LEFT JOIN teachers tr ON tr.teacher_id = l.teacher_id
        ORDER BY l.start_date DESC, l.leave_id DESC
        """
    )


def add_leave(teacher_id, start_date, end_date):
    return add_teacher_leave(teacher_id, start_date, end_date)


def delete_leave(leave_id):
    if not cancel_teacher_leave(leave_id):
        raise ValueError("That leave record no longer exists.")


def count_past_leaves():
    today = date.today().isoformat()
    rows = _query(
        "SELECT COUNT(*) AS n FROM leave_records WHERE end_date < ?", (today,)
    )
    return rows[0]["n"]


def delete_past_leaves():
    today = date.today().isoformat()

    with transaction() as connection:
        cursor = connection.execute(
            "DELETE FROM leave_records WHERE end_date < ?", (today,)
        )
        return cursor.rowcount


# ==================================================
# BACKUPS AND SEMESTER RESET
# ==================================================

def backup_database(label=""):
    """Save a consistent copy of the database into database/backups/."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    suffix = f"_{label}" if label else ""
    target = BACKUP_DIR / f"classroom_database_{stamp}{suffix}.db"

    source = get_connection()

    try:
        destination = sqlite3.connect(target)

        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()

    return target


def list_backups(limit=10):
    if not BACKUP_DIR.exists():
        return []

    files = sorted(
        BACKUP_DIR.glob("*.db"),
        key=lambda path: path.stat().st_mtime,
        reverse=True
    )

    return files[:limit]


def reset_semester(
    clear_regular=True,
    clear_makeup=True,
    clear_leaves=True,
    clear_teachers=False,
    clear_classrooms=False
):
    """
    Saves a backup, then clears the chosen data. Removing teachers also
    removes their classes and leaves; removing classrooms also removes
    the classes held in them (so nothing is left pointing at a deleted row).
    Returns (backup_path, {what: rows_deleted}).
    """
    if clear_teachers:
        clear_regular = clear_makeup = clear_leaves = True

    if clear_classrooms:
        clear_regular = clear_makeup = True

    backup_path = backup_database("before_reset")
    deleted = {}

    with transaction() as connection:
        if clear_regular:
            deleted["regular classes"] = connection.execute(
                f"DELETE FROM timetable WHERE {_REGULAR}"
            ).rowcount

        if clear_makeup:
            deleted["makeup classes"] = connection.execute(
                "DELETE FROM timetable WHERE is_makeup = 1"
            ).rowcount

        if clear_leaves:
            deleted["leaves"] = connection.execute(
                "DELETE FROM leave_records"
            ).rowcount

        if clear_teachers:
            deleted["teachers"] = connection.execute(
                "DELETE FROM teachers"
            ).rowcount

        if clear_classrooms:
            deleted["classrooms"] = connection.execute(
                "DELETE FROM classrooms"
            ).rowcount

    return backup_path, deleted


# ==================================================
# EXPORT
# ==================================================

def export_timetable_csv():
    rows = get_regular_classes()
    frame = pd.DataFrame(
        [
            {
                "teacher_id": row["teacher_id"],
                "classroom_id": row["classroom_id"],
                "day_of_week": row["day_of_week"],
                "start_time": row["start_time"],
                "end_time": row["end_time"],
            }
            for row in rows
        ],
        columns=TIMETABLE_COLUMNS
    )
    return frame.to_csv(index=False).encode("utf-8")


def export_teachers_csv():
    frame = pd.DataFrame(get_teachers(), columns=["teacher_id", "teacher_name"])
    return frame.to_csv(index=False).encode("utf-8")


def export_classrooms_csv():
    frame = pd.DataFrame({"classroom_id": get_classrooms()})
    return frame.to_csv(index=False).encode("utf-8")


# ==================================================
# IMPORT
# ==================================================

def read_upload(uploaded_file):
    """Read an uploaded .csv or .xlsx into a DataFrame of strings."""
    name = uploaded_file.name.lower()

    if name.endswith(".csv"):
        frame = pd.read_csv(uploaded_file, dtype=str, keep_default_na=False)
    else:
        frame = pd.read_excel(uploaded_file, dtype=str).fillna("")

    frame.columns = [
        str(column).strip().lower().replace(" ", "_")
        for column in frame.columns
    ]

    return frame


def _find_clash(rows, candidate):
    for row in rows:
        if row["day_of_week"] != candidate["day_of_week"]:
            continue

        if not _overlap(
            candidate["start_time"], candidate["end_time"],
            row["start_time"], row["end_time"]
        ):
            continue

        if row["teacher_id"] == candidate["teacher_id"]:
            return (
                f"teacher {candidate['teacher_id']} already has a class "
                f"({row['start_time']}-{row['end_time']}, {row['classroom_id']}) "
                f"on {candidate['day_of_week']}"
            )

        if row["classroom_id"] == candidate["classroom_id"]:
            return (
                f"{candidate['classroom_id']} is already used by {row['teacher_id']} "
                f"({row['start_time']}-{row['end_time']}) on {candidate['day_of_week']}"
            )

    return None


def validate_timetable_import(frame, replace_existing):
    """Returns (valid_rows, error_messages). Nothing is written."""
    missing = [column for column in TIMETABLE_COLUMNS if column not in frame.columns]

    if missing:
        return [], [
            f"Missing column(s): {', '.join(missing)}. "
            f"The file needs: {', '.join(TIMETABLE_COLUMNS)}."
        ]

    teachers = {t["teacher_id"].lower(): t["teacher_id"] for t in get_teachers()}
    rooms = {room.lower(): room for room in get_classrooms()}

    existing = []

    if not replace_existing:
        existing = [
            {
                "teacher_id": row["teacher_id"],
                "classroom_id": row["classroom_id"],
                "day_of_week": row["day_of_week"],
                "start_time": row["start_time"],
                "end_time": row["end_time"],
            }
            for row in get_regular_classes()
        ]

    # makeup classes stay in the database, and the database lets each of them
    # hold its teacher / room at that weekday + start time
    holds = []
    today_text = date.today().isoformat()

    for makeup in get_makeup_classes():
        if str(makeup["specific_date"]) < today_text:
            continue

        try:
            weekday = datetime.strptime(makeup["specific_date"], "%Y-%m-%d").strftime("%A")
        except (TypeError, ValueError):
            continue

        holds.append({**makeup, "weekday": weekday})

    accepted = []
    errors = []

    for index, record in enumerate(frame.to_dict("records")):
        row_number = index + 2  # header is row 1

        values = {
            column: str(record.get(column, "")).strip()
            for column in TIMETABLE_COLUMNS
        }

        if not any(values.values()):
            continue

        problems = []

        teacher_id = teachers.get(values["teacher_id"].lower())
        if teacher_id is None:
            problems.append(f"unknown teacher '{values['teacher_id']}'")

        classroom_id = rooms.get(values["classroom_id"].lower())
        if classroom_id is None:
            problems.append(f"unknown classroom '{values['classroom_id']}'")

        day = normalize_day(values["day_of_week"])
        if day is None:
            problems.append(f"invalid day '{values['day_of_week']}'")

        start = normalize_time_value(values["start_time"])
        if start is None:
            problems.append(f"invalid start time '{values['start_time']}'")

        end = normalize_time_value(values["end_time"])
        if end is None:
            problems.append(f"invalid end time '{values['end_time']}'")

        if start and end:
            ok, reason = valid_class_range(start, end)

            if not ok:
                problems.append(reason.rstrip(".").lower() if "start at" not in reason else
                                f"{start}-{end} is not on the college time grid")

        if problems:
            errors.append(f"Row {row_number}: " + "; ".join(problems))
            continue

        candidate = {
            "teacher_id": teacher_id,
            "classroom_id": classroom_id,
            "day_of_week": day,
            "start_time": start,
            "end_time": end,
        }

        clash = _find_clash(existing + accepted, candidate)

        if clash:
            errors.append(f"Row {row_number}: {clash}")
            continue

        for hold in holds:
            if hold["weekday"] != day or not _overlap(
                start, end, hold["start_time"], hold["end_time"]
            ):
                continue

            if hold["teacher_id"] == teacher_id or hold["classroom_id"] == classroom_id:
                who = teacher_id if hold["teacher_id"] == teacher_id else classroom_id
                errors.append(
                    f"Row {row_number}: {who} is already used by the makeup class on "
                    f"{hold['specific_date']} at that time on {day}s - cancel that "
                    "makeup class first (Cancel a Makeup Class)"
                )
                break
        else:
            accepted.append(candidate)

    if not accepted and not errors:
        errors.append("The file has no data rows.")

    return accepted, errors


def apply_timetable_import(rows, replace_existing):
    """Backs up first, then writes the (already validated) rows."""
    backup_database("before_import")

    with transaction() as connection:
        if replace_existing:
            connection.execute(f"DELETE FROM timetable WHERE {_REGULAR}")

        connection.executemany(
            """
            INSERT INTO timetable
                (teacher_id, classroom_id, day_of_week, start_time, end_time,
                 is_makeup, specific_date)
            VALUES (?, ?, ?, ?, ?, 0, NULL)
            """,
            [
                (
                    row["teacher_id"], row["classroom_id"], row["day_of_week"],
                    row["start_time"], row["end_time"]
                )
                for row in rows
            ]
        )

    return len(rows)


def validate_teachers_import(frame):
    missing = [c for c in ("teacher_id", "teacher_name") if c not in frame.columns]

    if missing:
        return [], [f"Missing column(s): {', '.join(missing)}."]

    accepted = []
    errors = []
    seen = set()

    for index, record in enumerate(frame.to_dict("records")):
        row_number = index + 2
        teacher_id = str(record.get("teacher_id", "")).strip()
        teacher_name = str(record.get("teacher_name", "")).strip()

        if not teacher_id and not teacher_name:
            continue

        if not teacher_id or not teacher_name:
            errors.append(f"Row {row_number}: teacher_id and teacher_name are both required")
            continue

        if teacher_id.lower() in seen:
            errors.append(f"Row {row_number}: teacher ID '{teacher_id}' appears twice in the file")
            continue

        seen.add(teacher_id.lower())
        accepted.append({"teacher_id": teacher_id, "teacher_name": teacher_name})

    if not accepted and not errors:
        errors.append("The file has no data rows.")

    return accepted, errors


def apply_teachers_import(rows):
    """Adds new teachers and updates the names of existing ones."""
    existing = {t["teacher_id"].lower() for t in get_teachers()}
    added = sum(1 for row in rows if row["teacher_id"].lower() not in existing)
    updated = len(rows) - added

    backup_database("before_import")

    with transaction() as connection:
        for row in rows:
            connection.execute(
                """
                INSERT INTO teachers (teacher_id, teacher_name) VALUES (?, ?)
                ON CONFLICT(teacher_id) DO UPDATE SET teacher_name = excluded.teacher_name
                """,
                (row["teacher_id"], row["teacher_name"])
            )

    return added, updated


def validate_classrooms_import(frame):
    if "classroom_id" not in frame.columns:
        return [], ["Missing column: classroom_id."]

    accepted = []
    errors = []
    seen = set()

    for index, record in enumerate(frame.to_dict("records")):
        row_number = index + 2
        classroom_id = str(record.get("classroom_id", "")).strip()

        if not classroom_id:
            continue

        if classroom_id.lower() in seen:
            errors.append(f"Row {row_number}: classroom '{classroom_id}' appears twice in the file")
            continue

        seen.add(classroom_id.lower())
        accepted.append({"classroom_id": classroom_id})

    if not accepted and not errors:
        errors.append("The file has no data rows.")

    return accepted, errors


def apply_classrooms_import(rows):
    """Adds new classrooms; ones that already exist are skipped."""
    existing = {room.lower() for room in get_classrooms()}
    new_rooms = [row["classroom_id"] for row in rows if row["classroom_id"].lower() not in existing]

    backup_database("before_import")

    with transaction() as connection:
        connection.executemany(
            "INSERT INTO classrooms (classroom_id) VALUES (?)",
            [(room,) for room in new_rooms]
        )

    return len(new_rooms), len(rows) - len(new_rooms)