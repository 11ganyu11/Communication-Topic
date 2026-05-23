#!/usr/bin/env python3
"""Flask 评测队列与状态接口冒烟测试（无需真实跑 judge）。"""
from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

WEB_ROOT = Path(__file__).resolve().parents[1] / "web"
sys.path.insert(0, str(WEB_ROOT))

from app import create_app  # noqa: E402
from judge_queue import init_judge_workers, judge_queue  # noqa: E402


def _make_app(tmp: Path, *, start_workers: bool = False):
    tmp.mkdir(parents=True, exist_ok=True)
    (tmp / "uploads").mkdir(exist_ok=True)
    (tmp / "instance").mkdir(exist_ok=True)

    import app as app_module
    import judge_queue as jq_mod

    jq_mod.judge_queue._started = False
    jq_mod.judge_queue._workers.clear()
    orig_init = app_module.init_judge_workers
    app_module.init_judge_workers = lambda _app: None
    try:
        app = create_app()
    finally:
        app_module.init_judge_workers = orig_init
    app.config.update(
        TESTING=True,
        DB_PATH=str(tmp / "instance" / "test.db"),
        UPLOADS_DIR=str(tmp / "uploads"),
        JUDGE_WORKERS=1,
    )
    from models import db_init

    db_init(app)
    if start_workers:
        init_judge_workers(app)
    return app


def _seed_problem_and_sub(conn: sqlite3.Connection) -> int:
    conn.execute(
        "INSERT INTO problems (title, statement, problem_dir) VALUES (?, ?, ?)",
        ("t", "s", "private-index"),
    )
    pid = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        "INSERT INTO submissions "
        "(problem_id, nickname, alice_filename, alice_path, bob_filename, bob_path, status, detail) "
        "VALUES (?, ?, ?, ?, ?, ?, 'PENDING', ?)",
        (pid, "u", "a.cpp", "/tmp/a.cpp", "b.cpp", "/tmp/b.cpp", "queued"),
    )
    conn.commit()
    return int(conn.execute("SELECT last_insert_rowid()").fetchone()[0])


def test_submission_status_json():
    with tempfile.TemporaryDirectory() as td:
        app = _make_app(Path(td))
        with app.app_context():
            conn = sqlite3.connect(app.config["DB_PATH"])
            conn.row_factory = sqlite3.Row
            sid = _seed_problem_and_sub(conn)
            conn.close()

        client = app.test_client()
        r = client.get(f"/submission/{sid}/status")
        assert r.status_code == 200
        data = json.loads(r.data)
        assert data["id"] == sid
        assert data["status"] in ("PENDING", "JUDGING")
        assert data["done"] is False
        assert "queue_ahead" in data


def test_enqueue_updates_to_judging(monkeypatch=None):
    """入队后 worker 应把状态改为 JUDGING（评测本身被 mock）。"""
    with tempfile.TemporaryDirectory() as td:
        app = _make_app(Path(td), start_workers=True)
        judged = threading.Event()

        def fake_judge(**_kwargs):
            from judger import JudgeResult

            judged.set()
            return JudgeResult(
                status="AC",
                score=100.0,
                detail="ok",
                raw_output="AC 100 ok\n",
                elapsed_sec=0.1,
                sandbox="mock",
            )

        import judger

        orig = judger.judge
        judger.judge = fake_judge
        try:
            with app.app_context():
                conn = sqlite3.connect(app.config["DB_PATH"])
                conn.row_factory = sqlite3.Row
                sid = _seed_problem_and_sub(conn)
                conn.close()

            judge_queue.enqueue(sid)
            assert judged.wait(timeout=5.0)

            client = app.test_client()
            for _ in range(30):
                r = client.get(f"/submission/{sid}/status")
                data = json.loads(r.data)
                if data.get("done"):
                    assert data["status"] == "AC"
                    break
                time.sleep(0.1)
            else:
                raise AssertionError("submission did not finish in time")
        finally:
            judger.judge = orig


def test_parse_communication_trace():
    from oj_util import parse_communication_trace

    raw = "\n".join([
        "[Test 1]  input=testdata/1.in  full_score=100",
        '[cj-trace] {"seq":1,"peer":"alice","direction":"manager->alice","kind":"line","bytes":4,"payload":"42","truncated":false}',
        '[cj-trace] {"seq":1000001,"peer":"alice","direction":"alice->manager","kind":"fd","layer":"fd","bytes":4,"payload_len":4,"payload":"PING","payload_hex":"50 49 4e 47","truncated":false}',
        '[cj-trace] {"seq":2,"peer":"bob","direction":"bob->manager","kind":"binary","bytes":7,"payload_len":3,"payload":"ACK","payload_hex":"41 43 4b","truncated":false}',
        "AC 100 ok",
    ])
    trace = parse_communication_trace(raw)

    assert trace["total"] == 3
    assert trace["omitted"] == 0
    assert len(trace["groups"]) == 1
    assert trace["groups"][0]["label"] == "测试点 #1（testdata/1.in）"
    assert len(trace["groups"][0]["events"]) == 3
    assert trace["events"][0]["test_index"] == 1
    assert trace["events"][0]["from"] == "Manager"
    assert trace["events"][0]["to"] == "Alice"
    assert trace["events"][1]["layer"] == "fd"
    assert trace["events"][1]["payload_hex"] == "50 49 4e 47"
    assert trace["events"][2]["kind"] == "binary"
    assert trace["events"][2]["payload"] == "ACK"
    assert trace["events"][2]["payload_len"] == 3


if __name__ == "__main__":
    test_submission_status_json()
    print("test_submission_status_json OK")
    test_enqueue_updates_to_judging()
    print("test_enqueue_updates_to_judging OK")
    test_parse_communication_trace()
    print("test_parse_communication_trace OK")
    print("all passed")
