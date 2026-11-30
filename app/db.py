"""Tiny async persistence layer over SQLite (aiosqlite).

The data model is small — a singleton settings blob, embed templates, and
panels — so we keep a single shared connection guarded by a lock rather than a
pool. Settings are stored as one JSON document in a key/value ``meta`` table for
schema flexibility; templates and panels get proper columns.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import time
from datetime import datetime, timezone

import aiosqlite


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        self._conn: aiosqlite.Connection | None = None
        self._lock = asyncio.Lock()
        self._key_touched: dict[int, float] = {}  # api key id -> when "last used" was last written
        # (encode, decode) for webhook addresses at rest; the desktop app sets DPAPI here
        # (AppState). Without one, addresses are stored as they are.
        self.secret_codec = None

    async def connect(self) -> None:
        os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._configure()
        await self._migrate()

    async def _configure(self) -> None:
        # SQLite tuning for this single-process async workload. WAL keeps reads
        # flowing while background recorders/syncs write, and NORMAL avoids an
        # unnecessary fsync on every small settings/panel update. Applied on
        # every (re)connect — a restore used to come back with only WAL set.
        await self._conn.executescript("""
            PRAGMA journal_mode=WAL;
            PRAGMA synchronous=NORMAL;
            PRAGMA busy_timeout=5000;
            PRAGMA temp_store=MEMORY;
            PRAGMA cache_size=-20000;
            PRAGMA foreign_keys=ON;
            PRAGMA wal_autocheckpoint=1000;
        """)

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database.connect() has not been called")
        return self._conn

    async def _migrate(self) -> None:
        await self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS meta (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS templates (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT NOT NULL,
                type       TEXT NOT NULL,
                spec       TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS panels (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                name             TEXT NOT NULL,
                type             TEXT NOT NULL,
                channel_id       TEXT NOT NULL,
                message_id       TEXT,
                template_id      INTEGER,
                interval         INTEGER NOT NULL DEFAULT 30,
                enabled          INTEGER NOT NULL DEFAULT 1,
                last_render_hash TEXT,
                messages         TEXT,
                updated_at       TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS playbacks (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                session_key    TEXT,
                user_name      TEXT,
                user_id        TEXT,
                item_id        TEXT,
                item_name      TEXT,
                item_type      TEXT,
                series_name    TEXT,
                display_title  TEXT,
                client         TEXT,
                device         TEXT,
                device_ip      TEXT,
                play_method    TEXT,
                started_at     TEXT NOT NULL,
                ended_at       TEXT,
                last_seen      TEXT,
                position_ticks INTEGER,
                runtime_ticks  INTEGER,
                played_seconds INTEGER NOT NULL DEFAULT 0,
                active         INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS item_library (
                item_id      TEXT PRIMARY KEY,
                library_name TEXT,
                library_type TEXT
            );
            CREATE TABLE IF NOT EXISTS api_keys (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                name       TEXT NOT NULL,
                key        TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                last_used  TEXT
            );
            CREATE TABLE IF NOT EXISTS webhooks (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                name           TEXT NOT NULL,
                url            TEXT NOT NULL,
                method         TEXT NOT NULL DEFAULT 'POST',
                enabled        INTEGER NOT NULL DEFAULT 1,
                trigger_type   TEXT NOT NULL DEFAULT 'event',   -- 'event' | 'scheduled'
                event_type     TEXT,                            -- playback_started | playback_ended | media_recently_added
                schedule       TEXT,                            -- cron (5-field) when scheduled
                headers        TEXT,                            -- JSON object
                payload        TEXT,                            -- JSON template ({{tokens}}) for generic URLs
                retry_on_failure INTEGER NOT NULL DEFAULT 0,
                max_retries    INTEGER NOT NULL DEFAULT 3,
                last_triggered TEXT,
                created_at     TEXT NOT NULL,
                updated_at     TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS discord_button_actions (
                custom_id       TEXT PRIMARY KEY,
                title           TEXT NOT NULL DEFAULT '',
                response        TEXT NOT NULL DEFAULT '',
                response_embeds TEXT NOT NULL DEFAULT '[]',
                updated_at      TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_playbacks_started_at ON playbacks(started_at);
            CREATE INDEX IF NOT EXISTS idx_playbacks_item_id ON playbacks(item_id);
            CREATE INDEX IF NOT EXISTS idx_playbacks_user_id ON playbacks(user_id);
            CREATE INDEX IF NOT EXISTS idx_playbacks_session_key ON playbacks(session_key);
            CREATE INDEX IF NOT EXISTS idx_playbacks_active ON playbacks(active);
            CREATE INDEX IF NOT EXISTS idx_playbacks_started_item ON playbacks(started_at, item_id);
            CREATE INDEX IF NOT EXISTS idx_item_library_library_name ON item_library(library_name);
            CREATE INDEX IF NOT EXISTS idx_webhooks_trigger ON webhooks(enabled, trigger_type, event_type);
            CREATE INDEX IF NOT EXISTS idx_templates_type_name ON templates(type, name COLLATE NOCASE);
            CREATE INDEX IF NOT EXISTS idx_panels_enabled ON panels(enabled);
            CREATE INDEX IF NOT EXISTS idx_button_actions_updated ON discord_button_actions(updated_at);
            -- exact duplicates of idx_playbacks_* / idx_item_library_library_name
            -- (every playback insert maintained both copies)
            DROP INDEX IF EXISTS idx_pb_started;
            DROP INDEX IF EXISTS idx_pb_item;
            DROP INDEX IF EXISTS idx_pb_user;
            DROP INDEX IF EXISTS idx_il_name;
            """
        )
        # Columns added after initial release (ignore if they already exist).
        for stmt in (
            "ALTER TABLE discord_button_actions ADD COLUMN response_embeds TEXT NOT NULL DEFAULT '[]'",
            "ALTER TABLE panels ADD COLUMN messages TEXT",
            "ALTER TABLE playbacks ADD COLUMN device_ip TEXT",
            "ALTER TABLE playbacks ADD COLUMN play_method TEXT",
            "ALTER TABLE playbacks ADD COLUMN season_id TEXT",
            "ALTER TABLE playbacks ADD COLUMN series_id TEXT",
            "ALTER TABLE item_library ADD COLUMN genres TEXT",
            "ALTER TABLE webhooks ADD COLUMN filters TEXT",   # JSON: arr_arrival's source and tags
        ):
            try:
                await self.conn.execute(stmt)
            except Exception:
                pass
        await self.conn.commit()

    # -------------------------------------------------------- button actions
    async def upsert_button_action(self, custom_id: str, title: str, response: str) -> None:
        async with self._lock:
            await self.conn.execute(
                "INSERT INTO discord_button_actions(custom_id, title, response, response_embeds, updated_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(custom_id) DO UPDATE SET title=excluded.title, response=excluded.response, response_embeds=excluded.response_embeds, updated_at=excluded.updated_at",
                (custom_id[:100], title, response, "[]", _now()),
            )
            await self.conn.commit()

    async def upsert_button_actions(self, actions: list[dict]) -> None:
        """Persist all rendered interaction actions in one transaction."""
        if not actions:
            return
        rows = []
        ts = _now()
        for action in actions:
            custom_id = (action.get("custom_id") or "").strip()[:100]
            if not custom_id:
                continue
            import json
            rows.append((
                custom_id,
                action.get("response_title") or "",
                action.get("response") or "",
                json.dumps(action.get("response_embeds") or [], ensure_ascii=False),
                ts,
            ))
        if not rows:
            return
        async with self._lock:
            await self.conn.executemany(
                "INSERT INTO discord_button_actions(custom_id, title, response, response_embeds, updated_at) VALUES(?,?,?,?,?) "
                "ON CONFLICT(custom_id) DO UPDATE SET title=excluded.title, response=excluded.response, response_embeds=excluded.response_embeds, updated_at=excluded.updated_at",
                rows,
            )
            await self.conn.commit()

    async def get_button_action(self, custom_id: str) -> dict | None:
        async with self._lock:
            cur = await self.conn.execute(
                "SELECT custom_id, title, response, response_embeds FROM discord_button_actions WHERE custom_id = ?",
                (custom_id[:100],),
            )
            row = await cur.fetchone()
        if not row:
            return None
        data = dict(row)
        try:
            data["response_embeds"] = json.loads(data.get("response_embeds") or "[]")
        except (TypeError, ValueError):
            data["response_embeds"] = []
        return data

    # ------------------------------------------------------------------ meta
    async def get_meta(self, key: str) -> dict | None:
        async with self._lock:
            cur = await self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,))
            row = await cur.fetchone()
        if row is None:
            return None
        return json.loads(row["value"])

    async def set_meta(self, key: str, data: dict) -> None:
        async with self._lock:
            await self.conn.execute(
                "INSERT INTO meta(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, json.dumps(data)),
            )
            await self.conn.commit()

    async def get_settings(self) -> dict | None:
        return await self.get_meta("settings")

    async def save_settings(self, data: dict) -> None:
        await self.set_meta("settings", data)

    # ------------------------------------------------------------- templates
    async def list_templates(self) -> list[dict]:
        async with self._lock:
            cur = await self.conn.execute("SELECT * FROM templates ORDER BY name COLLATE NOCASE")
            rows = await cur.fetchall()
        return [self._template_row(r) for r in rows]

    async def get_template(self, template_id: int) -> dict | None:
        async with self._lock:
            cur = await self.conn.execute("SELECT * FROM templates WHERE id = ?", (template_id,))
            row = await cur.fetchone()
        return self._template_row(row) if row else None

    async def create_template(self, name: str, type_: str, spec: dict) -> int:
        ts = _now()
        async with self._lock:
            cur = await self.conn.execute(
                "INSERT INTO templates(name, type, spec, created_at, updated_at) VALUES(?,?,?,?,?)",
                (name, type_, json.dumps(spec), ts, ts),
            )
            await self.conn.commit()
            return cur.lastrowid

    async def update_template(self, template_id: int, name: str, spec: dict) -> None:
        async with self._lock:
            await self.conn.execute(
                "UPDATE templates SET name = ?, spec = ?, updated_at = ? WHERE id = ?",
                (name, json.dumps(spec), _now(), template_id),
            )
            await self.conn.commit()

    async def delete_template(self, template_id: int) -> None:
        async with self._lock:
            await self.conn.execute("DELETE FROM templates WHERE id = ?", (template_id,))
            await self.conn.commit()

    @staticmethod
    def _template_row(row: aiosqlite.Row) -> dict:
        return {
            "id": row["id"],
            "name": row["name"],
            "type": row["type"],
            "spec": json.loads(row["spec"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    # ---------------------------------------------------------------- panels
    async def list_panels(self) -> list[dict]:
        async with self._lock:
            cur = await self.conn.execute("SELECT * FROM panels ORDER BY id")
            rows = await cur.fetchall()
        return [self._panel_row(r) for r in rows]

    async def get_panel(self, panel_id: int) -> dict | None:
        async with self._lock:
            cur = await self.conn.execute("SELECT * FROM panels WHERE id = ?", (panel_id,))
            row = await cur.fetchone()
        return self._panel_row(row) if row else None

    async def create_panel(
        self,
        name: str,
        type_: str,
        channel_id: str,
        template_id: int | None,
        interval: int,
        enabled: bool,
    ) -> int:
        async with self._lock:
            cur = await self.conn.execute(
                "INSERT INTO panels(name, type, channel_id, template_id, interval, enabled, updated_at) "
                "VALUES(?,?,?,?,?,?,?)",
                (name, type_, channel_id, template_id, interval, int(enabled), _now()),
            )
            await self.conn.commit()
            return cur.lastrowid

    async def update_panel(self, panel_id: int, **fields) -> None:
        if not fields:
            return
        allowed = {
            "name",
            "type",
            "channel_id",
            "message_id",
            "template_id",
            "interval",
            "enabled",
            "last_render_hash",
            "messages",
        }
        sets, values = [], []
        for key, val in fields.items():
            if key not in allowed:
                continue
            if key == "enabled":
                val = int(bool(val))
            sets.append(f"{key} = ?")
            values.append(val)
        if not sets:
            return
        sets.append("updated_at = ?")
        values.append(_now())
        values.append(panel_id)
        async with self._lock:
            await self.conn.execute(
                f"UPDATE panels SET {', '.join(sets)} WHERE id = ?", values
            )
            await self.conn.commit()

    async def delete_panel(self, panel_id: int) -> None:
        async with self._lock:
            await self.conn.execute("DELETE FROM panels WHERE id = ?", (panel_id,))
            await self.conn.commit()

    @staticmethod
    def _panel_row(row: aiosqlite.Row) -> dict:
        return {
            "id": row["id"],
            "name": row["name"],
            "type": row["type"],
            "channel_id": row["channel_id"],
            "message_id": row["message_id"],
            "template_id": row["template_id"],
            "interval": row["interval"],
            "enabled": bool(row["enabled"]),
            "last_render_hash": row["last_render_hash"],
            "messages": row["messages"] if "messages" in row.keys() else None,
        }

    # -------------------------------------------------------------- api keys
    async def list_api_keys(self) -> list[dict]:
        async with self._lock:
            cur = await self.conn.execute("SELECT * FROM api_keys ORDER BY id DESC")
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def create_api_key(self, name: str, key: str) -> int:
        async with self._lock:
            cur = await self.conn.execute(
                "INSERT INTO api_keys(name, key, created_at) VALUES(?,?,?)", (name, key, _now())
            )
            await self.conn.commit()
            return cur.lastrowid

    async def delete_api_key(self, kid: int) -> None:
        async with self._lock:
            await self.conn.execute("DELETE FROM api_keys WHERE id = ?", (kid,))
            await self.conn.commit()

    KEY_TOUCH_SECONDS = 60  # how often "last used" is written for one key

    async def api_key_valid(self, key: str) -> bool:
        """Is this an API key or app token? Checked on every request that carries one.

        The Marquee apps send their token with every call (posters and the live
        stream included), so "last used" is written at most once a minute per key
        rather than with a commit per request. Revoking still works at once: the
        lookup itself is never cached.
        """
        async with self._lock:
            cur = await self.conn.execute("SELECT id FROM api_keys WHERE key = ?", (key,))
            row = await cur.fetchone()
            if row is not None:
                now = time.monotonic()
                if now - self._key_touched.get(row["id"], float("-inf")) >= self.KEY_TOUCH_SECONDS:
                    self._key_touched[row["id"]] = now
                    await self.conn.execute("UPDATE api_keys SET last_used = ? WHERE id = ?", (_now(), row["id"]))
                    await self.conn.commit()
        return row is not None

    # -------------------------------------------------------------- webhooks
    _WH_FIELDS = ("name", "url", "method", "enabled", "trigger_type", "event_type",
                  "schedule", "headers", "payload", "retry_on_failure", "max_retries", "filters")

    async def list_webhooks(self) -> list[dict]:
        async with self._lock:
            cur = await self.conn.execute("SELECT * FROM webhooks ORDER BY id DESC")
            rows = await cur.fetchall()
        return [self._webhook_row(r) for r in rows]

    async def list_webhooks_for(self, trigger_type: str, event_type: str | None = None) -> list[dict]:
        sql = "SELECT * FROM webhooks WHERE enabled = 1 AND trigger_type = ?"
        params: list = [trigger_type]
        if event_type is not None:
            sql += " AND event_type = ?"
            params.append(event_type)
        return [self._webhook_row(r) for r in await self._group(sql, tuple(params))]

    async def get_webhook(self, wid: int) -> dict | None:
        async with self._lock:
            cur = await self.conn.execute("SELECT * FROM webhooks WHERE id = ?", (wid,))
            row = await cur.fetchone()
        return self._webhook_row(row) if row else None

    async def create_webhook(self, data: dict) -> int:
        ts = _now()
        vals = self._webhook_vals(data)
        async with self._lock:
            cur = await self.conn.execute(
                f"INSERT INTO webhooks({','.join(self._WH_FIELDS)}, created_at, updated_at) "
                f"VALUES({','.join('?' * len(self._WH_FIELDS))}, ?, ?)",
                (*vals, ts, ts),
            )
            await self.conn.commit()
            return cur.lastrowid

    async def update_webhook(self, wid: int, data: dict) -> None:
        vals = self._webhook_vals(data)
        async with self._lock:
            await self.conn.execute(
                f"UPDATE webhooks SET {', '.join(f'{f} = ?' for f in self._WH_FIELDS)}, updated_at = ? WHERE id = ?",
                (*vals, _now(), wid),
            )
            await self.conn.commit()

    async def delete_webhook(self, wid: int) -> None:
        async with self._lock:
            await self.conn.execute("DELETE FROM webhooks WHERE id = ?", (wid,))
            await self.conn.commit()

    async def mark_webhook_triggered(self, wid: int) -> None:
        async with self._lock:
            await self.conn.execute("UPDATE webhooks SET last_triggered = ? WHERE id = ?", (_now(), wid))
            await self.conn.commit()

    def _encode_url(self, url: str) -> str:
        return self.secret_codec[0](url) if (self.secret_codec and url) else url

    def _decode_url(self, url: str) -> str:
        return self.secret_codec[1](url) if (self.secret_codec and url) else url

    async def recode_webhook_urls(self) -> int:
        """Store every webhook address through the codec (once, after DPAPI came in). Returns how many."""
        if not self.secret_codec:
            return 0
        async with self._lock:
            cur = await self.conn.execute("SELECT id, url FROM webhooks")
            rows = await cur.fetchall()
            n = 0
            for r in rows:
                plain = self._decode_url(r["url"])
                stored = self._encode_url(plain)
                if stored != r["url"] and not str(r["url"]).startswith("dpapi:"):
                    await self.conn.execute("UPDATE webhooks SET url = ? WHERE id = ?", (stored, r["id"]))
                    n += 1
            await self.conn.commit()
        return n

    def _webhook_vals(self, d: dict) -> tuple:
        return (
            d.get("name") or "", self._encode_url(d.get("url") or ""), d.get("method") or "POST",
            int(bool(d.get("enabled", True))), d.get("trigger_type") or "event",
            d.get("event_type"), d.get("schedule"),
            json.dumps(d.get("headers")) if d.get("headers") else None,
            json.dumps(d.get("payload")) if d.get("payload") else None,
            int(bool(d.get("retry_on_failure", False))), int(d.get("max_retries") or 3),
            json.dumps(d.get("filters")) if d.get("filters") else None,
        )

    def _webhook_row(self, row: aiosqlite.Row) -> dict:
        return {
            "id": row["id"], "name": row["name"], "url": self._decode_url(row["url"]), "method": row["method"],
            "enabled": bool(row["enabled"]), "trigger_type": row["trigger_type"],
            "event_type": row["event_type"], "schedule": row["schedule"],
            "headers": json.loads(row["headers"]) if row["headers"] else None,
            "payload": json.loads(row["payload"]) if row["payload"] else None,
            "retry_on_failure": bool(row["retry_on_failure"]), "max_retries": row["max_retries"],
            "filters": json.loads(row["filters"]) if "filters" in row.keys() and row["filters"] else None,
            "last_triggered": row["last_triggered"],
            "created_at": row["created_at"], "updated_at": row["updated_at"],
        }

    # ------------------------------------------------------------- playbacks
    _PB_COLS = (
        "session_key", "user_name", "user_id", "item_id", "item_name", "item_type",
        "series_name", "season_id", "series_id", "display_title", "client", "device",
        "device_ip", "play_method",
        "started_at", "last_seen", "position_ticks", "runtime_ticks", "played_seconds", "active",
    )

    async def finalize_active_playbacks(self) -> None:
        """On startup, close any rows left 'active' by a previous run."""
        async with self._lock:
            await self.conn.execute(
                "UPDATE playbacks SET active=0, ended_at=COALESCE(ended_at, last_seen, started_at) WHERE active=1"
            )
            await self.conn.commit()

    async def active_playbacks(self) -> list[dict]:
        """Rows a previous run left open (to resume across a restart)."""
        cur = await self.conn.execute(
            "SELECT * FROM playbacks WHERE active=1 ORDER BY started_at"
        )
        return [dict(r) for r in await cur.fetchall()]

    async def insert_playback(self, data: dict) -> int:
        vals = [data.get(c) for c in self._PB_COLS]
        placeholders = ",".join("?" * len(self._PB_COLS))
        async with self._lock:
            cur = await self.conn.execute(
                f"INSERT INTO playbacks({','.join(self._PB_COLS)}) VALUES({placeholders})", vals
            )
            await self.conn.commit()
            return cur.lastrowid

    async def update_playback(self, pid: int, *, last_seen, position_ticks, runtime_ticks, played_seconds) -> None:
        async with self._lock:
            await self.conn.execute(
                "UPDATE playbacks SET last_seen=?, position_ticks=?, runtime_ticks=?, played_seconds=? WHERE id=?",
                (last_seen, position_ticks, runtime_ticks, played_seconds, pid),
            )
            await self.conn.commit()

    async def finalize_playback(self, pid: int, ended_at: str) -> None:
        async with self._lock:
            await self.conn.execute("UPDATE playbacks SET active=0, ended_at=? WHERE id=?", (ended_at, pid))
            await self.conn.commit()

    async def stats_overview(self, since_iso: str) -> dict:
        async with self._lock:
            cur = await self.conn.execute(
                "SELECT COUNT(*) plays, COUNT(DISTINCT user_id) users, COALESCE(SUM(played_seconds),0) secs "
                "FROM playbacks WHERE started_at >= ?",
                (since_iso,),
            )
            row = await cur.fetchone()
        return {"plays": row["plays"], "users": row["users"], "seconds": row["secs"]}

    async def top_items(self, since_iso: str, limit: int = 6) -> list[dict]:
        async with self._lock:
            cur = await self.conn.execute(
                "SELECT COALESCE(NULLIF(series_name,''), item_name) AS title, MAX(item_id) AS item_id, "
                "MAX(item_type) AS item_type, COUNT(*) AS plays, COALESCE(SUM(played_seconds),0) AS secs "
                "FROM playbacks WHERE started_at >= ? AND title IS NOT NULL "
                "GROUP BY title ORDER BY plays DESC, secs DESC LIMIT ?",
                (since_iso, limit),
            )
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def top_users(self, since_iso: str, limit: int = 6) -> list[dict]:
        async with self._lock:
            cur = await self.conn.execute(
                "SELECT user_name, MAX(user_id) AS user_id, COUNT(*) AS plays, COALESCE(SUM(played_seconds),0) AS secs "
                "FROM playbacks WHERE started_at >= ? AND user_name IS NOT NULL "
                "GROUP BY user_id ORDER BY secs DESC, plays DESC LIMIT ?",
                (since_iso, limit),
            )
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def top_libraries(self, since_iso: str, limit: int = 5) -> list[dict]:
        return await self._group(
            "SELECT COALESCE(il.library_name, CASE p.item_type WHEN 'Movie' THEN 'Movies' "
            "WHEN 'Episode' THEN 'TV Shows' WHEN 'Audio' THEN 'Music' ELSE 'Other' END) AS name, "
            "COUNT(*) AS plays FROM playbacks p LEFT JOIN item_library il ON p.item_id = il.item_id "
            "WHERE p.started_at >= ? GROUP BY name ORDER BY plays DESC LIMIT ?",
            (since_iso, limit),
        )

    async def plays_per_day(self, since_iso: str) -> list[dict]:
        async with self._lock:
            cur = await self.conn.execute(
                "SELECT substr(started_at,1,10) AS day, COUNT(*) AS plays "
                "FROM playbacks WHERE started_at >= ? GROUP BY day ORDER BY day",
                (since_iso,),
            )
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def recent_activity(self, limit: int = 12) -> list[dict]:
        async with self._lock:
            cur = await self.conn.execute(
                "SELECT user_name, display_title, item_type, client, device, active, "
                "started_at, last_seen, position_ticks, runtime_ticks "
                "FROM playbacks ORDER BY COALESCE(last_seen, started_at) DESC LIMIT ?",
                (limit,),
            )
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def _group(self, sql: str, params: tuple) -> list[dict]:
        async with self._lock:
            cur = await self.conn.execute(sql, params)
            rows = await cur.fetchall()
        return [dict(r) for r in rows]

    async def top_movies(self, since_iso: str, limit: int = 5, by_users: bool = False) -> list[dict]:
        order = "users DESC, plays DESC" if by_users else "plays DESC, secs DESC"
        return await self._group(
            "SELECT item_name AS title, MAX(item_id) AS item_id, COUNT(*) AS plays, COUNT(DISTINCT user_id) AS users, "
            "COALESCE(SUM(played_seconds),0) AS secs FROM playbacks "
            "WHERE started_at >= ? AND item_type='Movie' AND item_name IS NOT NULL "
            f"GROUP BY item_name ORDER BY {order} LIMIT ?",
            (since_iso, limit),
        )

    async def top_series(self, since_iso: str, limit: int = 5, by_users: bool = False) -> list[dict]:
        order = "users DESC, plays DESC" if by_users else "plays DESC, secs DESC"
        return await self._group(
            "SELECT series_name AS title, MAX(item_id) AS item_id, MAX(series_id) AS series_id, "
            "COUNT(*) AS plays, COUNT(DISTINCT user_id) AS users, "
            "COALESCE(SUM(played_seconds),0) AS secs FROM playbacks "
            "WHERE started_at >= ? AND item_type='Episode' AND series_name IS NOT NULL AND series_name<>'' "
            f"GROUP BY series_name ORDER BY {order} LIMIT ?",
            (since_iso, limit),
        )

    async def top_music(self, since_iso: str, limit: int = 5, by_users: bool = False) -> list[dict]:
        order = "users DESC, plays DESC" if by_users else "plays DESC, secs DESC"
        return await self._group(
            "SELECT COALESCE(NULLIF(series_name,''), item_name) AS title, MAX(item_id) AS item_id, "
            "COUNT(*) AS plays, COUNT(DISTINCT user_id) AS users, COALESCE(SUM(played_seconds),0) AS secs "
            "FROM playbacks WHERE started_at >= ? AND item_type='Audio' "
            "AND (item_name IS NOT NULL OR series_name IS NOT NULL) "
            f"GROUP BY title ORDER BY {order} LIMIT ?",
            (since_iso, limit),
        )

    async def most_used_clients(self, since_iso: str, limit: int = 5) -> list[dict]:
        return await self._group(
            "SELECT client AS name, COUNT(*) AS plays FROM playbacks "
            "WHERE started_at >= ? AND client IS NOT NULL AND client<>'' "
            "GROUP BY client ORDER BY plays DESC LIMIT ?",
            (since_iso, limit),
        )

    async def window_totals(self, since_iso: str) -> dict:
        async with self._lock:
            cur = await self.conn.execute(
                "SELECT COUNT(*) AS plays, COALESCE(SUM(played_seconds),0) AS secs, "
                "COUNT(DISTINCT user_id) AS users FROM playbacks WHERE started_at >= ?",
                (since_iso,),
            )
            row = await cur.fetchone()
        return dict(row) if row else {"plays": 0, "secs": 0, "users": 0}

    async def streams_by_method(self, since_iso: str) -> list[dict]:
        return await self._group(
            "SELECT COALESCE(NULLIF(play_method,''),'Direct') AS name, COUNT(*) AS plays FROM playbacks "
            "WHERE started_at >= ? GROUP BY name ORDER BY plays DESC",
            (since_iso,),
        )

    async def plays_by_type(self, since_iso: str, limit: int = 8) -> list[dict]:
        return await self._group(
            "SELECT item_type AS name, COUNT(*) AS plays FROM playbacks "
            "WHERE started_at >= ? AND item_type IS NOT NULL GROUP BY item_type ORDER BY plays DESC LIMIT ?",
            (since_iso, limit),
        )

    async def user_stats(self, since_iso: str) -> list[dict]:
        return await self._group(
            "SELECT user_name, user_id, COUNT(*) AS plays, COALESCE(SUM(played_seconds),0) AS secs, "
            "MAX(last_seen) AS last_seen, MAX(active) AS is_active FROM playbacks "
            "WHERE started_at >= ? AND user_name IS NOT NULL GROUP BY user_id "
            "ORDER BY secs DESC, plays DESC",
            (since_iso,),
        )

    async def delete_playback(self, pb_id: int) -> None:
        async with self._lock:
            await self.conn.execute("DELETE FROM playbacks WHERE id = ?", (pb_id,))
            await self.conn.commit()

    async def purge_item(self, item_id: str) -> int:
        async with self._lock:
            cur = await self.conn.execute("DELETE FROM playbacks WHERE item_id = ?", (item_id,))
            await self.conn.commit()
            return cur.rowcount

    async def dedupe_live_playbacks(self, window_seconds: int = 300) -> dict:
        """Merge live-recorded rows that are really one watch split into many.

        Groups by (user_id, item_id); within a group, consecutive rows whose
        start is within ``window_seconds`` of the previous row's last_seen are
        collapsed into the earliest row (summing watch time, extending last_seen).
        Only touches recorder rows — imported history (pr-/js-) is left alone.
        """
        from datetime import datetime

        def _p(s):
            try:
                return datetime.fromisoformat(str(s).replace("Z", "+00:00"))
            except (ValueError, TypeError):
                return None

        # Read and write under ONE lock section, and leave rows that are still
        # playing alone — merging/closing a live row lost the rest of that watch.
        await self._lock.acquire()
        try:
            return await self._dedupe_locked(window_seconds, _p)
        finally:
            self._lock.release()

    async def _dedupe_locked(self, window_seconds: int, _p) -> dict:
        cur = await self.conn.execute(
            "SELECT id, user_id, item_id, started_at, last_seen, played_seconds, "
            "position_ticks, runtime_ticks FROM playbacks "
            "WHERE session_key NOT LIKE 'pr-%' AND session_key NOT LIKE 'js-%' AND active=0 "
            "ORDER BY user_id, item_id, started_at"
        )
        rows = [dict(r) for r in await cur.fetchall()]

        groups: dict = {}
        for r in rows:
            groups.setdefault((r["user_id"], r["item_id"]), []).append(r)

        updates, to_delete = [], []
        for grp in groups.values():
            base = None
            base_last = None
            for r in grp:
                st, ls = _p(r["started_at"]), _p(r["last_seen"] or r["started_at"])
                if base is None:
                    base, base_last = r, ls
                    base["_played"] = r.get("played_seconds") or 0
                    continue
                if st and base_last and (st - base_last).total_seconds() <= window_seconds:
                    base["_played"] += r.get("played_seconds") or 0
                    if ls and (base_last is None or ls > base_last):
                        base_last = ls
                    base["position_ticks"] = max(base.get("position_ticks") or 0, r.get("position_ticks") or 0)
                    base["runtime_ticks"] = base.get("runtime_ticks") or r.get("runtime_ticks") or 0
                    to_delete.append(r["id"])
                else:
                    updates.append((base, base_last))
                    base, base_last = r, ls
                    base["_played"] = r.get("played_seconds") or 0
            if base is not None:
                updates.append((base, base_last))

        for base, base_last in updates:
            await self.conn.execute(
                "UPDATE playbacks SET played_seconds=?, last_seen=?, position_ticks=?, runtime_ticks=? "
                "WHERE id=? AND active=0",
                (int(base.get("_played") or 0),
                 base_last.isoformat() if base_last else base["last_seen"],
                 base.get("position_ticks"), base.get("runtime_ticks"), base["id"]),
            )
        for i in range(0, len(to_delete), 400):
            chunk = to_delete[i:i + 400]
            qs = ",".join("?" * len(chunk))
            await self.conn.execute(f"DELETE FROM playbacks WHERE active=0 AND id IN ({qs})", chunk)
        await self.conn.commit()
        return {"merged": len(to_delete), "remaining": len(updates)}

    async def import_playbacks(self, rows: list[dict], prefix: str = "pr-") -> int:
        """Replace an imported set (rows whose session_key starts with ``prefix``).

        Idempotent per source: re-importing clears the previous import from that
        source (``pr-`` = Playback Reporting plugin, ``js-`` = Jellystat backup)
        but leaves live-recorded and other-source history untouched.
        """
        rows = rows or []
        cols = self._PB_COLS
        ph = ",".join("?" * len(cols))
        async with self._lock:
            await self.conn.execute("DELETE FROM playbacks WHERE session_key LIKE ?", (prefix + "%",))
            if rows:
                await self.conn.executemany(
                    f"INSERT INTO playbacks({','.join(cols)}) VALUES({ph})",
                    [tuple(r.get(c) for c in cols) for r in rows],
                )
            await self.conn.commit()
        return len(rows)

    async def purge_library(self, name: str) -> int:
        """Delete playback history for every item mapped to a library."""
        async with self._lock:
            cur = await self.conn.execute(
                "DELETE FROM playbacks WHERE item_id IN "
                "(SELECT item_id FROM item_library WHERE library_name = ?)",
                (name,),
            )
            await self.conn.commit()
            return cur.rowcount

    async def all_users(self) -> list[dict]:
        """Every distinct user ever recorded (for the untracked-users toggle)."""
        return await self._group(
            "SELECT MAX(user_name) AS user_name, user_id, COUNT(*) AS plays, "
            "MAX(last_seen) AS last_seen FROM playbacks "
            "WHERE user_id IS NOT NULL AND user_id <> '' GROUP BY user_id "
            "ORDER BY user_name COLLATE NOCASE",
            (),
        )

    async def vacuum_into(self, path: str) -> None:
        """Write a consistent snapshot of the DB to ``path`` (for backups)."""
        async with self._lock:
            await self.conn.commit()  # VACUUM cannot run inside a transaction
            await self.conn.execute("VACUUM INTO ?", (path,))

    async def restore_from(self, src_path: str) -> None:
        """Replace the live DB with ``src_path`` and reconnect. Destructive."""
        async with self._lock:
            await self.conn.commit()
            await self.conn.close()
            shutil.copyfile(src_path, self.path)
            for ext in ("-wal", "-shm"):
                try:
                    os.remove(self.path + ext)
                except OSError:
                    pass
            self._conn = await aiosqlite.connect(self.path)
            self._conn.row_factory = aiosqlite.Row
            await self._configure()
            await self._migrate()

    # ---- detail (drill-in) pages -------------------------------------
    _LIB_CASE = ("COALESCE(il.library_name, CASE p.item_type WHEN 'Movie' THEN 'Movies' "
                 "WHEN 'Episode' THEN 'TV Shows' WHEN 'Audio' THEN 'Music' ELSE 'Other' END)")

    async def user_detail(self, user_id: str) -> dict:
        async with self._lock:
            cur = await self.conn.execute(
                "SELECT MAX(user_name) AS user_name, COUNT(*) AS plays, "
                "COUNT(DISTINCT item_id) AS items, COALESCE(SUM(played_seconds),0) AS secs, "
                "MIN(started_at) AS first_seen, MAX(last_seen) AS last_seen, "
                "COUNT(DISTINCT substr(started_at,1,10)) AS days FROM playbacks WHERE user_id = ?",
                (user_id,),
            )
            row = await cur.fetchone()
        return dict(row) if row else {}

    async def user_last_played(self, user_id: str, limit: int = 15) -> list[dict]:
        return await self._group(
            "SELECT item_id, item_type, season_id, series_id, item_name, series_name, display_title, "
            "started_at, played_seconds, position_ticks, runtime_ticks, client, device "
            "FROM playbacks WHERE user_id = ? ORDER BY started_at DESC LIMIT ?",
            (user_id, limit),
        )

    async def backfill_episode_parents(self, mapping: dict) -> None:
        """Fill season_id/series_id for episode rows that were recorded/imported
        without them (so posters can resolve to season/series art). Keyed by item_id."""
        if not mapping:
            return
        async with self._lock:
            for item_id, (sea, ser) in mapping.items():
                await self.conn.execute(
                    "UPDATE playbacks SET season_id = ?, series_id = ? WHERE item_id = ? "
                    "AND COALESCE(season_id,'') = '' AND COALESCE(series_id,'') = ''",
                    (sea or "", ser or "", item_id),
                )
            await self.conn.commit()

    async def user_library_breakdown(self, user_id: str) -> list[dict]:
        return await self._group(
            f"SELECT {self._LIB_CASE} AS name, COUNT(*) AS plays, "
            "COALESCE(SUM(p.played_seconds),0) AS secs FROM playbacks p "
            "LEFT JOIN item_library il ON p.item_id = il.item_id "
            "WHERE p.user_id = ? GROUP BY name ORDER BY plays DESC",
            (user_id,),
        )

    async def user_top_items(self, user_id: str, limit: int = 10) -> list[dict]:
        return await self._group(
            "SELECT COALESCE(NULLIF(series_name,''), item_name) AS title, MAX(item_id) AS item_id, "
            "MAX(item_type) AS item_type, COUNT(*) AS plays, COALESCE(SUM(played_seconds),0) AS secs "
            "FROM playbacks WHERE user_id = ? AND (item_name IS NOT NULL OR series_name IS NOT NULL) "
            "GROUP BY title ORDER BY plays DESC, secs DESC LIMIT ?",
            (user_id, limit),
        )

    async def item_detail(self, item_id: str) -> dict:
        async with self._lock:
            cur = await self.conn.execute(
                "SELECT MAX(item_name) AS item_name, MAX(item_type) AS item_type, "
                "MAX(series_name) AS series_name, COUNT(*) AS plays, "
                "COUNT(DISTINCT user_id) AS users, COALESCE(SUM(played_seconds),0) AS secs, "
                "MIN(started_at) AS first_seen, MAX(last_seen) AS last_seen "
                "FROM playbacks WHERE item_id = ?",
                (item_id,),
            )
            row = await cur.fetchone()
        return dict(row) if row else {}

    async def item_watchers(self, item_id: str, limit: int = 50) -> list[dict]:
        return await self._group(
            "SELECT user_name, MAX(user_id) AS user_id, COUNT(*) AS plays, "
            "COALESCE(SUM(played_seconds),0) AS secs, MAX(last_seen) AS last_seen "
            "FROM playbacks WHERE item_id = ? GROUP BY user_id ORDER BY plays DESC LIMIT ?",
            (item_id, limit),
        )

    async def library_detail(self, name: str) -> dict:
        async with self._lock:
            cur = await self.conn.execute(
                f"SELECT COUNT(*) AS plays, COUNT(DISTINCT p.user_id) AS users, "
                "COUNT(DISTINCT p.item_id) AS items, COALESCE(SUM(p.played_seconds),0) AS secs, "
                "MIN(p.started_at) AS first_seen, MAX(p.last_seen) AS last_seen FROM playbacks p "
                f"LEFT JOIN item_library il ON p.item_id = il.item_id WHERE {self._LIB_CASE} = ?",
                (name,),
            )
            row = await cur.fetchone()
        return dict(row) if row else {}

    async def library_top_items(self, name: str, limit: int = 10) -> list[dict]:
        return await self._group(
            "SELECT COALESCE(NULLIF(p.series_name,''), p.item_name) AS title, MAX(p.item_id) AS item_id, "
            "MAX(p.item_type) AS item_type, COUNT(*) AS plays, COALESCE(SUM(p.played_seconds),0) AS secs "
            f"FROM playbacks p LEFT JOIN item_library il ON p.item_id = il.item_id WHERE {self._LIB_CASE} = ? "
            "GROUP BY title ORDER BY plays DESC, secs DESC LIMIT ?",
            (name, limit),
        )

    async def library_last_played(self, name: str, limit: int = 15) -> list[dict]:
        return await self._group(
            "SELECT p.item_id, p.item_type, p.season_id, p.series_id, p.display_title, p.user_name, p.started_at, "
            "p.played_seconds FROM playbacks p LEFT JOIN item_library il ON p.item_id = il.item_id "
            f"WHERE {self._LIB_CASE} = ? ORDER BY p.started_at DESC LIMIT ?",
            (name, limit),
        )

    async def raw_since(self, since_iso: str) -> list[dict]:
        """Lean rows for client-side bucketing (by hour / weekday / type)."""
        return await self._group(
            "SELECT started_at, item_type, played_seconds FROM playbacks WHERE started_at >= ?",
            (since_iso,),
        )

    async def raw_since_with_library(self, since_iso: str) -> list[dict]:
        """Playbacks since a date with a resolved library name (via the sync map)."""
        return await self._group(
            "SELECT p.started_at, p.played_seconds, p.item_type, p.play_method, p.client, p.device, "
            "COALESCE(il.library_name, CASE p.item_type "
            "WHEN 'Movie' THEN 'Movies' WHEN 'Episode' THEN 'TV Shows' "
            "WHEN 'Audio' THEN 'Music' ELSE 'Other' END) AS library "
            "FROM playbacks p LEFT JOIN item_library il ON p.item_id = il.item_id "
            "WHERE p.started_at >= ?",
            (since_iso,),
        )

    async def activity_count(self, q: str, item_type: str) -> int:
        where, params = self._activity_where(q, item_type)
        async with self._lock:
            cur = await self.conn.execute(f"SELECT COUNT(*) c FROM playbacks{where}", params)
            row = await cur.fetchone()
        return row["c"]

    async def activity_page(self, limit: int, offset: int, q: str, item_type: str) -> list[dict]:
        where, params = self._activity_where(q, item_type)
        return await self._group(
            "SELECT id, item_id, season_id, series_id, user_name, device_ip, display_title, item_type, client, play_method, device, "
            "started_at, played_seconds, active, position_ticks, runtime_ticks "
            f"FROM playbacks{where} ORDER BY started_at DESC LIMIT ? OFFSET ?",
            (*params, limit, offset),
        )

    async def replace_item_library(self, rows: list) -> None:
        """Bulk-replace the item→library map (rows: (item_id, name, type, genres))."""
        norm = [(r[0], r[1], r[2], r[3] if len(r) > 3 else "") for r in rows]
        async with self._lock:
            await self.conn.execute("DELETE FROM item_library")
            if norm:
                await self.conn.executemany(
                    "INSERT OR REPLACE INTO item_library(item_id, library_name, library_type, genres) "
                    "VALUES(?,?,?,?)", norm
                )
            await self.conn.commit()

    async def _genre_rows(self, where: str, params: tuple) -> list[dict]:
        """Aggregate genre plays/secs for a filtered set of playbacks.

        Genres live comma-joined on ``item_library``; we split & tally in Python
        so historical plays get genres via the item→library map (no re-record).
        """
        rows = await self._group(
            "SELECT il.genres AS genres, COUNT(*) AS plays, COALESCE(SUM(p.played_seconds),0) AS secs "
            "FROM playbacks p JOIN item_library il ON p.item_id = il.item_id "
            f"WHERE il.genres IS NOT NULL AND il.genres <> '' {where} GROUP BY p.item_id",
            params,
        )
        tally: dict[str, dict] = {}
        for r in rows:
            for g in (r["genres"] or "").split(","):
                g = g.strip()
                if not g:
                    continue
                t = tally.setdefault(g, {"name": g, "plays": 0, "secs": 0})
                t["plays"] += r["plays"]
                t["secs"] += r["secs"]
        return sorted(tally.values(), key=lambda x: (-x["plays"], -x["secs"]))

    async def genre_stats_for_user(self, user_id: str, limit: int = 10) -> list[dict]:
        return (await self._genre_rows("AND p.user_id = ?", (user_id,)))[:limit]

    async def genre_stats_for_library(self, name: str, limit: int = 10) -> list[dict]:
        return (await self._genre_rows(f"AND {self._LIB_CASE} = ?", (name,)))[:limit]

    async def genre_stats_overall(self, since_iso: str, limit: int = 10) -> list[dict]:
        return (await self._genre_rows("AND p.started_at >= ?", (since_iso,)))[:limit]

    async def ip_activity(self, ip: str) -> dict:
        users = await self._group(
            "SELECT user_name, MAX(user_id) AS user_id, COUNT(*) AS plays, "
            "MAX(last_seen) AS last_seen FROM playbacks WHERE device_ip = ? "
            "GROUP BY user_id ORDER BY plays DESC",
            (ip,),
        )
        recent = await self._group(
            "SELECT item_id, season_id, series_id, display_title, item_type, user_name, started_at "
            "FROM playbacks WHERE device_ip = ? ORDER BY started_at DESC LIMIT 15",
            (ip,),
        )
        return {"users": users, "recent": recent}

    async def plays_for_item_ids(self, ids: list[str]) -> dict:
        """{item_id: {plays, secs, last_seen}} for a set of item ids (movies/albums)."""
        if not ids:
            return {}
        qs = ",".join("?" * len(ids))
        rows = await self._group(
            f"SELECT item_id, COUNT(*) AS plays, COALESCE(SUM(played_seconds),0) AS secs, "
            f"MAX(last_seen) AS last_seen FROM playbacks WHERE item_id IN ({qs}) GROUP BY item_id",
            tuple(ids),
        )
        return {r["item_id"]: r for r in rows}

    async def plays_for_series(self, names: list[str]) -> dict:
        """{series_name: {plays, secs, last_seen}} — episodes rolled up to their show."""
        names = [n for n in names if n]
        if not names:
            return {}
        qs = ",".join("?" * len(names))
        rows = await self._group(
            f"SELECT series_name AS name, COUNT(*) AS plays, COALESCE(SUM(played_seconds),0) AS secs, "
            f"MAX(last_seen) AS last_seen FROM playbacks WHERE item_type='Episode' "
            f"AND series_name IN ({qs}) GROUP BY series_name",
            tuple(names),
        )
        return {r["name"]: r for r in rows}

    async def library_play_stats(self) -> dict:
        """Per-library plays / watch time / last played, joining playbacks to the map."""
        rows = await self._group(
            "SELECT il.library_name AS name, p.display_title AS title, p.last_seen AS last_seen, "
            "p.played_seconds AS secs FROM playbacks p JOIN item_library il ON p.item_id = il.item_id "
            "ORDER BY p.last_seen DESC",
            (),
        )
        agg: dict = {}
        for r in rows:
            a = agg.setdefault(r["name"], {"plays": 0, "secs": 0, "last_activity": None, "last_played": None})
            a["plays"] += 1
            a["secs"] += r["secs"] or 0
            if a["last_activity"] is None:  # rows are newest-first
                a["last_activity"] = r["last_seen"]
                a["last_played"] = r["title"]
        return agg

    @staticmethod
    def _activity_where(q: str, item_type: str):
        clauses, params = [], []
        if q:
            clauses.append("(display_title LIKE ? OR user_name LIKE ?)")
            params += [f"%{q}%", f"%{q}%"]
        if item_type:
            clauses.append("item_type = ?")
            params.append(item_type)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        return where, tuple(params)
