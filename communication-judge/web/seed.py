"""
seed.py - 把仓库自带通信题批量录入 SQLite
========================================
用法（在 web/ 目录、已激活 venv）：
    python seed.py
"""
from __future__ import annotations

import json
from pathlib import Path

from app import create_app
from models import open_db


def _samples_json(problem_json: dict) -> str:
    samples = problem_json.get("samples")
    return json.dumps(samples if isinstance(samples, list) else [], ensure_ascii=False)


def _tags_text(problem_json: dict) -> str:
    tags = problem_json.get("tags")
    if isinstance(tags, list):
        return ", ".join(str(tag).strip() for tag in tags if str(tag).strip())
    if isinstance(tags, str):
        return tags
    return ""


def _limits(problem_json: dict) -> tuple[float, int]:
    limits = problem_json.get("limits") if isinstance(problem_json, dict) else {}
    if not isinstance(limits, dict):
        limits = {}
    time_limit = float(limits.get("tl_alice_sec") or limits.get("tl_bob_sec") or 1.0)
    memory_limit = int(limits.get("ml_alice_mb") or limits.get("ml_bob_mb") or 256)
    return time_limit, memory_limit


def _problem_rows(problems_dir: Path) -> list[dict]:
    rows: list[dict] = []
    for pjson_path in sorted(problems_dir.glob("*/problem.json")):
        problem_dir = pjson_path.parent.name
        data = json.loads(pjson_path.read_text(encoding="utf-8"))
        if data.get("type") != "communication":
            continue
        title = str(data.get("title") or problem_dir).strip()
        statement = str(data.get("description") or "").strip()
        if not statement:
            continue
        time_limit, memory_limit = _limits(data)
        rows.append({
            "problem_dir": problem_dir,
            "title": title,
            "statement": statement,
            "protocol_doc": str(
                (data.get("protocol") or {}).get("description", "")
                if isinstance(data.get("protocol"), dict)
                else ""
            ),
            "time_limit": time_limit,
            "memory_limit": memory_limit,
            "tags": _tags_text(data),
            "visibility": str(data.get("visibility") or "published"),
            "samples_json": _samples_json(data),
        })
    return rows


def main() -> None:
    app = create_app()
    db_path = app.config["DB_PATH"]
    problems_dir = Path(app.config["PROBLEMS_DIR"])
    rows = _problem_rows(problems_dir)
    active_dirs = {row["problem_dir"] for row in rows}

    added = 0
    updated = 0
    removed = 0
    with open_db(db_path) as conn:
        existing = conn.execute("SELECT problem_dir FROM problems").fetchall()
        for row in existing:
            if row["problem_dir"] not in active_dirs:
                cur = conn.execute(
                    "DELETE FROM problems WHERE problem_dir = ?", (row["problem_dir"],)
                )
                removed += cur.rowcount
                print(f"[移除] {row['problem_dir']}")

        for item in rows:
            row = conn.execute(
                "SELECT id FROM problems WHERE problem_dir = ?", (item["problem_dir"],)
            ).fetchone()
            if row:
                conn.execute(
                    "UPDATE problems SET title = ?, statement = ?, protocol_doc = ?, "
                    "samples_json = ?, time_limit = ?, memory_limit = ?, tags = ?, "
                    "visibility = ? WHERE problem_dir = ?",
                    (
                        item["title"],
                        item["statement"],
                        item["protocol_doc"],
                        item["samples_json"],
                        item["time_limit"],
                        item["memory_limit"],
                        item["tags"],
                        item["visibility"],
                        item["problem_dir"],
                    ),
                )
                updated += 1
                print(f"[更新] {item['title']} (id={row['id']})")
            else:
                cur = conn.execute(
                    "INSERT INTO problems (title, statement, protocol_doc, samples_json, "
                    "problem_dir, time_limit, memory_limit, tags, visibility) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        item["title"],
                        item["statement"],
                        item["protocol_doc"],
                        item["samples_json"],
                        item["problem_dir"],
                        item["time_limit"],
                        item["memory_limit"],
                        item["tags"],
                        item["visibility"],
                    ),
                )
                added += 1
                print(f"[新增] {item['title']} (id={cur.lastrowid})")

    print(f"\n完成：新增 {added} 道，更新 {updated} 道，移除 {removed} 道。")


if __name__ == "__main__":
    main()
