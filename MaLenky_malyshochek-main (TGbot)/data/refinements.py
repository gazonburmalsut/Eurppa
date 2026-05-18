"""Refinement presets for the re-roll / refine flow.

When the assistant looks at an AI-generated photo in the CRM and it's
"almost good but…", they press 🔁 «Переделать» on the photo and pick one
or more presets. The preset texts are appended to the original style prompt
and re-fed to Gemini together with the previously generated image as a
reference (image-to-image). This way Gemini keeps the composition / identity
and only fixes the specific issue.

Presets stay short and orthogonal — they target a single visual problem
each. ``identity_first`` is added implicitly as a leading clause for every
re-roll so the face is never re-derived.
"""

from __future__ import annotations

from dataclasses import dataclass

from data.styles import SCENE_FIDELITY


@dataclass(frozen=True)
class RefinementPreset:
    code: str
    icon: str
    label: str
    instruction: str  # English, fed to Gemini


# Identity guard prepended to every re-roll prompt. Mirrors the
# forensic / anti-beautify framing of ``data.styles.IDENTITY_LOCK`` but
# scoped to a refinement pass: the previously-generated AI image is the
# canvas, the client's original references are the identity anchor.
RE_ROLL_IDENTITY_GUARD = (
    "IDENTITY LOCK (highest priority). This is a refinement pass on "
    "an existing portrait — the attached previously-generated image is "
    "the canvas. Keep the EXACT same face, identity, gender "
    "presentation, age, hair colour, hairstyle, outfit, pose and "
    "framing. Treat both the previous AI image AND the client's "
    "original reference photo(s) as ground truth for facial geometry. "
    "Do NOT re-derive, re-imagine, idealise, symmetrise, beautify, "
    "slim, widen, age-down or stylise the face. Do NOT inflate "
    "cheeks, do NOT widen the jawline, do NOT round the chin, do NOT "
    "enlarge eyes, do NOT reshape the nose or lips. Apply ONLY the "
    "targeted improvement(s) listed below — leave everything else "
    "untouched."
)


REFINEMENT_PRESETS: tuple[RefinementPreset, ...] = (
    RefinementPreset(
        code="bg_clean",
        icon="🌫",
        label="Чище фон",
        instruction=(
            "Clean up the background: remove visual clutter, distracting "
            "objects, stray text, watermarks and artefacts; keep the same "
            "scene and palette but make the backdrop calmer and more "
            "professionally defocused (smooth gradient or natural bokeh). "
            "The subject must remain in identical position and scale."
        ),
    ),
    RefinementPreset(
        code="brighter",
        icon="💡",
        label="Светлее",
        instruction=(
            "Brighten exposure by ~⅔ stop, lift shadows naturally, keep "
            "highlights protected (no clipping). Skin should read healthy "
            "and even — never washed-out. Maintain colour balance and the "
            "original mood; just open up the dark areas."
        ),
    ),
    RefinementPreset(
        code="moody",
        icon="🌑",
        label="Драматичнее свет",
        instruction=(
            "Push the lighting toward cinematic / moody: deeper, richer "
            "shadows, more directional key light, subtle vignette. Keep "
            "skin tone warm and natural, do NOT crush blacks. Same scene, "
            "more dramatic mood."
        ),
    ),
    RefinementPreset(
        code="face_sharp",
        icon="🎯",
        label="Лицо чётче",
        instruction=(
            "Sharpen the face area: restore micro-detail (eyelashes, brow "
            "hairs, fine skin texture, catchlights in the eyes). Avoid "
            "halos, over-sharpening artefacts and plastic look. Background "
            "sharpness stays unchanged."
        ),
    ),
    RefinementPreset(
        code="hands",
        icon="✋",
        label="Поправить руки",
        instruction=(
            "Fix any anatomical issues with hands and fingers: correct "
            "finger count (5 per hand), natural finger length and joint "
            "alignment, proper thumb placement, clean nail shape. Do not "
            "change finger pose dramatically — just fix what is broken."
        ),
    ),
    RefinementPreset(
        code="eyes",
        icon="👁",
        label="Поправить глаза",
        instruction=(
            "Fix the eyes: align both irises so the gaze is consistent, "
            "restore clean catchlight reflections, sharpen iris detail, "
            "remove bloodshot or smudged whites. Eye shape and colour must "
            "stay identical to the reference."
        ),
    ),
    RefinementPreset(
        code="declutter",
        icon="🧹",
        label="Убрать артефакты",
        instruction=(
            "Remove generation artefacts: visible seams, melted accessories, "
            "warped jewellery, doubled limbs, stray strands of hair, broken "
            "patterns on clothing. Keep everything else (scene, lighting, "
            "outfit) intact."
        ),
    ),
    RefinementPreset(
        code="cinema",
        icon="🎨",
        label="Кинематографичнее",
        instruction=(
            "Apply a tasteful cinematic colour grade: gentle teal-and-orange "
            "split toning, slight film grain, soft contrast curve. Skin must "
            "remain natural and healthy; do not push the grade to extremes. "
            "Keep the same composition and story."
        ),
    ),
    RefinementPreset(
        code="palette",
        icon="🎯",
        label="Выровнять цвет",
        instruction=(
            "Neutralise colour casts on the skin (no green/magenta), match "
            "white balance to a clean editorial standard, restore natural "
            "skin tone. Colours of clothing and background can stay as is."
        ),
    ),
    # ├─ NEW — directly addresses the #1 Nano Banana regression on
    # female portraits (apiyi.com 2026 anti-bloat case study).
    RefinementPreset(
        code="slim_face",
        icon="🪞",
        label="Убрать одутловатость",
        instruction=(
            "Fix face shape only: restore the EXACT face geometry from "
            "the client's original reference photos — undo any added "
            "puffiness, cheek inflation, jawline widening, chin "
            "rounding, double chin or general weight gain that the "
            "generation introduced. Re-anchor on the client's original "
            "reference: slim where they are slim, soft where they are "
            "soft, angular where they are angular. Cheekbone "
            "definition, jawline angle, chin point and lip volume must "
            "match the client's reference, NOT the previously generated "
            "image. Keep pose, wardrobe, background and lighting "
            "untouched."
        ),
    ),
    # ├─ NEW — addresses 'scene collapse' / phantom additions.
    RefinementPreset(
        code="no_extras",
        icon="🚫",
        label="Убрать лишних",
        instruction=(
            "Remove anything that should not be in the frame: extra "
            "people, body-doubles of the subject, duplicated or extra "
            "limbs, phantom hands, floating or melted objects, "
            "accessories the original brief did not call for, rendered "
            "text, captions, watermarks or logos. Keep ONLY the main "
            "subject, their pose, wardrobe and the existing background. "
            "Fill any cleared regions with plausible continuation of "
            "the surrounding scene (matching wall, floor, sky or "
            "bokeh)."
        ),
    ),
)


PRESET_BY_CODE: dict[str, RefinementPreset] = {p.code: p for p in REFINEMENT_PRESETS}


def build_refinement_prompt(
    base_prompt: str,
    refinement_instructions: list[str],
    custom_text: str | None = None,
) -> str:
    """Compose the final prompt that goes to Gemini for a re-roll pass.

    Order (mirrors the generation prompt structure in ``data.styles._seed``
    so the refinement pass behaves consistently):
      1. Identity guard (top, highest priority).
      2. Targeted improvements (preset instructions + optional free text).
      3. Original style brief (truncated, for context — not to re-derive).
      4. SCENE_FIDELITY tail (suppresses phantom additions / extra limbs
         on the refined output too).
      5. Short technical tail.
    """
    lines: list[str] = [RE_ROLL_IDENTITY_GUARD]
    if refinement_instructions:
        lines.append("Targeted improvements: " + " ".join(refinement_instructions))
    if custom_text:
        clean = " ".join(custom_text.strip().split())
        if clean:
            lines.append(f"Additional refinement: {clean}")
    if base_prompt:
        # Truncated and explicitly flagged as context-only so Gemini
        # doesn't try to redo the whole scene from scratch.
        lines.append(
            "Original style brief (for context only — do NOT re-derive "
            "the scene from it): " + base_prompt[:1200]
        )
    lines.append(SCENE_FIDELITY)
    lines.append(
        "Output: photo-realistic, razor-sharp focus on the face, natural "
        "fine skin texture (visible pores), vertical 3:4 framing, 2K "
        "resolution."
    )
    return " ".join(lines)
