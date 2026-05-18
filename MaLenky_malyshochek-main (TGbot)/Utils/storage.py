from __future__ import annotations

import asyncio
import copy
import json
import random
import string
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from config import settings
from data.tariffs import DEFAULT_PRICING_PRICES


FUN_ORDER_PREFIXES = ("PIX", "SNAP", "VIBE", "GLOW")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def results_sent_total(order: dict[str, Any]) -> int:
    if "results_sent" in order:
        return int(order.get("results_sent") or 0)
    return int(order.get("manual_results_sent") or 0) + int(order.get("ai_results_sent") or 0)


def results_remaining(order: dict[str, Any]) -> int:
    deliverables = int(order.get("deliverables_count") or 0)
    return max(deliverables - results_sent_total(order), 0)


class Storage:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = asyncio.Lock()
        self._random = random.SystemRandom()
        self._data = self._load()

    def _default(self) -> dict[str, Any]:
        return {
            "state": {
                "assistant_online": settings.assistant_online_by_default,
                "bot_enabled": settings.bot_enabled_by_default,
                "free_generation_enabled": settings.free_generation_enabled_by_default,
                "payments_enabled": settings.payments_enabled_by_default,
                "card_payment_enabled": settings.card_payment_enabled_by_default,
                "stars_enabled": settings.stars_enabled_by_default,
                # When True the bot/website will ask for a payment-receipt screenshot
                # after the user clicks "Я оплатил", and admin must confirm via the CRM
                # card before the order is treated as paid. When False the trust-based
                # flow is used (current behaviour: order goes to CRM immediately).
                "payment_verify_enabled": True,
                # ── Generation control (new) ──
                # Master kill-switch for ALL AI generation (blocks /ai, "🤖 В AI",
                # and the auto-route timeout). When off, every order stays manual.
                "gemini_generation_enabled": True,
                # Block Gemini specifically for the free-tests (existing flag,
                # kept for backward compat).
                "gemini_free_test_disabled": False,
                # Per-model on/off — routed through GeminiClient.generate's
                # disabled_models argument. False → skip this model in rotation.
                "nano2_enabled": True,
                "nano_pro_enabled": True,
                "nano_classic_enabled": True,
                # Preferred model when assistant picks "Auto": one of
                # ``nano2`` / ``pro`` / ``classic`` / None.
                "gemini_preferred_alias": None,
                "manual_order_id": None,
                "last_order_seq": 0,
                "last_consult_seq": 0,
                "pricing_prices": copy.deepcopy(DEFAULT_PRICING_PRICES),
                "retention": {
                    "wheel_enabled": False,
                    "promo_enabled": False,
                    "review_nudge_enabled": False,
                    "wheel_profile": "balanced",
                    "wheel_prizes": [
                        {"code": "bonus_1", "label": "+1 фото", "weight": 45},
                        {"code": "bonus_2", "label": "+2 фото", "weight": 20},
                        {"code": "discount_10", "label": "Скидка 10%", "weight": 20},
                        {"code": "retry", "label": "Перекрут", "weight": 10},
                        {"code": "jackpot", "label": "Секретный бонус", "weight": 5},
                    ],
                },
            },
            "users": {},
            "orders": {},
            "consultations": {},
            "payment_drafts": {},
            "custom_styles": {},
            "web_orders": {},
        }

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            data = self._default()
            self._write(data)
            return data

        try:
            with self.path.open("r", encoding="utf-8") as source:
                raw = json.load(source)
        except (OSError, json.JSONDecodeError):
            raw = self._default()

        data = self._default()
        data["state"].update(raw.get("state", {}))
        data["state"]["pricing_prices"] = {
            **DEFAULT_PRICING_PRICES,
            **raw.get("state", {}).get(
                "pricing_prices",
                raw.get("state", {}).get("tariff_prices", {}),
            ),
        }
        data["users"].update(raw.get("users", {}))
        data["orders"].update(raw.get("orders", {}))
        data["consultations"].update(raw.get("consultations", {}))
        data["payment_drafts"].update(raw.get("payment_drafts", {}))
        data["custom_styles"].update(raw.get("custom_styles", {}))
        data["web_orders"].update(raw.get("web_orders", {}))

        retention = data["state"].setdefault("retention", {})
        retention_defaults = self._default()["state"]["retention"]
        retention.update({**retention_defaults, **raw.get("state", {}).get("retention", {})})

        for user in data["users"].values():
            user.setdefault("generation_balance", int(user.get("generation_balance") or 0))
            user.setdefault("spent_generations_total", int(user.get("spent_generations_total") or 0))

        for order in data["orders"].values():
            order.setdefault("crm_thread_message_ids", [])
            order.setdefault("manual_results_sent", int(order.get("manual_results_sent") or 0))
            order.setdefault("ai_results_sent", int(order.get("ai_results_sent") or 0))
            order.setdefault("results_sent", results_sent_total(order))
            order.setdefault("closed_reason", None)
            order.setdefault("package_generation_count", order.get("package_generation_count"))
            order.setdefault("balance_used", int(order.get("balance_used") or 0))
            order.setdefault("balance_refunded", int(order.get("balance_refunded") or 0))
            order.setdefault("payment_status", order.get("payment_status") or "unpaid")
            order.setdefault("payment_charge_id", order.get("payment_charge_id"))
            order.setdefault("payment_provider_charge_id", order.get("payment_provider_charge_id"))
            order.setdefault("pending_reference_replacement", [])
            order.setdefault("awaiting_reference_replacement", bool(order.get("awaiting_reference_replacement")))
            if order.get("status") == "failed" and results_remaining(order) == 0:
                order["status"] = "completed"

        self._write(data)
        return data

    def _write(self, payload: dict[str, Any]) -> None:
        tmp = self.path.with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as target:
            json.dump(payload, target, ensure_ascii=False, indent=2)
        tmp.replace(self.path)

    async def _persist_locked(self) -> None:
        self._write(self._data)

    def _next_order_id_locked(self) -> str:
        while True:
            self._data["state"]["last_order_seq"] += 1
            seq = self._data["state"]["last_order_seq"]
            suffix = "".join(self._random.choice(string.ascii_uppercase + string.digits) for _ in range(2))
            order_id = f"{self._random.choice(FUN_ORDER_PREFIXES)}-{seq:03d}{suffix}"
            if order_id not in self._data["orders"]:
                return order_id

    async def ensure_user(self, user_id: int, first_name: str | None, username: str | None) -> dict[str, Any]:
        async with self._lock:
            key = str(user_id)
            now = utc_now()
            user = self._data["users"].setdefault(
                key,
                {
                    "user_id": user_id,
                    "first_name": first_name or "",
                    "username": username or "",
                    "created_at": now,
                    "updated_at": now,
                    "used_free_order": False,
                    "generation_balance": 0,
                    "spent_generations_total": 0,
                    "orders": [],
                },
            )
            user["first_name"] = first_name or user.get("first_name", "")
            user["username"] = username or user.get("username", "")
            user["updated_at"] = now
            await self._persist_locked()
            return copy.deepcopy(user)

    async def get_user(self, user_id: int) -> dict[str, Any] | None:
        async with self._lock:
            user = self._data["users"].get(str(user_id))
            return copy.deepcopy(user) if user else None

    async def user_has_free_order(self, user_id: int) -> bool:
        async with self._lock:
            user = self._data["users"].get(str(user_id))
            if not user:
                return True
            return not bool(user.get("used_free_order"))

    async def mark_free_order_used(self, user_id: int) -> None:
        async with self._lock:
            user = self._data["users"].setdefault(
                str(user_id),
                {
                    "user_id": user_id,
                    "first_name": "",
                    "username": "",
                    "created_at": utc_now(),
                    "updated_at": utc_now(),
                    "used_free_order": False,
                    "generation_balance": 0,
                    "spent_generations_total": 0,
                    "orders": [],
                },
            )
            user["used_free_order"] = True
            user["updated_at"] = utc_now()
            await self._persist_locked()

    async def is_first_visit(self, user_id: int) -> bool:
        """Return True iff this user has never seen the onboarding intro yet.

        Used to show a one-time friendly orientation block on /start.  The
        flag is stored on the user record (``intro_shown_at``); regulars who
        already have it set will never see the intro again.
        """
        async with self._lock:
            user = self._data["users"].get(str(user_id))
            if not user:
                return True
            return not user.get("intro_shown_at")

    async def mark_intro_shown(self, user_id: int) -> None:
        """Mark that the user has seen the onboarding intro at least once."""
        async with self._lock:
            user = self._data["users"].get(str(user_id))
            if not user:
                return
            user["intro_shown_at"] = utc_now()
            user["updated_at"] = utc_now()
            await self._persist_locked()

    async def get_state(self) -> dict[str, Any]:
        async with self._lock:
            return copy.deepcopy(self._data["state"])

    async def set_state(self, **updates: Any) -> dict[str, Any]:
        async with self._lock:
            self._data["state"].update(updates)
            await self._persist_locked()
            return copy.deepcopy(self._data["state"])

    async def get_pricing_prices(self) -> dict[str, int]:
        async with self._lock:
            prices = self._data["state"].get("pricing_prices", {})
            return copy.deepcopy({**DEFAULT_PRICING_PRICES, **prices})

    async def set_pricing_price(self, pricing_code: str, price_rub: int) -> dict[str, int]:
        async with self._lock:
            prices = self._data["state"].setdefault("pricing_prices", copy.deepcopy(DEFAULT_PRICING_PRICES))
            prices[pricing_code] = price_rub
            await self._persist_locked()
            return copy.deepcopy(prices)

    async def get_user_balance(self, user_id: int) -> int:
        async with self._lock:
            user = self._data["users"].get(str(user_id))
            if not user:
                return 0
            return int(user.get("generation_balance") or 0)

    async def adjust_user_balance(
        self,
        user_id: int,
        delta: int,
        *,
        first_name: str | None = None,
        username: str | None = None,
    ) -> int:
        async with self._lock:
            key = str(user_id)
            now = utc_now()
            user = self._data["users"].setdefault(
                key,
                {
                    "user_id": user_id,
                    "first_name": first_name or "",
                    "username": username or "",
                    "created_at": now,
                    "updated_at": now,
                    "used_free_order": False,
                    "generation_balance": 0,
                    "spent_generations_total": 0,
                    "orders": [],
                },
            )
            if first_name is not None:
                user["first_name"] = first_name
            if username is not None:
                user["username"] = username
            user["generation_balance"] = max(0, int(user.get("generation_balance") or 0) + delta)
            if delta < 0:
                user["spent_generations_total"] = int(user.get("spent_generations_total") or 0) + abs(delta)
            user["updated_at"] = now
            await self._persist_locked()
            return int(user["generation_balance"])

    async def consume_user_balance(
        self,
        user_id: int,
        amount: int,
        *,
        first_name: str | None = None,
        username: str | None = None,
    ) -> tuple[bool, int]:
        async with self._lock:
            key = str(user_id)
            now = utc_now()
            user = self._data["users"].setdefault(
                key,
                {
                    "user_id": user_id,
                    "first_name": first_name or "",
                    "username": username or "",
                    "created_at": now,
                    "updated_at": now,
                    "used_free_order": False,
                    "generation_balance": 0,
                    "spent_generations_total": 0,
                    "orders": [],
                },
            )
            balance = int(user.get("generation_balance") or 0)
            if amount > balance:
                return False, balance
            user["generation_balance"] = balance - amount
            user["spent_generations_total"] = int(user.get("spent_generations_total") or 0) + amount
            user["updated_at"] = now
            await self._persist_locked()
            return True, int(user["generation_balance"])

    async def get_retention_settings(self) -> dict[str, Any]:
        async with self._lock:
            return copy.deepcopy(self._data["state"].get("retention", {}))

    async def update_retention_settings(self, **updates: Any) -> dict[str, Any]:
        async with self._lock:
            retention = self._data["state"].setdefault("retention", {})
            retention.update(updates)
            await self._persist_locked()
            return copy.deepcopy(retention)

    async def get_tariff_prices(self) -> dict[str, int]:
        return await self.get_pricing_prices()

    async def set_tariff_price(self, tariff_code: str, price_rub: int) -> dict[str, int]:
        return await self.set_pricing_price(tariff_code, price_rub)

    async def create_order(self, order: dict[str, Any]) -> dict[str, Any]:
        async with self._lock:
            order_id = self._next_order_id_locked()
            now = utc_now()

            payload = copy.deepcopy(order)
            payload.update(
                {
                    "order_id": order_id,
                    "created_at": now,
                    "updated_at": now,
                    "manual_results_sent": int(payload.get("manual_results_sent") or 0),
                    "ai_results_sent": int(payload.get("ai_results_sent") or 0),
                    "results_sent": int(payload.get("results_sent") or 0),
                    "crm_thread_message_ids": list(payload.get("crm_thread_message_ids", [])),
                    "closed_reason": payload.get("closed_reason"),
                }
            )
            self._data["orders"][order_id] = payload

            user = self._data["users"].setdefault(
                str(payload["user_id"]),
                {
                    "user_id": payload["user_id"],
                    "first_name": payload.get("first_name", ""),
                    "username": payload.get("username", ""),
                    "created_at": now,
                    "updated_at": now,
                    "used_free_order": False,
                    "generation_balance": 0,
                    "spent_generations_total": 0,
                    "orders": [],
                },
            )
            user["updated_at"] = now
            user["orders"].append(order_id)

            await self._persist_locked()
            return copy.deepcopy(payload)

    async def get_order(self, order_id: str) -> dict[str, Any] | None:
        async with self._lock:
            order = self._data["orders"].get(order_id)
            return copy.deepcopy(order) if order else None

    async def update_order(self, order_id: str, **updates: Any) -> dict[str, Any] | None:
        async with self._lock:
            order = self._data["orders"].get(order_id)
            if not order:
                return None
            order.update(updates)
            if any(key in updates for key in ("manual_results_sent", "ai_results_sent")) and "results_sent" not in updates:
                order["results_sent"] = int(order.get("manual_results_sent") or 0) + int(order.get("ai_results_sent") or 0)
            order["updated_at"] = utc_now()
            await self._persist_locked()
            return copy.deepcopy(order)

    async def delete_order(self, order_id: str) -> dict[str, Any] | None:
        async with self._lock:
            order = self._data["orders"].pop(order_id, None)
            if not order:
                return None

            user = self._data["users"].get(str(order["user_id"]))
            if user:
                user["orders"] = [item for item in user.get("orders", []) if item != order_id]
                user["updated_at"] = utc_now()

            if self._data["state"].get("manual_order_id") == order_id:
                self._data["state"]["manual_order_id"] = None

            await self._persist_locked()
            return copy.deepcopy(order)

    async def get_order_by_crm_message(self, message_id: int) -> dict[str, Any] | None:
        async with self._lock:
            for order in self._data["orders"].values():
                if order.get("crm_message_id") == message_id:
                    return copy.deepcopy(order)
                if message_id in order.get("crm_thread_message_ids", []):
                    return copy.deepcopy(order)
            return None

    async def append_order_thread_message(self, order_id: str, message_id: int) -> dict[str, Any] | None:
        async with self._lock:
            order = self._data["orders"].get(order_id)
            if not order:
                return None
            thread_ids = order.setdefault("crm_thread_message_ids", [])
            if message_id not in thread_ids:
                thread_ids.append(message_id)
            order["updated_at"] = utc_now()
            await self._persist_locked()
            return copy.deepcopy(order)

    async def get_recent_orders(self, user_id: int, limit: int = 5) -> list[dict[str, Any]]:
        async with self._lock:
            user = self._data["users"].get(str(user_id))
            if not user:
                return []
            result: list[dict[str, Any]] = []
            for order_id in list(reversed(user.get("orders", [])))[:limit]:
                order = self._data["orders"].get(order_id)
                if order:
                    result.append(copy.deepcopy(order))
            return result

    async def get_last_order(self, user_id: int) -> dict[str, Any] | None:
        orders = await self.get_recent_orders(user_id, limit=1)
        return orders[0] if orders else None

    async def resolve_order_reference(self, reference: str) -> dict[str, Any] | None:
        async with self._lock:
            order = self._data["orders"].get(reference)
            if order:
                return copy.deepcopy(order)

            try:
                user_id = int(reference)
            except ValueError:
                return None

            user = self._data["users"].get(str(user_id))
            if not user:
                return None

            recent_ids = list(reversed(user.get("orders", [])))
            for order_id in recent_ids:
                candidate = self._data["orders"].get(order_id)
                if candidate and candidate.get("status") not in {"completed", "expired"}:
                    return copy.deepcopy(candidate)
            for order_id in recent_ids:
                candidate = self._data["orders"].get(order_id)
                if candidate:
                    return copy.deepcopy(candidate)
            return None

    async def get_active_order_for_user(self, user_id: int) -> dict[str, Any] | None:
        orders = await self.get_recent_orders(user_id, limit=20)
        for order in orders:
            if order.get("status") not in {"completed", "expired"} and results_remaining(order) > 0:
                return order
        return None

    async def list_orders(self, limit: int = 20) -> list[dict[str, Any]]:
        async with self._lock:
            orders = list(self._data["orders"].values())
            orders.sort(key=lambda item: item.get("updated_at", ""), reverse=True)
            return copy.deepcopy(orders[:limit])

    async def get_orders_snapshot(self) -> list[dict[str, Any]]:
        async with self._lock:
            return copy.deepcopy(list(self._data["orders"].values()))

    async def create_payment_draft(self, payload: str, draft: dict[str, Any]) -> dict[str, Any]:
        async with self._lock:
            stored = copy.deepcopy(draft)
            stored["payload"] = payload
            stored["created_at"] = utc_now()
            self._data["payment_drafts"][payload] = stored
            await self._persist_locked()
            return copy.deepcopy(stored)

    async def get_payment_draft(self, payload: str) -> dict[str, Any] | None:
        async with self._lock:
            draft = self._data["payment_drafts"].get(payload)
            return copy.deepcopy(draft) if draft else None

    async def pop_payment_draft(self, payload: str) -> dict[str, Any] | None:
        async with self._lock:
            draft = self._data["payment_drafts"].pop(payload, None)
            if not draft:
                return None
            await self._persist_locked()
            return copy.deepcopy(draft)

    async def list_custom_styles(self) -> list[dict[str, Any]]:
        async with self._lock:
            styles = list(self._data["custom_styles"].values())
            styles.sort(key=lambda item: item.get("title", "").lower())
            return copy.deepcopy(styles)

    async def save_custom_style(self, style: dict[str, Any]) -> dict[str, Any]:
        async with self._lock:
            code = str(style["code"])
            self._data["custom_styles"][code] = copy.deepcopy(style)
            await self._persist_locked()
            return copy.deepcopy(self._data["custom_styles"][code])

    async def delete_custom_style(self, code: str) -> dict[str, Any] | None:
        async with self._lock:
            style = self._data["custom_styles"].pop(code, None)
            if not style:
                return None
            await self._persist_locked()
            return copy.deepcopy(style)

    async def create_consultation(self, consultation: dict[str, Any]) -> dict[str, Any]:
        async with self._lock:
            self._data["state"]["last_consult_seq"] += 1
            consult_id = f"C-{self._data['state']['last_consult_seq']:04d}"
            now = utc_now()

            payload = copy.deepcopy(consultation)
            payload.update(
                {
                    "consult_id": consult_id,
                    "created_at": now,
                    "updated_at": now,
                    "selected_style_codes": list(payload.get("selected_style_codes", [])),
                }
            )
            self._data["consultations"][consult_id] = payload

            await self._persist_locked()
            return copy.deepcopy(payload)

    async def get_consultation(self, consult_id: str) -> dict[str, Any] | None:
        async with self._lock:
            consultation = self._data["consultations"].get(consult_id)
            return copy.deepcopy(consultation) if consultation else None

    async def update_consultation(self, consult_id: str, **updates: Any) -> dict[str, Any] | None:
        async with self._lock:
            consultation = self._data["consultations"].get(consult_id)
            if not consultation:
                return None
            consultation.update(updates)
            consultation["updated_at"] = utc_now()
            await self._persist_locked()
            return copy.deepcopy(consultation)

    async def get_consultation_by_crm_message(self, message_id: int) -> dict[str, Any] | None:
        async with self._lock:
            for consultation in self._data["consultations"].values():
                if consultation.get("crm_message_id") == message_id:
                    return copy.deepcopy(consultation)
            return None

    async def record_feedback(self, order_id: str, feedback: str) -> dict[str, Any] | None:
        return await self.update_order(order_id, feedback=feedback, feedback_at=utc_now())

    async def stats(self) -> dict[str, int]:
        async with self._lock:
            orders = list(self._data["orders"].values())
            completed_orders = [order for order in orders if order.get("status") == "completed"]
            rated_orders = [order for order in completed_orders if order.get("feedback") in {"like", "dislike"}]
            return {
                "users_total": len(self._data["users"]),
                "orders_total": len(orders),
                "orders_completed": len(completed_orders),
                "orders_manual": sum(1 for order in orders if order.get("result_mode") == "assistant"),
                "orders_ai": sum(1 for order in orders if order.get("result_mode") == "ai"),
                "orders_pending": sum(
                    1
                    for order in orders
                    if order.get("status") in {"awaiting_manual_claim", "manual_in_progress", "ai_processing"}
                ),
                "orders_failed": sum(1 for order in orders if order.get("status") in {"failed", "expired"}),
                "feedback_like": sum(1 for order in orders if order.get("feedback") == "like"),
                "feedback_dislike": sum(1 for order in orders if order.get("feedback") == "dislike"),
                "feedback_unrated": sum(1 for order in completed_orders if order.get("feedback") not in {"like", "dislike"}),
                "feedback_rated_total": len(rated_orders),
            }

    async def reaction_stats(self) -> dict[str, Any]:
        async with self._lock:
            completed_orders = [order for order in self._data["orders"].values() if order.get("status") == "completed"]
            likes = [order for order in completed_orders if order.get("feedback") == "like"]
            dislikes = [order for order in completed_orders if order.get("feedback") == "dislike"]
            rated = likes + dislikes
            by_style: dict[str, dict[str, int | str]] = {}

            for order in completed_orders:
                title = order.get("style_title") or "Без стиля"
                stats = by_style.setdefault(
                    title,
                    {
                        "style_title": title,
                        "completed": 0,
                        "like": 0,
                        "dislike": 0,
                    },
                )
                stats["completed"] = int(stats["completed"]) + 1
                if order.get("feedback") == "like":
                    stats["like"] = int(stats["like"]) + 1
                elif order.get("feedback") == "dislike":
                    stats["dislike"] = int(stats["dislike"]) + 1

            top_styles = sorted(
                by_style.values(),
                key=lambda item: (int(item["like"]) - int(item["dislike"]), int(item["completed"])),
                reverse=True,
            )[:5]

            return {
                "completed_total": len(completed_orders),
                "rated_total": len(rated),
                "like_total": len(likes),
                "dislike_total": len(dislikes),
                "unrated_total": sum(1 for order in completed_orders if order.get("feedback") not in {"like", "dislike"}),
                "top_styles": copy.deepcopy(top_styles),
            }


    async def save_web_order(self, order: dict[str, Any]) -> dict[str, Any]:
        async with self._lock:
            key = order["order_key"]
            self._data["web_orders"][key] = copy.deepcopy(order)
            await self._persist_locked()
            return copy.deepcopy(order)

    async def get_web_order(self, order_key: str) -> dict[str, Any] | None:
        async with self._lock:
            order = self._data["web_orders"].get(order_key)
            return copy.deepcopy(order) if order else None

    async def update_web_order(self, order_key: str, **updates: Any) -> dict[str, Any] | None:
        async with self._lock:
            order = self._data["web_orders"].get(order_key)
            if not order:
                return None
            order.update(updates)
            await self._persist_locked()
            return copy.deepcopy(order)

    async def list_web_orders(self) -> list[dict[str, Any]]:
        async with self._lock:
            return [copy.deepcopy(o) for k, o in self._data["web_orders"].items() if not k.startswith("__")]


storage = Storage(settings.storage_path)
