from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True, frozen=True)
class PricingCard:
    code: str
    kind: str
    label: str
    title: str
    deliverables_count: int
    default_price_rub: int

    @property
    def kind_label(self) -> str:
        return "Пакет" if self.kind == "package" else "Поштучно"

    @property
    def button_text(self) -> str:
        return (
            f"{self.label} — {self.deliverables_count} фото • {self.default_price_rub}₽"
        )

    @property
    def price_per_photo(self) -> int:
        return (
            self.default_price_rub // self.deliverables_count
            if self.deliverables_count
            else 0
        )


# ── Packages (always cheaper per photo than piece) ──
PACKAGE_CARDS: tuple[PricingCard, ...] = (
    PricingCard(
        code="starter",
        kind="package",
        label="⭐ Старт",
        title="Старт",
        deliverables_count=3,
        default_price_rub=179,
    ),
    PricingCard(
        code="popular",
        kind="package",
        label="🔥 Популярный",
        title="Популярный",
        deliverables_count=6,
        default_price_rub=329,
    ),
    PricingCard(
        code="premium",
        kind="package",
        label="👑 Премиум",
        title="Премиум",
        deliverables_count=12,
        default_price_rub=549,
    ),
)

# ── Piece (single-purchase, no leftover balance) ──
# 1 photo = 100₽ base, savings on bundles
PIECE_CARDS: tuple[PricingCard, ...] = (
    PricingCard(
        code="piece1",
        kind="piece",
        label="1 фото",
        title="1 фото",
        deliverables_count=1,
        default_price_rub=100,
    ),
    PricingCard(
        code="piece2",
        kind="piece",
        label="2 фото",
        title="2 фото",
        deliverables_count=2,
        default_price_rub=150,
    ),
    PricingCard(
        code="piece3",
        kind="piece",
        label="3 фото",
        title="3 фото",
        deliverables_count=3,
        default_price_rub=179,
    ),
    PricingCard(
        code="piece5",
        kind="piece",
        label="5 фото",
        title="5 фото",
        deliverables_count=5,
        default_price_rub=290,
    ),
    PricingCard(
        code="piece10",
        kind="piece",
        label="10 фото",
        title="10 фото",
        deliverables_count=10,
        default_price_rub=500,
    ),
)

PRICING_CARDS: tuple[PricingCard, ...] = PACKAGE_CARDS + PIECE_CARDS
PRICING_BY_CODE = {pricing.code: pricing for pricing in PRICING_CARDS}
PACKAGE_BY_CODE = {pricing.code: pricing for pricing in PACKAGE_CARDS}
PIECE_BY_CODE = {pricing.code: pricing for pricing in PIECE_CARDS}
DEFAULT_PRICING_PRICES = {
    pricing.code: pricing.default_price_rub for pricing in PRICING_CARDS
}

# Backward-compatible aliases for older imports.
TARIFF_CARDS = PACKAGE_CARDS
TARIFF_BY_CODE = PACKAGE_BY_CODE
DEFAULT_TARIFF_PRICES = {
    pricing.code: pricing.default_price_rub for pricing in PACKAGE_CARDS
}
