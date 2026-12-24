from __future__ import annotations

import asyncio
import logging
import random
from collections.abc import Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from aiohttp import web

from config import Config, load_config, sanitize_sub_id
from db import Database

logger = logging.getLogger(__name__)

NO_CACHE_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
}


def choose_offer(
    config: Config,
    weight_a: int,
    rng: Callable[[], float] | None = None,
) -> tuple[str, str]:
    """Select Offer A or Offer B based on live weight_a (0..100)."""
    if not config.smartlink_b_url:
        return ("A", config.smartlink_a_url)

    clamped = max(0, min(100, int(weight_a)))
    if clamped >= 100:
        return ("A", config.smartlink_a_url)
    if clamped <= 0:
        return ("B", config.smartlink_b_url)

    roll = (rng or random.random)() * 100.0
    if roll < clamped:
        return ("A", config.smartlink_a_url)
    return ("B", config.smartlink_b_url)


def build_smartlink_url(
    base_url: str,
    config: Config,
    *,
    sub1: str | None = None,
    sub2: str | None = None,
    sub3: str | None = None,
    sub4: str | None = None,
    variant: str | None = None,
) -> str:
    """Append mapped affiliate Sub ID parameters while preserving existing query params."""
    parts = urlsplit(base_url)
    existing_params = parse_qsl(parts.query, keep_blank_values=True)

    mapped_updates: list[tuple[str, str]] = []
    if sub1:
        mapped_updates.append((config.sub1_param, sanitize_sub_id(sub1, default="organic")))
    if sub2:
        mapped_updates.append((config.sub2_param, sanitize_sub_id(sub2, default="unknown")))
    if sub3:
        mapped_updates.append((config.sub3_param, sanitize_sub_id(sub3, default="unknown")))
    if sub4:
        mapped_updates.append((config.sub4_param, sanitize_sub_id(sub4, default="quiz_reveal")))
    if variant and config.variant_param:
        mapped_updates.append((config.variant_param, sanitize_sub_id(variant, default="A")))

    override_keys = {k for k, _ in mapped_updates}
    merged = [(k, v) for k, v in existing_params if k not in override_keys]
    merged.extend(mapped_updates)

    new_query = urlencode(merged, doseq=True)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment))


async def build_tracked_cta_url(
    db: Database,
    config: Config,
    *,
    session_id: int,
    user_id: int,
    sub1: str,
    sub2: str | None,
    sub3: str | None,
    sub4: str,
    rng: Callable[[], float] | None = None,
) -> str:
    """
    Build a /go/<token> click-tracked redirect URL when REDIRECT_BASE_URL is set,
    otherwise fall back cleanly to a direct smartlink URL with 50/50 split.
    """
    if config.redirect_base_url:
        token = await db.create_click_token(
            session_id=session_id,
            user_id=user_id,
            sub1=sub1,
            sub2=sub2,
            sub3=sub3,
            sub4=sub4,
        )
        return f"{config.redirect_base_url}/go/{token}"

    weight_a = await db.get_split_weight_a(default=config.split_weight_a)
    variant, base_url = choose_offer(config, weight_a, rng=rng)
    return build_smartlink_url(
        base_url,
        config,
        sub1=sub1,
        sub2=sub2,
        sub3=sub3,
        sub4=sub4,
        variant=variant,
    )


DB_KEY = web.AppKey("db", Database)
CONFIG_KEY = web.AppKey("config", Config)
RNG_KEY = web.AppKey("rng", object)


def create_redirector_app(
    db: Database,
    config: Config,
    rng: Callable[[], float] | None = None,
) -> web.Application:
    app = web.Application()
    app[DB_KEY] = db
    app[CONFIG_KEY] = config
    app[RNG_KEY] = rng

    async def handle_go(request: web.Request) -> web.StreamResponse:
        token = request.match_info.get("token", "").strip()
        if not token:
            return web.Response(status=404, text="Not found")

        token_row = await db.get_click_token(token)
        if token_row is None:
            return web.Response(status=404, text="Invalid or expired link")

        weight_a = await db.get_split_weight_a(default=config.split_weight_a)
        variant, base_url = choose_offer(config, weight_a, rng=rng)
        destination = build_smartlink_url(
            base_url,
            config,
            sub1=token_row["sub1"],
            sub2=token_row["sub2"],
            sub3=token_row["sub3"],
            sub4=token_row["sub4"],
            variant=variant,
        )

        await db.record_token_click(
            token=token,
            variant=variant,
            destination_url=destination,
            user_agent=request.headers.get("User-Agent"),
        )
        logger.info(
            "Redirect /go/%s -> variant=%s sub1=%s sub4=%s",
            token,
            variant,
            token_row["sub1"],
            token_row["sub4"],
        )
        raise web.HTTPFound(location=destination, headers=NO_CACHE_HEADERS)

    async def handle_generic_split(request: web.Request) -> web.StreamResponse:
        raw_source = request.match_info.get("source", "")
        sub1 = sanitize_sub_id(raw_source, default="direct")
        sub2 = sanitize_sub_id(request.query.get("sub2"), default="") if request.query.get("sub2") else None
        sub3 = sanitize_sub_id(request.query.get("sub3"), default="") if request.query.get("sub3") else None
        sub4 = sanitize_sub_id(request.query.get("sub4"), default="channel_link")

        weight_a = await db.get_split_weight_a(default=config.split_weight_a)
        variant, base_url = choose_offer(config, weight_a, rng=rng)
        destination = build_smartlink_url(
            base_url,
            config,
            sub1=sub1,
            sub2=sub2,
            sub3=sub3,
            sub4=sub4,
            variant=variant,
        )

        await db.record_direct_redirect_click(
            sub1=sub1,
            sub2=sub2,
            sub3=sub3,
            sub4=sub4,
            variant=variant,
            destination_url=destination,
            user_agent=request.headers.get("User-Agent"),
        )
        logger.info("Redirect /r/%s -> variant=%s", sub1, variant)
        raise web.HTTPFound(location=destination, headers=NO_CACHE_HEADERS)

    async def handle_health(request: web.Request) -> web.Response:
        try:
            ok = await db.healthcheck()
            weight_a = await db.get_split_weight_a(default=config.split_weight_a)
        except Exception as exc:
            logger.exception("Healthcheck failed: %s", exc)
            return web.json_response({"status": "error"}, status=503)

        if not ok:
            return web.json_response({"status": "error"}, status=503)

        return web.json_response(
            {
                "status": "ok",
                "split_weight_a": weight_a,
                "split_weight_b": 100 - weight_a,
            },
            status=200,
        )

    app.router.add_get("/go/{token}", handle_go)
    app.router.add_get("/r/{source}", handle_generic_split)
    app.router.add_get("/health", handle_health)
    return app


async def start_redirector_server(
    app: web.Application,
    host: str,
    port: int,
) -> web.AppRunner:
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, host=host, port=port)
    await site.start()
    logger.info("Redirector listening on http://%s:%d", host, port)
    return runner


async def _run_standalone() -> None:
    config = load_config(require_bot_token=False)
    logging.basicConfig(
        level=getattr(logging, config.log_level, logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    db = Database(config.db_path)
    await db.connect(default_split_weight_a=config.split_weight_a)
    app = create_redirector_app(db, config)
    runner = await start_redirector_server(app, config.redirect_host, config.redirect_port)
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()
        await db.close()


if __name__ == "__main__":
    try:
        asyncio.run(_run_standalone())
    except KeyboardInterrupt:
        pass
