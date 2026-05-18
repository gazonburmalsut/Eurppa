from __future__ import annotations

import asyncio
import contextlib
import html
import io
import random
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from aiogram import Bot
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup

from config import settings
from data.styles import POPULAR_STYLE_CODES, STYLE_BY_CODE, STYLE_CARDS
from gemini_api import gemini_client
from Utils.constants import SECONDS_PER_MINUTE
from Utils.storage import results_remaining, results_sent_total, storage


ROUTE_TASKS: dict[str, asyncio.Task[Any]] = {}
CONSULT_TASKS: dict[str, asyncio.Task[Any]] = {}
HOUSEKEEPING_TASK: asyncio.Task[Any] | None = None

# Strong-reference bag for fire-and-forget background tasks. `asyncio.create_task`
# only holds a *weak* reference to the task, so without this the event loop can
# garbage-collect a still-pending coroutine — a real bug Sonar/Ruff (RUF006)
# rightfully flags. We keep the ref in `_BG_TASKS` and drop it on completion.
_BG_TASKS: set[asyncio.Task[Any]] = set()


def spawn_bg_task(coro: Any, *, name: str | None = None) -> asyncio.Task[Any]:
    """`asyncio.create_task` + retains a strong ref until the task completes."""
    task = asyncio.create_task(coro, name=name)
    _BG_TASKS.add(task)
    task.add_done_callback(_BG_TASKS.discard)
    return task


def user_tag(user_name: str, username: str | None) -> str:
    if username:
        return f"{html.escape(user_name)} (@{html.escape(username)})"
    return html.escape(user_name)


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _parse_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _format_delay(delay_sec: Any) -> str | None:
    """Render the payment-claim delay in a human-friendly form (or None)."""
    if not isinstance(delay_sec, (int, float)):
        return None
    delay_sec = float(delay_sec)
    if delay_sec < 0:
        return None
    if delay_sec < SECONDS_PER_MINUTE:
        return f"{delay_sec:.1f} сек"
    minutes = int(delay_sec // SECONDS_PER_MINUTE)
    seconds = int(delay_sec % SECONDS_PER_MINUTE)
    return f"{minutes} мин {seconds:02d} сек" if seconds else f"{minutes} мин"


def payment_label(order: dict[str, Any]) -> str:
    if order.get("is_free_order"):
        return "Бесплатный тест"

    method = order.get("payment_method")
    if method == "manual_card":
        base = f"Оплата на карту • {order.get('price_rub', 0)} ₽"
        delay_human = _format_delay(order.get("payment_claim_delay_sec"))
        if delay_human:
            return f"{base} · delay {delay_human}"
        return base
    if method == "stars":
        amount = order.get("price_stars")
        return f"Telegram Stars • {amount} ⭐" if amount else "Telegram Stars"
    if method == "balance":
        spent = int(order.get("balance_used") or order.get("deliverables_count") or 0)
        return f"Списано с баланса • {spent} фото"
    if method == "payments_off":
        return "Тест без оплаты"
    return f"{order.get('price_rub', 0)} ₽"


def status_label(order: dict[str, Any]) -> str:
    mapping = {
        "awaiting_manual_claim": "Ждет ассистента",
        "manual_in_progress": "Вручную у ассистента",
        "ai_processing": "Генерируется",
        "awaiting_client_materials": "Ждет новые фото от клиента",
        "completed": "Готово",
        "failed": "Нужна ручная проверка",
        "expired": "Закрыт по времени",
    }
    return mapping.get(order.get("status"), "Новый")


def route_label(order: dict[str, Any]) -> str:
    mapping = {
        None: "Ожидание",
        "assistant": "Ассистент",
        "ai": "Gemini",
    }
    if order.get("status") == "awaiting_client_materials":
        return "Клиент обновляет фото"
    return mapping.get(order.get("result_mode"), "Ожидание")


def refs_label(references: list[dict[str, Any]]) -> str:
    files = sum(1 for item in references if item.get("type") in {"photo", "document"})
    links = sum(1 for item in references if item.get("type") == "link")
    parts: list[str] = []
    if files:
        parts.append(f"файлы: {files}")
    if links:
        parts.append(f"ссылки: {links}")
    return ", ".join(parts) if parts else "нет"


def feedback_label(order: dict[str, Any]) -> str:
    mapping = {
        "like": "понравилось",
        "dislike": "не понравилось",
    }
    return mapping.get(order.get("feedback"), "пока нет")


def pricing_kind_label(order: dict[str, Any]) -> str:
    kind = order.get("pricing_kind")
    if kind == "package":
        return "Пакет"
    if kind == "piece":
        return "Поштучно"
    if kind == "balance":
        return "Баланс"
    if order.get("tariff_code"):
        return "Пакет"
    return "Не выбран"


def pricing_label(order: dict[str, Any]) -> str:
    return (
        order.get("pricing_label")
        or order.get("tariff_badge")
        or order.get("tariff_title")
        or "Без выбранной цены"
    )


def balance_usage_label(order: dict[str, Any]) -> str | None:
    used = int(order.get("balance_used") or 0)
    after = order.get("balance_after_order")
    package_total = order.get("package_generation_count")
    if not used and package_total is None:
        return None

    parts: list[str] = []
    if package_total:
        parts.append(f"куплен пакет на {package_total}")
    if used:
        parts.append(f"в заказе {used}")
    if after is not None:
        parts.append(f"остаток {after}")
    return " • ".join(parts) if parts else None


def refundable_balance_amount(order: dict[str, Any]) -> int:
    used = int(order.get("balance_used") or 0)
    already_refunded = int(order.get("balance_refunded") or 0)
    available = max(used - results_sent_total(order) - already_refunded, 0)
    return min(results_remaining(order), available)


def crm_order_keyboard(order: dict[str, Any]) -> InlineKeyboardMarkup | None:
    order_id = order["order_id"]
    status = order.get("status")
    payment_status = order.get("payment_status")
    rows: list[list[InlineKeyboardButton]] = []

    # Verify-payment row — sits above everything when admin needs to act on a
    # screenshot the client uploaded. Only shown while the order is in the
    # "pending verify" state; clicking either button moves it forward.
    if payment_status == "paid_pending_verify":
        rows.append(
            [
                InlineKeyboardButton(text="✅ Подтвердить оплату", callback_data=f"crm:verifyok:{order_id}"),
                InlineKeyboardButton(text="❌ Отклонить чек",      callback_data=f"crm:verifyno:{order_id}"),
            ]
        )

    if status == "awaiting_manual_claim":
        rows.append(
            [
                InlineKeyboardButton(text="🙋 Взять вручную", callback_data=f"crm:claim:{order_id}"),
                InlineKeyboardButton(text="🤖 В AI сейчас", callback_data=f"crm:ai:{order_id}"),
            ]
        )
    elif status == "manual_in_progress":
        rows.append(
            [
                InlineKeyboardButton(text="🤖 Передать AI", callback_data=f"crm:ai:{order_id}"),
                InlineKeyboardButton(text="✅ Завершить", callback_data=f"crm:finish:{order_id}"),
            ]
        )
    elif status == "failed":
        rows.append(
            [
                InlineKeyboardButton(text="🙋 Забрать вручную", callback_data=f"crm:claim:{order_id}"),
                InlineKeyboardButton(text="🔁 Повторить AI", callback_data=f"crm:ai:{order_id}"),
            ]
        )
    elif status == "awaiting_client_materials":
        rows.append([InlineKeyboardButton(text="🔄 Вернуть в очередь", callback_data=f"crm:return:{order_id}")])

    if status not in {"completed", "expired"}:
        rows.append([InlineKeyboardButton(text="📷 Запросить новые фото", callback_data=f"crm:badrefs:{order_id}")])
        rows.append([InlineKeyboardButton(text="↩️ Вернуть", callback_data=f"crm:return:{order_id}")])
    if status != "expired":
        rows.append(
            [
                InlineKeyboardButton(text="🗑 Удалить", callback_data=f"crm:deleteconfirm:{order_id}"),
            ]
        )

    return InlineKeyboardMarkup(inline_keyboard=rows) if rows else None


# Telegram caption / message limit is 4096 chars. The card itself takes ~600
# chars of fixed structure, so we cap the inline prompt block well below that
# and offload the full prompt to a follow-up reply (see post_order_to_crm).
# Without this guard the new (Phase-1) identity-locked prompts overflow the
# message and `bot.send_message` raises MESSAGE_TOO_LONG — which used to bubble
# up unhandled and leave the user with a hung button + a debited balance.
_CRM_CARD_PROMPT_LIMIT = 1500
_CRM_CARD_WISHES_LIMIT = 600


def _truncate_for_card(text: str, limit: int) -> tuple[str, bool]:
    """Trim text to `limit` chars on a word boundary; return (text, was_cut)."""
    if len(text) <= limit:
        return text, False
    cut = text[:limit].rsplit(" ", 1)[0] or text[:limit]
    return cut + "…", True


def crm_order_text(order: dict[str, Any]) -> str:
    extra = order.get("wishes") or "без дополнительных пожеланий"
    remaining = results_remaining(order)
    sent = results_sent_total(order)
    raw_prompt = (order.get("prompt") or "").strip()
    raw_wishes = (extra or "").strip()
    prompt_short, prompt_truncated = _truncate_for_card(raw_prompt, _CRM_CARD_PROMPT_LIMIT)
    wishes_short, wishes_truncated = _truncate_for_card(raw_wishes, _CRM_CARD_WISHES_LIMIT)
    prompt_block = html.escape(prompt_short) or "нет"
    wishes_block = html.escape(wishes_short) or "нет"
    balance_line = balance_usage_label(order)
    payment_status = order.get("payment_status")
    payment_status_label = {
        "paid": "оплачено",
        "paid_pending_verify": "🔍 ждёт подтверждения чека",
        "paid_verified": "✅ оплата подтверждена",
        "payment_rejected": "❌ чек отклонён, попроси клиента переслать",
        "pending": "ожидает оплаты",
        "unpaid": "без платежа",
    }.get(payment_status, "без платежа")
    lines = [
        f"<b>Заказ {html.escape(order['order_id'])}</b>",
        f"🧭 Статус: <b>{html.escape(status_label(order))}</b>",
        f"⚙️ Маршрут: <b>{html.escape(route_label(order))}</b>",
        f"🖼 Осталось кадров: <b>{remaining}</b> из <b>{order.get('deliverables_count') or 1}</b>",
        f"📦 Уже отправлено: <b>{sent}</b>",
        "",
        "<b>Клиент</b>",
        f"Имя: {user_tag(order.get('first_name', 'Клиент'), order.get('username'))}",
        f"ID: <code>{order['user_id']}</code>",
        "",
        "<b>Съемка</b>",
        f"Тариф: <b>{html.escape(pricing_kind_label(order))} • {html.escape(pricing_label(order))}</b>",
        f"Оплата: <b>{html.escape(payment_label(order))}</b>",
        f"Платеж: <b>{html.escape(payment_status_label)}</b>",
        f"Стиль: <b>{html.escape(order['style_title'])}</b>",
        f"Материалы: {html.escape(refs_label(order.get('references', [])))}",
        f"Реакция: {html.escape(feedback_label(order))}",
    ]
    # Fast-tap warning: client pressed "Я оплатил" suspiciously fast — hint to
    # the assistant to double-check the transfer actually arrived.
    delay_sec_raw = order.get("payment_claim_delay_sec")
    if (
        order.get("payment_method") == "manual_card"
        and isinstance(delay_sec_raw, (int, float))
        and 0 <= float(delay_sec_raw) < 3
    ):
        lines.append(
            f"⚠️ <i>Delay {float(delay_sec_raw):.1f}с — возможна фейк-оплата, проверь поступление</i>"
        )
    if balance_line:
        lines.append(f"Баланс: <b>{html.escape(balance_line)}</b>")
    lines.extend(
        [
            "",
            "<b>Промпт</b>",
            f"<pre>{prompt_block}</pre>",
        ]
    )
    if prompt_truncated:
        lines.append("<i>↳ полный промпт — следующим сообщением-ответом ⤵</i>")
    lines.extend(
        [
            "<b>Пожелания</b>",
            f"<pre>{wishes_block}</pre>",
        ]
    )
    if wishes_truncated:
        lines.append("<i>↳ полный текст пожеланий — в ответе под карточкой ⤵</i>")
    lines.append("Подсказка: отвечай на карточку заказа или на вложение под ней.")

    return "\n".join(lines)


def _split_for_telegram(text: str, chunk_size: int = 3800) -> list[str]:
    """Split a long text into Telegram-safe chunks on whitespace boundaries."""
    if not text:
        return []
    if len(text) <= chunk_size:
        return [text]
    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= chunk_size:
            chunks.append(remaining)
            break
        head = remaining[:chunk_size]
        cut_at = head.rfind(" ")
        if cut_at < chunk_size // 2:  # avoid pathological tiny tails
            cut_at = chunk_size
        chunks.append(remaining[:cut_at])
        remaining = remaining[cut_at:].lstrip()
    return chunks


async def send_order_thread_note(bot: Bot, order: dict[str, Any], text: str) -> None:
    reply_to = order.get("crm_message_id")
    if not reply_to:
        return

    try:
        sent = await bot.send_message(
            settings.crm_chat_id,
            text,
            reply_to_message_id=reply_to,
        )
    except TelegramBadRequest:
        return

    await storage.append_order_thread_message(order["order_id"], sent.message_id)


async def safe_edit_order_card(bot: Bot, order: dict[str, Any]) -> None:
    crm_message_id = order.get("crm_message_id")
    if not crm_message_id:
        return

    try:
        await bot.edit_message_text(
            chat_id=settings.crm_chat_id,
            message_id=crm_message_id,
            text=crm_order_text(order),
            reply_markup=crm_order_keyboard(order),
        )
    except TelegramBadRequest:
        return


async def post_order_to_crm(bot: Bot, order: dict[str, Any]) -> dict[str, Any]:
    card = await bot.send_message(
        settings.crm_chat_id,
        crm_order_text(order),
        reply_markup=crm_order_keyboard(order),
    )
    order = await storage.update_order(order["order_id"], crm_message_id=card.message_id) or order
    await storage.append_order_thread_message(order["order_id"], card.message_id)

    # If the card had to truncate the prompt or wishes (Phase-1 prompts grew
    # past ~1.5k chars), forward the full text as one or more reply messages.
    raw_prompt = (order.get("prompt") or "").strip()
    raw_wishes = (order.get("wishes") or "").strip()
    if len(raw_prompt) > _CRM_CARD_PROMPT_LIMIT:
        for idx, chunk in enumerate(_split_for_telegram(raw_prompt), start=1):
            try:
                follow = await bot.send_message(
                    settings.crm_chat_id,
                    f"<b>📜 Полный промпт (часть {idx})</b>\n<pre>{html.escape(chunk)}</pre>",
                    reply_to_message_id=card.message_id,
                )
                await storage.append_order_thread_message(order["order_id"], follow.message_id)
            except TelegramBadRequest as exc:
                logger.warning("Failed to send full prompt chunk %d for %s: %s", idx, order["order_id"], exc)
                break
    if len(raw_wishes) > _CRM_CARD_WISHES_LIMIT:
        for idx, chunk in enumerate(_split_for_telegram(raw_wishes), start=1):
            try:
                follow = await bot.send_message(
                    settings.crm_chat_id,
                    f"<b>💬 Полный текст пожеланий (часть {idx})</b>\n<pre>{html.escape(chunk)}</pre>",
                    reply_to_message_id=card.message_id,
                )
                await storage.append_order_thread_message(order["order_id"], follow.message_id)
            except TelegramBadRequest as exc:
                logger.warning("Failed to send wishes chunk %d for %s: %s", idx, order["order_id"], exc)
                break

    for index, item in enumerate(order.get("references", []), start=1):
        if item.get("type") in {"photo", "document"} and item.get("message_id"):
            try:
                copied = await bot.copy_message(
                    chat_id=settings.crm_chat_id,
                    from_chat_id=order["user_id"],
                    message_id=item["message_id"],
                    reply_to_message_id=card.message_id,
                )
                await storage.append_order_thread_message(order["order_id"], copied.message_id)
            except TelegramBadRequest:
                pass
        elif item.get("type") == "link":
            sent = await bot.send_message(
                settings.crm_chat_id,
                f"Ссылка {index}: {item['url']}",
                reply_to_message_id=card.message_id,
                disable_web_page_preview=True,
            )
            await storage.append_order_thread_message(order["order_id"], sent.message_id)

    return await storage.get_order(order["order_id"]) or order


def feedback_keyboard(order_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="❤️ Понравилось", callback_data=f"feedback:{order_id}:like"),
                InlineKeyboardButton(text="🤌 Не зашло", callback_data=f"feedback:{order_id}:dislike"),
            ]
        ]
    )


async def send_feedback_prompt(bot: Bot, order: dict[str, Any]) -> None:
    if order.get("feedback_prompt_sent"):
        return

    prompt = await bot.send_message(
        order["user_id"],
        "Как тебе результат?",
        reply_markup=feedback_keyboard(order["order_id"]),
    )
    await storage.update_order(
        order["order_id"],
        feedback_prompt_sent=True,
        feedback_message_id=prompt.message_id,
    )


def cancel_route(order_id: str) -> None:
    task = ROUTE_TASKS.pop(order_id, None)
    if task and not task.done():
        task.cancel()


def cancel_style_consult(consult_id: str) -> None:
    task = CONSULT_TASKS.pop(consult_id, None)
    if task and not task.done():
        task.cancel()


async def pulse_action(bot: Bot, chat_id: int, action: ChatAction) -> None:
    try:
        while True:
            await bot.send_chat_action(chat_id, action)
            await asyncio.sleep(4)
    except asyncio.CancelledError:
        return


async def _download_reference(bot: Bot, item: dict[str, Any]) -> dict[str, Any] | None:
    if item.get("type") == "link" and item.get("url"):
        return None

    file_id = item.get("file_id")
    if not file_id:
        return None

    try:
        file = await bot.get_file(file_id)
        binary = await bot.download_file(file.file_path)
    except TelegramBadRequest:
        return None

    if not isinstance(binary, io.BytesIO):
        return None

    mime_type = item.get("mime_type")
    if not mime_type:
        mime_type = "image/png" if item.get("type") == "document" else "image/jpeg"

    return {"mime_type": mime_type, "data": binary.getvalue()}


async def _build_gemini_references(bot: Bot, references: list[dict[str, Any]]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for item in references:
        payload = await _download_reference(bot, item)
        if payload:
            result.append(payload)
    return result


async def _active_manual_order() -> dict[str, Any] | None:
    state = await storage.get_state()
    current_manual_id = state.get("manual_order_id")
    if not current_manual_id:
        return None

    order = await storage.get_order(current_manual_id)
    if not order:
        await storage.set_state(manual_order_id=None)
        return None

    if order.get("status") != "manual_in_progress" or results_remaining(order) <= 0:
        await storage.set_state(manual_order_id=None)
        return None

    return order


async def _send_image_result(bot: Bot, order: dict[str, Any], image_bytes: bytes, mime_type: str, index: int) -> dict[str, Any]:
    extension = "jpg" if "jpeg" in mime_type else "png"
    caption = f"📸 Кадр {index} из {order['deliverables_count']} • {order['order_id']}"

    await bot.send_photo(
        order["user_id"],
        photo=BufferedInputFile(image_bytes, filename=f"{order['order_id']}_{index}.{extension}"),
        caption=caption,
    )
    try:
        sent = await bot.send_photo(
            settings.crm_chat_id,
            photo=BufferedInputFile(image_bytes, filename=f"{order['order_id']}_{index}.{extension}"),
            caption=f"⚡ AI-кадр {index}/{order['deliverables_count']} • {order['order_id']}",
            reply_to_message_id=order.get("crm_message_id"),
        )
        await storage.append_order_thread_message(order["order_id"], sent.message_id)
    except TelegramBadRequest:
        pass

    order = await storage.update_order(
        order["order_id"],
        ai_results_sent=int(order.get("ai_results_sent") or 0) + 1,
        results_sent=results_sent_total(order) + 1,
        result_mode="ai",
    ) or order
    await safe_edit_order_card(bot, order)
    return order


async def _refund_unused_balance(order: dict[str, Any]) -> tuple[dict[str, Any], int]:
    refundable = refundable_balance_amount(order)
    if refundable <= 0:
        return order, 0

    balance_after = await storage.adjust_user_balance(
        order["user_id"],
        refundable,
        first_name=order.get("first_name"),
        username=order.get("username"),
    )
    updated = await storage.update_order(
        order["order_id"],
        balance_refunded=int(order.get("balance_refunded") or 0) + refundable,
        balance_after_order=balance_after,
    )
    return updated or order, refundable


async def _complete_order(bot: Bot, order: dict[str, Any], *, via: str) -> dict[str, Any]:
    if order.get("status") == "completed":
        return order

    active_manual = await _active_manual_order()
    if active_manual and active_manual["order_id"] == order["order_id"]:
        await storage.set_state(manual_order_id=None)

    order, refunded = await _refund_unused_balance(order)

    order = await storage.update_order(
        order["order_id"],
        status="completed",
        result_mode=via,
        closed_reason="done",
    ) or order
    await safe_edit_order_card(bot, order)
    closing_text = (
        f"✅ Съёмка <b>{order['order_id']}</b> завершена!\n\nХочешь новый образ? Просто нажми /start 🎨"
        if refunded <= 0
        else (
            f"✅ Съёмка <b>{order['order_id']}</b> завершена!\n\n"
            f"💰 Вернул {refunded} неиспользованных фото на баланс — запусти их в любой момент через /start"
        )
    )
    await bot.send_message(order["user_id"], closing_text)
    await send_feedback_prompt(bot, order)
    return order


def _gemini_disabled_models_from_state(state: dict[str, Any]) -> set[str]:
    """Return concrete model ids that are OFF per CRM Generation-panel toggles."""
    disabled: set[str] = set()
    if not state.get("nano2_enabled", True):
        disabled.add("gemini-3.1-flash-image-preview")
    if not state.get("nano_pro_enabled", True):
        disabled.add("gemini-3-pro-image-preview")
    if not state.get("nano_classic_enabled", True):
        disabled.add("gemini-2.5-flash-image")
    return disabled


async def send_to_ai(
    bot: Bot,
    order_id: str,
    reason: str,
    *,
    model_preference: str | None = None,
) -> dict[str, Any] | None:
    active_manual = await _active_manual_order()
    if active_manual and active_manual["order_id"] == order_id:
        await storage.set_state(manual_order_id=None)

    order = await storage.get_order(order_id)
    if not order or order.get("status") in {"completed", "expired"}:
        return order
    if order.get("status") == "failed" and reason != "manual_force":
        return order

    runtime_state = await storage.get_state()

    # Master kill-switch: if "Вся генерация OFF" is flipped in the Generation
    # panel, keep the order manual regardless of the route that tried to send
    # it to AI (timeout OR force). The force path is still respected for
    # explicit assistant intent — otherwise the toggle would be useless.
    if not runtime_state.get("gemini_generation_enabled", True) and reason != "manual_force":
        order = await storage.update_order(
            order_id,
            status="awaiting_manual_claim",
            result_mode="assistant",
            route_reason="gemini_globally_disabled",
        ) or order
        await safe_edit_order_card(bot, order)
        return order

    # Block Gemini for free test orders when flag is set (force neural-net only via assistant)
    if order.get("is_free_order") and runtime_state.get("gemini_free_test_disabled") and reason != "manual_force":
        order = await storage.update_order(
            order_id,
            status="awaiting_manual_claim",
            result_mode="assistant",
            route_reason="gemini_blocked_free_test",
        ) or order
        await safe_edit_order_card(bot, order)
        return order

    already_ai = order.get("status") == "ai_processing" and order.get("result_mode") == "ai"

    order = await storage.update_order(
        order_id,
        status="ai_processing",
        result_mode="ai",
        route_reason=reason,
        manual_by_user_id=None,
        manual_by_name=None,
    ) or order
    await safe_edit_order_card(bot, order)

    if not already_ai:
        await bot.send_message(
            order["user_id"],
            f"⚡ Съёмка <b>{order_id}</b> в работе — AI генерирует кадры.\nКак только будут готовы, пришлю сюда.",
        )

    references = await _build_gemini_references(bot, order.get("references", []))
    disabled_models = _gemini_disabled_models_from_state(runtime_state)
    effective_preference = model_preference or runtime_state.get("gemini_preferred_alias")

    while True:
        latest_order = await storage.get_order(order_id)
        if not latest_order or latest_order.get("status") != "ai_processing":
            return latest_order
        if results_remaining(latest_order) <= 0:
            return await _complete_order(bot, latest_order, via="ai")

        pulse = asyncio.create_task(pulse_action(bot, latest_order["user_id"], ChatAction.UPLOAD_PHOTO))
        try:
            result = await gemini_client.generate(
                latest_order["prompt"],
                references,
                model_preference=effective_preference,
                disabled_models=disabled_models,
            )
        finally:
            pulse.cancel()

        latest_order = await storage.get_order(order_id)
        if not latest_order or latest_order.get("status") != "ai_processing":
            return latest_order

        if not result.ok or not result.image_bytes:
            failed_order = await storage.update_order(
                order_id,
                status="failed",
                result_mode="assistant",
                closed_reason="ai_fallback",
                error=result.error or "gemini_generation_failed",
            ) or latest_order
            await safe_edit_order_card(bot, failed_order)
            await bot.send_message(
                failed_order["user_id"],
                "🔧 По этому заказу подключаю ручную доработку для лучшего результата."
                " Это займёт чуть больше времени, но качество будет выше."
                " Если понадобятся новые фото — напишу.",
            )
            return failed_order

        next_index = results_sent_total(latest_order) + 1
        order = await _send_image_result(
            bot,
            latest_order,
            result.image_bytes,
            result.mime_type,
            next_index,
        )


async def _wait_then_route(bot: Bot, order_id: str) -> None:
    order = await storage.get_order(order_id)
    if not order:
        return

    pulse = asyncio.create_task(pulse_action(bot, order["user_id"], ChatAction.TYPING))
    try:
        await asyncio.sleep(settings.wait_seconds)
    except asyncio.CancelledError:
        pulse.cancel()
        return
    finally:
        pulse.cancel()
        ROUTE_TASKS.pop(order_id, None)

    fresh = await storage.get_order(order_id)
    if not fresh or fresh.get("status") != "awaiting_manual_claim":
        return

    await send_to_ai(bot, order_id, reason="manual_timeout")


async def start_routing(bot: Bot, order_id: str) -> None:
    cancel_route(order_id)
    order = await storage.get_order(order_id)
    if not order:
        return

    # Hold the order until admin confirms the receipt screenshot. ``start_routing``
    # is re-invoked from the CRM "✅ Подтвердить оплату" handler once the payment
    # is verified, at which point ``payment_status`` flips to ``paid_verified``.
    if order.get("payment_status") == "paid_pending_verify":
        return

    active_manual = await _active_manual_order()
    if order.get("status") == "awaiting_manual_claim" and not active_manual:
        ROUTE_TASKS[order_id] = asyncio.create_task(_wait_then_route(bot, order_id))
        return

    spawn_bg_task(
        send_to_ai(bot, order_id, reason="assistant_busy_or_offline"),
        name=f"send_to_ai:{order_id}",
    )


async def _release_manual_order(bot: Bot, order: dict[str, Any], *, reason: str) -> dict[str, Any]:
    released = await storage.update_order(
        order["order_id"],
        status="awaiting_manual_claim",
        result_mode=None,
        manual_by_user_id=None,
        manual_by_name=None,
    ) or order
    await safe_edit_order_card(bot, released)
    await send_order_thread_note(
        bot,
        released,
        f"Ручной слот освобожден. Заказ {released['order_id']} возвращен в очередь.",
    )
    if reason == "switch":
        await start_routing(bot, released["order_id"])
    return released


async def return_order_to_queue(bot: Bot, order_id: str, *, reason: str = "manual_return") -> dict[str, Any] | None:
    order = await storage.get_order(order_id)
    if not order or order.get("status") in {"completed", "expired"}:
        return order

    active_manual = await _active_manual_order()
    if active_manual and active_manual["order_id"] == order_id:
        await storage.set_state(manual_order_id=None)

    released = await storage.update_order(
        order_id,
        status="awaiting_manual_claim",
        result_mode=None,
        route_reason=reason,
        manual_by_user_id=None,
        manual_by_name=None,
    ) or order
    await safe_edit_order_card(bot, released)
    await send_order_thread_note(bot, released, f"Заказ {order_id} возвращен в очередь.")
    await start_routing(bot, order_id)
    return released


async def request_new_references(bot: Bot, order_id: str) -> dict[str, Any] | None:
    order = await storage.get_order(order_id)
    if not order or order.get("status") in {"completed", "expired"}:
        return order

    cancel_route(order_id)
    active_manual = await _active_manual_order()
    if active_manual and active_manual["order_id"] == order_id:
        await storage.set_state(manual_order_id=None)

    updated = await storage.update_order(
        order_id,
        status="awaiting_client_materials",
        result_mode=None,
        awaiting_reference_replacement=True,
        pending_reference_replacement=[],
        manual_by_user_id=None,
        manual_by_name=None,
    ) or order
    await safe_edit_order_card(bot, updated)
    await bot.send_message(
        updated["user_id"],
        (
            f"📷 По заказу <b>{order_id}</b> нужны новые фото.\n\n"
            "Пришли 1–3 чётких фото без фильтров и сжатия.\n"
            "Когда закончишь — отправь /ready, и я продолжу работу."
        ),
    )
    await send_order_thread_note(bot, updated, f"Клиенту отправлен запрос на новые фото по {order_id}.")
    return updated


async def claim_order(
    bot: Bot,
    order_id: str,
    staff_user_id: int,
    staff_name: str,
    *,
    force_switch: bool = False,
) -> dict[str, Any] | None:
    order = await storage.get_order(order_id)
    if not order or order.get("status") in {"completed", "expired"}:
        return None
    already_manual = order.get("status") == "manual_in_progress" and order.get("result_mode") == "assistant"

    current_manual = await _active_manual_order()
    if current_manual and current_manual["order_id"] != order_id:
        if not force_switch:
            return current_manual
        await _release_manual_order(bot, current_manual, reason="switch")

    cancel_route(order_id)
    await storage.set_state(manual_order_id=order_id)

    order = await storage.update_order(
        order_id,
        status="manual_in_progress",
        result_mode="assistant",
        manual_by_user_id=staff_user_id,
        manual_by_name=staff_name,
    ) or order
    await safe_edit_order_card(bot, order)

    if not already_manual:
        await bot.send_message(
            order["user_id"],
            f"🎨 Заказ <b>{order_id}</b> взят в работу.\nКак только серия будет готова — отправлю сюда.",
        )
    return order


async def claim_order_for_delivery(
    bot: Bot,
    order: dict[str, Any],
    *,
    staff_user_id: int,
    staff_name: str,
    force_switch: bool = False,
) -> tuple[dict[str, Any] | None, str | None]:
    if order.get("status") in {"completed", "expired"}:
        return None, f"Заказ {order['order_id']} уже закрыт."

    current_manual = await _active_manual_order()
    if current_manual and current_manual["order_id"] != order["order_id"]:
        if not force_switch:
            return None, (
                f"Сейчас в ручной работе {current_manual['order_id']}. "
                "Чтобы не смешать результаты, сначала заверши его или открой нужный заказ точным reply на его карточку."
            )
        await _release_manual_order(bot, current_manual, reason="switch")

    if order.get("status") != "manual_in_progress":
        claimed = await claim_order(
            bot,
            order_id=order["order_id"],
            staff_user_id=staff_user_id,
            staff_name=staff_name,
            force_switch=force_switch,
        )
        if not claimed or claimed["order_id"] != order["order_id"]:
            return None, f"Не удалось перевести {order['order_id']} в ручную работу."
        order = claimed

    return order, None


async def forward_manual_result(bot: Bot, order: dict[str, Any], crm_message_id: int) -> dict[str, Any]:
    next_index = results_sent_total(order) + 1
    if next_index == 1:
        await bot.send_message(order["user_id"], f"🎉 Результат по заказу <b>{order['order_id']}</b> готов! Отправляю:")

    await bot.copy_message(
        chat_id=order["user_id"],
        from_chat_id=settings.crm_chat_id,
        message_id=crm_message_id,
    )
    order = await storage.update_order(
        order["order_id"],
        manual_results_sent=int(order.get("manual_results_sent") or 0) + 1,
        results_sent=results_sent_total(order) + 1,
        result_mode="assistant",
    ) or order
    await safe_edit_order_card(bot, order)

    if results_remaining(order) <= 0:
        return await _complete_order(bot, order, via="assistant")

    return order


async def finish_manual_order(bot: Bot, order_id: str) -> dict[str, Any] | None:
    order = await storage.get_order(order_id)
    if not order:
        return None
    return await _complete_order(bot, order, via="assistant")


async def force_close_order(
    bot: Bot,
    order_id: str,
    reason: str,
    *,
    suppress_user_notice: bool = False,
) -> dict[str, Any] | None:
    """Close an order out-of-band (admin force-close OR stale-order timeout).

    ``suppress_user_notice`` exists so callers that want to send their own,
    richer combined message can opt out of the generic refund notice — used
    by :func:`_expire_stale_order` to avoid the double-notification stack
    ("Заказ X остановлен" + "Съёмка приостановлена") clients used to
    receive back-to-back on timeout.
    """
    order = await storage.get_order(order_id)
    if not order:
        return None

    cancel_route(order_id)
    active_manual = await _active_manual_order()
    if active_manual and active_manual["order_id"] == order_id:
        await storage.set_state(manual_order_id=None)

    order, refunded = await _refund_unused_balance(order)

    order = await storage.update_order(
        order_id,
        status="expired",
        closed_reason=reason,
    ) or order
    await safe_edit_order_card(bot, order)
    if refunded > 0 and not suppress_user_notice:
        with contextlib.suppress(TelegramBadRequest):
            await bot.send_message(
                order["user_id"],
                f"💤 Съёмка <b>{order_id}</b> ушла на паузу — "
                f"{refunded} фото уже на твоём балансе, никуда не пропадут. "
                f"Когда будешь готов вернуться — нажми /start.",
            )
    return order


async def delete_order_and_notify(bot: Bot, order_id: str) -> dict[str, Any] | None:
    cancel_route(order_id)
    order = await storage.get_order(order_id)
    if not order:
        return None
    if order.get("status") != "completed":
        order, _ = await _refund_unused_balance(order)
    deleted = await storage.delete_order(order_id)
    if not deleted:
        return None
    try:
        await bot.send_message(settings.crm_chat_id, f"Заказ {order_id} удален из истории.")
    except TelegramBadRequest:
        pass
    return deleted


def suggested_style_keyboard(style_codes: tuple[str, str, str]) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text=STYLE_BY_CODE[code].title, callback_data=f"style:{code}")]
        for code in style_codes
        if code in STYLE_BY_CODE
    ]
    rows.append([InlineKeyboardButton(text="✍️ Свой сценарий", callback_data="flow:custom")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _auto_style_set() -> tuple[str, str, str]:
    return tuple(random.sample(list(POPULAR_STYLE_CODES), k=3))  # type: ignore[return-value]


def _consult_wait_seconds(assistant_online: bool) -> int:
    if assistant_online:
        return max(20, min(45, settings.wait_seconds))
    return 12


def consult_status_label(consultation: dict[str, Any]) -> str:
    mapping = {
        "awaiting_assistant": "Ждет подбора",
        "suggested": "Подбор отправлен",
        "closed": "Стиль выбран",
    }
    return mapping.get(consultation.get("status"), "Новый")


def _consult_source_label(consultation: dict[str, Any]) -> str:
    mapping = {
        "assistant": "ассистент",
        "auto": "автоподбор",
        None: "еще не отправляли",
    }
    return mapping.get(consultation.get("source"), "еще не отправляли")


def consult_keyboard(consultation: dict[str, Any]) -> InlineKeyboardMarkup:
    selected = set(consultation.get("selected_style_codes") or [])
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = []

    for style in STYLE_CARDS:
        prefix = "✅ " if style.code in selected else ""
        row.append(
            InlineKeyboardButton(
                text=f"{prefix}{style.title}",
                callback_data=f"crm:consultpick:{consultation['consult_id']}:{style.code}",
            )
        )
        if len(row) == 2:
            rows.append(row)
            row = []

    if row:
        rows.append(row)

    rows.append(
        [
            InlineKeyboardButton(text="🧹 Очистить", callback_data=f"crm:consultclear:{consultation['consult_id']}"),
            InlineKeyboardButton(text="📤 Отправить 3 стиля", callback_data=f"crm:consultsend:{consultation['consult_id']}"),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def consult_text(consultation: dict[str, Any]) -> str:
    selected_codes = consultation.get("selected_style_codes") or []
    suggested_codes = consultation.get("suggested_style_codes") or []
    selected = ", ".join(STYLE_BY_CODE[code].title for code in selected_codes if code in STYLE_BY_CODE) or "пока не выбраны"
    suggested = ", ".join(STYLE_BY_CODE[code].title for code in suggested_codes if code in STYLE_BY_CODE) or "пока нет"
    return (
        f"<b>Подбор стиля {html.escape(consultation['consult_id'])}</b>\n"
        f"Статус: <b>{html.escape(consult_status_label(consultation))}</b>\n"
        f"Источник: <b>{html.escape(_consult_source_label(consultation))}</b>\n"
        f"Выбрано ассистентом: <b>{html.escape(selected)}</b>\n"
        f"Отправлено клиенту: <b>{html.escape(suggested)}</b>\n\n"
        f"Клиент: {user_tag(consultation.get('first_name', 'Клиент'), consultation.get('username'))}\n"
        f"ID: <code>{consultation['user_id']}</code>\n\n"
        "Выбери 3 подходящих стиля кнопками ниже и нажми «Отправить 3 стиля»."
    )


async def safe_edit_consult_card(bot: Bot, consultation: dict[str, Any]) -> None:
    crm_message_id = consultation.get("crm_message_id")
    if not crm_message_id:
        return

    try:
        await bot.edit_message_text(
            chat_id=settings.crm_chat_id,
            message_id=crm_message_id,
            text=consult_text(consultation),
            reply_markup=consult_keyboard(consultation),
        )
    except TelegramBadRequest:
        return


async def post_style_consult_to_crm(bot: Bot, consultation: dict[str, Any]) -> dict[str, Any]:
    card = await bot.send_message(
        settings.crm_chat_id,
        consult_text(consultation),
        reply_markup=consult_keyboard(consultation),
    )
    consultation = await storage.update_consultation(consultation["consult_id"], crm_message_id=card.message_id) or consultation

    reference = consultation.get("reference")
    if not reference:
        return consultation

    if reference.get("type") in {"photo", "document"} and reference.get("message_id"):
        try:
            await bot.copy_message(
                chat_id=settings.crm_chat_id,
                from_chat_id=consultation["user_id"],
                message_id=reference["message_id"],
                reply_to_message_id=card.message_id,
            )
        except TelegramBadRequest:
            pass
    elif reference.get("type") == "link":
        await bot.send_message(
            settings.crm_chat_id,
            f"Ссылка клиента: {reference['url']}",
            reply_to_message_id=card.message_id,
            disable_web_page_preview=True,
        )

    return consultation


async def toggle_consult_style(bot: Bot, consult_id: str, style_code: str) -> tuple[dict[str, Any] | None, str | None]:
    consultation = await storage.get_consultation(consult_id)
    if not consultation:
        return None, "Подбор не найден."
    if style_code not in STYLE_BY_CODE:
        return None, "Стиль не найден."

    selected = list(consultation.get("selected_style_codes") or [])
    if style_code in selected:
        selected.remove(style_code)
    else:
        if len(selected) >= 3:
            return consultation, "Можно выбрать максимум 3 стиля."
        selected.append(style_code)

    consultation = await storage.update_consultation(consult_id, selected_style_codes=selected) or consultation
    await safe_edit_consult_card(bot, consultation)
    return consultation, None


async def clear_consult_styles(bot: Bot, consult_id: str) -> dict[str, Any] | None:
    consultation = await storage.update_consultation(consult_id, selected_style_codes=[])
    if not consultation:
        return None
    await safe_edit_consult_card(bot, consultation)
    return consultation


async def send_style_suggestions(
    bot: Bot,
    consult_id: str,
    source: str,
    staff_name: str | None = None,
    selected_codes: tuple[str, str, str] | None = None,
) -> dict[str, Any] | None:
    cancel_style_consult(consult_id)
    consultation = await storage.get_consultation(consult_id)
    if not consultation:
        return None

    style_codes = selected_codes or tuple(consultation.get("selected_style_codes") or ()) or _auto_style_set()
    if len(style_codes) != 3:
        return None

    lines = [
        "🎨 <b>Подобрал стили под твоё фото:</b>",
        "",
    ]
    for code in style_codes:
        style = STYLE_BY_CODE.get(code)
        if style:
            emoji = style.emoji if hasattr(style, 'emoji') and style.emoji else '▸'
            lines.append(f"{emoji} <b>{html.escape(style.title)}</b> — {html.escape(style.short_description)}")
    lines.extend(
        [
            "",
            "Выбери то, что нравится больше всего 👇",
        ]
    )
    text = "\n".join(lines)

    suggestion_message = await bot.send_message(
        consultation["user_id"],
        text,
        reply_markup=suggested_style_keyboard(style_codes),  # type: ignore[arg-type]
    )

    consultation = await storage.update_consultation(
        consult_id,
        status="suggested",
        source=source,
        suggested_style_codes=list(style_codes),
        suggestion_message_id=suggestion_message.message_id,
        staff_name=staff_name,
    ) or consultation
    await safe_edit_consult_card(bot, consultation)
    return consultation


async def mark_consultation_closed(consult_id: str, selected_style_code: str) -> dict[str, Any] | None:
    return await storage.update_consultation(
        consult_id,
        status="closed",
        selected_style_code=selected_style_code,
    )


async def _wait_then_autosuggest(bot: Bot, consult_id: str) -> None:
    consultation = await storage.get_consultation(consult_id)
    if not consultation:
        return

    state = await storage.get_state()
    wait_seconds = _consult_wait_seconds(bool(state.get("assistant_online")))
    try:
        await asyncio.sleep(wait_seconds)
    except asyncio.CancelledError:
        return
    finally:
        CONSULT_TASKS.pop(consult_id, None)

    fresh = await storage.get_consultation(consult_id)
    if not fresh or fresh.get("status") != "awaiting_assistant":
        return

    await send_style_suggestions(
        bot,
        consult_id=consult_id,
        source="auto",
        selected_codes=_auto_style_set(),
    )


async def start_style_consult_routing(bot: Bot, consult_id: str) -> None:
    cancel_style_consult(consult_id)
    consultation = await storage.get_consultation(consult_id)
    if not consultation:
        return

    CONSULT_TASKS[consult_id] = asyncio.create_task(_wait_then_autosuggest(bot, consult_id))


async def _expire_stale_order(bot: Bot, order: dict[str, Any]) -> None:
    # Compute the refund up-front so we can craft a single warm message
    # instead of two robotic back-to-back ones ("Заказ остановлен" +
    # "Съёмка приостановлена") that clients used to see on timeout.
    pending_refund = refundable_balance_amount(order)
    expired = await force_close_order(
        bot,
        order["order_id"],
        reason="timeout",
        suppress_user_notice=True,
    )
    if not expired:
        return
    refund_line = (
        f"\n💰 {pending_refund} фото уже на твоём балансе — никуда не пропадут."
        if pending_refund > 0
        else ""
    )
    try:
        await bot.send_message(
            expired["user_id"],
            f"☕ Никуда не торопимся.\n"
            f"Съёмка <b>{expired['order_id']}</b> ушла на паузу — "
            f"давно не было активности.{refund_line}\n\n"
            f"Когда соберёшься продолжать — просто нажми /start, "
            f"подберём стиль заново.",
        )
    except TelegramBadRequest:
        pass


async def _purge_old_order(order_id: str) -> None:
    cancel_route(order_id)
    await storage.delete_order(order_id)


@dataclass(frozen=True)
class SweepStats:
    """Result of a single ``sweep_orders`` pass.

    ``finished_at`` is ``time.time()`` (UNIX seconds) so both manual and
    background-loop callers can show a "last run … sec ago" hint.
    """
    scanned: int
    expired: int
    purged: int
    skipped_no_ts: int
    duration_ms: int
    finished_at: float

    @property
    def changed(self) -> int:
        return self.expired + self.purged


# Last successful ``sweep_orders`` result. Updated by both the background
# housekeeping loop and the manual /crm "🧹 Проверить таймауты" trigger,
# so the panel can surface freshness info without a second sweep.
LAST_SWEEP_STATS: SweepStats | None = None


async def sweep_orders(bot: Bot) -> SweepStats:
    """Expire stale and purge ancient orders. Returns counters for the run.

    Old behavior was ``-> None``; now we return ``SweepStats`` so the CRM
    panel can show what actually happened on this pass instead of a silent
    no-op. The returned dataclass is frozen — safe to share between threads.
    """
    global LAST_SWEEP_STATS
    started = time.time()
    snapshot = await storage.get_orders_snapshot()
    now = _now_utc()
    close_before = now - timedelta(minutes=settings.order_close_minutes)
    purge_before = None
    if settings.order_purge_minutes > 0:
        purge_before = now - timedelta(minutes=settings.order_purge_minutes)

    expired = 0
    purged = 0
    skipped = 0
    for order in snapshot:
        updated_at = _parse_dt(order.get("updated_at")) or _parse_dt(order.get("created_at"))
        if not updated_at:
            skipped += 1
            continue

        status = order.get("status")
        if status in {"awaiting_manual_claim", "manual_in_progress", "ai_processing", "failed"} and updated_at <= close_before:
            await _expire_stale_order(bot, order)
            expired += 1
            continue

        if purge_before and status in {"completed", "expired"} and updated_at <= purge_before:
            await _purge_old_order(order["order_id"])
            purged += 1

    duration_ms = int((time.time() - started) * 1000)
    stats = SweepStats(
        scanned=len(snapshot),
        expired=expired,
        purged=purged,
        skipped_no_ts=skipped,
        duration_ms=duration_ms,
        finished_at=time.time(),
    )
    LAST_SWEEP_STATS = stats
    return stats


async def _housekeeping_loop(bot: Bot) -> None:
    try:
        while True:
            await sweep_orders(bot)
            await asyncio.sleep(settings.housekeeping_interval_sec)
    except asyncio.CancelledError:
        return


def start_housekeeping(bot: Bot) -> None:
    global HOUSEKEEPING_TASK
    if HOUSEKEEPING_TASK and not HOUSEKEEPING_TASK.done():
        return
    HOUSEKEEPING_TASK = asyncio.create_task(_housekeeping_loop(bot))
