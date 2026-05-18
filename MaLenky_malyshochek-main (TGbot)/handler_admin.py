from __future__ import annotations

import html
import re
import time
from typing import Any

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import settings
from data.styles import STYLE_BY_CODE
from data.tariffs import PACKAGE_CARDS, PIECE_CARDS, PRICING_BY_CODE
import Utils.order_service as order_service
from Utils.constants import (
    CRM_PREVIEW_CHAR_LIMIT,
    SECONDS_PER_HOUR,
    SECONDS_PER_MINUTE,
)
from Utils.order_service import (
    cancel_route,
    claim_order,
    claim_order_for_delivery,
    clear_consult_styles,
    delete_order_and_notify,
    finish_manual_order,
    forward_manual_result,
    request_new_references,
    return_order_to_queue,
    safe_edit_order_card,
    send_order_thread_note,
    send_style_suggestions,
    send_to_ai,
    spawn_bg_task,
    start_routing,
    status_label,
    sweep_orders,
    toggle_consult_style,
)
from Utils.storage import results_remaining, results_sent_total, storage
from data.refinements import PRESET_BY_CODE, REFINEMENT_PRESETS
from web_orders import (
    _safe_edit_card_markup,
    _web_order_keyboard,
    ai_web_order,
    close_web_order,
    handle_crm_reply_for_web_order,
    refinement_picker_keyboard,
    reroll_web_order,
    take_web_order,
)


router = Router(name="admin")
URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)


def crm_panel_keyboard(state: dict[str, object]) -> InlineKeyboardMarkup:
    assistant_label = "🟢 Ассистент в сети" if state.get("assistant_online") else "⚫ Ассистент вне смены"
    bot_label = "✅ Прием заказов открыт" if state.get("bot_enabled") else "⏸ Прием заказов на паузе"
    free_label = "🎁 Бесплатный тест ON" if state.get("free_generation_enabled") else "🎁 Бесплатный тест OFF"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=assistant_label, callback_data="crm:toggle_shift")],
            [InlineKeyboardButton(text=bot_label, callback_data="crm:toggle_bot")],
            [InlineKeyboardButton(text=free_label, callback_data="crm:toggle_free")],
            # Грouped sub-menus instead of a wall of toggles.
            [
                InlineKeyboardButton(text="💳 Платежи →", callback_data="crm:open_payments"),
                InlineKeyboardButton(text="🤖 Генерация →", callback_data="crm:open_generation"),
            ],
            [
                InlineKeyboardButton(text="🗂 История", callback_data="crm:history"),
                InlineKeyboardButton(text="🎯 Retention", callback_data="crm:retention"),
            ],
            [
                InlineKeyboardButton(text="🧹 Проверить таймауты", callback_data="crm:cleanup"),
                InlineKeyboardButton(text="🔄 Обновить", callback_data="crm:refresh"),
            ],
        ]
    )


def _gen_disabled_models(state: dict[str, object]) -> set[str]:
    """Return the set of concrete model ids that are currently OFF."""
    disabled: set[str] = set()
    if not state.get("nano2_enabled", True):
        disabled.add("gemini-3.1-flash-image-preview")
    if not state.get("nano_pro_enabled", True):
        disabled.add("gemini-3-pro-image-preview")
    if not state.get("nano_classic_enabled", True):
        disabled.add("gemini-2.5-flash-image")
    return disabled


def payments_panel_keyboard(state: dict[str, object]) -> InlineKeyboardMarkup:
    payments_label = "💳 Платежи включены" if state.get("payments_enabled") else "🧪 Платежи в тесте"
    card_label = "💳 Карта ON" if state.get("card_payment_enabled") else "💳 Карта OFF"
    stars_label = "⭐ Stars ON" if state.get("stars_enabled") else "⭐ Stars OFF"
    verify_label = (
        "🔍 Верификация чека ON" if state.get("payment_verify_enabled", True)
        else "🔍 Верификация чека OFF"
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=payments_label, callback_data="crm:toggle_payments")],
            [InlineKeyboardButton(text=card_label,  callback_data="crm:toggle_card")],
            [InlineKeyboardButton(text=stars_label, callback_data="crm:toggle_stars")],
            [InlineKeyboardButton(text=verify_label, callback_data="crm:toggle_verify")],
            [InlineKeyboardButton(text="↩️ Назад в CRM", callback_data="crm:refresh")],
        ]
    )


def generation_panel_keyboard(state: dict[str, object]) -> InlineKeyboardMarkup:
    gen_enabled = state.get("gemini_generation_enabled", True)
    free_test_disabled = bool(state.get("gemini_free_test_disabled"))
    gen_label = "🚫 Вся генерация ON" if gen_enabled else "🚫 Вся генерация OFF"
    free_only_label = (
        "🎁 Gemini для тестов OFF" if free_test_disabled else "🎁 Gemini для тестов ON"
    )
    nano2_label = "🍌 Nano Banana 2 ON" if state.get("nano2_enabled", True) else "🍌 Nano Banana 2 OFF"
    nano_pro_label = "👑 Nano Banana Pro ON" if state.get("nano_pro_enabled", True) else "👑 Nano Banana Pro OFF"
    nano_classic_label = (
        "🎨 Nano Banana classic ON" if state.get("nano_classic_enabled", True) else "🎨 Nano Banana classic OFF"
    )
    # Preferred alias chip — shows which model Auto will pick first.
    pref = state.get("gemini_preferred_alias") or "auto"
    pref_label_map = {"nano2": "⚡ Flash", "pro": "👑 Pro", "classic": "🎨 Classic", "auto": "🔀 Авто"}
    pref_label = f"Приоритет: {pref_label_map.get(pref, 'Авто')}"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=gen_label, callback_data="crm:toggle_gen_all")],
            [InlineKeyboardButton(text=free_only_label, callback_data="crm:toggle_gen_free_test")],
            [InlineKeyboardButton(text=nano2_label,       callback_data="crm:toggle_nano2")],
            [InlineKeyboardButton(text=nano_pro_label,    callback_data="crm:toggle_nano_pro")],
            [InlineKeyboardButton(text=nano_classic_label, callback_data="crm:toggle_nano_classic")],
            [InlineKeyboardButton(text=pref_label,        callback_data="crm:cycle_preferred")],
            [InlineKeyboardButton(text="↩️ Назад в CRM", callback_data="crm:refresh")],
        ]
    )


async def payments_panel_text() -> str:
    state = await storage.get_state()
    verify_on = state.get("payment_verify_enabled", True)
    verify_line = (
        "клиент шлёт скрин чека, ты подтверждаешь в карточке"
        if verify_on else "довериться клиенту (без скрина и без подтверждения)"
    )
    return (
        "<b>💳 Управление платежами</b>\n\n"
        f"Режим платежей: <b>{'включен' if state.get('payments_enabled') else 'тестовый (без оплаты)'}</b>\n"
        f"Карта: <b>{'видна клиенту' if state.get('card_payment_enabled') else 'скрыта'}</b>\n"
        f"Telegram Stars: <b>{'видны клиенту' if state.get('stars_enabled') else 'скрыты'}</b>\n"
        f"Верификация чека: <b>{verify_line}</b>\n\n"
        "<i>YooKassa полностью убрана из бота — остались только карта и Stars.</i>"
    )


async def generation_panel_text() -> str:
    state = await storage.get_state()
    disabled = _gen_disabled_models(state)
    pref = state.get("gemini_preferred_alias") or "auto"
    pref_human = {
        "nano2": "Nano Banana 2 (Flash)",
        "pro": "Nano Banana Pro",
        "classic": "Nano Banana classic",
        "auto": "Авто (ротация по списку)",
    }.get(pref, "Авто")
    on_models: list[str] = []
    if state.get("nano2_enabled", True):
        on_models.append("Nano Banana 2")
    if state.get("nano_pro_enabled", True):
        on_models.append("Nano Banana Pro")
    if state.get("nano_classic_enabled", True):
        on_models.append("Nano Banana classic")
    on_line = ", ".join(on_models) if on_models else "— все модели выключены"
    return (
        "<b>🤖 Управление генерацией</b>\n\n"
        f"Вся AI-генерация: <b>{'включена' if state.get('gemini_generation_enabled', True) else 'выключена'}</b>\n"
        f"Gemini для бесплатных тестов: <b>{'выключен' if state.get('gemini_free_test_disabled') else 'включен'}</b>\n"
        f"Активные модели: <b>{html.escape(on_line)}</b>\n"
        f"Заблокировано моделей: <b>{len(disabled)}</b>\n"
        f"Приоритетная модель: <b>{html.escape(pref_human)}</b>\n\n"
        "<i>Когда жмёшь «🤖 В AI сейчас» на карточке — предложу выбрать модель, "
        "если активно больше одной. Если модель только одна, запущу её напрямую.</i>"
    )


def _format_last_sweep_chip() -> str:
    """Compact freshness chip for the CRM panel header.

    Reads the module-level ``LAST_SWEEP_STATS`` written by both the
    background housekeeping loop and the manual /crm cleanup button.
    Falls back gracefully when the bot has just started and no sweep has
    run yet.
    """
    stats = order_service.LAST_SWEEP_STATS
    if stats is None:
        return f"авто-очистка каждые {settings.housekeeping_interval_sec}с (ещё не запускалась)"
    delta = max(0, int(time.time() - stats.finished_at))
    if delta < SECONDS_PER_MINUTE:
        ago = f"{delta}с назад"
    elif delta < SECONDS_PER_HOUR:
        ago = f"{delta // SECONDS_PER_MINUTE}м назад"
    else:
        ago = f"{delta // SECONDS_PER_HOUR}ч назад"
    bits = [f"{stats.scanned} просм."]
    if stats.expired:
        bits.append(f"{stats.expired} закр.")
    if stats.purged:
        bits.append(f"{stats.purged} удал.")
    return f"авто-очистка {ago} · " + ", ".join(bits)


async def crm_panel_text() -> str:
    state = await storage.get_state()
    stats = await storage.stats()
    reactions = await storage.reaction_stats()
    prices = await storage.get_pricing_prices()
    manual = state.get("manual_order_id") or "нет"

    package_lines = [
        f"• {html.escape(card.label)} — <b>{prices.get(card.code, card.default_price_rub)} ₽</b>"
        for card in PACKAGE_CARDS
    ]
    piece_lines = [
        f"• {card.deliverables_count} фото — <b>{prices.get(card.code, card.default_price_rub)} ₽</b>"
        for card in PIECE_CARDS
    ]
    package_block = "\n".join(package_lines)
    piece_block = "\n".join(piece_lines)

    payments_chip = (
        "💳 Карта " + ("ON" if state.get("card_payment_enabled") else "OFF")
        + " · ⭐ Stars " + ("ON" if state.get("stars_enabled") else "OFF")
    )
    gen_chip_bits: list[str] = []
    gen_chip_bits.append("все ON" if state.get("gemini_generation_enabled", True) else "все OFF")
    if state.get("gemini_free_test_disabled"):
        gen_chip_bits.append("тесты без AI")
    disabled_cnt = sum(
        1 for flag in ("nano2_enabled", "nano_pro_enabled", "nano_classic_enabled")
        if not state.get(flag, True)
    )
    if disabled_cnt:
        gen_chip_bits.append(f"{disabled_cnt} моделей OFF")
    gen_chip = " · ".join(gen_chip_bits)

    sweep_chip = _format_last_sweep_chip()
    return (
        "<b>CRM-панель</b>\n\n"
        f"Прием заказов: <b>{'открыт' if state.get('bot_enabled') else 'на паузе'}</b>\n"
        f"Ассистент: <b>{'в сети' if state.get('assistant_online') else 'вне смены'}</b>\n"
        f"Бесплатный тест: <b>{'включен' if state.get('free_generation_enabled') else 'выключен'}</b>\n"
        f"Платежи: <b>{'включены' if state.get('payments_enabled') else 'в тестовом режиме'}</b> · "
        f"<i>{html.escape(payments_chip)}</i>\n"
        f"AI-генерация: <i>{html.escape(gen_chip)}</i>\n"
        f"Активный ручной заказ: <b>{html.escape(str(manual))}</b>\n"
        f"🧹 <i>{html.escape(sweep_chip)}</i>\n\n"
        "<b>Пакеты</b>\n"
        f"{package_block}\n\n"
        "<b>Поштучно</b>\n"
        f"{piece_block}\n\n"
        "<b>Статистика</b>\n"
        f"Клиентов: <b>{stats['users_total']}</b>\n"
        f"Заказов всего: <b>{stats['orders_total']}</b>\n"
        f"Завершено: <b>{stats['orders_completed']}</b>\n"
        f"Через ассистента: <b>{stats['orders_manual']}</b>\n"
        f"Через AI: <b>{stats['orders_ai']}</b>\n"
        f"В работе: <b>{stats['orders_pending']}</b>\n"
        f"Проблемных: <b>{stats['orders_failed']}</b>\n"
        f"👍 Реакций: <b>{stats['feedback_like']}</b>\n"
        f"👎 Реакций: <b>{stats['feedback_dislike']}</b>\n"
        f"😶 Без оценки: <b>{stats['feedback_unrated']}</b>\n\n"
        "<b>Реакции</b>\n"
        f"Оценено заказов: <b>{reactions['rated_total']}</b> из <b>{reactions['completed_total']}</b>\n"
        "Подсказка: «💳 Платежи» и «🤖 Генерация» — в подменю ниже. "
        "Для выдачи результата отвечай прямо на карточку заказа или вложение под ней."
    )


async def retention_panel_text() -> str:
    retention = await storage.get_retention_settings()
    prizes = retention.get("wheel_prizes") or []
    prize_lines = [
        f"• {item.get('label', item.get('code', 'bonus'))} — вес <b>{item.get('weight', 0)}</b>"
        for item in prizes
    ]
    prize_block = "\n".join(prize_lines)
    return (
        "<b>Retention</b>\n\n"
        f"Колесо фортуны: <b>{'ON' if retention.get('wheel_enabled') else 'OFF'}</b>\n"
        f"Промо-блоки: <b>{'ON' if retention.get('promo_enabled') else 'OFF'}</b>\n"
        f"Просьба об отзыве: <b>{'ON' if retention.get('review_nudge_enabled') else 'OFF'}</b>\n"
        f"Профиль шансов: <b>{html.escape(retention.get('wheel_profile', 'balanced'))}</b>\n\n"
        "<b>Призы</b>\n"
        f"{prize_block}\n\n"
        "❤️ Поднять шансы — мягче раздача.\n"
        "👿 Отбиваться от халявщиков — строже выдача."
    )


def retention_panel_keyboard(retention: dict[str, Any]) -> InlineKeyboardMarkup:
    wheel_label = "🎡 Колесо ON" if retention.get("wheel_enabled") else "🎡 Колесо OFF"
    promo_label = "🏷 Промо ON" if retention.get("promo_enabled") else "🏷 Промо OFF"
    review_label = "💬 Отзывы ON" if retention.get("review_nudge_enabled") else "💬 Отзывы OFF"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=wheel_label, callback_data="crm:retention:wheel")],
            [
                InlineKeyboardButton(text=promo_label, callback_data="crm:retention:promo"),
                InlineKeyboardButton(text=review_label, callback_data="crm:retention:review"),
            ],
            [
                InlineKeyboardButton(text="❤️ Поднять шансы", callback_data="crm:wheelprofile:soft"),
                InlineKeyboardButton(text="⚖️ Баланс", callback_data="crm:wheelprofile:balanced"),
                InlineKeyboardButton(text="👿 От халявщиков", callback_data="crm:wheelprofile:strict"),
            ],
            [InlineKeyboardButton(text="↩️ Назад в CRM", callback_data="crm:refresh")],
        ]
    )


def crm_help_text() -> str:
    return (
        "<b>Как работать в CRM</b>\n\n"
        "1. Новый заказ берётся кнопкой «Взять вручную» или командой /take.\n"
        "2. Если нужен AI — кнопка «🤖 В AI сейчас» или /ai. Можно указать модель: "
        "<code>/ai pro</code> или <code>/ai nano2</code>.\n"
        "3. Готовое фото отправляй reply на карточку заказа или на вложение под ней.\n"
        "4. Текст reply на карточку уйдёт клиенту как ручное сообщение.\n"
        "5. Если нужны новые исходники — /badrefs или «Запросить новые фото».\n"
        "6. Когда вся серия выдана, закрывай /done. Если хватит кадров — бот сам закроет.\n\n"
        "<b>Подменю</b>\n"
        "💳 <b>Платежи</b> — /payments · карта / Stars\n"
        "🤖 <b>Генерация</b> — /genmode · Nano Banana 2 / Pro / Classic + общий OFF\n\n"
        "<b>Команды</b>\n"
        "/crm — CRM-панель\n"
        "/prices · /setprice &lt;code&gt; &lt;price&gt;\n"
        "/shift on|off · /orders on|off · /free on|off\n"
        "/payments — открыть подменю платежей\n"
        "/genmode — открыть подменю AI-генерации\n"
        "/paymode card|stars on|off — быстро скрыть/показать способ\n"
        "/history · /deleteorder &lt;id&gt; confirm\n"
        "/take · /ai [nano2|pro|classic] · /done · /return\n"
        "/badrefs — запросить новые фото\n"
        "/crib — шпаргалка по стилям"
    )


def prices_text(prices: dict[str, int]) -> str:
    lines = ["<b>Текущие цены</b>", "", "<b>Пакеты</b>"]
    for card in PACKAGE_CARDS:
        lines.append(f"• <b>{html.escape(card.code)}</b> — {html.escape(card.label)} — <b>{prices.get(card.code, card.default_price_rub)} ₽</b>")
    lines.append("")
    lines.append("<b>Поштучно</b>")
    for card in PIECE_CARDS:
        lines.append(f"• <b>{html.escape(card.code)}</b> — {card.deliverables_count} фото — <b>{prices.get(card.code, card.default_price_rub)} ₽</b>")
    return "\n".join(lines)


def _truncate_preview(text: str) -> str:
    """Trim a long preview seed to fit a CRM message line (Sonar S1192)."""
    if len(text) <= CRM_PREVIEW_CHAR_LIMIT:
        return text
    return text[: CRM_PREVIEW_CHAR_LIMIT - 3] + "…"


def crib_text(custom_styles: list[dict[str, Any]] | None = None) -> str:
    lines = ["📋 <b>Шпаргалка по стилям</b>", "Нажми на промпт — скопируется.", ""]
    kind_label = {"generation": "🎨", "service": "🔧"}
    for style in STYLE_BY_CODE.values():
        tag = kind_label.get(getattr(style, "kind", "generation"), "🎨")
        seed = _truncate_preview(style.prompt_seed)
        lines.append(f"{style.emoji} <b>{html.escape(style.title)}</b> {tag}")
        lines.append(f"<i>{html.escape(style.short_description)}</i>")
        lines.append(f"<code>{html.escape(seed)}</code>")
        lines.append("")
    if custom_styles:
        lines.append("✏️ <b>Кастомные стили</b>")
        lines.append("")
        for style in custom_styles:
            seed = _truncate_preview(style.get("prompt_seed", ""))
            lines.append(f"• <b>{html.escape(style['title'])}</b>")
            lines.append(f"<i>{html.escape(style['short_description'])}</i>")
            lines.append(f"<code>{html.escape(seed)}</code>")
            lines.append("")
    lines.append("🔁 <b>Пресеты переделки (re-roll)</b>")
    lines.append(
        "<i>Жми «🔁 Переделать» под AI-кадром — выбери пресет или своя правка.</i>"
    )
    lines.append("")
    for preset in REFINEMENT_PRESETS:
        instr = _truncate_preview(preset.instruction)
        lines.append(f"{preset.icon} <b>{html.escape(preset.label)}</b>")
        lines.append(f"<code>{html.escape(instr)}</code>")
        lines.append("")
    return "\n".join(lines).strip()


def reaction_summary_text(payload: dict[str, Any]) -> str:
    top_styles = payload.get("top_styles") or []
    lines = [
        "<b>Статистика реакций</b>",
        "",
        f"Завершено заказов: <b>{payload['completed_total']}</b>",
        f"Оценено: <b>{payload['rated_total']}</b>",
        f"👍 Понравилось: <b>{payload['like_total']}</b>",
        f"👎 Не понравилось: <b>{payload['dislike_total']}</b>",
        f"😶 Без оценки: <b>{payload['unrated_total']}</b>",
    ]
    if top_styles:
        lines.extend(["", "<b>Лучшие стили по реакциям</b>"])
        for item in top_styles:
            lines.append(
                f"• <b>{html.escape(str(item['style_title']))}</b> — 👍 {item['like']} / 👎 {item['dislike']} / всего {item['completed']}"
            )
    return "\n".join(lines)


def history_text(orders: list[dict[str, Any]]) -> str:
    if not orders:
        return "История заказов пока пустая."

    lines = ["<b>Последние заказы</b>", ""]
    for order in orders:
        lines.append(
            f"• <b>{html.escape(order['order_id'])}</b> — {html.escape(order.get('style_title', 'Без стиля'))} "
            f"— {html.escape(status_label(order))} — осталось <b>{results_remaining(order)}</b> — клиент <code>{order['user_id']}</code>"
        )
    lines.append("")
    lines.append("Команды: <code>/take ORDER_ID</code>, <code>/done ORDER_ID</code>, <code>/deleteorder ORDER_ID confirm</code>")
    return "\n".join(lines)


async def show_crm_panel(target: Message | CallbackQuery) -> None:
    state = await storage.get_state()
    text = await crm_panel_text()
    markup = crm_panel_keyboard(state)
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=markup)
        return
    await target.answer(text, reply_markup=markup)


def _crm_chat(message: Message | CallbackQuery) -> bool:
    chat_id = message.message.chat.id if isinstance(message, CallbackQuery) else message.chat.id
    return chat_id == settings.crm_chat_id


def _command_args(message: Message) -> list[str]:
    return message.text.split()[1:] if message.text else []


async def _resolve_order(message: Message, *, allow_active_manual: bool = False) -> dict[str, Any] | None:
    args = _command_args(message)
    if args:
        return await storage.resolve_order_reference(args[0])
    if message.reply_to_message:
        return await storage.get_order_by_crm_message(message.reply_to_message.message_id)
    if allow_active_manual:
        state = await storage.get_state()
        active_manual_id = state.get("manual_order_id")
        if active_manual_id:
            return await storage.get_order(active_manual_id)
    return None


async def _set_shift(message: Message, value: bool) -> None:
    await storage.set_state(assistant_online=value)
    await message.answer(f"Ассистент теперь {'в сети' if value else 'вне смены'}.")


async def _set_orders(message: Message, value: bool) -> None:
    await storage.set_state(bot_enabled=value)
    await message.answer(f"Прием заказов теперь {'открыт' if value else 'на паузе'}.")


async def _set_free(message: Message, value: bool) -> None:
    await storage.set_state(free_generation_enabled=value)
    await message.answer(f"Бесплатная первая генерация {'включена' if value else 'выключена'}.")


async def _set_payments(message: Message, value: bool) -> None:
    await storage.set_state(payments_enabled=value)
    await message.answer(f"Оплата {'включена' if value else 'отключена для теста'}.")


async def _set_payment_method(message: Message, key: str, value: bool, label: str) -> None:
    await storage.set_state(**{key: value})
    await message.answer(f"{label} {'включен' if value else 'скрыт'}.")


def _has_result_payload(message: Message) -> bool:
    return bool(message.photo or message.document or (message.text and URL_RE.search(message.text)))


async def _resolve_delivery_order(message: Message) -> tuple[dict[str, Any] | None, str | None]:
    if message.reply_to_message:
        order = await storage.get_order_by_crm_message(message.reply_to_message.message_id)
        if order:
            return order, None
        return None, "Это не карточка заказа и не вложение под ней. Ответь на нужный заказ напрямую."

    state = await storage.get_state()
    active_manual_id = state.get("manual_order_id")
    if not active_manual_id:
        return None, "Не понял, к какому заказу прикрепить результат. Ответь на карточку заказа."

    order = await storage.get_order(active_manual_id)
    if not order:
        return None, "Активный ручной заказ не найден. Возьми заказ заново через /take."
    return order, None


async def _send_order_feedback(message: Message, order: dict[str, Any], text: str) -> None:
    if order.get("crm_message_id"):
        await send_order_thread_note(message.bot, order, text)
        return
    await message.answer(text)


@router.message(Command("crm"))
async def crm_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    await show_crm_panel(message)


@router.message(Command("stats"))
async def stats_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    await message.answer(reaction_summary_text(await storage.reaction_stats()))


@router.message(Command("crmhelp"))
async def crm_help_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    await message.answer(crm_help_text())


@router.message(Command("crib"))
async def crib_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    await message.answer(crib_text(await storage.list_custom_styles()))


@router.message(Command("nogemini"))
async def nogemini_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    state = await storage.get_state()
    current = bool(state.get("gemini_free_test_disabled"))
    new_value = not current
    await storage.set_state(gemini_free_test_disabled=new_value)
    if new_value:
        await message.answer(
            "🚫 Gemini для бесплатных тестов <b>отключен</b>.\n"
            "Свободные тесты пойдут только через ассистента (нейронку вручную).\n"
            "Повторно /nogemini — включить обратно."
        )
    else:
        await message.answer(
            "✅ Gemini для бесплатных тестов <b>включен</b>.\n"
            "Свободные тесты снова идут через AI автоматически.\n"
            "Повторно /nogemini — отключить."
        )


@router.message(Command("addstyle"))
async def add_style_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    raw = (message.text or "").partition(" ")[2]
    parts = [item.strip() for item in raw.split("|")]
    if len(parts) != 5:
        await message.answer(
            "Использование:\n<code>/addstyle code | Title | short | detail | prompt</code>"
        )
        return
    code, title, short_description, detail_description, prompt_seed = parts
    if not code or code in STYLE_BY_CODE:
        await message.answer("Код пустой или уже занят базовым стилем.")
        return
    await storage.save_custom_style(
        {
            "code": code,
            "title": title,
            "short_description": short_description,
            "detail_description": detail_description,
            "prompt_seed": prompt_seed,
        }
    )
    await message.answer(f"Стиль <b>{html.escape(title)}</b> сохранен под кодом <code>{html.escape(code)}</code>.")


@router.message(Command("delstyle"))
async def del_style_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    args = _command_args(message)
    if len(args) != 1:
        await message.answer("Использование: <code>/delstyle custom_code</code>")
        return
    if args[0] in STYLE_BY_CODE:
        await message.answer("Базовые стили удалять нельзя.")
        return
    deleted = await storage.delete_custom_style(args[0])
    if not deleted:
        await message.answer("Кастомный стиль не найден.")
        return
    await message.answer(f"Стиль <b>{html.escape(deleted['title'])}</b> удален.")


@router.message(Command("prices"))
async def prices_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    prices = await storage.get_pricing_prices()
    await message.answer(prices_text(prices))


@router.message(Command("history"))
async def history_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    orders = await storage.list_orders(limit=12)
    await message.answer(history_text(orders))


@router.message(Command("setprice"))
async def set_price_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    args = _command_args(message)
    if len(args) != 2:
        await message.answer("Использование: <code>/setprice popular 349</code> или <code>/setprice piece3 210</code>")
        return
    pricing_code, raw_price = args
    pricing = PRICING_BY_CODE.get(pricing_code)
    if not pricing:
        await message.answer("Неизвестный код цены. Используй /prices.")
        return
    try:
        price = int(raw_price)
    except ValueError:
        await message.answer("Цена должна быть числом.")
        return
    await storage.set_pricing_price(pricing.code, price)
    await message.answer(f"Цена для {pricing.label} обновлена: <b>{price} ₽</b>")


@router.message(Command("deleteorder"))
async def delete_order_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    order = await _resolve_order(message, allow_active_manual=True)
    if not order:
        await message.answer("Не нашел заказ. Используй ID или ответь на карточку заказа.")
        return
    args = _command_args(message)
    confirmed = any(arg.lower() == "confirm" for arg in args)
    if not confirmed:
        await message.answer(
            f"Для удаления повтори команду так:\n<code>/deleteorder {order['order_id']} confirm</code>"
        )
        return
    await delete_order_and_notify(message.bot, order["order_id"])
    await message.answer(f"Заказ {order['order_id']} удален.")


@router.message(Command("shift"))
async def shift_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    args = _command_args(message)
    if len(args) != 1 or args[0] not in {"on", "off"}:
        await message.answer("Использование: <code>/shift on</code> или <code>/shift off</code>")
        return
    await _set_shift(message, args[0] == "on")


@router.message(Command("orders"))
async def orders_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    args = _command_args(message)
    if len(args) != 1 or args[0] not in {"on", "off"}:
        await message.answer("Использование: <code>/orders on</code> или <code>/orders off</code>")
        return
    await _set_orders(message, args[0] == "on")


@router.message(Command("free"))
async def free_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    args = _command_args(message)
    if len(args) != 1 or args[0] not in {"on", "off"}:
        await message.answer("Использование: <code>/free on</code> или <code>/free off</code>")
        return
    await _set_free(message, args[0] == "on")


@router.message(Command("payments"))
async def payments_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    args = _command_args(message)
    if not args:
        # Open the payments submenu.
        state = await storage.get_state()
        await message.answer(
            await payments_panel_text(),
            reply_markup=payments_panel_keyboard(state),
        )
        return
    if len(args) != 1 or args[0] not in {"on", "off"}:
        await message.answer(
            "Использование:\n"
            "<code>/payments</code> — открыть подменю платежей\n"
            "<code>/payments on|off</code> — быстро вкл/выкл общий режим оплаты"
        )
        return
    await _set_payments(message, args[0] == "on")


@router.message(Command("genmode"))
async def genmode_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    state = await storage.get_state()
    await message.answer(
        await generation_panel_text(),
        reply_markup=generation_panel_keyboard(state),
    )


@router.message(Command("paymode"))
async def paymode_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    args = _command_args(message)
    if len(args) != 2 or args[0] not in {"card", "stars"} or args[1] not in {"on", "off"}:
        await message.answer("Использование: <code>/paymode card|stars on|off</code>")
        return
    mapping = {
        "card":  ("card_payment_enabled", "Карта"),
        "stars": ("stars_enabled", "Telegram Stars"),
    }
    key, label = mapping[args[0]]
    await _set_payment_method(message, key, args[1] == "on", label)


@router.message(Command("take"))
async def take_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    order = await _resolve_order(message)
    if not order:
        await message.answer("Не нашел заказ. Используй ID или ответь на карточку заказа.")
        return
    claimed = await claim_order(
        message.bot,
        order_id=order["order_id"],
        staff_user_id=message.from_user.id,
        staff_name=message.from_user.full_name,
        force_switch=True,
    )
    if not claimed:
        await message.answer("Не удалось взять заказ.")
        return
    if claimed["order_id"] != order["order_id"]:
        await message.answer(f"Не удалось переключиться на {order['order_id']}. Сейчас активен {claimed['order_id']}.")
        return
    await _send_order_feedback(message, order, f"Заказ {order['order_id']} взят вручную.")


_AI_MODEL_ALIASES = {"nano2", "pro", "classic", "auto"}


@router.message(Command("ai"))
async def ai_command(message: Message) -> None:
    if not _crm_chat(message):
        return

    # /ai                               → auto, resolve from reply or last manual
    # /ai pro                           → pro, resolve from reply or last manual
    # /ai ORDER-ID                      → auto, explicit order
    # /ai pro ORDER-ID                  → pro, explicit order
    args = _command_args(message)
    model_alias: str | None = None
    order_ref: str | None = None
    if args:
        first = args[0].lower()
        if first in _AI_MODEL_ALIASES:
            model_alias = None if first == "auto" else first
            if len(args) > 1:
                order_ref = args[1]
        else:
            order_ref = args[0]

    # Resolve order — either explicit id or reply-to / active-manual.
    if order_ref:
        order = await storage.resolve_order_reference(order_ref)
    elif message.reply_to_message:
        order = await storage.get_order_by_crm_message(message.reply_to_message.message_id)
    else:
        state = await storage.get_state()
        active_manual_id = state.get("manual_order_id")
        order = await storage.get_order(active_manual_id) if active_manual_id else None

    if not order:
        await message.answer(
            "Не нашёл заказ. Используй ID, ответь на карточку заказа или "
            "укажи модель: <code>/ai pro ORDER-ID</code>."
        )
        return

    await send_to_ai(
        message.bot,
        order["order_id"],
        reason="manual_force",
        model_preference=model_alias,
    )
    suffix = f" (модель: {model_alias})" if model_alias else ""
    await _send_order_feedback(
        message, order, f"Заказ {order['order_id']} передан в AI{suffix}."
    )


@router.message(Command("done"))
async def done_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    order = await _resolve_order(message, allow_active_manual=True)
    if not order:
        await message.answer("Не нашел заказ. Используй ID или ответь на карточку заказа.")
        return
    if results_sent_total(order) <= 0 and results_remaining(order) > 0:
        await _send_order_feedback(
            message,
            order,
            f"Заказ {order['order_id']} пока нельзя закрыть: сначала отправь хотя бы один готовый кадр.",
        )
        return
    await finish_manual_order(message.bot, order["order_id"])
    await _send_order_feedback(message, order, f"Заказ {order['order_id']} закрыт.")


@router.message(Command("return"))
async def return_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    order = await _resolve_order(message, allow_active_manual=True)
    if not order:
        await message.answer("Не нашел заказ. Используй ORDER_ID, user_id или ответь на карточку заказа.")
        return
    updated = await return_order_to_queue(message.bot, order["order_id"])
    if not updated:
        await message.answer("Не удалось вернуть заказ в очередь.")
        return
    await _send_order_feedback(message, updated, f"Заказ {updated['order_id']} возвращен в очередь.")


@router.message(Command("badrefs"))
async def badrefs_command(message: Message) -> None:
    if not _crm_chat(message):
        return
    order = await _resolve_order(message, allow_active_manual=True)
    if not order:
        await message.answer("Не нашел заказ. Используй ORDER_ID, user_id или ответь на карточку заказа.")
        return
    updated = await request_new_references(message.bot, order["order_id"])
    if not updated:
        await message.answer("Не удалось запросить новые фото.")
        return
    await _send_order_feedback(message, updated, f"Запрошены новые фото по заказу {updated['order_id']}.")


@router.callback_query(F.data == "crm:toggle_shift")
async def toggle_shift(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    state = await storage.get_state()
    await storage.set_state(assistant_online=not state.get("assistant_online"))
    await show_crm_panel(callback)
    await callback.answer("Смена обновлена")


@router.callback_query(F.data == "crm:toggle_bot")
async def toggle_bot(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    state = await storage.get_state()
    await storage.set_state(bot_enabled=not state.get("bot_enabled"))
    await show_crm_panel(callback)
    await callback.answer("Статус приема обновлен")


@router.callback_query(F.data == "crm:toggle_free")
async def toggle_free(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    state = await storage.get_state()
    await storage.set_state(free_generation_enabled=not state.get("free_generation_enabled"))
    await show_crm_panel(callback)
    await callback.answer("Бесплатный запуск обновлен")


@router.callback_query(F.data == "crm:toggle_payments")
async def toggle_payments(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    state = await storage.get_state()
    await storage.set_state(payments_enabled=not state.get("payments_enabled"))
    await _show_payments_panel(callback)
    await callback.answer("Режим оплаты обновлен")


async def _show_payments_panel(target: Message | CallbackQuery) -> None:
    state = await storage.get_state()
    text = await payments_panel_text()
    markup = payments_panel_keyboard(state)
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=markup)
        return
    await target.answer(text, reply_markup=markup)


async def _show_generation_panel(target: Message | CallbackQuery) -> None:
    state = await storage.get_state()
    text = await generation_panel_text()
    markup = generation_panel_keyboard(state)
    if isinstance(target, CallbackQuery):
        await target.message.edit_text(text, reply_markup=markup)
        return
    await target.answer(text, reply_markup=markup)


@router.callback_query(F.data == "crm:open_payments")
async def open_payments_panel(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    await _show_payments_panel(callback)
    await callback.answer("Платежи")


@router.callback_query(F.data == "crm:open_generation")
async def open_generation_panel(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    await _show_generation_panel(callback)
    await callback.answer("Генерация")


@router.callback_query(F.data == "crm:toggle_card")
async def toggle_card(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    state = await storage.get_state()
    await storage.set_state(card_payment_enabled=not state.get("card_payment_enabled"))
    await _show_payments_panel(callback)
    await callback.answer("Видимость карты обновлена")


@router.callback_query(F.data == "crm:toggle_stars")
async def toggle_stars(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    state = await storage.get_state()
    await storage.set_state(stars_enabled=not state.get("stars_enabled"))
    await _show_payments_panel(callback)
    await callback.answer("Видимость Stars обновлена")


@router.callback_query(F.data == "crm:toggle_verify")
async def toggle_verify(callback: CallbackQuery) -> None:
    """Toggle whether the client must upload a payment-receipt screenshot
    (and admin must press "Подтвердить") before the order is treated as paid.
    When OFF the trust-based flow is used (current behaviour pre-PR-10).
    """
    if not _crm_chat(callback):
        await callback.answer()
        return
    state = await storage.get_state()
    new_value = not state.get("payment_verify_enabled", True)
    await storage.set_state(payment_verify_enabled=new_value)
    await _show_payments_panel(callback)
    await callback.answer(
        "Верификация чека включена" if new_value else "Верификация чека выключена"
    )


# ── Generation submenu toggles ─────────────────────────────────

@router.callback_query(F.data == "crm:toggle_gen_all")
async def toggle_gen_all(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    state = await storage.get_state()
    new_value = not state.get("gemini_generation_enabled", True)
    await storage.set_state(gemini_generation_enabled=new_value)
    await _show_generation_panel(callback)
    await callback.answer("AI " + ("включена" if new_value else "выключена"))


@router.callback_query(F.data == "crm:toggle_gen_free_test")
async def toggle_gen_free_test(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    state = await storage.get_state()
    new_value = not bool(state.get("gemini_free_test_disabled"))
    await storage.set_state(gemini_free_test_disabled=new_value)
    await _show_generation_panel(callback)
    await callback.answer("Gemini для тестов " + ("OFF" if new_value else "ON"))


@router.callback_query(F.data == "crm:toggle_nano2")
async def toggle_nano2(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    state = await storage.get_state()
    new_value = not state.get("nano2_enabled", True)
    await storage.set_state(nano2_enabled=new_value)
    await _show_generation_panel(callback)
    await callback.answer("Nano Banana 2 " + ("ON" if new_value else "OFF"))


@router.callback_query(F.data == "crm:toggle_nano_pro")
async def toggle_nano_pro(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    state = await storage.get_state()
    new_value = not state.get("nano_pro_enabled", True)
    await storage.set_state(nano_pro_enabled=new_value)
    await _show_generation_panel(callback)
    await callback.answer("Nano Banana Pro " + ("ON" if new_value else "OFF"))


@router.callback_query(F.data == "crm:toggle_nano_classic")
async def toggle_nano_classic(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    state = await storage.get_state()
    new_value = not state.get("nano_classic_enabled", True)
    await storage.set_state(nano_classic_enabled=new_value)
    await _show_generation_panel(callback)
    await callback.answer("Nano Banana classic " + ("ON" if new_value else "OFF"))


@router.callback_query(F.data == "crm:cycle_preferred")
async def cycle_preferred_model(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    state = await storage.get_state()
    cycle = [None, "nano2", "pro", "classic"]
    current = state.get("gemini_preferred_alias")
    next_idx = (cycle.index(current) + 1) % len(cycle) if current in cycle else 1
    await storage.set_state(gemini_preferred_alias=cycle[next_idx])
    await _show_generation_panel(callback)
    labels = {None: "Авто", "nano2": "Nano Banana 2", "pro": "Nano Banana Pro", "classic": "Nano Banana classic"}
    await callback.answer(f"Приоритет → {labels[cycle[next_idx]]}")


@router.callback_query(F.data == "crm:refresh")
async def crm_refresh(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    await show_crm_panel(callback)
    await callback.answer("Панель обновлена")


@router.callback_query(F.data == "crm:history")
async def crm_history(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    orders = await storage.list_orders(limit=12)
    await callback.message.edit_text(history_text(orders), reply_markup=crm_panel_keyboard(await storage.get_state()))
    await callback.answer("История обновлена")


@router.callback_query(F.data == "crm:retention")
async def crm_retention(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    retention = await storage.get_retention_settings()
    await callback.message.edit_text(await retention_panel_text(), reply_markup=retention_panel_keyboard(retention))
    await callback.answer("Retention")


@router.callback_query(F.data == "crm:retention:wheel")
async def toggle_retention_wheel(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    retention = await storage.get_retention_settings()
    retention = await storage.update_retention_settings(wheel_enabled=not retention.get("wheel_enabled"))
    await callback.message.edit_text(await retention_panel_text(), reply_markup=retention_panel_keyboard(retention))
    await callback.answer("Колесо обновлено")


@router.callback_query(F.data == "crm:retention:promo")
async def toggle_retention_promo(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    retention = await storage.get_retention_settings()
    retention = await storage.update_retention_settings(promo_enabled=not retention.get("promo_enabled"))
    await callback.message.edit_text(await retention_panel_text(), reply_markup=retention_panel_keyboard(retention))
    await callback.answer("Промо обновлено")


@router.callback_query(F.data == "crm:retention:review")
async def toggle_retention_review(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    retention = await storage.get_retention_settings()
    retention = await storage.update_retention_settings(review_nudge_enabled=not retention.get("review_nudge_enabled"))
    await callback.message.edit_text(await retention_panel_text(), reply_markup=retention_panel_keyboard(retention))
    await callback.answer("Отзывы обновлены")


@router.callback_query(F.data.startswith("crm:wheelprofile:"))
async def wheel_profile_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    profile = callback.data.split(":")[-1]
    if profile not in {"soft", "balanced", "strict"}:
        await callback.answer("Неизвестный профиль", show_alert=True)
        return
    retention = await storage.update_retention_settings(wheel_profile=profile)
    await callback.message.edit_text(await retention_panel_text(), reply_markup=retention_panel_keyboard(retention))
    await callback.answer("Профиль обновлен")


def _format_sweep_summary(stats) -> str:
    """One-line, alert-friendly summary of a SweepStats run."""
    if stats is None:
        return "Очистка ещё не запускалась."
    parts = [
        f"📦 просмотрено {stats.scanned}",
        f"⏰ закрыто по таймауту {stats.expired}",
        f"🗑 удалено старых {stats.purged}",
    ]
    if stats.skipped_no_ts:
        parts.append(f"⚠️ без даты {stats.skipped_no_ts}")
    parts.append(f"за {stats.duration_ms}мс")
    return " · ".join(parts)


@router.callback_query(F.data == "crm:cleanup")
async def crm_cleanup(callback: CallbackQuery) -> None:
    """Manual housekeeping trigger.

    Runs ``sweep_orders`` synchronously and pops a Telegram alert with the
    actual numbers (scanned / expired / purged / duration). Previously this
    was a silent no-op for the assistant — the same loop runs every
    ``housekeeping_interval_sec`` in the background, so the button felt
    pointless. Now it's an audit tool that also doubles as a manual kick.
    """
    if not _crm_chat(callback):
        await callback.answer()
        return
    stats = await sweep_orders(callback.bot)
    await show_crm_panel(callback)
    summary = _format_sweep_summary(stats)
    if stats.changed == 0:
        summary = "Чисто 🧹  ·  " + summary
    await callback.answer(summary, show_alert=True)


@router.callback_query(F.data.startswith("crm:verifyok:"))
async def verify_payment_ok(callback: CallbackQuery) -> None:
    """Admin pressed ✅ Подтвердить оплату — flips the order's
    payment_status to ``paid_verified``, refreshes the CRM card and
    notifies the client in Telegram (or via the website thread)."""
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_id = callback.data.split(":")[-1]
    order = await storage.update_order(order_id, payment_status="paid_verified")
    if not order:
        await callback.answer("Заказ не найден", show_alert=True)
        return
    await safe_edit_order_card(callback.bot, order)
    # Now that the receipt is confirmed, kick off routing (manual queue / AI).
    await start_routing(callback.bot, order_id)
    user_id = order.get("user_id")
    if user_id:
        try:
            await callback.bot.send_message(
                user_id,
                f"✅ <b>Оплата подтверждена</b> по заказу <b>{html.escape(order['order_id'])}</b>!\n"
                "Запускаю работу над кадрами — пришлю результат сюда.",
            )
        except TelegramBadRequest:
            pass
    await callback.answer("Оплата подтверждена ✅")


@router.callback_query(F.data.startswith("crm:verifyno:"))
async def verify_payment_no(callback: CallbackQuery) -> None:
    """Admin pressed ❌ Отклонить чек — flips status to ``payment_rejected``
    and asks the client to retry payment."""
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_id = callback.data.split(":")[-1]
    order = await storage.update_order(order_id, payment_status="payment_rejected")
    if not order:
        await callback.answer("Заказ не найден", show_alert=True)
        return
    await safe_edit_order_card(callback.bot, order)
    user_id = order.get("user_id")
    if user_id:
        try:
            await callback.bot.send_message(
                user_id,
                f"⚠️ Не нашли поступление по заказу <b>{html.escape(order['order_id'])}</b>.\n"
                "Перепроверь, что перевёл(а) на правильную карту, и пришли скрин чека сюда — "
                "сразу подтвержу как только увижу.",
            )
        except TelegramBadRequest:
            pass
    await callback.answer("Чек отклонён ❌")


@router.callback_query(F.data.startswith("crm:claim:"))
async def claim_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_id = callback.data.split(":")[-1]
    claimed = await claim_order(
        callback.bot,
        order_id=order_id,
        staff_user_id=callback.from_user.id,
        staff_name=callback.from_user.full_name,
        force_switch=True,
    )
    if not claimed:
        await callback.answer("Заказ не найден", show_alert=True)
        return
    if claimed["order_id"] != order_id:
        await callback.answer(f"Не удалось переключиться на {order_id}. Сейчас активен {claimed['order_id']}", show_alert=True)
        return
    await send_order_thread_note(callback.bot, claimed, f"Заказ {order_id} взят вручную.")
    await callback.answer("Заказ взят вручную")


def _ai_model_picker_keyboard(kind: str, ref: str) -> InlineKeyboardMarkup:
    """Two-row inline picker: one button per enabled Nano Banana model.

    `kind` is ``tg`` for Telegram orders or ``web`` for website orders; `ref`
    is the order_id / order_key respectively.  Callback payloads:
        crm:airun:{kind}:{alias}:{ref}
    """
    rows = [
        [
            InlineKeyboardButton(text="⚡ Flash (Nano 2)", callback_data=f"crm:airun:{kind}:nano2:{ref}"),
            InlineKeyboardButton(text="👑 Pro",            callback_data=f"crm:airun:{kind}:pro:{ref}"),
        ],
        [
            InlineKeyboardButton(text="🎨 Classic",        callback_data=f"crm:airun:{kind}:classic:{ref}"),
            InlineKeyboardButton(text="🔀 Авто (ротация)", callback_data=f"crm:airun:{kind}:auto:{ref}"),
        ],
        # GPT-5.4 Image 2 — alt-backbone fallback. Different failure modes than
        # Gemini, useful when the same reference keeps producing puffy faces.
        [
            InlineKeyboardButton(
                text="🚀 GPT-5.4 (alt-fallback)",
                callback_data=f"crm:airun:{kind}:gpt54:{ref}",
            ),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _enabled_model_aliases(state: dict[str, Any]) -> list[str]:
    aliases: list[str] = []
    if state.get("nano2_enabled", True):
        aliases.append("nano2")
    if state.get("nano_pro_enabled", True):
        aliases.append("pro")
    if state.get("nano_classic_enabled", True):
        aliases.append("classic")
    # GPT-5.4 Image 2 alt-fallback — always available unless explicitly
    # disabled via the (future) ``gpt54_enabled`` toggle in the CRM panel.
    if state.get("gpt54_enabled", True):
        aliases.append("gpt54")
    return aliases


@router.callback_query(F.data.startswith("crm:ai:"))
async def ai_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_id = callback.data.split(":")[-1]
    cancel_route(order_id)

    state = await storage.get_state()
    if not state.get("gemini_generation_enabled", True):
        await callback.answer(
            "AI-генерация выключена в панели. Включи её в 🤖 Генерация → Вся генерация.",
            show_alert=True,
        )
        return

    enabled_aliases = _enabled_model_aliases(state)
    if len(enabled_aliases) == 0:
        await callback.answer(
            "Все модели выключены. Включи хотя бы одну в 🤖 Генерация.",
            show_alert=True,
        )
        return

    # Only one model is on — just run it, no picker needed.
    if len(enabled_aliases) == 1:
        chosen = enabled_aliases[0]
        await callback.answer(f"Запускаю {chosen}…")

        async def _run_ai_single() -> None:
            await send_to_ai(callback.bot, order_id, reason="manual_force", model_preference=chosen)
            order = await storage.get_order(order_id)
            if order:
                await send_order_thread_note(
                    callback.bot, order, f"Заказ {order_id} передан в AI (модель: {chosen})."
                )

        spawn_bg_task(_run_ai_single(), name=f"airun_single:{order_id}")
        return

    # Multiple models — show the picker as a reply to the card.
    try:
        await callback.message.reply(
            f"🤖 Куда отправить <b>{html.escape(order_id)}</b>?",
            reply_markup=_ai_model_picker_keyboard("tg", order_id),
        )
    except TelegramBadRequest:
        pass
    await callback.answer("Выбери модель ниже")


@router.callback_query(F.data.startswith("crm:airun:"))
async def ai_run_callback(callback: CallbackQuery) -> None:
    """Handles model-picker selection for both Telegram orders and web orders."""
    if not _crm_chat(callback):
        await callback.answer()
        return
    # Payload: crm:airun:{kind}:{alias}:{ref}
    parts = callback.data.split(":", maxsplit=4)
    if len(parts) < 5:
        await callback.answer("Некорректный выбор", show_alert=True)
        return
    _, _, kind, alias, ref = parts
    model_pref = None if alias == "auto" else alias

    if kind == "tg":
        await callback.answer(f"Запускаю {alias}…")
        cancel_route(ref)

        async def _run_ai_tg() -> None:
            await send_to_ai(callback.bot, ref, reason="manual_force", model_preference=model_pref)
            order = await storage.get_order(ref)
            if order:
                await send_order_thread_note(
                    callback.bot, order, f"Заказ {ref} передан в AI (модель: {alias})."
                )

        spawn_bg_task(_run_ai_tg(), name=f"airun_tg:{ref}")
        return

    if kind == "web":
        await callback.answer(f"Запускаю {alias}…")
        ok, detail = await ai_web_order(
            callback.bot, ref, callback.from_user.full_name or "ассистент",
            model_preference=model_pref,
        )
        if not ok:
            try:
                await callback.message.reply(f"⚠️ <b>{html.escape(ref)}</b>: {html.escape(detail)}")
            except TelegramBadRequest:
                pass
        return

    await callback.answer("Неизвестный тип заказа", show_alert=True)


@router.callback_query(F.data.startswith("crm:finish:"))
async def finish_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_id = callback.data.split(":")[-1]
    order = await storage.get_order(order_id)
    if order and results_sent_total(order) <= 0 and results_remaining(order) > 0:
        await callback.answer("Сначала отправь хотя бы один готовый кадр.", show_alert=True)
        return
    await finish_manual_order(callback.bot, order_id)
    finished = await storage.get_order(order_id)
    if finished:
        await send_order_thread_note(callback.bot, finished, f"Заказ {order_id} закрыт.")
    await callback.answer("Заказ закрыт")


@router.callback_query(F.data.startswith("crm:return:"))
async def return_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_id = callback.data.split(":")[-1]
    updated = await return_order_to_queue(callback.bot, order_id)
    if not updated:
        await callback.answer("Не удалось вернуть заказ", show_alert=True)
        return
    await callback.answer("Заказ возвращен в очередь")


@router.callback_query(F.data.startswith("crm:badrefs:"))
async def badrefs_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_id = callback.data.split(":")[-1]
    updated = await request_new_references(callback.bot, order_id)
    if not updated:
        await callback.answer("Не удалось запросить новые фото", show_alert=True)
        return
    await callback.answer("Клиенту отправлен запрос на новые фото")


@router.callback_query(F.data.startswith("crm:deleteconfirm:"))
async def delete_confirm_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_id = callback.data.split(":")[-1]
    await callback.message.edit_reply_markup(
        reply_markup=InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="🗑 Да, удалить", callback_data=f"crm:delete:{order_id}"),
                    InlineKeyboardButton(text="↩️ Отмена", callback_data=f"crm:deletecancel:{order_id}"),
                ]
            ]
        )
    )
    await callback.answer("Подтверди удаление")


@router.callback_query(F.data.startswith("crm:deletecancel:"))
async def delete_cancel_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_id = callback.data.split(":")[-1]
    order = await storage.get_order(order_id)
    if not order:
        await callback.answer("Заказ уже исчез", show_alert=True)
        return
    await safe_edit_order_card(callback.bot, order)
    await callback.answer("Удаление отменено")


@router.callback_query(F.data.startswith("crm:delete:"))
async def delete_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_id = callback.data.split(":")[-1]
    deleted = await delete_order_and_notify(callback.bot, order_id)
    if not deleted:
        await callback.answer("Заказ не найден", show_alert=True)
        return
    await callback.answer("Заказ удален")


@router.callback_query(F.data.startswith("crm:consultpick:"))
async def consult_pick_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    _, _, consult_id, style_code = callback.data.split(":", maxsplit=3)
    _, error = await toggle_consult_style(callback.bot, consult_id, style_code)
    if error:
        await callback.answer(error, show_alert=True)
        return
    await callback.answer("Стиль обновлен")


@router.callback_query(F.data.startswith("crm:consultclear:"))
async def consult_clear_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    consult_id = callback.data.split(":")[-1]
    consultation = await clear_consult_styles(callback.bot, consult_id)
    if not consultation:
        await callback.answer("Подбор не найден", show_alert=True)
        return
    await callback.answer("Выбор очищен")


@router.callback_query(F.data.startswith("crm:consultsend:"))
async def consult_send_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    consult_id = callback.data.split(":")[-1]
    consultation = await storage.get_consultation(consult_id)
    if not consultation:
        await callback.answer("Подбор не найден", show_alert=True)
        return
    selected_codes = tuple(consultation.get("selected_style_codes") or ())
    if len(selected_codes) != 3:
        await callback.answer("Выбери ровно 3 стиля.", show_alert=True)
        return
    result = await send_style_suggestions(
        callback.bot,
        consult_id=consult_id,
        source="assistant",
        staff_name=callback.from_user.full_name,
        selected_codes=selected_codes,  # type: ignore[arg-type]
    )
    if not result:
        await callback.answer("Не удалось отправить подбор", show_alert=True)
        return
    await callback.answer("Подбор отправлен клиенту")


@router.callback_query(F.data.startswith("crm:web:take:"))
async def web_take_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_key = callback.data.split(":", maxsplit=3)[-1]
    ok = await take_web_order(callback.bot, order_key, callback.from_user.full_name or "ассистент")
    await callback.answer("Заказ взят вручную" if ok else "Заказ не найден", show_alert=not ok)


@router.callback_query(F.data.startswith("crm:web:ai:"))
async def web_ai_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_key = callback.data.split(":", maxsplit=3)[-1]

    state = await storage.get_state()
    if not state.get("gemini_generation_enabled", True):
        await callback.answer(
            "AI-генерация выключена в панели. Включи её в 🤖 Генерация → Вся генерация.",
            show_alert=True,
        )
        return

    enabled_aliases = _enabled_model_aliases(state)
    if not enabled_aliases:
        await callback.answer(
            "Все модели выключены. Включи хотя бы одну в 🤖 Генерация.",
            show_alert=True,
        )
        return

    if len(enabled_aliases) == 1:
        chosen = enabled_aliases[0]
        await callback.answer(f"Запускаю {chosen}…")
        ok, detail = await ai_web_order(
            callback.bot, order_key, callback.from_user.full_name or "ассистент",
            model_preference=chosen,
        )
        if not ok:
            try:
                await callback.message.reply(f"⚠️ <b>{html.escape(order_key)}</b>: {html.escape(detail)}")
            except TelegramBadRequest:
                pass
        return

    try:
        await callback.message.reply(
            f"🤖 Куда отправить <b>{html.escape(order_key)}</b>?",
            reply_markup=_ai_model_picker_keyboard("web", order_key),
        )
    except TelegramBadRequest:
        pass
    await callback.answer("Выбери модель ниже")


@router.callback_query(F.data.startswith("crm:web:close:"))
async def web_close_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_key = callback.data.split(":", maxsplit=3)[-1]
    ok = await close_web_order(callback.bot, order_key, callback.from_user.full_name or "ассистент")
    await callback.answer("Заказ закрыт" if ok else "Заказ не найден", show_alert=not ok)


@router.callback_query(F.data.startswith("crm:web:verifyok:"))
async def web_verify_payment_ok(callback: CallbackQuery) -> None:
    """Confirm payment for a website order — flips ``payment_status`` to
    ``paid_verified`` and refreshes the CRM card so the verify-row disappears."""
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_key = callback.data.split(":", maxsplit=3)[-1]
    order = await storage.update_web_order(order_key, payment_status="paid_verified")
    if not order:
        await callback.answer("Заказ не найден", show_alert=True)
        return
    await _safe_edit_card_markup(callback.bot, order, _web_order_keyboard(order))
    try:
        await callback.message.reply(
            f"✅ Платёж по <b>{html.escape(order_key)}</b> подтверждён."
        )
    except TelegramBadRequest:
        pass
    await callback.answer("Платёж подтверждён ✅")


@router.callback_query(F.data.startswith("crm:web:verifyno:"))
async def web_verify_payment_no(callback: CallbackQuery) -> None:
    """Reject the receipt — flip status to ``payment_rejected`` so the
    website widget polls and surfaces the retry message to the client."""
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_key = callback.data.split(":", maxsplit=3)[-1]
    order = await storage.update_web_order(order_key, payment_status="payment_rejected")
    if not order:
        await callback.answer("Заказ не найден", show_alert=True)
        return
    await _safe_edit_card_markup(callback.bot, order, _web_order_keyboard(order))
    try:
        await callback.message.reply(
            f"❌ Чек по <b>{html.escape(order_key)}</b> отклонён — клиенту попросят прислать новый."
        )
    except TelegramBadRequest:
        pass
    await callback.answer("Чек отклонён ❌")


# ─── Re-roll / refine flow ───────────────────────────────────
# crm:web:reroll:<order_key>          → show refinement preset grid
# crm:web:refine:<order_key>:<preset> → run refinement with that preset
# crm:web:refine:<order_key>:plain    → just re-roll (no instruction text)
# crm:web:refine:<order_key>:custom   → ask staff to reply with free text
# crm:web:refine:<order_key>:cancel   → drop the picker

REFINE_PROMPT_PREFIX = "✏️ Свободная правка для"


@router.callback_query(F.data.startswith("crm:web:reroll:"))
async def web_reroll_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    order_key = callback.data.split(":", maxsplit=3)[-1]
    order = await storage.get_web_order(order_key)
    if not order:
        await callback.answer("Заказ не найден", show_alert=True)
        return
    try:
        await callback.message.reply(
            f"🔁 Что переделать в <b>{html.escape(order_key)}</b>?\n"
            f"<i>Выбери пресет — Gemini получит твой AI-кадр + правку. "
            f"Или «Своя правка» и ответь текстом.</i>",
            reply_markup=refinement_picker_keyboard(order_key),
        )
    except TelegramBadRequest:
        pass
    await callback.answer()


@router.callback_query(F.data.startswith("crm:web:refine:"))
async def web_refine_callback(callback: CallbackQuery) -> None:
    if not _crm_chat(callback):
        await callback.answer()
        return
    parts = callback.data.split(":", maxsplit=4)
    # Format: crm:web:refine:<order_key>:<choice>
    if len(parts) < 5:
        await callback.answer("Сломанная кнопка", show_alert=True)
        return
    order_key, choice = parts[3], parts[4]

    if choice == "cancel":
        try:
            await callback.message.delete()
        except TelegramBadRequest:
            pass
        await callback.answer("Отменено")
        return

    if choice == "custom":
        try:
            await callback.message.edit_text(
                f"{REFINE_PROMPT_PREFIX} <b>{html.escape(order_key)}</b>\n"
                f"<i>Ответь сюда текстом своей правки — Gemini получит её + AI-кадр.</i>",
            )
        except TelegramBadRequest:
            pass
        await callback.answer("Жду текст ответом на это сообщение")
        return

    state = await storage.get_state()
    if not state.get("gemini_generation_enabled", True):
        await callback.answer("AI-генерация выключена в панели.", show_alert=True)
        return

    preset_codes: list[str] = []
    if choice == "plain":
        label = "просто переделать"
    else:
        preset = PRESET_BY_CODE.get(choice)
        if not preset:
            await callback.answer("Неизвестный пресет", show_alert=True)
            return
        preset_codes = [preset.code]
        label = f"{preset.icon} {preset.label}"

    await callback.answer(f"Переделываю: {label}…")
    try:
        await callback.message.edit_text(
            f"🔁 Переделываю <b>{html.escape(order_key)}</b> — <i>{html.escape(label)}</i>…",
        )
    except TelegramBadRequest:
        pass

    ok, detail = await reroll_web_order(
        callback.bot,
        order_key,
        callback.from_user.full_name or "ассистент",
        preset_codes=preset_codes or None,
    )
    if not ok:
        try:
            await callback.message.reply(
                f"⚠️ <b>{html.escape(order_key)}</b>: {html.escape(detail)}"
            )
        except TelegramBadRequest:
            pass


async def _maybe_handle_refine_text_reply(message: Message) -> bool:
    """If the staff replied to a 'жду текст правки' bot message, run reroll.

    Returns True when the message was consumed.
    """
    if not message.reply_to_message:
        return False
    parent = message.reply_to_message
    parent_text = (parent.text or parent.caption or "")
    if REFINE_PROMPT_PREFIX not in parent_text:
        return False
    # Parent text contains "<order_key>" inside <b> ... </b> — extract it.
    m = re.search(r"<b>([^<]+)</b>", parent_text)
    order_key = m.group(1).strip() if m else ""
    if not order_key:
        # Fallback to first WEB-XXX token
        m2 = re.search(r"WEB-[A-Z0-9]{6,}", parent_text)
        order_key = m2.group(0) if m2 else ""
    if not order_key:
        return False
    custom_text = (message.text or "").strip()
    if not custom_text:
        await message.reply("✏️ Пустой ответ — пришли текст правки.")
        return True
    state = await storage.get_state()
    if not state.get("gemini_generation_enabled", True):
        await message.reply("AI-генерация выключена в панели.")
        return True
    progress = await message.reply(
        f"🔁 Переделываю <b>{html.escape(order_key)}</b>: «{html.escape(custom_text[:80])}»…"
    )
    ok, detail = await reroll_web_order(
        message.bot,
        order_key,
        message.from_user.full_name or "ассистент",
        custom_text=custom_text,
    )
    try:
        await progress.edit_text(
            ("✅ " if ok else "⚠️ ") + html.escape(detail)
        )
    except TelegramBadRequest:
        pass
    return True


@router.message(F.chat.id == settings.crm_chat_id, F.reply_to_message, F.text, ~F.text.regexp(r"^/"), ~F.text.regexp(URL_RE.pattern))
async def handle_crm_text_reply(message: Message) -> None:
    # Free-text refinement reply (re-roll flow) takes precedence over delivery
    if await _maybe_handle_refine_text_reply(message):
        return
    # First try web-order delivery (site clients have no user_id)
    if await handle_crm_reply_for_web_order(message.bot, message):
        return
    order = await storage.get_order_by_crm_message(message.reply_to_message.message_id)
    if not order:
        return
    sent = await message.bot.send_message(order["user_id"], message.text)
    await storage.append_order_thread_message(order["order_id"], message.message_id)
    confirm = await message.reply(f"Сообщение по {order['order_id']} отправлено клиенту.")
    await storage.append_order_thread_message(order["order_id"], sent.message_id)
    await storage.append_order_thread_message(order["order_id"], confirm.message_id)


@router.message(F.chat.id == settings.crm_chat_id)
async def handle_crm_replies(message: Message) -> None:
    if not _has_result_payload(message):
        return

    # Web-order interception first (site clients receive via long-poll API)
    if message.reply_to_message and await handle_crm_reply_for_web_order(message.bot, message):
        return

    order, error = await _resolve_delivery_order(message)
    if error:
        await message.reply(error)
        return
    if not order:
        await message.reply("Не удалось определить заказ для результата.")
        return

    order, claim_error = await claim_order_for_delivery(
        message.bot,
        order,
        staff_user_id=message.from_user.id,
        staff_name=message.from_user.full_name,
        force_switch=bool(message.reply_to_message),
    )
    if claim_error:
        await message.reply(claim_error)
        return
    if not order:
        await message.reply("Не удалось отправить результат клиенту.")
        return

    await storage.append_order_thread_message(order["order_id"], message.message_id)
    updated = await forward_manual_result(message.bot, order, message.message_id)
    sent = await message.reply(
        f"Результат по {updated['order_id']} отправлен клиенту. Осталось: {results_remaining(updated)}"
    )
    await storage.append_order_thread_message(updated["order_id"], sent.message_id)
