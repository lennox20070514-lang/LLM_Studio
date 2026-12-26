"""SQLite persistence for LLM Station (settings, API keys, model stats, usage events)."""

from __future__ import annotations

import json
import secrets
import sqlite3
import string
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from server.paths import DATA_DIR, DB_PATH, DEFAULT_MODELS_DIR

DEFAULT_DOWNLOAD_DIR = str(DEFAULT_MODELS_DIR)

ALPHABET = string.ascii_letters + string.digits


def generate_secret() -> str:
    return "sk-local-" + "".join(secrets.choice(ALPHABET) for _ in range(24))


class StationDB:
    def __init__(self, db_path: Path = DB_PATH) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS api_keys (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    secret TEXT NOT NULL UNIQUE,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    requests INTEGER NOT NULL DEFAULT 0,
                    tokens INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS model_stats (
                    model_id TEXT PRIMARY KEY,
                    measured_tps REAL,
                    sample_count INTEGER NOT NULL DEFAULT 0,
                    bench_gen_tps REAL,
                    bench_prefill_tps REAL,
                    bench_ttft_ms REAL,
                    tokens INTEGER NOT NULL DEFAULT 0,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    cache_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    last_ctx_size INTEGER
                );

                CREATE TABLE IF NOT EXISTS usage_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts INTEGER NOT NULL,
                    date TEXT NOT NULL,
                    model_id TEXT NOT NULL,
                    key_id TEXT,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    cache_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    gen_tps REAL NOT NULL DEFAULT 0,
                    prefill_tps REAL NOT NULL DEFAULT 0,
                    ttft_ms REAL NOT NULL DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_usage_date ON usage_events(date);

                CREATE TABLE IF NOT EXISTS imported_models (
                    id TEXT PRIMARY KEY,
                    category TEXT NOT NULL,
                    name TEXT NOT NULL,
                    config_json TEXT NOT NULL,
                    created_at INTEGER NOT NULL
                );
                """
            )

            # Auto-migrate existing DBs cleanly
            cols = {
                r["name"]
                for r in conn.execute("PRAGMA table_info(model_stats)").fetchall()
            }
            if "last_ctx_size" not in cols:
                conn.execute("ALTER TABLE model_stats ADD COLUMN last_ctx_size INTEGER")

            defaults = {
                "smart_modality": "1",
                "allow_lan": "0",
                "minimize_to_tray": "1",
                "active_mirror": "modelscope",
                "download_dir": DEFAULT_DOWNLOAD_DIR,
                "ctx_size": "32768",
                "thinking": "0",
                "theme_mode": "light",
                "theme_palette": "ice",
                "theme_custom_bg": "#f3f7fb",
                "theme_custom_accent": "#4c7eb8",
                "first_seen_at": str(int(time.time())),
                "model_start_count": "0",
                "sponsor_dismissed": "0",
                "sponsor_snoozed_until": "0",
            }
            for k, v in defaults.items():
                conn.execute(
                    "INSERT OR IGNORE INTO settings(key, value) VALUES(?, ?)", (k, v)
                )

            # Seed one initial workstation key on first launch
            count = conn.execute("SELECT COUNT(*) FROM api_keys").fetchone()[0]
            if count == 0:
                conn.execute(
                    """
                    INSERT INTO api_keys(id, name, secret, enabled, requests, tokens, created_at)
                    VALUES(?, ?, ?, 1, 0, 0, ?)
                    """,
                    (
                        "k-default",
                        "本地 Harness",
                        generate_secret(),
                        datetime.now().strftime("%Y-%m-%d"),
                    ),
                )

    # --- Settings ---
    def get_settings(self) -> dict[str, Any]:
        with self._connect() as conn:
            rows = conn.execute("SELECT key, value FROM settings").fetchall()
        raw = {r["key"]: r["value"] for r in rows}
        return {
            "smartModality": raw.get("smart_modality", "1") == "1",
            "allowLan": raw.get("allow_lan", "0") == "1",
            "minimizeToTray": raw.get("minimize_to_tray", "1") == "1",
            "activeMirror": raw.get("active_mirror", "modelscope"),
            "downloadDir": raw.get("download_dir", DEFAULT_DOWNLOAD_DIR),
            "ctxSize": int(raw.get("ctx_size", "32768")),
            "thinking": raw.get("thinking", "0") == "1",
            "themeMode": raw.get("theme_mode", "light"),
            "themePalette": raw.get("theme_palette", "ice"),
            "themeCustomBg": raw.get("theme_custom_bg", "#f3f7fb"),
            "themeCustomAccent": raw.get("theme_custom_accent", "#4c7eb8"),
        }

    def set_setting(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO settings(key, value) VALUES(?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value),
            )

    def increment_model_starts(self) -> int:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM settings WHERE key='model_start_count'"
            ).fetchone()
            cur = int(row["value"]) if row and str(row["value"]).isdigit() else 0
            nxt = cur + 1
            conn.execute(
                "INSERT INTO settings(key, value) VALUES('model_start_count', ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (str(nxt),),
            )
        return nxt

    def get_sponsor_state(self) -> dict[str, Any]:
        now = int(time.time())
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT key, value FROM settings WHERE key IN "
                "('first_seen_at', 'model_start_count', 'sponsor_dismissed', 'sponsor_snoozed_until')"
            ).fetchall()
            raw = {r["key"]: r["value"] for r in rows}
            u_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS reqs,
                    COALESCE(SUM(input_tokens + cache_tokens + output_tokens), 0) AS toks,
                    COUNT(DISTINCT date) AS active_days
                FROM usage_events
                """
            ).fetchone()
            k_row = conn.execute(
                "SELECT COALESCE(SUM(requests), 0) AS reqs, COALESCE(SUM(tokens), 0) AS toks FROM api_keys"
            ).fetchone()

        first_seen = int(raw.get("first_seen_at") or now)
        model_starts = int(raw.get("model_start_count") or 0)
        dismissed = raw.get("sponsor_dismissed", "0") == "1"
        snoozed_until = int(raw.get("sponsor_snoozed_until") or 0)

        ev_reqs = int(u_row["reqs"] or 0) if u_row else 0
        ev_toks = int(u_row["toks"] or 0) if u_row else 0
        active_days = int(u_row["active_days"] or 0) if u_row else 0
        key_reqs = int(k_row["reqs"] or 0) if k_row else 0
        key_toks = int(k_row["toks"] or 0) if k_row else 0

        total_reqs = max(ev_reqs, key_reqs)
        total_toks = max(ev_toks, key_toks)
        elapsed_days = max(1, int((now - first_seen) // 86400) + 1)
        enough_days = elapsed_days >= 3 or active_days >= 3
        enough_usage = total_reqs >= 50 or total_toks >= 100_000 or model_starts >= 10
        should_prompt = (not dismissed) and (now >= snoozed_until) and enough_days and enough_usage

        return {
            "dismissed": dismissed,
            "snoozedUntil": snoozed_until,
            "shouldPrompt": should_prompt,
            "totalRequests": total_reqs,
            "totalTokens": total_toks,
            "modelStarts": model_starts,
            "daysUsed": max(elapsed_days, active_days),
        }

    def record_sponsor_action(self, action: str) -> dict[str, Any]:
        if action == "donated":
            self.set_setting("sponsor_dismissed", "1")
        elif action == "refuse":
            self.set_setting("sponsor_snoozed_until", str(int(time.time()) + 14 * 86400))
        return self.get_sponsor_state()

    # --- API Keys ---
    def list_keys(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, name, secret, enabled, requests, tokens, created_at "
                "FROM api_keys ORDER BY rowid DESC"
            ).fetchall()
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "secret": r["secret"],
                "enabled": bool(r["enabled"]),
                "requests": r["requests"],
                "tokens": r["tokens"],
                "createdAt": r["created_at"],
            }
            for r in rows
        ]

    def create_key(self, name: str) -> dict[str, Any]:
        with self._connect() as conn:
            cnt = conn.execute("SELECT COUNT(*) FROM api_keys").fetchone()[0]
            clean_name = (name or "").strip() or f"Workstation-{cnt + 1}"
            key_id = f"k-{int(time.time() * 1000)}"
            secret = generate_secret()
            today = datetime.now().strftime("%Y-%m-%d")
            conn.execute(
                """
                INSERT INTO api_keys(id, name, secret, enabled, requests, tokens, created_at)
                VALUES(?, ?, ?, 1, 0, 0, ?)
                """,
                (key_id, clean_name, secret, today),
            )
        return {
            "id": key_id,
            "name": clean_name,
            "secret": secret,
            "enabled": True,
            "requests": 0,
            "tokens": 0,
            "createdAt": today,
        }

    def toggle_key(self, key_id: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "UPDATE api_keys SET enabled = CASE WHEN enabled=1 THEN 0 ELSE 1 END WHERE id=?",
                (key_id,),
            )

    def rename_key(self, key_id: str, new_name: str) -> None:
        clean = (new_name or "").strip()
        if not clean:
            return
        with self._connect() as conn:
            conn.execute(
                "UPDATE api_keys SET name=? WHERE id=?",
                (clean[:32], key_id),
            )

    def delete_key(self, key_id: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM api_keys WHERE id=?", (key_id,))

    def validate_key(self, secret: str) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT id, name, enabled FROM api_keys WHERE secret=?", (secret,)
            ).fetchone()
        if not row or not row["enabled"]:
            return None
        return {"id": row["id"], "name": row["name"]}

    # --- Model Stats & Benchmarks ---
    def get_all_model_stats(self) -> dict[str, dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM model_stats").fetchall()
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            in_tok = r["input_tokens"]
            ca_tok = r["cache_tokens"]
            cache_hit = (ca_tok / (in_tok + ca_tok)) if (in_tok + ca_tok) > 0 else 0.0
            out[r["model_id"]] = {
                "measuredTps": round(r["measured_tps"], 1) if r["measured_tps"] is not None else None,
                "sampleCount": r["sample_count"],
                "bench": (
                    {
                        "genTps": round(r["bench_gen_tps"], 1),
                        "prefillTps": round(r["bench_prefill_tps"]),
                        "ttftMs": round(r["bench_ttft_ms"]),
                    }
                    if r["bench_gen_tps"] is not None
                    else None
                ),
                "tokens": r["tokens"],
                "cacheHit": round(cache_hit, 3),
                "lastCtxSize": r["last_ctx_size"],
            }
        return out

    def get_model_ctx(self, model_id: str) -> int | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT last_ctx_size FROM model_stats WHERE model_id=?",
                (model_id,),
            ).fetchone()
        val = row["last_ctx_size"] if row else None
        return int(val) if val and int(val) >= 1024 else None

    def set_model_ctx(self, model_id: str, ctx_size: int) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO model_stats(model_id, last_ctx_size) VALUES(?, ?)
                ON CONFLICT(model_id) DO UPDATE SET last_ctx_size = excluded.last_ctx_size
                """,
                (model_id, int(ctx_size)),
            )

    def record_benchmark(
        self, model_id: str, gen_tps: float, prefill_tps: float, ttft_ms: float
    ) -> None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT measured_tps, sample_count FROM model_stats WHERE model_id=?",
                (model_id,),
            ).fetchone()
            if row and row["measured_tps"] is not None and row["sample_count"] > 0:
                n = row["sample_count"]
                avg = (row["measured_tps"] * n + gen_tps) / (n + 1)
                new_n = n + 1
            else:
                avg = gen_tps
                new_n = 1
            conn.execute(
                """
                INSERT INTO model_stats(
                    model_id, measured_tps, sample_count,
                    bench_gen_tps, bench_prefill_tps, bench_ttft_ms
                ) VALUES(?, ?, ?, ?, ?, ?)
                ON CONFLICT(model_id) DO UPDATE SET
                    measured_tps = ?,
                    sample_count = ?,
                    bench_gen_tps = excluded.bench_gen_tps,
                    bench_prefill_tps = excluded.bench_prefill_tps,
                    bench_ttft_ms = excluded.bench_ttft_ms
                """,
                (model_id, avg, new_n, gen_tps, prefill_tps, ttft_ms, avg, new_n),
            )

    def record_usage(
        self,
        model_id: str,
        key_id: str | None,
        input_tokens: int,
        cache_tokens: int,
        output_tokens: int,
        gen_tps: float,
        prefill_tps: float,
        ttft_ms: float,
    ) -> None:
        total = max(0, input_tokens) + max(0, cache_tokens) + max(0, output_tokens)
        now = int(time.time())
        today = datetime.now().strftime("%Y-%m-%d")
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO usage_events(
                    ts, date, model_id, key_id,
                    input_tokens, cache_tokens, output_tokens,
                    gen_tps, prefill_tps, ttft_ms
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    now,
                    today,
                    model_id,
                    key_id,
                    input_tokens,
                    cache_tokens,
                    output_tokens,
                    gen_tps,
                    prefill_tps,
                    ttft_ms,
                ),
            )

            if key_id:
                conn.execute(
                    "UPDATE api_keys SET requests = requests + 1, tokens = tokens + ? WHERE id=?",
                    (total, key_id),
                )

            row = conn.execute(
                "SELECT measured_tps, sample_count FROM model_stats WHERE model_id=?",
                (model_id,),
            ).fetchone()
            if gen_tps > 0:
                if row and row["measured_tps"] is not None and row["sample_count"] > 0:
                    n = row["sample_count"]
                    avg = (row["measured_tps"] * n + gen_tps) / (n + 1)
                    new_n = n + 1
                else:
                    avg = gen_tps
                    new_n = 1
            else:
                avg = row["measured_tps"] if row else None
                new_n = row["sample_count"] if row else 0

            conn.execute(
                """
                INSERT INTO model_stats(
                    model_id, measured_tps, sample_count,
                    tokens, input_tokens, cache_tokens, output_tokens
                ) VALUES(?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(model_id) DO UPDATE SET
                    measured_tps = ?,
                    sample_count = ?,
                    tokens = model_stats.tokens + excluded.tokens,
                    input_tokens = model_stats.input_tokens + excluded.input_tokens,
                    cache_tokens = model_stats.cache_tokens + excluded.cache_tokens,
                    output_tokens = model_stats.output_tokens + excluded.output_tokens
                """,
                (
                    model_id,
                    avg,
                    new_n,
                    total,
                    input_tokens,
                    cache_tokens,
                    output_tokens,
                    avg,
                    new_n,
                ),
            )

    def get_daily_series(self, days: int = 364) -> list[dict[str, Any]]:
        today = datetime.now().date()
        start_date = (today - timedelta(days=days - 1)).strftime("%Y-%m-%d")
        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    date,
                    SUM(input_tokens) AS inp,
                    SUM(cache_tokens) AS ca,
                    SUM(output_tokens) AS outp,
                    COUNT(*) AS reqs,
                    AVG(CASE WHEN gen_tps > 0 THEN gen_tps END) AS avg_tps
                FROM usage_events
                WHERE date >= ?
                GROUP BY date
                """,
                (start_date,),
            ).fetchall()
        by_date = {r["date"]: r for r in rows}

        series = []
        for i in range(days - 1, -1, -1):
            d = (today - timedelta(days=i)).strftime("%Y-%m-%d")
            r = by_date.get(d)
            if r:
                series.append(
                    {
                        "date": d,
                        "input": int(r["inp"] or 0),
                        "cache": int(r["ca"] or 0),
                        "output": int(r["outp"] or 0),
                        "requests": int(r["reqs"] or 0),
                        "avgTps": round(float(r["avg_tps"] or 0.0), 1),
                    }
                )
            else:
                series.append(
                    {
                        "date": d,
                        "input": 0,
                        "cache": 0,
                        "output": 0,
                        "requests": 0,
                        "avgTps": 0.0,
                    }
                )
        return series

    # --- Imported Local Models ---
    def list_imported_models(self, category: str | None = None) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if category:
                rows = conn.execute(
                    "SELECT config_json FROM imported_models WHERE category=? ORDER BY created_at DESC",
                    (category,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT config_json FROM imported_models ORDER BY created_at DESC"
                ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            try:
                cfg = json.loads(r["config_json"])
                if isinstance(cfg, dict):
                    cfg["imported"] = True
                    out.append(cfg)
            except Exception:
                continue
        return out

    def upsert_imported_model(self, cfg: dict[str, Any]) -> dict[str, Any]:
        mid = str(cfg["id"])
        cat = str(cfg["category"])
        name = str(cfg.get("name") or mid)
        clean = dict(cfg)
        clean["imported"] = True
        now = int(time.time())
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO imported_models(id, category, name, config_json, created_at)
                VALUES(?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    category = excluded.category,
                    name = excluded.name,
                    config_json = excluded.config_json
                """,
                (mid, cat, name, json.dumps(clean, ensure_ascii=False), now),
            )
        return clean

    def delete_imported_model(self, model_id: str) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM imported_models WHERE id=?", (model_id,))
            return cur.rowcount > 0
