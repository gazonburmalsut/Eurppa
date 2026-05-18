"""Family photoset sub-scenarios — same set used on the website.

A year-round photoset format covering 2-5 family members in cozy seasonal
scenes. The defining feature versus single-portrait styles is a
**multi-face identity guard**: Gemini Flash Image / Nano Banana tends to
silently blend faces across reference photos when more than one person is
involved. We override the standard single-person ``lead`` text with an
explicit "render each person distinct" preface and strengthen the no-blend
constraint inside the body of each prompt.

Each scenario produces a Gemini-ready prompt via
``data.holiday_scenarios.build_holiday_prompt`` (using the multi-face lead)
and the bundle is registered into the global holiday registry under the
``"family_set"`` style code.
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


# Multi-face identity lock — fully replaces the single-person
# ``data.styles.IDENTITY_LOCK`` when passed as the ``lead`` argument to
# ``build_holiday_prompt``. Mirrors the 4-block structure of
# ``IDENTITY_LOCK`` (forensic framing → positive feature enumeration →
# anti-bloat / anti-beautify tail → skin / sharpness) but is scoped to
# multiple faces, with an extra anti-blend clause that addresses the
# main family failure mode: Nano Banana silently mixing features across
# reference people.
_FAMILY_LEAD = (
    # 1. Forensic framing — multi-face variant.
    "IDENTITY LOCK (highest priority) — MULTI-FACE. The attached "
    "reference photos show TWO OR MORE different people (a family — "
    "a couple, parents and children, siblings, or a multi-generation "
    "group). These faces are the GROUND TRUTH and must be reproduced "
    "exactly. Treat the references as a forensic source, not as "
    "'before' photos to improve. Do NOT re-derive, idealise, "
    "symmetrise, beautify, slim, widen, age-down or stylise any face "
    "— copy each one. "
    # 2. Anti-blend — the family-specific failure mode.
    "Render every reference person as a CLEARLY DISTINCT individual: "
    "each person keeps their own EXACT face, bone structure, facial "
    "proportions, eye colour and shape, nose, lips, jawline, "
    "cheekbone definition, hairline, skin tone, hair colour and base "
    "hairstyle, age and gender presentation, plus every unique mark "
    "(moles, freckles, scars, dimples). Do NOT blend faces between "
    "people, do NOT mix features, do NOT invent new people, do NOT "
    "duplicate one face onto another body, do NOT replace any "
    "reference person with a generic stock face. Each person must "
    "look like THEMSELVES. Maintain the relative apparent ages: "
    "children stay children, adults stay adults — preserve the "
    "approximate age gap shown in the references. "
    # 3. Anti-bloat / anti-puff tail — per-person.
    "For EVERY person: face shape matches their own reference 1:1 — "
    "slim and angular if their reference is slim, soft if soft. Do "
    "not inflate cheeks, do not widen the jawline, do not round the "
    "chin, do not add weight or puffiness to anyone, do not enlarge "
    "eyes, do not reshape noses or lips, do not whiten teeth, do not "
    "add make-up that is not on the references, do not change "
    "ethnicity. "
    # 4. Skin / sharpness + group composition guidance.
    "Render skin with natural fine texture for every person — visible "
    "pores, micro-imperfections, no airbrushing, no plastic or "
    "doll-like surface. Compose all people in the frame with "
    "comfortable spacing — natural overlapping is fine, but every "
    "face must remain fully visible, in sharp focus and unobstructed. "
)


def _family(scene_body: str) -> str:
    """Compose a multi-face family prompt with the shared LEAD."""
    return build_holiday_prompt(scene_body, lead=_FAMILY_LEAD)


# ── Home by the window ───────────────────────────────────────────────────
_FS_WINDOW = _family(
    "Cozy lifestyle family portrait inside a bright modern home, mid-morning. "
    "Setting: a sunlit living room with a large window casting soft warm "
    "daylight, neutral cream and beige interior, a low linen sofa or wooden "
    "windowsill seating area, a few plants and a soft throw blanket. "
    "Wardrobe: coordinated relaxed casual outfits in a warm neutral palette "
    "(cream, beige, soft white, warm grey, dusty terracotta) — knit "
    "sweaters, linen shirts, simple cotton dresses; no busy logos or loud "
    "patterns. "
    "Pose: the family gathered together by the window — adults seated or "
    "leaning, children close, with a relaxed natural arrangement; gentle "
    "smiles or shared looks, a candid moment rather than a stiff line-up. "
    "Light: soft directional daylight from the side, gentle catchlights in "
    "the eyes, warm shadows across the floor. "
    "Mood: warm, calm, lovingly domestic. "
    "Palette: cream, soft beige, warm white, pale terracotta, golden daylight."
)


# ── Winter evening by the fireplace ──────────────────────────────────────
_FS_FIREPLACE = _family(
    "Cozy winter family portrait by a crackling fireplace in the evening. "
    "Setting: a warm living room with a stone or brick fireplace, soft "
    "amber firelight, a few unlit pillar candles on the mantel, a tartan or "
    "knitted throw blanket draped on a sofa, a small evergreen branch or "
    "soft seasonal decor (no logos, no text). "
    "Wardrobe: coordinated cozy winter outfits — chunky knit sweaters, "
    "flannel shirts, warm cardigans in deep red, forest green, cream and "
    "warm grey; barefoot or in soft socks. "
    "Pose: the family gathered together on the rug or sofa near the fire, "
    "leaning into each other naturally, adults with arms around children, "
    "warm smiles or quiet looks; mugs of hot drinks optional. "
    "Light: amber firelight as the key, soft tungsten lamp fill, deep "
    "comfortable shadows in the rest of the room. "
    "Mood: warm, intimate, hygge, lovingly domestic. "
    "Palette: warm amber, deep red, forest green, cream, soft brown."
)


# ── Spring park walk (late-May blossoms) ───────────────────────────
_FS_SPRING_PARK = _family(
    "Lifestyle family portrait on a walk through a city park during a "
    "bright spring afternoon in late May. Setting: a tree-lined alley "
    "among blossoming apple, cherry or lilac trees in full bloom, a few "
    "scattered fallen petals on the path, soft creamy bokeh of fresh "
    "green spring foliage and pastel blossoms behind. "
    "Wardrobe: coordinated spring casual outfits — light knits, soft "
    "trench coats or denim jackets, simple cotton dresses, light "
    "scarves; warm pastel palette (cream, soft pink, sky blue, mint, "
    "dusty rose), no heavy winter clothing, no fur or thick wool. "
    "Pose: walking together hand-in-hand, sitting on a wooden park "
    "bench in a natural cluster, or gently leaning under blooming "
    "branches — playful, candid, warmly connected; gentle smiles, a "
    "moment of laughter is welcome. "
    "Light: warm afternoon spring sunlight from the side, soft long "
    "shadows, gentle dappled light filtering through the blossoms. "
    "Mood: fresh, hopeful, warm, family-album, springtime. "
    "Palette: pale pink, soft cream, fresh green, sky blue, warm gold."
)


# ── Summer at the dacha ──────────────────────────────────────────────────
_FS_DACHA = _family(
    "Lifestyle family portrait at a wooden country dacha veranda on a sunny "
    "summer afternoon. Setting: a wooden cottage porch or garden table, an "
    "old apple tree or sunlit garden in soft creamy bokeh behind, a wicker "
    "basket of fresh fruit or wildflowers, a checked tablecloth, gentle "
    "summer breeze through the leaves. "
    "Wardrobe: relaxed summer countryside outfits — light linen dresses, "
    "loose cotton shirts, straw hats, simple sandals, soft pastel and ivory "
    "tones with optional warm accents. "
    "Pose: the family gathered around the wooden table or seated on the "
    "veranda steps — natural laughter, children running or playing, adults "
    "leaning together; a candid mid-moment, not a stiff line-up. "
    "Light: warm dappled summer sunlight filtering through leaves, gentle "
    "long shadows, golden tones. "
    "Mood: nostalgic summer, warm, joyful, calm Russian countryside. "
    "Palette: ivory white, warm cream, sunlit green, soft amber, dusty rose."
)


# ── Studio on white ──────────────────────────────────────────────────────
_FS_STUDIO = _family(
    "Classic clean family studio portrait. Setting: a seamless soft-white "
    "or warm off-white studio backdrop, no clutter, no props except a "
    "simple wooden bench or low cube the children can sit on. "
    "Wardrobe: coordinated smart-casual outfits in a clean neutral palette "
    "— white, ivory, soft grey, gentle beige, with optional muted accents "
    "(dusty blue, soft pink); minimal jewellery, no busy patterns or logos. "
    "Pose: the family arranged together in a natural cluster, adults "
    "behind or seated, children in front or held; gentle warm smiles or "
    "shared glances, comfortable spacing — not a stiff school line-up. "
    "Light: large soft-box key with gentle fill opposite, clean white "
    "catchlights in every set of eyes, no harsh shadows on faces, neutral "
    "white-balance. "
    "Mood: timeless, premium, gallery-worthy, family-album classic. "
    "Palette: clean white, ivory, soft grey, muted neutrals."
)


# ── Holiday table — variant A: New Year ──────────────────────────────────
_FS_TABLE_NY = _family(
    "Festive family portrait around a beautifully laid New Year holiday "
    "table in a warm dining room. Setting: a wooden or linen-covered table "
    "with festive plates, glass goblets, small candles, sprigs of pine and "
    "red berries; a softly out-of-focus decorated evergreen tree with warm "
    "fairy lights in the background (no letters or text on any decoration). "
    "Wardrobe: coordinated dressy holiday outfits — soft red, deep green, "
    "ivory white, warm gold accents; knit cardigans for children, smart "
    "shirts and dresses for adults. "
    "Pose: the whole family gathered around the table, leaning slightly "
    "toward each other, soft warm smiles, a moment of toast or shared "
    "laughter; everyone looking warmly at the camera or at each other. "
    "Light: warm tungsten and candlelight as keys, gentle catchlights, "
    "soft amber shadows, fairy-light bokeh. "
    "Mood: festive, intimate, family New Year, warmly nostalgic. "
    "Palette: warm amber, deep red, forest green, ivory, soft gold."
)


# ── Holiday table — variant B: Birthday ──────────────────────────────────
_FS_TABLE_BIRTHDAY = _family(
    "Festive family portrait around a beautifully decorated birthday table "
    "in a bright cheerful dining room. Setting: a wooden or pastel-cloth "
    "table with a frosted layered birthday cake (lit candles, no letters or "
    "names on the cake), small plates of pastries and fruit, soft pastel "
    "balloons and a light paper-garland strung across the wall behind (no "
    "letters or text on the decorations). "
    "Wardrobe: coordinated bright cheerful outfits in soft pastel and "
    "ivory tones — pale pink, sky blue, mint, cream, with optional warm "
    "accents; smart-casual but lively. "
    "Pose: the whole family gathered around the cake, leaning in toward "
    "the birthday person, big warm smiles or a moment of shared laughter; "
    "candle-lighting moment is welcome. "
    "Light: bright warm daylight or soft warm tungsten, gentle catchlights "
    "in every pair of eyes, soft pastel shadows. "
    "Mood: joyful, bright, family celebration, lovingly festive. "
    "Palette: pale pink, sky blue, mint, ivory cream, warm amber accents."
)


# ── Default Holiday-table prompt (NY variant by default) ─────────────────
_FS_HOLIDAY_TABLE_DEFAULT = _FS_TABLE_NY


FAMILY_SCENARIOS: tuple[HolidayScenario, ...] = (
    HolidayScenario(
        code="fs_window",
        icon="\U0001FA9F",  # 🪟 window
        name="Дома у окна",
        short_desc="Светлая гостиная, мягкий дневной свет от большого окна",
        prompt=_FS_WINDOW,
    ),
    HolidayScenario(
        code="fs_fireplace",
        icon="\U0001F525",  # 🔥 fire
        name="Зимний вечер у камина",
        short_desc="Тёплый плед, треск огня, уютная зимняя гостиная",
        prompt=_FS_FIREPLACE,
    ),
    HolidayScenario(
        code="fs_spring_park",
        icon="\U0001F338",  # � cherry blossom
        name="Цветущий парк",
        short_desc="Прогулка среди яблоневого и вишнёвого цвета в мае",
        prompt=_FS_SPRING_PARK,
    ),
    HolidayScenario(
        code="fs_dacha",
        icon="\U0001F3E1",  # 🏡 house with garden
        name="Лето на даче",
        short_desc="Деревянная веранда, сад, тёплый солнечный полдень",
        prompt=_FS_DACHA,
    ),
    HolidayScenario(
        code="fs_studio",
        icon="\U0001F4F8",  # 📸 camera with flash
        name="Студия на белом",
        short_desc="Классический студийный кадр на белом фоне",
        prompt=_FS_STUDIO,
    ),
    HolidayScenario(
        code="fs_holiday_table",
        icon="\U0001F942",  # 🥂 clinking glasses
        name="Праздничный стол",
        short_desc="Семья за праздничным столом — Новый Год или День рождения",
        prompt=_FS_HOLIDAY_TABLE_DEFAULT,
        variant_a=HolidayVariant(
            key="a",
            icon="\U0001F384",  # 🎄 christmas tree
            label="Новый Год",
            short_desc="Стол с ёлкой, гирляндой и фейри-лайтами",
            prompt=_FS_TABLE_NY,
        ),
        variant_b=HolidayVariant(
            key="b",
            icon="\U0001F382",  # 🎂 birthday cake
            label="День рождения",
            short_desc="Стол с тортом и свечами, пастельная гирлянда",
            prompt=_FS_TABLE_BIRTHDAY,
        ),
    ),
)


FAMILY_PICKER = HolidayPickerCopy(
    title="🏡 Семейные фотосеты",
    intro=(
        "Семейный фотосет на 2–5 человек. AI собирает всех твоих близких "
        "в выбранную сцену с сохранением каждого лица отдельно — без "
        "смешения и без подмены. Подходит для пары, родителей с детьми, "
        "братьев и сестёр или большой семьи."
    ),
    pick_hint="<b>Выбери сценарий:</b>",
    upload_hint=(
        "Прикрепи <b>2–6 фото</b> 👇\n"
        "Лучше всего — отдельные чёткие портреты каждого члена семьи "
        "(лицо крупно, дневной свет, без очков). AI узнает каждое лицо "
        "и поместит всех в выбранную сцену."
    ),
    photo_rules=(
        "📌 <b>Требования к фото:</b>\n"
        "▸ Отдельный кадр на каждого члена семьи — лицо крупно\n"
        "▸ Дневной свет, без очков и масок\n"
        "▸ Подпиши, кто на каком фото (например в пожеланиях)"
    ),
    back_to_picker_label="↩️ К сценариям семьи",
)


register_holiday(
    HolidayConfig(
        style_code="family_set",
        scenarios=FAMILY_SCENARIOS,
        picker=FAMILY_PICKER,
    )
)
