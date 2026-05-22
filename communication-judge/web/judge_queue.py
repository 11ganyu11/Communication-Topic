"""
judge_queue.py - SQLite 持久化评测队列。

队列任务写入 judge_jobs 表，worker 从数据库领取任务。这样 Web 进程重启后，
仍可恢复 queued / 超时 running 的提交，不再依赖单纯的进程内 Queue。
"""
from __future__ import annotations

import sqlite3
import threading
import time
from datetime import datetime, timedelta

from flask import Flask

_STALE_MINUTES = 30
_IDLE_SLEEP_SEC = 0.75


def _connect(app: Flask) -> sqlite3.Connection:
    conn = sqlite3.connect(app.config["DB_PATH"], detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def recover_stale_submissions(app: Flask) -> int:
    """启动时把长时间卡在 JUDGING/running 的任务恢复为 PENDING/queued。"""
    cutoff = datetime.utcnow() - timedelta(minutes=_STALE_MINUTES)
    with app.app_context():
        conn = _connect(app)
        try:
            cur = conn.execute(
                """
                UPDATE submissions
                SET status = 'PENDING',
                    detail = COALESCE(detail, '') || ' [服务重启后重新排队]',
                    judge_error = 'recovered from stale JUDGING'
                WHERE status = 'JUDGING'
                  AND judged_at IS NULL
                  AND (judge_started_at IS NULL OR judge_started_at < ?)
                """,
                (cutoff,),
            )
            conn.execute(
                """
                UPDATE judge_jobs
                SET status = 'queued',
                    locked_at = NULL,
                    locked_by = NULL,
                    last_error = 'recovered from stale running job',
                    run_after = CURRENT_TIMESTAMP,
                    updated_at = CURRENT_TIMESTAMP
                WHERE status = 'running'
                  AND (locked_at IS NULL OR locked_at < ?)
                """,
                (cutoff,),
            )
            conn.commit()
            return int(cur.rowcount or 0)
        finally:
            conn.close()


def enqueue_all_pending(app: Flask) -> int:
    """启动后将库中 PENDING 的提交同步到持久化队列表。"""
    with app.app_context():
        conn = _connect(app)
        try:
            rows = conn.execute(
                "SELECT id FROM submissions WHERE status = 'PENDING' ORDER BY id"
            ).fetchall()
            for row in rows:
                _enqueue_with_conn(conn, int(row["id"]), reset_attempts=False)
            conn.commit()
            return len(rows)
        finally:
            conn.close()


def _enqueue_with_conn(
    conn: sqlite3.Connection,
    sid: int,
    *,
    priority: int = 0,
    reset_attempts: bool = True,
) -> None:
    row = conn.execute(
        "SELECT id FROM judge_jobs WHERE submission_id = ?", (sid,)
    ).fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO judge_jobs (submission_id, status, priority) VALUES (?, 'queued', ?)",
            (sid, priority),
        )
        return

    attempts_sql = "attempts = 0," if reset_attempts else ""
    conn.execute(
        f"""
        UPDATE judge_jobs
        SET status = 'queued',
            priority = MAX(priority, ?),
            {attempts_sql}
            run_after = CURRENT_TIMESTAMP,
            locked_at = NULL,
            locked_by = NULL,
            last_error = NULL,
            updated_at = CURRENT_TIMESTAMP
        WHERE submission_id = ?
        """,
        (priority, sid),
    )


def queue_submission(app: Flask, sid: int, *, priority: int = 0) -> None:
    """对外入口：把提交写入持久化队列。"""
    with app.app_context():
        conn = _connect(app)
        try:
            _enqueue_with_conn(conn, sid, priority=priority, reset_attempts=True)
            conn.commit()
        finally:
            conn.close()
    judge_queue.wake()


def _claim_next_job(app: Flask, worker_id: int) -> sqlite3.Row | None:
    conn = _connect(app)
    worker_name = f"worker-{worker_id}"
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            """
            SELECT j.id, j.submission_id
            FROM judge_jobs j
            JOIN submissions s ON s.id = j.submission_id
            WHERE j.status = 'queued'
              AND j.run_after <= CURRENT_TIMESTAMP
              AND j.attempts < j.max_attempts
              AND s.status IN ('PENDING', 'JUDGING')
            ORDER BY j.priority DESC, j.id ASC
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            conn.commit()
            return None
        conn.execute(
            """
            UPDATE judge_jobs
            SET status = 'running',
                attempts = attempts + 1,
                locked_at = CURRENT_TIMESTAMP,
                locked_by = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (worker_name, row["id"]),
        )
        conn.commit()
        return row
    except sqlite3.OperationalError:
        conn.rollback()
        return None
    finally:
        conn.close()


def _finish_job(
    app: Flask,
    job_id: int,
    submission_id: int,
    status: str,
    error: str | None = None,
) -> None:
    conn = _connect(app)
    try:
        if status == "failed":
            job = conn.execute(
                "SELECT attempts, max_attempts FROM judge_jobs WHERE id = ?",
                (job_id,),
            ).fetchone()
            if job is not None and int(job["attempts"] or 0) < int(job["max_attempts"] or 0):
                delay = min(300, max(15, int(job["attempts"] or 1) * 30))
                conn.execute(
                    """
                    UPDATE judge_jobs
                    SET status = 'queued',
                        run_after = DATETIME(CURRENT_TIMESTAMP, ?),
                        locked_at = NULL,
                        locked_by = NULL,
                        last_error = ?,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                    """,
                    (f"+{delay} seconds", error, job_id),
                )
                conn.execute(
                    """
                    UPDATE submissions
                    SET status = 'PENDING',
                        detail = ?,
                        judge_error = ?
                    WHERE id = ?
                    """,
                    (
                        f"后台评测异常，{delay} 秒后自动重试。",
                        error,
                        submission_id,
                    ),
                )
                conn.commit()
                return

        conn.execute(
            """
            UPDATE judge_jobs
            SET status = ?,
                locked_at = NULL,
                locked_by = NULL,
                last_error = ?,
                updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
            """,
            (status, error, job_id),
        )
        conn.commit()
    finally:
        conn.close()


def _run_one_submission(app: Flask, sid: int, worker_id: int) -> tuple[bool, str | None]:
    from pathlib import Path

    from judger import judge
    from oj_util import normalize_status, parse_resource_maxima

    with app.app_context():
        conn = _connect(app)
        try:
            sub = conn.execute(
                "SELECT s.*, p.problem_dir AS problem_dir "
                "FROM submissions s JOIN problems p ON p.id = s.problem_id "
                "WHERE s.id = ?",
                (sid,),
            ).fetchone()
            if sub is None:
                return False, "submission missing"
            if sub["status"] not in ("PENDING", "JUDGING"):
                return True, None

            problem = conn.execute(
                "SELECT * FROM problems WHERE id = ?", (sub["problem_id"],)
            ).fetchone()
            if problem is None:
                conn.execute(
                    "UPDATE submissions SET status = 'ENV', score = 0, "
                    "detail = ?, judge_error = ?, judged_at = ?, "
                    "judge_worker = ? WHERE id = ?",
                    (
                        "题目不存在，无法评测。",
                        "problem missing",
                        datetime.utcnow(),
                        f"worker-{worker_id}",
                        sid,
                    ),
                )
                conn.commit()
                return False, "problem missing"

            started = datetime.utcnow()
            conn.execute(
                "UPDATE submissions SET status = 'JUDGING', judge_started_at = ?, "
                "judge_worker = ?, judge_error = NULL WHERE id = ?",
                (started, f"worker-{worker_id}", sid),
            )
            conn.commit()

            problem_dir = Path(app.config["PROBLEMS_DIR"]) / problem["problem_dir"]
            try:
                result = judge(
                    run_sh=app.config["RUN_SH"],
                    problem_dir=str(problem_dir),
                    alice_src=sub["alice_path"],
                    bob_src=sub["bob_path"],
                )
                max_time, max_mem = parse_resource_maxima(result.raw_output)
                time_used = max_time if max_time is not None else result.time_used
                if time_used is None and result.elapsed_sec > 0:
                    time_used = result.elapsed_sec
                memory_used = max_mem if max_mem is not None else result.memory_used_kb
                status = normalize_status(result.status, result.score)
                sandbox = getattr(result, "sandbox", None) or ""
                conn.execute(
                    "UPDATE submissions SET status = ?, score = ?, detail = ?, "
                    "raw_output = ?, judged_at = ?, time_used = ?, memory_used = ?, "
                    "judge_sandbox = ?, judge_error = NULL WHERE id = ?",
                    (
                        status,
                        result.score,
                        result.detail,
                        result.raw_output,
                        datetime.utcnow(),
                        time_used,
                        memory_used,
                        sandbox,
                        sid,
                    ),
                )
                conn.commit()
                return True, None
            except Exception as exc:
                conn.execute(
                    "UPDATE submissions SET status = 'ENV', score = 0, "
                    "detail = ?, judge_error = ?, judged_at = ?, judge_worker = ? "
                    "WHERE id = ?",
                    (
                        f"后台评测异常：{exc}",
                        str(exc),
                        datetime.utcnow(),
                        f"worker-{worker_id}",
                        sid,
                    ),
                )
                conn.commit()
                return False, str(exc)
        finally:
            conn.close()


class JudgeQueue:
    def __init__(self) -> None:
        self._workers: list[threading.Thread] = []
        self._started = False
        self._lock = threading.Lock()
        self._wake_event = threading.Event()
        self._app: Flask | None = None

    def start(self, app: Flask, num_workers: int = 1) -> None:
        with self._lock:
            if self._started:
                return
            self._app = app
            recover_stale_submissions(app)
            enqueue_all_pending(app)
            n = max(1, int(num_workers))
            for wid in range(n):
                t = threading.Thread(
                    target=self._worker_loop,
                    args=(app, wid),
                    name=f"cj-judge-worker-{wid}",
                    daemon=True,
                )
                t.start()
                self._workers.append(t)
            self._started = True
            self.wake()

    def enqueue(self, sid: int) -> None:
        if self._app is None:
            return
        queue_submission(self._app, sid)

    def wake(self) -> None:
        self._wake_event.set()

    def pending_count(self) -> int:
        if self._app is None:
            return 0
        with self._app.app_context():
            conn = _connect(self._app)
            try:
                return int(
                    conn.execute(
                        "SELECT COUNT(*) FROM judge_jobs WHERE status = 'queued'"
                    ).fetchone()[0]
                )
            finally:
                conn.close()

    def _worker_loop(self, app: Flask, worker_id: int) -> None:
        while True:
            job = _claim_next_job(app, worker_id)
            if job is None:
                self._wake_event.wait(_IDLE_SLEEP_SEC)
                self._wake_event.clear()
                continue
            ok, error = _run_one_submission(app, int(job["submission_id"]), worker_id)
            _finish_job(
                app,
                int(job["id"]),
                int(job["submission_id"]),
                "done" if ok else "failed",
                error,
            )
            time.sleep(0.05)


judge_queue = JudgeQueue()


def init_judge_workers(app: Flask) -> None:
    num = int(app.config.get("JUDGE_WORKERS", 1))
    judge_queue.start(app, num_workers=num)


def enqueue_submission(sid: int) -> None:
    judge_queue.enqueue(sid)
