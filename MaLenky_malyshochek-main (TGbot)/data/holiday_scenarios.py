"""Generic holiday-scenario infrastructure.

Each holiday-themed StyleCard (e.g. ``russia_day``, ``family_set``) ships
a tuple of ``HolidayScenario`` instances that the user can pick from a
sub-scenario picker in the bot/website. Scenarios optionally support a
binary "variant" choice (uniform A/B, traditional/contemporary, indoor/
outdoor, ribbon/bouquet, etc.) — when both ``variant_a`` and ``variant_b``
are set, the picker shows an extra step before going to references.

The prompts are written as natural prose with an explicit "no text" tail
to keep Gemini Flash Image / Nano Banana from rendering captions onto
the frame (a known failure mode when a quoted slogan or a date appears
in the prompt).

Each holiday StyleCard registers its config into ``_REGISTRY`` so the
generic handler / website helpers can resolve scenarios by code without
hard-coding individual modules.
"""
from __future__ import annotations

from dataclasses import dataclass

from data.styles import IDENTITY_LOCK, SCENE_FIDELITY


# Tail that strips any rendered typography / banners / dates from the frame.
# Holiday scenarios sometimes mention dates / names / national symbols in
# the scene body, which can leak as rendered text — we suppress that here
# in addition to the global SCENE_FIDELITY guard.
NO_TEXT_TAIL = (
    " Important: the image must contain absolutely no text, captions, dates, "
    "numbers, slogans, banners with letters, watermarks, logos, brand marks, "
    "engraved inscriptions or any written characters of any kind anywhere in "
    "the frame. The result must be purely photographic, with no typography "
    "or graphic overlays."
)


# Standard technical / beauty tail mirrored from data.styles._TECH_SUFFIX.
TECH_TAIL = (
    " Output: photo-realistic, razor-sharp focus on the face, natural fine "
    "skin texture (visible pores), accurate anatomy, premium magazine "
    "quality, vertical 3:4 framing, 2K resolution. Beauty standard: "
    "contemporary editorial natural beauty — magazine-grade but human, no "
    "CGI plastic look, no anime eyes, no FaceTune smoothing, no airbrushed "
    "wax-figure skin."
)


def build_holiday_prompt(scene_body: str, *, lead: str | None = None) -> str:
    """Compose a Gemini-ready holiday prompt.

    Block order mirrors ``data.styles._seed`` (front-loaded identity lock
    to win Gemini's "beautify by default" attention budget):
      1. Identity block — either the standard single-person ``IDENTITY_LOCK``
         or, if ``lead`` is passed, a fully-formed override (e.g.
         the multi-face ``_FAMILY_LEAD``). ``lead`` REPLACES the standard
         identity lock to avoid duplicating instructions.
      2. SCENE tag + scene body.
      3. SCENE_FIDELITY tail — anti-phantom-additions / anti-extra-limbs.
      4. NO_TEXT_TAIL — holiday-specific anti-typography tail.
      5. TECH_TAIL — output format + beauty standard.
    """
    identity_block = lead if lead is not None else IDENTITY_LOCK
    return (
        identity_block
        + " SCENE — photorealistic editorial portrait of the SAME "
        "exact person(s) shown in the attached reference photo(s), "
        "RESTYLED for a new scene. Use the face(s), hair colour and "
        "hair length from the references; replace the subject(s)' "
        "clothing, accessories, makeup and the entire background with "
        "what the scene below specifies. Do NOT keep the outfit, "
        "jewellery, hairstyling extras or environment visible in the "
        "reference photos — the scene wardrobe takes priority over "
        "whatever the subject(s) happen to be wearing in the "
        "reference. Scene: "
        + scene_body.strip()
        + " "
        + SCENE_FIDELITY
        + NO_TEXT_TAIL
        + TECH_TAIL
    )


@dataclass(frozen=True)
class HolidayVariant:
    """One side of a binary scenario variant choice (e.g. uniform A/B)."""

    key: str          # "a" or "b" — must match the suffix in callback data
    icon: str         # emoji shown on the inline button
    label: str        # short human-readable name (e.g. "Лента-триколор")
    short_desc: str   # 1-line description used on the order card
    prompt: str       # full Gemini-ready prompt text


@dataclass(frozen=True)
class HolidayScenario:
    """A sub-scenario inside a holiday-themed StyleCard."""

    code: str
    icon: str
    name: str
    short_desc: str
    prompt: str
    variant_a: HolidayVariant | None = None
    variant_b: HolidayVariant | None = None

    @property
    def supports_variant_choice(self) -> bool:
        return self.variant_a is not None and self.variant_b is not None

    def prompt_for_variant(self, variant_key: str | None) -> str:
        if variant_key == "a" and self.variant_a:
            return self.variant_a.prompt
        if variant_key == "b" and self.variant_b:
            return self.variant_b.prompt
        return self.prompt

    def short_desc_for_variant(self, variant_key: str | None) -> str:
        if variant_key == "a" and self.variant_a:
            return self.variant_a.short_desc
        if variant_key == "b" and self.variant_b:
            return self.variant_b.short_desc
        return self.short_desc

    def variant(self, variant_key: str | None) -> HolidayVariant | None:
        if variant_key == "a":
            return self.variant_a
        if variant_key == "b":
            return self.variant_b
        return None


@dataclass(frozen=True)
class HolidayPickerCopy:
    """Localised copy strings shown around the sub-scenario picker step."""

    title: str          # bold header in the picker message ("🎉 12 июня · …")
    intro: str          # paragraph below the header explaining the holiday
    pick_hint: str      # "<b>Выбери сценарий:</b>" line above the keyboard
    upload_hint: str    # message text after the user picks a (sub)scenario
    photo_rules: str    # bullet list shown next to the upload prompt
    custom_label: str = "✍️ Свой сценарий"
    back_to_styles_label: str = "↩️ К стилям"
    back_to_picker_label: str = "↩️ К сценариям"


@dataclass(frozen=True)
class HolidayConfig:
    """Per-style configuration registered into the global holiday registry."""

    style_code: str
    scenarios: tuple[HolidayScenario, ...]
    picker: HolidayPickerCopy


# Global style_code -> HolidayConfig registry, populated at import time by
# each holiday module (russia_day_scenarios, family_scenarios, …).
_REGISTRY: dict[str, HolidayConfig] = {}


def register_holiday(config: HolidayConfig) -> None:
    """Register a holiday config under ``config.style_code`` (idempotent)."""
    _REGISTRY[config.style_code] = config


def get_holiday_config(style_code: str) -> HolidayConfig | None:
    return _REGISTRY.get(style_code)


def get_holiday_scenario(style_code: str, scenario_code: str) -> HolidayScenario | None:
    cfg = _REGISTRY.get(style_code)
    if not cfg:
        return None
    for sc in cfg.scenarios:
        if sc.code == scenario_code:
            return sc
    return None


def is_holiday_style(style_code: str) -> bool:
    return style_code in _REGISTRY


def all_holiday_codes() -> tuple[str, ...]:
    return tuple(_REGISTRY.keys())
