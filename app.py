import streamlit as st

from datetime import date, datetime

from theme import apply_theme, avatar_for, LOGO_PATH

from ai_model import (
    understand_request,
    apply_user_date_rules,
    apply_user_time_rules,
    resolve_date_expression
)

from database import (
    get_teachers,
    get_classrooms,
    get_available_classrooms,
    book_makeup_class
)

from assistant_data import (
    START_TIMES,
    END_TIMES,
    next_weekdays,
    add_teaching_hours,
    range_label,
    has_ended,
    valid_class_range,
    check_teacher_availability,
    format_week_schedule,
    format_room_week,
    current_leaves,
    format_leaves,
    current_makeups,
    format_makeups,
    date_label,
)

from chat_engine import ChatState, Reply, respond, clean_clock


# --------------------------------------------------
# PAGE CONFIGURATION
# --------------------------------------------------

st.set_page_config(
    page_title="Kinnaird Campus Assistant",
    page_icon=str(LOGO_PATH) if LOGO_PATH.exists() else "🏫",
    layout="centered",
    initial_sidebar_state="expanded"
)

apply_theme()


# --------------------------------------------------
# CONSTANTS
# --------------------------------------------------

SEARCHING_HTML = (
    '<div class="searching-container">'
    '<span class="searching-text">Searching</span>'
    '<div class="ai-searching-dots">'
    '<span></span><span></span><span></span>'
    '</div>'
    '</div>'
)

WELCOME = (
    "Hi! I can check free classrooms, timetables, classroom status and leaves, "
    "and help you book makeup classes. Type naturally, or use the quick "
    "actions on the left."
)


# --------------------------------------------------
# SESSION STATE
# --------------------------------------------------

if "messages" not in st.session_state:
    st.session_state.messages = []

# The welcome pop-up is shown once per visit
if "welcome_shown" not in st.session_state:
    st.session_state.welcome_shown = False

if "pending_action" not in st.session_state:
    st.session_state.pending_action = None

# Panel started from a sidebar button or by the chat (None when idle)
if "flow" not in st.session_state:
    st.session_state.flow = None

# What the chat is currently working on (day? teacher? ...)
if "chat_ctx" not in st.session_state:
    st.session_state.chat_ctx = {}


# --------------------------------------------------
# HELPERS
# --------------------------------------------------

def add_message(role, content):
    st.session_state.messages.append({"role": role, "content": content})


def add_assistant_message(content):
    add_message("assistant", content)


def start_flow(flow, intent=None):
    st.session_state.pending_action = None
    st.session_state.flow = flow
    st.session_state.chat_ctx = {"intent": intent} if intent else {}


def end_flow():
    st.session_state.flow = None
    st.session_state.chat_ctx = {}
    st.rerun()


def clear_everything():
    st.session_state.messages = []
    st.session_state.pending_action = None
    st.session_state.flow = None
    st.session_state.chat_ctx = {}


def teacher_select(label, key):
    """Searchable teacher list - typing only suggests teachers."""
    teachers = get_teachers()
    names = {t["teacher_id"]: f"{t['teacher_name']} ({t['teacher_id']})" for t in teachers}

    picked = st.selectbox(
        label,
        list(names),
        index=None,
        placeholder="Type to search or pick a teacher",
        format_func=names.get,
        key=key
    )

    return picked, {t["teacher_id"]: t["teacher_name"] for t in teachers}


def process_user_request(user_message):
    ai_result = understand_request(user_message)
    ai_result = apply_user_date_rules(ai_result, user_message)
    ai_result = apply_user_time_rules(ai_result, user_message)
    return ai_result


def _resolve_iso(expression):
    if not expression:
        return None

    try:
        value = resolve_date_expression(expression)
        datetime.strptime(str(value), "%Y-%m-%d")
        return str(value)
    except Exception:
        return None


def llm_fallback(message):
    """Used only when the built-in understanding doesn't recognise a message."""
    try:
        ai = process_user_request(message)
    except Exception:
        return None

    operation = ai.get("operation")

    if operation in ("add_leave", "cancel_leave"):
        return {"intent": "leave_admin"}

    if operation == "check_teacher_schedule":
        return {
            "intent": "timetable",
            "teacher_hint": ai.get("teacher_name"),
            "date": _resolve_iso(ai.get("date_expression")),
        }

    if operation == "check_classroom_availability":
        return {
            "intent": "availability",
            "date": _resolve_iso(ai.get("date_expression")),
            "start": clean_clock(ai.get("start_time")),
            "end": clean_clock(ai.get("end_time")),
        }

    return None


def execute_pending():
    """Save the booking that is waiting for confirmation. Returns the message."""
    action = st.session_state.pending_action

    book_makeup_class(
        action["teacher_id"],
        action["classroom_id"],
        action["date"],
        action["start_time"],
        action["end_time"]
    )

    st.session_state.pending_action = None

    return (
        "### Booking confirmed\n\n"
        f"- **Teacher:** {action['teacher_name']}\n"
        f"- **Classroom:** {action['classroom_id']}\n"
        f"- **Date:** {date_label(action['date'])}\n"
        f"- **Time:** {action['slot_label']}\n\n"
        "The makeup class has been saved."
    )


def make_booking_pending(flow, room):
    st.session_state.pending_action = {
        "operation": "book_classroom",
        "teacher_id": flow["teacher_id"],
        "teacher_name": flow["teacher_name"],
        "classroom_id": room,
        "date": flow["date"],
        "start_time": flow["start_time"],
        "end_time": flow["end_time"],
        "slot_label": flow["slot_label"]
    }

    add_assistant_message(
        "Here is the booking:\n\n"
        f"- **Teacher:** {flow['teacher_name']}\n"
        f"- **Classroom:** {room}\n"
        f"- **Date:** {date_label(flow['date'])}\n"
        f"- **Time:** {flow['slot_label']}\n\n"
        "Reply **yes** to confirm or **no** to cancel, or use the buttons below."
    )


# --------------------------------------------------
# PANELS (opened from the sidebar or by the chat)
# --------------------------------------------------

def flow_check_timetable():
    st.subheader("📅 Check Timetable")

    with st.form("timetable_form"):
        teacher_id, names = teacher_select("Teacher", key="timetable_teacher")
        submitted = st.form_submit_button("Show weekly timetable", width="stretch")

    if st.button("Back", key="timetable_back"):
        end_flow()

    if not submitted:
        return

    if not teacher_id:
        st.error("Please pick a teacher from the list.")
        return

    add_message("user", f"Timetable of {names[teacher_id]}")
    add_assistant_message(format_week_schedule(names[teacher_id], teacher_id))
    end_flow()


def flow_room_status():
    st.subheader("📊 Classroom Status")
    st.write("**Choose a classroom**")

    rooms = get_classrooms()

    if not rooms:
        st.info("There are no classrooms in the database yet.")
    else:
        cols = st.columns(4)

        for index, room in enumerate(rooms):
            if cols[index % 4].button(str(room), key=f"status_room_{room}", width="stretch"):
                add_message("user", f"Status of {room}")
                add_assistant_message(format_room_week(room))
                end_flow()

    if st.button("Back", key="status_back"):
        end_flow()


def booking_step(flow):
    if not flow.get("date"):
        return "day"
    if not flow.get("start_time"):
        return "slot"
    if not flow.get("teacher_id"):
        return "teacher"
    return "room"


def flow_book_classroom():
    flow = st.session_state.flow
    step = booking_step(flow)

    st.subheader("🏛️ Book a Classroom")

    chosen = []
    if flow.get("date"):
        chosen.append(f"**Day:** {date_label(flow['date'])}")
    if flow.get("slot_label"):
        chosen.append(f"**Slot:** {flow['slot_label']}")
    if flow.get("teacher_name"):
        chosen.append(f"**Teacher:** {flow['teacher_name']}")
    if chosen:
        st.markdown("  |  ".join(chosen))

    # ---- STEP 1: DAY (working days only) ----
    if step == "day":
        st.write("**Choose a day**")

        now = datetime.now()
        days = next_weekdays(7, now.date())
        cols = st.columns(len(days))

        for col, day in zip(cols, days):
            label = day.strftime("%a\n%d %b")

            # today is unavailable once the last class of the day has finished
            over = has_ended(day.isoformat(), END_TIMES[-1], now)

            if col.button(
                label, key=f"day_{day.isoformat()}", width="stretch",
                disabled=over, help="No time left today" if over else None
            ):
                flow["date"] = day.isoformat()
                st.rerun()

    # ---- STEP 2: CLASS LENGTH + START TIME ----
    elif step == "slot":
        now = datetime.now()

        st.write("**Class length**")
        hours = st.radio(
            "Class length",
            [1, 2],
            format_func=lambda h: f"{h} hour" + ("s" if h > 1 else ""),
            horizontal=True,
            key="book_length",
            label_visibility="collapsed"
        )

        st.write("**Choose a time**")

        # only times that work for this length are shown; finished ones are greyed out
        options = []

        for start in START_TIMES:
            end = add_teaching_hours(start, hours)

            if end and end in END_TIMES and valid_class_range(start, end, False)[0]:
                options.append((start, end))

        cols = st.columns(4)
        choices = 0

        for i, (start, end) in enumerate(options):
            finished = has_ended(flow["date"], end, now)
            label = range_label(start, end)

            if not finished:
                choices += 1

            if cols[i % 4].button(
                label, key=f"slot_{start}_{hours}", width="stretch",
                disabled=finished,
                help="This time has already finished today" if finished else None
            ):
                flow["start_time"] = start
                flow["end_time"] = end
                flow["slot_label"] = label
                st.rerun()

        if choices == 0:
            st.info("Nothing is left for this length today. Try a shorter class or another day.")

    # ---- STEP 3: TEACHER ----
    elif step == "teacher":
        with st.form("book_teacher_form"):
            teacher_id, names = teacher_select("Teacher", key="book_teacher")
            submitted = st.form_submit_button("Check availability", width="stretch")

        if submitted:
            if not teacher_id:
                st.error("Please pick a teacher from the list.")
            else:
                is_free, reason = check_teacher_availability(
                    teacher_id, flow["date"], flow["start_time"], flow["end_time"]
                )

                if not is_free:
                    st.error(
                        f"{names[teacher_id]} {reason}. "
                        "Try another teacher, or use Start over to choose a different day or slot."
                    )
                else:
                    flow["teacher_id"] = teacher_id
                    flow["teacher_name"] = names[teacher_id]
                    st.rerun()

    # ---- STEP 4: ROOM ----
    elif step == "room":
        st.success(f"{flow['teacher_name']} is available for this slot.")
        st.write("**Choose a room**")

        rooms = get_available_classrooms(
            flow["date"], flow["start_time"], flow["end_time"]
        )

        if not rooms:
            st.warning("No classrooms are free in this slot. Please pick a different slot.")
        else:
            cols = st.columns(4)

            for i, room in enumerate(rooms):
                if cols[i % 4].button(str(room), key=f"room_{room}", width="stretch"):
                    make_booking_pending(flow, room)
                    end_flow()

    # ---- Navigation ----
    nav1, nav2 = st.columns(2)

    with nav1:
        if step != "day" and st.button("Start over", key="book_restart"):
            st.session_state.flow = {"type": "book_classroom"}
            st.session_state.chat_ctx = {"intent": "book"}
            st.rerun()

    with nav2:
        if st.button("Cancel booking", key="book_cancel"):
            end_flow()


def render_flow():
    flow = st.session_state.flow

    if not flow:
        return

    with st.container(border=True, key="flow_panel"):

        if flow["type"] == "check_timetable":
            flow_check_timetable()
        elif flow["type"] == "room_status":
            flow_room_status()
        elif flow["type"] == "book_classroom":
            flow_book_classroom()


# --------------------------------------------------
# DISPLAY CHAT HISTORY
# --------------------------------------------------

for history_message in st.session_state.messages:

    with st.chat_message(
        history_message["role"],
        avatar=avatar_for(history_message["role"])
    ):
        st.markdown(history_message["content"])


# --------------------------------------------------
# USER INPUT
#
# The message appears straight away, then a "Searching" bubble is
# replaced by the answer.
# --------------------------------------------------

user_message = st.chat_input("Ask about classrooms, timetables or leaves...")

if user_message:

    add_message("user", user_message)

    with st.chat_message("user", avatar=avatar_for("user")):
        st.markdown(user_message)

    with st.chat_message("assistant", avatar=avatar_for("assistant")):

        placeholder = st.empty()
        placeholder.markdown(SEARCHING_HTML, unsafe_allow_html=True)

        state = ChatState(
            ctx=st.session_state.chat_ctx,
            flow=st.session_state.flow,
            pending=st.session_state.pending_action
        )

        try:
            reply = respond(user_message, state, llm_fallback=llm_fallback)
        except Exception as error:
            reply = Reply(f"Sorry, something went wrong while handling that: {error}")

        st.session_state.chat_ctx = state.ctx
        st.session_state.flow = state.flow
        st.session_state.pending_action = state.pending

        if reply.action == "clear_chat":
            clear_everything()
            st.rerun()

        elif reply.action == "confirm_pending":
            try:
                response = execute_pending()
            except Exception as error:
                st.session_state.pending_action = None
                response = f"I couldn't complete that booking: {error}"

        elif reply.action == "cancel_pending":
            st.session_state.pending_action = None
            response = "Okay, I've cancelled that booking. Nothing was saved."

        else:
            response = reply.text

        # Replace "Searching" with the answer
        placeholder.markdown(response)

    add_assistant_message(response)


# --------------------------------------------------
# PANEL
# --------------------------------------------------

render_flow()


# --------------------------------------------------
# CONFIRMATION PANEL (makeup booking)
# --------------------------------------------------

if st.session_state.pending_action:

    with st.container(border=True, key="confirm_panel"):

        action = st.session_state.pending_action

        st.subheader("Confirm Booking")

        st.info(
            f"Book room **{action['classroom_id']}** for "
            f"**{action['teacher_name']}** on **{date_label(action['date'])}** "
            f"({action['slot_label']})?"
        )

        col1, col2 = st.columns(2)

        with col1:

            if st.button("Confirm", width="stretch"):

                try:
                    add_assistant_message(execute_pending())
                    st.rerun()

                except Exception as error:
                    st.error(f"Booking failed: {error}")

        with col2:

            if st.button("Cancel", width="stretch"):

                add_assistant_message("The booking was cancelled. Nothing was saved.")
                st.session_state.pending_action = None
                st.rerun()


# --------------------------------------------------
# SIDEBAR
# --------------------------------------------------

with st.sidebar:

    st.header("Quick Actions")

    if st.button("📅 Check Timetable", width="stretch"):
        start_flow({"type": "check_timetable"})
        st.rerun()

    if st.button("📋 Show Leaves", width="stretch"):
        add_message("user", "Show leaves")
        add_assistant_message(
            format_leaves(current_leaves(), empty="There are no current or upcoming leaves.")
        )
        st.session_state.flow = None
        st.session_state.chat_ctx = {}
        st.rerun()

    if st.button("🗓️ Show Makeup Classes", width="stretch"):
        add_message("user", "Show makeup classes")
        add_assistant_message(format_makeups(current_makeups()))
        st.session_state.flow = None
        st.session_state.chat_ctx = {}
        st.rerun()

    if st.button("🏛️ Book a Classroom", width="stretch"):
        start_flow({"type": "book_classroom"}, intent="book")
        st.rerun()

    if st.button("📊 Show Classroom Status", width="stretch"):
        start_flow({"type": "room_status"}, intent="room_status")
        st.rerun()

    if st.button("🗑️ Clear Chat", width="stretch"):
        clear_everything()
        st.rerun()

    st.divider()

    try:
        st.page_link("pages/Admin.py", label="🔒 Admin Panel")
    except Exception:
        st.caption(
            "Admin page not found. Put Admin.py inside a folder named "
            "'pages' next to app.py, then restart the app."
        )


# --------------------------------------------------
# WELCOME POP-UP (once per visit)
# --------------------------------------------------

def show_welcome():
    dialog = getattr(st, "dialog", None)

    if dialog is None:               
        st.toast(WELCOME)
        return

    @dialog("Welcome")
    def _welcome():
        st.write(WELCOME)

        if st.button("Get started", width="stretch", key="welcome_ok"):
            st.rerun()

    _welcome()


if not st.session_state.welcome_shown:
    st.session_state.welcome_shown = True
    show_welcome()