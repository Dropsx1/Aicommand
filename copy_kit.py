from __future__ import annotations

from html import escape

VIBE_OPTIONS: tuple[tuple[str, str], ...] = (
    ("playful", "Playful & Flirty"),
    ("bold", "Bold & Confident"),
    ("mysterious", "Mysterious & Late-Night"),
    ("sweet", "Sweet & Affectionate"),
)

LOOK_OPTIONS: tuple[tuple[str, str], ...] = (
    ("glam", "Glam & Dressed Up"),
    ("girl_next_door", "Girl Next Door"),
    ("alt_edge", "Alt & Edgy"),
    ("luxury", "Luxury & High-Fashion"),
)

READINESS_OPTIONS: tuple[tuple[str, str], ...] = (
    ("ready", "Yes, I'm 18+ & Ready"),
    ("browsing", "Just Browsing"),
)

VIBE_LABELS: dict[str, str] = dict(VIBE_OPTIONS)
LOOK_LABELS: dict[str, str] = dict(LOOK_OPTIONS)

VIBE_FLAVOR: dict[str, str] = {
    "playful": "witty teasing and effortless late-night banter",
    "bold": "confident energy that takes the lead right away",
    "mysterious": "slow-burn intrigue and private after-hours charm",
    "sweet": "warm, attentive chemistry that feels personal",
}

LOOK_FLAVOR: dict[str, str] = {
    "glam": "polished evening glam aesthetic",
    "girl_next_door": "effortless natural girl-next-door charm",
    "alt_edge": "bold alt-edge style",
    "luxury": "sleek luxury lifestyle aesthetic",
}

JOIN_REQUEST_CTA_LABEL = "Start 30-Sec Vibe Match"
BROWSING_SWITCH_CTA_LABEL = "Actually, Show My Match (18+)"
REVEAL_CTA_LABEL = "Unlock Private Match Now"
RECOVERY_CTA_LABEL = "Claim Your Private Match"
SEARCHING_TEXT = "Matching your vibe..."


def _safe_name(first_name: str | None) -> str:
    if not first_name:
        return "there"
    cleaned = first_name.strip()
    return escape(cleaned) if cleaned else "there"


def join_request_dm_text(first_name: str | None) -> str:
    name = _safe_name(first_name)
    return (
        f"You're in, <b>{name}</b> — welcome to the private channel.\n\n"
        "Before you scroll, want a personalized 18+ match tuned to your exact vibe and look? "
        "It takes 3 quick taps and unlocks a private invite right away."
    )


def step1_text(first_name: str | None) -> str:
    name = _safe_name(first_name)
    return (
        f"Hey <b>{name}</b> — let's dial in your private match.\n\n"
        "<b>Step 1 of 3:</b> What kind of vibe catches your attention first?"
    )


def step2_text(vibe_code: str) -> str:
    vibe_label = VIBE_LABELS.get(vibe_code, vibe_code)
    return (
        f"Noted: <b>{escape(vibe_label)}</b>.\n\n"
        "<b>Step 2 of 3:</b> Which aesthetic are you drawn to most?"
    )


def step3_text(vibe_code: str, look_code: str) -> str:
    vibe_label = VIBE_LABELS.get(vibe_code, vibe_code)
    look_label = LOOK_LABELS.get(look_code, look_code)
    return (
        f"Vibe locked: <b>{escape(vibe_label)}</b> + <b>{escape(look_label)}</b>.\n\n"
        "<b>Step 3 of 3:</b> Quick check — this private access is strictly for adults (18+). "
        "Are you 18+ and ready to see your match now?"
    )


BROWSING_TEXT = (
    "No rush at all — feel free to look around.\n\n"
    "Your preferences are saved for now. Whenever you're ready to unlock your private match, "
    "tap the button below or send /start anytime."
)


def reveal_caption(vibe_code: str, look_code: str) -> str:
    vibe_label = VIBE_LABELS.get(vibe_code, vibe_code)
    look_label = LOOK_LABELS.get(look_code, look_code)
    vibe_desc = VIBE_FLAVOR.get(vibe_code, "high-chemistry conversation")
    look_desc = LOOK_FLAVOR.get(look_code, "curated private aesthetic")
    return (
        "<b>Your Private Match Is Ready (18+)</b>\n\n"
        f"Matched for <b>{escape(vibe_label)}</b> energy and a <b>{escape(look_label)}</b> style — "
        f"expect {escape(vibe_desc)} paired with a {escape(look_desc)}.\n\n"
        "Tap below to open your private invite now."
    )


def recovery_text(vibe_code: str | None, look_code: str | None) -> str:
    if vibe_code and look_code:
        vibe_label = VIBE_LABELS.get(vibe_code, vibe_code)
        look_label = LOOK_LABELS.get(look_code, look_code)
        match_line = (
            f"Your <b>{escape(vibe_label)}</b> + <b>{escape(look_label)}</b> match is still waiting.\n\n"
        )
    else:
        match_line = "Your private match spot is still open.\n\n"

    return (
        "Quick heads-up — you didn't open your private invite earlier.\n\n"
        f"{match_line}"
        "Tap below while this link is still active (18+ only)."
    )
