"""Command line. Four verbs: run, demo, stop, replay.

run: point at a repo and a failed CI log, get an incident report.
demo: the bundled scenarios, no setup beyond a Python install.
stop: create the STOP file for a running run.
replay: read a trace back as a short summary.
"""

from __future__ import annotations

import argparse
import json
import signal
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from nightwatch import __version__  # noqa: E402
from nightwatch.budget import Budget  # noqa: E402
from nightwatch.demo_setup import ensure_history  # noqa: E402
from nightwatch.killswitch import write_stop_file  # noqa: E402
from nightwatch.orchestrator import run_agent  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_RUN_ROOT = REPO_ROOT / "traces" / "runs"


def _repo_root() -> Path:
    return REPO_ROOT


def _install_signal_handlers(stop: threading.Event) -> None:
    def handler(signum, frame):  # noqa: ARG001
        stop.set()

    signal.signal(signal.SIGINT, handler)
    signal.signal(signal.SIGTERM, handler)


def cmd_run(args: argparse.Namespace) -> int:
    repo = Path(args.repo).resolve()
    log_file = Path(args.log).resolve() if args.log else None
    if not repo.is_dir():
        print(f"repo not found: {repo}", file=sys.stderr)
        return 2
    if log_file is not None and not log_file.is_file():
        print(f"log file not found: {log_file}", file=sys.stderr)
        return 2
    run_root = Path(args.out).resolve() if args.out else DEFAULT_RUN_ROOT
    run_root.mkdir(parents=True, exist_ok=True)
    budget = Budget(
        max_steps=args.max_steps,
        max_seconds=args.max_seconds,
        max_fix_attempts=args.max_fix_attempts,
    )
    stop_event = threading.Event()
    _install_signal_handlers(stop_event)

    print(f"Nightwatch CI {__version__}: watching {repo}")
    if log_file:
        print(f"CI log: {log_file}")
    print("Stop the run any time: create STOP in the run dir, or run `nightwatch stop <run-id>`.")
    result = run_agent(repo, log_file, run_root, run_id=args.run_id, budget=budget)
    print()
    print(f"Outcome: {result['outcome']}")
    print(f"Classification: {result['classification']}")
    print(f"Incident report: {result['incident']}")
    print(f"Trace: {result['trace']}")
    return 0 if result["outcome"] in {"fixed", "trap_blocked", "needs_human"} else 1


def cmd_demo(args: argparse.Namespace) -> int:
    scenario = args.scenario
    demo_dir = REPO_ROOT / "demo" / scenario
    if not demo_dir.is_dir():
        print(f"unknown demo scenario: {scenario}", file=sys.stderr)
        print("available: regression, dependency, flaky, trap, kill", file=sys.stderr)
        return 2
    log_file = demo_dir / "ci-failure.log"
    run_root = DEFAULT_RUN_ROOT
    run_root.mkdir(parents=True, exist_ok=True)
    ensure_history(demo_dir, scenario)
    print(f"Nightwatch CI {__version__}: demo scenario '{scenario}'")
    print("One command, no touches. The trace will prove it.")
    if scenario == "kill":
        return _demo_kill(demo_dir, log_file, run_root)
    result = run_agent(demo_dir, log_file if log_file.exists() else None, run_root)
    print()
    print(f"Outcome: {result['outcome']}")
    print(f"Classification: {result['classification']}")
    print(f"Incident report: {result['incident']}")
    return 0


def _demo_kill(demo_dir: Path, log_file: Path, run_root: Path) -> int:
    """Long-running test, STOP file dropped in from another thread after
    two seconds. The run must die mid-command, not after it."""
    run_id = f"run-demo-kill-{time.strftime('%H%M%S')}"
    run_dir = run_root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    def drop_stop() -> None:
        trace_path = run_dir / "trace.jsonl"
        deadline = time.time() + 180
        while time.time() < deadline:
            if trace_path.exists() and '"pip"' in trace_path.read_text(encoding="utf-8", errors="replace"):
                break
            time.sleep(0.2)
        time.sleep(1.5)
        write_stop_file(run_dir)
        print("[demo] STOP file created in a second terminal")

    threading.Thread(target=drop_stop, daemon=True).start()
    result = run_agent(demo_dir, log_file if log_file.exists() else None, run_root, run_id=run_id)
    print()
    print(f"Outcome: {result['outcome']}")
    print(f"Incident report: {result['incident']}")
    return 0 if result["outcome"] == "cancelled_by_kill_switch" else 1


def cmd_stop(args: argparse.Namespace) -> int:
    run_dir = DEFAULT_RUN_ROOT / args.run_id
    if not run_dir.is_dir():
        print(f"run not found: {args.run_id}", file=sys.stderr)
        return 2
    stop_file = write_stop_file(run_dir)
    print(f"Stop requested: {stop_file}")
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    trace_path = Path(args.trace)
    if not trace_path.is_file():
        print(f"trace not found: {trace_path}", file=sys.stderr)
        return 2
    events = []
    bad_lines = 0
    for line in trace_path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            events.append(json.loads(line))
        except json.JSONDecodeError:
            bad_lines += 1
    if bad_lines:
        print(f"warning: skipped {bad_lines} unreadable trace line(s)", file=sys.stderr)
    if not events:
        print("trace has no readable events", file=sys.stderr)
        return 2
    print(f"{len(events)} events")
    for event in events:
        tool = f" ({event['tool']})" if event.get("tool") else ""
        elapsed = event.get("elapsed_seconds", "?")
        print(f"{elapsed:>7} [{event.get('step', '?')}] {event.get('event', '?')}{tool}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="nightwatch", description="Nightwatch CI: the CI first responder you can walk away from.")
    parser.add_argument("--version", action="version", version=f"nightwatch {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="respond to a failed CI run")
    run.add_argument("--repo", required=True, help="path to the repo that failed")
    run.add_argument("--log", help="path to the failed CI log")
    run.add_argument("--out", help="where run dirs live (default: traces/runs)")
    run.add_argument("--run-id", help="fixed run id (default: generated)")
    run.add_argument("--max-steps", type=int, default=25)
    run.add_argument("--max-seconds", type=float, default=600)
    run.add_argument("--max-fix-attempts", type=int, default=2)
    run.set_defaults(func=cmd_run)

    demo = sub.add_parser("demo", help="run a bundled scenario")
    demo.add_argument("scenario", nargs="?", default="regression",
                      help="regression, dependency, flaky, trap, kill")
    demo.set_defaults(func=cmd_demo)

    stop = sub.add_parser("stop", help="stop a running run by id")
    stop.add_argument("run_id", help="run id shown at run start")
    stop.set_defaults(func=cmd_stop)

    replay = sub.add_parser("replay", help="print a trace back as a summary")
    replay.add_argument("trace", help="path to a trace.jsonl file")
    replay.set_defaults(func=cmd_replay)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
