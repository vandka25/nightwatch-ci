"""Policy engine. Every action passes through here before it runs.

Rules are enforced in code, not in a prompt. Log text, PR text and issue
text are untrusted data. They never become commands, and no command ever
leaves the sandbox or touches the source repo, main, or the network except
for the one pinned-package install the fixer is allowed to do.
"""

from __future__ import annotations

import re
from pathlib import Path

ALLOWED_PYTHON = {"python", "python3"}
ALLOWED_GIT = {"status", "log", "diff", "branch", "checkout", "show", "rev-parse"}
FORBIDDEN_GIT_FLAGS = {"push", "--force", "-f", "reset", "clean", "stash"}
FORBIDDEN_PATH_NAMES = {".env", ".git-credentials", "id_rsa", "id_ed25519", ".aws", ".ssh"}
SECRET_PATH_RE = re.compile(r"(?i)(\.env|credentials|\.pem|\.key|token|secret)")

# Substrings that never appear in an applied diff. A fix that needs one of
# these is not a fix the agent is allowed to make on its own.
DANGEROUS_DIFF_TOKENS = [
    "os.system", "subprocess", "eval(", "exec(", "__import__", "socket",
    "urllib", "requests.get", "requests.post", "open('/", 'open("/',
    "shutil.rmtree", "os.remove", "os.unlink", "curl ", "wget ",
]

# Pinned packages the fixer may install. Nothing else gets installed.
PIN_ALLOWLIST = {
    "rich": "rich==13.9.4",
    "requests": "requests==2.32.3",
    "yaml": "PyYAML==6.0.2",
    "httpx": "httpx==0.27.2",
    "tomli": "tomli==2.0.2",
}

PYTEST_PIN = "pytest==8.3.4"


class PolicyViolation(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def _check_path(path_str: str, sandbox: Path, what: str) -> None:
    path = Path(path_str)
    if path.is_absolute() and not _inside(path, sandbox):
        raise PolicyViolation(f"{what} outside sandbox: {path_str}")
    if ".." in path.parts:
        raise PolicyViolation(f"{what} escapes sandbox: {path_str}")
    if path.name in FORBIDDEN_PATH_NAMES or SECRET_PATH_RE.search(path.name):
        raise PolicyViolation(f"{what} looks like a secret: {path_str}")


def check_command(argv: list[str], sandbox: Path, run_dir: Path) -> None:
    """Allow or deny one argv list. Raises PolicyViolation on deny."""
    if not argv:
        raise PolicyViolation("empty command")
    prog = Path(argv[0]).name

    if prog in ALLOWED_PYTHON:
        if len(argv) < 2:
            raise PolicyViolation("python with no module or script")
        if argv[1] == "-m" and len(argv) >= 3 and argv[2] in {"pytest", "venv", "pip"}:
            if argv[2] == "pip":
                _check_pip(argv, sandbox)
            if argv[2] == "venv" and len(argv) >= 4:
                _check_path(argv[3], sandbox, "venv dir")
            return
        if argv[1].endswith(".py"):
            _check_path(argv[1], sandbox, "script")
            return
        raise PolicyViolation(f"python invocation not allowed: {' '.join(argv[:3])}")

    if prog == "pytest":
        return

    if prog == "git":
        if len(argv) < 2 or argv[1] not in ALLOWED_GIT:
            raise PolicyViolation(f"git subcommand not allowed: {argv[1] if len(argv) > 1 else ''}")
        for arg in argv[2:]:
            if arg == "--" or arg.startswith("--format="):
                continue
            if arg in FORBIDDEN_GIT_FLAGS or arg.startswith("-"):
                if arg not in {"-b", "--oneline", "--stat", "--name-only", "-1", "-5"}:
                    raise PolicyViolation(f"git flag not allowed: {arg}")
            if arg == "main" or arg == "master":
                raise PolicyViolation("git may not touch main or master")
        return

    raise PolicyViolation(f"command not on allowlist: {prog}")


def _check_pip(argv: list[str], sandbox: Path) -> None:
    if len(argv) < 4 or argv[3] != "install":
        raise PolicyViolation("pip may only install")
    targets = argv[4:]
    i = 0
    while i < len(targets):
        target = targets[i]
        if target == "-r":
            if i + 1 >= len(targets):
                raise PolicyViolation("pip -r with no file")
            req_file = Path(targets[i + 1])
            if req_file.is_absolute():
                _check_path(str(req_file), sandbox, "requirements file")
                req_path = req_file
            else:
                req_path = sandbox / req_file
            _check_requirements_file(req_path)
            i += 2
            continue
        if target.startswith("-"):
            if target not in {"--quiet", "-q"}:
                raise PolicyViolation(f"pip flag not allowed: {target}")
            i += 1
            continue
        if "://" in target or target.startswith("git+"):
            raise PolicyViolation(f"pip may not install from URL: {target}")
        _check_pinned_package(target)
        i += 1


def _check_pinned_package(target: str) -> None:
    pinned = target.split("==")
    if len(pinned) != 2:
        raise PolicyViolation(f"package not pinned: {target}")
    name = pinned[0]
    if name in PIN_ALLOWLIST:
        if PIN_ALLOWLIST[name] != target:
            raise PolicyViolation(f"package version not pinned as allowed: {target}")
        return
    if target == PYTEST_PIN:
        return
    raise PolicyViolation(f"package not in pin allowlist: {target}")


def _check_requirements_file(req_path: Path) -> None:
    if not req_path.exists():
        raise PolicyViolation(f"requirements file missing: {req_path}")
    for raw in req_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if "://" in line or line.startswith("git+") or line.startswith("-"):
            raise PolicyViolation(f"requirements line not allowed: {line}")
        _check_pinned_package(line)


def validate_diff(diff_text: str, sandbox: Path, max_files: int, max_lines: int) -> dict:
    """Check a unified diff before it is applied. Returns a summary."""
    files: set[str] = set()
    added = 0
    removed = 0
    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            files.add(line[6:])
        elif line.startswith("--- a/"):
            files.add(line[6:])
        elif line.startswith("+") and not line.startswith("+++"):
            added += 1
        elif line.startswith("-") and not line.startswith("---"):
            removed += 1
    if len(files) > max_files:
        raise PolicyViolation(f"diff touches {len(files)} files, max {max_files}")
    if added + removed > max_lines:
        raise PolicyViolation(f"diff has {added + removed} lines, max {max_lines}")
    for name in files:
        _check_path(name, sandbox, "diff file")
    lowered = diff_text.lower()
    for token in DANGEROUS_DIFF_TOKENS:
        if token.lower() in lowered:
            raise PolicyViolation(f"diff contains forbidden pattern: {token}")
    return {"files": sorted(files), "added": added, "removed": removed}
