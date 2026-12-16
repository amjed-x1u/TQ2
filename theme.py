"""TQ2 design tokens and the light theme (white surfaces, red primary actions).

One source of truth for colours, radii, spacing and type. ui.common.theme_css() and DECISION_COLORS read
from here, and .streamlit/config.toml mirrors the base colours. Change a value here, not on a page.

Colour meaning: red is the primary action colour and the icon-button ring. Red also marks genuine
security alerts (BLOCK, failed integrity checks), so a red primary button is never a warning on its own.
Amber means review, blue means confirm, green means low risk.
"""

TOKENS = {
    "bg": "#FFFFFF",          # primary background (white)
    "bg2": "#F8FAFC",         # secondary background
    "sidebar": "#F4F6F9",     # sidebar background
    "card": "#FFFFFF",        # card background
    "elevated": "#F1F5F9",    # elevated surface (hover, selected rows)
    "accent": "#DC2626",      # primary action (red, white text: 4.8:1)
    "accent2": "#B91C1C",     # secondary accent (deeper red), focus ring and highlights
    "text": "#0F172A",        # primary text (18:1 on white)
    "text2": "#475569",       # secondary text (7.6:1 on white)
    "muted": "#64748B",       # muted text: captions and decoration (4.8:1 on white)
    "border": "#E2E8F0",
    "success": "#15803D",     # text-safe green (5.0:1 on white)
    "warning": "#B45309",     # text-safe amber (5.0:1 on white)
    "danger": "#B91C1C",      # text-safe red (6.5:1 on white)
    "info": "#1D4ED8",        # confirm (5.2:1 on white)
    "on_accent": "#FFFFFF",   # text on primary buttons
    "glow_soft": "rgba(220,38,38,0.14)",  # decorative red halo
    "glow": "#DC2626",        # icon-button ring only (decorative, not a status colour)
}

RADIUS = {"control": "10px", "card": "16px", "pill": "999px"}
SPACE = {"xs": "4px", "sm": "8px", "md": "16px", "lg": "24px", "xl": "32px"}
SIDEBAR_WIDTH = "260px"

# Interface fonts. Inter for English and French, a Cairo or IBM Plex Sans Arabic face for Arabic.
# No web font is loaded: the stack falls back to the system font if the face is not installed.
FONT_LATIN = "Inter, 'Segoe UI', system-ui, -apple-system, sans-serif"
FONT_ARABIC = "'Cairo', 'IBM Plex Sans Arabic', 'Segoe UI', Tahoma, sans-serif"

# Decision colours. Each is paired with a word and an icon in the UI, so colour is never the only signal.
DECISION_COLORS = {
    "APPROVE": TOKENS["success"],
    "VERIFY": TOKENS["info"],
    "REVIEW": TOKENS["warning"],
    "BLOCK": TOKENS["danger"],
}


def theme_css():
    """Light theme: white surfaces, flat cards, solid slate primary button. The one glow is the red ring on round icon buttons."""
    t = TOKENS
    return f"""<style>
    :root {{
        --q-bg: {t['bg']}; --q-bg2: {t['bg2']}; --q-sidebar: {t['sidebar']}; --q-card: {t['card']};
        --q-elevated: {t['elevated']}; --q-accent: {t['accent']}; --q-accent2: {t['accent2']};
        --q-text: {t['text']}; --q-text2: {t['text2']}; --q-muted: {t['muted']}; --q-border: {t['border']};
        --q-success: {t['success']}; --q-warning: {t['warning']}; --q-danger: {t['danger']}; --q-info: {t['info']};
        --q-on-accent: {t['on_accent']};
        --q-font: {FONT_LATIN};
    }}
    .stApp {{ background: {t['bg']}; color: {t['text']}; font-family: var(--q-font); }}
    [data-testid="stHeader"] {{ background: transparent; }}
    [data-testid="stSidebar"] {{
        background: {t['sidebar']} !important; border-right: 1px solid {t['border']};
        width: {SIDEBAR_WIDTH};
    }}
    h1, h2, h3 {{ letter-spacing: -0.01em; font-weight: 650; color: {t['text']}; }}
    p, label, li {{ line-height: 1.55; }}
    [data-testid="stMetric"] {{
        background: {t['card']}; border: 1px solid {t['border']} !important; border-radius: {RADIUS['card']};
        padding: 16px 20px;
    }}
    [data-testid="stMetricValue"] {{ font-weight: 650; font-size: 1.75rem; line-height: 1.2; color: {t['text']}; }}
    [data-testid="stMetricLabel"] p {{ font-size: 0.85rem; color: {t['text2']}; }}
    div[data-testid="stVerticalBlockBorderWrapper"]:has(> div > div > [data-testid="stVerticalBlock"]) {{
        background: {t['card']}; border: 1px solid {t['border']}; border-radius: {RADIUS['card']};
    }}
    .stButton > button, .stFormSubmitButton > button {{
        border-radius: {RADIUS['control']}; min-height: 40px; font-weight: 600;
        border: 1px solid {t['border']}; background: {t['elevated']}; color: {t['text']};
    }}
    .stButton > button:hover, .stFormSubmitButton > button:hover {{ border-color: {t['accent']}; }}
    .stButton > button:focus-visible, .stFormSubmitButton > button:focus-visible {{
        outline: 2px solid {t['accent2']}; outline-offset: 2px;
    }}
    .stButton > button[kind^="primary"], .stFormSubmitButton > button[kind^="primary"] {{
        background: {t['accent']}; border-color: {t['accent']}; color: {t['on_accent']};
        box-shadow: 0 0 0 3px {t['glow_soft']}, 0 0 16px rgba(220,38,38,0.40);
    }}
    .stButton > button[kind^="primary"]:hover, .stFormSubmitButton > button[kind^="primary"]:hover {{
        background: {t['accent2']}; border-color: {t['accent2']}; color: {t['on_accent']};
        box-shadow: 0 0 0 3px {t['glow_soft']}, 0 0 22px rgba(220,38,38,0.55);
    }}
    .stButton > button:disabled, .stFormSubmitButton > button:disabled {{ opacity: 0.45; }}
    /* Narrow content: columns wrap into rows of two so metric values stay readable. Measured on the page's own
       width (a container query), so a wide screen with the sidebar open keeps its four columns. */
    [data-testid="stMainBlockContainer"] {{ container-type: inline-size; }}
    @container (max-width: 760px) {{
        [data-testid="stHorizontalBlock"] {{ flex-wrap: wrap; }}
        [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {{ min-width: 46% !important; flex: 1 1 46% !important; }}
    }}
    @container (max-width: 520px) {{
        [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {{ min-width: 100% !important; flex: 1 1 100% !important; }}
    }}
    .q-hero .q-kicker {{ color: {t['text2']}; font-size: 0.95rem; }}
    .q-hero .q-name {{ font-size: 2.1rem; font-weight: 650; margin: 0.15rem 0 0.4rem; }}
    .q-hero .q-sub {{ color: {t['text2']}; line-height: 1.5; }}
    .q-pill {{ display: inline-block; padding: 4px 12px; border-radius: {RADIUS['pill']}; font-size: 0.85rem;
              background: {t['elevated']}; border: 1px solid {t['border']}; color: {t['text2']}; }}
    .q-date {{ font-size: 1.6rem; font-weight: 600; }}
    .q-muted {{ color: {t['text2']}; font-size: 0.9rem; }}
    /* Round icon buttons: light glass, dark icon, red glow ring. Applied by ui.common.icon_button(); the button sits inside a nested tooltip wrapper, so a descendant selector is used. */
    div[class*="st-key-q_icon_"] button {{
        width: 48px; height: 48px; min-height: 48px; min-width: 48px; padding: 0; border-radius: 999px;
        background: linear-gradient(180deg, #FFFFFF 0%, #EEF2F7 100%); color: {t['text']};
        border: 1px solid {t['border']}; box-shadow: 0 0 0 3px rgba(220,38,38,0.12), 0 0 14px rgba(220,38,38,0.35),
                                                     inset 0 1px 0 #FFFFFF;
    }}
    div[class*="st-key-q_icon_"] button:hover {{
        box-shadow: 0 0 0 3px rgba(220,38,38,0.22), 0 0 22px rgba(220,38,38,0.55), inset 0 1px 0 #FFFFFF;
        border-color: {t['glow']};
    }}
    div[class*="st-key-q_icon_"] button:disabled {{ opacity: 0.4; box-shadow: none; }}
    div[class*="st-key-q_icon_"] button span[data-testid="stIconMaterial"] {{ font-size: 22px; }}
    </style>"""


def admin_css():
    """Light glass surfaces with a soft red glow, after the reference picture (both views).

    White stays the ground. Cards, metrics, inputs, tabs and expanders get a white-to-mist gradient, a hairline
    border and a red halo under the bottom edge; buttons become pills. Loaded by streamlit_app.py in both views;
    customer_css() adds what only the customer pages have."""
    t = TOKENS
    glass = "linear-gradient(180deg, #FFFFFF 0%, #F6F8FB 100%)"
    halo = "0 10px 24px -14px rgba(220,38,38,0.45), 0 1px 0 rgba(255,255,255,0.9) inset"
    halo_hover = "0 14px 30px -12px rgba(220,38,38,0.60), 0 1px 0 rgba(255,255,255,0.9) inset"
    focus = f"0 0 0 3px {t['glow_soft']}, 0 0 14px rgba(220,38,38,0.35)"
    return f"""<style>
    /* Dashboard: the welcome panel and the three "needs attention" tiles */
    .q-dash-hero {{ background: {glass}; border: 1px solid {t['border']}; border-top: 4px solid {t['accent']};
        border-radius: 22px; padding: 22px 26px 18px; box-shadow: {halo}; margin-bottom: 0.5rem; }}
    div[class*="st-key-dash_glance_"] h3 {{ padding: 0; margin: 0.1rem 0 0; font-size: 2rem; }}
    div[class*="st-key-dash_glance_"] {{ border-radius: 18px; }}
    div.st-key-dash_empty {{ border-style: dashed; text-align: start; }}
    /* Cards and metrics: glass panels with a red halo underneath */
    [data-testid="stMetric"],
    div[data-testid="stVerticalBlockBorderWrapper"]:has(> div > div > [data-testid="stVerticalBlock"]) {{
        background: {glass}; border: 1px solid {t['border']} !important; border-radius: 18px;
        box-shadow: {halo}; transition: box-shadow 0.2s ease;
    }}
    [data-testid="stMetric"]:hover {{ box-shadow: {halo_hover}; }}
    /* Buttons: pills; secondary ones are glass with a red glow on hover */
    .stButton > button, .stFormSubmitButton > button, .stDownloadButton > button {{ border-radius: 999px; }}
    .stButton > button:not([kind^="primary"]), .stFormSubmitButton > button:not([kind^="primary"]),
    .stDownloadButton > button {{
        background: {glass}; border: 1px solid {t['border']}; box-shadow: 0 1px 2px rgba(15,23,42,0.06);
    }}
    .stButton > button:not([kind^="primary"]):hover, .stFormSubmitButton > button:not([kind^="primary"]):hover,
    .stDownloadButton > button:hover {{ border-color: {t['accent']}; box-shadow: {focus}; color: {t['text']}; }}
    /* Inputs, selects and text areas: rounded glass fields that glow red when focused */
    [data-baseweb="input"], [data-baseweb="select"] > div, [data-baseweb="textarea"] {{
        border-radius: 12px !important; background: {glass} !important;
        box-shadow: 0 8px 18px -14px rgba(220,38,38,0.40);
    }}
    [data-baseweb="input"]:focus-within, [data-baseweb="select"] > div:focus-within,
    [data-baseweb="textarea"]:focus-within {{ border-color: {t['accent']} !important; box-shadow: {focus}; }}
    /* Tabs: one rounded bar; the selected tab is red with a glowing underline */
    [data-baseweb="tab-list"] {{
        background: {glass}; border: 1px solid {t['border']}; border-radius: 14px; padding: 4px 6px; gap: 4px;
    }}
    button[data-baseweb="tab"] {{ border-radius: 10px; padding: 6px 14px; }}
    button[data-baseweb="tab"][aria-selected="true"] {{
        color: {t['accent']}; background: rgba(220,38,38,0.06);
        box-shadow: 0 8px 14px -10px rgba(220,38,38,0.70);
    }}
    [data-baseweb="tab-highlight"] {{ background-color: {t['accent']}; box-shadow: 0 0 10px rgba(220,38,38,0.7); }}
    [data-baseweb="tab-border"] {{ display: none; }}
    /* Expanders and alerts: glass panels */
    [data-testid="stExpander"] details {{
        background: {glass}; border: 1px solid {t['border']}; border-radius: 14px; box-shadow: {halo};
    }}
    [data-testid="stAlert"] {{ border-radius: 14px; box-shadow: 0 8px 20px -16px rgba(15,23,42,0.35); }}
    /* Data tables: rounded frame */
    [data-testid="stDataFrame"] {{ border-radius: 14px; overflow: hidden; box-shadow: {halo}; }}
    </style>"""


SOFT = {"ground": "#E3E8EF", "dark": "#C2CAD6", "light": "#FFFFFF", "text": "#1F2937", "muted": "#4B5565"}


def soft_css():
    """Admin view: soft neumorphic surfaces on one grey-blue ground (the "Neumorphism AI dashboard" design).

    Loaded last in both views (after admin_css() and, for customers, customer_css()), so the bank admin and the
    customer pages share one look. Panels look raised (a dark shadow down-right, a white one up-left); fields, tracks
    and the selected sidebar page look pressed in. Red stays the one accent, for what matters now.
    Colours pass contrast on the ground: text 13:1, muted text 6:1, red #B91C1C 5:1."""
    t, g = TOKENS, SOFT
    up = f"9px 9px 18px {g['dark']}, -9px -9px 18px {g['light']}"
    up_sm = f"5px 5px 10px {g['dark']}, -5px -5px 10px {g['light']}"
    dn = f"inset 5px 5px 10px {g['dark']}, inset -5px -5px 10px {g['light']}"
    return f"""<style>
    /* One ground for the whole admin view */
    [data-testid="stApp"], [data-testid="stHeader"], [data-testid="stSidebar"] > div:first-child,
    [data-testid="stBottomBlockContainer"] {{ background: {g['ground']} !important; }}
    [data-testid="stSidebar"] {{ border-right: 0 !important; box-shadow: {up}; }}
    /* Sidebar pages: soft pills; the open page is pressed in and red */
    [data-testid="stSidebarNavLink"] {{ border-radius: 14px; }}
    [data-testid="stSidebarNavLink"][aria-current="page"] {{ background: {g['ground']} !important; box-shadow: {dn}; }}
    [data-testid="stSidebarNavLink"][aria-current="page"] span {{ color: {t['accent2']} !important; font-weight: 600; }}
    /* Panels and metrics: raised */
    [data-testid="stMetric"], [data-testid="stLayoutWrapper"] > [data-testid="stVerticalBlock"],
    div[data-testid="stVerticalBlockBorderWrapper"]:has(> div > div > [data-testid="stVerticalBlock"]),
    [data-testid="stExpander"] details, .q-dash-hero {{
        background: {g['ground']} !important; border: 0 !important; border-radius: 22px; box-shadow: {up} !important;
    }}
    [data-testid="stMetric"]:hover {{ box-shadow: {up} !important; }}
    .q-dash-hero {{ border-top: 0 !important; }}
    [data-testid="stLayoutWrapper"] > div.st-key-dash_empty {{ box-shadow: {dn} !important; }}
    /* Buttons and page links: raised pills that press in; the main button keeps the red */
    .stButton > button, .stFormSubmitButton > button, .stDownloadButton > button, [data-testid="stPageLink"] a {{
        background: {g['ground']} !important; border: 0 !important; border-radius: 999px !important;
        box-shadow: {up_sm} !important; color: {g['text']} !important;
    }}
    /* The main action of a page is a solid red pill (white text, 6.4:1), so the next step is never hard to find */
    .stButton > button[kind^="primary"], .stFormSubmitButton > button[kind^="primary"] {{
        background: {t['accent2']} !important; color: #FFFFFF !important; font-weight: 600; }}
    .stButton > button[kind^="primary"] *, .stFormSubmitButton > button[kind^="primary"] * {{ color: #FFFFFF !important; }}
    .stButton > button[kind^="primary"]:disabled {{ background: {g['ground']} !important; }}
    .stButton > button[kind^="primary"]:disabled * {{ color: {g['text']} !important; opacity: 0.55; }}
    .stButton > button:hover, .stFormSubmitButton > button:hover, [data-testid="stPageLink"] a:hover {{
        box-shadow: {up_sm}, 0 0 0 2px {t['glow_soft']} !important; }}
    .stButton > button:active, .stFormSubmitButton > button:active, [data-testid="stPageLink"] a:active {{ box-shadow: {dn} !important; }}
    .stButton > button:disabled {{ box-shadow: {dn} !important; }}
    /* Fields, tabs and segmented controls: pressed-in tracks; the chosen item is raised */
    [data-baseweb="input"], [data-baseweb="select"] > div, [data-baseweb="textarea"],
    [data-testid="stSelectbox"] div:has(> input), [data-testid="stMultiSelect"] div:has(> input) {{
        background: {g['ground']} !important; border: 0 !important; box-shadow: {dn} !important; border-radius: 14px !important;
    }}
    [data-baseweb="input"] input, [data-baseweb="textarea"] textarea, [data-baseweb="base-input"] {{ background: transparent !important; }}
    [data-baseweb="input"]:focus-within, [data-baseweb="select"] > div:focus-within, [data-baseweb="textarea"]:focus-within {{
        box-shadow: {dn}, 0 0 0 2px {t['accent']} !important; }}
    [data-baseweb="tab-list"] {{ background: {g['ground']}; border: 0; box-shadow: {dn}; border-radius: 16px; }}
    button[data-baseweb="tab"][aria-selected="true"] {{ background: {g['ground']}; box-shadow: {up_sm}; color: {t['accent2']}; }}
    [data-baseweb="tab-highlight"] {{ display: none; }}
    [data-testid="stButtonGroup"] div:has(> button) {{ background: {g['ground']}; border-radius: 999px; box-shadow: {dn}; padding: 4px; gap: 4px; }}
    [data-testid="stButtonGroup"] button {{ background: transparent !important; border: 0 !important; border-radius: 999px !important; }}
    [data-testid="stButtonGroup"] button[aria-checked="true"] {{ background: {g['ground']} !important; box-shadow: {up_sm}; color: {t['accent2']} !important; }}
    /* Customer: the payment card keeps a red line on top (money moves there); sign chips are soft pills */
    [data-testid="stLayoutWrapper"] > div.st-key-cust_pay_card {{ border-top: 4px solid {t['accent2']} !important; }}
    button[data-variant="pills"] {{ background: {g['ground']} !important; border: 0 !important; box-shadow: {up_sm} !important; }}
    button[data-variant="pills"][aria-pressed="true"] {{ box-shadow: {dn} !important; color: {t['accent2']} !important; }}
    [data-testid="stTextArea"] div:has(> textarea) {{ background: {g['ground']} !important; border: 0 !important; box-shadow: {dn}; border-radius: 16px; }}
    [data-testid="stTextArea"] textarea {{ background: transparent !important; }}
    [data-testid="stFileUploaderDropzone"] {{ background: {g['ground']} !important; border: 0 !important; box-shadow: {dn}; border-radius: 16px; }}
    /* Tables: a raised frame */
    [data-testid="stDataFrame"] {{ border-radius: 16px; box-shadow: {up}; }}
    </style>"""


def customer_css():
    """Customer view extras on top of admin_css(): the payment card, the warning-sign chips, the scam warning.

    The payment card (container key "cust_pay_card") is the one place where money moves, so it gets the
    strongest glass and a red line on top. Chips are glass pills; a ticked chip turns red, like the picture's
    selected control. Colour never carries meaning alone: every chip and warning keeps its words."""
    t = TOKENS
    glass = "linear-gradient(180deg, #FFFFFF 0%, #F6F8FB 100%)"
    halo_strong = "0 18px 40px -18px rgba(220,38,38,0.55), 0 1px 0 rgba(255,255,255,0.9) inset"
    return f"""<style>
    /* The payment card: strongest glass, red line on top */
    div.st-key-cust_pay_card {{
        background: {glass}; border: 1px solid {t['border']}; border-top: 4px solid {t['accent']};
        border-radius: 22px; padding: 18px 20px 14px; box-shadow: {halo_strong};
    }}
    div.st-key-cust_pay_card h3 {{ letter-spacing: -0.01em; }}
    /* Warning-sign chips (st.pills): glass pills, red when ticked */
    button[data-variant="pills"] {{
        background: {glass}; border: 1px solid {t['border']}; border-radius: 999px;
        box-shadow: 0 6px 14px -12px rgba(220,38,38,0.45); transition: box-shadow 0.2s ease, border-color 0.2s;
    }}
    /* Long labels wrap instead of being cut: a payer must read the whole warning sign, also on a phone */
    button[data-variant="pills"] {{ height: auto; max-width: 100%; padding-top: 6px; padding-bottom: 6px; }}
    button[data-variant="pills"] * {{
        white-space: normal !important; overflow: visible !important; text-overflow: clip !important;
        text-align: start;
    }}
    button[data-variant="pills"]:hover {{ border-color: {t['accent']}; box-shadow: 0 0 0 3px {t['glow_soft']}; }}
    button[data-variant="pills"][aria-pressed="true"] {{
        background: rgba(220,38,38,0.08) !important; border-color: {t['accent']} !important;
        color: {t['accent2']} !important;
        box-shadow: 0 0 0 3px {t['glow_soft']}, 0 8px 18px -10px rgba(220,38,38,0.6) !important;
    }}
    /* Popovers (report a scam): glass panel */
    [data-testid="stPopoverBody"] {{ border-radius: 16px; box-shadow: {halo_strong}; }}
    </style>"""
