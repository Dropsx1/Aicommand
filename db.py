from __future__ import annotations

import secrets
from pathlib import Path
from typing import Any

import aiosqlite

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def _pct(numerator: int, denominator: int) -> float:
    if denominator <= 0:
        return 0.0
    return round((numerator / denominator) * 100.0, 1)


def _dropoff_pct(previous: int, current: int) -> float:
    if previous <= 0:
        return 0.0
    dropped = max(0, previous - current)
    return round((dropped / previous) * 100.0, 1)


class Database:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._conn: aiosqlite.Connection | None = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not connected; call await db.connect() first.")
        return self._conn

    async def connect(self, default_split_weight_a: int = 50) -> None:
        if self.db_path != ":memory:" and not self.db_path.startswith("file:"):
            parent = Path(self.db_path).expanduser().resolve().parent
            parent.mkdir(parents=True, exist_ok=True)

        self._conn = await aiosqlite.connect(self.db_path)
        self._conn.row_factory = aiosqlite.Row

        await self._conn.execute("PRAGMA journal_mode = WAL;")
        await self._conn.execute("PRAGMA foreign_keys = ON;")
        await self._conn.execute("PRAGMA busy_timeout = 5000;")

        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        await self._conn.executescript(schema_sql)

        await self._conn.execute(
            "INSERT OR IGNORE INTO app_settings (key, value) VALUES ('split_weight_a', ?)",
            (str(default_split_weight_a),),
        )
        await self._conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def healthcheck(self) -> bool:
        async with self.conn.execute("SELECT 1") as cur:
            row = await cur.fetchone()
            return row is not None

    async def get_split_weight_a(self, default: int = 50) -> int:
        async with self.conn.execute(
            "SELECT value FROM app_settings WHERE key = 'split_weight_a'"
        ) as cur:
            row = await cur.fetchone()
        if row is None:
            return default
        try:
            weight = int(row["value"])
        except (TypeError, ValueError):
            return default
        return max(0, min(100, weight))

    async def set_split_weight_a(self, weight_a: int) -> None:
        if not (0 <= weight_a <= 100):
            raise ValueError(f"weight_a must be between 0 and 100, got {weight_a}")
        await self.conn.execute(
            """
            INSERT INTO app_settings (key, value, updated_at)
            VALUES ('split_weight_a', ?, CURRENT_TIMESTAMP)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = CURRENT_TIMESTAMP
            """,
            (str(weight_a),),
        )
        await self.conn.commit()

    async def upsert_user(
        self,
        *,
        user_id: int,
        username: str | None,
        first_name: str | None,
        last_name: str | None,
        sub1: str,
    ) -> None:
        await self.conn.execute(
            """
            INSERT INTO users (user_id, username, first_name, last_name, first_sub1, last_sub1)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                first_name = excluded.first_name,
                last_name = excluded.last_name,
                last_sub1 = excluded.last_sub1,
                updated_at = CURRENT_TIMESTAMP
            """,
            (user_id, username, first_name, last_name, sub1, sub1),
        )
        await self.conn.commit()

    async def get_user_last_sub1(self, user_id: int, default: str = "organic") -> str:
        async with self.conn.execute(
            "SELECT last_sub1 FROM users WHERE user_id = ?",
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        if row is None or not row["last_sub1"]:
            return default
        return str(row["last_sub1"])

    async def record_join_request(
        self,
        *,
        user_id: int,
        chat_id: int,
        invite_link_name: str | None,
        sub1: str,
        approved: bool,
        dm_status: str,
    ) -> int:
        cur = await self.conn.execute(
            """
            INSERT INTO join_requests (user_id, chat_id, invite_link_name, sub1, approved, dm_status)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (user_id, chat_id, invite_link_name, sub1, int(approved), dm_status),
        )
        await self.conn.commit()
        return int(cur.lastrowid)

    async def create_session(self, *, user_id: int, sub1: str) -> int:
        cur = await self.conn.execute(
            "INSERT INTO funnel_sessions (user_id, sub1) VALUES (?, ?)",
            (user_id, sub1),
        )
        await self.conn.commit()
        return int(cur.lastrowid)

    async def get_latest_session(self, user_id: int) -> dict[str, Any] | None:
        async with self.conn.execute(
            """
            SELECT * FROM funnel_sessions
            WHERE user_id = ?
            ORDER BY started_at DESC, id DESC
            LIMIT 1
            """,
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    async def get_session(self, session_id: int) -> dict[str, Any] | None:
        async with self.conn.execute(
            "SELECT * FROM funnel_sessions WHERE id = ?",
            (session_id,),
        ) as cur:
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    async def ensure_active_session(
        self,
        *,
        user_id: int,
        username: str | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
        default_sub1: str = "organic",
    ) -> dict[str, Any]:
        session = await self.get_latest_session(user_id)
        if session is not None:
            return session
        sub1 = await self.get_user_last_sub1(user_id, default=default_sub1)
        await self.upsert_user(
            user_id=user_id,
            username=username,
            first_name=first_name,
            last_name=last_name,
            sub1=sub1,
        )
        session_id = await self.create_session(user_id=user_id, sub1=sub1)
        created = await self.get_session(session_id)
        assert created is not None
        return created

    async def record_step1(self, session_id: int, sub2: str) -> None:
        await self.conn.execute(
            """
            UPDATE funnel_sessions
            SET sub2 = ?,
                step1_at = COALESCE(step1_at, CURRENT_TIMESTAMP)
            WHERE id = ?
            """,
            (sub2, session_id),
        )
        await self.conn.commit()

    async def record_step2(self, session_id: int, sub3: str) -> None:
        await self.conn.execute(
            """
            UPDATE funnel_sessions
            SET sub3 = ?,
                step2_at = COALESCE(step2_at, CURRENT_TIMESTAMP)
            WHERE id = ?
            """,
            (sub3, session_id),
        )
        await self.conn.commit()

    async def record_step3(self, session_id: int, readiness: str) -> None:
        await self.conn.execute(
            """
            UPDATE funnel_sessions
            SET readiness = ?,
                step3_at = COALESCE(step3_at, CURRENT_TIMESTAMP)
            WHERE id = ?
            """,
            (readiness, session_id),
        )
        await self.conn.commit()

    async def mark_reveal_sent(self, session_id: int) -> None:
        await self.conn.execute(
            """
            UPDATE funnel_sessions
            SET reveal_sent_at = COALESCE(reveal_sent_at, CURRENT_TIMESTAMP)
            WHERE id = ?
            """,
            (session_id,),
        )
        await self.conn.commit()

    async def create_click_token(
        self,
        *,
        session_id: int,
        user_id: int,
        sub1: str,
        sub2: str | None,
        sub3: str | None,
        sub4: str,
    ) -> str:
        token = secrets.token_urlsafe(12)
        await self.conn.execute(
            """
            INSERT INTO click_tokens (token, session_id, user_id, sub1, sub2, sub3, sub4)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (token, session_id, user_id, sub1, sub2, sub3, sub4),
        )
        await self.conn.commit()
        return token

    async def get_click_token(self, token: str) -> dict[str, Any] | None:
        async with self.conn.execute(
            "SELECT * FROM click_tokens WHERE token = ?",
            (token,),
        ) as cur:
            row = await cur.fetchone()
        return dict(row) if row is not None else None

    async def record_token_click(
        self,
        *,
        token: str,
        variant: str,
        destination_url: str,
        user_agent: str | None = None,
    ) -> dict[str, Any] | None:
        token_row = await self.get_click_token(token)
        if token_row is None:
            return None

        await self.conn.execute(
            """
            UPDATE click_tokens
            SET clicked_at = COALESCE(clicked_at, CURRENT_TIMESTAMP),
                click_count = click_count + 1,
                variant = COALESCE(variant, ?),
                destination_url = ?
            WHERE token = ?
            """,
            (variant, destination_url, token),
        )

        if token_row["sub4"] == "followup_1":
            await self.conn.execute(
                """
                UPDATE funnel_sessions
                SET clicked_at = COALESCE(clicked_at, CURRENT_TIMESTAMP),
                    click_variant = COALESCE(click_variant, ?),
                    recovery_clicked_at = COALESCE(recovery_clicked_at, CURRENT_TIMESTAMP)
                WHERE id = ?
                """,
                (variant, token_row["session_id"]),
            )
        else:
            await self.conn.execute(
                """
                UPDATE funnel_sessions
                SET clicked_at = COALESCE(clicked_at, CURRENT_TIMESTAMP),
                    click_variant = COALESCE(click_variant, ?)
                WHERE id = ?
                """,
                (variant, token_row["session_id"]),
            )

        await self.conn.execute(
            """
            INSERT INTO click_events
                (token, session_id, user_id, route, sub1, sub2, sub3, sub4, variant, destination_url, user_agent)
            VALUES (?, ?, ?, 'go', ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                token,
                token_row["session_id"],
                token_row["user_id"],
                token_row["sub1"],
                token_row["sub2"],
                token_row["sub3"],
                token_row["sub4"],
                variant,
                destination_url,
                user_agent,
            ),
        )
        await self.conn.commit()
        return token_row

    async def record_direct_redirect_click(
        self,
        *,
        sub1: str,
        sub2: str | None,
        sub3: str | None,
        sub4: str | None,
        variant: str,
        destination_url: str,
        user_agent: str | None = None,
    ) -> None:
        await self.conn.execute(
            """
            INSERT INTO click_events
                (route, sub1, sub2, sub3, sub4, variant, destination_url, user_agent)
            VALUES ('r', ?, ?, ?, ?, ?, ?, ?)
            """,
            (sub1, sub2, sub3, sub4, variant, destination_url, user_agent),
        )
        await self.conn.commit()

    async def get_due_recovery_sessions(
        self,
        *,
        delay_minutes: int = 20,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """
        Return at most one eligible session per user where:
        - Step 3 completed ('ready' or 'browsing') at least delay_minutes ago
        - No click-out recorded
        - No recovery previously claimed, sent, blocked, or failed for this user
        """
        modifier = f"-{int(delay_minutes)} minutes"
        async with self.conn.execute(
            """
            SELECT fs.*
            FROM funnel_sessions fs
            INNER JOIN (
                SELECT user_id, MAX(id) AS latest_id
                FROM funnel_sessions
                WHERE step3_at IS NOT NULL
                  AND readiness IN ('ready', 'browsing')
                  AND step3_at <= datetime('now', ?)
                  AND clicked_at IS NULL
                  AND recovery_sent_at IS NULL
                  AND recovery_status IS NULL
                GROUP BY user_id
            ) latest ON latest.latest_id = fs.id
            WHERE NOT EXISTS (
                SELECT 1
                FROM funnel_sessions other
                WHERE other.user_id = fs.user_id
                  AND (
                      other.clicked_at IS NOT NULL
                      OR other.recovery_sent_at IS NOT NULL
                      OR other.recovery_status IS NOT NULL
                  )
            )
            ORDER BY fs.step3_at ASC
            LIMIT ?
            """,
            (modifier, limit),
        ) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def claim_recovery_session(self, session_id: int) -> bool:
        """Atomically claim a session before sending so duplicates cannot occur across restarts."""
        cur = await self.conn.execute(
            """
            UPDATE funnel_sessions
            SET recovery_sent_at = CURRENT_TIMESTAMP,
                recovery_status = 'sending'
            WHERE id = ?
              AND step3_at IS NOT NULL
              AND clicked_at IS NULL
              AND recovery_sent_at IS NULL
              AND recovery_status IS NULL
            """,
            (session_id,),
        )
        await self.conn.commit()
        return cur.rowcount == 1

    async def update_recovery_status(self, session_id: int, status: str) -> None:
        await self.conn.execute(
            "UPDATE funnel_sessions SET recovery_status = ? WHERE id = ?",
            (status, session_id),
        )
        await self.conn.commit()

    def _build_metrics(self, row: aiosqlite.Row | None) -> dict[str, Any]:
        starts = int(row["starts"] or 0) if row else 0
        step1 = int(row["step1"] or 0) if row else 0
        step2 = int(row["step2"] or 0) if row else 0
        step3 = int(row["step3"] or 0) if row else 0
        ready = int(row["ready"] or 0) if row else 0
        browsing = int(row["browsing"] or 0) if row else 0
        clicks = int(row["clicks"] or 0) if row else 0
        recovery_sent = int(row["recovery_sent"] or 0) if row else 0
        recovery_blocked = int(row["recovery_blocked"] or 0) if row else 0
        recovery_clicks = int(row["recovery_clicks"] or 0) if row else 0

        return {
            "starts": starts,
            "step1": step1,
            "step2": step2,
            "step3": step3,
            "ready": ready,
            "browsing": browsing,
            "clicks": clicks,
            "recovery_sent": recovery_sent,
            "recovery_blocked": recovery_blocked,
            "recovery_clicks": recovery_clicks,
            "step1_to_3_pct": _pct(step3, step1),
            "dropoff_start_to_1_pct": _dropoff_pct(starts, step1),
            "dropoff_1_to_2_pct": _dropoff_pct(step1, step2),
            "dropoff_2_to_3_pct": _dropoff_pct(step2, step3),
            "click_through_pct": _pct(clicks, starts),
            "recovery_ctr_pct": _pct(recovery_clicks, recovery_sent),
        }

    async def get_funnel_stats(self, days: int | None = None) -> dict[str, Any]:
        where_clause = ""
        params: tuple[Any, ...] = ()
        click_where = ""
        click_params: tuple[Any, ...] = ()
        join_where = ""
        join_params: tuple[Any, ...] = ()

        if days is not None:
            modifier = f"-{int(days)} days"
            where_clause = "WHERE started_at >= datetime('now', ?)"
            params = (modifier,)
            click_where = "WHERE clicked_at >= datetime('now', ?)"
            click_params = (modifier,)
            join_where = "WHERE created_at >= datetime('now', ?)"
            join_params = (modifier,)

        agg_cols = """
            COUNT(*) AS starts,
            SUM(CASE WHEN step1_at IS NOT NULL THEN 1 ELSE 0 END) AS step1,
            SUM(CASE WHEN step2_at IS NOT NULL THEN 1 ELSE 0 END) AS step2,
            SUM(CASE WHEN step3_at IS NOT NULL THEN 1 ELSE 0 END) AS step3,
            SUM(CASE WHEN readiness = 'ready' THEN 1 ELSE 0 END) AS ready,
            SUM(CASE WHEN readiness = 'browsing' THEN 1 ELSE 0 END) AS browsing,
            SUM(CASE WHEN clicked_at IS NOT NULL THEN 1 ELSE 0 END) AS clicks,
            SUM(CASE WHEN recovery_status = 'sent' THEN 1 ELSE 0 END) AS recovery_sent,
            SUM(CASE WHEN recovery_status = 'blocked' THEN 1 ELSE 0 END) AS recovery_blocked,
            SUM(CASE WHEN recovery_clicked_at IS NOT NULL THEN 1 ELSE 0 END) AS recovery_clicks
        """

        async with self.conn.execute(
            f"SELECT {agg_cols} FROM funnel_sessions {where_clause}",
            params,
        ) as cur:
            overall_row = await cur.fetchone()

        async with self.conn.execute(
            f"""
            SELECT sub1, {agg_cols}
            FROM funnel_sessions
            {where_clause}
            GROUP BY sub1
            ORDER BY starts DESC, sub1 ASC
            """,
            params,
        ) as cur:
            sub1_rows = await cur.fetchall()

        by_sub1: list[dict[str, Any]] = []
        for row in sub1_rows:
            metrics = self._build_metrics(row)
            metrics["sub1"] = str(row["sub1"])
            by_sub1.append(metrics)

        variants = {"A": 0, "B": 0}
        async with self.conn.execute(
            f"""
            SELECT variant, COUNT(*) AS cnt
            FROM click_events
            {click_where}
            GROUP BY variant
            """,
            click_params,
        ) as cur:
            for row in await cur.fetchall():
                if row["variant"] in variants:
                    variants[row["variant"]] = int(row["cnt"])

        async with self.conn.execute(
            f"SELECT COUNT(*) AS cnt FROM join_requests {join_where}",
            join_params,
        ) as cur:
            jr_row = await cur.fetchone()
            join_requests_count = int(jr_row["cnt"]) if jr_row else 0

        return {
            "days": days,
            "overall": self._build_metrics(overall_row),
            "by_sub1": by_sub1,
            "variants": variants,
            "join_requests": join_requests_count,
        }
