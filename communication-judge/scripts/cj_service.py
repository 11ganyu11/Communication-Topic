#!/usr/bin/env python3
"""
cj_service.py - 通信题评测服务（CLI + JSON）

JSON 模式（stdin 一行或整个 JSON 对象）:
  {"problem_dir": "...", "alice_src": "...", "bob_src": "...", ...}

CLI 模式（兼容原 run.sh）:
  cj_service.py <problem_dir> <alice_src> [bob_src] [test_index]
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

VERDICT_RE = re.compile(
    r"^(AC|WA|CE|PE|TLE|MLE|RE|IE)\s+([\d.]+)?\s*(.*)$"
)
METRICS_RE = re.compile(
    r"^\[metrics\]\s+time_sec=([\d.]+)\s+memory_kb=(\d+)\s*$"
)


@dataclass
class TestcaseResult:
    index: int
    input: str
    max_score: float
    status: str
    score_pct: float
    detail: str
    time_sec: float | None = None
    memory_kb: int | None = None


@dataclass
class JudgeResponse:
    status: str
    score: float
    detail: str
    problem_dir: str
    submission_model: str
    sandbox: str
    elapsed_sec: float
    testcases: list[TestcaseResult] = field(default_factory=list)
    raw_log: str = ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["testcases"] = [asdict(t) for t in self.testcases]
        return d


def _root() -> Path:
    return Path(__file__).resolve().parent.parent


def _load_problem_json(path: Path) -> dict:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def _read_limits(pjson: dict, key: str, default: Any) -> Any:
    return pjson.get("limits", {}).get(key, default)


def _compile(
    root: Path,
    model: str,
    role: str,
    src: str,
    out: Path,
    problem_abs: Path,
    header: str,
) -> tuple[bool, str]:
    if model == "cpp_functions":
        cmd = [
            str(root / "scripts" / "compile_function_cpp.sh"),
            role,
            src,
            str(out),
            str(problem_abs),
            header,
        ]
    else:
        cmd = [str(root / "scripts" / "compile.sh"), src, str(out)]
    p = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if p.returncode != 0:
        err = (p.stderr or p.stdout or "compile failed").strip()
        return False, err
    return True, ""


def _parse_judge_log(log: str) -> tuple[float, str, str, float | None, int | None]:
    last = None
    time_sec = None
    memory_kb = None
    for line in log.splitlines():
        m = METRICS_RE.match(line.strip())
        if m:
            time_sec = float(m.group(1))
            memory_kb = int(m.group(2))
        m = VERDICT_RE.match(line.strip())
        if m:
            last = m
    if last is None:
        return 0.0, "RE", "no verdict line", time_sec, memory_kb
    pct = float(last.group(2) or 0)
    return pct, last.group(1), (last.group(3) or "").strip(), time_sec, memory_kb


def _can_use_isolate_cg() -> bool:
    if os.environ.get("CJ_SANDBOX", "1") == "0":
        return False
    import shutil as _sh
    if _sh.which(os.environ.get("CJ_ISOLATE_BIN", "isolate")) is None:
        return False
    cg_file = Path("/run/isolate/cgroup")
    if not cg_file.is_file():
        return False
    root = cg_file.read_text(encoding="utf-8").strip()
    if "init.scope" in root:
        return False
    p = Path(root)
    if not p.is_dir() or not (p / "cpuset.cpus").is_file():
        return False
    procs = p / "cgroup.procs"
    try:
        return os.access(procs, os.W_OK)
    except OSError:
        return False


def _sandbox_label(sandbox: bool) -> str:
    if not sandbox:
        return "none"
    return "isolate" if _can_use_isolate_cg() else "rlimit-only"


def _run_judge(
    root: Path,
    work: Path,
    problem_dir: Path,
    judge_bin: Path,
    alice_bin: Path,
    bob_bin: Path,
    mgr_bin: Path,
    in_abs: Path,
    limits: dict,
    sandbox: bool,
) -> tuple[int, str]:
    tl_a = limits["tl_alice"]
    tl_b = limits["tl_bob"]
    tl_m = limits["tl_manager"]
    ml_a = limits["ml_alice"]
    ml_b = limits["ml_bob"]
    ml_m = limits["ml_manager"]

    local_judge = work / "judge"
    if (
        not local_judge.is_file()
        or local_judge.stat().st_mtime < judge_bin.stat().st_mtime
    ):
        shutil.copy2(judge_bin, local_judge)
        local_judge.chmod(0o755)

    try:
        in_rel = in_abs.relative_to(problem_dir)
    except ValueError:
        in_rel = Path(in_abs.name)

    if sandbox and _can_use_isolate_cg():
        box = "/box"
        prob = "/problem"
        cmd = [
            f"{box}/judge",
            "--alice", f"{box}/alice",
            "--bob", f"{box}/bob",
            "--manager", f"{box}/manager",
            "--input", f"{prob}/{in_rel.as_posix()}",
            "--tl-alice", str(tl_a),
            "--tl-bob", str(tl_b),
            "--tl-manager", str(tl_m),
            "--ml-alice", str(ml_a),
            "--ml-bob", str(ml_b),
            "--ml-manager", str(ml_m),
            "--workdir", box,
        ]
        use_isolate = True
    else:
        cmd = [
            str(local_judge),
            "--alice", str(alice_bin),
            "--bob", str(bob_bin),
            "--manager", str(mgr_bin),
            "--input", str(in_abs),
            "--tl-alice", str(tl_a),
            "--tl-bob", str(tl_b),
            "--tl-manager", str(tl_m),
            "--ml-alice", str(ml_a),
            "--ml-bob", str(ml_b),
            "--ml-manager", str(ml_m),
            "--workdir", str(work),
        ]
        use_isolate = False

    wall = max(tl_a, tl_b, tl_m) * 2 + 5.0
    log_path = work / "judge_last.log"

    if use_isolate:
        sb = root / "scripts" / "isolate_sandbox.sh"
        max_proc = os.environ.get("CJ_MAX_PROC", "256")
        full = [
            "bash", str(sb),
            str(work),
            str(problem_dir),
            str(wall),
            str(max(ml_a, ml_b, ml_m)),
            max_proc,
            "--",
            *cmd,
        ]
    else:
        full = cmd

    with log_path.open("w", encoding="utf-8") as logf:
        p = subprocess.run(
            full,
            cwd=str(work),
            stdout=logf,
            stderr=subprocess.STDOUT,
            check=False,
        )
    text = log_path.read_text(encoding="utf-8", errors="replace")
    # 默认不在 isolate 失败后降级重跑，避免沙箱违规或超时任务绕过隔离。
    if (
        use_isolate
        and p.returncode != 0
        and os.environ.get("CJ_ALLOW_RLIMIT_FALLBACK", "0") == "1"
    ):
        host_cmd = [
            str(local_judge),
            "--alice", str(alice_bin),
            "--bob", str(bob_bin),
            "--manager", str(mgr_bin),
            "--input", str(in_abs),
            "--tl-alice", str(tl_a),
            "--tl-bob", str(tl_b),
            "--tl-manager", str(tl_m),
            "--ml-alice", str(ml_a),
            "--ml-bob", str(ml_b),
            "--ml-manager", str(ml_m),
            "--workdir", str(work),
        ]
        with log_path.open("a", encoding="utf-8") as logf:
            logf.write(
                "\n[isolate_sandbox] failed, retry with rlimit-only\n"
            )
            p = subprocess.run(
                host_cmd,
                cwd=str(work),
                stdout=logf,
                stderr=subprocess.STDOUT,
                check=False,
            )
        text = log_path.read_text(encoding="utf-8", errors="replace")
    return p.returncode, text


def judge_request(req: dict) -> JudgeResponse:
    t0 = time.monotonic()
    root = _root()
    problem_dir = Path(req["problem_dir"]).resolve()
    pjson_path = problem_dir / "problem.json"
    if not pjson_path.is_file():
        raise FileNotFoundError(f"missing {pjson_path}")

    pjson = _load_problem_json(pjson_path)
    model = pjson.get("submission_model", "process_io")
    header = pjson.get("function_header", {}).get("filename", "")

    alice_src = str(Path(req["alice_src"]).resolve())
    bob_src = str(req.get("bob_src") or alice_src)
    bob_src = str(Path(bob_src).resolve())
    test_index = req.get("test_index")
    sandbox = bool(req.get("sandbox", True))

    judge_bin = root / "bin" / "judge"
    if not judge_bin.is_file():
        subprocess.run(
            ["make", "-C", str(root / "manager")],
            check=True,
            capture_output=True,
        )

    problem_name = problem_dir.name
    work = Path(
        tempfile.mkdtemp(prefix=f"cj-{problem_name}-", dir="/tmp")
    )
    logs: list[str] = []
    try:
        mgr_src = problem_dir / "checker.cpp"
        if not mgr_src.is_file():
            raise FileNotFoundError(f"missing {mgr_src}")

        mgr_bin = work / "manager"
        alice_bin = work / "alice"
        bob_bin = work / "bob"

        logs.append(f"[cj_service] root={root}")
        logs.append(f"[cj_service] problem={problem_dir}")
        logs.append(f"[cj_service] workdir={work}")
        sb_label = _sandbox_label(sandbox)
        if sandbox and sb_label == "rlimit-only":
            logs.append("[cj_service] isolate cgroup 不可用，使用 rlimit 模式")
        logs.append(f"[cj_service] sandbox={sb_label}")
        logs.append(
            "[cj_service] hardening="
            f"no_net={os.environ.get('CJ_NO_NET', '1')}, "
            f"seccomp={os.environ.get('CJ_SECCOMP', 'auto')}, "
            f"max_proc={os.environ.get('CJ_MAX_PROC', '256')}, "
            f"fsize_kb={os.environ.get('CJ_FSIZE_KB', '65536')}, "
            f"fallback={os.environ.get('CJ_ALLOW_RLIMIT_FALLBACK', '0')}"
        )

        subprocess.run(
            [
                "g++", "-O2", "-std=c++17", "-Wall",
                f"-I{root / 'manager'}",
                "-o", str(mgr_bin),
                str(mgr_src),
            ],
            check=True,
            capture_output=True,
            text=True,
        )

        ok, err = _compile(
            root, model, "alice", alice_src, alice_bin, problem_dir, header
        )
        if not ok:
            return JudgeResponse(
                status="CE",
                score=0.0,
                detail=f"Alice compile failed: {err}",
                problem_dir=str(problem_dir),
                submission_model=model,
                sandbox=sb_label,
                elapsed_sec=time.monotonic() - t0,
                raw_log="\n".join(logs),
            )
        ok, err = _compile(
            root, model, "bob", bob_src, bob_bin, problem_dir, header
        )
        if not ok:
            return JudgeResponse(
                status="CE",
                score=0.0,
                detail=f"Bob compile failed: {err}",
                problem_dir=str(problem_dir),
                submission_model=model,
                sandbox=sb_label,
                elapsed_sec=time.monotonic() - t0,
                raw_log="\n".join(logs),
            )

        limits = {
            "tl_alice": float(_read_limits(pjson, "tl_alice_sec", 1.0)),
            "tl_bob": float(_read_limits(pjson, "tl_bob_sec", 1.0)),
            "tl_manager": float(_read_limits(pjson, "tl_manager_sec", 5.0)),
            "ml_alice": int(_read_limits(pjson, "ml_alice_mb", 256)),
            "ml_bob": int(_read_limits(pjson, "ml_bob_mb", 256)),
            "ml_manager": int(_read_limits(pjson, "ml_manager_mb", 256)),
        }

        testcases = pjson.get("testcases", [])
        if not testcases:
            return JudgeResponse(
                status="RE",
                score=0.0,
                detail="no testcases",
                problem_dir=str(problem_dir),
                submission_model=model,
                sandbox=sb_label,
                elapsed_sec=time.monotonic() - t0,
                raw_log="\n".join(logs),
            )

        total_max = 0.0
        got = 0.0
        results: list[TestcaseResult] = []
        first_fail_status = ""
        first_fail_detail = ""
        ran = 0

        logs.append("")
        logs.append("================ start judging ================")

        for idx, tc in enumerate(testcases, start=1):
            if test_index is not None and idx != int(test_index):
                continue
            ran += 1
            in_rel = tc["input"]
            max_score = float(tc.get("score", 0))
            in_abs = problem_dir / in_rel
            total_max += max_score

            logs.append("")
            logs.append(f"[Test {idx}]  input={in_rel}  full_score={max_score}")

            rc, log = _run_judge(
                root, work, problem_dir, judge_bin,
                alice_bin, bob_bin, mgr_bin, in_abs,
                limits, sandbox,
            )
            logs.append(log)

            if rc != 0:
                first_fail_status = "RE"
                first_fail_detail = f"judge exited with code {rc} at test {idx}"
                results.append(
                    TestcaseResult(
                        index=idx,
                        input=in_rel,
                        max_score=max_score,
                        status="RE",
                        score_pct=0.0,
                        detail=first_fail_detail,
                    )
                )
                break

            pct, st, detail, t_sec, m_kb = _parse_judge_log(log)
            got += max_score * pct / 100.0
            results.append(
                TestcaseResult(
                    index=idx,
                    input=in_rel,
                    max_score=max_score,
                    status=st,
                    score_pct=pct,
                    detail=detail,
                    time_sec=t_sec,
                    memory_kb=m_kb,
                )
            )
            logs.append(f"{st} {pct} test {idx}")
            if st != "AC":
                first_fail_status = st
                first_fail_detail = f"test {idx}: {detail or st}"
                break

        logs.append("")
        logs.append("================ done ================")

        if ran == 0:
            status, score, detail = "RE", 0.0, "no testcases matched"
        elif first_fail_status:
            status, score, detail = first_fail_status, 0.0, first_fail_detail
        elif total_max > 0 and abs(got - total_max) < 1e-6:
            status, score, detail = "AC", 100.0, "all tests passed"
        else:
            status, score, detail = "WA", 0.0, "scored 0/100"

        sb_label = _sandbox_label(sandbox)

        return JudgeResponse(
            status=status,
            score=score,
            detail=detail,
            problem_dir=str(problem_dir),
            submission_model=model,
            sandbox=sb_label,
            elapsed_sec=time.monotonic() - t0,
            testcases=results,
            raw_log="\n".join(logs),
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _legacy_stdout_line(resp: JudgeResponse) -> str:
    return f"{resp.status} {resp.score:.6f} {resp.detail}"


def main() -> None:
    if len(sys.argv) >= 2 and sys.argv[1] == "--json":
        raw = sys.stdin.read()
        req = json.loads(raw) if raw.strip() else {}
        resp = judge_request(req)
        json.dump(resp.to_dict(), sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
        return

    if len(sys.argv) >= 2 and sys.argv[1] == "--json-file":
        path = Path(sys.argv[2])
        req = json.loads(path.read_text(encoding="utf-8"))
        resp = judge_request(req)
        json.dump(resp.to_dict(), sys.stdout, ensure_ascii=False)
        sys.stdout.write("\n")
        return

    # CLI: problem alice [bob] [test_index]
    if len(sys.argv) < 3:
        print(
            "Usage: cj_service.py <problem_dir> <alice_src> [bob_src] [test_index]\n"
            "       cj_service.py --json  < request.json\n"
            "       cj_service.py --json-file request.json",
            file=sys.stderr,
        )
        sys.exit(64)

    problem_dir = sys.argv[1]
    alice_src = sys.argv[2]
    third = sys.argv[3] if len(sys.argv) > 3 else ""
    fourth = sys.argv[4] if len(sys.argv) > 4 else ""

    pjson = _load_problem_json(Path(problem_dir).resolve() / "problem.json")
    model = pjson.get("submission_model", "process_io")

    test_index = None
    bob_src = alice_src
    if model == "cpp_functions":
        if third and fourth:
            bob_src = third
            test_index = int(fourth)
        elif third and third.isdigit():
            test_index = int(third)
    else:
        if not third:
            print("missing bob source", file=sys.stderr)
            sys.exit(64)
        bob_src = third
        if fourth:
            test_index = int(fourth)

    req = {
        "problem_dir": problem_dir,
        "alice_src": alice_src,
        "bob_src": bob_src,
        "test_index": test_index,
        "sandbox": os.environ.get("CJ_SANDBOX", "1") != "0",
    }
    resp = judge_request(req)
    print(_legacy_stdout_line(resp))
    for line in resp.raw_log.splitlines():
        if line.startswith("[") or line.startswith("=") or line.startswith("[Test"):
            print(line, file=sys.stderr)


if __name__ == "__main__":
    main()
