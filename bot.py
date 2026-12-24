from __future__ import annotations

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from config import load_config
from db import Database
from handlers import admin, join_request, quiz
from redirector import create_redirector_app, start_redirector_server
from scheduler import run_recovery_loop

logger = logging.getLogger(__name__)


async def main() -> None:
    config = load_config(require_bot_token=True)
    logging.basicConfig(
        level=getattr(logging, config.log_level, logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    db = Database(config.db_path)
    await db.connect(default_split_weight_a=config.split_weight_a)

    bot = Bot(
        token=config.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp["db"] = db
    dp["config"] = config

    dp.include_router(admin.router)
    dp.include_router(join_request.router)
    dp.include_router(quiz.router)

    stop_event = asyncio.Event()
    recovery_task = asyncio.create_task(
        run_recovery_loop(bot=bot, db=db, config=config, stop_event=stop_event),
        name="recovery-scheduler",
    )

    runner = None
    if config.enable_redirector:
        app = create_redirector_app(db=db, config=config)
        runner = await start_redirector_server(
            app,
            host=config.redirect_host,
            port=config.redirect_port,
        )

    allowed_updates = ["message", "callback_query", "chat_join_request"]
    logger.info("Starting Telegram funnel bot polling (allowed_updates=%s)", allowed_updates)

    try:
        await dp.start_polling(bot, allowed_updates=allowed_updates)
    finally:
        logger.info("Shutting down services...")
        stop_event.set()
        recovery_task.cancel()
        try:
            await recovery_task
        except asyncio.CancelledError:
            pass

        if runner is not None:
            await runner.cleanup()

        await db.close()
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
