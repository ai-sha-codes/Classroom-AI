"""
The assistant's conversation engine.

It understands typed requests, remembers what it still needs to ask
(teacher? day? time?), copes with spelling mistakes in names, titles
("Ms", "miss", "ma'am", "professor"...) and short month names ("nov"),
and handles follow-up questions ("what about tomorrow?").

Nothing in here uses Streamlit. app.py passes in a ChatState, gets a
Reply back, and applies it.
"""

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from typing import Optional

from database import (
    get_teachers,
    get_classrooms,
    get_teacher_schedule,
    get_available_classrooms,
)

from assistant_data import (
    TIME_SLOTS,
    check_teacher_availability,
    format_schedule,
    format_week_schedule,
    format_room_week,
    current_leaves,
    leaves_on,
    format_leaves,
    get_week_monday,
    slot_label_for,
    date_label,
    START_TIMES,
    END_TIMES,
    valid_class_range,
    range_label,
    add_teaching_hours,
    teaching_hours,
    has_ended,
    current_makeups,
    format_makeups,
)


# ==================================================
# STATE / REPLY
# ==================================================

@dataclass
class ChatState:
    ctx: dict = field(default_factory=dict)       # what the chat is working on
    flow: Optional[dict] = None                   # booking / room-status panel
    pending: Optional[dict] = None                # booking waiting for "yes"
    now: Optional[datetime] = None                # the current date and time


@dataclass
class Reply:
    text: str
    action: Optional[str] = None   # "clear_chat" | "confirm_pending" | "cancel_pending"


# ==================================================
# WORD LISTS
# ==================================================

HONORIFICS = {
    "ms", "miss", "mrs", "mr", "madam", "madame", "mam", "maam",
    "sir", "teacher", "prof", "professor", "dr", "doctor",
}

MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

MONTH_NAMES = {
    1: "January", 2: "February", 3: "March", 4: "April", 5: "May", 6: "June",
    7: "July", 8: "August", 9: "September", 10: "October", 11: "November", 12: "December",
}

WEEKDAYS = {
    "monday": 0, "mon": 0, "tuesday": 1, "tue": 1, "tues": 1,
    "wednesday": 2, "wed": 2, "thursday": 3, "thu": 3, "thur": 3, "thurs": 3,
    "friday": 4, "fri": 4, "saturday": 5, "sat": 5, "sunday": 6, "sun": 6,
}

MONTH_PATTERN = "|".join(sorted(MONTHS, key=len, reverse=True))
WEEKDAY_PATTERN = "|".join(sorted(WEEKDAYS, key=len, reverse=True))

# Words that are never part of a person's name.
STOP = set("""
a an the of for to from in on at by with and or but if then than so as is are was were be been am
i me my we our you your he she her his hers their them they it its this that these those there here
show give tell check see view display get find list need want would like could can will shall may might
please pls plz kindly hey hi hello yes no ok okay yeah yep nope thanks thank
timetable time table schedule schedules routine classes class lecture lectures period periods
today tomorrow tomorow tommorow tmrw tmr tonight yesterday day days week weeks weekly month
morning afternoon evening night noon am pm
free busy available availability empty vacant occupied taken booked status
room rooms classroom classrooms lc hall
leave leaves holiday absent
book reserve allot allocate assign arrange organise organize makeup make up replacement slot slots
what whats when where who whom which how why
do does did done have has had having
about also again another other same one first second third next last this coming
mean meant name called teacher
any all every some
now just really very much more
""".split())

SLOT_ORDINALS = {
    "first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3,
    "fourth": 4, "4th": 4, "fifth": 5, "5th": 5, "sixth": 6, "6th": 6,
    "seventh": 7, "7th": 7, "eighth": 8, "8th": 8,
}

YES_WORDS = {
    "yes", "yeah", "yep", "yup", "y", "ya", "yea", "haan", "han", "ji",
    "correct", "right", "exactly", "ok", "okay", "sure", "confirm",
    "confirmed", "affirmative", "approve", "approved", "proceed",
}

NO_WORDS = {
    "no", "nope", "nah", "n", "cancel", "wrong", "stop", "negative",
    "dont", "never", "nahi", "nai",
}


# ==================================================
# TEXT NORMALISING
# ==================================================

def normalize(text):
    """Lower-case, tidy punctuation, understand ma'am / ms. etc."""
    t = str(text).lower().replace("’", "'").replace("`", "'")
    t = t.replace("–", "-").replace("—", "-")
    t = re.sub(r"\bma'?a?m\b", "maam", t)
    t = re.sub(r"[^a-z0-9\s:/\.\-]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def words(text):
    return re.findall(r"[a-z]+", text)


def expand_months(text):
    """'12 nov' -> '12 November' (used before handing text to the AI model)."""
    def full(name):
        return MONTH_NAMES[MONTHS[name.lower()]]

    text = re.sub(
        rf"(\d(?:st|nd|rd|th)?\s*(?:of\s+)?)({MONTH_PATTERN})\b",
        lambda m: m.group(1) + full(m.group(2)),
        text, flags=re.IGNORECASE
    )

    text = re.sub(
        rf"\b({MONTH_PATTERN})(\s*\d)",
        lambda m: full(m.group(1)) + m.group(2),
        text, flags=re.IGNORECASE
    )

    return text


def is_yes(t):
    cleaned = words(t)
    return bool(cleaned) and len(cleaned) <= 4 and cleaned[0] in YES_WORDS or t in ("go ahead", "do it", "please do")


def is_no(t):
    cleaned = words(t)
    return bool(cleaned) and len(cleaned) <= 4 and cleaned[0] in NO_WORDS


def _cut(text, match):
    return text[:match.start()] + " " + text[match.end():]


# ==================================================
# DATES
# ==================================================

def parse_date(t, today):
    """Returns (date or None, the text with the date part removed)."""

    # 2026-11-12
    m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", t)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3))), _cut(t, m)
        except ValueError:
            pass

    # 12 nov / 12th of november / 12 nov 2026
    m = re.search(
        rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?({MONTH_PATTERN})\b(?:\s*,?\s*(\d{{4}})\b)?", t
    )
    if m:
        try:
            year = int(m.group(3)) if m.group(3) else today.year
            return date(year, MONTHS[m.group(2)], int(m.group(1))), _cut(t, m)
        except ValueError:
            pass

    # nov 12 / november 12th 2026
    m = re.search(
        rf"\b({MONTH_PATTERN})\s*(\d{{1,2}})(?:st|nd|rd|th)?\b(?:\s*,?\s*(\d{{4}})\b)?", t
    )
    if m:
        try:
            year = int(m.group(3)) if m.group(3) else today.year
            return date(year, MONTHS[m.group(1)], int(m.group(2))), _cut(t, m)
        except ValueError:
            pass

    # 12/11 or 12/11/2026  (day first)
    m = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", t)
    if m:
        try:
            year = int(m.group(3)) if m.group(3) else today.year
            if year < 100:
                year += 2000
            return date(year, int(m.group(2)), int(m.group(1))), _cut(t, m)
        except ValueError:
            pass

    # day after tomorrow / tomorrow / today / yesterday
    m = re.search(r"\bday after (?:tomorrow|tomorow|tmrw)\b", t)
    if m:
        return today + timedelta(days=2), _cut(t, m)

    m = re.search(r"\b(?:tomorrow|tomorow|tommorow|tommorrow|tmrw|tmr)\b", t)
    if m:
        return today + timedelta(days=1), _cut(t, m)

    m = re.search(r"\b(?:today|todai|tonight)\b", t)
    if m:
        return today, _cut(t, m)

    m = re.search(r"\byesterday\b", t)
    if m:
        return today - timedelta(days=1), _cut(t, m)

    # monday / next friday / this thu
    m = re.search(rf"\b(?:(next|this|coming|on)\s+)?({WEEKDAY_PATTERN})\b", t)
    if m:
        target = WEEKDAYS[m.group(2)]
        ahead = (target - today.weekday()) % 7

        if m.group(1) == "next" and ahead == 0:
            ahead = 7

        return today + timedelta(days=ahead), _cut(t, m)

    return None, t


def parse_week(t):
    """'this week' -> 0, 'next week' -> 1, nothing -> None."""
    if re.search(r"\bnext week\b", t):
        return 1

    if re.search(r"\b(this week|whole week|full week|entire week|complete week|weekly|week)\b", t):
        return 0

    return None


# ==================================================
# TIMES
# ==================================================

def _hour24(hour, minute, meridiem):
    if hour > 23 or minute > 59:
        return None

    if meridiem == "pm":
        if hour < 12:
            hour += 12
    elif meridiem == "am":
        if hour == 12:
            hour = 0
    else:
        if 1 <= hour <= 7:       # nobody starts a class at 3 in the morning
            hour += 12

    return f"{hour:02d}:{minute:02d}"


_TIME_TOKEN = r"\d{3,4}|\d{1,2}(?:[:.\s]\d{2})?"

_RANGE = re.compile(
    rf"(?<![\d:.])({_TIME_TOKEN})\s*(am|pm)?\s*(?:to|till|until|and|-)\s*"
    rf"({_TIME_TOKEN})(?![\d:.])\s*(am|pm)?"
)


def _clock(token, meridiem):
    """'1 30', '1:30', '1.30', '130', '1530', '9' -> 'HH:MM' (24 hour)."""
    token = token.strip()

    m = re.fullmatch(r"(\d{1,2})[:.\s](\d{2})", token)

    if m:
        hour, minute = int(m.group(1)), int(m.group(2))
    elif re.fullmatch(r"\d{3,4}", token):
        hour, minute = int(token[:-2]), int(token[-2:])
    elif re.fullmatch(r"\d{1,2}", token):
        hour, minute = int(token), 0
    else:
        return None

    return _hour24(hour, minute, meridiem)


def parse_time_range(t):
    """Returns (start, end, remaining_text). start/end are 'HH:MM' or None."""
    m = _RANGE.search(t)

    if not m:
        return None, None, t

    start = _clock(m.group(1), m.group(2))
    end = _clock(m.group(3), m.group(4) or m.group(2))

    if start is None or end is None or start >= end:
        return None, None, t

    return start, end, _cut(t, m)


def parse_single_time(t, allow_bare=False):
    """'at 9', '9am', '2 30 pm', '1530' -> 'HH:MM'. Bare '9' only if allow_bare."""
    m = re.search(rf"(?<![\d:.])({_TIME_TOKEN})\s*(am|pm)\b", t)

    if not m:
        m = re.search(rf"\bat\s+({_TIME_TOKEN})\s*(am|pm)?(?![\d:.])", t)

    if not m and allow_bare:
        m = re.fullmatch(rf"\s*({_TIME_TOKEN})\s*(am|pm)?\s*", t)

    if not m:
        return None

    return _clock(m.group(1), m.group(2))


def parse_slot_number(t):
    m = re.search(r"\b(?:slot|period)\s*(\d)\b", t)

    if m and 1 <= int(m.group(1)) <= len(TIME_SLOTS):
        return int(m.group(1))

    m = re.search(r"\b(first|second|third|fourth|fifth|sixth|seventh|eighth|1st|2nd|3rd|4th|5th|6th|7th|8th)\s+(?:slot|period)\b", t)

    if m:
        return SLOT_ORDINALS[m.group(1)]

    return None


def clean_clock(value):
    """Best effort: '9:00', '09:00:00', '9 am' -> 'HH:MM', else None."""
    if value is None:
        return None
    return parse_single_time(normalize(value), allow_bare=True)


def slots_text():
    return ", ".join(label for label, _, _ in TIME_SLOTS)


def parse_hours(t):
    """'for 2 hours', 'an hour', '3 hrs' -> 2, 1, 3 (None if not mentioned)."""
    m = re.search(r"\b(\d|one|two|three|four|an?)\s*(?:hours?|hrs?)\b", t)

    if not m:
        return None

    value = m.group(1)

    if value.isdigit():
        return int(value) or None

    return {"one": 1, "two": 2, "three": 3, "four": 4, "a": 1, "an": 1}[value]


def clock_text(moment):
    return moment.strftime("%I:%M %p").lstrip("0")


# ==================================================
# CLASSROOMS
# ==================================================

def find_room(t, rooms, allow_bare=False):
    """Find a classroom mentioned in the text ('lc 101', 'LC-101', 'room 101')."""
    for room in rooms:
        parts = re.findall(r"[a-z]+|\d+", room.lower())

        if not parts:
            continue

        pattern = r"\b" + r"[\s\-_]*".join(re.escape(p) for p in parts) + r"\b"

        if re.search(pattern, t):
            return room

    m = re.search(r"\b(?:room|classroom|class room|lc)\s*[-_ ]*(\d{1,4})\b", t)

    if not m and allow_bare:
        m = re.fullmatch(r"\s*(\d{1,4})\s*", t)

    if m:
        number = int(m.group(1))
        matches = []

        for room in rooms:
            digits = re.findall(r"\d+", room)
            if digits and int(digits[-1]) == number:
                matches.append(room)

        if len(matches) == 1:
            return matches[0]

    return None


def remove_room_mention(text, room):
    """Cut a classroom mention ('lc 003', 'room 3') out of the text."""
    parts = re.findall(r"[a-z]+|\d+", room.lower())
    exact = r"\b" + r"[\s\-_]*".join(re.escape(p) for p in parts) + r"\b"
    cut = re.sub(exact, " ", text)

    if cut != text:
        return cut

    digits = re.findall(r"\d+", room)

    if not digits:
        return text

    number = str(int(digits[-1]))
    cut = re.sub(rf"\b(?:room|classroom|class room|lc)\s*[-_ ]*0*{number}\b", " ", text)

    if cut != text:
        return cut

    return re.sub(rf"\b0*{number}\b", " ", text, count=1)


def rooms_text(free_rooms, limit=40):
    shown = free_rooms[:limit]
    text = ", ".join(f"**{room}**" for room in shown)

    if len(free_rooms) > limit:
        text += f" and {len(free_rooms) - limit} more"

    return text


# ==================================================
# TEACHER NAMES  (typos, titles, partial names)
# ==================================================

def _norm_name(value):
    tokens = [w for w in words(normalize(value)) if w not in HONORIFICS]
    return " ".join(tokens)


def _ratio(a, b):
    return SequenceMatcher(None, a, b).ratio()


def _token_score(token, name):
    return max(_ratio(token, part) for part in name.split()) if name else 0.0


def _content_tokens(text):
    """The words in a message that could be part of a person's name."""
    return [
        w for w in words(text)
        if len(w) >= 2 and w not in STOP and w not in HONORIFICS
        and w not in MONTHS and w not in WEEKDAYS
    ]


def find_teacher_in_text(text, teachers):
    """
    Look for a teacher in free text.
    Returns (kind, payload, hint):
        ("exact", teacher, hint)        found for sure
        ("ambiguous", [teachers], hint) several teachers fit
        ("fuzzy", teacher, hint)        probably a typo - ask the user
        ("none", None, hint)            nothing close
    """
    tokens = _content_tokens(text)
    hint = " ".join(tokens)

    if not tokens:
        return "none", None, hint

    prepared = [(t, _norm_name(t["teacher_name"])) for t in teachers]

    # 1. a teacher ID typed as-is (T001)
    for teacher in teachers:
        tid = str(teacher["teacher_id"]).lower()
        if re.search(rf"(?<![a-z0-9]){re.escape(tid)}(?![a-z0-9])", text):
            return "exact", teacher, hint

    # 2. the full name appears in the text
    padded = " " + " ".join(words(text)) + " "
    full = [t for t, n in prepared if n and f" {n} " in padded]

    if len(full) == 1:
        return "exact", full[0], hint

    # 3. words of the name appear as whole words
    hits = {}
    for token in tokens:
        if len(token) < 3:
            continue
        for teacher, name in prepared:
            if token in name.split():
                hits.setdefault(token, set()).add(teacher["teacher_id"])

    if hits:
        sets = list(hits.values())
        common = set.intersection(*sets) if len(sets) > 1 else sets[0]

        if len(sets) > 1 and not common:
            common = set.union(*sets)

        matched = [t for t, _ in prepared if t["teacher_id"] in common]

        if len(matched) == 1:
            return "exact", matched[0], hint

        if matched:
            return "ambiguous", matched, hint

    # 4. start of a name ("ayes" -> Ayesha)
    for token in tokens:
        if len(token) < 3:
            continue

        starts = [
            t for t, name in prepared
            if any(part.startswith(token) for part in name.split())
        ]

        if len(starts) == 1:
            return "fuzzy", starts[0], hint

        if len(starts) > 1:
            return "ambiguous", starts, hint

    # 5. spelling mistakes
    best = (0.0, None)

    for token in tokens:
        if len(token) < 3:
            continue

        for teacher, name in prepared:
            score = _token_score(token, name)

            if score > best[0]:
                best = (score, teacher)

    if best[1] is not None and best[0] >= 0.65:
        return "fuzzy", best[1], hint

    return "none", None, hint


# ==================================================
# INTENTS
# ==================================================

_QUESTION_WORDS = (
    r"\b(show|list|view|see|display|check|who|whom|which|any|current|upcoming|all|"
    r"is|are|was|will|does|has|have|tell)\b"
)

_ADMIN_VERBS = (
    r"\b(add|apply|mark|record|approve|grant|cancel|remove|delete|put|set|register|"
    r"submit|enter|give|sanction|extend)\b"
)


def detect_intent(t, rooms, today):
    has_room = find_room(t, rooms) is not None

    if re.search(r"\b(clear|reset|erase|wipe|delete)\b.{0,15}\b(chat|conversation|history|messages)\b", t):
        return "clear_chat"

    has_leave_word = re.search(r"\bleaves?\b|\bon leave\b|\bholiday\b|\babsent\b", t)

    if has_leave_word:
        if re.search(_ADMIN_VERBS, t) and not re.search(r"\b(who|which|show|list|is|are)\b", t):
            return "leave_admin"
        if re.search(_ADMIN_VERBS, t) and re.search(r"\b(add|apply|approve|grant|cancel|remove|put|register|sanction)\b", t):
            return "leave_admin"
        return "show_leaves"

    if re.search(r"\bmake ?-?ups?\b|\breplacement (class|lecture)(es|s)?\b", t):
        if re.search(r"\b(cancel|delete|remove|reschedule|postpone|withdraw|drop)\b", t):
            return "makeup_admin"

        if re.search(r"\b(book|reserve|allot|allocate|assign|arrange|organi[sz]e|fix|need|want|require|schedule)\b", t):
            return "book"

        if re.search(r"\b(free|available|empty|vacant)\b.{0,30}\b(rooms?|classrooms?)\b", t) or \
                re.search(r"\b(rooms?|classrooms?)\b.{0,30}\b(free|available|empty|vacant)\b", t):
            return "availability"

        return "show_makeups"

    if re.search(r"\b(book|reserve|allot|allocate|assign|arrange|organise|organize|fix)\b", t) and \
            re.search(r"\b(room|classroom|class|lecture|slot)\b", t):
        return "book"

    mentions_status = re.search(r"\b(status|timetable|time table|schedule|occupancy|usage|bookings?)\b", t)
    mentions_room_word = re.search(r"\b(rooms?|classrooms?|class rooms?)\b", t)

    if mentions_status and (has_room or (mentions_room_word and re.search(r"\bstatus\b", t))):
        return "room_status"

    if has_room and re.search(r"\b(free|available|empty|vacant|occupied|busy|taken|booked|in use|open)\b", t):
        return "room_check"

    if re.search(r"\b(free|available|empty|vacant|unoccupied|open)\b.{0,30}\b(rooms?|classrooms?)\b", t) or \
            re.search(r"\b(rooms?|classrooms?)\b.{0,30}\b(free|available|empty|vacant|open)\b", t) or \
            re.search(r"\bwhich\b.{0,15}\b(rooms?|classrooms?)\b", t):
        return "availability"

    if has_room:
        return "room_status"

    if re.search(r"\b(timetable|time table|schedule|routine|classes|lectures?)\b", t):
        return "timetable"

    if re.search(r"^(hi+|hello+|hey+|hola|yo|salam|assalam|aoa|good (morning|afternoon|evening))\b", t):
        return "greeting"

    if re.search(r"\b(thanks|thank you|thx|shukriya|jazak)\b", t):
        return "thanks"

    if re.search(r"\b(bye|goodbye|see you|take care)\b", t):
        return "bye"

    if re.search(r"\b(help|what can you do|commands?|options|features|how do i|how to)\b", t):
        return "help"

    return None


# ==================================================
# CONVERSATION HELPERS
# ==================================================

HELP_TEXT = (
    "I can help with:\n\n"
    "- **Free classrooms**: *which rooms are free tomorrow 9 to 10?*\n"
    "- **Teacher timetables**: *timetable of Ms Ayesha this week*\n"
    "- **Classroom status**: *status of LC-101*\n"
    "- **Leaves**: *who is on leave today?*\n"
    "- **Makeup classes**: *show makeup classes*, or *book a room for Ms Ayesha on "
    "Monday 9 to 11* (a makeup class can be up to 2 hours)\n\n"
    "You can also use the quick actions in the sidebar. Adding or removing "
    "leaves, and cancelling makeup classes, is done by the administration in the "
    "Admin Panel."
)


def _reset(ctx, intent=None):
    last = ctx.get("last")
    ctx.clear()

    if last:
        ctx["last"] = last

    if intent:
        ctx["intent"] = intent


def _finish(state, text, remember=None):
    """Answer given - remember it for follow-ups ('what about tomorrow?')."""
    ctx = state.ctx
    keep = None

    if remember:
        keep = dict(remember)

    ctx.clear()

    if keep:
        ctx["last"] = keep

    return Reply(text)


def _slots(state):
    """Where the current request keeps its details."""
    if state.ctx.get("intent") == "book" and state.flow is not None:
        return state.flow
    return state.ctx


def _set_teacher(state, teacher):
    slots = _slots(state)
    slots["teacher_id"] = teacher["teacher_id"]
    slots["teacher_name"] = teacher["teacher_name"]
    state.ctx.pop("awaiting", None)
    state.ctx.pop("options", None)


def _ask(state, awaiting, text):
    state.ctx["awaiting"] = awaiting
    return Reply(text)


def _mentions_slot(t, teachers, rooms, today):
    """Does this short message carry a day / time / room / teacher?"""
    d, rest = parse_date(t, today)

    if d is not None or parse_week(t) is not None:
        return True

    s, e, _ = parse_time_range(t)

    if s:
        return True

    if find_room(t, rooms) is not None:
        return True

    kind, _, _ = find_teacher_in_text(t, teachers)

    return kind in ("exact", "ambiguous", "fuzzy")


def _teacher_named(t, teachers):
    """Does the message clearly name a teacher?"""
    kind, _, _ = find_teacher_in_text(t, teachers)
    has_title = bool(set(words(t)) & HONORIFICS)
    return kind in ("exact", "ambiguous") or (kind == "fuzzy" and has_title)


# ==================================================
# COLLECTING DETAILS FROM A MESSAGE
# ==================================================

def _collect(state, t, teachers, rooms, today):
    """
    Pull day / time / room / teacher out of the message into the request.
    Returns a Reply if something needs clarifying, otherwise None.
    """
    ctx = state.ctx
    intent = ctx["intent"]
    slots = _slots(state)
    awaiting = ctx.get("awaiting")

    if intent == "book":
        wanted = ("teacher" if not slots.get("teacher_id") else None)
    else:
        wanted = None

    # ---- day ------------------------------------------------
    rest = t
    found_date, rest = parse_date(rest, today)
    week = parse_week(rest)

    if week is not None and intent in ("timetable", "room_status"):
        slots["week_offset"] = week
        slots.pop("date", None)

    if found_date is not None:

        if intent == "book" and found_date < today:
            return _ask(state, "date",
                        "That date has already passed. Which upcoming day would you like?")

        if found_date.weekday() >= 5 and intent in ("book", "availability", "room_check"):
            return _ask(state, "date",
                        f"{found_date.strftime('%A')} is a weekend, and classes only run "
                        "Monday to Friday. Which weekday should I use?")

        slots["date"] = found_date.isoformat()
        slots.pop("week_offset", None)

    # ---- classroom (first, so its number is never read as a time) ----
    room_needed = intent in ("room_check", "room_status", "book")
    room = find_room(rest, rooms, allow_bare=(awaiting == "room"))

    if room:
        rest = remove_room_mention(rest, room)

        if room_needed:
            slots["room"] = room

    # ---- time -----------------------------------------------
    slot_no = parse_slot_number(rest)
    start, end, rest = parse_time_range(rest)
    hours = parse_hours(rest) if intent == "book" else None

    if slot_no and not start:
        _, start, end = TIME_SLOTS[slot_no - 1]

    if not start and intent in ("book", "availability", "room_check"):
        single = parse_single_time(rest, allow_bare=(awaiting in ("slot", "time")))

        if single:
            match = [s for s in TIME_SLOTS if s[1] == single]

            if match:
                _, start, end = match[0]

                # "9 for 2 hours" -> 9 to 11
                if hours:
                    end = add_teaching_hours(start, hours) or end

            elif intent != "book":
                start = single
                hour, minute = map(int, single.split(":"))
                end_dt = datetime(2000, 1, 1, hour, minute) + timedelta(hours=1)
                end = end_dt.strftime("%H:%M")

    if start and end:

        if intent == "book":
            ok, reason = valid_class_range(start, end, allow_legacy=False)

            if ok and teaching_hours(start, end) > 2:
                ok, reason = False, "A makeup class can be up to 2 hours long."

            if not ok:
                for key in ("start_time", "end_time", "slot_label"):
                    slots.pop(key, None)

                return _ask(state, "slot",
                            f"{reason} What time would you like? For example *9 to 10*, "
                            "or a 2-hour class like *9 to 11*.")

            slots["start_time"] = start
            slots["end_time"] = end
            slots["slot_label"] = range_label(start, end)

        elif intent in ("availability", "room_check"):
            slots["start_time"] = start
            slots["end_time"] = end

    # ---- teacher --------------------------------------------
    if intent in ("timetable", "book", "show_leaves", "show_makeups"):

        # "the first one" after we listed several teachers
        options = ctx.get("options")

        if options and awaiting == "teacher":
            picked = _pick_option(t, options)
            if picked:
                _set_teacher(state, picked)
                return None

        needs = intent in ("timetable", "book") and not slots.get("teacher_id")
        kind, payload, hint = find_teacher_in_text(rest, teachers)

        has_title = bool(set(words(t)) & HONORIFICS)

        if kind == "exact":
            _set_teacher(state, payload)

        elif kind == "ambiguous" and (needs or has_title):
            ctx["options"] = payload
            names = ", ".join(f"**{p['teacher_name']}**" for p in payload)
            return _ask(state, "teacher",
                        f"I found more than one teacher that fits: {names}. Which one do you mean?")

        elif kind == "fuzzy" and (needs or has_title or awaiting == "teacher"):
            ctx["candidate"] = payload
            ctx["awaiting"] = "teacher"
            return Reply(f"I couldn't find that exact spelling. Did you mean **{payload['teacher_name']}**?")

        elif kind == "none" and hint and (awaiting == "teacher" or has_title):
            return _ask(state, "teacher",
                        f"I couldn't match **{hint}** to a teacher. Could you check the "
                        "spelling, or type the first or last name?")

    return None


def _pick_option(t, options):
    ordinals = {"first": 0, "1st": 0, "1": 0, "one": 0, "second": 1, "2nd": 1, "2": 1, "two": 1,
                "third": 2, "3rd": 2, "3": 2, "three": 2}

    for token in re.findall(r"[a-z0-9]+", t):
        if token in ordinals and ordinals[token] < len(options):
            return options[ordinals[token]]

    kind, payload, _ = find_teacher_in_text(t, options)

    if kind == "exact":
        return payload

    return None


# ==================================================
# ANSWERING
# ==================================================

def _advance(state, today):
    intent = state.ctx.get("intent")

    if intent == "timetable":
        return _answer_timetable(state, today)

    if intent == "availability":
        return _answer_availability(state, today)

    if intent == "room_check":
        return _answer_room_check(state, today)

    if intent == "room_status":
        return _answer_room_status(state, today)

    if intent == "show_leaves":
        return _answer_leaves(state, today)

    if intent == "show_makeups":
        return _answer_makeups(state, today)

    if intent == "book":
        return _answer_book(state, today)

    return Reply("What would you like to do next?")


def _answer_timetable(state, today):
    ctx = state.ctx

    if not ctx.get("teacher_id"):
        return _ask(state, "teacher", "Whose timetable would you like to see? Just type the teacher's name.")

    name, tid = ctx["teacher_name"], ctx["teacher_id"]

    if ctx.get("week_offset") is not None:
        monday = get_week_monday(today, ctx["week_offset"], state.now)
        text = format_week_schedule(name, tid, monday)
        return _finish(state, text, {"intent": "timetable", "teacher_id": tid,
                                     "teacher_name": name, "week_offset": ctx["week_offset"]})

    if ctx.get("date"):
        schedule = get_teacher_schedule(tid, ctx["date"])
        text = format_schedule(name, ctx["date"], schedule)
        return _finish(state, text, {"intent": "timetable", "teacher_id": tid,
                                     "teacher_name": name, "date": ctx["date"]})

    return _ask(state, "date",
                f"Which day should I check for **{name}**? You can say *today*, *tomorrow*, "
                "a day like *Monday*, a date like *12 Nov*, or *this week*.")


def _answer_availability(state, today):
    ctx = state.ctx

    if not ctx.get("date"):
        return _ask(state, "date",
                    "Sure. Which day should I check? You can say *today*, *tomorrow*, "
                    "*Monday* or a date like *12 Nov*.")

    if not (ctx.get("start_time") and ctx.get("end_time")):
        return _ask(state, "time",
                    f"And what time on **{date_label(ctx['date'])}**? For example *9 to 10* or *2:30 to 3:30*.")

    free = get_available_classrooms(ctx["date"], ctx["start_time"], ctx["end_time"])
    when = f"{date_label(ctx['date'])}, {ctx['start_time']} – {ctx['end_time']}"

    if not free:
        text = f"I'm sorry, no classrooms are free on **{when}**. Would you like to try a different time?"
    else:
        text = (
            f"**{len(free)} classroom(s)** are free on **{when}**:\n\n"
            f"{rooms_text(free)}"
        )

    return _finish(state, text, {"intent": "availability", "date": ctx["date"],
                                 "start_time": ctx["start_time"], "end_time": ctx["end_time"]})


def _answer_room_check(state, today):
    ctx = state.ctx

    if not ctx.get("room"):
        return _ask(state, "room", "Which classroom would you like me to check?")

    if not ctx.get("date"):
        return _ask(state, "date", f"Which day should I check **{ctx['room']}** for?")

    if not (ctx.get("start_time") and ctx.get("end_time")):
        return _ask(state, "time", f"What time on **{date_label(ctx['date'])}**? For example *9 to 10*.")

    free = get_available_classrooms(ctx["date"], ctx["start_time"], ctx["end_time"])
    when = f"{date_label(ctx['date'])}, {ctx['start_time']} – {ctx['end_time']}"

    if ctx["room"] in free:
        text = f"Yes, **{ctx['room']}** is free on **{when}**."
    else:
        text = f"**{ctx['room']}** is occupied on **{when}**."

        others = [room for room in free if room != ctx["room"]]

        if others:
            text += f" These rooms are free then: {rooms_text(others, limit=15)}."

    return _finish(state, text, {"intent": "room_check", "room": ctx["room"], "date": ctx["date"],
                                 "start_time": ctx["start_time"], "end_time": ctx["end_time"]})


def _answer_room_status(state, today):
    ctx = state.ctx

    if not ctx.get("room"):
        state.flow = {"type": "room_status"}
        return _ask(state, "room",
                    "Which classroom would you like to see? Pick one below, or type its name.")

    if ctx.get("date"):
        chosen = datetime.strptime(ctx["date"], "%Y-%m-%d").date()
        monday = chosen - timedelta(days=chosen.weekday())
    else:
        monday = get_week_monday(today, ctx.get("week_offset") or 0, state.now)

    text = format_room_week(ctx["room"], monday)
    state.flow = None

    return _finish(state, text, {"intent": "room_status", "room": ctx["room"]})


def _answer_leaves(state, today):
    ctx = state.ctx

    if ctx.get("teacher_id"):
        records = [r for r in current_leaves(today) if r["teacher_id"] == ctx["teacher_id"]]
        name = ctx["teacher_name"]

        if ctx.get("date"):
            on_day = [r for r in leaves_on(ctx["date"]) if r["teacher_id"] == ctx["teacher_id"]]
            if on_day:
                text = f"Yes, **{name}** is on leave on **{date_label(ctx['date'])}** ({on_day[0]['start_date']} to {on_day[0]['end_date']})."
            else:
                text = f"No, **{name}** is not on leave on **{date_label(ctx['date'])}**."
        else:
            text = format_leaves(records, f"Leaves for {name}",
                                 f"**{name}** has no current or upcoming leaves.")

        return _finish(state, text, {"intent": "show_leaves", "teacher_id": ctx["teacher_id"],
                                     "teacher_name": name})

    if ctx.get("date"):
        records = leaves_on(ctx["date"])
        text = format_leaves(
            records, f"On leave on {date_label(ctx['date'])}",
            f"Nobody is on leave on **{date_label(ctx['date'])}**."
        )
        return _finish(state, text, {"intent": "show_leaves", "date": ctx["date"]})

    text = format_leaves(current_leaves(today), empty="There are no current or upcoming leaves.")
    return _finish(state, text, {"intent": "show_leaves"})


def _answer_makeups(state, today):
    ctx = state.ctx
    teacher_id = ctx.get("teacher_id")
    day = ctx.get("date")

    records = current_makeups(state.now, teacher_id, day)

    if teacher_id:
        name = ctx["teacher_name"]
        text = format_makeups(
            records, f"Makeup classes for {name}",
            f"**{name}** has no ongoing or upcoming makeup classes."
        )
    elif day:
        text = format_makeups(
            records, f"Makeup classes on {date_label(day)}",
            f"There are no makeup classes on **{date_label(day)}**."
        )
    else:
        text = format_makeups(records)

    remember = {"intent": "show_makeups"}

    if teacher_id:
        remember.update({"teacher_id": teacher_id, "teacher_name": ctx["teacher_name"]})

    if day:
        remember["date"] = day

    return _finish(state, text, remember)


def _answer_book(state, today):
    ctx = state.ctx
    flow = state.flow

    if flow is None:
        flow = state.flow = {"type": "book_classroom"}

    if not flow.get("date"):
        return _ask(state, "date",
                    "Happy to help with a makeup class. Which day? Classes run Monday to Friday. "
                    "You can say *tomorrow*, *Monday*, or a date like *12 Nov*.")

    if not flow.get("start_time"):
        return _ask(state, "slot",
                    f"Got it, **{date_label(flow['date'])}**. What time? You can say a start and "
                    "end like *9 to 10*, or a 2-hour class like *9 to 11*. "
                    f"The usual slots are: {slots_text()}.")

    if has_ended(flow["date"], flow["end_time"], state.now):
        for key in ("start_time", "end_time", "slot_label"):
            flow.pop(key, None)

        return _ask(state, "slot",
                    f"That time has already finished today (it's {clock_text(state.now)}). "
                    "Which later time would you like?")

    if not flow.get("teacher_id"):
        return _ask(state, "teacher",
                    "Which teacher is the class for? Type the name, a first or last name is fine.")

    free, reason = check_teacher_availability(
        flow["teacher_id"], flow["date"], flow["start_time"], flow["end_time"]
    )

    if not free:
        name = flow["teacher_name"]
        flow.pop("teacher_id", None)
        flow.pop("teacher_name", None)
        return _ask(state, "teacher",
                    f"**{name}** {reason}. Would you like to choose another teacher, "
                    "or start again with a different day or slot?")

    rooms_free = get_available_classrooms(flow["date"], flow["start_time"], flow["end_time"])

    if not rooms_free:
        for key in ("start_time", "end_time", "slot_label"):
            flow.pop(key, None)
        return _ask(state, "slot",
                    "No classroom is free at that time. Would you like to try another time? "
                    f"The usual slots are: {slots_text()}.")

    room = flow.get("room")

    if room and room not in rooms_free:
        flow.pop("room", None)
        return _ask(state, "room",
                    f"**{room}** isn't free in that slot. These are: {rooms_text(rooms_free)}. "
                    "Pick one below, or type its name.")

    if not room:
        return _ask(state, "room",
                    f"**{flow['teacher_name']}** is available. These classrooms are free on "
                    f"**{date_label(flow['date'])}**, **{flow['slot_label']}**:\n\n"
                    f"{rooms_text(rooms_free)}\n\n"
                    "Pick one below, or type its name.")

    state.pending = {
        "operation": "book_classroom",
        "teacher_id": flow["teacher_id"],
        "teacher_name": flow["teacher_name"],
        "classroom_id": room,
        "date": flow["date"],
        "start_time": flow["start_time"],
        "end_time": flow["end_time"],
        "slot_label": flow["slot_label"],
    }

    summary = (
        "Here is the booking:\n\n"
        f"- **Teacher:** {flow['teacher_name']}\n"
        f"- **Classroom:** {room}\n"
        f"- **Date:** {date_label(flow['date'])}\n"
        f"- **Time:** {flow['slot_label']}\n\n"
        "Reply **yes** to confirm or **no** to cancel. You can also use the buttons below."
    )

    state.flow = None
    state.ctx.clear()

    return Reply(summary)


# ==================================================
# MAIN ENTRY
# ==================================================

SLOT_INTENTS = {"timetable", "availability", "room_check", "room_status", "show_leaves",
                "show_makeups", "book"}

def respond(message, state, llm_fallback=None, today=None, now=None):
    if now is None:
        now = datetime.combine(today, datetime.now().time()) if today else datetime.now()

    today = today or now.date()
    state.now = now
    ctx = state.ctx
    raw = str(message or "").strip()
    t = normalize(raw)

    if not t:
        return Reply("I didn't catch that. What would you like to know?")

    teachers = get_teachers()
    rooms = get_classrooms()

    # ---- a booking is waiting for yes / no ------------------
    if state.pending and state.pending.get("operation") == "book_classroom":
        if is_yes(t):
            return Reply("", "confirm_pending")
        if is_no(t):
            return Reply("", "cancel_pending")

    # ---- "did you mean ...?" ---------------------------------
    candidate = ctx.pop("candidate", None)

    if candidate:
        if is_yes(t):
            _set_teacher(state, candidate)
            return _advance(state, today)

        if is_no(t):
            ctx["awaiting"] = "teacher"
            return Reply("No problem. Which teacher did you mean? The first or last name is enough.")

    # ---- what is this message about? -------------------------
    intent = detect_intent(t, rooms, today)

    flow_type = (state.flow or {}).get("type")
    active = ctx.get("intent")

    if active not in SLOT_INTENTS:
        active = None
        ctx.pop("intent", None)

    if active is None and flow_type == "book_classroom":
        active = ctx["intent"] = "book"

    if active is None and flow_type == "room_status":
        active = ctx["intent"] = "room_status"

    answering = False

    # naming a teacher while we were asking about rooms starts a new request
    if (
        intent is None
        and active in ("availability", "room_check", "room_status")
        and _teacher_named(t, teachers)
    ):
        _reset(ctx)
        active = None

    if (
        active == "book"
        and intent in ("room_status", "room_check")
        and len(words(t)) <= 4
        and not re.search(r"\b(status|timetable|schedule|free|available|empty|occupied|busy|vacant)\b", t)
    ):
        intent = "book"

    if intent is None:
        if active:
            intent = active
            answering = True

        elif (
            ctx.get("last")
            and _mentions_slot(t, teachers, rooms, today)
            and not (_teacher_named(t, teachers) and ctx["last"].get("intent") not in ("timetable", "show_leaves"))
        ):
            last = dict(ctx["last"])
            intent = last.pop("intent")
            _reset(ctx, intent)

            for key, value in last.items():
                ctx[key] = value

            # a teacher named in the follow-up replaces the previous one
            kind, _, _ = find_teacher_in_text(t, teachers)

            if kind in ("exact", "ambiguous", "fuzzy"):
                ctx.pop("teacher_id", None)
                ctx.pop("teacher_name", None)

            answering = True

    elif intent != active:
        _reset(ctx, intent)

        if intent not in ("book", "room_status") and state.flow is not None:
            state.flow = None

        # "show the timetable" after a timetable question keeps nothing new
    else:
        answering = True

    # ---- just a name ("mam memoona monday") means "show her timetable" ----
    if intent is None:
        kind, _, _ = find_teacher_in_text(t, teachers)
        has_title = bool(set(words(t)) & HONORIFICS)

        if kind in ("exact", "ambiguous") or (kind == "fuzzy" and has_title):
            intent = "timetable"
            _reset(ctx, intent)

    # ---- messages that need no details ------------------------
    if intent == "clear_chat":
        return Reply("", "clear_chat")

    if intent in ("leave_admin", "makeup_admin", "greeting", "thanks", "bye", "help"):
        _reset(ctx)

    if intent == "makeup_admin":
        state.flow = None
        return Reply(
            "Makeup classes can only be cancelled by the administration. If you're an "
            "administrator, open the **Admin Panel** from the sidebar and choose "
            "**Cancel a Makeup Class**. I can show you the upcoming ones, though. "
            "Just ask."
        )

    if intent == "leave_admin":
        state.flow = None
        return Reply(
            "Leaves can only be added or removed by the administration. "
            "If you're an administrator, open the **Admin Panel** from the sidebar and log in. "
            "I can show you who is on leave, though. Just ask."
        )

    if intent == "greeting":
        return Reply("Hello! How can I help you today?\n\n" + HELP_TEXT)

    if intent == "thanks":
        return Reply("You're welcome! Let me know if you need anything else.")

    if intent == "bye":
        return Reply("Goodbye! Have a great day.")

    if intent == "help":
        return Reply(HELP_TEXT)

    # ---- nothing recognised: try the AI model ------------------
    if intent is None:
        data = llm_fallback(expand_months(raw)) if llm_fallback else None

        if not data:
            return Reply(
                "I'm not sure I understood that. I can look up free classrooms, a teacher's "
                "timetable, a classroom's weekly status, who is on leave, or help you book a "
                "makeup class. For example: *which rooms are free tomorrow 9 to 10?*"
            )

        intent = data["intent"]

        if intent == "leave_admin":
            return respond("add leave", state, None, today)

        _reset(ctx, intent)

        if data.get("date"):
            ctx["date"] = data["date"]

        if data.get("start") and data.get("end"):
            ctx["start_time"], ctx["end_time"] = data["start"], data["end"]

        if data.get("teacher_hint"):
            kind, payload, hint = find_teacher_in_text(normalize(data["teacher_hint"]), teachers)

            if kind == "exact":
                _set_teacher(state, payload)
            elif kind == "fuzzy":
                ctx["candidate"] = payload
                ctx["awaiting"] = "teacher"
                return Reply(f"I couldn't find that exact spelling. Did you mean **{payload['teacher_name']}**?")
            elif kind == "ambiguous":
                ctx["options"] = payload
                names = ", ".join(f"**{p['teacher_name']}**" for p in payload)
                return _ask(state, "teacher", f"I found more than one teacher that fits: {names}. Which one do you mean?")

        return _advance(state, today)

    # ---- fill in the details the message carries ---------------
    ctx["intent"] = intent

    if intent == "book" and state.flow is None:
        state.flow = {"type": "book_classroom"}

    # when we asked for a teacher, any leftover words are the name
    clarify = _collect(state, t, teachers, rooms, today)

    if clarify is not None:
        return clarify

    # still waiting for a teacher name and nothing matched at all
    return _advance(state, today)