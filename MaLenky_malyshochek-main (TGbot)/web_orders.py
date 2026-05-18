"""
Lightweight aiohttp web server that accepts orders from the website
and forwards them to the Telegram CRM chat.

Perfect-parity flow:
  Website → POST /api/orders         (create order, get order_key)
  Website → POST /api/orders/photos  (multipart upload of client's photos)
  Website → GET  /api/orders/{k}/result  (long-poll for assistant/AI reply)

CRM side:
  • CRM-card is a photo-media-group (if photos present) with caption describing order.
  • Assistant replies to the card with a photo → delivered to website client via result poll.
  • Assistant replies with text → delivered as comment.

Runs alongside the bot on a single port (Railway PORT env).
"""

from __future__ import annotations

import asyncio
import base64 as _b64
import collections
import html
import json
import logging
import time
from io import BytesIO
from typing import Any
from uuid import uuid4

import data.family_scenarios  # noqa: F401
import data.funny_scenarios  # noqa: F401

# Import holiday-style modules for registry side effects. Website orders can
# send only the picked scenario code; the backend then resolves the full,
# non-truncated prompt from the same source as the Telegram bot.
import data.russia_day_scenarios  # noqa: F401
from aiogram.types import (
    BufferedInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    InputMediaPhoto,
)
from aiohttp import web
from config import settings
from data.holiday_scenarios import get_holiday_scenario
from data.refinements import (
    PRESET_BY_CODE,
    REFINEMENT_PRESETS,
    build_refinement_prompt,
)
from data.styles import LEGACY_STYLE_ALIASES, STYLE_BY_CODE, STYLE_CARDS
from data.tariffs import PACKAGE_CARDS, PIECE_CARDS
from Utils.constants import MAX_UPLOAD_BYTES
from Utils.storage import storage

logger = logging.getLogger(__name__)

CARD_NUMBER = settings.card_payment_number or "2202208322033490"
CARD_RECIPIENT = settings.card_payment_recipient or "Darya G."


def _resolve_style_code(code: str) -> str:
    """Map deprecated style codes to their current replacement."""
    return LEGACY_STYLE_ALIASES.get(code, code)


def _build_web_style_prompt(order: dict[str, Any]) -> str:
    """Build a copyable style prompt for the CRM assistant.

    Priority: prompt_override (scenario-specific seed from website)
              > catalog prompt_seed for the style_code
              > style_description (UI label, fallback)
    """
    code = _resolve_style_code(order.get("style_code") or "")
    style = STYLE_BY_CODE.get(code)
    parts: list[str] = []
    wishes = (order.get("wishes") or "").strip()

    scenario_code = (order.get("holiday_scenario") or "").strip()
    variant_key = (order.get("holiday_variant") or "").strip() or None
    scenario = get_holiday_scenario(code, scenario_code) if scenario_code else None

    prompt_override = (order.get("prompt_override") or "").strip()
    if scenario:
        # Prefer the bot-side registry prompt over website prompt_override:
        # it avoids JS/Python prompt drift and bypasses the 3000-char safety
        # cap on arbitrary website payloads.
        seed = scenario.prompt_for_variant(variant_key)
    elif prompt_override:
        seed = prompt_override
    elif style:
        seed = style.prompt_seed
    elif order.get("style_description"):
        seed = order["style_description"]
    else:
        seed = ""

    if seed:
        parts.append(seed)

    if wishes:
        parts.append(f"Additional wishes: {wishes}")
    parts.append(
        "Preserve identity, realistic skin texture, premium photo quality, clean facial proportions."
    )
    return ". ".join(parts)


# ═══════════════════════════════════════════════════════════════
# Rate limiter — sliding window per IP
# ═══════════════════════════════════════════════════════════════


class RateLimiter:
    """Simple in-memory sliding-window rate limiter keyed by IP."""

    def __init__(self, max_requests: int = 60, window_sec: int = 60):
        self._max = max_requests
        self._window = window_sec
        self._hits: dict[str, collections.deque] = {}
        self._last_cleanup = time.monotonic()

    def _cleanup(self) -> None:
        now = time.monotonic()
        if now - self._last_cleanup < self._window:
            return
        self._last_cleanup = now
        stale = [
            ip for ip, dq in self._hits.items() if not dq or dq[-1] < now - self._window
        ]
        for ip in stale:
            del self._hits[ip]

    def is_allowed(self, ip: str) -> bool:
        now = time.monotonic()
        self._cleanup()
        dq = self._hits.setdefault(ip, collections.deque())
        # Purge old entries
        while dq and dq[0] < now - self._window:
            dq.popleft()
        if len(dq) >= self._max:
            return False
        dq.append(now)
        return True


# Global limiters
_general_limiter = RateLimiter(max_requests=120, window_sec=60)  # 120 req/min per IP
_order_limiter = RateLimiter(max_requests=5, window_sec=60)  # 5 orders/min per IP
_photo_limiter = RateLimiter(max_requests=10, window_sec=60)  # 10 uploads/min per IP


def _generate_order_key() -> str:
    """Generate a human-readable order key for website orders."""
    return f"WEB-{uuid4().hex[:8].upper()}"


def _styles_payload() -> list[dict[str, str]]:
    return [
        {
            "code": s.code,
            "title": s.title,
            "emoji": s.emoji,
            "short_description": s.short_description,
            "detail_description": s.detail_description,
        }
        for s in STYLE_CARDS
    ]


def _prices_payload(prices: dict[str, int]) -> list[dict[str, Any]]:
    result = []
    for card in PIECE_CARDS:
        price = prices.get(card.code, card.default_price_rub)
        result.append(
            {
                "code": card.code,
                "count": card.deliverables_count,
                "price": price,
            }
        )
    return result


def _packages_payload(prices: dict[str, int]) -> list[dict[str, Any]]:
    result = []
    for card in PACKAGE_CARDS:
        price = prices.get(card.code, card.default_price_rub)
        result.append(
            {
                "code": card.code,
                "title": card.title,
                "label": card.label,
                "count": card.deliverables_count,
                "price": price,
                "per_photo": price // card.deliverables_count
                if card.deliverables_count
                else 0,
            }
        )
    return result


# ═══════════════════════════════════════════════════════════════
# CRM-card composer
# ═══════════════════════════════════════════════════════════════


def _compose_crm_caption(order: dict[str, Any]) -> tuple[str, str]:
    """Return (short_caption, prompt_block).

    *short_caption* is kept under 1024 chars so it fits inside a Telegram
    photo caption.  *prompt_block* (may be empty) should be sent as a
    separate follow-up message.
    """
    order_key = order["order_key"]
    name = order.get("name") or "Клиент с сайта"
    contact = order.get("contact") or "не указан"
    style = order.get("style") or order.get("style_code") or "Не выбран"
    wishes = order.get("wishes") or "—"
    photos_count = order.get("photos_count") or 1
    launch_now = order.get("launch_now") or photos_count
    price = order.get("price_rub") or 0
    pay_method = order.get("payment_method") or "card"
    delay_sec = order.get("payment_claim_delay_sec")
    tariff = order.get("tariff_code") or ""
    remainder = max(0, (photos_count or 0) - (launch_now or 0))

    if pay_method == "balance":
        pay_line = "💰 С баланса (предыдущая покупка)"
    elif pay_method == "card":
        pay_line = (
            f"💳 Карта · клиент нажал «Я оплатил» через <b>{delay_sec:.1f} сек</b>"
            if isinstance(delay_sec, (int, float))
            else "💳 Карта · клиент подтвердил перевод"
        )
    else:
        pay_line = "⏳ Ожидаем оплату"

    # Suspicious-delay tag — if client tapped "paid" way too fast
    fraud_hint = ""
    if isinstance(delay_sec, (int, float)) and 0 < delay_sec < 3:
        fraud_hint = f"\n⚠️ <i>Delay {delay_sec:.1f}с — возможна фейк-оплата, проверь поступление</i>"

    tariff_line = ""
    if tariff:
        tariff_map = {
            "starter": "⭐ Старт",
            "popular": "🔥 Популярный",
            "premium": "👑 Премиум",
        }
        tariff_line = f"\n▸ Тариф: <b>{tariff_map.get(tariff, tariff)}</b>"

    photos_info = f"{photos_count}"
    if launch_now and launch_now != photos_count:
        photos_info = (
            f"{launch_now}/{photos_count} (остаток {remainder} → на баланс сайта)"
        )

    # Build copyable style prompt for the assistant
    style_prompt = _build_web_style_prompt(order)
    prompt_block = (
        (
            f"📋 <b>Промпт стиля · {html.escape(order_key)}</b>\n"
            f"<code>{html.escape(style_prompt)}</code>"
        )
        if style_prompt
        else ""
    )

    client_ip = order.get("client_ip") or "—"
    photos_note = (
        "\n📷 <i>Фото клиента — ждём в ответном сообщении ниже.</i>"
        if order.get("has_photos")
        else ""
    )

    short_caption = (
        f"🌐 <b>Заказ с сайта · {html.escape(order_key)}</b>\n"
        f"\n"
        f"▸ Имя: <b>{html.escape(str(name))}</b>\n"
        f"▸ Контакт: <b>{html.escape(str(contact))}</b>\n"
        f"▸ Стиль: <b>{html.escape(str(style))}</b>"
        f"{tariff_line}\n"
        f"▸ Фото: <b>{photos_info}</b>\n"
        f"▸ Сумма: <b>{price} ₽</b>\n"
        f"▸ {pay_line}"
        f"{fraud_hint}\n"
        f"▸ Пожелания: {html.escape(str(wishes))}\n"
        f"▸ IP: <code>{html.escape(client_ip)}</code>\n"
        f"{photos_note}\n"
        f"💬 <i>Ответь на это сообщение фото — клиент получит результат в веб-чат.\n"
        f"    Текстовый ответ — клиент получит как сообщение поддержки.</i>"
    )
    return short_caption, prompt_block


def _web_order_keyboard(order_or_key) -> InlineKeyboardMarkup:
    """Inline keyboard for web-order CRM card. Uses crm:web: prefix to avoid TG order collision.

    When ``payment_status`` is ``paid_pending_verify`` we surface ✅/❌ buttons
    above the regular row so the operator can confirm/reject the receipt the
    client uploaded from the website widget. The buttons are hidden once the
    order moves to ``paid_verified`` or ``payment_rejected``.
    """
    is_dict = isinstance(order_or_key, dict)
    order_key = order_or_key["order_key"] if is_dict else order_or_key
    payment_status = order_or_key.get("payment_status") if is_dict else None
    rows: list[list[InlineKeyboardButton]] = []
    if payment_status == "paid_pending_verify":
        rows.append(
            [
                InlineKeyboardButton(
                    text="✅ Подтвердить оплату",
                    callback_data=f"crm:web:verifyok:{order_key}",
                ),
                InlineKeyboardButton(
                    text="❌ Отклонить чек",
                    callback_data=f"crm:web:verifyno:{order_key}",
                ),
            ]
        )
    rows.extend(
        [
            [
                InlineKeyboardButton(
                    text="🙋 Взять вручную", callback_data=f"crm:web:take:{order_key}"
                ),
                InlineKeyboardButton(
                    text="🤖 В AI сейчас", callback_data=f"crm:web:ai:{order_key}"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="✅ Закрыть заказ", callback_data=f"crm:web:close:{order_key}"
                ),
            ],
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _ai_order_keyboard(order_key: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🙋 Перехватить вручную",
                    callback_data=f"crm:web:take:{order_key}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🗑 Закрыть заказ", callback_data=f"crm:web:close:{order_key}"
                )
            ],
        ]
    )


def _manual_order_keyboard(order_key: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🤖 Передать AI", callback_data=f"crm:web:ai:{order_key}"
                )
            ],
            [
                InlineKeyboardButton(
                    text="✅ Закрыть заказ", callback_data=f"crm:web:close:{order_key}"
                )
            ],
        ]
    )


def _ai_photo_keyboard(order_key: str) -> InlineKeyboardMarkup:
    """Keyboard attached to a freshly generated AI photo in the CRM.

    Lets the assistant re-roll/refine the result without leaving the
    conversation. The actual delivery toggle (auto-send vs hold-for-review)
    is handled separately in PR-3 / `/sendmode`.
    """
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🔁 Переделать",
                    callback_data=f"crm:web:reroll:{order_key}",
                ),
                InlineKeyboardButton(
                    text="✅ Закрыть заказ",
                    callback_data=f"crm:web:close:{order_key}",
                ),
            ],
            # Alt-model fallback: when Gemini keeps producing puffy faces /
            # phantom objects on the SAME reference, one tap re-runs through
            # the OpenAI backbone (different failure modes → often fixes it).
            [
                InlineKeyboardButton(
                    text="🚀 Альт-модель GPT-5.4",
                    callback_data=f"crm:airun:web:gpt54:{order_key}",
                ),
            ],
        ]
    )


def refinement_picker_keyboard(order_key: str) -> InlineKeyboardMarkup:
    """Two-column grid of refinement presets + free-text + cancel."""
    rows: list[list[InlineKeyboardButton]] = []
    pairs: list[InlineKeyboardButton] = []
    for preset in REFINEMENT_PRESETS:
        pairs.append(
            InlineKeyboardButton(
                text=f"{preset.icon} {preset.label}",
                callback_data=f"crm:web:refine:{order_key}:{preset.code}",
            )
        )
        if len(pairs) == 2:
            rows.append(pairs)
            pairs = []
    if pairs:
        rows.append(pairs)
    rows.append(
        [
            InlineKeyboardButton(
                text="🔁 Просто переделать",
                callback_data=f"crm:web:refine:{order_key}:plain",
            ),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="✏️ Своя правка (ответом на это сообщение)",
                callback_data=f"crm:web:refine:{order_key}:custom",
            ),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="✖ Отмена",
                callback_data=f"crm:web:refine:{order_key}:cancel",
            ),
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _send_crm_card(
    bot,
    order: dict[str, Any],
    photo_bytes_list: list[bytes],
) -> tuple[int | None, list[str]]:
    """Send the CRM-card. Returns (card_message_id, photo_file_ids).

    If photos were uploaded, they are attached as a media-group, and the FIRST
    photo contains the caption. The first photo's message_id is the 'card' id
    that the assistant must reply to.  The file_ids of the uploaded photos are
    captured from Telegram's response so we can later forward them to Gemini
    when the assistant presses "🤖 В AI" (without this, the AI path errored
    with "У заказа нет фото").
    """
    caption, prompt_extra = _compose_crm_caption(order)
    chat_id = settings.crm_chat_id
    keyboard = _web_order_keyboard(order)
    file_ids: list[str] = []

    try:
        if photo_bytes_list:
            media = []
            for idx, raw in enumerate(photo_bytes_list[:10]):  # Telegram limit = 10
                file = BufferedInputFile(raw, filename=f"ref_{idx + 1}.jpg")
                if idx == 0:
                    media.append(
                        InputMediaPhoto(media=file, caption=caption, parse_mode="HTML")
                    )
                else:
                    media.append(InputMediaPhoto(media=file))
            sent_batch = await bot.send_media_group(chat_id, media)

            # Capture file_ids for AI handoff. Telegram returns a list of Message
            # objects; each has `.photo` = list of PhotoSize. Take the largest.
            for msg in sent_batch or []:
                photos = getattr(msg, "photo", None) or []
                if photos:
                    file_ids.append(photos[-1].file_id)

            card_msg_id = sent_batch[0].message_id if sent_batch else None
            # Send buttons as a follow-up reply (media_group can't have inline keyboard)
            if card_msg_id:
                await bot.send_message(
                    chat_id,
                    f"⚡ Управление заказом <b>{html.escape(order['order_key'])}</b>:",
                    reply_to_message_id=card_msg_id,
                    reply_markup=keyboard,
                )
                # Send prompt as a separate message to avoid caption length limit
                if prompt_extra:
                    await bot.send_message(
                        chat_id, prompt_extra, reply_to_message_id=card_msg_id
                    )
            return card_msg_id, file_ids
        else:
            sent = await bot.send_message(
                chat_id,
                caption
                + "\n\n📷 <i>Клиент не загрузил фото — попроси их в чате сайта через текстовый ответ.</i>",
                reply_markup=keyboard,
            )
            if prompt_extra:
                await bot.send_message(
                    chat_id, prompt_extra, reply_to_message_id=sent.message_id
                )
            return sent.message_id, file_ids
    except Exception as exc:
        logger.warning("Failed to send web-order CRM card: %s", exc)
        return None, file_ids


# ═══════════════════════════════════════════════════════════════
# HANDLERS
# ═══════════════════════════════════════════════════════════════


async def handle_create_order(request: web.Request) -> web.Response:
    """POST /api/orders — create order, return order_key + session_token for polling."""
    ip = _get_client_ip(request)
    if not _order_limiter.is_allowed(ip):
        logger.warning("Order rate limit hit for IP %s", ip)
        return web.json_response(
            {"ok": False, "error": "too_many_orders"},
            status=429,
            headers={"Retry-After": "60"},
        )
    try:
        body = await request.read()
        if len(body) > 64 * 1024:  # 64KB max for JSON order payload
            return web.json_response(
                {"ok": False, "error": "payload_too_large"}, status=413
            )
        data = json.loads(body)
    except (json.JSONDecodeError, Exception):
        return web.json_response({"ok": False, "error": "invalid_json"}, status=400)

    name = (data.get("name") or "").strip() or "Клиент с сайта"
    contact = (data.get("contact") or "").strip() or "не указан"
    style = (data.get("style") or "").strip()
    style_code = (data.get("style_code") or "").strip()
    style_description = (data.get("style_description") or "").strip()
    wishes = (data.get("wishes") or "").strip()
    try:
        photos_count = int(data.get("photos_count") or 1)
        launch_now = int(data.get("launch_now") or photos_count)
        price_rub = int(data.get("price_rub") or 0)
    except (ValueError, TypeError):
        return web.json_response(
            {"ok": False, "error": "invalid_numeric_field"}, status=400
        )
    photos_count = max(1, min(photos_count, 100))
    launch_now = max(1, min(launch_now, photos_count))
    price_rub = max(0, price_rub)
    payment_method = (data.get("payment_method") or "card").strip()
    tariff_code = (data.get("tariff_code") or "").strip()
    has_photos = bool(data.get("has_photos"))
    payment_claim_delay_sec = data.get("payment_claim_delay_sec")
    try:
        payment_claim_delay_sec = (
            float(payment_claim_delay_sec)
            if payment_claim_delay_sec is not None
            else None
        )
    except (TypeError, ValueError):
        payment_claim_delay_sec = None
    client_session = (data.get("client_session") or "").strip() or uuid4().hex

    order_key = _generate_order_key()
    session_token = uuid4().hex

    # Balance math on the server side for website clients.
    # We don't debit until CRM-card actually goes out, so it's safe.
    web_balance = await storage.get_web_order("__balance__" + client_session)
    current_balance = int((web_balance or {}).get("amount", 0))
    if payment_method == "balance":
        if current_balance < launch_now:
            return web.json_response(
                {"ok": False, "error": "insufficient_balance"}, status=400
            )
        new_balance = current_balance - launch_now
    else:
        # Tariff grants photos_count to balance; launch_now is spent now.
        new_balance = current_balance + (photos_count - launch_now)

    runtime_state = await storage.get_state()
    verify_enabled = bool(runtime_state.get("payment_verify_enabled", True))
    if payment_method == "card":
        # When verification is on, the order arrives in CRM as "ждёт подтверждения чека" —
        # admin sees the ✅/❌ buttons on the card and waits for a receipt screenshot
        # uploaded via POST /api/orders/{key}/receipt before pressing ✅.
        initial_payment_status = (
            "paid_pending_verify" if verify_enabled else "paid_claimed"
        )
    elif payment_method == "balance":
        initial_payment_status = "balance"
    else:
        initial_payment_status = "awaiting_payment"

    web_order = {
        "order_key": order_key,
        "session_token": session_token,
        "client_session": client_session,
        "client_ip": ip,
        "name": name,
        "contact": contact,
        "style": style or style_code or "Не выбран",
        "style_code": style_code,
        "style_description": style_description,
        "wishes": wishes,
        "photos_count": photos_count,
        "launch_now": launch_now,
        "price_rub": price_rub,
        "payment_method": payment_method,
        "tariff_code": tariff_code,
        "has_photos": has_photos,
        "prompt_override": str(data.get("prompt_override") or "")[:3000],
        "holiday_scenario": str(data.get("holiday_scenario") or "")[:80],
        "holiday_variant": str(data.get("holiday_variant") or "")[:8],
        "payment_claim_delay_sec": payment_claim_delay_sec,
        "source": "website",
        "status": "new",
        "payment_status": initial_payment_status,
        "created_at": time.time(),
        "crm_message_id": None,
        "deliverables": [],  # list of {type: 'photo'|'text', payload:…, ts:…}
        "photos_ref": [],  # references from client (telegram file_ids)
        "balance_after": new_balance,
    }

    await storage.save_web_order(web_order)
    await storage.save_web_order(
        {"order_key": "__balance__" + client_session, "amount": new_balance}
    )

    # Always send CRM card immediately so Darya sees the order even if photo upload later fails.
    # If has_photos=True, card goes out with a "photos incoming" note; /photos endpoint will
    # attach the actual photos as a reply to this card.
    bot = request.app.get("bot")
    if bot:
        msg_id, _photo_ids = await _send_crm_card(bot, web_order, [])
        if msg_id:
            web_order["crm_message_id"] = msg_id
            await storage.save_web_order(web_order)

    return web.json_response(
        {
            "ok": True,
            "order_key": order_key,
            "session_token": session_token,
            "client_ip": ip,
            "card_number": CARD_NUMBER,
            "card_recipient": CARD_RECIPIENT,
            "payment_verify_enabled": verify_enabled,
            "balance": new_balance,
            "message": "Заказ принят!",
        }
    )


async def handle_upload_photos(request: web.Request) -> web.Response:
    """POST /api/orders/photos — multipart upload of reference photos.

    Fields:
      order_key, session_token, photos[] (files)
    """
    ip = _get_client_ip(request)
    if not _photo_limiter.is_allowed(ip):
        return web.json_response(
            {"ok": False, "error": "upload_rate_limit"},
            status=429,
            headers={"Retry-After": "60"},
        )
    try:
        reader = await request.multipart()
    except Exception:
        return web.json_response(
            {"ok": False, "error": "invalid_multipart"}, status=400
        )

    order_key = ""
    session_token = ""
    photo_bytes: list[bytes] = []

    async for part in reader:
        if part.name == "order_key":
            order_key = (await part.text()).strip()
        elif part.name == "session_token":
            session_token = (await part.text()).strip()
        elif part.name in ("photos", "photos[]", "photo") and part.filename:
            data = await part.read(decode=False)
            if data and len(data) <= MAX_UPLOAD_BYTES:
                photo_bytes.append(data)

    if not order_key:
        return web.json_response(
            {"ok": False, "error": "order_key_required"}, status=400
        )

    order = await storage.get_web_order(order_key)
    if not order:
        return web.json_response({"ok": False, "error": "not_found"}, status=404)
    if order.get("session_token") and order["session_token"] != session_token:
        return web.json_response({"ok": False, "error": "forbidden"}, status=403)

    bot = request.app.get("bot")
    if bot and photo_bytes:
        existing_card_id = order.get("crm_message_id")
        if existing_card_id:
            # Card already sent at order creation — attach photos as a reply thread
            try:
                media = [
                    InputMediaPhoto(
                        media=BufferedInputFile(raw, filename=f"ref_{i + 1}.jpg"),
                        **(
                            dict(caption=f"📷 Фото клиента · {html.escape(order_key)}")
                            if i == 0
                            else {}
                        ),
                    )
                    for i, raw in enumerate(photo_bytes[:10])
                ]
                sent = await bot.send_media_group(
                    settings.crm_chat_id, media, reply_to_message_id=existing_card_id
                )
                file_ids = []
                for msg in sent or []:
                    photos = getattr(msg, "photo", None) or []
                    if photos:
                        file_ids.append(photos[-1].file_id)
                if file_ids:
                    await storage.update_web_order(
                        order_key, has_photos=True, photos_ref=file_ids
                    )
            except Exception as exc:
                logger.warning(
                    "Failed to attach photos to CRM card %s: %s", order_key, exc
                )
        else:
            # Fallback: card not sent yet — send full card with photos now
            msg_id, file_ids = await _send_crm_card(bot, order, photo_bytes[:10])
            if msg_id:
                await storage.update_web_order(
                    order_key,
                    crm_message_id=msg_id,
                    has_photos=bool(photo_bytes),
                )

    return web.json_response({"ok": True, "uploaded": len(photo_bytes)})


async def handle_upload_receipt(request: web.Request) -> web.Response:
    """POST /api/orders/{order_key}/receipt — multipart upload of payment-receipt screenshot.

    Forwards the screenshot to the CRM as a reply to the order card so admin
    can press ✅ Подтвердить / ❌ Отклонить on the card. The order must already
    exist (created via /api/orders) and be in ``paid_pending_verify`` state.

    Fields:
      session_token, receipt (file)
    """
    ip = _get_client_ip(request)
    if not _photo_limiter.is_allowed(ip):
        return web.json_response(
            {"ok": False, "error": "upload_rate_limit"},
            status=429,
            headers={"Retry-After": "60"},
        )

    order_key = request.match_info.get("order_key", "")
    order = await storage.get_web_order(order_key)
    if not order:
        return web.json_response({"ok": False, "error": "not_found"}, status=404)

    try:
        reader = await request.multipart()
    except Exception:
        return web.json_response(
            {"ok": False, "error": "invalid_multipart"}, status=400
        )

    session_token = ""
    receipt_bytes: bytes | None = None
    async for part in reader:
        if part.name == "session_token":
            session_token = (await part.text()).strip()
        elif part.name in ("receipt", "photo", "file") and part.filename:
            chunk = await part.read(decode=False)
            if chunk and len(chunk) <= MAX_UPLOAD_BYTES:
                receipt_bytes = chunk

    if order.get("session_token") and order["session_token"] != session_token:
        return web.json_response({"ok": False, "error": "forbidden"}, status=403)
    if not receipt_bytes:
        return web.json_response({"ok": False, "error": "no_receipt"}, status=400)

    bot = request.app.get("bot")
    crm_message_id = order.get("crm_message_id")
    if bot and crm_message_id:
        try:
            await bot.send_photo(
                settings.crm_chat_id,
                photo=BufferedInputFile(
                    receipt_bytes, filename=f"receipt_{order_key}.jpg"
                ),
                caption=(
                    f"💸 <b>Скрин чека · {html.escape(order_key)}</b>\n"
                    f"Сумма: <b>{int(order.get('price_rub', 0))} ₽</b> · "
                    "<i>проверь поступление и нажми ✅/❌ на карточке заказа.</i>"
                ),
                reply_to_message_id=crm_message_id,
            )
        except Exception as exc:
            logger.warning("Failed to forward receipt for %s: %s", order_key, exc)

    # Promote the status from "paid_claimed" to "paid_pending_verify" if it wasn't
    # already there — this surfaces the ✅/❌ buttons on the CRM card and tells
    # admin "client uploaded a receipt, please verify".
    updated = await storage.update_web_order(
        order_key, payment_status="paid_pending_verify"
    )
    if updated and bot:
        await _safe_edit_card_markup(bot, updated, _web_order_keyboard(updated))

    return web.json_response({"ok": True})


async def handle_poll_result(request: web.Request) -> web.Response:
    """GET /api/orders/{order_key}/result?session_token=…&since=<idx> — long-poll for new deliverables.

    Returns items queued by CRM reply. Short-circuits immediately when the order
    reaches a terminal status (`delivered` / `closed`) so the website client can
    transition the chat into a "session_done" state without waiting out the
    full 20-second long-poll window (prevents the stale-delivery bug where a
    new user message leaked into an already-closed order).
    """
    order_key = request.match_info.get("order_key", "")
    session_token = request.query.get("session_token", "")
    try:
        since = int(request.query.get("since") or 0)
    except (ValueError, TypeError):
        return web.json_response({"ok": False, "error": "invalid_since"}, status=400)

    order = await storage.get_web_order(order_key)
    if not order:
        return web.json_response({"ok": False, "error": "not_found"}, status=404)
    if order.get("session_token") and order["session_token"] != session_token:
        return web.json_response({"ok": False, "error": "forbidden"}, status=403)

    terminal_statuses = {"delivered", "closed"}

    # Short poll: wait up to 20s for new items.
    deadline = time.time() + 20.0
    while time.time() < deadline:
        current = await storage.get_web_order(order_key)
        if current:
            items = current.get("deliverables") or []
            status = current.get("status", "new")
            if len(items) > since:
                return web.json_response(
                    {
                        "ok": True,
                        "since": len(items),
                        "items": items[since:],
                        "status": status,
                    }
                )
            # No new items but the session is already terminal — return now
            # so the client stops polling and hides the "waiting" UI.
            if status in terminal_statuses:
                return web.json_response(
                    {
                        "ok": True,
                        "since": since,
                        "items": [],
                        "status": status,
                    }
                )
        await asyncio.sleep(1.0)

    latest = await storage.get_web_order(order_key) or order
    return web.json_response(
        {
            "ok": True,
            "since": since,
            "items": [],
            "status": latest.get("status", "new"),
        }
    )


async def handle_confirm_payment(request: web.Request) -> web.Response:
    """POST /api/orders/confirm — legacy; kept for backward compat."""
    try:
        body = await request.read()
        data = json.loads(body)
    except (json.JSONDecodeError, Exception):
        return web.json_response({"ok": False, "error": "invalid_json"}, status=400)

    order_key = (data.get("order_key") or "").strip()
    if not order_key:
        return web.json_response(
            {"ok": False, "error": "order_key_required"}, status=400
        )

    order = await storage.get_web_order(order_key)
    if not order:
        return web.json_response({"ok": False, "error": "not_found"}, status=404)

    await storage.update_web_order(order_key, payment_status="payment_claimed")
    return web.json_response(
        {"ok": True, "message": "Спасибо! Проверим оплату и свяжемся."}
    )


async def handle_feedback(request: web.Request) -> web.Response:
    """POST /api/orders/feedback — {order_key, like|dislike, note?}"""
    try:
        body = await request.read()
        data = json.loads(body)
    except Exception:
        return web.json_response({"ok": False, "error": "invalid_json"}, status=400)

    order_key = (data.get("order_key") or "").strip()
    verdict = (data.get("verdict") or "").strip()
    note = (data.get("note") or "").strip()
    if not order_key or verdict not in ("like", "dislike"):
        return web.json_response({"ok": False, "error": "bad_params"}, status=400)

    order = await storage.get_web_order(order_key)
    if not order:
        return web.json_response({"ok": False, "error": "not_found"}, status=404)

    await storage.update_web_order(order_key, feedback=verdict, feedback_note=note)

    bot = request.app.get("bot")
    if bot and order.get("crm_message_id"):
        try:
            mark = "👍 Клиенту зашло" if verdict == "like" else "👎 Клиенту не зашло"
            text = f"{mark} по <b>{html.escape(order_key)}</b>"
            if note:
                text += f"\n<i>{html.escape(note)}</i>"
            await bot.send_message(
                settings.crm_chat_id,
                text,
                reply_to_message_id=order["crm_message_id"],
            )
        except Exception as exc:
            logger.warning("Feedback notification failed: %s", exc)

    return web.json_response({"ok": True})


async def handle_balance(request: web.Request) -> web.Response:
    """GET /api/balance?session=<client_session> — get balance for website client."""
    session = request.query.get("session", "").strip()
    if not session:
        return web.json_response({"ok": True, "balance": 0})
    record = await storage.get_web_order("__balance__" + session)
    return web.json_response(
        {"ok": True, "balance": int((record or {}).get("amount", 0))}
    )


async def handle_health(request: web.Request) -> web.Response:
    return web.json_response({"ok": True, "service": "dg-neiro-studio"})


async def handle_config(request: web.Request) -> web.Response:
    state = await storage.get_state()
    prices = await storage.get_pricing_prices()
    return web.json_response(
        {
            "ok": True,
            "bot_enabled": state.get("bot_enabled", True),
            "assistant_online": state.get("assistant_online", True),
            "free_test_available": state.get("free_generation_enabled", True),
            "bot_url": "https://t.me/neiro_whodg_bot",
            "channel_url": settings.ideas_channel_url,
            "card_number": CARD_NUMBER,
            "card_recipient": CARD_RECIPIENT,
            # When True the website chat will, after «Я оплатил», ask the client
            # for a payment-receipt screenshot and only then submit the order.
            # Toggled from /crm → 💳 Платежи.
            "payment_verify_enabled": bool(state.get("payment_verify_enabled", True)),
            "prices": _prices_payload(prices),
            "packages": _packages_payload(prices),
            "styles": _styles_payload(),
        }
    )


# ═══════════════════════════════════════════════════════════════
# CRM-reply interception (bot side) — called from handler_admin
# ═══════════════════════════════════════════════════════════════


async def handle_crm_reply_for_web_order(bot, reply_message) -> bool:
    """If the reply is to a web-order CRM-card, queue deliverable and return True.

    This function is invoked by handler_admin BEFORE the regular telegram-user delivery
    (because web orders don't have a user_id).
    """
    if not reply_message.reply_to_message:
        return False
    reply_to_id = reply_message.reply_to_message.message_id

    # Find web order by crm_message_id
    all_web_orders = await storage.list_web_orders()
    target_order = None
    for o in all_web_orders:
        if o.get("crm_message_id") == reply_to_id:
            target_order = o
            break
    if not target_order:
        return False

    # Extract payload
    item: dict[str, Any] = {"ts": time.time()}
    if reply_message.photo:
        largest = reply_message.photo[-1]
        try:
            file = await bot.get_file(largest.file_id)
            buf = BytesIO()
            await bot.download_file(file.file_path, destination=buf)
            buf.seek(0)
            data_b64 = _b64.b64encode(buf.read()).decode("ascii")
            item["type"] = "photo"
            item["data_b64"] = data_b64
            item["mime"] = "image/jpeg"
            if reply_message.caption:
                item["caption"] = reply_message.caption
        except Exception as exc:
            logger.warning("Failed to download CRM reply photo: %s", exc)
            item["type"] = "text"
            item["text"] = "✨ Твой заказ готов — открой бота чтобы получить файл."
    elif reply_message.document and (reply_message.document.mime_type or "").startswith(
        "image/"
    ):
        try:
            file = await bot.get_file(reply_message.document.file_id)
            buf = BytesIO()
            await bot.download_file(file.file_path, destination=buf)
            buf.seek(0)
            data_b64 = _b64.b64encode(buf.read()).decode("ascii")
            item["type"] = "photo"
            item["data_b64"] = data_b64
            item["mime"] = reply_message.document.mime_type or "image/jpeg"
        except Exception:
            item["type"] = "text"
            item["text"] = reply_message.caption or "Файл отправлен"
    elif reply_message.text:
        item["type"] = "text"
        item["text"] = reply_message.text
    else:
        return False

    # Append to deliverables
    fresh = await storage.get_web_order(target_order["order_key"]) or target_order
    deliverables = list(fresh.get("deliverables") or [])
    deliverables.append(item)

    # Only transition to 'delivered' when enough photos have been sent;
    # otherwise keep current status (manual / ai_processing / new) while more
    # photos are expected.
    launch_now = fresh.get("launch_now") or 1
    photo_count = sum(1 for d in deliverables if d.get("type") == "photo")
    status = "delivered" if photo_count >= launch_now else fresh.get("status", "new")

    await storage.update_web_order(
        target_order["order_key"], deliverables=deliverables, status=status
    )

    remaining = max(0, launch_now - photo_count)
    try:
        if remaining > 0:
            await reply_message.reply(
                f"✅ Доставлено клиенту по {html.escape(target_order['order_key'])} "
                f"({'фото' if item['type'] == 'photo' else 'текст'}). "
                f"⏳ Осталось: <b>{remaining}</b> фото."
            )
        else:
            await reply_message.reply(
                f"✅ Доставлено клиенту по {html.escape(target_order['order_key'])} "
                f"({'фото' if item['type'] == 'photo' else 'текст'}). "
                f"🎉 Все фото доставлены, заказ завершён."
            )
    except Exception:
        pass
    return True


# ═══════════════════════════════════════════════════════════════
# CRM button actions for web orders
# ═══════════════════════════════════════════════════════════════


async def _safe_edit_card_markup(
    bot, order: dict[str, Any], markup: InlineKeyboardMarkup | None
) -> None:
    card_id = order.get("crm_message_id")
    if not card_id:
        return
    try:
        await bot.edit_message_reply_markup(
            chat_id=settings.crm_chat_id,
            message_id=card_id,
            reply_markup=markup,
        )
    except Exception:
        pass


async def take_web_order(bot, order_key: str, staff_name: str) -> bool:
    order = await storage.get_web_order(order_key)
    if not order:
        return False
    await storage.update_web_order(order_key, status="manual", handler_name=staff_name)
    await _safe_edit_card_markup(bot, order, _manual_order_keyboard(order_key))
    try:
        note = await bot.send_message(
            settings.crm_chat_id,
            f"🙋 <b>{html.escape(staff_name)}</b> взял(а) заказ <b>{html.escape(order_key)}</b> вручную. "
            f"Ответь на карточку фото или текстом — клиент увидит в веб-чате.",
            reply_to_message_id=order.get("crm_message_id"),
        )
    except Exception:
        note = None
    if note:
        thread = list(order.get("crm_thread_ids") or [])
        thread.append(note.message_id)
        await storage.update_web_order(order_key, crm_thread_ids=thread)
    return True


async def close_web_order(bot, order_key: str, staff_name: str) -> bool:
    order = await storage.get_web_order(order_key)
    if not order:
        return False
    await storage.update_web_order(
        order_key, status="closed", closed_by=staff_name, closed_at=time.time()
    )
    await _safe_edit_card_markup(bot, order, None)
    try:
        note = await bot.send_message(
            settings.crm_chat_id,
            f"✅ Заказ <b>{html.escape(order_key)}</b> закрыт ({html.escape(staff_name)}).",
            reply_to_message_id=order.get("crm_message_id"),
        )
    except Exception:
        note = None
    if note:
        thread = list(order.get("crm_thread_ids") or [])
        thread.append(note.message_id)
        await storage.update_web_order(order_key, crm_thread_ids=thread)
    return True


def _web_disabled_models(state: dict[str, Any]) -> set[str]:
    """Same mapping used in order_service — duplicated here to avoid a cycle."""
    disabled: set[str] = set()
    if not state.get("nano2_enabled", True):
        disabled.add("gemini-3.1-flash-image-preview")
    if not state.get("nano_pro_enabled", True):
        disabled.add("gemini-3-pro-image-preview")
    if not state.get("nano_classic_enabled", True):
        disabled.add("gemini-2.5-flash-image")
    return disabled


async def ai_web_order(
    bot,
    order_key: str,
    staff_name: str,
    *,
    model_preference: str | None = None,
) -> tuple[bool, str]:
    """Generate a photo via Gemini and queue it as a deliverable."""
    from gemini_api import gemini_client  # local import to avoid import cycle

    order = await storage.get_web_order(order_key)
    if not order:
        return False, "Заказ не найден."
    if order.get("status") == "closed":
        return False, "Заказ уже закрыт."

    state = await storage.get_state()
    if not state.get("gemini_generation_enabled", True):
        return (
            False,
            "AI-генерация сейчас отключена в панели (🤖 Генерация → Вся генерация OFF).",
        )

    file_ids: list[str] = list(order.get("photo_file_ids") or [])
    if not file_ids:
        return False, "У заказа нет фото — попроси клиента загрузить новые через чат."

    await storage.update_web_order(
        order_key, status="ai_processing", handler_name=staff_name
    )
    await _safe_edit_card_markup(bot, order, _ai_order_keyboard(order_key))

    references: list[dict[str, Any]] = []
    for file_id in file_ids[:3]:
        try:
            file = await bot.get_file(file_id)
            buf = BytesIO()
            await bot.download_file(file.file_path, destination=buf)
            buf.seek(0)
            references.append({"mime_type": "image/jpeg", "data": buf.read()})
        except Exception as exc:
            logger.warning(
                "Failed to download reference %s for %s: %s", file_id, order_key, exc
            )

    if not references:
        await storage.update_web_order(order_key, status="new")
        await _safe_edit_card_markup(bot, order, _web_order_keyboard(order_key))
        return False, "Не удалось скачать фото клиента — попробуй вручную."

    prompt = _build_web_style_prompt(order)
    effective_preference = model_preference or state.get("gemini_preferred_alias")
    result = await gemini_client.generate(
        prompt,
        references,
        model_preference=effective_preference,
        disabled_models=_web_disabled_models(state),
    )
    if not result.ok or not result.image_bytes:
        await storage.update_web_order(order_key, status="new")
        await _safe_edit_card_markup(bot, order, _web_order_keyboard(order_key))
        return False, f"Gemini не справился: {result.error or 'unknown'}"

    # Show generated photo in CRM as reply, with re-roll/close buttons
    sent = None
    ai_photo_file_id: str | None = None
    fresh_existing = await storage.get_web_order(order_key) or order
    reroll_count = int(fresh_existing.get("reroll_count") or 0)
    caption_parts = [f"🤖 AI-кадр по <b>{html.escape(order_key)}</b>"]
    if reroll_count:
        caption_parts.append(f"<i>Повтор #{reroll_count}</i>")
    try:
        sent = await bot.send_photo(
            settings.crm_chat_id,
            photo=BufferedInputFile(result.image_bytes, filename=f"{order_key}_ai.jpg"),
            caption=" · ".join(caption_parts),
            reply_to_message_id=order.get("crm_message_id"),
            reply_markup=_ai_photo_keyboard(order_key),
        )
        if sent and sent.photo:
            ai_photo_file_id = sent.photo[-1].file_id
    except Exception:
        pass

    # Queue base64 payload for website long-poll
    fresh = await storage.get_web_order(order_key) or order
    deliverables = list(fresh.get("deliverables") or [])
    deliverables.append(
        {
            "ts": time.time(),
            "type": "photo",
            "mime": result.mime_type or "image/jpeg",
            "data_b64": _b64.b64encode(result.image_bytes).decode("ascii"),
            "caption": "✨ Готовый AI-кадр",
        }
    )
    thread = list(fresh.get("crm_thread_ids") or [])
    if sent:
        thread.append(sent.message_id)

    # Only mark 'delivered' when enough photos have been sent
    launch_now = fresh.get("launch_now") or 1
    photo_count = sum(1 for d in deliverables if d.get("type") == "photo")
    new_status = (
        "delivered"
        if photo_count >= launch_now
        else fresh.get("status", "ai_processing")
    )

    update_kwargs: dict[str, Any] = {
        "deliverables": deliverables,
        "status": new_status,
        "crm_thread_ids": thread,
    }
    if ai_photo_file_id:
        update_kwargs["last_ai_photo_file_id"] = ai_photo_file_id
    if sent:
        update_kwargs["last_ai_crm_message_id"] = sent.message_id
    await storage.update_web_order(order_key, **update_kwargs)
    remaining = max(0, launch_now - photo_count)
    if remaining > 0:
        return True, f"AI-кадр отправлен клиенту. Осталось: {remaining} фото."
    return True, "AI-кадр отправлен клиенту. 🎉 Заказ завершён."


async def reroll_web_order(
    bot,
    order_key: str,
    staff_name: str,
    *,
    preset_codes: list[str] | None = None,
    custom_text: str | None = None,
    model_preference: str | None = None,
) -> tuple[bool, str]:
    """Refine the previously generated AI photo via image-to-image.

    Picks up the LAST AI photo from the CRM (by file_id) and re-feeds it to
    Gemini together with the chosen preset(s) and/or free-text instruction.
    """
    from gemini_api import gemini_client  # local import to avoid cycle

    order = await storage.get_web_order(order_key)
    if not order:
        return False, "Заказ не найден."
    if order.get("status") == "closed":
        return False, "Заказ уже закрыт."

    state = await storage.get_state()
    if not state.get("gemini_generation_enabled", True):
        return False, "AI-генерация выключена в панели."

    last_ai_file_id = order.get("last_ai_photo_file_id")
    if not last_ai_file_id:
        return (
            False,
            "Не найдено предыдущее AI-фото для переделки. Сначала сгенерируй кадр.",
        )

    references: list[dict[str, Any]] = []
    try:
        f = await bot.get_file(last_ai_file_id)
        buf = BytesIO()
        await bot.download_file(f.file_path, destination=buf)
        buf.seek(0)
        references.append({"mime_type": "image/jpeg", "data": buf.read()})
    except Exception as exc:
        logger.warning("Failed to download last AI photo for %s: %s", order_key, exc)
        return False, "Не удалось скачать предыдущий AI-кадр."

    # Also include the original client photos as secondary references — they
    # anchor identity. Keep them after the AI image so the model treats the AI
    # frame as the primary canvas.
    for file_id in (order.get("photo_file_ids") or [])[:2]:
        try:
            f = await bot.get_file(file_id)
            buf = BytesIO()
            await bot.download_file(f.file_path, destination=buf)
            buf.seek(0)
            references.append({"mime_type": "image/jpeg", "data": buf.read()})
        except Exception:
            continue

    presets = []
    instructions: list[str] = []
    for code in preset_codes or []:
        preset = PRESET_BY_CODE.get(code)
        if preset:
            presets.append(preset)
            instructions.append(preset.instruction)

    prompt = build_refinement_prompt(
        _build_web_style_prompt(order),
        instructions,
        custom_text=custom_text,
    )

    effective_preference = model_preference or state.get("gemini_preferred_alias")
    result = await gemini_client.generate(
        prompt,
        references,
        model_preference=effective_preference,
        disabled_models=_web_disabled_models(state),
    )
    if not result.ok or not result.image_bytes:
        return (
            False,
            f"Gemini не смог сделать перегенерацию: {result.error or 'unknown'}",
        )

    sent = None
    fresh = await storage.get_web_order(order_key) or order
    reroll_count = int(fresh.get("reroll_count") or 0) + 1
    label_parts: list[str] = []
    if presets:
        label_parts.append(", ".join(p.label.lower() for p in presets))
    if custom_text:
        clean = custom_text.strip()
        label_parts.append(f"«{html.escape(clean[:60])}»")
    label = " · ".join(label_parts) or "без правок"
    caption = (
        f"🔁 Повтор #{reroll_count} по <b>{html.escape(order_key)}</b>\n"
        f"<i>Правка: {label}</i>"
    )
    try:
        sent = await bot.send_photo(
            settings.crm_chat_id,
            photo=BufferedInputFile(
                result.image_bytes, filename=f"{order_key}_ai_r{reroll_count}.jpg"
            ),
            caption=caption,
            reply_to_message_id=order.get("crm_message_id"),
            reply_markup=_ai_photo_keyboard(order_key),
        )
    except Exception:
        pass

    deliverables = list(fresh.get("deliverables") or [])
    deliverables.append(
        {
            "ts": time.time(),
            "type": "photo",
            "mime": result.mime_type or "image/jpeg",
            "data_b64": _b64.b64encode(result.image_bytes).decode("ascii"),
            "caption": f"✨ Готовый AI-кадр (повтор #{reroll_count})",
        }
    )
    thread = list(fresh.get("crm_thread_ids") or [])
    update_kwargs: dict[str, Any] = {
        "deliverables": deliverables,
        "reroll_count": reroll_count,
    }
    if sent:
        thread.append(sent.message_id)
        update_kwargs["crm_thread_ids"] = thread
        if sent.photo:
            update_kwargs["last_ai_photo_file_id"] = sent.photo[-1].file_id
        update_kwargs["last_ai_crm_message_id"] = sent.message_id
    await storage.update_web_order(order_key, **update_kwargs)
    return True, f"Повтор #{reroll_count} готов и отправлен клиенту ({label})."


def _get_client_ip(request: web.Request) -> str:
    """Extract real client IP (supports Railway/proxy X-Forwarded-For)."""
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    peername = request.transport.get_extra_info("peername")
    return peername[0] if peername else "unknown"


def create_web_app(bot=None) -> web.Application:
    app = web.Application(
        client_max_size=80 * 1024 * 1024
    )  # 80MB for multi-photo uploads

    @web.middleware
    async def security_middleware(request, handler):
        # --- Rate limiting ---
        ip = _get_client_ip(request)
        if not _general_limiter.is_allowed(ip):
            logger.warning("Rate limit hit for IP %s on %s", ip, request.path)
            return web.json_response(
                {"ok": False, "error": "rate_limit_exceeded"},
                status=429,
                headers={"Retry-After": "60"},
            )

        if request.method == "OPTIONS":
            response = web.Response(status=204)
        else:
            try:
                response = await handler(request)
            except web.HTTPException as exc:
                response = exc
        # --- CORS ---
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = (
            "Content-Type, Authorization, X-Requested-With"
        )
        response.headers["Access-Control-Max-Age"] = "86400"
        # --- Security headers ---
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    app.middlewares.append(security_middleware)
    if bot:
        app["bot"] = bot

    app.router.add_get("/api/health", handle_health)
    app.router.add_get("/api/config", handle_config)
    app.router.add_get("/api/balance", handle_balance)
    app.router.add_post("/api/orders", handle_create_order)
    app.router.add_post("/api/orders/photos", handle_upload_photos)
    app.router.add_post("/api/orders/confirm", handle_confirm_payment)
    app.router.add_post("/api/orders/feedback", handle_feedback)
    app.router.add_post("/api/orders/{order_key}/receipt", handle_upload_receipt)
    app.router.add_get("/api/orders/{order_key}/result", handle_poll_result)
    app.router.add_route(
        "OPTIONS", "/api/{path:.*}", lambda r: web.Response(status=204)
    )
    return app


async def start_web_server(bot=None, port: int = 8080) -> web.AppRunner:
    app = create_web_app(bot)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", port)
    await site.start()
    logger.info("Web order API running on port %d", port)
    return runner
