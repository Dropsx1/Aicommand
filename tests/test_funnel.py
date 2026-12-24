from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
import pytest_asyncio
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.methods import SendMessage, SendPhoto
from aiohttp.test_utils import TestClient, TestServer

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from config import Config, load_config, sanitize_sub_id  # noqa: E402
from copy_kit import SEARCHING_TEXT  # noqa: E402
from db import Database  # noqa: E402
from handlers.admin import handle_split, handle_stats  # noqa: E402
from handlers.join_request import handle_chat_join_request  # noqa: E402
from handlers.quiz import (  # noqa: E402
    handle_quiz_start_callback,
    handle_start,
    handle_step1,
    handle_step2,
    handle_step3,
)
from redirector import (  # noqa: E402
    build_smartlink_url,
    build_tracked_cta_url,
    choose_offer,
    create_redirector_app,
)
from scheduler import process_due_recoveries  # noqa: E402


def make_config(**overrides) -> Config:
    defaults = dict(
        bot_token="123456:TEST_TOKEN",
        admin_ids=(999001,),
        private_channel_id=-1001234567890,
        db_path=":memory:",
        smartlink_a_url="https://offer-a.example.com/click?offer_id=101",
        smartlink_b_url="https://offer-b.example.com/click?offer_id=202",
        split_weight_a=50,
        redirect_base_url="https://go.example.com",
        redirect_host="127.0.0.1",
        redirect_port=8080,
        enable_redirector=True,
        sub1_param="sub1",
        sub2_param="sub2",
        sub3_param="sub3",
        sub4_param="sub4",
        variant_param="sub5",
        hero_image_url="https://cdn.example.com/hero.jpg",
        recovery_delay_min=20,
        recovery_check_interval_sec=60,
        typing_delay_sec=1.5,
        reveal_delay_sec=1.2,
        log_level="INFO",
    )
    defaults.update(overrides)
    return Config(**defaults)


@pytest_asyncio.fixture
async def db():
    database = Database(":memory:")
    await database.connect(default_split_weight_a=50)
    try:
        yield database
    finally:
        await database.close()


def make_user(user_id: int = 1001, first_name: str = "Alex", username: str = "alex99"):
    return SimpleNamespace(
        id=user_id,
        username=username,
        first_name=first_name,
        last_name=None,
    )


def make_message(text: str, user_id: int = 1001, chat_id: int | None = None):
    resolved_chat = user_id if chat_id is None else chat_id
    msg = MagicMock()
    msg.text = text
    msg.from_user = make_user(user_id=user_id)
    msg.chat = SimpleNamespace(id=resolved_chat)
    msg.answer = AsyncMock()
    return msg


def make_callback(data: str, user_id: int = 1001, chat_id: int | None = None):
    resolved_chat = user_id if chat_id is None else chat_id
    bot = MagicMock()
    bot.send_chat_action = AsyncMock()
    bot.send_message = AsyncMock(return_value=SimpleNamespace(message_id=777))
    bot.send_photo = AsyncMock(return_value=SimpleNamespace(message_id=778))
    bot.delete_message = AsyncMock()

    cb = MagicMock()
    cb.data = data
    cb.from_user = make_user(user_id=user_id)
    cb.message = SimpleNamespace(chat=SimpleNamespace(id=resolved_chat))
    cb.bot = bot
    cb.answer = AsyncMock()
    return cb


# ---------------------------------------------------------------------------
# 1. Schema & Sanitization Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_db_schema_tables_and_healthcheck(db: Database):
    assert await db.healthcheck() is True
    async with db.conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    ) as cur:
        tables = {row["name"] for row in await cur.fetchall()}

    expected = {
        "app_settings",
        "users",
        "join_requests",
        "funnel_sessions",
        "click_tokens",
        "click_events",
    }
    assert expected.issubset(tables)
    assert await db.get_split_weight_a() == 50


def test_sanitize_sub_id():
    assert sanitize_sub_id("ad_chname_1224") == "ad_chname_1224"
    assert sanitize_sub_id("s4s_chname_1224") == "s4s_chname_1224"
    assert sanitize_sub_id("d1_cta") == "d1_cta"
    assert sanitize_sub_id("VIP Promo / Dec 24!!") == "VIP_Promo_Dec_24"
    assert sanitize_sub_id("   ", default="organic") == "organic"
    assert sanitize_sub_id(None, default="join_req") == "join_req"
    assert sanitize_sub_id("$$$***", default="organic") == "organic"
    assert len(sanitize_sub_id("a" * 120)) == 64


# ---------------------------------------------------------------------------
# 2. Smartlink URL Builder & Parameter Name Mapping Tests
# ---------------------------------------------------------------------------


def test_url_builder_generic_crakrevenue_and_lospollos():
    generic_cfg = make_config()
    generic_url = build_smartlink_url(
        generic_cfg.smartlink_a_url,
        generic_cfg,
        sub1="ad_chname_1224",
        sub2="playful",
        sub3="luxury",
        sub4="quiz_reveal",
        variant="A",
    )
    qs = parse_qs(urlsplit(generic_url).query)
    assert qs["offer_id"] == ["101"]
    assert qs["sub1"] == ["ad_chname_1224"]
    assert qs["sub2"] == ["playful"]
    assert qs["sub3"] == ["luxury"]
    assert qs["sub4"] == ["quiz_reveal"]
    assert qs["sub5"] == ["A"]

    crak_cfg = make_config(
        sub1_param="aff_sub",
        sub2_param="aff_sub2",
        sub3_param="aff_sub3",
        sub4_param="aff_sub4",
        variant_param="aff_sub5",
    )
    crak_url = build_smartlink_url(
        "https://crak.example.com/go?c=999",
        crak_cfg,
        sub1="pinned",
        sub2="bold",
        sub3="glam",
        sub4="followup_1",
        variant="B",
    )
    crak_qs = parse_qs(urlsplit(crak_url).query)
    assert crak_qs["c"] == ["999"]
    assert crak_qs["aff_sub"] == ["pinned"]
    assert crak_qs["aff_sub2"] == ["bold"]
    assert crak_qs["aff_sub3"] == ["glam"]
    assert crak_qs["aff_sub4"] == ["followup_1"]
    assert crak_qs["aff_sub5"] == ["B"]

    lp_cfg = make_config(
        sub1_param="s1",
        sub2_param="s2",
        sub3_param="s3",
        sub4_param="s4",
        variant_param="s5",
    )
    lp_url = build_smartlink_url(
        "https://lp.example.com/smart",
        lp_cfg,
        sub1="s4s_chname_1224",
        sub2="sweet",
        sub3="girl_next_door",
        sub4="quiz_reveal",
        variant="A",
    )
    lp_qs = parse_qs(urlsplit(lp_url).query)
    assert lp_qs == {
        "s1": ["s4s_chname_1224"],
        "s2": ["sweet"],
        "s3": ["girl_next_door"],
        "s4": ["quiz_reveal"],
        "s5": ["A"],
    }


@pytest.mark.asyncio
async def test_tracked_cta_url_redirector_and_direct_fallback(db: Database):
    await db.upsert_user(user_id=10, username="u10", first_name="U", last_name=None, sub1="pinned")
    sid = await db.create_session(user_id=10, sub1="pinned")

    cfg_with_redirect = make_config(redirect_base_url="https://go.example.com")
    url_redirect = await build_tracked_cta_url(
        db,
        cfg_with_redirect,
        session_id=sid,
        user_id=10,
        sub1="pinned",
        sub2="bold",
        sub3="glam",
        sub4="quiz_reveal",
    )
    assert url_redirect.startswith("https://go.example.com/go/")
    token = url_redirect.rsplit("/", 1)[-1]
    assert await db.get_click_token(token) is not None

    cfg_direct = make_config(redirect_base_url="")
    url_direct = await build_tracked_cta_url(
        db,
        cfg_direct,
        session_id=sid,
        user_id=10,
        sub1="pinned",
        sub2="bold",
        sub3="glam",
        sub4="quiz_reveal",
        rng=lambda: 0.75,  # >= 50 -> Offer B
    )
    assert url_direct.startswith("https://offer-b.example.com/click")
    qs = parse_qs(urlsplit(url_direct).query)
    assert qs["sub1"] == ["pinned"]
    assert qs["sub4"] == ["quiz_reveal"]
    assert qs["sub5"] == ["B"]


def test_choose_offer_single_offer_fallback():
    cfg = make_config(smartlink_b_url="")
    assert choose_offer(cfg, 0, rng=lambda: 0.99) == ("A", cfg.smartlink_a_url)


# ---------------------------------------------------------------------------
# 3. Split-Test Redirector HTTP 302 + SQLite Click Logging Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_redirector_go_r_and_health_endpoints(db: Database):
    config = make_config(
        sub1_param="aff_sub",
        sub2_param="aff_sub2",
        sub3_param="aff_sub3",
        sub4_param="aff_sub4",
        variant_param="aff_sub5",
    )
    rolls = iter([0.10, 0.85, 0.20, 0.90])
    app = create_redirector_app(db, config, rng=lambda: next(rolls))

    await db.upsert_user(user_id=42, username="u42", first_name="Sam", last_name=None, sub1="d1_cta")
    sid = await db.create_session(user_id=42, sub1="d1_cta")
    reveal_token = await db.create_click_token(
        session_id=sid,
        user_id=42,
        sub1="d1_cta",
        sub2="mysterious",
        sub3="alt_edge",
        sub4="quiz_reveal",
    )
    recovery_token = await db.create_click_token(
        session_id=sid,
        user_id=42,
        sub1="d1_cta",
        sub2="mysterious",
        sub3="alt_edge",
        sub4="followup_1",
    )

    async with TestClient(TestServer(app)) as client:
        # /health
        resp_health = await client.get("/health")
        assert resp_health.status == 200
        health_json = await resp_health.json()
        assert health_json == {"status": "ok", "split_weight_a": 50, "split_weight_b": 50}

        # /go/<reveal_token> -> roll 0.10 -> Offer A
        resp_go_a = await client.get(f"/go/{reveal_token}", allow_redirects=False)
        assert resp_go_a.status == 302
        assert "no-store" in resp_go_a.headers.get("Cache-Control", "")
        loc_a = resp_go_a.headers["Location"]
        assert loc_a.startswith("https://offer-a.example.com/click")
        qs_a = parse_qs(urlsplit(loc_a).query)
        assert qs_a["aff_sub"] == ["d1_cta"]
        assert qs_a["aff_sub2"] == ["mysterious"]
        assert qs_a["aff_sub3"] == ["alt_edge"]
        assert qs_a["aff_sub4"] == ["quiz_reveal"]
        assert qs_a["aff_sub5"] == ["A"]

        session_after_reveal = await db.get_session(sid)
        assert session_after_reveal["clicked_at"] is not None
        assert session_after_reveal["click_variant"] == "A"
        assert session_after_reveal["recovery_clicked_at"] is None

        # /go/<recovery_token> -> roll 0.85 -> Offer B, sets recovery_clicked_at
        resp_go_b = await client.get(f"/go/{recovery_token}", allow_redirects=False)
        assert resp_go_b.status == 302
        loc_b = resp_go_b.headers["Location"]
        assert loc_b.startswith("https://offer-b.example.com/click")
        qs_b = parse_qs(urlsplit(loc_b).query)
        assert qs_b["aff_sub4"] == ["followup_1"]
        assert qs_b["aff_sub5"] == ["B"]

        session_after_rec = await db.get_session(sid)
        assert session_after_rec["recovery_clicked_at"] is not None

        # /go/<invalid> -> 404
        resp_404 = await client.get("/go/does-not-exist", allow_redirects=False)
        assert resp_404.status == 404

        # /r/<source> -> roll 0.20 (A), then live weight change to 0% A -> always B
        resp_r_a = await client.get("/r/bio_link?sub4=bio", allow_redirects=False)
        assert resp_r_a.status == 302
        assert resp_r_a.headers["Location"].startswith("https://offer-a.example.com/click")

        await db.set_split_weight_a(0)
        resp_r_b = await client.get("/r/bio_link", allow_redirects=False)
        assert resp_r_b.status == 302
        assert resp_r_b.headers["Location"].startswith("https://offer-b.example.com/click")


# ---------------------------------------------------------------------------
# 4. 20-Minute Recovery Scheduler & Strictly One-Time Guarantee Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_recovery_scheduler_eligibility_and_one_time_guarantee(db: Database):
    config = make_config(recovery_delay_min=20)

    # Seed 5 users:
    # 1: ready, 25 min ago, unclicked -> SHOULD RECEIVE (once)
    # 2: browsing, 30 min ago, unclicked -> SHOULD RECEIVE (once)
    # 3: ready, 10 min ago, unclicked -> TOO RECENT
    # 4: ready, 25 min ago, already clicked -> ALREADY CLICKED
    # 5: ready, 25 min ago, user blocks bot -> MARKED BLOCKED, NEVER RETRIED
    for uid in (1, 2, 3, 4, 5):
        await db.upsert_user(user_id=uid, username=f"u{uid}", first_name="U", last_name=None, sub1="pinned")

    s1 = await db.create_session(user_id=1, sub1="pinned")
    s1_dup = await db.create_session(user_id=1, sub1="pinned")  # duplicate session for same user
    s2 = await db.create_session(user_id=2, sub1="pinned")
    s3 = await db.create_session(user_id=3, sub1="pinned")
    s4 = await db.create_session(user_id=4, sub1="pinned")
    s5 = await db.create_session(user_id=5, sub1="pinned")

    for sid, vibe, look, readiness, age_min in (
        (s1, "playful", "glam", "ready", 26),
        (s1_dup, "bold", "luxury", "ready", 25),
        (s2, "sweet", "girl_next_door", "browsing", 30),
        (s3, "bold", "glam", "ready", 10),
        (s4, "mysterious", "alt_edge", "ready", 25),
        (s5, "playful", "luxury", "ready", 25),
    ):
        await db.conn.execute(
            """
            UPDATE funnel_sessions
            SET sub2 = ?, sub3 = ?, readiness = ?,
                step1_at = datetime('now', ?),
                step2_at = datetime('now', ?),
                step3_at = datetime('now', ?)
            WHERE id = ?
            """,
            (vibe, look, readiness, f"-{age_min} minutes", f"-{age_min} minutes", f"-{age_min} minutes", sid),
        )

    await db.conn.execute(
        "UPDATE funnel_sessions SET clicked_at = CURRENT_TIMESTAMP WHERE id = ?",
        (s4,),
    )
    await db.conn.commit()

    bot = MagicMock()

    async def fake_send_message(chat_id, text, reply_markup=None, disable_web_page_preview=True):
        if chat_id == 5:
            raise TelegramForbiddenError(
                method=SendMessage(chat_id=chat_id, text=text),
                message="Forbidden: bot was blocked by the user",
            )
        return SimpleNamespace(message_id=100 + chat_id)

    bot.send_message = AsyncMock(side_effect=fake_send_message)

    # First pass: users 1, 2 sent (only ONE message for user 1 despite 2 sessions); user 5 blocked
    first_run = await process_due_recoveries(bot, db, config)
    assert first_run == {"checked": 3, "sent": 2, "blocked": 1, "failed": 0, "skipped": 0}
    sent_chat_ids = [call.kwargs["chat_id"] for call in bot.send_message.call_args_list]
    assert sorted(sent_chat_ids) == [1, 2, 5]

    # Verify fresh click token with sub4=followup_1 was created for user 1's latest session
    async with db.conn.execute(
        "SELECT sub4 FROM click_tokens WHERE session_id = ?",
        (s1_dup,),
    ) as cur:
        tok = await cur.fetchone()
    assert tok is not None and tok["sub4"] == "followup_1"

    # Verify statuses in DB
    assert (await db.get_session(s1_dup))["recovery_status"] == "sent"
    assert (await db.get_session(s2))["recovery_status"] == "sent"
    assert (await db.get_session(s5))["recovery_status"] == "blocked"
    assert (await db.get_session(s3))["recovery_status"] is None
    assert (await db.get_session(s4))["recovery_status"] is None

    # Second pass (simulating restart / next loop tick): strictly ZERO messages sent!
    bot.send_message.reset_mock()
    second_run = await process_due_recoveries(bot, db, config)
    assert second_run == {"checked": 0, "sent": 0, "blocked": 0, "failed": 0, "skipped": 0}
    bot.send_message.assert_not_called()

    # Atomic claim cannot succeed twice on the same session
    s6 = await db.create_session(user_id=3, sub1="pinned")
    await db.record_step3(s6, "ready")
    assert await db.claim_recovery_session(s6) is True
    assert await db.claim_recovery_session(s6) is False


# ---------------------------------------------------------------------------
# 5. /stats Aggregation by sub1 & /split Live Update Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_stats_aggregation_by_sub1_and_admin_commands(db: Database):
    config = make_config(admin_ids=(999001,))

    for uid in range(1, 7):
        await db.upsert_user(user_id=uid, username=f"u{uid}", first_name="U", last_name=None, sub1="ad_chname_1224")

    # Source 1: ad_chname_1224 -> 4 starts, 3 step1, 2 step2, 2 step3 (1 ready clicked, 1 browsing recovered+clicked)
    s1 = await db.create_session(user_id=1, sub1="ad_chname_1224")  # drops before step1
    s2 = await db.create_session(user_id=2, sub1="ad_chname_1224")  # stops at step1
    s3 = await db.create_session(user_id=3, sub1="ad_chname_1224")  # completes ready + clicks
    s4 = await db.create_session(user_id=4, sub1="ad_chname_1224")  # browsing + recovery sent + recovery clicked

    await db.record_step1(s2, "playful")

    await db.record_step1(s3, "bold")
    await db.record_step2(s3, "glam")
    await db.record_step3(s3, "ready")
    tok3 = await db.create_click_token(
        session_id=s3, user_id=3, sub1="ad_chname_1224", sub2="bold", sub3="glam", sub4="quiz_reveal"
    )
    await db.record_token_click(token=tok3, variant="A", destination_url="https://offer-a.example.com")

    await db.record_step1(s4, "sweet")
    await db.record_step2(s4, "luxury")
    await db.record_step3(s4, "browsing")
    await db.claim_recovery_session(s4)
    await db.update_recovery_status(s4, "sent")
    tok4 = await db.create_click_token(
        session_id=s4, user_id=4, sub1="ad_chname_1224", sub2="sweet", sub3="luxury", sub4="followup_1"
    )
    await db.record_token_click(token=tok4, variant="B", destination_url="https://offer-b.example.com")

    # Source 2: pinned -> 1 recent start completing step3, plus 1 old session (15 days ago)
    s5 = await db.create_session(user_id=5, sub1="pinned")
    await db.record_step1(s5, "mysterious")
    await db.record_step2(s5, "alt_edge")
    await db.record_step3(s5, "ready")

    s6 = await db.create_session(user_id=6, sub1="pinned")
    await db.conn.execute(
        "UPDATE funnel_sessions SET started_at = datetime('now', '-15 days') WHERE id = ?",
        (s6,),
    )
    await db.conn.commit()

    # Verify all-time stats
    all_stats = await db.get_funnel_stats(days=None)
    assert all_stats["overall"]["starts"] == 6
    assert all_stats["variants"] == {"A": 1, "B": 1}

    # Verify 7-day window excludes the 15-day-old session
    stats_7d = await db.get_funnel_stats(days=7)
    assert stats_7d["overall"]["starts"] == 5
    by_src = {r["sub1"]: r for r in stats_7d["by_sub1"]}

    ad = by_src["ad_chname_1224"]
    assert ad["starts"] == 4
    assert ad["step1"] == 3
    assert ad["step2"] == 2
    assert ad["step3"] == 2
    assert ad["ready"] == 1
    assert ad["browsing"] == 1
    assert ad["clicks"] == 2
    assert ad["recovery_sent"] == 1
    assert ad["recovery_clicks"] == 1
    assert ad["step1_to_3_pct"] == 66.7
    assert ad["dropoff_start_to_1_pct"] == 25.0
    assert ad["dropoff_1_to_2_pct"] == 33.3
    assert ad["dropoff_2_to_3_pct"] == 0.0

    # Admin /stats 7 command works; non-admin is ignored
    non_admin_msg = make_message("/stats 7", user_id=12345)
    await handle_stats(non_admin_msg, db=db, config=config)
    non_admin_msg.answer.assert_not_called()

    admin_msg = make_message("/stats 7", user_id=999001)
    await handle_stats(admin_msg, db=db, config=config)
    admin_msg.answer.assert_called_once()
    report_text = admin_msg.answer.call_args.args[0]
    assert "ad_chname_1224" in report_text
    assert "pinned" in report_text
    assert "66.7%" in report_text

    # Admin /split live update & validation
    split_bad = make_message("/split 60 60", user_id=999001)
    await handle_split(split_bad, db=db, config=config)
    assert "sum to 100" in split_bad.answer.call_args.args[0]
    assert await db.get_split_weight_a() == 50

    split_ok = make_message("/split 70 30", user_id=999001)
    await handle_split(split_ok, db=db, config=config)
    assert await db.get_split_weight_a() == 70
    assert "Offer A 70% / Offer B 30%" in split_ok.answer.call_args.args[0]

    split_view = make_message("/split", user_id=999001)
    await handle_split(split_view, db=db, config=config)
    assert "70%" in split_view.answer.call_args.args[0]


# ---------------------------------------------------------------------------
# 6. Quiz & Join-Request Handlers (Mocked aiogram Objects)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_full_quiz_flow_with_typing_reveal_and_image_fallback(db: Database):
    config = make_config(
        redirect_base_url="https://go.example.com",
        hero_image_url="https://cdn.example.com/hero.jpg",
        typing_delay_sec=1.5,
        reveal_delay_sec=1.2,
    )

    # /start ad_chname_1224
    start_msg = make_message("/start ad_chname_1224", user_id=500)
    await handle_start(start_msg, db=db, config=config)
    start_msg.answer.assert_called_once()
    kb1 = start_msg.answer.call_args.kwargs["reply_markup"]
    s1_codes = [row[0].callback_data for row in kb1.inline_keyboard]
    assert s1_codes == ["quiz:s1:playful", "quiz:s1:bold", "quiz:s1:mysterious", "quiz:s1:sweet"]

    # Step 1 -> triggers real typing action + 1.5s sleep -> Step 2 buttons
    cb1 = make_callback("quiz:s1:playful", user_id=500)
    with patch("handlers.quiz.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
        await handle_step1(cb1, db=db, config=config)
        mock_sleep.assert_awaited_once_with(1.5)
    cb1.bot.send_chat_action.assert_awaited_once_with(chat_id=500, action=ChatAction.TYPING)
    kb2 = cb1.bot.send_message.call_args.kwargs["reply_markup"]
    s2_codes = [row[0].callback_data for row in kb2.inline_keyboard]
    assert s2_codes == [
        "quiz:s2:glam",
        "quiz:s2:girl_next_door",
        "quiz:s2:alt_edge",
        "quiz:s2:luxury",
    ]

    # Step 2 -> Step 3 gate
    cb2 = make_callback("quiz:s2:luxury", user_id=500)
    await handle_step2(cb2, db=db, config=config)
    kb3 = cb2.bot.send_message.call_args.kwargs["reply_markup"]
    s3_buttons = [(row[0].text, row[0].callback_data) for row in kb3.inline_keyboard]
    assert s3_buttons == [
        ("Yes, I'm 18+ & Ready", "quiz:s3:ready"),
        ("Just Browsing", "quiz:s3:browsing"),
    ]

    # Step 3 -> ready -> simulated search + 1.2s pause + hero image reveal + tracked /go/ URL
    cb3 = make_callback("quiz:s3:ready", user_id=500)
    with patch("handlers.quiz.asyncio.sleep", new_callable=AsyncMock) as mock_sleep:
        await handle_step3(cb3, db=db, config=config)
        mock_sleep.assert_awaited_once_with(1.2)

    assert cb3.bot.send_message.call_args_list[0].kwargs["text"] == SEARCHING_TEXT
    cb3.bot.send_photo.assert_awaited_once()
    photo_kwargs = cb3.bot.send_photo.call_args.kwargs
    assert photo_kwargs["photo"] == "https://cdn.example.com/hero.jpg"
    cta_url = photo_kwargs["reply_markup"].inline_keyboard[0][0].url
    assert cta_url.startswith("https://go.example.com/go/")

    session = await db.get_latest_session(500)
    assert session["sub1"] == "ad_chname_1224"
    assert session["sub2"] == "playful"
    assert session["sub3"] == "luxury"
    assert session["readiness"] == "ready"
    assert session["reveal_sent_at"] is not None

    # Hero image failure falls back cleanly to text reveal
    cb3_fail = make_callback("quiz:s3:ready", user_id=500)
    cb3_fail.bot.send_photo = AsyncMock(
        side_effect=TelegramBadRequest(
            method=SendPhoto(chat_id=500, photo="https://cdn.example.com/hero.jpg"),
            message="Bad Request: failed to get HTTP URL content",
        )
    )
    with patch("handlers.quiz.asyncio.sleep", new_callable=AsyncMock):
        await handle_step3(cb3_fail, db=db, config=config)
    # 1st send_message = searching, 2nd send_message = fallback text reveal
    assert cb3_fail.bot.send_message.await_count == 2
    fallback_kb = cb3_fail.bot.send_message.call_args_list[1].kwargs["reply_markup"]
    assert fallback_kb.inline_keyboard[0][0].url.startswith("https://go.example.com/go/")

    # Browsing path
    cb3_browse = make_callback("quiz:s3:browsing", user_id=500)
    await handle_step3(cb3_browse, db=db, config=config)
    assert (await db.get_latest_session(500))["readiness"] == "browsing"
    cb3_browse.bot.send_photo.assert_not_awaited()


@pytest.mark.asyncio
async def test_join_request_handler_approves_dms_and_handles_blocked(db: Database):
    config = make_config(private_channel_id=-1001234567890)

    # Happy path with named invite link
    event = MagicMock()
    event.chat = SimpleNamespace(id=-1001234567890)
    event.from_user = make_user(user_id=701, first_name="Jordan")
    event.invite_link = SimpleNamespace(name="ad_promo_1224")
    event.bot = MagicMock()
    event.bot.approve_chat_join_request = AsyncMock()
    event.bot.send_message = AsyncMock()

    await handle_chat_join_request(event, db=db, config=config)

    event.bot.approve_chat_join_request.assert_awaited_once_with(
        chat_id=-1001234567890,
        user_id=701,
    )
    event.bot.send_message.assert_awaited_once()
    dm_kb = event.bot.send_message.call_args.kwargs["reply_markup"]
    assert dm_kb.inline_keyboard[0][0].callback_data == "quiz:start:ad_promo_1224"
    assert await db.get_user_last_sub1(701) == "ad_promo_1224"

    # Clicking the DM start button creates a session with sub1=ad_promo_1224
    cb_start = make_callback("quiz:start:ad_promo_1224", user_id=701)
    await handle_quiz_start_callback(cb_start, db=db, config=config)
    session = await db.get_latest_session(701)
    assert session is not None and session["sub1"] == "ad_promo_1224"

    # Blocked user + unnamed invite link -> falls back to sub1='join_req' & catches TelegramForbiddenError
    blocked_event = MagicMock()
    blocked_event.chat = SimpleNamespace(id=-1001234567890)
    blocked_event.from_user = make_user(user_id=702, first_name="Casey")
    blocked_event.invite_link = None
    blocked_event.bot = MagicMock()
    blocked_event.bot.approve_chat_join_request = AsyncMock()
    blocked_event.bot.send_message = AsyncMock(
        side_effect=TelegramForbiddenError(
            method=SendMessage(chat_id=702, text="hi"),
            message="Forbidden: bot can't initiate conversation with a user",
        )
    )

    await handle_chat_join_request(blocked_event, db=db, config=config)
    assert await db.get_user_last_sub1(702) == "join_req"
    async with db.conn.execute(
        "SELECT sub1, approved, dm_status FROM join_requests WHERE user_id = 702"
    ) as cur:
        jr = await cur.fetchone()
    assert dict(jr) == {"sub1": "join_req", "approved": 1, "dm_status": "blocked"}

    # Different channel ID is ignored
    other_event = MagicMock()
    other_event.chat = SimpleNamespace(id=-1009999999999)
    other_event.from_user = make_user(user_id=703)
    other_event.invite_link = None
    other_event.bot = MagicMock()
    other_event.bot.approve_chat_join_request = AsyncMock()
    await handle_chat_join_request(other_event, db=db, config=config)
    other_event.bot.approve_chat_join_request.assert_not_awaited()


# ---------------------------------------------------------------------------
# 7. Railway Deployment Readiness Tests (PORT Precedence, Nested DB_PATH, railway.json)
# ---------------------------------------------------------------------------


def test_port_precedence_and_railway_defaults(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("config.load_dotenv", lambda *args, **kwargs: False)
    for key in (
        "BOT_TOKEN",
        "SMARTLINK_A_URL",
        "SMARTLINK_B_URL",
        "PORT",
        "REDIRECT_PORT",
        "REDIRECT_HOST",
        "REDIRECT_BASE_URL",
    ):
        monkeypatch.delenv(key, raising=False)

    monkeypatch.setenv("BOT_TOKEN", "123:TEST")
    monkeypatch.setenv("SMARTLINK_A_URL", "https://offer-a.example.com/click")

    # Neither PORT nor REDIRECT_PORT -> defaults to 8080 on 0.0.0.0
    cfg_default = load_config()
    assert cfg_default.redirect_port == 8080
    assert cfg_default.redirect_host == "0.0.0.0"

    # REDIRECT_PORT used when PORT is unset (backwards compatibility)
    monkeypatch.setenv("REDIRECT_PORT", "9090")
    cfg_redirect_port = load_config()
    assert cfg_redirect_port.redirect_port == 9090

    # Railway's PORT takes precedence over REDIRECT_PORT
    monkeypatch.setenv("PORT", "4321")
    cfg_railway_port = load_config()
    assert cfg_railway_port.redirect_port == 4321


@pytest.mark.asyncio
async def test_db_creates_nested_parent_directories_on_connect(tmp_path: Path):
    nested_db = tmp_path / "data" / "nested" / "funnel.db"
    assert not nested_db.parent.exists()

    database = Database(str(nested_db))
    await database.connect(default_split_weight_a=50)
    try:
        assert nested_db.parent.is_dir()
        assert nested_db.is_file()
        assert await database.healthcheck() is True
        assert await database.get_split_weight_a() == 50
    finally:
        await database.close()


def test_railway_json_configuration():
    railway_cfg = json.loads((ROOT_DIR / "railway.json").read_text(encoding="utf-8"))
    assert railway_cfg["build"]["builder"] == "DOCKERFILE"
    assert railway_cfg["deploy"]["healthcheckPath"] == "/health"
    assert railway_cfg["deploy"]["healthcheckTimeout"] == 60
    assert railway_cfg["deploy"]["restartPolicyType"] == "ON_FAILURE"

