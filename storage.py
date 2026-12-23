import json
import sqlite3
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from config import DB_PATH, ORB_GRADIENTS


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with _conn() as c:
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS profiles (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                source_type TEXT NOT NULL,
                ref_audio_path TEXT NOT NULL,
                ref_text TEXT NOT NULL DEFAULT '',
                params_json TEXT NOT NULL DEFAULT '{}',
                gradient TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS history (
                id TEXT PRIMARY KEY,
                task_type TEXT NOT NULL,
                profile_id TEXT NOT NULL,
                profile_name TEXT NOT NULL,
                engine TEXT NOT NULL,
                text TEXT NOT NULL DEFAULT '',
                audio_path TEXT NOT NULL,
                duration_sec REAL NOT NULL DEFAULT 0.0,
                created_at TEXT NOT NULL
            )
            """
        )
        c.execute(
            """
            CREATE TABLE IF NOT EXISTS model_stats (
                model_id TEXT PRIMARY KEY,
                runs INTEGER NOT NULL DEFAULT 0,
                total_elapsed REAL NOT NULL DEFAULT 0.0,
                total_tokens REAL NOT NULL DEFAULT 0.0,
                avg_tps REAL NOT NULL DEFAULT 0.0,
                avg_sec_per_run REAL NOT NULL DEFAULT 0.0,
                updated_at TEXT NOT NULL
            )
            """
        )
        c.commit()


def _row_to_profile(row: sqlite3.Row) -> Dict[str, Any]:
    d = dict(row)
    try:
        d["params"] = json.loads(d.pop("params_json") or "{}")
    except Exception:
        d["params"] = {}
    return d


def list_profiles() -> List[Dict[str, Any]]:
    with _conn() as c:
        rows = c.execute(
            "SELECT * FROM profiles ORDER BY created_at DESC"
        ).fetchall()
    return [_row_to_profile(r) for r in rows]


def get_profile(profile_id: str) -> Optional[Dict[str, Any]]:
    with _conn() as c:
        row = c.execute(
            "SELECT * FROM profiles WHERE id = ?", (profile_id,)
        ).fetchone()
    return _row_to_profile(row) if row else None


def create_profile(
    name: str,
    description: str,
    source_type: str,
    ref_audio_path: str,
    ref_text: str = "",
    params: Optional[Dict[str, Any]] = None,
    profile_id: Optional[str] = None,
) -> Dict[str, Any]:
    pid = profile_id or uuid.uuid4().hex[:12]
    created_at = datetime.now(timezone.utc).isoformat()
    gradient = ORB_GRADIENTS[sum(ord(ch) for ch in pid) % len(ORB_GRADIENTS)]
    params_json = json.dumps(params or {}, ensure_ascii=False)
    with _conn() as c:
        c.execute(
            """
            INSERT INTO profiles (
                id, name, description, source_type,
                ref_audio_path, ref_text, params_json, gradient, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                pid,
                name.strip(),
                description.strip(),
                source_type,
                ref_audio_path,
                ref_text.strip(),
                params_json,
                gradient,
                created_at,
            ),
        )
        c.commit()
    return get_profile(pid)  # type: ignore[return-value]


def update_profile_params(profile_id: str, new_params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    profile = get_profile(profile_id)
    if not profile:
        return None
    merged = {**(profile.get("params") or {}), **new_params}
    params_json = json.dumps(merged, ensure_ascii=False)
    with _conn() as c:
        c.execute(
            "UPDATE profiles SET params_json = ? WHERE id = ?",
            (params_json, profile_id),
        )
        c.commit()
    return get_profile(profile_id)


def delete_profile(profile_id: str) -> bool:
    with _conn() as c:
        cur = c.execute("DELETE FROM profiles WHERE id = ?", (profile_id,))
        c.commit()
        return cur.rowcount > 0


def add_history(
    task_type: str,
    profile_id: str,
    profile_name: str,
    engine: str,
    text: str,
    audio_path: str,
    duration_sec: float,
) -> Dict[str, Any]:
    hid = uuid.uuid4().hex[:12]
    created_at = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        c.execute(
            """
            INSERT INTO history (
                id, task_type, profile_id, profile_name,
                engine, text, audio_path, duration_sec, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                hid,
                task_type,
                profile_id,
                profile_name,
                engine,
                text,
                audio_path,
                float(duration_sec),
                created_at,
            ),
        )
        c.commit()
    with _conn() as c:
        row = c.execute("SELECT * FROM history WHERE id = ?", (hid,)).fetchone()
    return dict(row)


def list_history(limit: int = 50) -> List[Dict[str, Any]]:
    with _conn() as c:
        rows = c.execute(
            "SELECT * FROM history ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
    return [dict(r) for r in rows]


def delete_history(history_id: str) -> Optional[str]:
    with _conn() as c:
        row = c.execute(
            "SELECT audio_path FROM history WHERE id = ?", (history_id,)
        ).fetchone()
        if not row:
            return None
        audio_path = row["audio_path"]
        c.execute("DELETE FROM history WHERE id = ?", (history_id,))
        c.commit()
        return audio_path


def record_model_stat(
    model_id: str, elapsed_sec: float, tokens: float = 0.0
) -> Dict[str, Any]:
    if not model_id or elapsed_sec <= 0:
        return {}
    now = datetime.now(timezone.utc).isoformat()
    with _conn() as c:
        row = c.execute(
            "SELECT * FROM model_stats WHERE model_id = ?", (model_id,)
        ).fetchone()
        runs = (int(row["runs"]) if row else 0) + 1
        total_elapsed = (float(row["total_elapsed"]) if row else 0.0) + float(elapsed_sec)
        total_tokens = (float(row["total_tokens"]) if row else 0.0) + max(0.0, float(tokens))
        avg_sec = round(total_elapsed / runs, 2)
        avg_tps = round(total_tokens / total_elapsed, 1) if total_tokens > 0 else 0.0
        c.execute(
            """
            INSERT INTO model_stats (
                model_id, runs, total_elapsed, total_tokens,
                avg_tps, avg_sec_per_run, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(model_id) DO UPDATE SET
                runs = excluded.runs,
                total_elapsed = excluded.total_elapsed,
                total_tokens = excluded.total_tokens,
                avg_tps = excluded.avg_tps,
                avg_sec_per_run = excluded.avg_sec_per_run,
                updated_at = excluded.updated_at
            """,
            (model_id, runs, total_elapsed, total_tokens, avg_tps, avg_sec, now),
        )
        c.commit()
    return {
        "model_id": model_id,
        "runs": runs,
        "avg_tps": avg_tps,
        "avg_sec_per_run": avg_sec,
    }


def list_model_stats() -> Dict[str, Dict[str, Any]]:
    with _conn() as c:
        rows = c.execute("SELECT * FROM model_stats").fetchall()
    return {
        r["model_id"]: {
            "runs": int(r["runs"]),
            "avg_tps": float(r["avg_tps"]),
            "avg_sec_per_run": float(r["avg_sec_per_run"]),
        }
        for r in rows
    }
