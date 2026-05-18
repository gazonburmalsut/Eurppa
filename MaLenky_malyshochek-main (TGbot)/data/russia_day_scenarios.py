"""Russia Day (12 June) sub-scenarios — same set used on the website.

12 June marks the anniversary of the 1990 Declaration of State Sovereignty
of the RSFSR; today it is celebrated as the Russia Day public holiday.

The scenarios stay deliberately apolitical and contemporary: a warm summer
look, smart everyday clothing with a discreet tricolour accent, and
recognisable but neutral cityscapes (Red Square, Sparrow Hills, Moskva
embankment, summer park, Neva embankment in Saint Petersburg). No state
emblems, no leaders, no military uniforms — just a festive summer portrait.

Each scenario produces a Gemini-ready prompt via
``data.holiday_scenarios.build_holiday_prompt`` and the whole bundle is
registered into the global holiday registry under the ``"russia_day"`` style
code, so the generic handler in ``handler_user.py`` and the website JS
helpers can resolve scenarios without hard-coding this module.
"""
from __future__ import annotations

from data.holiday_scenarios import (
    HolidayConfig,
    HolidayPickerCopy,
    HolidayScenario,
    HolidayVariant,
    build_holiday_prompt,
    register_holiday,
)


# ── Tricolour postcard ────────────────────────────────────────────────────
_RD_TRICOLOR_RIBBON = build_holiday_prompt(
    "Festive contemporary summer portrait for the Russia Day public holiday "
    "in mid-June. Wardrobe: smart everyday summer clothing in a clean white, "
    "soft cream or light blue tone — for women a tailored knee-length dress, "
    "an airy linen blouse with a graceful skirt, or a delicate silk top; for "
    "men a crisp white or pale-blue shirt with neat trousers. Pinned to the "
    "chest: one tasteful narrow ribbon striped in three horizontal bands of "
    "white, blue and red — the Russian tricolour, in that exact top-to-bottom "
    "order, no other letters or symbols on it. "
    "Setting: a sunlit blooming summer garden or a soft pastel terrace in "
    "warm afternoon light, gentle creamy bokeh of green leaves and small "
    "white wildflowers behind the subject. "
    "Pose: upright, relaxed and proud, gentle warm smile, looking softly at "
    "the camera. Mood: bright, hopeful, summery, festive but understated. "
    "Palette: clean ivory white, soft sky blue, warm crimson red, sunlit "
    "green, golden afternoon light."
)
_RD_TRICOLOR_BOUQUET = build_holiday_prompt(
    "Festive contemporary summer portrait for the Russia Day public holiday "
    "in mid-June. Wardrobe: smart everyday summer clothing in a clean white, "
    "soft cream or light blue tone — strictly civilian, no uniform of any "
    "kind. The person holds a tidy hand-tied bouquet of summer wildflowers "
    "arranged in three soft colours: white field daisies (chamomile), pale "
    "blue cornflowers, and small red poppies or carnations, gathered with a "
    "thin natural twine ribbon — three colours echoing a tricolour without "
    "any flag itself in the frame. "
    "Setting: a sunlit blooming summer garden or a soft pastel terrace in "
    "warm afternoon light, gentle creamy bokeh of green leaves behind the "
    "subject. "
    "Pose: upright, relaxed and proud, gentle warm smile, looking softly at "
    "the camera. Mood: bright, hopeful, summery, festive but understated. "
    "Palette: clean ivory white, soft sky blue, warm crimson red, sunlit "
    "green, golden afternoon light."
)


# ── Red Square (summer civilian look) ─────────────────────────────────────
_RD_RED_SQUARE = build_holiday_prompt(
    "Festive contemporary summer portrait on the wide cobblestone expanse of "
    "Red Square in Moscow on a clear sunny mid-June day. Behind to the left "
    "rises the red-brick Kremlin clock tower with its crowned star and "
    "tented roof; behind to the right rise the colourful onion domes of "
    "Saint Basil's Cathedral, painted red, blue, green and gold. "
    "Wardrobe: smart everyday summer civilian clothing — strictly NO uniform "
    "of any kind. For women a clean white or light-blue tailored summer "
    "dress, a linen blouse with a graceful skirt, or a delicate silk top; "
    "for men a crisp white or pale-blue shirt with neat trousers, sleeves "
    "lightly rolled. A small narrow tricolour ribbon (white-blue-red, in "
    "that exact top-to-bottom order) is pinned to the chest. "
    "Light: warm late-morning golden sunlight, long soft shadows, clear "
    "cobalt-blue sky with a few light clouds. "
    "Pose: upright, relaxed and proud, gentle warm smile, looking softly at "
    "the camera. Mood: dignified summer celebration, bright and hopeful. "
    "Palette: ivory white, sky blue, warm crimson red, terracotta brick, "
    "cobalt blue."
)


# ── Sparrow Hills (city panorama) ─────────────────────────────────────────
_RD_SPARROW_HILLS = build_holiday_prompt(
    "Festive summer portrait at the Sparrow Hills observation deck in Moscow "
    "in mid-June, late afternoon. The wide cityscape of central Moscow "
    "stretches softly out of focus behind the subject — green tree canopies, "
    "the river bend, distant high-rises and Stalin-era spires in a gentle "
    "summer haze. "
    "Wardrobe: relaxed smart-casual summer civilian clothing — a clean white "
    "or pastel-blue blouse with a graceful skirt, or a soft linen shirt with "
    "neat trousers. A small narrow tricolour ribbon (white-blue-red) is "
    "pinned to the chest. "
    "Light: warm golden-hour sunlight from the side, gentle catchlights in "
    "the eyes, mild summer breeze in the hair. "
    "Pose: leaning slightly against the granite balustrade, half-turned to "
    "the camera with a calm contented smile. "
    "Mood: open, hopeful, free, summer celebration. "
    "Palette: ivory white, soft sky blue, warm gold, hazy summer green."
)


# ── Moskva river embankment at sunset ─────────────────────────────────────
_RD_MOSKVA_RIVER = build_holiday_prompt(
    "Festive summer portrait on the Moskva river granite embankment in "
    "central Moscow at golden hour on a calm mid-June evening. The river "
    "surface glints in the warm sunset light, and the silhouette of the "
    "Kremlin towers or a graceful bridge sits softly out of focus far "
    "behind the subject in a gentle summery haze. "
    "Wardrobe: an elegant summer dress in white, soft cream or light blue, "
    "or a delicate linen blouse with a flowing skirt; for men a crisp white "
    "shirt with smart trousers, optional thin tricolour pocket square in "
    "white-blue-red bands as a discreet accent. "
    "Light: warm low golden sunset, soft long shadows, calm pastel sky "
    "shifting from amber to soft rose. "
    "Pose: leaning gently on the granite parapet, looking softly toward the "
    "camera, hair lightly stirred by the river breeze. "
    "Mood: lyrical, romantic, contemplative summer celebration. "
    "Palette: warm gold, soft amber, cobalt blue, dusty rose."
)


# ── Summer city park / festival ───────────────────────────────────────────
_RD_SUMMER_PARK = build_holiday_prompt(
    "Festive summer portrait inside a sunlit city park during a Russia Day "
    "open-air celebration in mid-June. Background: green tree canopies, "
    "soft creamy bokeh of festive crowd far behind, a few small white "
    "tricolour-themed flag pennants strung between trees as out-of-focus "
    "decoration (no letters, no logos, just colour bands). "
    "Wardrobe: smart-casual summer civilian clothing — a clean white or "
    "light-blue summer dress for women, a pale-blue shirt and neat trousers "
    "for men. A small narrow tricolour ribbon (white-blue-red) is pinned to "
    "the chest. "
    "Light: bright dappled summer sunlight filtered through leaves, warm "
    "golden tones, gentle catchlights in the eyes. "
    "Pose: relaxed, lightly leaning against a tree or a low wooden fence, "
    "natural smile glancing toward the camera. "
    "Mood: warm, joyful, festive, summery. "
    "Palette: ivory white, soft sky blue, warm crimson, sunlit green, "
    "golden summer light."
)


# ── Saint Petersburg · Neva embankment ────────────────────────────────────
_RD_NEVA = build_holiday_prompt(
    "Festive summer portrait on a granite embankment of the Neva river in "
    "central Saint Petersburg during the white-nights season in mid-June, "
    "soft pre-evening light. Background: an out-of-focus arched bascule "
    "bridge or the pastel facade of a classic embankment palace, with a "
    "calm pearl-coloured sky and gentle haze over the water. "
    "Wardrobe: an elegant summer dress in white, soft cream or light blue, "
    "or a delicate linen blouse with a graceful skirt; for men a crisp "
    "white shirt with smart trousers and a thin tricolour pocket-square "
    "(white-blue-red bands) as a tasteful accent. "
    "Light: soft pearl-pink northern white-nights light, gentle long "
    "shadows, calm pastel palette. "
    "Pose: leaning gently on the granite parapet, half-turned to the "
    "camera, calm warm smile, hair lightly stirred by the river breeze. "
    "Mood: lyrical, classical, dignified, summery celebration. "
    "Palette: pearl white, dusty rose, soft sky blue, warm amber."
)


RUSSIA_DAY_SCENARIOS: tuple[HolidayScenario, ...] = (
    HolidayScenario(
        code="rd_tricolor",
        icon="\U0001F380",  # 🎀 ribbon
        name="Триколор-открытка",
        short_desc="Праздничный летний портрет с триколором",
        prompt=_RD_TRICOLOR_RIBBON,
        variant_a=HolidayVariant(
            key="a",
            icon="\U0001F380",  # 🎀
            label="Лента-триколор",
            short_desc="Узкая лента бело-сине-красного на груди",
            prompt=_RD_TRICOLOR_RIBBON,
        ),
        variant_b=HolidayVariant(
            key="b",
            icon="\U0001F490",  # 💐
            label="Букет полевых цветов",
            short_desc="Ромашки, васильки и маки — три цвета без флага",
            prompt=_RD_TRICOLOR_BOUQUET,
        ),
    ),
    HolidayScenario(
        code="rd_red_square",
        icon="\U0001F1F7\U0001F1FA",  # 🇷🇺 RU flag
        name="Красная площадь летом",
        short_desc="Летний дневной портрет, Кремль и Собор за спиной",
        prompt=_RD_RED_SQUARE,
    ),
    HolidayScenario(
        code="rd_sparrow_hills",
        icon="\U0001F306",  # 🌆 cityscape at dusk
        name="Воробьёвы горы",
        short_desc="Обзорная площадка, панорама Москвы в летней дымке",
        prompt=_RD_SPARROW_HILLS,
    ),
    HolidayScenario(
        code="rd_moskva_river",
        icon="\U0001F305",  # 🌅 sunrise/sunset
        name="Москва-река на закате",
        short_desc="Лиричный портрет на гранитной набережной в золотой час",
        prompt=_RD_MOSKVA_RIVER,
    ),
    HolidayScenario(
        code="rd_summer_park",
        icon="\U0001F333",  # 🌳 deciduous tree
        name="В летнем парке",
        short_desc="Городской парк с праздничной атмосферой и дымкой листвы",
        prompt=_RD_SUMMER_PARK,
    ),
    HolidayScenario(
        code="rd_neva",
        icon="\U0001F309",  # 🌉 bridge at night / white nights
        name="Питер · Нева",
        short_desc="Набережная Невы в белые ночи, дымка и мост вдали",
        prompt=_RD_NEVA,
    ),
)


RUSSIA_DAY_PICKER = HolidayPickerCopy(
    title="🎀 12 июня · День России",
    intro=(
        "Праздничный летний портрет ко Дню России. AI оденет тебя в лёгкий "
        "нарядный летний образ с акцентом триколора и поместит в выбранную "
        "сцену — Москва или Санкт-Петербург."
    ),
    pick_hint="<b>Выбери сценарий:</b>",
    upload_hint=(
        "Прикрепи <b>1–3 своих фото</b> 👇\n"
        "Лицо крупно, дневной свет, без очков и масок. "
        "AI подберёт нарядный летний образ и поместит в выбранную сцену."
    ),
    photo_rules=(
        "📌 <b>Требования к фото:</b>\n"
        "▸ Лицо крупно, без очков и масок\n"
        "▸ Дневной свет, без жёстких фильтров\n"
        "▸ Взгляд прямо в камеру"
    ),
    back_to_picker_label="↩️ К сценариям 12 июня",
)


register_holiday(
    HolidayConfig(
        style_code="russia_day",
        scenarios=RUSSIA_DAY_SCENARIOS,
        picker=RUSSIA_DAY_PICKER,
    )
)
