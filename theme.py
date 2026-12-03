"""
Shared "glass" look for every page (assistant + admin).

Call  apply_theme()  once per page, right after st.set_page_config().
"""

import base64
import html
import inspect
from io import BytesIO
from pathlib import Path

import streamlit as st
from PIL import Image


# --------------------------------------------------
# PATHS
# --------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent

LOGO_PATH = BASE_DIR / "college_logo.png"
BACKGROUND_PATH = BASE_DIR / "campus.jpeg"
USER_ICON_PATH = BASE_DIR / "user_icon.png"
ASSISTANT_ICON_PATH = BASE_DIR / "assistant_icon.png"
ADMIN_BACKGROUND_PATH = BASE_DIR / "Campuss.jpeg"   # shown only in admin mode


# --------------------------------------------------
# IMAGES
# --------------------------------------------------

def _load_image(path):
    if not path.exists():
        return None
    try:
        return Image.open(path)
    except Exception:
        return None


def _image_base64(path):
    if not path.exists():
        return None
    try:
        with open(path, "rb") as file:
            return base64.b64encode(file.read()).decode()
    except Exception:
        return None


def _pil_to_base64(image):
    if image is None:
        return None
    try:
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        return base64.b64encode(buffer.getvalue()).decode()
    except Exception:
        return None


def _remove_logo_background(image):
    if image is None:
        return None
    try:
        image = image.convert("RGBA")
        pixels = image.load()
        width, height = image.size

        for y in range(height):
            for x in range(width):
                r, g, b, a = pixels[x, y]
                if r > 235 and g > 235 and b > 235:
                    pixels[x, y] = (r, g, b, 0)

        return image
    except Exception:
        return image


@st.cache_resource(show_spinner=False)
def _load_assets():
    """Loaded once per server run (the logo clean-up is slow)."""
    logo = _remove_logo_background(_load_image(LOGO_PATH))

    ratio = 1.0

    if logo is not None and logo.size[1]:
        ratio = logo.size[0] / logo.size[1]

    return {
        "logo_b64": _pil_to_base64(logo),
        "logo_ratio": ratio,
        "background_b64": _image_base64(BACKGROUND_PATH),
        "user_icon": _load_image(USER_ICON_PATH),
        "assistant_icon": _load_image(ASSISTANT_ICON_PATH),
    }


@st.cache_resource(show_spinner=False)
def _background_base64(path_text):
    return _image_base64(Path(path_text))


def avatar_for(role):
    assets = _load_assets()

    if role == "user":
        return assets["user_icon"] if assets["user_icon"] is not None else "👤"

    return assets["assistant_icon"] if assets["assistant_icon"] is not None else "🤖"


# --------------------------------------------------
# CSS
# --------------------------------------------------

_BACKGROUND_CSS = """
.stApp {
    background-image:
        linear-gradient(rgba(0,0,0,0.16), rgba(0,0,0,0.16)),
        url("data:image/jpeg;base64,__IMAGE__");
    background-size: cover;
    background-position: center;
    background-repeat: no-repeat;
    background-attachment: scroll;
    min-height: 100vh;
}
"""

_BACKGROUND_FALLBACK_CSS = """
.stApp {
    background: #17251b !important;
}
"""

_APP_CSS = """

/* ===================== GLASS TOKENS ===================== */

:root {
    --glass-bg:
        linear-gradient(135deg, rgba(255,255,255,0.16), rgba(255,255,255,0.04)),
        rgba(8, 14, 18, 0.42);

    --glass-bg-user:
        linear-gradient(135deg, rgba(255,226,196,0.20), rgba(255,226,196,0.05)),
        rgba(46, 28, 20, 0.46);

    --glass-bg-strong:
        linear-gradient(135deg, rgba(255,255,255,0.12), rgba(255,255,255,0.03)),
        rgba(6, 10, 14, 0.58);

    --glass-input-bg: rgba(3, 6, 9, 0.78);

    --glass-border: 1px solid rgba(255, 255, 255, 0.30);

    --glass-shadow:
        0 8px 32px rgba(0, 0, 0, 0.38),
        inset 0 1px 0 rgba(255, 255, 255, 0.28);

    --glass-blur: blur(16px) saturate(150%);
}


/* ===================== BASE ===================== */

[data-testid="stAppViewContainer"],
[data-testid="stAppViewContainer"] > .main,
.main {
    background: transparent !important;
}

.block-container {
    max-width: __MAXW__px !important;
    padding-top: 120px !important;
    padding-bottom: 150px !important;
    background: transparent !important;
}

/* The header bar is Streamlit's own header (it also holds the sidebar
   open/close arrow). It is a permanent part of the page, so it is not
   redrawn when the assistant searches - that redraw was the flicker.
   The logo and title are painted on it with CSS, not extra page elements. */
header[data-testid="stHeader"] {
    position: fixed !important;
    top: 0 !important;
    left: 0 !important;
    right: 0 !important;
    height: 105px !important;
    background:
        linear-gradient(180deg, rgba(255,255,255,0.10), rgba(255,255,255,0.02)),
        rgba(7, 12, 10, 0.60) !important;
    backdrop-filter: blur(10px);
    -webkit-backdrop-filter: blur(10px);
    border-bottom: 1px solid rgba(255,255,255,0.25);
    box-shadow: 0 6px 24px rgba(0,0,0,0.35);
    z-index: 10020 !important;
    pointer-events: auto !important;
    transform: translateZ(0);
}

header[data-testid="stHeader"]::after {
    content: "__TITLE__";
    position: absolute;
    left: 50%;
    top: 50%;
    transform: translate(-50%, -50%);
    height: 92px;
    line-height: 92px;
    padding-left: __LOGO_PAD__px;
    background-image: __LOGO_URL__;
    background-repeat: no-repeat;
    background-position: left center;
    background-size: auto 90px;
    white-space: nowrap;
    pointer-events: none;
    color: #fff7df;
    font-family: TypeSETit, "Great Vibes", serif;
    font-size: 30px;
    font-weight: 800;
    text-shadow: 2px 2px 0 #000, 0 4px 10px rgba(0,0,0,0.95);
}

/* keep the title centred in the space that is left when the sidebar is open */
.stApp:has(section[data-testid="stSidebar"][aria-expanded="true"]) header[data-testid="stHeader"]::after {
    left: calc(50% + 150px);
}

/* Streamlit dims "stale" elements while a run is in progress, which makes
   the page flash every time the assistant searches. Keep them steady. */
[data-stale="true"],
.stApp [data-stale="true"] {
    opacity: 1 !important;
    transition: none !important;
}

/* Never hide Streamlit's native sidebar toggle. */
header[data-testid="stHeader"] button,
header[data-testid="stHeader"] button svg,
[data-testid="stSidebarCollapseButton"],
[data-testid="stSidebarCollapseButton"] button,
[data-testid="stSidebarCollapsedControl"],
[data-testid="stSidebarCollapsedControl"] button,
[data-testid="stExpandSidebarButton"],
[data-testid="stExpandSidebarButton"] button {
    color: #ffffff !important;
    fill: #ffffff !important;
    opacity: 1 !important;
    visibility: visible !important;
    pointer-events: auto !important;
}

[data-testid="stDecoration"],
footer {
    display: none !important;
}

hr {
    border-color: rgba(255,255,255,0.28) !important;
}


/* ===================== SIDEBAR ===================== */

section[data-testid="stSidebar"] {
    background: var(--glass-bg-strong) !important;
    backdrop-filter: blur(20px) saturate(150%);
    -webkit-backdrop-filter: blur(20px) saturate(150%);
    border-right: 1px solid rgba(255,255,255,0.25) !important;
    box-shadow: 8px 0 32px rgba(0,0,0,0.35);
}

section[data-testid="stSidebar"] > div {
    background: transparent !important;
}

section[data-testid="stSidebar"] h1,
section[data-testid="stSidebar"] h2,
section[data-testid="stSidebar"] h3,
section[data-testid="stSidebar"] p,
section[data-testid="stSidebar"] span,
section[data-testid="stSidebar"] label {
    color: #ffffff !important;
}


/* ===================== CHAT BUBBLES ===================== */

div[data-testid="stChatMessage"] {
    border-radius: 20px !important;
    padding: 13px 18px !important;
    margin-top: 10px !important;
    margin-bottom: 10px !important;
    background: var(--glass-bg) !important;
    border: var(--glass-border) !important;
    box-shadow: var(--glass-shadow) !important;
    backdrop-filter: var(--glass-blur);
    -webkit-backdrop-filter: var(--glass-blur);
}

div[data-testid="stChatMessage"]:has(
    div[data-testid="stChatMessageAvatarUser"]
) {
    background: var(--glass-bg-user) !important;
    border: 1px solid rgba(255,226,196,0.38) !important;
}

div[data-testid="stChatMessage"]:has(
    div[data-testid="stChatMessageAvatarAssistant"]
) {
    background: var(--glass-bg) !important;
}

div[data-testid="stChatMessage"] > div,
div[data-testid="stChatMessage"] > div > div,
div[data-testid="stChatMessage"] > div > div > div {
    background: transparent !important;
    border: none !important;
}


/* ===================== TEXT ===================== */

div[data-testid="stChatMessage"] p,
div[data-testid="stChatMessage"] span,
div[data-testid="stChatMessage"] li,
div[data-testid="stChatMessage"] ol,
div[data-testid="stChatMessage"] ul {
    color: #ffffff !important;
    font-size: 16px !important;
    font-weight: 600 !important;
    line-height: 1.55 !important;
}

div[data-testid="stChatMessage"] strong {
    color: #ffffff !important;
    font-weight: 800 !important;
}

div[data-testid="stChatMessage"] h1,
div[data-testid="stChatMessage"] h2,
div[data-testid="stChatMessage"] h3,
div[data-testid="stChatMessage"] h4 {
    color: #ffffff !important;
    text-shadow: 0 2px 8px rgba(0,0,0,0.5);
}


/* ===================== TABLES (inside chat bubbles) ===================== */

div[data-testid="stChatMessage"] [data-testid="stMarkdownContainer"] {
    overflow-x: auto;
}

div[data-testid="stChatMessage"] table {
    width: 100%;
    border-collapse: separate !important;
    border-spacing: 0 !important;
    border: 1px solid rgba(255,255,255,0.30) !important;
    border-radius: 14px !important;
    overflow: hidden;
    background: rgba(255,255,255,0.04) !important;
    margin: 6px 0 4px 0;
}

div[data-testid="stChatMessage"] th {
    background: rgba(255,255,255,0.16) !important;
    color: #ffffff !important;
    font-size: 14px !important;
    font-weight: 800 !important;
    text-align: left !important;
    padding: 9px 12px !important;
    border: none !important;
    border-bottom: 1px solid rgba(255,255,255,0.28) !important;
    white-space: nowrap;
}

div[data-testid="stChatMessage"] td {
    color: #ffffff !important;
    font-size: 14px !important;
    font-weight: 600 !important;
    padding: 8px 12px !important;
    border: none !important;
    border-top: 1px solid rgba(255,255,255,0.12) !important;
    background: transparent !important;
}

div[data-testid="stChatMessage"] tr:hover td {
    background: rgba(255,255,255,0.07) !important;
}


/* ===================== AVATARS ===================== */

div[data-testid="stChatMessageAvatarUser"],
div[data-testid="stChatMessageAvatarAssistant"] {
    background: transparent !important;
    width: 40px !important;
    height: 40px !important;
    min-width: 40px !important;
}

div[data-testid="stChatMessageAvatarUser"] img,
div[data-testid="stChatMessageAvatarAssistant"] img {
    width: 38px !important;
    height: 38px !important;
    min-width: 38px !important;
    min-height: 38px !important;
    object-fit: cover !important;
    border-radius: 50% !important;
    box-shadow: 0 0 0 2px rgba(255,255,255,0.35);
}


/* ===================== PANELS (flows + confirmation) ===================== */

.st-key-flow_panel,
.st-key-confirm_panel,
.st-key-admin_panel,
.st-key-login_panel {
    background: var(--glass-bg) !important;
    border: var(--glass-border) !important;
    border-radius: 20px !important;
    padding: 16px 20px !important;
    margin-top: 12px !important;
    box-shadow: var(--glass-shadow) !important;
    backdrop-filter: var(--glass-blur);
    -webkit-backdrop-filter: var(--glass-blur);
}

.st-key-flow_panel h1, .st-key-flow_panel h2, .st-key-flow_panel h3,
.st-key-confirm_panel h1, .st-key-confirm_panel h2, .st-key-confirm_panel h3,
.st-key-flow_panel p, .st-key-flow_panel li, .st-key-flow_panel span,
.st-key-confirm_panel p, .st-key-confirm_panel li, .st-key-confirm_panel span,
.st-key-flow_panel label, .st-key-confirm_panel label {
    color: #ffffff !important;
}

.st-key-flow_panel h3,
.st-key-confirm_panel h3 {
    text-shadow: 0 2px 8px rgba(0,0,0,0.5);
}

[data-testid="stForm"] {
    background: rgba(255,255,255,0.05) !important;
    border: 1px solid rgba(255,255,255,0.28) !important;
    border-radius: 16px !important;
}

div[data-testid="stAlert"] {
    background:
        linear-gradient(135deg, rgba(255,255,255,0.12), rgba(255,255,255,0.03)),
        rgba(5, 8, 10, 0.50) !important;
    border: 1px solid rgba(255,255,255,0.32) !important;
    border-radius: 16px !important;
    backdrop-filter: blur(10px);
    -webkit-backdrop-filter: blur(10px);
}

div[data-testid="stAlert"] * {
    color: #ffffff !important;
}


/* ===================== INPUTS (inside panels) ===================== */

div[data-baseweb="input"],
div[data-baseweb="base-input"] {
    background: rgba(255,255,255,0.08) !important;
    border-radius: 12px !important;
}

div[data-baseweb="input"] {
    border: 1px solid rgba(255,255,255,0.40) !important;
}

div[data-baseweb="input"] input {
    color: #ffffff !important;
    -webkit-text-fill-color: #ffffff !important;
    background: transparent !important;
}

div[data-baseweb="input"] input::placeholder {
    color: rgba(255,255,255,0.55) !important;
    -webkit-text-fill-color: rgba(255,255,255,0.55) !important;
}


/* ===================== BUTTONS ===================== */

div.stButton > button,
[data-testid="stFormSubmitButton"] button {
    background:
        linear-gradient(135deg, rgba(255,255,255,0.24), rgba(255,255,255,0.07)) !important;
    color: #ffffff !important;
    border: 1px solid rgba(255,255,255,0.42) !important;
    border-radius: 14px !important;
    font-weight: 700 !important;
    box-shadow:
        0 4px 14px rgba(0,0,0,0.28),
        inset 0 1px 0 rgba(255,255,255,0.30) !important;
    backdrop-filter: blur(10px);
    -webkit-backdrop-filter: blur(10px);
    transition: background 0.18s ease, transform 0.18s ease, border-color 0.18s ease;
}

div.stButton > button p,
[data-testid="stFormSubmitButton"] button p {
    color: #ffffff !important;
}

div.stButton > button:hover,
[data-testid="stFormSubmitButton"] button:hover {
    background:
        linear-gradient(135deg, rgba(255,255,255,0.38), rgba(255,255,255,0.14)) !important;
    border-color: #ffffff !important;
    transform: translateY(-1px);
}

div.stButton > button:active,
[data-testid="stFormSubmitButton"] button:active {
    transform: translateY(0);
}


/* ===================== SEARCHING ===================== */

.searching-container {
    display: flex;
    align-items: center;
    gap: 10px;
    color: white;
    font-size: 16px;
    font-weight: 700;
}

.searching-text {
    color: white !important;
}

.ai-searching-dots {
    display: flex;
    gap: 5px;
}

.ai-searching-dots span {
    width: 7px;
    height: 7px;
    border-radius: 50%;
    background: white;
    animation: searchingDots 1.2s infinite ease-in-out;
}

.ai-searching-dots span:nth-child(1) { animation-delay: 0s; }
.ai-searching-dots span:nth-child(2) { animation-delay: 0.18s; }
.ai-searching-dots span:nth-child(3) { animation-delay: 0.36s; }

@keyframes searchingDots {
    0%, 100% { opacity: 0.25; transform: translateY(0); }
    25%      { opacity: 1;    transform: translateY(-4px); }
    50%      { opacity: 0.35; transform: translateY(0); }
}


/* ===================== CHAT INPUT ===================== */

/* 1. Remove the black bar behind the input: make everything in
      the bottom area transparent (including pseudo-elements). */
[data-testid="stBottom"],
[data-testid="stBottom"] *,
[data-testid="stBottom"]::before,
[data-testid="stBottom"]::after,
[data-testid="stBottom"] *::before,
[data-testid="stBottom"] *::after,
[data-testid="stBottomBlockContainer"] {
    background: transparent !important;
    background-color: transparent !important;
    background-image: none !important;
    box-shadow: none !important;
    backdrop-filter: none !important;
    -webkit-backdrop-filter: none !important;
}

/* 2. Lift the input a little off the bottom edge. */
[data-testid="stBottomBlockContainer"] {
    max-width: __MAXW__px !important;
    margin: auto !important;
    padding-bottom: 38px !important;
}

/* 3. Only the input box itself is drawn: dark glass, a little
      darker than the chat bubbles. */
[data-testid="stBottom"] [data-testid="stChatInput"] {
    background: var(--glass-input-bg) !important;
    border: 1px solid rgba(255,255,255,0.38) !important;
    border-radius: 18px !important;
    padding: 2px 4px !important;
    box-shadow:
        0 10px 30px rgba(0,0,0,0.45),
        inset 0 1px 0 rgba(255,255,255,0.18) !important;
    backdrop-filter: blur(16px) saturate(150%) !important;
    -webkit-backdrop-filter: blur(16px) saturate(150%) !important;
}

[data-testid="stBottom"] [data-testid="stChatInput"] > div {
    border: none !important;
    outline: none !important;
}

div[data-testid="stChatInput"] textarea {
    color: #ffffff !important;
    caret-color: #ffffff !important;
    font-size: 16px !important;
    font-weight: 600 !important;
}

div[data-testid="stChatInput"] textarea::placeholder {
    color: rgba(255,255,255,0.70) !important;
    opacity: 0.6 !important;
}

div[data-testid="stChatInput"] button {
    color: #ffffff !important;
}


/* ===================== MOBILE ===================== */

@media (max-width: 700px) {

    .block-container {
        padding-top: 105px !important;
        padding-left: 0.65rem !important;
        padding-right: 0.65rem !important;
        padding-bottom: 130px !important;
    }

    [data-testid="stBottomBlockContainer"] {
        padding-bottom: 24px !important;
    }

    header[data-testid="stHeader"] {
        height: 88px !important;
    }

    header[data-testid="stHeader"]::after {
        height: 74px;
        line-height: 74px;
        font-size: 20px;
        background-size: auto 70px;
        padding-left: __LOGO_PAD_SMALL__px;
    }

    .stApp:has(section[data-testid="stSidebar"][aria-expanded="true"]) header[data-testid="stHeader"]::after {
        left: 50%;
    }

    div[data-testid="stChatMessage"] {
        padding: 10px 14px !important;
        border-radius: 16px !important;
    }

    div[data-testid="stChatMessage"] p,
    div[data-testid="stChatMessage"] span,
    div[data-testid="stChatMessage"] li {
        font-size: 15px !important;
    }
}


/* ===================== ADMIN PAGE ===================== */

.st-key-admin_panel h1, .st-key-admin_panel h2, .st-key-admin_panel h3,
.st-key-admin_panel h4, .st-key-admin_panel h5, .st-key-admin_panel h6,
.st-key-admin_panel p, .st-key-admin_panel li, .st-key-admin_panel span,
.st-key-admin_panel label, .st-key-admin_panel strong,
.st-key-login_panel h1, .st-key-login_panel h2, .st-key-login_panel h3,
.st-key-login_panel p, .st-key-login_panel li, .st-key-login_panel span,
.st-key-login_panel label, .st-key-login_panel strong {
    color: #ffffff !important;
}

.st-key-admin_panel [data-testid="stCaptionContainer"] *,
.st-key-login_panel [data-testid="stCaptionContainer"] * {
    color: rgba(255,255,255,0.72) !important;
}

.st-key-admin_panel h5 {
    margin-top: 18px;
    text-shadow: 0 2px 8px rgba(0,0,0,0.5);
}

/* Tabs */
button[data-baseweb="tab"] {
    background: transparent !important;
}

button[data-baseweb="tab"] p {
    color: rgba(255,255,255,0.70) !important;
    font-weight: 700 !important;
}

button[data-baseweb="tab"][aria-selected="true"] p {
    color: #ffffff !important;
}

[data-baseweb="tab-highlight"] {
    background-color: #ffffff !important;
}

[data-baseweb="tab-border"] {
    background-color: rgba(255,255,255,0.25) !important;
}

/* Dropdowns */
div[data-baseweb="select"] > div {
    background: rgba(255,255,255,0.08) !important;
    border: 1px solid rgba(255,255,255,0.40) !important;
    border-radius: 12px !important;
}

div[data-baseweb="select"] * {
    color: #ffffff !important;
}

div[data-baseweb="select"] svg {
    fill: #ffffff !important;
}

/* Date / time pickers */
div[data-testid="stDateInput"] div[data-baseweb="input"],
div[data-testid="stTimeInput"] div[data-baseweb="input"] {
    background: rgba(255,255,255,0.08) !important;
}

/* File uploader */
[data-testid="stFileUploaderDropzone"] {
    background: rgba(255,255,255,0.06) !important;
    border: 1px dashed rgba(255,255,255,0.45) !important;
    border-radius: 14px !important;
}

[data-testid="stFileUploaderDropzone"] * {
    color: #ffffff !important;
}

/* Tables */
[data-testid="stDataFrame"] {
    border: 1px solid rgba(255,255,255,0.30);
    border-radius: 14px;
    overflow: hidden;
}

/* Download buttons match the other buttons */
[data-testid="stDownloadButton"] button {
    background:
        linear-gradient(135deg, rgba(255,255,255,0.24), rgba(255,255,255,0.07)) !important;
    color: #ffffff !important;
    border: 1px solid rgba(255,255,255,0.42) !important;
    border-radius: 14px !important;
    font-weight: 700 !important;
    box-shadow:
        0 4px 14px rgba(0,0,0,0.28),
        inset 0 1px 0 rgba(255,255,255,0.30) !important;
}

[data-testid="stDownloadButton"] button p {
    color: #ffffff !important;
}

[data-testid="stDownloadButton"] button:hover {
    background:
        linear-gradient(135deg, rgba(255,255,255,0.38), rgba(255,255,255,0.14)) !important;
    border-color: #ffffff !important;
}

/* Disabled buttons stay readable */
div.stButton > button:disabled,
[data-testid="stDownloadButton"] button:disabled {
    opacity: 0.45 !important;
}


/* ===================== SIDEBAR NAVIGATION ===================== */

/* Hide Streamlit's automatic page menu ("app" / "Admin") */
[data-testid="stSidebarNav"],
[data-testid="stSidebarNavItems"],
[data-testid="stSidebarNavSeparator"],
[data-testid="stSidebarNavViewButton"] {
    display: none !important;
}

/* Page links (Admin Panel / Back to Assistant) look like the other buttons */
[data-testid="stPageLink"] a {
    display: flex !important;
    justify-content: center !important;
    align-items: center !important;
    padding: 0.5rem 0.75rem !important;
    text-decoration: none !important;
    background:
        linear-gradient(135deg, rgba(255,255,255,0.24), rgba(255,255,255,0.07)) !important;
    border: 1px solid rgba(255,255,255,0.42) !important;
    border-radius: 14px !important;
    box-shadow:
        0 4px 14px rgba(0,0,0,0.28),
        inset 0 1px 0 rgba(255,255,255,0.30) !important;
    transition: background 0.18s ease, transform 0.18s ease;
}

[data-testid="stPageLink"] a p,
[data-testid="stPageLink"] a span {
    color: #ffffff !important;
    font-weight: 700 !important;
}

[data-testid="stPageLink"] a:hover {
    background:
        linear-gradient(135deg, rgba(255,255,255,0.38), rgba(255,255,255,0.14)) !important;
    border-color: #ffffff !important;
    transform: translateY(-1px);
}

/* The currently open section in the admin sidebar */
div.stButton > button[data-testid="stBaseButton-primary"],
div.stButton > button[kind="primary"] {
    background:
        linear-gradient(135deg, rgba(255,255,255,0.46), rgba(255,255,255,0.18)) !important;
    border: 1px solid #ffffff !important;
    box-shadow:
        0 0 0 1px rgba(255,255,255,0.35),
        0 6px 18px rgba(0,0,0,0.35),
        inset 0 1px 0 rgba(255,255,255,0.50) !important;
}
"""


# --------------------------------------------------
# AUTOFILL
# --------------------------------------------------

_AUTOFILL_JS = """
(function () {
    var doc = DOC_EXPRESSION;
    var host = doc.defaultView;

    if (host.__autofillOff) { return; }
    host.__autofillOff = true;

    var SKIP = ["checkbox", "radio", "file", "button", "submit", "range", "color", "hidden"];

    function prepare(el) {
        if (el.dataset.acDone || SKIP.indexOf(el.type) !== -1) { return; }
        el.dataset.acDone = "1";

        el.setAttribute("autocomplete", el.type === "password" ? "new-password" : "off");
        // browsers remember what was typed under a field name: give every box a throwaway one
        el.setAttribute("name", "f" + Math.random().toString(36).slice(2));
        el.setAttribute("autocorrect", "off");
        el.setAttribute("autocapitalize", "off");
        el.setAttribute("data-lpignore", "true");
        el.setAttribute("data-1p-ignore", "true");

        // read-only until clicked, so the browser has nothing to offer on load
        if (doc.activeElement !== el) { el.setAttribute("readonly", "readonly"); }
        el.addEventListener("focus", function () { el.removeAttribute("readonly"); });
        el.addEventListener("blur", function () { el.setAttribute("readonly", "readonly"); });
    }

    function apply() {
        doc.querySelectorAll("input, textarea").forEach(prepare);
    }

    apply();
    new MutationObserver(apply).observe(doc.body, { childList: true, subtree: true });
})();
"""


def _disable_autofill():
    """Stops the browser offering saved / previously typed values in any box.

/* The invisible element that carries the autofill-off script */
[data-testid="stHtml"]:has(script),
[data-testid="stElementContainer"]:has(> [data-testid="stHtml"] script) {
    position: absolute !important;
    height: 0 !important;
    width: 0 !important;
    margin: 0 !important;
    overflow: hidden !important;
}


/* ===================== POP-UP (welcome dialog) ===================== */

div[data-testid="stDialog"] div[role="dialog"] {
    background:
        linear-gradient(135deg, rgba(255,255,255,0.16), rgba(255,255,255,0.04)),
        rgba(8, 14, 18, 0.82) !important;
    backdrop-filter: blur(20px) saturate(150%);
    -webkit-backdrop-filter: blur(20px) saturate(150%);
    border: 1px solid rgba(255,255,255,0.35) !important;
    border-radius: 22px !important;
    box-shadow: 0 16px 48px rgba(0,0,0,0.55), inset 0 1px 0 rgba(255,255,255,0.28) !important;
}

div[data-testid="stDialog"] h1,
div[data-testid="stDialog"] h2,
div[data-testid="stDialog"] h3,
div[data-testid="stDialog"] p,
div[data-testid="stDialog"] span,
div[data-testid="stDialog"] label {
    color: #ffffff !important;
}

div[data-testid="stDialog"] button[aria-label="Close"],
div[data-testid="stDialog"] button[aria-label="Close"] svg {
    color: #ffffff !important;
    fill: #ffffff !important;
}
"""
    try:
        if "unsafe_allow_javascript" in inspect.signature(st.html).parameters:
            st.html(
                "<script>" + _AUTOFILL_JS.replace("DOC_EXPRESSION", "document") + "</script>",
                unsafe_allow_javascript=True
            )
        else:
            import streamlit.components.v1 as components
            components.html(
                "<script>" + _AUTOFILL_JS.replace("DOC_EXPRESSION", "window.parent.document") + "</script>",
                height=0
            )
    except Exception:
        pass


# --------------------------------------------------
# PUBLIC
# --------------------------------------------------

def apply_theme(title="Kinnaird Campus Assistant", max_width=950, background_path=None):
    assets = _load_assets()

    background_b64 = None

    if background_path is not None:
        background_b64 = _background_base64(str(background_path))

    if not background_b64:
        background_b64 = assets["background_b64"]

    if background_b64:
        background_css = _BACKGROUND_CSS.replace("__IMAGE__", background_b64)
    else:
        background_css = _BACKGROUND_FALLBACK_CSS

    ratio = assets.get("logo_ratio", 1.0)

    if assets["logo_b64"]:
        logo_url = 'url("data:image/png;base64,' + assets["logo_b64"] + '")'
        pad = int(round(90 * ratio)) + 10
        pad_small = int(round(70 * ratio)) + 8
    else:
        logo_url = "none"
        pad = pad_small = 0

    safe_title = str(title).replace("\\", "").replace('"', "").replace("\n", " ")

    css = (
        _APP_CSS
        .replace("__MAXW__", str(int(max_width)))
        .replace("__TITLE__", safe_title)
        .replace("__LOGO_URL__", logo_url)
        .replace("__LOGO_PAD_SMALL__", str(pad_small))
        .replace("__LOGO_PAD__", str(pad))
    )

    st.markdown(
        "<style>" + background_css + css + "</style>",
        unsafe_allow_html=True
    )

    _disable_autofill()