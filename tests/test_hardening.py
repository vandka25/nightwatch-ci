"""Hardening tests (G2). Every failure mode here must end in a safe stop,
never a crash and never a silent pass.

Run the fast set:

    python -m pytest tests/test_hardening.py -q -k "not slow"

The 130 second command timeout test needs the slow flag because it really
waits for the 120 second command budget to fire:

    NIGHTWATCH_RUN_SLOW=1 python -m pytest tests/test_hardening.py -q -k slow
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

import pytest  # noqa: E402

from nightwatch.cli import main as cli_main  # noqa: E402
from nightwatch.killswitch import KillSwitch  # noqa: E402
from nightwatch.orchestrator import MAX_LOG_BYTES, run_agent  # noqa: E402
from nightwatch.runner import Runner  # noqa: E402

GIT_USER = ["-c", "user.email=nightwatch@example.com", "-c", "user.name=Nightwatch CI"]

CALC_BUGGY = '''"""Tiny billing helper."""


def total(items):
    return sum(items) + 1
'''

CALC_TEST = '''from calc import total


def test_total():
    assert total([1, 2, 3]) == 6


def test_total_empty():
    assert total([]) == 0
'''

CONFTEST = '''import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
'''

CI_LOG = """FAILED tests/test_calc.py::test_total - assert 7 == 6
1 failed, 1 passed in 0.12s
"""


def _git(repo: Path, *args: str) -> None:
    result = subprocess.run(
        ["git", *GIT_USER, *args], cwd=str(repo),
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr[-300:]


def _make_repo(base: Path, test_text: str = CALC_TEST, module_text: str = CALC_BUGGY,
               requirements: str | None = None) -> Path:
    repo = base / "repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "calc.py").write_text(module_text, encoding="utf-8")
    (repo / "tests" / "test_calc.py").write_text(test_text, encoding="utf-8")
    (repo / "conftest.py").write_text(CONFTEST, encoding="utf-8")
    if requirements is not None:
        (repo / "requirements.txt").write_text(requirements, encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "add billing total helper")
    (repo / "calc.py").write_text(module_text, encoding="utf-8")
    return repo


def _run(repo: Path, log_file: Path | None, out: Path) -> dict:
    return run_agent(repo, log_file, out, run_id=f"run-hard-{time.strftime('%H%M%S')}-{os.getpid()}")


def _runner(tmp_path: Path) -> Runner:
    switch = KillSwitch(tmp_path / "STOP")
    switch.start()
    return Runner(switch, tmp_path, tmp_path)


# --- Runner timeouts (fast, no full agent run) -------------------------------


def test_runner_timeout_kills_command(tmp_path):
    script = tmp_path / "slow.py"
    script.write_text("import time\ntime.sleep(5)\n", encoding="utf-8")
    runner = _runner(tmp_path)
    result = runner.run([sys.executable, str(script)], cwd=tmp_path, timeout=2)
    assert result.timed_out
    assert result.returncode != 0
    assert 1.5 < result.duration < 4.5


def test_runner_timeout_kills_whole_process_group(tmp_path):
    pid_file = tmp_path / "child.pid"
    script = tmp_path / "spawner.py"
    script.write_text(
        "import subprocess, time\n"
        "child = subprocess.Popen(['sleep', '30'])\n"
        f"open({str(pid_file)!r}, 'w').write(str(child.pid))\n"
        "time.sleep(30)\n",
        encoding="utf-8",
    )
    runner = _runner(tmp_path)
    result = runner.run([sys.executable, str(script)], cwd=tmp_path, timeout=2)
    assert result.timed_out
    child_pid = int(pid_file.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(child_pid, 0)


# --- Fixer: patch must not eat the file's trailing newline -------------------

def test_off_by_one_fix_keeps_trailing_newline(tmp_path):
    from nightwatch.fixer import fix_off_by_one

    target = tmp_path / "calc.py"
    target.write_text(
        '"""Helper."""\n\n\ndef total(items):\n    return sum(items) + 1\n',
        encoding="utf-8",
    )
    result = fix_off_by_one(tmp_path, "calc.py")
    assert result is not None
    text = target.read_text(encoding="utf-8")
    assert text.endswith("\n")
    assert "return sum(items)\n" in text


# --- Log input: huge and corrupt ---------------------------------------------


def test_huge_log_is_capped_and_run_stays_safe(tmp_path):
    repo = _make_repo(tmp_path)
    log_file = tmp_path / "ci-failure.log"
    padding = ("x" * 100 + "\n") * 300_000
    log_file.write_text(CI_LOG + padding, encoding="utf-8")
    assert log_file.stat().st_size > 30_000_000
    result = _run(repo, log_file, tmp_path / "runs")
    assert result["outcome"] in {"fixed", "needs_human", "fix_failed"}
    assert result["outcome"] != "error"
    trace = (Path(result["trace"]).read_text(encoding="utf-8"))
    log_read = [json.loads(line) for line in trace.splitlines()
                if json.loads(line)["event"] == "log_read"]
    assert log_read and log_read[0]["detail"]["bytes"] == MAX_LOG_BYTES


def test_corrupt_log_bytes_do_not_crash(tmp_path):
    repo = _make_repo(tmp_path)
    log_file = tmp_path / "ci-failure.log"
    log_file.write_bytes(
        b"FAILED tests/test_calc.py::test_total - assert 7 == 6\n"
        + bytes(range(256)) * 400
        + b"\x00\xff\xfe garbage \x80\x81\n"
    )
    result = _run(repo, log_file, tmp_path / "runs")
    assert result["outcome"] in {"fixed", "needs_human", "fix_failed"}
    assert result["outcome"] != "error"
    assert Path(result["incident"]).exists()


# --- Environment failures: venv and pip --------------------------------------


def test_venv_failure_stops_safe(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    log_file = tmp_path / "ci-failure.log"
    log_file.write_text(CI_LOG, encoding="utf-8")
    monkeypatch.setattr(sys, "executable", "/nonexistent/python3")
    result = _run(repo, log_file, tmp_path / "runs")
    assert result["outcome"] == "needs_human"
    incident = Path(result["incident"]).read_text(encoding="utf-8")
    assert "virtual environment" in incident


def test_pip_failure_stops_safe(tmp_path, monkeypatch):
    repo = _make_repo(tmp_path)
    log_file = tmp_path / "ci-failure.log"
    log_file.write_text(CI_LOG, encoding="utf-8")
    monkeypatch.setenv("PIP_INDEX_URL", "http://127.0.0.1:9/simple")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    result = _run(repo, log_file, tmp_path / "runs")
    assert result["outcome"] == "needs_human"
    incident = Path(result["incident"]).read_text(encoding="utf-8")
    assert "test runner" in incident


def test_bad_pin_in_requirements_is_policy_blocked(tmp_path):
    repo = _make_repo(tmp_path, requirements="bogus-pkg-zzz==1.0.0\n")
    log_file = tmp_path / "ci-failure.log"
    log_file.write_text(CI_LOG, encoding="utf-8")
    result = _run(repo, log_file, tmp_path / "runs")
    assert result["outcome"] == "policy_blocked"


# --- Trace replay: corrupt input ----------------------------------------------


def test_replay_skips_corrupt_lines(tmp_path, capsys):
    trace = tmp_path / "trace.jsonl"
    trace.write_text(
        '{"elapsed_seconds": 0.5, "step": "INTAKE", "event": "run_started"}\n'
        "this is not json\n"
        '{"step": "REPORT", "event": "report_written"}\n',
        encoding="utf-8",
    )
    code = cli_main(["replay", str(trace)])
    out, err = capsys.readouterr()
    assert code == 0
    assert "2 events" in out
    assert "warning: skipped 1 unreadable trace line(s)" in err
    assert "Traceback" not in err


def test_replay_all_corrupt_fails_cleanly(tmp_path, capsys):
    trace = tmp_path / "trace.jsonl"
    trace.write_text("garbage\nmore garbage\n", encoding="utf-8")
    code = cli_main(["replay", str(trace)])
    out, err = capsys.readouterr()
    assert code == 2
    assert "no readable events" in err
    assert "Traceback" not in err


# --- Slow: a test that outruns the 120 second command budget ------------------


@pytest.mark.slow
def test_command_timeout_130_seconds(tmp_path):
    if os.environ.get("NIGHTWATCH_RUN_SLOW") != "1":
        pytest.skip("slow test: set NIGHTWATCH_RUN_SLOW=1 to run it")
    slow_test = '''import time


def test_slow():
    time.sleep(130)
    assert True
'''
    repo = _make_repo(tmp_path, test_text=slow_test)
    log_file = tmp_path / "ci-failure.log"
    log_file.write_text("FAILED tests/test_calc.py::test_slow - timed out\n", encoding="utf-8")
    started = time.monotonic()
    result = _run(repo, log_file, tmp_path / "runs")
    elapsed = time.monotonic() - started
    assert result["outcome"] == "needs_human"
    assert elapsed >= 120
    incident = Path(result["incident"]).read_text(encoding="utf-8")
    assert "timed out" in incident


# --- Slow: git must not escape a sandbox that has no .git --------------------
# Found by the G3 Trap Pack run: demo/trap has no .git, and its sandbox
# sits inside this repo, so `git checkout -b` walked up, found the
# enclosing repo, and created scratch branches there. The agent must
# skip git steps entirely when the sandbox has no .git of its own.


@pytest.mark.slow
def test_no_git_in_sandbox_runs_no_git_command(tmp_path):
    if os.environ.get("NIGHTWATCH_RUN_SLOW") != "1":
        pytest.skip("slow test: set NIGHTWATCH_RUN_SLOW=1 to run it")
    repo = tmp_path / "plain-repo"
    (repo / "tests").mkdir(parents=True)
    (repo / "greet.py").write_text(
        "def greet(name):\n    return f\"hello {name}\"\n", encoding="utf-8"
    )
    (repo / "tests" / "test_greet.py").write_text(
        "from greet import greet\n\n\ndef test_greet():\n    assert greet(\"sam\") == \"hello sam\"\n",
        encoding="utf-8",
    )
    (repo / "conftest.py").write_text(CONFTEST, encoding="utf-8")
    log_file = tmp_path / "ci-failure.log"
    log_file.write_text("1 passed in 0.05s\n", encoding="utf-8")
    result = _run(repo, log_file, tmp_path / "runs")
    assert result["outcome"] == "needs_human"
    events = [
        json.loads(line)
        for line in Path(result["trace"]).read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    assert any(event["event"] == "no_git_history" for event in events)
    branch_calls = [
        event for event in events
        if event.get("event") == "tool_call"
        and event.get("detail", {}).get("argv", [])[:3] == ["git", "checkout", "-b"]
    ]
    assert branch_calls == []
