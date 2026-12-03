import streamlit as st
import pandas as pd

from datetime import date, datetime

from theme import apply_theme, LOGO_PATH, ADMIN_BACKGROUND_PATH
from admin_auth import require_login, logout, current_user
import admin_database as db


# --------------------------------------------------
# PAGE
# --------------------------------------------------

st.set_page_config(
    page_title="Admin - Kinnaird Campus Assistant",
    page_icon=str(LOGO_PATH) if LOGO_PATH.exists() else "🔒",
    layout="wide",
    initial_sidebar_state="expanded"
)

apply_theme(title="Admin Panel", max_width=1150, background_path=ADMIN_BACKGROUND_PATH)

if not require_login():
    st.stop()


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def flash(kind, message):
    st.session_state["admin_flash"] = (kind, message)


def show_flash():
    stored = st.session_state.pop("admin_flash", None)

    if stored:
        kind, message = stored
        getattr(st, kind)(message)


def run_action(function, success_message, *args):
    """Run a database action; on success show a message and refresh."""
    try:
        function(*args)
    except Exception as error:
        st.error(str(error))
        return

    flash("success", success_message)
    st.rerun()


def dmy(value):
    """'2026-11-09' -> '09/11/2026' (day / month / year)."""
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return str(value)


def pick_dates(label, key):
    """Calendar with nothing pre-selected. Returns (start, end) ISO strings or None."""
    picked = st.date_input(label, value=(), key=key, format="DD/MM/YYYY")

    if not picked:
        return None

    if isinstance(picked, (tuple, list)):
        start, end = picked[0], picked[-1]
    else:
        start = end = picked

    return start.isoformat(), end.isoformat()


def leave_status(start, end):
    today = date.today().isoformat()

    if end < today:
        return "Past"

    if start > today:
        return "Upcoming"

    return "Ongoing"


def show_table(rows, columns):
    """rows: list of dicts, columns: {db_key: 'Heading'}"""
    if not rows:
        st.info("Nothing here yet.")
        return

    frame = pd.DataFrame(rows)[list(columns)].rename(columns=columns)
    st.dataframe(frame, hide_index=True, width="stretch")


def time_select(label, options, key, current=None):
    """Dropdown of the allowed class times (shown as 8:00 AM, 1:30 PM ...)."""
    choices = list(options)

    # keep an older, non-standard time selectable so it isn't silently changed
    if current and current not in choices:
        choices.insert(0, current)

    index = choices.index(current) if current in choices else 0

    return st.selectbox(
        label, choices, index=index,
        format_func=db.time_label, key=key
    )


def teacher_select(label, teachers, key):
    """Searchable list that only ever suggests teachers."""
    names = {t["teacher_id"]: f"{t['teacher_name']} ({t['teacher_id']})" for t in teachers}

    picked = st.selectbox(
        label,
        list(names),
        index=None,
        placeholder="Type to search or pick a teacher",
        format_func=names.get,
        key=key
    )

    return picked, names


def room_select(label, rooms, key):
    """Searchable list that only ever suggests classrooms."""
    return st.selectbox(
        label,
        rooms,
        index=None,
        placeholder="Type to search or pick a classroom",
        key=key
    )


# --------------------------------------------------
# SIDEBAR
# --------------------------------------------------

SECTIONS = [
    ("add_leave", "➕ Add a Leave"),
    ("remove_leave", "➖ Remove a Leave"),
    ("cancel_makeup", "🗓️ Cancel a Makeup Class"),
    ("timetable", "✏️ Edit Timetable"),
    ("import", "📁 Import / Export"),
    ("semester", "💾 Semester & Backups"),
]

if "admin_section" not in st.session_state:
    st.session_state["admin_section"] = SECTIONS[0][0]

with st.sidebar:

    st.header("Admin Actions")
    st.caption(f"Signed in as **{current_user()}**")

    for section_key, section_label in SECTIONS:

        is_open = st.session_state["admin_section"] == section_key

        if st.button(
            section_label,
            key=f"admin_nav_{section_key}",
            width="stretch",
            type="primary" if is_open else "secondary"
        ):
            st.session_state["admin_section"] = section_key
            st.rerun()

    st.divider()

    if st.button("🚪 Logout", width="stretch"):
        logout()


# --------------------------------------------------
# ADD A LEAVE
# --------------------------------------------------

def section_add_leave():

    teachers = db.list_teachers_with_usage()

    if not teachers:
        st.info("Add a teacher first (Edit Timetable, then Teachers).")
        return

    teacher_id, names = teacher_select("Teacher", teachers, key="leave_teacher")

    period = pick_dates("Leave date", key="leave_dates")

    if st.button("Add leave", key="add_leave_btn"):

        if not teacher_id:
            st.error("Please pick a teacher from the list.")
        elif period is None:
            st.error("Please pick a leave date.")
        else:
            run_action(db.add_leave, "Leave added.", teacher_id, period[0], period[1])

    # what is already booked, for reference
    today = date.today().isoformat()
    upcoming = [
        {
            "teacher": leave["teacher_name"] or leave["teacher_id"],
            "start_date": dmy(leave["start_date"]),
            "end_date": dmy(leave["end_date"]),
            "status": leave_status(leave["start_date"], leave["end_date"]),
        }
        for leave in db.get_all_leaves()
        if leave["end_date"] >= today
    ]

    if upcoming:
        st.markdown("##### Current and upcoming leaves")

        show_table(upcoming, {
            "teacher": "Teacher",
            "start_date": "From",
            "end_date": "To",
            "status": "Status",
        })


# --------------------------------------------------
# REMOVE A LEAVE
# --------------------------------------------------

def section_remove_leave():

    today = date.today().isoformat()

    leaves = [leave for leave in db.get_all_leaves() if leave["end_date"] >= today]
    leaves.sort(key=lambda leave: (leave["start_date"], leave["leave_id"]))

    if not leaves:
        st.info("There are no current or upcoming leaves to remove.")
    else:
        st.write("**Select the leave you want to remove**")

        for leave in leaves:

            start, end = leave["start_date"], leave["end_date"]
            period = dmy(start) if start == end else f"{dmy(start)} → {dmy(end)}"

            if start <= today <= end:
                period += "  (ongoing)"

            info_col, button_col = st.columns([4, 1])

            info_col.markdown(
                f"**{leave['teacher_name'] or leave['teacher_id']}** — {period}  \n"
                f"Leave ID: {leave['leave_id']}"
            )

            if button_col.button(
                "Remove",
                key=f"remove_leave_{leave['leave_id']}",
                width="stretch"
            ):
                st.session_state["leave_to_remove"] = leave["leave_id"]
                st.rerun()

    # ---- confirmation ----
    target = st.session_state.get("leave_to_remove")

    if target is not None:

        record = next((leave for leave in leaves if leave["leave_id"] == target), None)

        if record is None:
            st.session_state.pop("leave_to_remove", None)
        else:
            st.warning(
                f"Remove the leave of **{record['teacher_name'] or record['teacher_id']}** "
                f"({dmy(record['start_date'])} to {dmy(record['end_date'])})?"
            )

            confirm_col, cancel_col = st.columns(2)

            if confirm_col.button("Confirm removal", width="stretch", key="confirm_remove_leave"):
                st.session_state.pop("leave_to_remove", None)
                run_action(db.delete_leave, "Leave removed.", target)

            if cancel_col.button("Keep it", width="stretch", key="cancel_remove_leave"):
                st.session_state.pop("leave_to_remove", None)
                st.rerun()

    # ---- old leaves ----
    past = db.count_past_leaves()

    if past:
        st.markdown("##### Old leaves")
        st.caption(f"{past} leave record(s) have already finished.")

        if st.button(f"Delete all {past} past leave(s)", key="delete_past_leaves"):
            run_action(db.delete_past_leaves, "Past leaves deleted.")


# --------------------------------------------------
# CANCEL A MAKEUP CLASS
# --------------------------------------------------

def section_cancel_makeup():

    makeups = db.get_current_makeups()

    if not makeups:
        st.info("There are no ongoing or upcoming makeup classes to cancel.")
    else:
        st.write("**Select the makeup class you want to cancel**")

        for makeup in makeups:

            when = (
                f"{dmy(makeup['specific_date'])}, "
                f"{db.time_label(makeup['start_time'])} – {db.time_label(makeup['end_time'])}"
            )

            info_col, button_col = st.columns([4, 1])

            info_col.markdown(
                f"**{makeup['teacher_name'] or makeup['teacher_id']}** — {when}  \n"
                f"{makeup['classroom_id']} · {makeup['status']}"
            )

            if button_col.button(
                "Cancel",
                key=f"cancel_makeup_{makeup['schedule_id']}",
                width="stretch"
            ):
                st.session_state["makeup_to_cancel"] = makeup["schedule_id"]
                st.rerun()

    # ---- confirmation ----
    target = st.session_state.get("makeup_to_cancel")

    if target is not None:

        record = next((m for m in makeups if m["schedule_id"] == target), None)

        if record is None:
            st.session_state.pop("makeup_to_cancel", None)
        else:
            st.warning(
                f"Cancel the makeup class of **{record['teacher_name'] or record['teacher_id']}** "
                f"on {dmy(record['specific_date'])} "
                f"({db.time_label(record['start_time'])} – {db.time_label(record['end_time'])}, "
                f"{record['classroom_id']})?"
            )

            confirm_col, keep_col = st.columns(2)

            if confirm_col.button("Confirm cancellation", width="stretch", key="confirm_cancel_makeup"):
                st.session_state.pop("makeup_to_cancel", None)
                run_action(db.delete_class, "Makeup class cancelled.", target)

            if keep_col.button("Keep it", width="stretch", key="keep_makeup"):
                st.session_state.pop("makeup_to_cancel", None)
                st.rerun()

    # ---- finished ones ----
    past = db.count_past_makeup_classes()

    if past:
        st.markdown("##### Finished makeup classes")
        st.caption(f"{past} makeup class(es) have already finished.")

        if st.button(f"Delete all {past} finished makeup class(es)", key="delete_past_makeups_cm"):
            run_action(db.delete_past_makeup_classes, "Finished makeup classes deleted.")


# --------------------------------------------------
# EDIT TIMETABLE
# --------------------------------------------------

def tab_classes():

    teachers = db.list_teachers_with_usage()
    rooms = [room["classroom_id"] for room in db.list_classrooms_with_usage()]

    if not teachers or not rooms:
        st.info("Add at least one teacher and one classroom first (see the Teachers and Classrooms tabs).")
        return

    teacher_labels = {t["teacher_id"]: f"{t['teacher_name']} ({t['teacher_id']})" for t in teachers}

    # ---------- filters + table ----------
    st.markdown("##### Regular weekly classes")

    col1, col2, col3 = st.columns(3)

    teacher_filter = col1.selectbox(
        "Teacher",
        ["All"] + list(teacher_labels),
        format_func=lambda v: "All teachers" if v == "All" else teacher_labels[v],
        key="tt_filter_teacher"
    )

    room_filter = col2.selectbox(
        "Classroom",
        ["All"] + rooms,
        format_func=lambda v: "All classrooms" if v == "All" else v,
        key="tt_filter_room"
    )

    day_filter = col3.selectbox(
        "Day",
        ["All"] + db.DAYS,
        format_func=lambda v: "All days" if v == "All" else v,
        key="tt_filter_day"
    )

    classes = db.get_regular_classes(
        None if teacher_filter == "All" else teacher_filter,
        None if room_filter == "All" else room_filter,
        None if day_filter == "All" else day_filter
    )

    st.caption(f"{len(classes)} class(es)")

    show_table(classes, {
        "schedule_id": "ID",
        "teacher_name": "Teacher",
        "classroom_id": "Classroom",
        "day_of_week": "Day",
        "start_time": "Start",
        "end_time": "End",
    })

    # ---------- add ----------
    st.markdown("##### Add a class")

    with st.form("add_class_form", clear_on_submit=True):
        col1, col2, col3 = st.columns(3)

        with col1:
            new_teacher, _ = teacher_select("Teacher", teachers, key="add_class_teacher")

        with col2:
            new_room = room_select("Classroom", rooms, key="add_class_room")

        new_day = col3.selectbox("Day", db.DAYS, key="add_class_day")

        col4, col5 = st.columns(2)

        with col4:
            new_start = time_select("Start time", db.START_TIMES, key="add_class_start")

        with col5:
            new_end = time_select("End time", db.END_TIMES, key="add_class_end")

        if st.form_submit_button("Add class", width="stretch"):
            if not new_teacher or not new_room:
                st.error("Please pick a teacher and a classroom from the lists.")
            else:
                run_action(
                    db.add_class, "Class added.",
                    new_teacher, new_room, new_day, new_start, new_end
                )

    # ---------- edit / delete ----------
    if classes:
        st.markdown("##### Edit or delete a class")

        class_labels = {
            c["schedule_id"]: (
                f"#{c['schedule_id']} - {c['teacher_name']} - {c['day_of_week']} "
                f"{c['start_time']}-{c['end_time']} - {c['classroom_id']}"
            )
            for c in classes
        }

        sid = st.selectbox(
            "Class", list(class_labels),
            format_func=class_labels.get, key="edit_class_pick"
        )

        current = next(c for c in classes if c["schedule_id"] == sid)

        col1, col2, col3 = st.columns(3)

        teacher_ids = list(teacher_labels)
        edit_teacher = col1.selectbox(
            "Teacher", teacher_ids,
            index=teacher_ids.index(current["teacher_id"]) if current["teacher_id"] in teacher_ids else 0,
            format_func=teacher_labels.get, key=f"edit_teacher_{sid}"
        )

        edit_room = col2.selectbox(
            "Classroom", rooms,
            index=rooms.index(current["classroom_id"]) if current["classroom_id"] in rooms else 0,
            key=f"edit_room_{sid}"
        )

        edit_day = col3.selectbox(
            "Day", db.DAYS,
            index=db.DAYS.index(current["day_of_week"]) if current["day_of_week"] in db.DAYS else 0,
            key=f"edit_day_{sid}"
        )

        col4, col5 = st.columns(2)

        with col4:
            edit_start = time_select(
                "Start time", db.START_TIMES,
                key=f"edit_start_{sid}", current=current["start_time"]
            )

        with col5:
            edit_end = time_select(
                "End time", db.END_TIMES,
                key=f"edit_end_{sid}", current=current["end_time"]
            )

        save_col, delete_col = st.columns(2)

        if save_col.button("Save changes", width="stretch", key="save_class"):
            run_action(
                db.update_class, "Class updated.",
                sid, edit_teacher, edit_room, edit_day,
                edit_start, edit_end
            )

        if delete_col.button("Delete this class", width="stretch", key="delete_class"):
            run_action(db.delete_class, "Class deleted.", sid)

    # ---------- makeup ----------
    st.markdown("##### Makeup classes")

    makeups = db.get_makeup_classes()

    show_table(makeups, {
        "schedule_id": "ID",
        "teacher_name": "Teacher",
        "classroom_id": "Classroom",
        "specific_date": "Date",
        "start_time": "Start",
        "end_time": "End",
    })

    if makeups:
        makeup_labels = {
            m["schedule_id"]: (
                f"#{m['schedule_id']} - {m['teacher_name']} - {m['specific_date']} "
                f"{m['start_time']}-{m['end_time']} - {m['classroom_id']}"
            )
            for m in makeups
        }

        makeup_id = st.selectbox(
            "Makeup class", list(makeup_labels),
            format_func=makeup_labels.get, key="makeup_pick"
        )

        if st.button("Delete this makeup class", key="delete_makeup"):
            run_action(db.delete_class, "Makeup class deleted.", makeup_id)

        past = db.count_past_makeup_classes()

        if past:
            if st.button(f"Delete all {past} past makeup class(es)", key="delete_past_makeups"):
                run_action(db.delete_past_makeup_classes, "Past makeup classes deleted.")


def tab_teachers():

    teachers = db.list_teachers_with_usage()

    show_table(teachers, {
        "teacher_id": "ID",
        "teacher_name": "Name",
        "regular_classes": "Regular classes",
        "makeup_classes": "Makeup classes",
        "leaves": "Leaves",
    })

    st.markdown("##### Add a teacher")

    with st.form("add_teacher_form", clear_on_submit=True):
        col1, col2 = st.columns(2)
        teacher_id = col1.text_input("Teacher ID", autocomplete="off")
        teacher_name = col2.text_input("Teacher name", autocomplete="off")

        if st.form_submit_button("Add teacher", width="stretch"):
            run_action(db.add_teacher, "Teacher added.", teacher_id, teacher_name)

    if not teachers:
        return

    st.markdown("##### Edit or remove a teacher")

    labels = {t["teacher_id"]: f"{t['teacher_name']} ({t['teacher_id']})" for t in teachers}

    selected = st.selectbox(
        "Teacher",
        list(labels),
        format_func=labels.get,
        key="teacher_pick"
    )

    current = next(t for t in teachers if t["teacher_id"] == selected)

    new_name = st.text_input(
        "Name",
        value=current["teacher_name"],
        key=f"teacher_name_{selected}",
        autocomplete="off"
    )

    if st.button("Save name", key="save_teacher_name"):
        run_action(db.rename_teacher, "Teacher updated.", selected, new_name)

    attached = (
        current["regular_classes"] + current["makeup_classes"] + current["leaves"]
    )

    if attached:
        st.warning(
            f"Removing this teacher also deletes their "
            f"{current['regular_classes']} regular class(es), "
            f"{current['makeup_classes']} makeup class(es) and "
            f"{current['leaves']} leave record(s)."
        )

    confirm = st.checkbox(
        "I understand - remove this teacher",
        key=f"confirm_delete_teacher_{selected}"
    )

    if st.button("Remove teacher", disabled=not confirm, key="delete_teacher"):
        run_action(db.delete_teacher, "Teacher removed.", selected)


def tab_classrooms():

    rooms = db.list_classrooms_with_usage()

    show_table(rooms, {
        "classroom_id": "Classroom",
        "regular_classes": "Regular classes",
        "makeup_classes": "Makeup classes",
    })

    st.markdown("##### Add a classroom")

    with st.form("add_room_form", clear_on_submit=True):
        room_id = st.text_input("Classroom ID (for example LC-101)", autocomplete="off")

        if st.form_submit_button("Add classroom", width="stretch"):
            run_action(db.add_classroom, "Classroom added.", room_id)

    if not rooms:
        return

    st.markdown("##### Rename or remove a classroom")

    selected = st.selectbox(
        "Classroom",
        [room["classroom_id"] for room in rooms],
        key="room_pick"
    )

    current = next(room for room in rooms if room["classroom_id"] == selected)

    new_id = st.text_input(
        "Classroom ID", value=selected, key=f"room_id_{selected}", autocomplete="off"
    )

    if st.button("Save ID", key="save_room_id"):
        run_action(db.rename_classroom, "Classroom updated.", selected, new_id)

    attached = current["regular_classes"] + current["makeup_classes"]

    if attached:
        st.warning(
            f"Removing this classroom also deletes the "
            f"{current['regular_classes']} regular and "
            f"{current['makeup_classes']} makeup class(es) held in it."
        )

    confirm = st.checkbox(
        "I understand - remove this classroom",
        key=f"confirm_delete_room_{selected}"
    )

    if st.button("Remove classroom", disabled=not confirm, key="delete_room"):
        run_action(db.delete_classroom, "Classroom removed.", selected)


def section_timetable():

    classes_tab, teachers_tab, rooms_tab = st.tabs(["Classes", "Teachers", "Classrooms"])

    with classes_tab:
        tab_classes()

    with teachers_tab:
        tab_teachers()

    with rooms_tab:
        tab_classrooms()


# --------------------------------------------------
# IMPORT / EXPORT
# --------------------------------------------------

def section_import():

    st.markdown("##### Download current data")
    st.caption("These files use the same columns as the import, so they double as templates.")

    col1, col2, col3 = st.columns(3)

    col1.download_button(
        "Timetable (CSV)", db.export_timetable_csv(),
        file_name="timetable.csv", mime="text/csv", width="stretch"
    )
    col2.download_button(
        "Teachers (CSV)", db.export_teachers_csv(),
        file_name="teachers.csv", mime="text/csv", width="stretch"
    )
    col3.download_button(
        "Classrooms (CSV)", db.export_classrooms_csv(),
        file_name="classrooms.csv", mime="text/csv", width="stretch"
    )

    st.markdown("##### Import from a file")
    st.caption(
        "Import teachers and classrooms first, then the timetable. "
        "Everything is checked before anything is saved, and a backup is "
        "made automatically before the import."
    )

    dataset = st.selectbox(
        "What are you importing?",
        ["Teachers", "Classrooms", "Timetable"],
        index=2,
        key="import_dataset"
    )

    templates = {
        "Teachers": (db.TEACHERS_TEMPLATE, "teachers_template.csv"),
        "Classrooms": (db.CLASSROOMS_TEMPLATE, "classrooms_template.csv"),
        "Timetable": (db.TIMETABLE_TEMPLATE, "timetable_template.csv"),
    }

    template_text, template_name = templates[dataset]

    st.download_button(
        "Blank template", template_text.encode("utf-8"),
        file_name=template_name, mime="text/csv", key="template_download"
    )

    counter = st.session_state.get("import_counter", 0)

    uploaded = st.file_uploader(
        "Upload a CSV or Excel (.xlsx) file",
        type=["csv", "xlsx"],
        key=f"import_file_{counter}"
    )

    if uploaded is None:
        return

    try:
        frame = db.read_upload(uploaded)
    except Exception as error:
        st.error(f"Couldn't read that file: {error}")
        return

    replace = False

    if dataset == "Timetable":
        mode = st.radio(
            "How should it be imported?",
            [
                "Replace the current regular timetable",
                "Add to the current timetable",
            ],
            key="import_mode"
        )
        replace = mode.startswith("Replace")
        rows, errors = db.validate_timetable_import(frame, replace)

    elif dataset == "Teachers":
        rows, errors = db.validate_teachers_import(frame)

    else:
        rows, errors = db.validate_classrooms_import(frame)

    if errors:
        st.error(f"{len(errors)} problem(s) found - nothing was imported. Fix the file and upload it again.")
        st.markdown("\n".join(f"- {message}" for message in errors[:50]))

        if len(errors) > 50:
            st.caption(f"...and {len(errors) - 50} more.")

        return

    st.success(f"{len(rows)} row(s) checked and ready to import.")
    st.dataframe(pd.DataFrame(rows).head(100), hide_index=True, width="stretch")

    if replace:
        st.warning(
            "This deletes all current regular classes first "
            "(makeup classes are kept)."
        )

    if st.button("Import now", key="import_now"):

        try:
            if dataset == "Timetable":
                count = db.apply_timetable_import(rows, replace)
                message = f"Imported {count} class(es)."

            elif dataset == "Teachers":
                added, updated = db.apply_teachers_import(rows)
                message = f"Teachers imported: {added} added, {updated} updated."

            else:
                added, skipped = db.apply_classrooms_import(rows)
                message = f"Classrooms imported: {added} added, {skipped} already existed."

        except Exception as error:
            st.error(f"Import failed, nothing was changed: {error}")
            return

        st.session_state["import_counter"] = counter + 1
        flash("success", message)
        st.rerun()


# --------------------------------------------------
# SEMESTER & BACKUPS
# --------------------------------------------------

def section_semester():

    st.markdown("##### Backups")

    if st.button("Back up the database now", key="backup_now"):
        run_action(db.backup_database, "Backup saved.")

    backups = db.list_backups()

    if backups:
        st.caption(f"Latest backups (saved in `{db.BACKUP_DIR}`)")

        for path in backups:
            col1, col2 = st.columns([3, 1])
            col1.write(path.name)
            col2.download_button(
                "Download", path.read_bytes(),
                file_name=path.name, mime="application/octet-stream",
                key=f"download_{path.name}", width="stretch"
            )

        st.caption(
            "To restore a backup, close the app and replace "
            "`classroom_database.db` with the backup file (renamed)."
        )
    else:
        st.info("No backups yet.")

    st.markdown("##### Start a new semester")
    st.caption(
        "Pick what to clear. A backup is saved automatically first. "
        "Teachers and classrooms are kept unless you tick them."
    )

    clear_regular = st.checkbox("Regular weekly timetable", value=True, key="reset_regular")
    clear_makeup = st.checkbox("Makeup classes", value=True, key="reset_makeup")
    clear_leaves = st.checkbox("Leave records", value=True, key="reset_leaves")
    clear_teachers = st.checkbox(
        "Teachers (also removes their classes and leaves)", value=False, key="reset_teachers"
    )
    clear_rooms = st.checkbox(
        "Classrooms (also removes the classes held in them)", value=False, key="reset_rooms"
    )

    typed = st.text_input("Type RESET to confirm", key="reset_confirm", autocomplete="off")

    nothing_chosen = not any(
        [clear_regular, clear_makeup, clear_leaves, clear_teachers, clear_rooms]
    )

    if st.button(
        "Clear the selected data",
        disabled=(typed.strip() != "RESET" or nothing_chosen),
        key="reset_button"
    ):
        try:
            path, deleted = db.reset_semester(
                clear_regular, clear_makeup, clear_leaves, clear_teachers, clear_rooms
            )
        except Exception as error:
            st.error(f"Reset failed, nothing was changed: {error}")
            return

        summary = ", ".join(f"{count} {name}" for name, count in deleted.items())
        flash("success", f"Cleared {summary}. Backup saved as {path.name}.")
        st.rerun()


# --------------------------------------------------
# LAYOUT
# --------------------------------------------------

SECTION_RENDERERS = {
    "add_leave": section_add_leave,
    "remove_leave": section_remove_leave,
    "cancel_makeup": section_cancel_makeup,
    "timetable": section_timetable,
    "import": section_import,
    "semester": section_semester,
}

SECTION_LABELS = dict(SECTIONS)

with st.container(border=True, key="admin_panel"):

    show_flash()

    open_section = st.session_state["admin_section"]

    st.subheader(SECTION_LABELS[open_section])

    SECTION_RENDERERS[open_section]()