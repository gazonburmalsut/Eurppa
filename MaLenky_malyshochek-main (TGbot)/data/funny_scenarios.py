"""Funny / meme photo-set sub-scenarios — initial scaffold.

This module pencils in a "funny photo-set" StyleCard: a humour-leaning
category for famous movie tropes, classic internet memes and lighthearted
office vignettes (think "the office admires you" / "main character
energy"). The aim is to give clients a low-stakes, share-worthy result
that's still on-brand and identity-locked, not a costume party.

The plan, agreed with the product owner:

  • Tone of voice: tongue-in-cheek but tasteful — no obscene memes, no
    political imagery, no copyrighted character likenesses. We ride the
    cinematic vibe, not the trademark.
  • Scenarios live behind a sub-scenario picker (same pattern as
    ``russia_day`` / ``family_set``) so the bot/website chat can keep its
    flow predictable and the funny set stays opt-in.
  • This file is intentionally a SCAFFOLD with three pilot scenarios. The
    user will iterate on copy + add more in a follow-up turn; the wiring
    (style card, registry, website mirror) is already production-ready.

The funny-set StyleCard itself lives in ``data.styles`` (look for code
``funny_set``); this module just registers its scenarios and copy.
"""
from __future__ import annotations

from data.holiday_scenarios import (
    HolidayConfig,
    HolidayPickerCopy,
    HolidayScenario,
    build_holiday_prompt,
    register_holiday,
)


# ── 1. Офисный гений 2006 — over-the-top deal-of-the-century moment ─────
# User's brief: "Как будто только что заключил невозможную сделку на
# миллиард, все в эйфории, кто-то фоткает, кто-то в шоке, бегут
# обнимать, в воздухе падают купюры". Maximalist Scorsese-pastiche
# vibe, mid-2000s corporate aesthetic (CRT monitors, flip-phones, fluor).
_FUNNY_OFFICE_HERO = build_holiday_prompt(
    "Over-the-top peak-triumph moment in a 2000s-era corporate open-plan "
    "office — the kind of frame that screams 'just closed the impossible "
    "deal of the century'. "
    "Centre stage: the subject standing on top of a sturdy wooden desk in "
    "the middle of the office, arms thrown up in a wide triumphant V, "
    "head tilted slightly back with a euphoric grin. Wardrobe: a fitted "
    "dark grey or charcoal-navy mid-2000s power-suit with notch lapels, "
    "crisp white shirt, slim tie loosened at the collar, sleeves slightly "
    "pushed up on the forearms, polished black leather oxfords (or the "
    "female equivalent: a tailored mid-2000s pantsuit with a silk shell "
    "and pointed pumps). Confident, expensive but era-correct — no modern "
    "sneakers, no streetwear. "
    "Around the desk: a chaotic explosion of joy among 8–12 office "
    "colleagues in early-2000s business attire (suits with badge "
    "lanyards, blouses, pencil skirts). Each one with a clearly different "
    "reaction — ONE colleague holds up a flip-phone or compact digital "
    "camera taking a photo of the subject, ONE has both hands clutched to "
    "the sides of their head in jaw-dropped shock, TWO are gripping each "
    "other's shoulders mid-shout, THREE are mid-run from the side with "
    "arms wide for a hug, a few more are jumping with raised fists or "
    "applauding wildly. No two reactions identical; everyone clearly "
    "reacting to the subject. "
    "Air: dozens of green-and-white US dollar bills suspended in mid-air, "
    "raining down from the ceiling in soft motion-blur trails, a few "
    "already drifted onto desks and the carpet. Bills are blurry enough "
    "to read as 'money' without any readable serial numbers, faces or "
    "text. "
    "Setting: a mid-2000s open-plan office — beige carpet tiles, bulky "
    "CRT or thin-bezel LCD monitors at the edges of frame, fluorescent "
    "ceiling lights, glass-and-aluminium meeting-room walls in the "
    "background, a few rolling chairs knocked aside, manila folders "
    "scattered on a desk. No logos, no readable text on monitors, signs, "
    "badges or banknotes. "
    "Light: warm overhead fluorescent fill plus a single golden "
    "late-afternoon window-beam from camera-left raking across the "
    "desk-standing hero, soft long shadows pooling around the crowd. "
    "Camera: low wide-angle look-up at the subject on the desk, 35mm "
    "cinematic, shallow depth on the foreground colleagues, deeper focus "
    "on the hero, gentle anamorphic feel, vertical 3:4 framing. "
    "Mood: pure euphoric triumph, unhinged office celebration, "
    "deal-of-the-century energy, blockbuster comedy-drama still. "
    "Style: Scorsese-Wall-Street-pastiche — maximalist and theatrical but "
    "still grounded and premium, never campy; faces on colleagues stay "
    "natural and human, not cartoonish."
)


# ── 2. Уходит от взрыва — iconic action-movie cliche ──────────────────
# Placeholder per user brief: "Популярная сцена из фильма (пока придумай
# что нибудь), завтра пофиксим". Picked the iconic 90s/2000s action-poster
# trope (subject mid-stride, big orange explosion behind, no looking back).
# Strictly NO scorch marks or flames touching the subject — safe and cool.
_FUNNY_FILM_HERO = build_holiday_prompt(
    "Iconic action-cinema cliche — the hero walking away from a massive "
    "explosion without looking back, frozen in a poster-ready mid-stride. "
    "Wardrobe: a fitted dark leather jacket or tactical trench coat over "
    "a plain dark t-shirt, dark jeans or tactical trousers, heavy laced "
    "boots; absolutely no scorch marks, no smoke or flame on the clothes, "
    "clean and untouched. "
    "Pose: mid-stride walking confidently forward toward the camera, gaze "
    "straight at the lens with a calm, slightly weary half-smirk, hands "
    "relaxed at the sides or one casually shoved in a jacket pocket; "
    "jacket flaring slightly in the heat-wave behind. "
    "Setting: an industrial street, warehouse loading bay or rooftop at "
    "dusk; far in the background, a massive orange-yellow fireball is "
    "blooming — debris and embers floating in the heat-haze, drifting "
    "dust kicked up around the boots. The explosion stays at a safe "
    "distance from the subject; no flames touch the person. "
    "Light: warm orange back-rim light from the explosion painting a "
    "glowing edge around the hair, shoulders and jacket, casting a long "
    "forward-shadow toward the camera; cool deep-blue evening ambient "
    "light filling the front of the face for a strong colour-contrast "
    "key. "
    "Camera: low-angle 35mm cinematic, shallow depth of field, gentle "
    "anamorphic flare from the fireball, fine organic grain, vertical "
    "3:4 framing. "
    "Mood: confident, cool, unstoppable. Style: 90s–2000s blockbuster "
    "action poster — stylised but grounded, never campy or cartoonish, "
    "no comic-book outlines, no readable text or logos anywhere in the "
    "frame."
)


# ── 3. Tricolour film aesthetic — homage to "Three Colours" trilogy ────
# User wrote "белый синий красный" — Kieślowski's tricolour mood (Blue /
# White / Red). We do a single fused frame in the trilogy's palette: a
# romantic European-cinema portrait split across the three colours.
_FUNNY_TRICOLOUR_FILM = build_holiday_prompt(
    "Romantic European art-house film still in the spirit of the classic "
    "Three Colours trilogy — a portrait fused with the iconic white / blue "
    "/ red palette. "
    "Wardrobe: a clean ivory-white knit or shirt as the base, layered under "
    "a deep cobalt-blue mid-weight coat that hangs open; a single warm-red "
    "accent — a silk scarf, a knitted beanie, or a rose held loosely in "
    "the hand. The look is European-cinema understated, never costume-y. "
    "Setting: a moody rainy Parisian-style street at dusk — wet "
    "cobblestones reflecting deep blue and warm-red neon, a lit café "
    "across the street, soft rain-haze in the air. "
    "Light: cool blue ambient on the street, a warm-red practical key from "
    "camera-left painting one cheek and the scarf, a soft silver rim from "
    "behind. The three colours coexist in the same frame with the subject "
    "as the white anchor between them. "
    "Pose: standing under a streetlight with a quiet, contemplative gaze, "
    "one hand in the coat pocket, the other holding the red accent close "
    "to the chest. "
    "Camera: 35mm filmic, fine organic grain, vertical 3:4 framing, "
    "shallow depth of field. "
    "Style: Krzysztof Kieślowski-inspired colour story, romantic and "
    "melancholic, never glossy or over-saturated."
)


# ── Scenario tuple (order = how they appear in the picker) ─────────────
FUNNY_SCENARIOS: tuple[HolidayScenario, ...] = (
    HolidayScenario(
        code="office_hero",
        icon="💼",
        name="Гений офиса 2006",
        short_desc="Стоишь на столе, коллеги в эйфории, в воздухе падают купюры.",
        prompt=_FUNNY_OFFICE_HERO,
    ),
    HolidayScenario(
        code="film_hero",
        icon="💥",
        name="Уходит от взрыва",
        short_desc="Классика боевиков — кадр с оранжевым взрывом за спиной.",
        prompt=_FUNNY_FILM_HERO,
    ),
    HolidayScenario(
        code="tricolour_film",
        icon="🎞️",
        name="Белый · Синий · Красный",
        short_desc="Дань трилогии Кесьлёвского — тон-в-тон европейское кино.",
        prompt=_FUNNY_TRICOLOUR_FILM,
    ),
)


# ── Picker copy shown around the sub-scenario step ─────────────────────
FUNNY_PICKER = HolidayPickerCopy(
    title="😂 Кино, мемы и приколы",
    intro=(
        "Лёгкий смешной фотосет — без кринжа и косплея. AI собирает "
        "образ под выбранную сцену из мемов или кино, лицо и стиль "
        "остаются твоими. Готовый кадр можно смело постить — выглядит "
        "дорого, не дёшево."
    ),
    pick_hint="<b>Выбери сценарий:</b>",
    upload_hint=(
        "Отлично! Теперь прикрепи <strong>1–3 фото</strong> 👇\n"
        "<em>Лицо крупно, дневной свет, без жёстких фильтров — иначе "
        "AI может промахнуться по образу.</em>"
    ),
    photo_rules=(
        "📌 <b>Требования к фото:</b>\n"
        "▸ Лицо крупно, без очков и масок\n"
        "▸ Дневной свет, без фильтров\n"
        "▸ Один человек в кадре"
    ),
)


register_holiday(
    HolidayConfig(
        style_code="funny_set",
        scenarios=FUNNY_SCENARIOS,
        picker=FUNNY_PICKER,
    )
)
