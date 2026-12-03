"""
One-time update of the timetable table's rules.

Your original table only allowed
  * classes that are exactly one fixed 1-hour slot,
  * one class per teacher at a given weekday + start time, and
  * one class per room at a given weekday + start time,
and those rules ignore dates. That means a room freed by a teacher's leave
could not be booked for a makeup class, a teacher could not have makeup
classes at the same weekday/time in two different weeks, and a longer
(for example 2-hour) class was impossible.

This update rebuilds the timetable table with rules that make sense:
  * a class just has to start before it ends (any length),
  * regular classes: still one per teacher / room at a weekday + start time,
  * makeup classes: one per teacher / room at a date + start time.
Overlaps are checked by the app itself.

All data is kept as it is, and a backup copy of the database is saved to
database/backups/ first. It runs automatically when the app starts (only
once), or by hand:   python schema_migration.py
"""

import sqlite3
from datetime import datetime
from pathlib import Path

SCHEMA_VERSION = 2

_CREATE_NEW_TABLE = """
CREATE TABLE timetable_new (
    schedule_id INTEGER PRIMARY KEY AUTOINCREMENT,

    teacher_id TEXT NOT NULL,
    classroom_id TEXT NOT NULL,

    day_of_week TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,

    is_makeup INTEGER NOT NULL DEFAULT 0,
    specific_date TEXT,

    FOREIGN KEY (teacher_id) REFERENCES teachers(teacher_id),
    FOREIGN KEY (classroom_id) REFERENCES classrooms(classroom_id),

    CHECK (day_of_week IN ('Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday')),
    CHECK (start_time < end_time)
)
"""

_INDEXES = [
    "CREATE INDEX idx_timetable_day ON timetable(day_of_week)",
    "CREATE INDEX idx_timetable_teacher ON timetable(teacher_id)",
    # regular weekly classes
    """CREATE UNIQUE INDEX ux_regular_teacher
         ON timetable(teacher_id, day_of_week, start_time)
         WHERE COALESCE(is_makeup, 0) = 0 AND specific_date IS NULL""",
    """CREATE UNIQUE INDEX ux_regular_room
         ON timetable(classroom_id, day_of_week, start_time)
         WHERE COALESCE(is_makeup, 0) = 0 AND specific_date IS NULL""",
    # makeup classes (tied to one date)
    """CREATE UNIQUE INDEX ux_makeup_teacher
         ON timetable(teacher_id, specific_date, start_time)
         WHERE is_makeup = 1""",
    """CREATE UNIQUE INDEX ux_makeup_room
         ON timetable(classroom_id, specific_date, start_time)
         WHERE is_makeup = 1""",
]


def _needs_update(connection):
    version = connection.execute("PRAGMA user_version").fetchone()[0]

    if version >= SCHEMA_VERSION:
        return False, False

    row = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'timetable'"
    ).fetchone()

    if row is None:
        return False, False          # nothing to update yet

    sql = (row[0] or "").upper()
    old_rules = "UNIQUE" in sql or "END_TIME = '" in sql

    return old_rules, True           # (rebuild needed?, just mark the version?)


def _backup(db_path):
    backup_dir = db_path.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = backup_dir / f"classroom_database_{stamp}_before_schema_update.db"

    source = sqlite3.connect(db_path)

    try:
        destination = sqlite3.connect(target)

        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()

    return target


def migrate_if_needed(db_path=None):
    """
    Returns the backup path if the table was rebuilt, otherwise None.
    Safe to call as often as you like.
    """
    if db_path is None:
        from database import DATABASE_PATH
        db_path = DATABASE_PATH

    db_path = Path(db_path)

    if not db_path.exists():
        return None

    connection = sqlite3.connect(db_path, timeout=30)

    try:
        rebuild, mark = _needs_update(connection)

        if not rebuild:
            if mark:
                connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
                connection.commit()
            return None
    finally:
        connection.close()

    backup = _backup(db_path)

    connection = sqlite3.connect(db_path, timeout=30)
    connection.isolation_level = None      # we control the transaction ourselves

    try:
        connection.execute("BEGIN IMMEDIATE")

        # another session may have finished the job while we waited
        rebuild, _ = _needs_update(connection)

        if not rebuild:
            connection.execute("ROLLBACK")
            return None

        columns = [row[1] for row in connection.execute("PRAGMA table_info(timetable)")]

        makeup_expr = "COALESCE(is_makeup, 0)" if "is_makeup" in columns else "0"
        date_expr = "specific_date" if "specific_date" in columns else "NULL"

        before = connection.execute("SELECT COUNT(*) FROM timetable").fetchone()[0]

        connection.execute("DROP TABLE IF EXISTS timetable_new")
        connection.execute(_CREATE_NEW_TABLE)

        connection.execute(
            f"""
            INSERT INTO timetable_new
                (schedule_id, teacher_id, classroom_id, day_of_week,
                 start_time, end_time, is_makeup, specific_date)
            SELECT schedule_id, teacher_id, classroom_id, day_of_week,
                   start_time, end_time, {makeup_expr}, {date_expr}
            FROM timetable
            """
        )

        after = connection.execute("SELECT COUNT(*) FROM timetable_new").fetchone()[0]

        if after != before:
            raise RuntimeError(f"Row count changed ({before} -> {after}); update cancelled.")

        connection.execute("DROP TABLE timetable")
        connection.execute("ALTER TABLE timetable_new RENAME TO timetable")

        for statement in _INDEXES:
            connection.execute(statement)

        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        connection.execute("COMMIT")

    except Exception:
        try:
            connection.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        connection.close()

    return backup


if __name__ == "__main__":
    result = migrate_if_needed()

    if result:
        print(f"Timetable rules updated. Backup saved: {result}")
    else:
        print("Nothing to do - the timetable rules are already up to date.")