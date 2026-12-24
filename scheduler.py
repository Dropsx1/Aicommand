from __future__ import annotations

import asyncio
import logging

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from config import Config
from copy_kit import RECOVERY_CTA_LABEL, recovery_text
from db import Database
from redirector import build_tracked_cta_url

logger = logging.getLogger(__name__)


async def process_due_recoveries(
    bot: Bot,
    db: Database,
    config: Config,
) -> dict[str, int]:
    """
    Find users who completed Step 3 >= RECOVERY_DELAY_MIN ago without clicking out,
    atomically claim each session, and send strictly ONE follow-up DM with sub4=followup_1.
    """
    summary = {"checked": 0, "sent": 0, "blocked": 0, "failed": 0, "skipped": 0}
    candidates = await db.get_due_recovery_sessions(delay_minutes=config.recovery_delay_min)
    summary["checked"] = len(candidates)

    for session in candidates:
        session_id = int(session["id"])
        user_id = int(session["user_id"])

        claimed = await db.claim_recovery_session(session_id)
        if not claimed:
            summary["skipped"] += 1
            continue

        cta_url = await build_tracked_cta_url(
            db,
            config,
            session_id=session_id,
            user_id=user_id,
            sub1=session["sub1"],
            sub2=session["sub2"],
            sub3=session["sub3"],
            sub4="followup_1",
        )
        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [InlineKeyboardButton(text=RECOVERY_CTA_LABEL, url=cta_url)]
            ]
        )
        text = recovery_text(session["sub2"], session["sub3"])

        try:
            await bot.send_message(
                chat_id=user_id,
                text=text,
                reply_markup=keyboard,
                disable_web_page_preview=True,
            )
            await db.update_recovery_status(session_id, "sent")
            summary["sent"] += 1
            logger.info("Sent recovery ping to user_id=%d session_id=%d", user_id, session_id)
        except TelegramForbiddenError:
            await db.update_recovery_status(session_id, "blocked")
            summary["blocked"] += 1
            logger.info("User blocked bot during recovery ping: user_id=%d", user_id)
        except (TelegramBadRequest, Exception) as exc:
            await db.update_recovery_status(session_id, "failed")
            summary["failed"] += 1
            logger.warning(
                "Recovery ping failed for user_id=%d session_id=%d: %s",
                user_id,
                session_id,
                exc,
            )

    return summary


async def run_recovery_loop(
    bot: Bot,
    db: Database,
    config: Config,
    stop_event: asyncio.Event | None = None,
) -> None:
    logger.info(
        "Recovery scheduler started (delay=%dm, interval=%ds)",
        config.recovery_delay_min,
        config.recovery_check_interval_sec,
    )
    while True:
        if stop_event is not None and stop_event.is_set():
            break

        try:
            result = await process_due_recoveries(bot, db, config)
            if result["checked"] > 0:
                logger.info("Recovery cycle summary: %s", result)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Unhandled error in recovery cycle: %s", exc)

        if stop_event is not None:
            try:
                await asyncio.wait_for(
                    stop_event.wait(),
                    timeout=config.recovery_check_interval_sec,
                )
                break
            except asyncio.TimeoutError:
                continue
        else:
            await asyncio.sleep(config.recovery_check_interval_sec)
