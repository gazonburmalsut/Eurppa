from __future__ import annotations

import asyncio
import contextlib
import logging
from urllib.request import getproxies

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramNetworkError
from aiogram.types import BotCommand, BotCommandScopeAllPrivateChats, BotCommandScopeChat

from config import settings
from handler_admin import router as admin_router
from handler_user import router as user_router
from Utils.order_service import start_housekeeping
from web_orders import start_web_server


STARTUP_REQUEST_TIMEOUT = 20
STARTUP_RETRY_DELAY_SEC = 5


def build_session() -> AiohttpSession:
    proxies = getproxies()
    proxy = proxies.get("https") or proxies.get("http")
    if proxy:
        logging.info("Using system proxy for Telegram API: %s", proxy)
        return AiohttpSession(proxy=proxy)
    return AiohttpSession()


async def set_bot_commands(bot: Bot, request_timeout: int) -> None:
    await bot.set_my_commands(
        commands=[
            BotCommand(command="start", description="🏠 Главное меню"),
            BotCommand(command="help", description="📖 Как пользоваться ботом"),
            BotCommand(command="order", description="📸 Начать новую съёмку"),
            BotCommand(command="balance", description="💰 Остаток генераций"),
            BotCommand(command="rules", description="📋 Условия использования"),
            BotCommand(command="status", description="🔍 Проверить последний заказ"),
            BotCommand(command="cancel", description="🗑 Сбросить черновик"),
        ],
        scope=BotCommandScopeAllPrivateChats(),
        request_timeout=request_timeout,
    )

    await bot.set_my_commands(
        commands=[
            BotCommand(command="crm", description="CRM-панель"),
            BotCommand(command="stats", description="Статистика реакций"),
            BotCommand(command="crib", description="Шпаргалка по стилям"),
            BotCommand(command="prices", description="Текущие цены"),
            BotCommand(command="setprice", description="Сменить цену опции"),
            BotCommand(command="shift", description="Включить или выключить смену"),
            BotCommand(command="orders", description="Открыть или закрыть прием заказов"),
            BotCommand(command="free", description="Вкл/выкл бесплатный тест"),
            BotCommand(command="payments", description="Подменю платежей"),
            BotCommand(command="genmode", description="Подменю генерации (AI)"),
            BotCommand(command="history", description="История заказов"),
            BotCommand(command="deleteorder", description="Удалить заказ"),
            BotCommand(command="take", description="Взять заказ вручную"),
            BotCommand(command="return", description="Вернуть заказ в очередь"),
            BotCommand(command="badrefs", description="Запросить новые фото"),
            BotCommand(command="ai", description="Передать заказ в AI (можно: /ai pro)"),
            BotCommand(command="done", description="Закрыть заказ"),
            BotCommand(command="crmhelp", description="Инструкция по CRM"),
        ],
        scope=BotCommandScopeChat(chat_id=settings.crm_chat_id),
        request_timeout=request_timeout,
    )


async def prepare_bot(bot: Bot) -> None:
    while True:
        try:
            await set_bot_commands(bot, request_timeout=STARTUP_REQUEST_TIMEOUT)
            await bot.delete_webhook(
                drop_pending_updates=False,
                request_timeout=STARTUP_REQUEST_TIMEOUT,
            )
            return
        except TelegramNetworkError as exc:
            logging.warning(
                "Telegram API is unavailable during startup: %s. Retrying in %s seconds.",
                exc,
                STARTUP_RETRY_DELAY_SEC,
            )
            await asyncio.sleep(STARTUP_RETRY_DELAY_SEC)


async def main() -> None:
    if not settings.bot_token:
        raise RuntimeError("BOT_TOKEN is empty. Set it in Railway Variables or local .env before starting the bot.")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    logging.info("Using storage file: %s", settings.storage_path)

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        session=build_session(),
    )
    try:
        dp = Dispatcher()
        dp.include_router(admin_router)
        dp.include_router(user_router)

        await prepare_bot(bot)
        start_housekeeping(bot)

        # Start web API for website orders (Railway provides PORT env var)
        import os
        web_port = int(os.getenv("PORT", "8080"))
        web_runner = await start_web_server(bot=bot, port=web_port)
        try:
            await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
        finally:
            await web_runner.cleanup()
    finally:
        with contextlib.suppress(Exception):
            await bot.session.close()


if __name__ == "__main__":
    asyncio.run(main())
