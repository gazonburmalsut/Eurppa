from __future__ import annotations

import html
import logging
import random
import re
import time
from typing import Any
from uuid import uuid4

import data.family_scenarios  # noqa: F401  (registration side effect)
import data.funny_scenarios  # noqa: F401  (registration side effect)

# Importing the holiday-style modules for their registration side effects.
# Each module calls ``register_holiday(...)`` at import time so the registry
# is populated before any handler runs.
import data.russia_day_scenarios  # noqa: F401  (registration side effect)
from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
)
from config import settings
from data.holiday_scenarios import (
    HolidayConfig,
    HolidayScenario,
    get_holiday_config,
    get_holiday_scenario,
    is_holiday_style,
)
from data.styles import StyleCard
from data.tariffs import PACKAGE_CARDS, PIECE_CARDS, PRICING_BY_CODE
from Utils.order_service import (
    mark_consultation_closed,
    post_order_to_crm,
    post_style_consult_to_crm,
    return_order_to_queue,
    safe_edit_order_card,
    send_order_thread_note,
    start_routing,
    start_style_consult_routing,
)
from Utils.storage import results_remaining, storage
from Utils.style_catalog import get_style_by_code, get_style_cards

router = Router(name="user")
logger = logging.getLogger(__name__)
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
RULES_URL = "https://telegra.ph/Neiro-Studio--Usloviya-ispolzovaniya-03-31"
FREE_TEST_CODE = "free_test"


def _uid(data: dict[str, Any], target: Message | CallbackQuery) -> int:
    """Extract user_id from FSM state data, falling back to the event sender."""
    return int(data.get("user_id") or target.from_user.id)


class OrderFlow(StatesGroup):
    waiting_custom_prompt = State()
    waiting_consult_photo = State()
    waiting_references = State()
    waiting_wishes = State()
    waiting_pricing = State()
    waiting_generation_count = State()
    waiting_payment = State()
    # When verification of card payments is enabled (state.payment_verify_enabled)
    # the user lands here after pressing "✅ Я оплатил(а)" — bot waits for a
    # receipt screenshot, or for the "skip / на доверии" tap.
    waiting_payment_receipt = State()
    # After the user taps "🤌 Не зашло" we ask one short clarifying question
    # so the assistant gets the issue immediately as a CRM thread-reply
    # instead of just a thumbs-down (catches problems before public reviews).
    waiting_dislike_reason = State()


# ─────────────────────────────────────────────
# TEXTS
# ─────────────────────────────────────────────

BASE_WELCOME_TEXT = (
    "Привет 👋\n"
    "\n"
    "Загрузи 1–3 фото — сделаю портрет в нужном стиле.\n"
    "\n"
    "1️⃣  Выбери стиль\n"
    "2️⃣  Пришли фото\n"
    "3️⃣  Получи результат здесь\n"
    "\n"
    "💰 От 99 ₽ кадр · пакеты выгоднее.\n"
    "Если что-то явно не так — напиши, разберёмся.\n"
    "\n"
)

HELP_TEXT = (
    "📖 <b>Как пользоваться ботом</b>\n"
    "\n"
    "<b>Оформление за 4 шага:</b>\n"
    "1️⃣ Нажми <b>«📸 Начать съёмку»</b> или /order — выберешь стиль.\n"
    "2️⃣ Пришли <b>1–3 своих фото</b> — лицо крупно, дневной свет, без очков.\n"
    "3️⃣ Добавь пожелания и оплати.\n"
    "4️⃣ Готовый кадр придёт сюда за пару минут.\n"
    "\n"
    "<b>🎨 Стили и сервисы</b>\n"
    "• 14 авторских стилей (Old Money, Cinematic Film, LinkedIn Pro, Soft Selfie…)\n"
    "• 😂 <b>Кино, мемы и приколы</b> — смешные фотосеты без кринжа (Гений офиса 2006, Уходит от взрыва, Белый·Синий·Красный)\n"
    "• 🎀 <b>12 июня · День России</b> — 6 летних сценариев (Триколор-открытка, Красная площадь, Воробьёвы горы, Нева…)\n"
    "• 🏡 <b>Семейные фотосеты</b> — 6 сценариев на 2–5 человек (Дома у окна, У камина, Цветущий парк, Дача, Студия, Праздничный стол)\n"
    "• 🪄 <b>Retouch &amp; Clean</b> — убрать лишнее с фото (посторонних, объекты, дефекты)\n"
    "• ✍️ <b>Свой сценарий</b> — опишешь идею своими словами\n"
    "\n"
    "<b>💰 Оплата</b>\n"
    "• Рубли — карта / СБП\n"
    "• Telegram Stars — внутри бота\n"
    "• Пакеты 3/6/12 фото — выгоднее поштучного, остаток капает на баланс\n"
    "\n"
    "<b>🔒 Проверка</b>\n"
    "Каждый кадр видит ассистент в рабочем чате. Если явно сломано — переделаем без доплаты.\n"
    "\n"
    "<b>⌨️ Команды</b>\n"
    "/start — главное меню\n"
    "/order — начать съёмку\n"
    "/balance — остаток генераций\n"
    "/status — последний заказ\n"
    "/rules — условия использования\n"
    "/cancel — сбросить черновик\n"
    "\n"
    "💬 Напиши прямо сюда — ассистент подскажет в чате заказа."
)

FIRST_RUN_INTRO_TEXT = (
    "🎁 Первый заказ — тестовый кадр бесплатно.\n"
    "Просто нажми «Начать съёмку», и сам увидишь как работает.\n"
    "\n"
)


def help_quick_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📸 Начать съёмку", callback_data="menu:start")],
            [
                InlineKeyboardButton(text="💰 Баланс", callback_data="help:balance"),
                InlineKeyboardButton(text="📋 Условия", callback_data="help:rules"),
            ],
            [InlineKeyboardButton(text="🏠 Главное меню", callback_data="menu:home")],
        ]
    )


PAYMENT_TRUST_BOOSTER = (
    "🔒 <b>Проверка</b>: каждый кадр смотрит ассистент. Если видно, что "
    "явно сломано — переделаем без доплаты.\n"
    "💬 На любом этапе можешь написать прямо сюда — ответим в чате заказа."
)

PRIVACY_LINK_TEXT = (
    f'📋 <a href="{RULES_URL}">Политика конфиденциальности и условия</a>'
)


async def welcome_text(user_id: int | None = None) -> str:
    state = await storage.get_state()
    balance = await storage.get_user_balance(user_id) if user_id else 0
    free_available = bool(
        state.get("free_generation_enabled")
        and user_id
        and await storage.user_has_free_order(user_id)
    )
    extra_lines: list[str] = []
    if balance > 0:
        extra_lines.append(f"💰 На балансе: <b>{balance}</b> фото")
    if free_available:
        extra_lines.append("🎁 Доступен бесплатный тест на 1 фото")
    extra_block = ("\n".join(extra_lines) + "\n\n") if extra_lines else ""
    return BASE_WELCOME_TEXT + extra_block + "👇 <b>Выбери, с чего начнём:</b>"


def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📸 Начать съёмку", callback_data="menu:start")],
            [
                InlineKeyboardButton(
                    text="💡 Каталог идей", url=settings.ideas_channel_url
                )
            ],
        ]
    )


COMING_SOON_STYLES: set[str] = {"funny_set"}


async def styles_keyboard() -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    pair: list[InlineKeyboardButton] = []

    for style in await get_style_cards():
        label = (
            f"{style.emoji} {style.title}"
            if hasattr(style, "emoji") and style.emoji
            else style.title
        )
        if style.code in COMING_SOON_STYLES:
            label += " ⛏️"
        pair.append(
            InlineKeyboardButton(text=label, callback_data=f"style:{style.code}")
        )
        if len(pair) == 2:
            rows.append(pair)
            pair = []

    if pair:
        rows.append(pair)

    rows.append(
        [
            InlineKeyboardButton(text="✍️ Свой сценарий", callback_data="flow:custom"),
            InlineKeyboardButton(
                text="🤝 Помочь с выбором", callback_data="flow:style_help"
            ),
        ]
    )
    rows.append([InlineKeyboardButton(text="↩️ В меню", callback_data="menu:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def prompt_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="↩️ К стилям", callback_data="flow:styles")],
            [InlineKeyboardButton(text="✖️ Отменить", callback_data="flow:cancel")],
        ]
    )


def refs_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➡️ Продолжить", callback_data="flow:refs_continue"
                )
            ],
            [
                InlineKeyboardButton(
                    text="🧹 Очистить фото", callback_data="flow:refs_reset"
                )
            ],
            [
                InlineKeyboardButton(text="↩️ К стилям", callback_data="flow:styles"),
                InlineKeyboardButton(text="✖️ Отменить", callback_data="flow:cancel"),
            ],
        ]
    )


def consult_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="↩️ К стилям", callback_data="flow:styles")],
            [InlineKeyboardButton(text="✖️ Отменить", callback_data="flow:cancel")],
        ]
    )


def wishes_keyboard(*, required: bool = False) -> InlineKeyboardMarkup:
    """Wishes step keyboard.

    ``required=True`` hides the "⏭ Без пожеланий" shortcut so service styles (Retouch &
    Clean, Custom scenario) force the client to describe the task in text.
    """
    rows: list[list[InlineKeyboardButton]] = []
    if not required:
        rows.append(
            [
                InlineKeyboardButton(
                    text="⏭ Без пожеланий", callback_data="flow:wishes_skip"
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(text="↩️ К стилям", callback_data="flow:styles"),
            InlineKeyboardButton(text="✖️ Отменить", callback_data="flow:cancel"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


WISHES_HEAVILY_RECOMMENDED_CODES: set[str] = {
    "dream_studio",
    "beauty",
    "cafe_aesthetic",
    "night_glam",
    "vintage_dinner",
    "riviera_summer",
    "spring_bloom",
    "bouquet",
}


def _wishes_prompt(style_code: str, style_kind: str) -> tuple[str, bool]:
    """Return (message text, is_required) for the wishes step based on the style."""
    if style_kind == "service" and style_code == "retouch_clean":
        return (
            "✏️ <b>Опиши, что почистить</b>\n"
            "Это сервис ретуши — напиши, что убрать с фото: людей на фоне,"
            " предметы, дефекты, надписи. Без этого продолжить не получится.",
            True,
        )
    if style_code in WISHES_HEAVILY_RECOMMENDED_CODES:
        return (
            "⚠️ <b>Для этого стиля пожелания важны</b>\n"
            "Образ сильно зависит от того, что ты опишешь — одежда, цвета, "
            "настроение, детали. Без подсказки модель выберет сама, и "
            "результат может отличаться от ожидания.\n"
            "Если всё-таки хочешь, чтобы решила за тебя — нажми «Без пожеланий».",
            False,
        )
    return (
        "✏️ <b>Пожелания к съёмке</b>\n"
        "Напиши детали: одежда, фон, настроение, локация.\n"
        "Если ничего добавлять не нужно — нажми «Без пожеланий».",
        False,
    )


async def pricing_menu_keyboard(
    *, balance: int, free_available: bool
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if balance > 0:
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"🎞 Использовать баланс • {balance}",
                    callback_data="pricing_group:balance",
                )
            ]
        )
    if free_available:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🎁 Бесплатный тест • 1 фото",
                    callback_data=f"pricing:{FREE_TEST_CODE}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="🔥 Купить пакет", callback_data="pricing_group:package"
            ),
            InlineKeyboardButton(
                text="🧩 Поштучно", callback_data="pricing_group:piece"
            ),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(text="↩️ К стилям", callback_data="flow:styles"),
            InlineKeyboardButton(text="✖️ Отменить", callback_data="flow:cancel"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def pricing_group_keyboard(group: str) -> InlineKeyboardMarkup:
    prices = await storage.get_pricing_prices()
    rows: list[list[InlineKeyboardButton]] = []

    cards = PACKAGE_CARDS if group == "package" else PIECE_CARDS
    for pricing in cards:
        price = prices.get(pricing.code, pricing.default_price_rub)
        if group == "package":
            suffix = f"{pricing.deliverables_count} фото • {price}₽"
        else:
            suffix = f"{price}₽"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{pricing.label} — {suffix}",
                    callback_data=f"pricing:{pricing.code}",
                )
            ]
        )

    rows.append(
        [
            InlineKeyboardButton(text="↩️ К выбору цены", callback_data="flow:pricing"),
            InlineKeyboardButton(text="✖️ Отменить", callback_data="flow:cancel"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def pricing_group_text(group: str) -> str:
    prices = await storage.get_pricing_prices()
    if group == "package":
        lines = [
            "🔥 <b>Пакеты — выгоднее всего</b>",
            "",
            "Покупаешь пакет один раз, выбираешь сколько фото"
            " запустить сейчас. Остаток сохраняется на балансе и не сгорает.",
            "",
        ]
        for pricing in PACKAGE_CARDS:
            price = prices.get(pricing.code, pricing.default_price_rub)
            per_photo = price // pricing.deliverables_count
            lines.append(
                f"▸ <b>{html.escape(pricing.label)}</b> — {pricing.deliverables_count} фото "
                f"за <b>{price} ₽</b>  <tg-spoiler>({per_photo}₽/шт)</tg-spoiler>"
            )
    else:
        lines = [
            "🧩 <b>Поштучно</b>",
            "",
            "Платишь ровно за фото, которые снимаешь прямо сейчас — без "
            "накопительного баланса, без остатков «на потом». Для теста советую 1–3 фото.",
            "",
            "<i>💡 Если планируешь возвращаться — пакет выгоднее: "
            "остаток капает на баланс и ждёт тебя.</i>",
            "",
        ]
        for pricing in PIECE_CARDS:
            price = prices.get(pricing.code, pricing.default_price_rub)
            if pricing.deliverables_count > 1:
                per_photo = price // pricing.deliverables_count
                lines.append(
                    f"▸ <b>{pricing.deliverables_count} фото</b> — <b>{price} ₽</b>  <tg-spoiler>({per_photo}₽/шт)</tg-spoiler>"
                )
            else:
                lines.append(
                    f"▸ <b>{pricing.deliverables_count} фото</b> — <b>{price} ₽</b>"
                )

    lines.extend(["", "Выбери нужный вариант 👇"])
    return "\n".join(lines)


def count_keyboard(
    max_count: int, *, back_callback: str, max_label: str
) -> InlineKeyboardMarkup:
    quick_values: list[int] = []
    for candidate in (
        1,
        2,
        3,
        max_count // 2 if max_count > 3 else max_count,
        max_count,
    ):
        if 1 <= candidate <= max_count and candidate not in quick_values:
            quick_values.append(candidate)

    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []
    for value in quick_values:
        label = max_label if value == max_count else f"{value} фото"
        row.append(InlineKeyboardButton(text=label, callback_data=f"count:set:{value}"))
        if len(row) == 3:
            rows.append(row)
            row = []
    if row:
        rows.append(row)

    rows.append(
        [InlineKeyboardButton(text="✍️ Ввести числом", callback_data="count:manual")]
    )
    rows.append(
        [
            InlineKeyboardButton(text="↩️ Назад", callback_data=back_callback),
            InlineKeyboardButton(text="✖️ Отменить", callback_data="flow:cancel"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def payment_keyboard(
    *, mode: str, methods: list[str], allow_test_mode: bool
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if mode == "free":
        rows.append(
            [
                InlineKeyboardButton(
                    text="✨ Запустить тест", callback_data="flow:submit:free"
                )
            ]
        )
    elif mode == "balance":
        rows.append(
            [
                InlineKeyboardButton(
                    text="🎞 Списать с баланса", callback_data="flow:submit:balance"
                )
            ]
        )
    else:
        method_buttons: list[InlineKeyboardButton] = []
        labels = {
            "card": ("💳 Карта", "pay:card"),
            "stars": ("⭐ Stars", "pay:stars"),
        }
        for method in methods:
            label = labels.get(method)
            if not label:
                continue
            method_buttons.append(
                InlineKeyboardButton(text=label[0], callback_data=label[1])
            )
            if len(method_buttons) == 2:
                rows.append(method_buttons)
                method_buttons = []
        if method_buttons:
            rows.append(method_buttons)
        if allow_test_mode:
            rows.append(
                [
                    InlineKeyboardButton(
                        text="🧪 Запуск без оплаты",
                        callback_data="flow:submit:payments_off",
                    )
                ]
            )
    rows.append(
        [InlineKeyboardButton(text="↩️ К выбору цены", callback_data="flow:pricing")]
    )
    rows.append([InlineKeyboardButton(text="✖️ Отменить", callback_data="flow:cancel")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def card_payment_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Я оплатил(а)", callback_data="flow:submit:card"
                )
            ],
            [InlineKeyboardButton(text="↩️ К оплате", callback_data="flow:payment")],
            [InlineKeyboardButton(text="✖️ Отменить", callback_data="flow:cancel")],
        ]
    )


def user_status_label(order: dict[str, Any]) -> str:
    mapping = {
        "awaiting_manual_claim": "⏳ Заказ принят и в очереди",
        "manual_in_progress": "🎨 Заказ в работе",
        "ai_processing": "⚡ AI генерирует кадры",
        "awaiting_client_materials": "📷 Жду новые фото от тебя",
        "completed": "✅ Заказ готов",
        "failed": "🔧 Заказ на ручной доработке",
        "expired": "⏰ Заказ закрыт по времени",
    }
    return mapping.get(order.get("status"), "🔄 Статус обновляется")


def order_status_text(order: dict[str, Any]) -> str:
    feedback = order.get("feedback")
    feedback_text = {
        "like": "❤️ понравилось",
        "dislike": "👎 не понравилось",
    }.get(feedback, "ещё не оценен")
    remaining = results_remaining(order)
    pricing_label = (
        order.get("pricing_label")
        or order.get("tariff_badge")
        or order.get("tariff_title")
        or "—"
    )
    balance_line = ""
    if order.get("balance_after_order") is not None:
        balance_line = (
            f"\n💰 Баланс после заказа: <b>{order.get('balance_after_order')}</b>"
        )

    return (
        f"📋 <b>Заказ {html.escape(order['order_id'])}</b>\n"
        f"\n"
        f"▸ Статус: <b>{html.escape(user_status_label(order))}</b>\n"
        f"▸ Формат: <b>{html.escape(pricing_label)}</b>\n"
        f"▸ Осталось кадров: <b>{remaining}</b>\n"
        f"▸ Стиль: <b>{html.escape(order['style_title'])}</b>\n"
        f"▸ Реакция: <b>{html.escape(feedback_text)}</b>"
        f"{balance_line}"
    )


async def show_main_menu(
    target: Message | CallbackQuery, *, text: str | None = None
) -> None:
    user_id = (
        target.from_user.id
        if isinstance(target, CallbackQuery)
        else target.from_user.id
    )
    payload = text or await welcome_text(user_id)
    if isinstance(target, CallbackQuery) and target.message:
        await target.message.edit_text(
            payload, reply_markup=main_menu_keyboard(), disable_web_page_preview=True
        )
        return
    if isinstance(target, Message):
        await target.answer(
            payload, reply_markup=main_menu_keyboard(), disable_web_page_preview=True
        )


async def show_styles(target: Message | CallbackQuery) -> None:
    text = (
        "🎨 <b>Выбери стиль</b>\n"
        "\n"
        "Или нажми «Помочь с выбором» — пришли одно фото и подберём вместе."
    )
    if isinstance(target, CallbackQuery) and target.message:
        await target.message.edit_text(text, reply_markup=await styles_keyboard())
        return
    if isinstance(target, Message):
        await target.answer(text, reply_markup=await styles_keyboard())


def active_order_text(order: dict[str, Any]) -> str:
    return (
        f"⚠️ <b>У тебя уже активна съёмка {html.escape(order['order_id'])}</b>\n"
        f"\n"
        f"▸ Формат: <b>{html.escape(order.get('pricing_label') or '—')}</b>\n"
        f"▸ Стиль: <b>{html.escape(order.get('style_title') or '—')}</b>\n"
        f"▸ Осталось кадров: <b>{results_remaining(order)}</b>\n"
        "\n"
        "Дождись завершения текущей съёмки, чтобы не платить дважды 🙌"
    )


def active_order_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="\U0001f504 Хочу сделать ещё заказ",
                    callback_data="menu:force_new_order",
                )
            ],
            [
                InlineKeyboardButton(
                    text="\U0001f4f7 Добавить фото к текущему",
                    callback_data="flow:add_photos_to_active",
                )
            ],
            [InlineKeyboardButton(text="\U0001f3e0 В меню", callback_data="menu:home")],
        ]
    )


async def ensure_no_active_order(target: Message | CallbackQuery, user_id: int) -> bool:
    active_order = await storage.get_active_order_for_user(user_id)
    if not active_order:
        return True

    text = active_order_text(active_order)
    if isinstance(target, CallbackQuery) and target.message:
        await target.answer(
            "\u26a0\ufe0f Предыдущий заказ ещё в работе!", show_alert=True
        )
        await target.message.edit_text(text, reply_markup=active_order_keyboard())
    elif isinstance(target, Message):
        await target.answer(text, reply_markup=active_order_keyboard())
    return False


async def _render_step(
    target: Message | CallbackQuery, text: str, reply_markup: InlineKeyboardMarkup
) -> None:
    if isinstance(target, CallbackQuery) and target.message:
        await target.message.edit_text(
            text, reply_markup=reply_markup, disable_web_page_preview=True
        )
        return
    if isinstance(target, Message):
        await target.answer(
            text, reply_markup=reply_markup, disable_web_page_preview=True
        )


async def ensure_orders_open(target: Message | CallbackQuery) -> bool:
    state = await storage.get_state()
    if state.get("bot_enabled"):
        return True

    text = "⏸ Сейчас приём новых заказов на паузе. Попробуй чуть позже!"
    if isinstance(target, CallbackQuery):
        await target.answer(text, show_alert=True)
    else:
        await target.answer(text)
    return False


def style_card_text(style: StyleCard, saved_references: int) -> str:
    emoji = style.emoji if hasattr(style, "emoji") and style.emoji else "🎨"
    saved_note = (
        f"📎 Уже сохранено {saved_references} фото. "
        "Можно дослать ещё или сразу нажать «Продолжить».\n\n"
        if saved_references
        else "📸 Теперь отправь 1–3 своих фото.\n\n"
    )
    return (
        f"{emoji} <b>{html.escape(style.title)}</b>\n"
        f"{html.escape(style.detail_description)}\n\n"
        f"{saved_note}"
        "📌 <b>Требования к фото:</b>\n"
        "▸ Лицо крупно, без очков и масок\n"
        "▸ Хорошее освещение, без фильтров\n"
        "▸ Взгляд прямо в камеру"
    )


def _draft_prompt(data: dict[str, Any], wishes: str) -> str:
    seed = data.get("style_prompt_seed", "")
    parts = []
    if seed:
        parts.append(seed)
    if data.get("custom_prompt"):
        parts.append(data["custom_prompt"])
    if wishes:
        parts.append(f"Additional wishes: {wishes}")
    parts.append(
        "Preserve identity, realistic skin texture, premium photo quality, clean facial proportions."
    )
    return ". ".join(parts)


def _extract_reference(message: Message) -> dict[str, Any] | None:
    if message.photo:
        photo = message.photo[-1]
        return {
            "type": "photo",
            "file_id": photo.file_id,
            "file_unique_id": photo.file_unique_id,
            "mime_type": "image/jpeg",
            "message_id": message.message_id,
        }

    if message.document and (message.document.mime_type or "").startswith("image/"):
        return {
            "type": "document",
            "file_id": message.document.file_id,
            "file_unique_id": message.document.file_unique_id,
            "mime_type": message.document.mime_type or "image/png",
            "message_id": message.message_id,
        }

    if message.text:
        urls = URL_RE.findall(message.text)
        if urls:
            return {
                "type": "link",
                "url": urls[0],
                "message_id": message.message_id,
            }

    return None


async def _replacement_order_for_user(user_id: int) -> dict[str, Any] | None:
    for order in await storage.get_recent_orders(user_id, limit=10):
        if order.get("status") == "awaiting_client_materials":
            return order
    return None


async def _finalize_reference_replacement(
    message: Message, order: dict[str, Any]
) -> dict[str, Any] | None:
    pending = list(order.get("pending_reference_replacement") or [])
    if not pending:
        return None

    updated = await storage.update_order(
        order["order_id"],
        references=pending,
        pending_reference_replacement=[],
        awaiting_reference_replacement=False,
    )
    if not updated:
        return None

    returned = await return_order_to_queue(
        message.bot, updated["order_id"], reason="references_updated"
    )
    if returned:
        await send_order_thread_note(
            message.bot,
            returned,
            f"📷 Клиент обновил материалы по {returned['order_id']}: {len(pending)} шт.",
        )
    return returned or updated


def wheel_keyboard(order_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🎡 Крутить колесо", callback_data=f"wheel:spin:{order_id}"
                )
            ]
        ]
    )


def _wheel_weight(profile: str, prize_code: str, base_weight: int) -> int:
    if profile == "soft" and prize_code in {
        "bonus_1",
        "bonus_2",
        "discount_10",
        "jackpot",
    }:
        return max(base_weight + 8, 1)
    if profile == "strict" and prize_code in {"bonus_2", "discount_10", "jackpot"}:
        return max(base_weight // 2, 1)
    return max(base_weight, 1)


def _default_stars_price(price_rub: int) -> int:
    return max(1, round(price_rub / 4))


def _payment_mode(data: dict[str, Any]) -> str:
    if data.get("pricing_kind") == "free":
        return "free"
    if data.get("pricing_kind") == "balance":
        return "balance"
    return "paid"


async def _available_payment_methods(data: dict[str, Any]) -> tuple[list[str], bool]:
    runtime_state = await storage.get_state()
    if not runtime_state.get("payments_enabled"):
        return [], True

    methods: list[str] = []
    if runtime_state.get("card_payment_enabled"):
        methods.append("card")
    if runtime_state.get("stars_enabled") and data.get("price_stars"):
        methods.append("stars")
    return methods, False


async def _show_count_picker(
    target: Message | CallbackQuery,
    state: FSMContext,
    *,
    count_source: str,
    max_count: int,
    title: str,
    subtitle: str,
    max_label: str,
) -> None:
    await state.update_data(count_source=count_source, count_max=max_count)
    await state.set_state(OrderFlow.waiting_generation_count)
    await _render_step(
        target,
        f"🔢 <b>{html.escape(title)}</b>\n\n{html.escape(subtitle)}\n\nМожно нажать кнопку ниже или отправить число сообщением.",
        count_keyboard(max_count, back_callback="flow:pricing", max_label=max_label),
    )


async def _apply_generation_count(
    target: Message | CallbackQuery, state: FSMContext, count: int
) -> None:
    data = await state.get_data()
    if "style_title" not in data:
        await show_main_menu(target, text="⏳ Сессия устарела — начни заказ заново.")
        await state.clear()
        return
    max_count = int(data.get("count_max") or 0)
    if count < 1 or count > max_count:
        text = f"Можно выбрать от 1 до {max_count}."
        if isinstance(target, CallbackQuery):
            await target.answer(text, show_alert=True)
        else:
            await target.answer(text)
        return

    count_source = data.get("count_source")
    user_id = _uid(data, target)
    balance = await storage.get_user_balance(user_id)
    updates: dict[str, Any] = {
        "deliverables_count": count,
        "balance_used": count,
    }
    if count_source == "package":
        package_total = int(data.get("package_generation_count") or 0)
        updates["balance_after_order"] = balance + package_total - count
    else:
        updates["balance_after_order"] = balance - count

    await state.update_data(**updates)
    await _show_payment(target, state)


async def _manual_available() -> bool:
    runtime_state = await storage.get_state()
    manual_order_id = runtime_state.get("manual_order_id")
    manual_busy = False
    if manual_order_id:
        active_manual = await storage.get_order(manual_order_id)
        manual_busy = bool(
            active_manual
            and active_manual.get("status") == "manual_in_progress"
            and results_remaining(active_manual) > 0
        )
    return bool(
        runtime_state.get("assistant_online")
        and runtime_state.get("bot_enabled")
        and not manual_busy
    )


async def _create_order_from_data(
    bot,
    *,
    user_id: int,
    first_name: str,
    username: str,
    data: dict[str, Any],
    payment_method: str,
    payment_status: str,
    payment_charge_id: str | None = None,
    payment_provider_charge_id: str | None = None,
    source: str = "telegram",
) -> dict[str, Any]:
    # Track how much was debited so we can roll it back if the CRM post fails
    # (Telegram MESSAGE_TOO_LONG, network blip, …). Without this the user lost
    # photos from balance and saw a hung button — see crm_order_text truncation.
    debited_from_balance: int = 0
    if data["pricing_kind"] == "balance":
        success, balance_after = await storage.consume_user_balance(
            user_id,
            int(data["deliverables_count"]),
            first_name=first_name,
            username=username,
        )
        if not success:
            raise RuntimeError("balance_not_enough")
        debited_from_balance = int(data["deliverables_count"])
    elif data["pricing_kind"] == "package":
        await storage.adjust_user_balance(
            user_id,
            int(data.get("package_generation_count") or 0),
            first_name=first_name,
            username=username,
        )
        _, balance_after = await storage.consume_user_balance(
            user_id,
            int(data["deliverables_count"]),
            first_name=first_name,
            username=username,
        )
    else:
        balance_after = await storage.get_user_balance(user_id)

    manual_available = await _manual_available()
    is_free_order = bool(data.get("is_free_order"))

    # How long between "Card payment" screen and "I paid" tap — always recorded
    # for manual_card payments (fraud heuristic, see CRM card suffix).
    payment_claim_delay_sec: float | None = None
    if payment_method == "manual_card":
        shown_at = data.get("card_payment_shown_at")
        if isinstance(shown_at, (int, float)):
            payment_claim_delay_sec = max(0.0, time.time() - float(shown_at))

    order_payload = {
        "user_id": user_id,
        "first_name": first_name or "Клиент",
        "username": username or "",
        "pricing_kind": data["pricing_kind"],
        "pricing_code": data["pricing_code"],
        "pricing_label": data["pricing_label"],
        "deliverables_count": data["deliverables_count"],
        "style_code": data.get("style_code", "custom"),
        "style_kind": data.get("style_kind", "generation"),
        "style_title": data["style_title"],
        "style_description": data["style_description"],
        "style_prompt_seed": data.get("style_prompt_seed", ""),
        "custom_prompt": data.get("custom_prompt", ""),
        "prompt": data["prompt"],
        "wishes": data.get("wishes", ""),
        "references": data.get("references", []),
        "price_rub": 0
        if payment_method in {"balance", "free"} or is_free_order
        else data.get("price_rub", 0),
        "price_stars": data.get("price_stars", 0),
        "is_free_order": is_free_order,
        "payment_method": payment_method,
        "payment_status": payment_status,
        "payment_charge_id": payment_charge_id,
        "payment_provider_charge_id": payment_provider_charge_id,
        "payment_claim_delay_sec": payment_claim_delay_sec,
        "status": "awaiting_manual_claim" if manual_available else "ai_processing",
        "result_mode": None if manual_available else "ai",
        "manual_results_sent": 0,
        "ai_results_sent": 0,
        "results_sent": 0,
        "balance_used": int(data.get("balance_used") or 0),
        "balance_after_order": balance_after,
        "package_generation_count": data.get("package_generation_count"),
        "source": source,
    }

    if data["pricing_kind"] == "package":
        order_payload.update(
            {
                "tariff_code": data["pricing_code"],
                "tariff_title": data.get("pricing_title", data["pricing_label"]),
                "tariff_badge": data["pricing_label"],
            }
        )

    order = await storage.create_order(order_payload)

    if is_free_order:
        await storage.mark_free_order_used(user_id)

    try:
        order = await post_order_to_crm(bot, order)
    except Exception as exc:  # pragma: no cover — defensive net for Telegram quirks
        logger.exception(
            "post_order_to_crm failed for %s: %s", order.get("order_id"), exc
        )
        # Roll back the balance debit (so the user keeps their photos) and mark
        # the order as failed; the caller will surface a clear error to the UI.
        if debited_from_balance > 0:
            await storage.adjust_user_balance(
                user_id,
                debited_from_balance,
                first_name=first_name,
                username=username,
            )
        await storage.update_order(
            order["order_id"],
            status="failed",
            route_reason="crm_post_failed",
        )
        raise RuntimeError("crm_post_failed") from exc
    await start_routing(bot, order["order_id"])
    return order


def _order_created_text(order: dict[str, Any]) -> str:
    balance_after = order.get("balance_after_order")
    if order.get("pricing_kind") == "package":
        return (
            f"✅ Заказ <b>{html.escape(order['order_id'])}</b> принят!\n\n"
            f"Запускаю <b>{order['deliverables_count']}</b> фото из пакета.\n"
            f"💰 На балансе останется: <b>{balance_after}</b>"
        )
    if order.get("pricing_kind") == "balance":
        return (
            f"✅ Заказ <b>{html.escape(order['order_id'])}</b> принят!\n\n"
            f"Списал с баланса <b>{order['deliverables_count']}</b> фото.\n"
            f"💰 Остаток: <b>{balance_after}</b>"
        )
    if order.get("is_free_order"):
        return (
            f"🎁 Тестовый заказ <b>{html.escape(order['order_id'])}</b> принят!\n\n"
            f"Как только кадр будет готов — пришлю его сюда."
        )
    return (
        f"✅ Заказ <b>{html.escape(order['order_id'])}</b> принят!\n\n"
        f"Сет на <b>{order['deliverables_count']}</b> кадров."
        f" Результат пришлю сюда, как только будет готов 🔥"
    )


async def _create_order_from_state(
    callback: CallbackQuery, state: FSMContext, payment_method: str
) -> None:
    if not await ensure_orders_open(callback):
        return

    data = await state.get_data()
    if not data.get("references"):
        await callback.answer("Сначала добавь хотя бы одно фото", show_alert=True)
        return
    if not data.get("pricing_code"):
        await callback.answer("Сначала выбери цену", show_alert=True)
        return
    if data.get("is_free_order") and not await storage.user_has_free_order(
        callback.from_user.id
    ):
        await callback.answer(
            "Бесплатный тест уже использован. Выбери пакет или поштучный вариант.",
            show_alert=True,
        )
        return

    payment_status = "unpaid" if payment_method == "payments_off" else "paid"
    try:
        order = await _create_order_from_data(
            callback.bot,
            user_id=callback.from_user.id,
            first_name=callback.from_user.first_name or "Клиент",
            username=callback.from_user.username or "",
            data=data,
            payment_method=payment_method,
            payment_status=payment_status,
        )
    except RuntimeError as exc:
        if str(exc) == "crm_post_failed":
            await callback.answer(
                "Ой, заказ не ушёл в работу — вернул фото на баланс. "
                "Попробуй ещё раз через минуту.",
                show_alert=True,
            )
            return
        await callback.answer(
            "На балансе не хватает фото. Проверь /balance.", show_alert=True
        )
        return

    await state.clear()
    await callback.message.edit_text(
        _order_created_text(order), reply_markup=main_menu_keyboard()
    )
    await callback.answer("Заказ отправлен в работу ✨")


async def _send_invoice_for_current_state(
    callback: CallbackQuery, state: FSMContext, method: str
) -> None:
    data = await state.get_data()
    if not data.get("pricing_code"):
        await callback.answer("Сначала выбери цену.", show_alert=True)
        return

    if method == "stars" and int(data.get("price_stars") or 0) <= 0:
        await callback.answer(
            "Для этого варианта ещё не выставлена цена в Stars.", show_alert=True
        )
        return

    payload = f"neiro:{method}:{uuid4().hex[:16]}"
    draft = {
        "user_id": callback.from_user.id,
        "first_name": callback.from_user.first_name or "Клиент",
        "username": callback.from_user.username or "",
        "payment_method": method,
        "order_data": data,
    }
    await storage.create_payment_draft(payload, draft)

    title = f"{settings.bot_name} • {data['style_title']}"
    description = f"{data['pricing_label']} • {data['deliverables_count']} фото"
    try:
        if method == "stars":
            price_stars = int(data.get("price_stars") or 0)
            await callback.bot.send_invoice(
                chat_id=callback.from_user.id,
                title=title,
                description=description,
                payload=payload,
                currency="XTR",
                prices=[LabeledPrice(label=data["pricing_label"], amount=price_stars)],
                provider_token="",
            )
        else:
            await callback.answer("Неизвестный способ оплаты.", show_alert=True)
            await storage.pop_payment_draft(payload)
            return
    except TelegramBadRequest:
        await storage.pop_payment_draft(payload)
        await callback.answer(
            "Не удалось отправить счёт. Попробуй через пару секунд.", show_alert=True
        )
        return

    await callback.message.edit_text(
        "📩 Счёт отправлен отдельным сообщением выше.\nПосле оплаты заказ автоматически уйдёт в работу.",
        reply_markup=payment_keyboard(mode="paid", methods=[], allow_test_mode=False),
    )
    await callback.answer("Счёт отправлен")


async def _show_pricing(
    target: Message | CallbackQuery, state: FSMContext, wishes: str
) -> None:
    data = await state.get_data()
    if "style_title" not in data:
        await show_main_menu(target, text="⏳ Сессия устарела — начни заказ заново.")
        await state.clear()
        return
    user_id = _uid(data, target)
    prompt = _draft_prompt(data, wishes)
    user_balance = await storage.get_user_balance(user_id)
    runtime_state = await storage.get_state()
    free_available = bool(
        runtime_state.get("free_generation_enabled")
        and await storage.user_has_free_order(user_id)
    )

    await state.update_data(
        wishes=wishes,
        prompt=prompt,
        is_free_order=False,
        balance_used=0,
        package_generation_count=None,
        balance_after_order=None,
    )
    await state.set_state(OrderFlow.waiting_pricing)

    prices = await storage.get_pricing_prices()
    package_start = min(
        PACKAGE_CARDS, key=lambda card: prices.get(card.code, card.default_price_rub)
    )
    package_end = max(
        PACKAGE_CARDS, key=lambda card: prices.get(card.code, card.default_price_rub)
    )
    piece_start = PIECE_CARDS[0]

    parts = [
        "💰 <b>Выбор цены</b>",
        "",
        f"▸ Стиль: <b>{html.escape(data['style_title'])}</b>",
        f"▸ Материалы: <b>{len(data.get('references', []))}</b>",
        f"▸ Пожелания: {html.escape(wishes or '—')}",
        f"▸ Баланс: <b>{user_balance}</b> фото",
        "",
        f"🔥 Пакеты: от <b>{prices.get(package_start.code, package_start.default_price_rub)}₽</b>"
        f" до <b>{prices.get(package_end.code, package_end.default_price_rub)}₽</b>",
        f"🧩 Поштучно: от <b>{prices.get(piece_start.code, piece_start.default_price_rub)}₽</b>",
    ]
    if free_available:
        parts.extend(["", "🎁 Бесплатный тест на 1 фото тоже доступен."])
    if user_balance > 0:
        parts.extend(["", "💰 Можно списать нужное количество из баланса."])

    await _render_step(
        target,
        "\n".join(parts),
        await pricing_menu_keyboard(
            balance=user_balance, free_available=free_available
        ),
    )


async def _show_payment(target: Message | CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    if "style_title" not in data:
        await show_main_menu(target, text="⏳ Сессия устарела — начни заказ заново.")
        await state.clear()
        return
    mode = _payment_mode(data)
    methods, allow_test_mode = await _available_payment_methods(data)
    await state.set_state(OrderFlow.waiting_payment)

    price_label = (
        "0 ₽" if mode in {"free", "balance"} else f"{data.get('price_rub', 0)} ₽"
    )
    if mode == "free":
        payment_hint = "🎁 Это бесплатный тест. Заказ сразу уйдёт в работу."
    elif mode == "balance":
        payment_hint = (
            f"🎞 С баланса спишется <b>{data['deliverables_count']}</b> фото.\n"
            f"💰 Останется: <b>{data.get('balance_after_order', 0)}</b>"
        )
    elif allow_test_mode:
        payment_hint = "🧪 Платежи сейчас скрыты для теста. Можно запустить без оплаты."
    elif methods:
        payment_hint = "Выбери удобный способ оплаты 👇"
    else:
        payment_hint = "Способы оплаты сейчас скрыты. Вернись позже."

    extra_price = (
        f"\n⭐ Цена в Stars: <b>{data['price_stars']}</b>"
        if data.get("price_stars") and "stars" in methods
        else ""
    )
    await _render_step(
        target,
        "📝 <b>Проверь заказ</b>\n"
        "\n"
        f"▸ Формат: <b>{html.escape(data['pricing_label'])}</b>\n"
        f"▸ Кадров: <b>{data['deliverables_count']}</b>\n"
        f"▸ Стиль: <b>{html.escape(data['style_title'])}</b>\n"
        f"▸ Материалы: <b>{len(data.get('references', []))}</b>\n"
        f"▸ Пожелания: {html.escape(data.get('wishes') or '—')}\n"
        f"▸ Стоимость: <b>{price_label}</b>{extra_price}\n"
        "\n"
        f"{payment_hint}\n"
        "\n"
        f"{PAYMENT_TRUST_BOOSTER}\n"
        "\n"
        f"{PRIVACY_LINK_TEXT}",
        payment_keyboard(mode=mode, methods=methods, allow_test_mode=allow_test_mode),
    )


# ─────────────────────────────────────────────
# HANDLERS
# ─────────────────────────────────────────────


@router.message(CommandStart())
async def start_command(message: Message, state: FSMContext) -> None:
    if message.chat.id == settings.crm_chat_id:
        return
    await storage.ensure_user(
        message.from_user.id, message.from_user.first_name, message.from_user.username
    )
    await state.clear()
    # First-time visitors get a one-time friendly intro prepended to the
    # welcome.  Regulars never see this again.
    is_first = await storage.is_first_visit(message.from_user.id)
    if is_first:
        await storage.mark_intro_shown(message.from_user.id)
        intro = FIRST_RUN_INTRO_TEXT + await welcome_text(message.from_user.id)
        await show_main_menu(message, text=intro)
        return
    await show_main_menu(message)


@router.message(Command("help"))
async def help_command(message: Message) -> None:
    if message.chat.id == settings.crm_chat_id:
        return
    await message.answer(
        HELP_TEXT,
        disable_web_page_preview=True,
        reply_markup=help_quick_keyboard(),
    )


@router.callback_query(F.data == "help:balance")
async def help_balance(callback: CallbackQuery) -> None:
    balance = await storage.get_user_balance(callback.from_user.id)
    await callback.answer()
    await callback.message.answer(f"💰 На твоём балансе сейчас <b>{balance}</b> фото.")


@router.callback_query(F.data == "help:rules")
async def help_rules(callback: CallbackQuery) -> None:
    await callback.answer()
    await callback.message.answer(
        "📋 <b>Условия использования</b>\n\n"
        f'👉 <a href="{RULES_URL}">Открыть условия</a>',
        disable_web_page_preview=True,
    )


@router.message(Command("rules"))
async def rules_command(message: Message) -> None:
    if message.chat.id == settings.crm_chat_id:
        return
    await message.answer(
        "📋 <b>Условия использования</b>\n"
        "\n"
        f"Ознакомься с правилами перед заказом:\n"
        f'👉 <a href="{RULES_URL}">Открыть условия</a>',
        disable_web_page_preview=True,
    )


@router.message(Command("balance"))
async def balance_command(message: Message) -> None:
    if message.chat.id == settings.crm_chat_id:
        return
    balance = await storage.get_user_balance(message.from_user.id)
    await message.answer(f"💰 На твоём балансе сейчас <b>{balance}</b> фото.")


@router.message(Command("order"))
async def order_command(message: Message, state: FSMContext) -> None:
    if message.chat.id == settings.crm_chat_id:
        return
    await storage.ensure_user(
        message.from_user.id, message.from_user.first_name, message.from_user.username
    )
    await state.clear()
    await state.update_data(
        user_id=message.from_user.id,
        first_name=message.from_user.first_name or "Клиент",
        username=message.from_user.username or "",
        references=[],
    )
    if not await ensure_orders_open(message):
        return
    if not await ensure_no_active_order(message, message.from_user.id):
        return
    await show_styles(message)


@router.message(Command("status"))
async def status_command(message: Message) -> None:
    if message.chat.id == settings.crm_chat_id:
        return
    order = await storage.get_last_order(message.from_user.id)
    if not order:
        await message.answer(
            "У тебя пока нет заказов. Нажми /order — соберём первый! 🎨"
        )
        return
    await message.answer(order_status_text(order))


@router.message(Command("cancel"))
async def cancel_command(message: Message, state: FSMContext) -> None:
    if message.chat.id == settings.crm_chat_id:
        return
    await state.clear()
    await show_main_menu(message, text="🗑 Черновик удалён.\n\n" + await welcome_text())


@router.callback_query(F.data == "menu:home")
async def menu_home(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await show_main_menu(callback)
    await callback.answer()


@router.callback_query(F.data == "menu:start")
async def menu_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await ensure_orders_open(callback):
        return
    await storage.ensure_user(
        callback.from_user.id,
        callback.from_user.first_name,
        callback.from_user.username,
    )
    await state.clear()
    await state.update_data(
        user_id=callback.from_user.id,
        first_name=callback.from_user.first_name or "Клиент",
        username=callback.from_user.username or "",
        references=[],
    )
    if not await ensure_no_active_order(callback, callback.from_user.id):
        await callback.answer()
        return
    await show_styles(callback)
    await callback.answer()


@router.callback_query(F.data == "menu:force_new_order")
async def force_new_order(callback: CallbackQuery, state: FSMContext) -> None:
    if not await ensure_orders_open(callback):
        return
    await storage.ensure_user(
        callback.from_user.id,
        callback.from_user.first_name,
        callback.from_user.username,
    )
    await state.clear()
    await state.update_data(
        user_id=callback.from_user.id,
        first_name=callback.from_user.first_name or "Клиент",
        username=callback.from_user.username or "",
        references=[],
    )
    await show_styles(callback)
    await callback.answer()


@router.callback_query(F.data == "flow:add_photos_to_active")
async def add_photos_to_active(callback: CallbackQuery) -> None:
    active_order = await storage.get_active_order_for_user(callback.from_user.id)
    if not active_order:
        await callback.answer("Активный заказ не найден.", show_alert=True)
        return
    if active_order.get("status") == "awaiting_client_materials":
        await callback.message.edit_text(
            f"\U0001f4f7 Пришли 1\u20133 новых фото по заказу <b>{html.escape(active_order['order_id'])}</b>.\n"
            "\u041aогда закончишь \u2014 отправь /ready.",
            reply_markup=main_menu_keyboard(),
        )
    else:
        await callback.answer(
            "\u0417аказ сейчас в работе и не принимает новые фото. "
            "\u0414ождись завершения или запроса новых материалов.",
            show_alert=True,
        )
        return
    await callback.answer()


@router.callback_query(F.data == "flow:styles")
async def flow_styles(callback: CallbackQuery) -> None:
    await show_styles(callback)
    await callback.answer()


@router.callback_query(F.data == "flow:pricing")
async def flow_pricing(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    await _show_pricing(callback, state, data.get("wishes", ""))
    await callback.answer()


@router.callback_query(F.data.startswith("pricing_group:"))
async def pricing_group(callback: CallbackQuery, state: FSMContext) -> None:
    group = callback.data.split(":", maxsplit=1)[1]
    if group == "balance":
        balance = await storage.get_user_balance(callback.from_user.id)
        if balance <= 0:
            await callback.answer(
                "Баланс пока пуст. Выбери пакет или поштучный вариант.", show_alert=True
            )
            return
        await state.update_data(
            pricing_kind="balance",
            pricing_code="balance",
            pricing_label="Списание с баланса",
            pricing_title="Баланс",
            price_rub=0,
            price_stars=0,
            is_free_order=False,
        )
        await _show_count_picker(
            callback,
            state,
            count_source="balance",
            max_count=balance,
            title="Сколько фото запустить с баланса?",
            subtitle=f"На балансе сейчас {balance} фото.",
            max_label="Весь баланс",
        )
        await callback.answer("Баланс")
        return
    group_title = "🔥 Пакеты" if group == "package" else "🧩 Поштучно"
    await callback.message.edit_text(
        await pricing_group_text(group),
        reply_markup=await pricing_group_keyboard(group),
    )
    await callback.answer(group_title)


@router.callback_query(F.data == "flow:payment")
async def flow_payment(callback: CallbackQuery, state: FSMContext) -> None:
    await _show_payment(callback, state)
    await callback.answer()


@router.callback_query(F.data == "flow:custom")
async def flow_custom(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(OrderFlow.waiting_custom_prompt)
    await state.update_data(
        style_code="custom",
        style_title="Свой сценарий",
        style_description="Индивидуальный сценарий под задачу клиента.",
        style_prompt_seed="custom premium portrait based on client brief",
        custom_prompt="",
    )
    await callback.message.edit_text(
        "✍️ <b>Свой сценарий</b>\n"
        "\n"
        "Опиши желаемый результат одним сообщением.\n"
        "\n"
        "Можно указать одежду, фон, настроение, локацию,"
        " формат кадра и любые важные детали.",
        reply_markup=prompt_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "flow:style_help")
async def flow_style_help(callback: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(OrderFlow.waiting_consult_photo)
    await callback.message.edit_text(
        "🤝 <b>Помощь с выбором</b>\n"
        "\n"
        "Отправь 1 своё фото — я подберу стили, которые лучше"
        " всего подойдут твоей внешности.",
        reply_markup=consult_keyboard(),
    )
    await callback.answer()


# ─── Holiday-style sub-scenario picker (russia_day, family_set, …) ─────
# These helpers are generic and resolved at runtime via the holiday registry
# in ``data.holiday_scenarios``. New holiday StyleCards just need to call
# ``register_holiday(...)`` from their own module and the bot picks them up.


def _holiday_picker_keyboard(style_code: str) -> InlineKeyboardMarkup:
    cfg = get_holiday_config(style_code)
    rows: list[list[InlineKeyboardButton]] = []
    if not cfg:
        return InlineKeyboardMarkup(inline_keyboard=rows)
    pair: list[InlineKeyboardButton] = []
    for sc in cfg.scenarios:
        pair.append(
            InlineKeyboardButton(
                text=f"{sc.icon} {sc.name}",
                callback_data=f"hd:{style_code}:{sc.code}",
            )
        )
        if len(pair) == 2:
            rows.append(pair)
            pair = []
    if pair:
        rows.append(pair)
    rows.append(
        [
            InlineKeyboardButton(
                text=cfg.picker.custom_label, callback_data="flow:custom"
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=cfg.picker.back_to_styles_label, callback_data="flow:styles"
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _holiday_variant_keyboard(
    style_code: str, scenario: HolidayScenario
) -> InlineKeyboardMarkup:
    cfg = get_holiday_config(style_code)
    a = scenario.variant_a
    b = scenario.variant_b
    if not (a and b):
        return InlineKeyboardMarkup(inline_keyboard=[])
    back_label = cfg.picker.back_to_picker_label if cfg else "↩️ К сценариям"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"{a.icon} {a.label}",
                    callback_data=f"hdv:{style_code}:{scenario.code}:a",
                )
            ],
            [
                InlineKeyboardButton(
                    text=f"{b.icon} {b.label}",
                    callback_data=f"hdv:{style_code}:{scenario.code}:b",
                )
            ],
            [
                InlineKeyboardButton(
                    text=back_label,
                    callback_data=f"hd:{style_code}:back_to_picker",
                )
            ],
        ]
    )


def _holiday_picker_text(cfg: HolidayConfig) -> str:
    """Build the message text shown above the scenarios keyboard."""
    lines = [
        f"<b>{html.escape(cfg.picker.title)}</b>",
        "",
        html.escape(cfg.picker.intro),
        "",
        cfg.picker.pick_hint,
    ]
    for sc in cfg.scenarios:
        lines.append(
            f"{sc.icon} {html.escape(sc.name)} \u2014 {html.escape(sc.short_desc)}"
        )
    lines.append("")
    lines.append(
        "<i>Нужен другой ракурс — выбирай «✍️ Свой сценарий» и опиши идею своими словами.</i>"
    )
    return "\n".join(lines)


async def _show_holiday_picker(callback: CallbackQuery, style_code: str) -> None:
    cfg = get_holiday_config(style_code)
    if not cfg:
        await callback.answer("Стиль не найден", show_alert=True)
        return
    await callback.message.edit_text(
        _holiday_picker_text(cfg),
        reply_markup=_holiday_picker_keyboard(style_code),
        disable_web_page_preview=True,
    )
    await callback.answer()


async def _finalize_holiday_scenario(
    callback: CallbackQuery,
    state: FSMContext,
    style_code: str,
    scenario: HolidayScenario,
    variant_key: str | None,
) -> None:
    """Apply the chosen holiday scenario (and optional variant) to the order
    draft and move on to the references step."""
    cfg = get_holiday_config(style_code)
    if not cfg:
        await callback.answer("Стиль не найден", show_alert=True)
        return

    data = await state.get_data()
    references = list(data.get("references", []))

    short_desc = scenario.short_desc_for_variant(variant_key)
    prompt_seed = scenario.prompt_for_variant(variant_key)
    variant = scenario.variant(variant_key)
    variant_label = f" · {variant.icon} {variant.label}" if variant else ""

    style_title = f"{cfg.picker.title} · {scenario.name}{variant_label}"

    # Generation-kind: wishes stay optional; the scenario itself is the prompt.
    await state.update_data(
        style_code=style_code,
        style_title=style_title,
        style_description=short_desc,
        style_prompt_seed=prompt_seed,
        style_kind="generation",
        custom_prompt="",
        holiday_scenario_code=scenario.code,
        holiday_variant=variant_key or "",
    )
    await state.set_state(OrderFlow.waiting_references)

    consult_id = data.get("consult_id")
    if consult_id:
        await mark_consultation_closed(consult_id, style_code)

    saved_note = (
        f"📎 Уже сохранено {len(references)} фото. "
        "Можно дослать ещё или сразу нажать «Продолжить».\n\n"
        if references
        else "📸 Теперь отправь 1–3 своих фото.\n\n"
    )
    card = (
        f"{scenario.icon} <b>{html.escape(cfg.picker.title)} · "
        f"{html.escape(scenario.name)}{html.escape(variant_label)}</b>\n"
        f"{html.escape(short_desc)}\n\n"
        f"{saved_note}"
        f"{cfg.picker.photo_rules}"
    )
    await callback.message.edit_text(card, reply_markup=refs_keyboard())


@router.callback_query(F.data.startswith("style:"))
async def select_style(callback: CallbackQuery, state: FSMContext) -> None:
    style_code = callback.data.split(":", maxsplit=1)[1]
    style = await get_style_by_code(style_code)
    if not style:
        await callback.answer("Стиль не найден", show_alert=True)
        return

    if style.code in COMING_SOON_STYLES:
        await callback.answer(
            "🚧 Этот раздел скоро появится — мы уже работаем над ним!",
            show_alert=True,
        )
        return

    # Holiday styles: show the sub-scenario picker instead of going straight
    # to references. The scenario's prompt becomes the order's style_prompt_seed.
    if is_holiday_style(style.code):
        await _show_holiday_picker(callback, style.code)
        return

    data = await state.get_data()
    references = list(data.get("references", []))
    await state.update_data(
        style_code=style.code,
        style_title=style.title,
        style_description=style.detail_description,
        style_prompt_seed=style.prompt_seed,
        style_kind=getattr(style, "kind", "generation"),
        custom_prompt="",
    )
    await state.set_state(OrderFlow.waiting_references)

    consult_id = data.get("consult_id")
    if consult_id:
        await mark_consultation_closed(consult_id, style.code)

    await callback.message.edit_text(
        style_card_text(style, len(references)), reply_markup=refs_keyboard()
    )
    await callback.answer()


@router.callback_query(F.data.startswith("hd:"))
async def select_holiday_scenario(callback: CallbackQuery, state: FSMContext) -> None:
    """Holiday sub-scenario picked (or 'back to picker' from variant step)."""
    parts = callback.data.split(":")
    if len(parts) != 3:
        await callback.answer("Неверный выбор", show_alert=True)
        return
    _, style_code, scenario_code = parts

    if scenario_code == "back_to_picker":
        await _show_holiday_picker(callback, style_code)
        return

    scenario = get_holiday_scenario(style_code, scenario_code)
    if not scenario:
        await callback.answer("Сценарий не найден", show_alert=True)
        return

    if scenario.supports_variant_choice:
        a = scenario.variant_a
        b = scenario.variant_b
        card = (
            f"{scenario.icon} <b>{html.escape(scenario.name)}</b>\n"
            f"{html.escape(scenario.short_desc)}\n\n"
            "<b>Выбери вариант:</b>\n"
            f"{a.icon} <b>{html.escape(a.label)}</b> \u2014 {html.escape(a.short_desc)}\n"
            f"{b.icon} <b>{html.escape(b.label)}</b> \u2014 {html.escape(b.short_desc)}"
        )
        await callback.message.edit_text(
            card,
            reply_markup=_holiday_variant_keyboard(style_code, scenario),
            disable_web_page_preview=True,
        )
        await callback.answer()
        return

    await _finalize_holiday_scenario(
        callback, state, style_code, scenario, variant_key=None
    )
    await callback.answer(f"Сценарий: {scenario.name}")


@router.callback_query(F.data.startswith("hdv:"))
async def select_holiday_variant(callback: CallbackQuery, state: FSMContext) -> None:
    """User picked the A/B variant for a scenario that supports a variant choice."""
    parts = callback.data.split(":")
    if len(parts) != 4:
        await callback.answer("Неверный выбор", show_alert=True)
        return
    _, style_code, scenario_code, variant_key = parts
    if variant_key not in {"a", "b"}:
        await callback.answer("Неверный вариант", show_alert=True)
        return
    scenario = get_holiday_scenario(style_code, scenario_code)
    if not scenario or not scenario.supports_variant_choice:
        await callback.answer("Сценарий не найден", show_alert=True)
        return
    await _finalize_holiday_scenario(
        callback, state, style_code, scenario, variant_key=variant_key
    )
    variant = scenario.variant(variant_key)
    if variant:
        await callback.answer(f"{scenario.name} · {variant.label}")
    else:
        await callback.answer(f"Сценарий: {scenario.name}")


@router.callback_query(F.data == "flow:cancel")
async def flow_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await show_main_menu(callback, text="🗑 Черновик удалён.\n\n" + await welcome_text())
    await callback.answer("Заказ отменён")


@router.message(OrderFlow.waiting_custom_prompt, F.text)
async def custom_prompt_received(message: Message, state: FSMContext) -> None:
    prompt = message.text.strip()
    if len(prompt) < 6:
        await message.answer(
            "Опиши идею чуть подробнее — так результат будет сильнее 💡"
        )
        return

    await state.update_data(custom_prompt=prompt)
    await state.set_state(OrderFlow.waiting_references)
    await message.answer(
        "📸 <b>Теперь отправь 1–3 фото</b> или ссылку на материалы.\n\n"
        "Когда будет хотя бы одно фото, нажимай «Продолжить».",
        reply_markup=refs_keyboard(),
    )


@router.message(OrderFlow.waiting_consult_photo)
async def consult_photo_received(message: Message, state: FSMContext) -> None:
    item = _extract_reference(message)
    if not item:
        await message.answer(
            "📷 Нужно 1 фото или ссылку, чтобы подобрать стили.",
            reply_markup=consult_keyboard(),
        )
        return

    await state.update_data(references=[item])
    consultation = await storage.create_consultation(
        {
            "user_id": message.from_user.id,
            "first_name": message.from_user.first_name or "Клиент",
            "username": message.from_user.username or "",
            "reference": item,
            "status": "awaiting_assistant",
            "source": None,
            "suggested_style_codes": [],
        }
    )
    consultation = await post_style_consult_to_crm(message.bot, consultation)
    await state.update_data(consult_id=consultation["consult_id"])
    await state.set_state(None)
    await message.answer(
        "✅ Фото получил! Подбираю направления, которые подойдут лучше всего…"
    )
    await start_style_consult_routing(message.bot, consultation["consult_id"])


@router.message(OrderFlow.waiting_references)
async def collect_references(message: Message, state: FSMContext) -> None:
    item = _extract_reference(message)
    if not item:
        await message.answer(
            "📷 Нужны фото, изображение как файл или ссылка.\n"
            "Когда материалы готовы — нажми «Продолжить».",
            reply_markup=refs_keyboard(),
        )
        return

    data = await state.get_data()
    references = list(data.get("references", []))

    if item["type"] == "link":
        if any(
            existing.get("url") == item["url"]
            for existing in references
            if existing.get("type") == "link"
        ):
            await message.answer("Эта ссылка уже добавлена ✓")
            return
    elif any(
        existing.get("file_unique_id") == item.get("file_unique_id")
        for existing in references
    ):
        await message.answer("Это фото уже добавлено ✓")
        return

    if len(references) >= 3:
        await message.answer(
            "📎 Уже 3 материала. Нажми «Продолжить» или очисти список."
        )
        return

    references.append(item)
    await state.update_data(references=references)

    if len(references) >= 3:
        await state.set_state(OrderFlow.waiting_wishes)
        style_code = data.get("style_code", "")
        style_kind = data.get("style_kind", "generation")
        text, required = _wishes_prompt(style_code, style_kind)
        await message.answer(
            "✅ Материалы собраны!\n\n" + text,
            reply_markup=wishes_keyboard(required=required),
        )
        return

    await message.answer(
        f"📎 Принято: <b>{len(references)} из 3</b>\n"
        "Можно прислать ещё фото или нажать «Продолжить».",
        reply_markup=refs_keyboard(),
    )


@router.callback_query(F.data == "flow:refs_reset")
async def refs_reset(callback: CallbackQuery, state: FSMContext) -> None:
    await state.update_data(references=[])
    await callback.answer("🧹 Фото очищены")


@router.callback_query(F.data == "flow:refs_continue")
async def refs_continue(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    if not data.get("references"):
        await callback.answer("Сначала добавь хотя бы одно фото", show_alert=True)
        return

    await state.set_state(OrderFlow.waiting_wishes)
    style_code = data.get("style_code", "")
    style_kind = data.get("style_kind", "generation")
    text, required = _wishes_prompt(style_code, style_kind)
    await callback.message.answer(
        text,
        reply_markup=wishes_keyboard(required=required),
    )
    await callback.answer()


@router.callback_query(F.data == "flow:wishes_skip")
async def wishes_skip(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    # Guard: service styles (Retouch & Clean) need the text to do anything useful
    if data.get("style_kind") == "service":
        await callback.answer(
            "Для сервиса ретуши важно написать, что именно убрать — пропускать нельзя.",
            show_alert=True,
        )
        return
    await _show_pricing(callback, state, wishes="")
    await callback.answer()


@router.message(OrderFlow.waiting_wishes, F.text)
async def wishes_received(message: Message, state: FSMContext) -> None:
    wishes = message.text.strip()
    await _show_pricing(message, state, wishes=wishes)


@router.callback_query(F.data.startswith("pricing:"))
async def pricing_selected(callback: CallbackQuery, state: FSMContext) -> None:
    pricing_code = callback.data.split(":", maxsplit=1)[1]
    if pricing_code == FREE_TEST_CODE:
        await state.update_data(
            pricing_kind="free",
            pricing_code=FREE_TEST_CODE,
            pricing_label="Бесплатный тест",
            pricing_title="Бесплатный тест",
            deliverables_count=1,
            price_rub=0,
            price_stars=0,
            is_free_order=True,
            balance_used=0,
            package_generation_count=None,
            balance_after_order=await storage.get_user_balance(callback.from_user.id),
        )
        await _show_payment(callback, state)
        await callback.answer("🎁 Бесплатный тест")
        return

    pricing = PRICING_BY_CODE.get(pricing_code)
    if not pricing:
        await callback.answer("Опция не найдена", show_alert=True)
        return

    prices = await storage.get_pricing_prices()
    price_rub = prices.get(pricing.code, pricing.default_price_rub)
    await state.update_data(
        pricing_kind=pricing.kind,
        pricing_code=pricing.code,
        pricing_label=pricing.label,
        pricing_title=pricing.title,
        price_rub=price_rub,
        price_stars=_default_stars_price(price_rub),
        is_free_order=False,
    )
    if pricing.kind == "package":
        await state.update_data(package_generation_count=pricing.deliverables_count)
        await _show_count_picker(
            callback,
            state,
            count_source="package",
            max_count=pricing.deliverables_count,
            title=f"Сколько фото запустить из пакета «{pricing.title}»?",
            subtitle="Остаток сохранится на балансе.",
            max_label="Весь пакет",
        )
    else:
        await state.update_data(
            deliverables_count=pricing.deliverables_count,
            balance_used=0,
            package_generation_count=None,
            balance_after_order=await storage.get_user_balance(callback.from_user.id),
        )
        await _show_payment(callback, state)
    await callback.answer(f"Выбрано: {pricing.label}")


@router.callback_query(F.data.startswith("count:set:"))
async def count_selected(callback: CallbackQuery, state: FSMContext) -> None:
    raw_value = callback.data.split(":")[-1]
    try:
        count = int(raw_value)
    except ValueError:
        await callback.answer("Не удалось прочитать количество.", show_alert=True)
        return
    await _apply_generation_count(callback, state, count)
    await callback.answer(f"Запускаю {count} ✨")


@router.callback_query(F.data == "count:manual")
async def count_manual_hint(callback: CallbackQuery) -> None:
    await callback.answer("Отправь число обычным сообщением.", show_alert=True)


@router.message(OrderFlow.waiting_generation_count, F.text)
async def generation_count_received(message: Message, state: FSMContext) -> None:
    try:
        count = int(message.text.strip())
    except ValueError:
        await message.answer("Пришли только число, например: 3")
        return
    await _apply_generation_count(message, state, count)


@router.callback_query(F.data == "pay:card")
async def pay_card(callback: CallbackQuery, state: FSMContext) -> None:
    data = await state.get_data()
    card_number = settings.card_payment_number or "0000 0000 0000 0000"
    recipient = settings.card_payment_recipient or "получатель не указан"
    # Timestamp the moment the card is shown so we can compute the
    # "я оплатил" delay — useful fraud heuristic in the CRM card.
    await state.update_data(card_payment_shown_at=time.time())
    await callback.message.edit_text(
        "💳 <b>Оплата на карту</b>\n"
        "\n"
        f"▸ Сумма: <b>{data.get('price_rub', 0)} ₽</b>\n"
        f"▸ Карта: <code>{html.escape(card_number)}</code>\n"
        f"▸ Получатель: <b>{html.escape(recipient)}</b>\n"
        "\n"
        "После перевода нажми кнопку ниже 👇",
        reply_markup=card_payment_keyboard(),
    )
    await callback.answer()


@router.callback_query(F.data == "pay:stars")
async def pay_stars(callback: CallbackQuery, state: FSMContext) -> None:
    await _send_invoice_for_current_state(callback, state, "stars")


@router.callback_query(F.data == "flow:submit:free")
async def submit_free(callback: CallbackQuery, state: FSMContext) -> None:
    await _create_order_from_state(callback, state, payment_method="free")


@router.callback_query(F.data == "flow:submit:balance")
async def submit_balance(callback: CallbackQuery, state: FSMContext) -> None:
    await _create_order_from_state(callback, state, payment_method="balance")


def receipt_request_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="⏭ Без чека (на доверии)",
                    callback_data="flow:submit:card_trust",
                )
            ],
            [InlineKeyboardButton(text="↩️ Назад к оплате", callback_data="pay:card")],
            [InlineKeyboardButton(text="✖️ Отменить", callback_data="flow:cancel")],
        ]
    )


@router.callback_query(F.data == "flow:submit:card")
async def submit_card(callback: CallbackQuery, state: FSMContext) -> None:
    """User pressed "Я оплатил(а)" on the manual-card payment screen.

    Behaviour depends on the runtime state ``payment_verify_enabled``:
      * ON  → bot asks for a receipt screenshot (photo/document/text); the order
        is created only after the user uploads OR taps "Без чека (на доверии)".
      * OFF → trust-mode legacy flow: the order is created immediately as paid.
    """
    runtime_state = await storage.get_state()
    if runtime_state.get("payment_verify_enabled", True):
        await state.set_state(OrderFlow.waiting_payment_receipt)
        await callback.message.edit_text(
            "📸 <b>Покажи скрин чека — и запускаемся</b>\n\n"
            "Просто отправь сюда фото перевода (Сбер/Т-Банк/любой банк). "
            "Живой ассистент сверит практически мгновенно — и кадры сразу улетят в работу 🚀\n\n"
            "<i>Не охота возиться со скрином? Нажми «Без чека» — запустим на доверии, "
            "оплату всё равно проверяем вручную — просто на пару минут дольше.</i>",
            reply_markup=receipt_request_keyboard(),
        )
        await callback.answer()
        return
    await _create_order_from_state(callback, state, payment_method="manual_card")


@router.callback_query(F.data == "flow:submit:card_trust")
async def submit_card_trust(callback: CallbackQuery, state: FSMContext) -> None:
    """Trust-mode skip — user opted to send no receipt; current behaviour as before."""
    await _create_order_from_state(callback, state, payment_method="manual_card")


@router.callback_query(F.data == "flow:submit:payments_off")
async def submit_payments_off(callback: CallbackQuery, state: FSMContext) -> None:
    await _create_order_from_state(callback, state, payment_method="payments_off")


@router.pre_checkout_query()
async def pre_checkout_handler(query: PreCheckoutQuery) -> None:
    draft = await storage.get_payment_draft(query.invoice_payload)
    if not draft:
        await query.answer(
            ok=False, error_message="Платёж не найден. Попробуй открыть счёт заново."
        )
        return
    await query.answer(ok=True)


@router.message(F.successful_payment)
async def successful_payment_handler(message: Message, state: FSMContext) -> None:
    payment = message.successful_payment
    if not payment:
        return

    draft = await storage.pop_payment_draft(payment.invoice_payload)
    if not draft:
        await message.answer(
            "Платёж получен, но черновик заказа не найден. Напиши /start — помогу вручную."
        )
        return

    try:
        order = await _create_order_from_data(
            message.bot,
            user_id=draft["user_id"],
            first_name=draft.get("first_name") or "Клиент",
            username=draft.get("username") or "",
            data=draft["order_data"],
            payment_method=draft["payment_method"],
            payment_status="paid",
            payment_charge_id=payment.telegram_payment_charge_id,
            payment_provider_charge_id=payment.provider_payment_charge_id,
        )
    except RuntimeError:
        await message.answer(
            "Платёж прошёл, но баланса не хватило. Напиши /start — восстановлю заказ вручную."
        )
        return

    await state.clear()
    await message.answer(_order_created_text(order), reply_markup=main_menu_keyboard())


@router.callback_query(F.data.startswith("feedback:"))
async def feedback_callback(callback: CallbackQuery, state: FSMContext) -> None:
    _, order_id, feedback = callback.data.split(":", maxsplit=2)
    order = await storage.record_feedback(order_id, feedback)
    if not order:
        await callback.answer("Заказ не найден", show_alert=True)
        return

    await safe_edit_order_card(callback.bot, order)

    if feedback == "dislike":
        # Open a one-shot text dialog so the user can describe what went wrong
        # right now — the assistant gets the issue as a CRM thread-reply and
        # can react before the user posts a public bad review.
        await state.set_state(OrderFlow.waiting_dislike_reason)
        await state.update_data(dislike_order_id=order_id)
        await callback.message.edit_text(
            "Жаль, что не зашло 🥺\n\n"
            "Расскажи парой слов, что именно не получилось — "
            "<b>перешлю ассистенту прямо сейчас</b>, постараемся починить кадр без лишней волокиты.\n\n"
            "<i>Можно текстом, голосовым или скрином с разметкой.</i>"
        )
        await callback.bot.send_message(
            settings.crm_chat_id,
            f"👎 Реакция по {order_id}: <i>не зашло</i> — клиент сейчас расскажет, что именно. Жди уточнение в этом треде ⤵️",
            reply_to_message_id=order.get("crm_message_id"),
        )
        await callback.answer()
        return

    await callback.message.edit_text("Спасибо за отзыв! ❤️ Очень рад, что зашло")
    await callback.bot.send_message(
        settings.crm_chat_id,
        f"👍 Реакция по {order_id}: понравилось",
        reply_to_message_id=order.get("crm_message_id"),
    )
    retention = await storage.get_retention_settings()
    if retention.get("wheel_enabled"):
        await callback.bot.send_message(
            order["user_id"],
            "🎡 Хочешь бонус для следующего заказа? Крутани колесо фортуны!",
            reply_markup=wheel_keyboard(order_id),
        )
    await callback.answer("Спасибо!")


@router.message(OrderFlow.waiting_dislike_reason)
async def collect_dislike_reason(message: Message, state: FSMContext) -> None:
    """Capture the user's clarifying message after a 'не зашло' tap."""
    if message.chat.id == settings.crm_chat_id:
        return
    data = await state.get_data()
    order_id = data.get("dislike_order_id")
    if not order_id:
        await state.clear()
        return
    order = await storage.get_order(order_id)
    crm_reply_to = (order or {}).get("crm_message_id")

    forwarded = False
    try:
        if message.text:
            await message.bot.send_message(
                settings.crm_chat_id,
                f"💬 <b>Уточнение от клиента по {order_id}:</b>\n<pre>{html.escape(message.text)}</pre>",
                reply_to_message_id=crm_reply_to,
            )
            forwarded = True
        else:
            # photo / voice / document / video — copy the original so the
            # assistant sees the exact medium the user picked.
            await message.bot.copy_message(
                chat_id=settings.crm_chat_id,
                from_chat_id=message.chat.id,
                message_id=message.message_id,
                reply_to_message_id=crm_reply_to,
            )
            await message.bot.send_message(
                settings.crm_chat_id,
                f"💬 ↑ Уточнение от клиента по {order_id}",
                reply_to_message_id=crm_reply_to,
            )
            forwarded = True
    except TelegramBadRequest as exc:
        logger.warning("Failed to forward dislike reason for %s: %s", order_id, exc)

    await state.clear()
    if forwarded:
        await message.answer(
            "Спасибо, передал ассистенту 🙏\n"
            "Свяжемся в этом чате как только разберёмся — обычно занимает пару минут."
        )
    else:
        await message.answer("Принял! Если что — пиши прямо сюда, мы на связи.")


@router.callback_query(F.data.startswith("wheel:spin:"))
async def wheel_spin_callback(callback: CallbackQuery) -> None:
    order_id = callback.data.split(":")[-1]
    order = await storage.get_order(order_id)
    if not order:
        await callback.answer("Заказ не найден", show_alert=True)
        return
    if order.get("wheel_used"):
        await callback.answer(
            "Колесо по этому заказу уже использовано.", show_alert=True
        )
        return

    retention = await storage.get_retention_settings()
    if not retention.get("wheel_enabled"):
        await callback.answer("Колесо пока выключено.", show_alert=True)
        return

    prizes = retention.get("wheel_prizes") or []
    if not prizes:
        await callback.answer("Призы пока не настроены.", show_alert=True)
        return

    profile = retention.get("wheel_profile", "balanced")
    weights = [
        _wheel_weight(profile, item.get("code", ""), int(item.get("weight", 1) or 1))
        for item in prizes
    ]
    prize = random.choices(prizes, weights=weights, k=1)[0]
    prize_code = prize.get("code", "bonus")
    prize_label = prize.get("label", "Бонус")
    reward_text = prize_label

    if prize_code == "bonus_1":
        balance_after = await storage.adjust_user_balance(
            order["user_id"],
            1,
            first_name=order.get("first_name"),
            username=order.get("username"),
        )
        reward_text = f"{prize_label} 🎉 На балансе теперь {balance_after} фото."
    elif prize_code == "bonus_2":
        balance_after = await storage.adjust_user_balance(
            order["user_id"],
            2,
            first_name=order.get("first_name"),
            username=order.get("username"),
        )
        reward_text = f"{prize_label} 🎉 На балансе теперь {balance_after} фото."
    elif prize_code == "jackpot":
        balance_after = await storage.adjust_user_balance(
            order["user_id"],
            3,
            first_name=order.get("first_name"),
            username=order.get("username"),
        )
        reward_text = f"{prize_label} 🎉🎉🎉 На балансе теперь {balance_after} фото!"

    order = (
        await storage.update_order(
            order_id,
            wheel_used=True,
            wheel_reward_code=prize_code,
            wheel_reward_label=prize_label,
        )
        or order
    )
    await callback.message.edit_text(
        f"🎡 Твой бонус: <b>{html.escape(reward_text)}</b>"
    )
    await callback.bot.send_message(
        settings.crm_chat_id,
        f"🎡 Колесо по {order_id}: {prize_label}",
        reply_to_message_id=order.get("crm_message_id"),
    )
    await callback.answer("Бонус выдан! 🎉")


@router.message(OrderFlow.waiting_payment_receipt, F.photo | F.document)
async def collect_payment_receipt(message: Message, state: FSMContext) -> None:
    """User sent a payment receipt — create the order with status
    ``paid_pending_verify`` and forward the screenshot to CRM as a reply
    to the order card so admin can press ✅ Подтвердить / ❌ Отклонить.
    """
    if message.chat.id == settings.crm_chat_id:
        return

    photo_file_id = None
    if message.photo:
        photo_file_id = message.photo[-1].file_id
    elif message.document and (message.document.mime_type or "").startswith("image/"):
        photo_file_id = message.document.file_id
    if not photo_file_id:
        await message.answer(
            "Это не похоже на скрин чека — пришли фото перевода (или нажми «Без чека» в предыдущем сообщении)."
        )
        return

    await state.update_data(payment_receipt_photo_id=photo_file_id)
    data = await state.get_data()
    if not data.get("references") or not data.get("pricing_code"):
        await message.answer(
            "Что-то пошло не так с заказом — нажми /start и оформи заново."
        )
        await state.clear()
        return

    try:
        order = await _create_order_from_data(
            message.bot,
            user_id=message.from_user.id,
            first_name=message.from_user.first_name or "Клиент",
            username=message.from_user.username or "",
            data=data,
            payment_method="manual_card",
            payment_status="paid_pending_verify",
        )
    except RuntimeError:
        await message.answer(
            "На балансе не хватает фото. Проверь /balance.", show_alert=False
        )
        return

    crm_card_id = order.get("crm_message_id")
    if crm_card_id:
        try:
            await message.bot.send_photo(
                settings.crm_chat_id,
                photo=photo_file_id,
                caption=(
                    f"💸 <b>Скрин чека · {html.escape(order['order_id'])}</b>\n"
                    f"Сумма: <b>{order.get('price_rub', 0)} ₽</b> · "
                    f"<i>проверь поступление и нажми ✅/❌ на карточке заказа.</i>"
                ),
                reply_to_message_id=crm_card_id,
            )
        except TelegramBadRequest:
            pass

    await state.clear()
    await message.answer(
        "📸 Чек получен. Отправил ассистенту на проверку — как только подтвердит, "
        "запущу твой заказ в работу.\n\n" + _order_created_text(order),
        reply_markup=main_menu_keyboard(),
    )


@router.message(OrderFlow.waiting_payment_receipt)
async def receipt_wrong_content(message: Message, state: FSMContext) -> None:
    """Catch text/non-image messages while waiting for receipt — gentle nudge."""
    if message.chat.id == settings.crm_chat_id:
        return
    await message.answer(
        "Жду именно фото перевода 📸\n"
        "Если хочешь без скрина — нажми «Без чека (на доверии)» в предыдущем сообщении."
    )


@router.message(Command("ready"))
async def ready_command(message: Message, state: FSMContext) -> None:
    if message.chat.id == settings.crm_chat_id:
        return
    if await state.get_state():
        return
    order = await _replacement_order_for_user(message.from_user.id)
    if not order:
        await message.answer("Сейчас нет заказа, который ждёт новые фото.")
        return
    updated = await _finalize_reference_replacement(message, order)
    if not updated:
        await message.answer("Сначала пришли хотя бы одно новое фото 📷")
        return
    await message.answer(
        f"✅ Материалы обновлены по заказу <b>{updated['order_id']}</b>. Продолжаю работу!"
    )


@router.message(
    F.chat.type == ChatType.PRIVATE,
    F.photo | F.document | F.text.regexp(URL_RE.pattern),
)
async def replacement_reference_message(message: Message, state: FSMContext) -> None:
    if message.chat.id == settings.crm_chat_id:
        return
    if await state.get_state():
        return

    order = await _replacement_order_for_user(message.from_user.id)
    if not order:
        return

    item = _extract_reference(message)
    if not item:
        await message.answer(
            "📷 Жду 1–3 новых фото без фильтров.\nКогда закончишь — отправь /ready."
        )
        return

    pending = list(order.get("pending_reference_replacement") or [])
    if item["type"] == "link":
        if any(
            existing.get("url") == item["url"]
            for existing in pending
            if existing.get("type") == "link"
        ):
            await message.answer(
                "Эта ссылка уже есть. Пришли другую или отправь /ready."
            )
            return
    elif any(
        existing.get("file_unique_id") == item.get("file_unique_id")
        for existing in pending
    ):
        await message.answer(
            "Это фото уже добавлено. Пришли другое или отправь /ready."
        )
        return

    if len(pending) >= 3:
        await message.answer("📎 Уже 3 фото. Отправь /ready, когда набор готов.")
        return

    pending.append(item)
    updated = await storage.update_order(
        order["order_id"], pending_reference_replacement=pending
    )
    if not updated:
        await message.answer("Не удалось обновить материалы, попробуй ещё раз.")
        return

    if len(pending) >= 3:
        finalized = await _finalize_reference_replacement(message, updated)
        if finalized:
            await message.answer(
                f"✅ Новые фото приняты — заказ <b>{finalized['order_id']}</b> вернулся в работу!"
            )
        return

    await message.answer(
        f"📎 Принято <b>{len(pending)} из 3</b> новых фото.\n"
        "Можно прислать ещё или отправить /ready."
    )


@router.message(F.chat.type == ChatType.PRIVATE)
async def fallback_private_message(message: Message, state: FSMContext) -> None:
    if message.chat.id == settings.crm_chat_id:
        return

    current_state = await state.get_state()
    if current_state:
        return

    # If the message looks like a free-form question (not a greeting / short
    # command word), nudge the client toward /help with clickable shortcuts
    # so they aren't staring at a silent welcome screen.
    text = (message.text or "").strip()
    looks_like_question = len(text) > 10 or "?" in text
    if looks_like_question:
        await message.answer(
            "👋 Похоже, у тебя вопрос — ассистент ответит в личке, но большинство "
            "вещей можно сделать прямо кнопками ниже. "
            "Если запутался — команда /help всегда подскажет.",
            reply_markup=help_quick_keyboard(),
        )
        return

    await show_main_menu(
        message,
        text=(
            "👋 Чтобы начать — используй меню ниже.\n"
            "Если нужна шпаргалка по командам — отправь /help.\n\n"
            + await welcome_text()
        ),
    )
