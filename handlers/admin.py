from __future__ import annotations

from html import escape

from aiogram import Router
from aiogram.filters import Command, CommandObject
from aiogram.types import Message

from config import Config
from db import Database

router = Router(name="admin")

MAX_TELEGRAM_MSG_LEN = 3900


def _extract_args(message: Message, command: CommandObject | None) -> str:
    if command is not None and command.args is not None:
        return command.args.strip()
    if message.text:
        parts = message.text.split(maxsplit=1)
        if len(parts) > 1:
            return parts[1].strip()
    return ""


def _chunk_lines(lines: list[str], max_len: int = MAX_TELEGRAM_MSG_LEN) -> list[str]:
    chunks: list[str] = []
    current: list[str] = []
    current_len = 0
    for line in lines:
        add_len = len(line) + (1 if current else 0)
        if current and current_len + add_len > max_len:
            chunks.append("\n".join(current))
            current = [line]
            current_len = len(line)
        else:
            current.append(line)
            current_len += add_len
    if current:
        chunks.append("\n".join(current))
    return chunks


def format_stats_report(stats: dict, weight_a: int) -> list[str]:
    days = stats["days"]
    window_label = f"Last {days} day(s)" if days is not None else "All-time"
    ov = stats["overall"]
    variants = stats["variants"]

    lines = [
        f"<b>Funnel Stats — {escape(window_label)}</b>",
        "",
        "<b>Overall</b>",
        f"• Starts: <b>{ov['starts']}</b> | Join Reqs: <b>{stats['join_requests']}</b>",
        f"• Step 1 (Vibe): <b>{ov['step1']}</b> (drop-off: {ov['dropoff_start_to_1_pct']}%)",
        f"• Step 2 (Look): <b>{ov['step2']}</b> (drop-off: {ov['dropoff_1_to_2_pct']}%)",
        f"• Step 3 (Gate): <b>{ov['step3']}</b> (drop-off: {ov['dropoff_2_to_3_pct']}%)",
        f"  └ Ready (18+): <b>{ov['ready']}</b> | Just Browsing: <b>{ov['browsing']}</b>",
        f"• Step 1→3 Completion: <b>{ov['step1_to_3_pct']}%</b>",
        f"• Click-outs: <b>{ov['clicks']}</b> (CTR vs Starts: {ov['click_through_pct']}%)",
        (
            f"• Recovery Sent: <b>{ov['recovery_sent']}</b> (blocked: {ov['recovery_blocked']}) | "
            f"Recovery Clicks: <b>{ov['recovery_clicks']}</b> ({ov['recovery_ctr_pct']}%)"
        ),
        (
            f"• Live Split: <b>A {weight_a}% / B {100 - weight_a}%</b> | "
            f"Logged Clicks: A={variants['A']}, B={variants['B']}"
        ),
    ]

    by_sub1 = stats["by_sub1"]
    if not by_sub1:
        lines.extend(["", "<i>No funnel sessions recorded in this window.</i>"])
        return _chunk_lines(lines)

    lines.extend(["", "<b>Breakdown by sub1</b>"])
    for row in by_sub1:
        lines.append(
            f"• <code>{escape(row['sub1'])}</code> — "
            f"Starts: {row['starts']} | S1: {row['step1']} (-{row['dropoff_start_to_1_pct']}%) | "
            f"S2: {row['step2']} (-{row['dropoff_1_to_2_pct']}%) | "
            f"S3: {row['step3']} (-{row['dropoff_2_to_3_pct']}%) | "
            f"Browsing: {row['browsing']} | S1→S3: {row['step1_to_3_pct']}% | "
            f"Clicks: {row['clicks']} | Rec: {row['recovery_sent']}→{row['recovery_clicks']}"
        )

    return _chunk_lines(lines)


@router.message(Command("stats"))
async def handle_stats(
    message: Message,
    db: Database,
    config: Config,
    command: CommandObject | None = None,
) -> None:
    if message.from_user is None or not config.is_admin(message.from_user.id):
        return

    raw_args = _extract_args(message, command)
    days: int | None = None
    if raw_args:
        try:
            days = int(raw_args.split()[0])
            if days < 1:
                raise ValueError
        except ValueError:
            await message.answer("Usage: <code>/stats</code> or <code>/stats 7</code> (positive integer days).")
            return

    stats = await db.get_funnel_stats(days=days)
    weight_a = await db.get_split_weight_a(default=config.split_weight_a)
    for chunk in format_stats_report(stats, weight_a):
        await message.answer(chunk)


@router.message(Command("split"))
async def handle_split(
    message: Message,
    db: Database,
    config: Config,
    command: CommandObject | None = None,
) -> None:
    if message.from_user is None or not config.is_admin(message.from_user.id):
        return

    raw_args = _extract_args(message, command)
    if not raw_args:
        weight_a = await db.get_split_weight_a(default=config.split_weight_a)
        weight_b = 100 - weight_a
        stats = await db.get_funnel_stats(days=None)
        variants = stats["variants"]
        offer_b_line = (
            f"<code>{escape(config.smartlink_b_url)}</code>"
            if config.smartlink_b_url
            else "<i>Not configured (100% routes to Offer A)</i>"
        )
        await message.answer(
            "<b>Smartlink Split Configuration</b>\n\n"
            f"• Offer A Weight: <b>{weight_a}%</b> (clicks: {variants['A']})\n"
            f"  {escape(config.smartlink_a_url)}\n"
            f"• Offer B Weight: <b>{weight_b}%</b> (clicks: {variants['B']})\n"
            f"  {offer_b_line}\n\n"
            "Update live without restarting: <code>/split 70 30</code>"
        )
        return

    parts = raw_args.split()
    if len(parts) != 2:
        await message.answer("Usage: <code>/split 50 50</code> or <code>/split 70 30</code> (must sum to 100).")
        return

    try:
        weight_a = int(parts[0])
        weight_b = int(parts[1])
    except ValueError:
        await message.answer("Both weights must be integers summing to 100. Example: <code>/split 70 30</code>")
        return

    if weight_a < 0 or weight_b < 0 or (weight_a + weight_b) != 100:
        await message.answer("Weights must be between 0 and 100 and sum to 100. Example: <code>/split 70 30</code>")
        return

    await db.set_split_weight_a(weight_a)
    note = (
        ""
        if config.smartlink_b_url
        else "\n\n<i>Note: SMARTLINK_B_URL is blank, so all traffic currently falls back to Offer A.</i>"
    )
    await message.answer(
        f"Updated live split weights: <b>Offer A {weight_a}% / Offer B {weight_b}%</b>.{note}"
    )
