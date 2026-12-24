from __future__ import annotations

import logging

from aiogram import Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import ChatJoinRequest, InlineKeyboardButton, InlineKeyboardMarkup

from config import Config, sanitize_sub_id
from copy_kit import JOIN_REQUEST_CTA_LABEL, join_request_dm_text
from db import Database

logger = logging.getLogger(__name__)
router = Router(name="join_request")


@router.chat_join_request()
async def handle_chat_join_request(
    event: ChatJoinRequest,
    db: Database,
    config: Config,
) -> None:
    if config.private_channel_id is not None and event.chat.id != config.private_channel_id:
        logger.debug(
            "Ignoring join request for chat_id=%s (configured=%s)",
            event.chat.id,
            config.private_channel_id,
        )
        return

    user = event.from_user
    invite_name = event.invite_link.name if event.invite_link else None
    sub1 = sanitize_sub_id(invite_name, default="join_req")

    approved = False
    try:
        await event.bot.approve_chat_join_request(
            chat_id=event.chat.id,
            user_id=user.id,
        )
        approved = True
    except TelegramBadRequest as exc:
        logger.warning(
            "Could not approve join request for user_id=%d chat_id=%d: %s",
            user.id,
            event.chat.id,
            exc,
        )

    await db.upsert_user(
        user_id=user.id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        sub1=sub1,
    )

    callback_sub1 = sub1[:48]
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=JOIN_REQUEST_CTA_LABEL,
                    callback_data=f"quiz:start:{callback_sub1}",
                )
            ]
        ]
    )

    dm_status = "sent"
    try:
        await event.bot.send_message(
            chat_id=user.id,
            text=join_request_dm_text(user.first_name),
            reply_markup=keyboard,
        )
    except TelegramForbiddenError:
        dm_status = "blocked"
        logger.info("Join-request DM blocked by user_id=%d", user.id)
    except TelegramBadRequest as exc:
        dm_status = "failed"
        logger.warning("Join-request DM failed for user_id=%d: %s", user.id, exc)

    await db.record_join_request(
        user_id=user.id,
        chat_id=event.chat.id,
        invite_link_name=invite_name,
        sub1=sub1,
        approved=approved,
        dm_status=dm_status,
    )
