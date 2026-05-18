from __future__ import annotations

from data.styles import (
    LEGACY_STYLE_ALIASES,
    POPULAR_STYLE_CODES,
    STYLE_BY_CODE,
    STYLE_CARDS,
    StyleCard,
)
from Utils.storage import storage


def _style_from_payload(payload: dict[str, str]) -> StyleCard:
    return StyleCard(
        code=payload["code"],
        title=payload["title"],
        emoji=payload.get("emoji", "🎨"),
        short_description=payload["short_description"],
        detail_description=payload["detail_description"],
        prompt_seed=payload["prompt_seed"],
        preview_image_url=payload.get("preview_image_url"),
        kind=payload.get("kind", "generation"),
    )


async def get_style_cards() -> tuple[StyleCard, ...]:
    cards = list(STYLE_CARDS)
    for payload in await storage.list_custom_styles():
        cards.append(_style_from_payload(payload))
    return tuple(cards)


async def get_style_map() -> dict[str, StyleCard]:
    return {style.code: style for style in await get_style_cards()}


async def get_style_by_code(code: str) -> StyleCard | None:
    default_style = STYLE_BY_CODE.get(code)
    if default_style:
        return default_style
    aliased = LEGACY_STYLE_ALIASES.get(code)
    if aliased:
        return STYLE_BY_CODE.get(aliased)
    for payload in await storage.list_custom_styles():
        if payload.get("code") == code:
            return _style_from_payload(payload)
    return None


async def get_popular_style_codes() -> tuple[str, ...]:
    custom_codes = [style.code for style in await get_style_cards() if style.code not in STYLE_BY_CODE]
    return POPULAR_STYLE_CODES + tuple(custom_codes[:3])
