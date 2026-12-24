from __future__ import annotations

import asyncio
import logging

from aiogram import F, Router
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import Config, sanitize_sub_id
from copy_kit import (
    BROWSING_SWITCH_CTA_LABEL,
    BROWSING_TEXT,
    LOOK_LABELS,
    LOOK_OPTIONS,
    READINESS_OPTIONS,
    REVEAL_CTA_LABEL,
    SEARCHING_TEXT,
    VIBE_LABELS,
    VIBE_OPTIONS,
    reveal_caption,
    step1_text,
    step2_text,
    step3_text,
)
from db import Database
from redirector import build_tracked_cta_url

logger = logging.getLogger(__name__)
router = Router(name="quiz")


def step1_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data=f"quiz:s1:{code}")]
            for code, label in VIBE_OPTIONS
        ]
    )


def step2_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data=f"quiz:s2:{code}")]
            for code, label in LOOK_OPTIONS
        ]
    )


def step3_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data=f"quiz:s3:{code}")]
            for code, label in READINESS_OPTIONS
        ]
    )


def browsing_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=BROWSING_SWITCH_CTA_LABEL,
                    callback_data="quiz:s3:ready",
                )
            ]
        ]
    )


def cta_keyboard(url: str, label: str = REVEAL_CTA_LABEL) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=label, url=url)]]
    )


def _extract_start_payload(message: Message, command: CommandObject | None) -> str | None:
    if command is not None and command.args:
        return command.args
    if message.text:
        parts = message.text.split(maxsplit=1)
        if len(parts) > 1:
            return parts[1]
    return None


@router.message(CommandStart())
async def handle_start(
    message: Message,
    db: Database,
    config: Config,
    command: CommandObject | None = None,
) -> None:
    user = message.from_user
    if user is None:
        return

    raw_payload = _extract_start_payload(message, command)
    sub1 = sanitize_sub_id(raw_payload, default="organic")

    await db.upsert_user(
        user_id=user.id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        sub1=sub1,
    )
    await db.create_session(user_id=user.id, sub1=sub1)

    await message.answer(
        text=step1_text(user.first_name),
        reply_markup=step1_keyboard(),
    )


@router.callback_query(F.data.startswith("quiz:start"))
async def handle_quiz_start_callback(
    callback: CallbackQuery,
    db: Database,
    config: Config,
) -> None:
    await callback.answer()
    user = callback.from_user
    if user is None or callback.message is None:
        return

    parts = (callback.data or "").split(":", 2)
    raw_sub1 = parts[2] if len(parts) == 3 and parts[2] else None
    stored_sub1 = await db.get_user_last_sub1(user.id, default="join_req")
    sub1 = sanitize_sub_id(raw_sub1, default=stored_sub1)

    await db.upsert_user(
        user_id=user.id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
        sub1=sub1,
    )
    await db.create_session(user_id=user.id, sub1=sub1)

    await callback.bot.send_message(
        chat_id=callback.message.chat.id,
        text=step1_text(user.first_name),
        reply_markup=step1_keyboard(),
    )


@router.callback_query(F.data.startswith("quiz:s1:"))
async def handle_step1(
    callback: CallbackQuery,
    db: Database,
    config: Config,
) -> None:
    vibe_code = (callback.data or "").split(":", 2)[2]
    if vibe_code not in VIBE_LABELS:
        await callback.answer("Please choose one of the vibe options.", show_alert=False)
        return

    await callback.answer()
    user = callback.from_user
    if user is None or callback.message is None:
        return

    session = await db.ensure_active_session(
        user_id=user.id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
    )
    await db.record_step1(int(session["id"]), vibe_code)

    chat_id = callback.message.chat.id
    await callback.bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)
    await asyncio.sleep(config.typing_delay_sec)

    await callback.bot.send_message(
        chat_id=chat_id,
        text=step2_text(vibe_code),
        reply_markup=step2_keyboard(),
    )


@router.callback_query(F.data.startswith("quiz:s2:"))
async def handle_step2(
    callback: CallbackQuery,
    db: Database,
    config: Config,
) -> None:
    look_code = (callback.data or "").split(":", 2)[2]
    if look_code not in LOOK_LABELS:
        await callback.answer("Please choose one of the style options.", show_alert=False)
        return

    await callback.answer()
    user = callback.from_user
    if user is None or callback.message is None:
        return

    session = await db.ensure_active_session(
        user_id=user.id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
    )
    await db.record_step2(int(session["id"]), look_code)

    vibe_code = session.get("sub2") or "playful"
    await callback.bot.send_message(
        chat_id=callback.message.chat.id,
        text=step3_text(vibe_code, look_code),
        reply_markup=step3_keyboard(),
    )


@router.callback_query(F.data.startswith("quiz:s3:"))
async def handle_step3(
    callback: CallbackQuery,
    db: Database,
    config: Config,
) -> None:
    readiness = (callback.data or "").split(":", 2)[2]
    if readiness not in {"ready", "browsing"}:
        await callback.answer("Please pick an option.", show_alert=False)
        return

    await callback.answer()
    user = callback.from_user
    if user is None or callback.message is None:
        return

    session = await db.ensure_active_session(
        user_id=user.id,
        username=user.username,
        first_name=user.first_name,
        last_name=user.last_name,
    )
    session_id = int(session["id"])
    await db.record_step3(session_id, readiness)

    chat_id = callback.message.chat.id
    if readiness == "browsing":
        await callback.bot.send_message(
            chat_id=chat_id,
            text=BROWSING_TEXT,
            reply_markup=browsing_keyboard(),
        )
        return

    search_msg = await callback.bot.send_message(
        chat_id=chat_id,
        text=SEARCHING_TEXT,
    )
    await asyncio.sleep(config.reveal_delay_sec)

    fresh_session = await db.get_session(session_id) or session
    vibe_code = fresh_session.get("sub2") or "playful"
    look_code = fresh_session.get("sub3") or "glam"

    cta_url = await build_tracked_cta_url(
        db,
        config,
        session_id=session_id,
        user_id=user.id,
        sub1=str(fresh_session["sub1"]),
        sub2=fresh_session.get("sub2"),
        sub3=fresh_session.get("sub3"),
        sub4="quiz_reveal",
    )
    caption = reveal_caption(vibe_code, look_code)
    keyboard = cta_keyboard(cta_url, REVEAL_CTA_LABEL)

    sent_photo = False
    if config.hero_image_url:
        try:
            await callback.bot.send_photo(
                chat_id=chat_id,
                photo=config.hero_image_url,
                caption=caption,
                reply_markup=keyboard,
            )
            sent_photo = True
        except (TelegramBadRequest, TelegramNetworkError, Exception) as exc:
            logger.warning("Hero image delivery failed (%s); using text fallback", exc)

    if not sent_photo:
        await callback.bot.send_message(
            chat_id=chat_id,
            text=caption,
            reply_markup=keyboard,
            disable_web_page_preview=True,
        )

    await db.mark_reveal_sent(session_id)

    try:
        await callback.bot.delete_message(chat_id=chat_id, message_id=search_msg.message_id)
    except Exception:
        pass
