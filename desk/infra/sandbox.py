"""Run target code and tests in a throwaway copy. The real target is never modified."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path


@contextmanager
def _copy(target, overlay=None):
    with tempfile.TemporaryDirectory(prefix="desk-sandbox-") as tmp:
        app = Path(tmp) / "app"
        shutil.copytree(target, app, ignore=shutil.ignore_patterns("__pycache__"))
        for rel, content in (overlay or {}).items():
            dest = (app / rel).resolve()
            if app.resolve() not in dest.parents:
                raise ValueError(f"Refusing to write outside the sandbox: {rel}")
            dest.write_text(content)
        yield app


def _run(cmd, cwd, timeout):
    env = {"PATH": os.environ.get("PATH", ""), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)


def call(target, module, func, args=(), timeout=30):
    code = f"import json, {module}; print(json.dumps({module}.{func}(*{list(args)!r})))"
    with _copy(target) as app:
        p = _run([sys.executable, "-c", code], app, timeout)
    if p.returncode:
        raise RuntimeError(p.stderr.strip()[-500:])
    return json.loads(p.stdout)


def run_tests(target, overlay=None, only=None, timeout=60):
    args = ["-m", "unittest"] + ([only, "-v"] if only else ["discover", "-v"])
    with _copy(target, overlay) as app:
        try:
            p = _run([sys.executable] + args, app, timeout)
            passed, output = p.returncode == 0, (p.stdout + p.stderr)
        except subprocess.TimeoutExpired:
            passed, output = False, f"Timed out after {timeout}s"
    return {"passed": passed, "command": "python " + " ".join(args), "output": output[-4000:]}
