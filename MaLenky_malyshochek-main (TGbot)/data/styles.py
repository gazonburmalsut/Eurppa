from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class StyleCard:
    """A photo style offered to the client.

    `prompt_seed` is a Gemini-ready base prompt that the bot attaches to every order
    in this style. It should be self-sufficient (scene, wardrobe, light, mood, format)
    so Gemini has a strong starting point even when the assistant is offline. Wishes
    from the client are appended on top of this seed.
    """

    code: str
    title: str
    emoji: str
    short_description: str
    detail_description: str
    prompt_seed: str
    preview_image_url: str | None = None
    # "generation" — produces a stylised portrait via Gemini.
    # "service"    — post-processing / retouch; requires client wishes to describe the task.
    kind: str = "generation"


# ──────────────────────────────────────────────────────────────
# Gemini-ready prompt seeds (Nano Banana / Gemini 3.1 Flash Image / 3 Pro).
#
# Prompt block order follows the 2026 Nano Banana Pro best-practice
# consensus (Google official prompting guide, apiyi face-consistency
# guide 2026, laozhang character consistency guide 2026, Reddit
# r/PromptEngineering & r/generativeAI Namo case study). The order is
# deliberate:
#
#   1. IDENTITY_LOCK first. Gemini image models default to "beautify"
#      the face (smooth, symmetrise, slim/widen, idealise). The single
#      most effective fix is to put a forensic-style identity
#      instruction at the TOP of the prompt so it gets the highest
#      attention budget.
#   2. The scene body second — what the chosen style describes.
#   3. SCENE_FIDELITY third — short tail that forbids phantom people,
#      duplicated limbs, rendered text and unrequested objects.
#   4. _TECH_SUFFIX last — output format + natural-beauty standard.
#
# IDENTITY_LOCK uses POSITIVE feature enumeration as the main lever
# (Google's own guide: "semantic positive prompts outperform negative
# descriptions") plus a short, targeted negative tail for Gemini's
# two documented regressions: face-bloat / puffy cheeks (women's
# portraits) and plastic / wax-figure skin.
# ──────────────────────────────────────────────────────────────

IDENTITY_LOCK = (
    # 1. Forensic framing — fights Gemini's "beautify by default" bias.
    "IDENTITY LOCK (highest priority). The face(s) in the attached "
    "reference photo(s) are the GROUND TRUTH and must be reproduced "
    "exactly as shown. Treat the reference as a forensic source, not "
    "as a 'before' photo to improve. Do NOT re-derive, re-imagine, "
    "idealise, symmetrise, beautify, slim, widen, age-down or stylise "
    "the face — copy it. "
    # 2. Positive feature enumeration (works better than negation per
    #    Google's own prompting guide and laozhang.ai 2026).
    "Preserve EXACTLY from the reference: bone structure, facial "
    "proportions, jawline width and angle, chin point and chin shape, "
    "cheekbone position and definition, eye colour and eye shape "
    "(distance between eyes, eyelid fold, lash line), nose bridge "
    "length and width, nostril shape, lip shape and natural lip "
    "volume, philtrum, ear shape and position, eyebrow shape and "
    "density, hairline, base hairstyle, skin tone, and ALL unique "
    "marks (moles, freckles, beauty marks, scars, dimples, "
    "micro-asymmetries). Keep the apparent age and gender "
    "presentation from the reference. "
    # 3. Targeted anti-bloat / anti-puff tail — addresses the single
    #    most common Nano Banana regression on female portraits
    #    (apiyi.com 2026, sider.ai 2026, Reddit Namo case study).
    "Face shape must match the reference 1:1 — slim and angular if "
    "the reference is slim and angular, soft if the reference is "
    "soft. Do not inflate cheeks, do not widen the jawline, do not "
    "round the chin, do not add weight or puffiness, do not enlarge "
    "eyes, do not reshape the nose or lips, do not whiten teeth, do "
    "not add make-up that is not on the reference, do not change "
    "ethnicity. "
    # 4. Skin / sharpness — keeps the model from FaceTune-smoothing.
    "Render skin with natural fine texture: visible pores, "
    "micro-shadow, subtle micro-imperfections — no airbrushing, no "
    "plastic look, no doll skin, no wax-figure surface. Face is "
    "razor-sharp as if shot on an 85mm prime at f/2.0 — crisp "
    "eyelashes, crisp brow hair, sharp iris detail with clean "
    "catchlights, crisp face-framing hair strands."
)


# Short scene-fidelity tail — fights the second-most-common Nano
# Banana failure modes: phantom extra people, duplicated limbs,
# fingers-count drift, floating / melted objects and accidental
# rendered text. Kept short on purpose — 10–20 precise tokens beat
# 60 vague ones (sider.ai 2026, apiyi 2026).
SCENE_FIDELITY = (
    "Scene fidelity: only the subject(s) shown in the reference(s) "
    "appear in the frame. Anatomically correct hands — five fingers "
    "per hand, natural finger length, no fused or doubled fingers. "
    "One head per person, two arms per person, two legs per person. "
    "No phantom extra people, no body-double of the subject, no "
    "duplicated limbs, no melted or floating objects, no accessories "
    "the scene description did not call for, no rendered text, "
    "captions, dates, slogans, logos, watermarks or written "
    "characters anywhere in the frame."
)


# Beauty standard — mirrors editorial natural-beauty references so the
# model doesn't slide into CGI / Instagram-filter territory when a glam
# scene is requested.
_BEAUTY_STANDARDS = (
    "Beauty standard: contemporary editorial natural beauty — "
    "magazine-grade but human. No CGI plastic look, no exaggerated "
    "jawline, no anime eyes, no Instagram filter glow, no FaceTune "
    "smoothing, no airbrushed wax-figure skin. Skin keeps natural "
    "variation; if make-up appears it stays soft, modern and "
    "on-trend for the depicted year."
)

_TECH_SUFFIX = (
    "Output: photo-realistic, razor-sharp focus on the face, natural "
    "fine skin texture (visible pores), accurate anatomy, premium "
    "magazine quality, vertical 3:4 framing, 2K resolution. "
    + _BEAUTY_STANDARDS
)


def _seed(body: str) -> str:
    """Compose a full Nano Banana / Gemini 3 Image prompt.

    Block order is deliberate (see module-level note): identity lock
    first to absorb the highest attention budget against Gemini's
    "beautify by default" bias, then a wardrobe-override directive
    (Gemini otherwise leaks the reference outfit through into the
    result), then the scene body, then the short scene-fidelity tail,
    then the technical / beauty suffix.
    """
    return (
        IDENTITY_LOCK
        + " SCENE — photorealistic editorial portrait of the SAME "
        "exact person shown in the attached reference photo(s), "
        "RESTYLED for a new scene. Use the face, hair colour and hair "
        "length from the references; replace the subject's clothing, "
        "accessories, makeup and the entire background with what the "
        "scene below specifies. Do NOT keep the outfit, jewellery, "
        "hairstyling extras or environment visible in the reference "
        "photos — the scene wardrobe takes priority over whatever the "
        "subject happens to be wearing in the reference. Scene: "
        + body.strip()
        + " "
        + SCENE_FIDELITY
        + " "
        + _TECH_SUFFIX
    )


STYLE_CARDS: tuple[StyleCard, ...] = (
    StyleCard(
        code="old_money",
        title="Old Money",
        emoji="👔",
        short_description="Статусный дневной портрет в духе старых денег.",
        detail_description="Тихая классика старых денег: беж, твид и дневной свет светлой гостиной.",
        prompt_seed=_seed(
            "Quiet-luxury 'old money' scene. "
            "Wardrobe: tailored beige tweed blazer over a cream cashmere knit, "
            "delicate pearl stud earrings and a single-strand pearl necklace. "
            "Setting: a bright classic European drawing room late morning — cream "
            "linen drapes, wooden herringbone floor, subtle gold picture frames, "
            "a vase of fresh white peonies softly out of focus. "
            "Light: soft directional daylight from a tall window, natural falloff, "
            "warm ambient fill. "
            "Pose: composed, slightly angled shoulders, calm confident gaze at the lens. "
            "Style: understated quiet-luxury magazine aesthetic, no theatrical poses, "
            "no flashy logos."
        ),
    ),
    StyleCard(
        code="linkedin_pro",
        title="LinkedIn Pro",
        emoji="💼",
        short_description="Деловой headshot для профиля и работы.",
        detail_description="Безупречный headshot для профиля и визитки: чистый фон, собранный образ и уверенный взгляд.",
        prompt_seed=_seed(
            "Professional corporate LinkedIn headshot. "
            "Wardrobe: crisp neutral-tone button-up or smart blazer, minimal jewellery, "
            "tidy groomed hair. "
            "Background: seamless soft-gradient studio backdrop in light grey or warm "
            "off-white, no clutter and no props. "
            "Light: large soft-box key with gentle fill opposite, clean catchlights in "
            "the eyes, no harsh shadows on the face, neutral white-balance. "
            "Pose: shoulders slightly angled, direct friendly gaze into the lens, "
            "approachable confident expression. "
            "Style: premium corporate portrait — trustworthy and modern."
        ),
    ),
    StyleCard(
        # Merged style — absorbs the former ``film_photography`` card.
        # Legacy code ``film_photography`` is redirected here via
        # ``LEGACY_STYLE_ALIASES`` below so in-flight orders still resolve.
        code="cinematic",
        title="Cinematic Film",
        emoji="🎬",
        short_description="Кадр как из дорогого фильма — плёночный колор и тёплое зерно.",
        detail_description=(
            "Прайм-тайм-кино на 35мм-плёнке: контровый свет, мягкий расфокус, "
            "тёплый Kodak-вайб и сдержанная актёрская подача — между нолановским "
            "триллером и французской новой волной."
        ),
        prompt_seed=_seed(
            # Merged DNA: prestige movie still + analogue 35mm Kodak Portra.
            "A still from a prestige feature film, captured on 35mm analogue "
            "film (Kodak Portra 400 stock). "
            # Explicit wardrobe — fixes the leak-through where Gemini
            # would otherwise render the reference outfit.
            "Wardrobe: smart everyday cinematic look — for women a fitted dark "
            "knit, silk blouse or simple slip top with tailored trousers or a "
            "midi skirt, optional thin gold chain and small stud earrings; for "
            "men a black or charcoal fine knit or T-shirt under an unstructured "
            "overcoat, or a simple buttoned shirt with the top button open. "
            "Character-driven, understated, never costume-y. "
            # Setting (moody-evening AND filmic-everyday combined).
            "Setting: a moody upscale evening interior with atmospheric haze — "
            "a hotel corridor, a restaurant corner booth, a rainy car window, "
            "or a quiet apartment late at night with a single practical lamp. "
            "Light: strong back-rim light cutting through the haze plus a small "
            "soft key, deep rich shadows, a single practical lamp as warm accent, "
            "slightly lifted blacks. "
            # Colour: cinematic teal-amber grade BLENDED with Kodak Portra.
            "Colour: teal-and-amber cinematic grade fused with the Kodak Portra "
            "400 filmic palette — creamy skin tones, gentle green-magenta shift, "
            "warm highlight roll-off. "
            # Texture (inherited from the former film_photography card).
            "Texture: subtle organic 35mm film grain, soft highlight roll-off, "
            "natural lens imperfections, optional faint anamorphic lens flare. "
            "Composition: shallow depth of field, out-of-focus environment, "
            "35mm anamorphic framing. "
            "Pose: quiet intensity, a thought mid-breath, hand near collar or "
            "face — a candid mid-moment feel rather than a posed shot. "
            "Style: award-winning cinematography meets 90s editorial nostalgia "
            "— photorealistic, never over-saturated, never over-stylised."
        ),
    ),
    StyleCard(
        code="beauty",
        title="Beauty Cover",
        emoji="💎",
        short_description="Обложка beauty-кампании, чистая кожа.",
        detail_description="Обложка уровня рекламы ухода: влажная кожа, чистый свет и мягкая ретушь.",
        prompt_seed=_seed(
            "Ultra-clean beauty-campaign cover close-up. "
            # Wardrobe — minimal but explicit so Gemini doesn't keep the
            # reference top through the close-up crop.
            "Wardrobe: a tonal-neutral top in cream, soft peach or warm beige "
            "— a fine cashmere knit, a silk camisole or a simple slip top with "
            "thin straps; optional delicate gold hoops or one fine chain. The "
            "crop ends at the collarbone, so the wardrobe stays minimal and "
            "out of the way — all attention on the skin and makeup. "
            "Makeup: glossy dewy finish, natural soft-glam with defined brows, subtle "
            "healthy blush and glossy natural lips. "
            "Light: sculpted beauty-dish key with silver reflector fill, clean bright "
            "catchlights, soft wrap-around shadow under the jaw. "
            "Background: seamless neutral cream or soft-peach gradient. "
            "Pose: elegant tilt of the head, relaxed shoulders, close-up magazine-cover "
            "framing ending at the collarbone. "
            "Style: luxury cosmetics campaign with realistic skin texture — NO plastic "
            "retouch, NO airbrushing, visible natural pores."
        ),
    ),
    StyleCard(
        code="vintage_dinner",
        title="Vintage Dinner",
        emoji="🕯️",
        short_description="Ужин при свечах в духе старого Голливуда.",
        detail_description="Ужин при свечах в духе старого Голливуда: жемчуг, бархат и тёплый огонёк на лице.",
        prompt_seed=_seed(
            "Old-Hollywood formal candle-lit dinner portrait. "
            "Hair: elegant low up-do with a black silk bow and a few loose strands "
            "framing the face. "
            "Wardrobe: strapless black velvet (or satin) dress, thin white lace gloves, "
            "pearl necklace with matching earrings. "
            "Setting: a formally set vintage dinner table with crystal glasses and "
            "candles, the silhouette of a classical framed painting far behind. "
            "Light: soft warm candlelight as the key, the rest falling into soft shadow, "
            "amber glow on the skin. "
            "Pose: subtle smile, chin gently resting on the gloved hand. "
            "Style: romantic classic black-and-gold cinema, warm amber palette."
        ),
    ),
    StyleCard(
        code="night_glam",
        title="Night Glam",
        emoji="✨",
        short_description="Гламурный вечер с ретро-авто.",
        detail_description="Гламурный вечер: блестящее платье, ретро-авто и свет фар — кадр с обложки.",
        prompt_seed=_seed(
            "Glamorous night editorial scene. "
            "Wardrobe: shimmering sequined cocktail dress, bold warm lipstick, "
            "statement drop earrings. "
            "Setting: city night — a classic retro car on wet asphalt, street-lamp "
            "reflections, warm shop windows glowing as bokeh in the distance. "
            "Light: mix of car headlights and warm street-lamp practicals, gentle rim "
            "light around the shoulders. "
            "Pose: confident, soft smile, graceful hand placement, lightly leaning on "
            "the car or the door frame. "
            "Style: magazine-cover night vibe, rich contrast, upscale mood."
        ),
    ),
    StyleCard(
        code="bw_editorial",
        title="B&W Editorial",
        emoji="🖤",
        short_description="Строгий чёрно-белый журнальный кадр.",
        detail_description="Строгий чёрно-белый журнальный кадр: графика света и тени, минимум цвета.",
        prompt_seed=_seed(
            "High-contrast black-and-white editorial studio portrait. "
            "Wardrobe: oversized black blazer and matching trousers in thick softly "
            "textured fabric. "
            "Setting: a modern metal-and-wood chair; the studio is split into two "
            "halves — black on one side and white on the other — forming a strong "
            "graphic composition. "
            "Light: hard window light cutting across the body in striped shadows, "
            "contrasty but clean, emphasising fabric texture and skin. "
            "Pose: seated in profile, slightly turned towards the camera, thoughtful "
            "expression, one hand lifted to the chin. "
            "Style: monochrome, fine organic film grain, vertical 3:4 framing."
        ),
    ),
    StyleCard(
        code="street_style",
        title="Street Style",
        emoji="🏙️",
        short_description="Городской streetwear-лук с модного блога.",
        detail_description="Городской streetwear-лук: тренч, кофе и зебра перехода — кадр с модного блога.",
        prompt_seed=_seed(
            "Fashion street-style editorial. "
            "Wardrobe: modern trench or oversized blazer over tailored jeans, clean "
            "minimalist sneakers or ankle boots, a takeaway coffee cup in hand. "
            "Setting: a clean modern city block — zebra crossing, glass-façade building "
            "or pastel townhouse wall. "
            "Light: bright natural daylight, subtle soft shadows, fresh colour palette. "
            "Pose: relaxed confident mid-walk stride, natural arm swing, effortless "
            "gaze past the camera. "
            "Style: high-end fashion-blogger aesthetic, crisp editorial details."
        ),
    ),
    StyleCard(
        code="k_portrait",
        title="Soft Selfie",
        emoji="\U0001fa9e",
        short_description="Soft Selfie: сияющая кожа, мягкий свет, пастельные тона.",
        detail_description="Нежный soft-selfie-портрет: сияющая glass-skin, мягкие пастели и ровный студийный свет — лучшая версия твоего кадра.",
        prompt_seed=_seed(
            "Korean K-beauty luminous portrait. "
            # Wardrobe — previously missing; without it Gemini would keep
            # whatever the subject was wearing in the reference.
            "Wardrobe: a soft tonal-neutral top in cream, pale pink, dusty "
            "peach or warm beige — a relaxed knit, a delicate ribbed top, a "
            "silk camisole or a soft cardigan; optional tiny pearl studs or a "
            "thin gold chain. Soft, feminine and modern, never costume-y. "
            "Makeup: dewy glass-skin finish, peachy blush, glossy natural lips, "
            "straight soft brows. "
            "Hair: gentle waves or clean soft bangs. "
            "Setting: pastel cream or soft-peach studio backdrop with fresh "
            "minimalist decor (a single dried flower branch, a paper-texture wall). "
            "Light: diffused front soft-box with subtle fill, K-drama soft glow. "
            "Pose: calm, gentle, slight head tilt, serene closed-mouth smile. "
            "Style: premium K-beauty campaign — strictly realistic, no anime, no "
            "plastic skin, keep every natural freckle."
        ),
    ),
    StyleCard(
        code="cafe_aesthetic",
        title="Café Aesthetic",
        emoji="☕",
        short_description="Стильное кафе с латте, тёплым светом и атмосферой утра.",
        detail_description="Стильный портрет в кафе: латте с пенкой, тёплый свет, минималистичный интерьер и неспешное утро.",
        prompt_seed=_seed(
            "Lifestyle portrait inside a stylish modern café. "
            "Wardrobe: relaxed neutral palette — oversized cream or beige knit, "
            "tailored coat or a soft pullover, simple gold jewellery, optional "
            "linen tote on the chair. "
            "Setting: a chic minimalist café interior — warm wooden table, "
            "exposed-brick or off-white walls, a barista counter softly out of "
            "focus in the background, a vase with a single dried flower stem. "
            "Subject: holding a wide ceramic latte cup with delicate rosetta "
            "or heart latte-art on the foam, an open book or a phone resting on "
            "the table, a small pastry or croissant on a side plate. "
            "Light: warm window daylight from the side, golden tones, gentle "
            "highlights, soft natural shadows, creamy bokeh. "
            "Pose: relaxed candid moment — a soft contemplative look towards the "
            "window, or a gentle smile glancing at camera, hands warm around "
            "the cup. "
            "Style: high-end Instagram-friendly café-lifestyle aesthetic — "
            "natural, cosy, editorial-magazine warmth, never staged-touristy."
        ),
    ),
    StyleCard(
        code="riviera_summer",
        title="Riviera Summer",
        emoji="🌊",
        short_description="Летняя Ривьера с видом на море.",
        detail_description="Летняя Ривьера: льняное платье, соломенная шляпа, средиземное солнце и обед на террасе у моря.",
        prompt_seed=_seed(
            "French Riviera summer editorial. "
            "Wardrobe: white or cream linen sundress, straw wide-brim sunhat, "
            "delicate gold jewellery, leather sandals. "
            "Setting: a Mediterranean terrace above the turquoise sea — pastel villa "
            "architecture, olive trees and lemon details in the distance, a glass of "
            "chilled white wine on a small iron table. "
            "Light: warm golden-hour sunlight with soft highlights, gentle sea-breeze "
            "feel flickering in the hair. "
            "Pose: relaxed and elegant, soft smile, looking into the distance or back "
            "at the camera. "
            "Style: high-end travel-magazine aesthetic."
        ),
    ),
    StyleCard(
        code="spring_bloom",
        title="Spring Bloom",
        emoji="🌷",
        short_description="Весенний портрет с мимозой.",
        detail_description="Весенний портрет с мимозой: белое пальто, уличная пастель и мягкое утреннее солнце.",
        prompt_seed=_seed(
            "Spring editorial portrait with mimosa flowers. "
            "Wardrobe: soft white or beige wool coat over a light knit, cream-toned "
            "accessories. "
            "Setting: a pastel European city street with pale-pink cherry blossom trees "
            "and soft beige façades. "
            "Light: gentle morning sunlight, soft shadows, fresh pastel palette. "
            "Pose: cheerful easy pose holding a small bouquet of mimosa close to the "
            "chest, natural walk-and-smile feel. "
            "Style: fashion-blog spring aesthetic, light and airy."
        ),
    ),
    StyleCard(
        code="bouquet",
        title="Bouquet Portrait",
        emoji="💐",
        short_description="Портрет с охапкой цветов.",
        detail_description="Портрет с охапкой цветов: белое платье, мягкий свет и романтичная домашняя атмосфера.",
        prompt_seed=_seed(
            "Romantic bouquet portrait at home. "
            "Wardrobe: flowing white linen or soft cream dress, bare feet or delicate "
            "slippers, subtle jewellery. "
            "Subject: cradling a large armful of seasonal flowers (peonies, garden "
            "roses or tulips), fragrance-of-spring mood. "
            "Setting: warm home interior, gauzy curtains, wooden floor, a rattan chair "
            "out of focus, soft natural window light. "
            "Pose: serene gentle expression, relaxed shoulders, looking down at the "
            "flowers or softly at the camera. "
            "Style: editorial lifestyle mood."
        ),
    ),
    StyleCard(
        code="dream_studio",
        title="Dream Studio",
        emoji="💫",
        short_description="Студия-мечта с парящими каплями воды.",
        detail_description="Студия-мечта: развевающаяся ткань, парящие капли воды (как в «Иллюзии обмана 2») и драматичный контровый луч.",
        prompt_seed=_seed(
            "Dreamy couture studio fashion portrait. "
            "Wardrobe: flowing silk or chiffon dress caught mid-motion by a wind machine. "
            "Effects: delicate slow-drifting mist or snow-like particles throughout the "
            "frame, with faint light streaks. "
            "Light: dramatic contre-jour rim light cutting through the haze, deep "
            "charcoal studio backdrop, crisp separation from the background. "
            "Pose: graceful hand position, soft turn of the head, a subtle motion. "
            "Style: theatrical yet elegant couture-editorial, high-end fashion magazine."
        ),
    ),
    # NOTE: the former ``film_photography`` StyleCard has been merged into
    # ``cinematic`` (now "Cinematic Film"). Old orders pointing to
    # ``film_photography`` are still resolved via LEGACY_STYLE_ALIASES below.
    StyleCard(
        code="russia_day",
        title="12 июня · День России",
        emoji="🎀",
        short_description="Летний праздничный портрет ко Дню России — триколор-открытка, Красная площадь, Воробьёвы горы, Нева.",
        detail_description=(
            "Праздничный летний портрет ко Дню России (12 июня). "
            "AI подбирает лёгкий нарядный образ с дискретным акцентом триколора и помещает в выбранную сцену. "
            "Доступны сценарии: Триколор-открытка (лента или букет полевых цветов), "
            "Красная площадь летом, Воробьёвы горы, Москва-река на закате, летний парк, Нева в белые ночи."
        ),
        prompt_seed=_seed(
            "Festive contemporary summer portrait for the Russia Day public "
            "holiday in mid-June. Wardrobe: smart everyday summer civilian "
            "clothing in clean white, soft cream or light blue — strictly NO "
            "uniform of any kind. A small narrow tricolour ribbon (white, "
            "blue and red, in that exact top-to-bottom order, no letters) is "
            "pinned to the chest. "
            "Setting: a sunlit summer scene with gentle creamy bokeh of green "
            "trees and warm afternoon light. "
            "Pose: upright, relaxed and proud, gentle warm smile, looking "
            "softly at the camera. "
            "Mood: bright, hopeful, summery, festive but understated. "
            "Palette: ivory white, soft sky blue, warm crimson red, sunlit "
            "green, golden afternoon light. "
            "Important: the image must contain absolutely no text, captions, "
            "dates, numbers, slogans, banners with letters, watermarks, "
            "logos, brand marks, engraved inscriptions or any written "
            "characters of any kind anywhere in the frame."
        ),
        kind="generation",
    ),
    StyleCard(
        code="family_set",
        title="Семейные фотосеты",
        emoji="🏡",
        short_description="Семейный кадр на 2–5 человек — дома у окна, у камина, в цветущем парке, на даче или за праздничным столом.",
        detail_description=(
            "Семейный фотосет на 2–5 человек. AI собирает всех ваших близких в выбранную сцену "
            "с сохранением каждого лица отдельно — без смешения и без подмены. "
            "Присылай отдельное фото на каждого члена семьи — лицо крупно, дневной свет. "
            "Доступны сценарии: Дома у окна, Зимний вечер у камина, Цветущий парк, Лето на даче, "
            "Студия на белом, Праздничный стол (Новый Год или День рождения)."
        ),
        prompt_seed=_seed(
            "Cozy lifestyle family group portrait. The reference photos show "
            "TWO OR MORE different people — a family group. Render every "
            "person from the references as a CLEARLY DISTINCT individual: "
            "each person retains their own EXACT face, bone structure, eye "
            "colour, hair colour and base hairstyle, age and gender "
            "presentation. Do NOT blend faces between people, do NOT mix "
            "features, do NOT invent new people, do NOT duplicate one face "
            "onto another body. Each person must look like THEMSELVES. "
            "Maintain the relative apparent ages of all people. Compose "
            "naturally with comfortable spacing; every face must remain "
            "fully visible and unobstructed. "
            "Setting: a warm cozy home interior with soft daylight, neutral "
            "cream and beige palette. Wardrobe: coordinated relaxed casual "
            "outfits in a warm neutral palette — no busy logos. "
            "Pose: gathered together naturally, gentle smiles or shared "
            "glances, family-album feel. "
            "Mood: warm, calm, lovingly domestic. "
            "Important: the image must contain absolutely no text, captions, "
            "dates, names, slogans, watermarks or written characters of any "
            "kind anywhere in the frame."
        ),
        kind="generation",
    ),
    # NEW (May 2026 scaffold) — funny / meme / film-trope photo-set with a
    # sub-scenario picker. Pilot scenarios live in ``data.funny_scenarios``;
    # the per-scenario prompt is built via ``build_holiday_prompt`` so the
    # holiday infrastructure handles routing and the website mirror.
    StyleCard(
        code="funny_set",
        title="Кино, мемы и приколы",
        emoji="😂",
        short_description="Лёгкий смешной фотосет — кадры из любимого кино или интернет-мемов, без кринжа.",
        detail_description=(
            "Несерьёзный, но дорогой по картинке фотосет: AI собирает образ "
            "под популярную сцену из кино, интернет-мема или просто "
            "забавный сюжет. Лицо и стиль остаются твоими — никакой "
            "косплейной маски. Стартовые сценарии: гений офиса 2006 "
            "(стоишь на столе, коллеги в эйфории, в воздухе падают купюры), "
            "уходит от взрыва (классика боевиков), трилогия Кесьлёвского "
            "«белый/синий/красный». "
            "Список будет пополняться — кидай свои идеи в @neiro_whodg, "
            "лучшие добавим в каталог."
        ),
        prompt_seed=_seed(
            # Fallback used only if a user picks "custom scenario" inside the
            # funny picker — production traffic uses per-scenario prompts.
            "Tongue-in-cheek but tasteful contemporary lifestyle portrait "
            "with a cinematic main-character vibe. "
            "Wardrobe: smart-casual outfit chosen to fit the scene — "
            "expensive but understated, never costume-y. "
            "Setting: a single coherent everyday scene the client described. "
            "Light: cinematic golden-hour or warm interior practicals. "
            "Pose: confident hero-shot, slight smirk. "
            "Style: A24-glossy, modern, slightly tongue-in-cheek but never "
            "cringe; no costume-party theatrics, no rendered text or "
            "captions anywhere in the frame."
        ),
        kind="generation",
    ),
    StyleCard(
        code="retouch_clean",
        title="Retouch & Clean",
        emoji="🪄",
        short_description="Почистить фото — убрать лишнее с кадра.",
        detail_description="Уберу лишнее с фото — людей, предметы, дефекты; в пожеланиях обязательно укажи, что подчистить.",
        prompt_seed=(
            "Photo-cleanup / retouching task (NOT a restyle). "
            "Input: the attached reference photo(s). "
            "Remove ONLY what the client listed in the wishes field — unwanted people "
            "in the background, stray objects, defects, text, watermarks, reflections, "
            "dust or other distractions they explicitly name. "
            "Everything else must stay EXACTLY the same pixel-for-pixel: the main "
            "subject (face, hair, makeup, clothing, pose), the colour palette, the "
            "overall lighting, the composition, the resolution and the original style "
            "of the photo. "
            "Fill cleaned-up regions naturally using surrounding context — plausible "
            "background, matching floor / wall / sky continuation. "
            "The output must look like the same photograph, just clean — no "
            "re-imagining, no stylisation, no added beauty filters. "
            + IDENTITY_LOCK
        ),
        kind="service",
    ),
)

STYLE_BY_CODE = {style.code: style for style in STYLE_CARDS}

# Aliases for renamed/replaced style codes — kept so in-flight orders saved
# in storage with an old code still resolve to the right StyleCard.
LEGACY_STYLE_ALIASES: dict[str, str] = {
    "cozy_winter": "cafe_aesthetic",
    # "Film Photography" merged into "Cinematic Film" (May 2026 — the two
    # styles produced near-identical results in customer feedback so they
    # were fused into one ultra-style that carries both DNAs in the prompt).
    "film_photography": "cinematic",
}

# Popular cards — must match the golden-outline cards on the website (6 total).
POPULAR_STYLE_CODES: tuple[str, ...] = (
    "old_money",
    "linkedin_pro",
    "cinematic",
    "beauty",
    "vintage_dinner",
    "k_portrait",
)

# Suggestion sets are shown as "похожие стили" after the client picks one.
# ``film_photography`` was merged into ``cinematic`` so every reference to it
# has been replaced with the next-most-relevant style for that bucket.
STYLE_SUGGESTION_SETS: dict[str, tuple[str, str, str]] = {
    "old_money":        ("old_money",        "linkedin_pro",     "beauty"),
    "linkedin_pro":     ("linkedin_pro",     "old_money",        "beauty"),
    "cinematic":        ("cinematic",        "bw_editorial",     "night_glam"),
    "beauty":           ("beauty",           "k_portrait",       "dream_studio"),
    "vintage_dinner":   ("vintage_dinner",   "night_glam",       "cinematic"),
    "night_glam":       ("night_glam",       "vintage_dinner",   "cinematic"),
    "bw_editorial":     ("bw_editorial",     "cinematic",        "street_style"),
    "street_style":     ("street_style",     "cinematic",        "bw_editorial"),
    "k_portrait":       ("k_portrait",       "beauty",           "spring_bloom"),
    "cafe_aesthetic":   ("cafe_aesthetic",   "bouquet",          "dream_studio"),
    "riviera_summer":   ("riviera_summer",   "spring_bloom",     "cinematic"),
    "spring_bloom":     ("spring_bloom",     "bouquet",          "riviera_summer"),
    "bouquet":          ("bouquet",          "spring_bloom",     "cafe_aesthetic"),
    "dream_studio":     ("dream_studio",     "beauty",           "night_glam"),
    "russia_day":       ("russia_day",       "spring_bloom",     "riviera_summer"),
    "family_set":       ("family_set",       "cafe_aesthetic",   "bouquet"),
    "funny_set":        ("funny_set",        "cinematic",        "linkedin_pro"),
    # retouch_clean is a service — no "похожие стили" carousel
}
