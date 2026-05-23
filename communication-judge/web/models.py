"""
models.py - SQLite 数据库定义（共建文件）
==========================================

【两人协作约定】
- 修改本文件需要 A 和 B 都 review
- 表分两块：
    * problems     -> A 负责增删改、B 只读
    * submissions  -> B 负责增删改、A 只读
- 用最朴素的 sqlite3，不引入 ORM，新手更容易看懂 SQL

数据库自动建表，首次启动时执行 schema.sql 的语义。
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from typing import Iterator

from flask import Flask, g


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS problems (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title        TEXT    NOT NULL,
    statement    TEXT    NOT NULL,            -- 题面（Markdown 文本）
    sample_input TEXT    NOT NULL DEFAULT '', -- 样例输入
    sample_output TEXT   NOT NULL DEFAULT '', -- 样例输出
    samples_json TEXT    NOT NULL DEFAULT '[]', -- 多组样例 JSON
    protocol_doc TEXT    NOT NULL DEFAULT '', -- 保留字段，题面已含全部说明
    tags          TEXT    NOT NULL DEFAULT '', -- 逗号分隔的题目标签
    visibility    TEXT    NOT NULL DEFAULT 'published', -- draft / published / hidden
    problem_dir  TEXT    NOT NULL UNIQUE,     -- 物理目录名，如 "private-index"
    time_limit   REAL    NOT NULL DEFAULT 1.0,
    memory_limit INTEGER NOT NULL DEFAULT 256,
    created_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS submissions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    problem_id      INTEGER NOT NULL REFERENCES problems(id) ON DELETE CASCADE,
    nickname        TEXT    NOT NULL,
    alice_filename  TEXT    NOT NULL,
    alice_path      TEXT    NOT NULL,         -- 选手代码绝对路径
    bob_filename    TEXT    NOT NULL,
    bob_path        TEXT    NOT NULL,
    status          TEXT    NOT NULL DEFAULT 'PENDING',
        -- PENDING / JUDGING / AC / WA / CE / PE / RE / TLE / MLE
    score           REAL    NOT NULL DEFAULT 0,
    detail          TEXT,                     -- manager 给的详细信息
    raw_output      TEXT,                     -- judge 完整输出（debug）
    created_at      TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    judged_at       TIMESTAMP,
    language        TEXT,                     -- 如 C++、Python
    file_size       INTEGER,                  -- 源码字节数
    time_used       REAL,                     -- 评测 wall-clock 秒
    memory_used     INTEGER                   -- 峰值内存 KB（暂无实测则为空）
);

CREATE INDEX IF NOT EXISTS ix_subs_problem ON submissions(problem_id);
CREATE INDEX IF NOT EXISTS ix_subs_created ON submissions(created_at DESC);

CREATE TABLE IF NOT EXISTS judge_jobs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    submission_id INTEGER NOT NULL UNIQUE REFERENCES submissions(id) ON DELETE CASCADE,
    status        TEXT    NOT NULL DEFAULT 'queued',
        -- queued / running / done / failed / canceled
    priority      INTEGER NOT NULL DEFAULT 0,
    attempts      INTEGER NOT NULL DEFAULT 0,
    max_attempts  INTEGER NOT NULL DEFAULT 3,
    run_after     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    locked_at     TIMESTAMP,
    locked_by     TEXT,
    last_error    TEXT,
    created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS ix_judge_jobs_status
    ON judge_jobs(status, run_after, priority, id);
CREATE INDEX IF NOT EXISTS ix_judge_jobs_submission
    ON judge_jobs(submission_id);
"""


def _connect(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def db_init(app: Flask) -> None:
    """注册 Flask 钩子，第一次连接时自动建表。"""

    @app.before_request
    def _open():
        if "db" not in g:
            g.db = _connect(app.config["DB_PATH"])

    @app.teardown_request
    def _close(_exc):
        db = g.pop("db", None)
        if db is not None:
            db.close()

    # 应用上下文里跑一次建表
    with app.app_context():
        conn = _connect(app.config["DB_PATH"])
        try:
            conn.executescript(SCHEMA_SQL)
            _ensure_problem_columns(conn)
            _ensure_submission_columns(conn)
            _ensure_judge_jobs_table(conn)
            _normalize_legacy_submissions(conn)
            if int(conn.execute("SELECT COUNT(*) FROM submissions").fetchone()[0]) == 0:
                reset_submission_id_sequence(conn)
            conn.commit()
        finally:
            conn.close()


def reset_submission_id_sequence(conn: sqlite3.Connection) -> None:
    """清空 submissions 后调用，使下一条提交记录的 id 从 1 开始。"""
    conn.execute("DELETE FROM sqlite_sequence WHERE name = 'submissions'")


def get_db() -> sqlite3.Connection:
    """供路由模块使用：拿到当前请求的 DB 连接。"""
    return g.db


def _ensure_problem_columns(conn: sqlite3.Connection) -> None:
    """给已有 SQLite 数据库补齐新增字段。"""
    cols = {
        row["name"] for row in conn.execute("PRAGMA table_info(problems)").fetchall()
    }
    if "sample_input" not in cols:
        conn.execute("ALTER TABLE problems ADD COLUMN sample_input TEXT NOT NULL DEFAULT ''")
    if "sample_output" not in cols:
        conn.execute("ALTER TABLE problems ADD COLUMN sample_output TEXT NOT NULL DEFAULT ''")
    if "samples_json" not in cols:
        conn.execute("ALTER TABLE problems ADD COLUMN samples_json TEXT NOT NULL DEFAULT '[]'")
        rows = conn.execute(
            "SELECT id, sample_input, sample_output FROM problems "
            "WHERE COALESCE(sample_input, '') != '' OR COALESCE(sample_output, '') != ''"
        ).fetchall()
        for row in rows:
            samples = [{
                "input": row["sample_input"] or "",
                "output": row["sample_output"] or "",
            }]
            conn.execute(
                "UPDATE problems SET samples_json = ? WHERE id = ?",
                (json.dumps(samples, ensure_ascii=False), row["id"]),
            )
    if "difficulty" not in cols:
        conn.execute(
            "ALTER TABLE problems ADD COLUMN difficulty TEXT NOT NULL DEFAULT ''"
        )
    if "tags" not in cols:
        conn.execute("ALTER TABLE problems ADD COLUMN tags TEXT NOT NULL DEFAULT ''")
    if "visibility" not in cols:
        conn.execute(
            "ALTER TABLE problems ADD COLUMN visibility TEXT NOT NULL DEFAULT 'published'"
        )


def _ensure_judge_jobs_table(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS judge_jobs (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            submission_id INTEGER NOT NULL UNIQUE REFERENCES submissions(id) ON DELETE CASCADE,
            status        TEXT    NOT NULL DEFAULT 'queued',
            priority      INTEGER NOT NULL DEFAULT 0,
            attempts      INTEGER NOT NULL DEFAULT 0,
            max_attempts  INTEGER NOT NULL DEFAULT 3,
            run_after     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            locked_at     TIMESTAMP,
            locked_by     TEXT,
            last_error    TEXT,
            created_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at    TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS ix_judge_jobs_status
            ON judge_jobs(status, run_after, priority, id);
        CREATE INDEX IF NOT EXISTS ix_judge_jobs_submission
            ON judge_jobs(submission_id);
        """
    )


def _ensure_submission_columns(conn: sqlite3.Connection) -> None:
    cols = {
        row["name"] for row in conn.execute("PRAGMA table_info(submissions)").fetchall()
    }
    if "language" not in cols:
        conn.execute("ALTER TABLE submissions ADD COLUMN language TEXT")
    if "file_size" not in cols:
        conn.execute("ALTER TABLE submissions ADD COLUMN file_size INTEGER")
    if "time_used" not in cols:
        conn.execute("ALTER TABLE submissions ADD COLUMN time_used REAL")
    if "memory_used" not in cols:
        conn.execute("ALTER TABLE submissions ADD COLUMN memory_used INTEGER")
    if "judge_started_at" not in cols:
        conn.execute("ALTER TABLE submissions ADD COLUMN judge_started_at TIMESTAMP")
    if "judge_error" not in cols:
        conn.execute("ALTER TABLE submissions ADD COLUMN judge_error TEXT")
    if "judge_worker" not in cols:
        conn.execute("ALTER TABLE submissions ADD COLUMN judge_worker TEXT")
    if "judge_sandbox" not in cols:
        conn.execute("ALTER TABLE submissions ADD COLUMN judge_sandbox TEXT")


def _normalize_legacy_submissions(conn: sqlite3.Connection) -> None:
    """IE 等非标准状态改为 RE/WA；尽量从日志回填用时与内存。"""
    from oj_util import normalize_status, parse_resource_maxima

    rows = conn.execute(
        "SELECT id, status, score, raw_output, time_used, memory_used FROM submissions"
    ).fetchall()
    for row in rows:
        new_status = normalize_status(row["status"], float(row["score"] or 0))
        time_used = row["time_used"]
        memory_used = row["memory_used"]
        raw = row["raw_output"] or ""
        if raw:
            pt, pm = parse_resource_maxima(raw)
            if time_used is None and pt is not None:
                time_used = pt
            if memory_used is None and pm is not None:
                memory_used = pm
        if (
            new_status != row["status"]
            or time_used != row["time_used"]
            or memory_used != row["memory_used"]
        ):
            conn.execute(
                "UPDATE submissions SET status = ?, time_used = ?, memory_used = ? "
                "WHERE id = ?",
                (new_status, time_used, memory_used, row["id"]),
            )


# --------- 给离线脚本 / 测试用的 helper ---------
@contextmanager
def open_db(db_path: str) -> Iterator[sqlite3.Connection]:
    conn = _connect(db_path)
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()
