"""Check out the portfolio repositories at pinned commits, each with its own virtualenv.

Nothing is installed into AgentScope's own environment, and the checked-out code is never
modified: adapters live in this repository (adapters/) and only call into the checkout.

    python scripts/setup_adapters.py            # all of them
    python scripts/setup_adapters.py triagent   # one
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import venv
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGISTRY = json.loads((ROOT / "adapters" / "registry.json").read_text(encoding="utf-8"))


def run(cmd: list[str], cwd: Path | None = None) -> None:
    print("+", " ".join(cmd), flush=True)
    subprocess.run(cmd, cwd=cwd, check=True)


def venv_python(name: str) -> Path:
    base = ROOT / ".adapter-venvs" / name
    return base / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def setup(name: str) -> None:
    spec = REGISTRY[name]
    repo_dir = ROOT / "external" / name
    if not repo_dir.exists():
        run(["git", "clone", "--quiet", spec["repo"], str(repo_dir)])
    run(["git", "fetch", "--quiet", "origin"], cwd=repo_dir)
    run(["git", "checkout", "--quiet", spec["commit"]], cwd=repo_dir)
    py = venv_python(name)
    if not py.exists():
        venv.EnvBuilder(with_pip=True).create(ROOT / ".adapter-venvs" / name)
    run([str(py), "-m", "pip", "install", "--quiet", "--upgrade", "pip"])
    run([str(py), "-m", "pip", "install", "--quiet", "-r", str(repo_dir / spec["requirements"]),
         *spec["extra_requirements"]])  # fmt: skip
    post = spec.get("post_install")
    if post:  # e.g. build the app's own index from its own sample data
        env = {**os.environ, **post.get("env", {})}
        print("+", " ".join(post["cmd"]), flush=True)
        subprocess.run([str(py), *post["cmd"]], cwd=repo_dir, env=env, check=True)
    print(f"{name}: ready at commit {spec['commit']}")


if __name__ == "__main__":
    wanted = sys.argv[1:] or list(REGISTRY)
    unknown = [w for w in wanted if w not in REGISTRY]
    if unknown:
        raise SystemExit(f"unknown adapter(s): {unknown}; choose from {list(REGISTRY)}")
    for n in wanted:
        setup(n)
