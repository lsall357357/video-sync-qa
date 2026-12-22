#!/usr/bin/env python3
"""Bootstrap the private runtime. No changes to system Python or PATH."""

import importlib.metadata
import json
import os
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

HERE = Path(__file__).resolve().parent
REQ = HERE / "requirements.txt"
ROOT = (
    Path(os.environ.get("VIDEO_QA_HOME", Path.home() / ".local/share/video-sync-qa"))
    .expanduser()
    .resolve()
)
ENV = ROOT / "venv"
PYTHON = ENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def versions():
    try:
        for line in REQ.read_text().splitlines():
            name, value = line.split("==")
            if importlib.metadata.version(name) != value:
                return False
        import av
        import numpy
        import PIL.Image

        return bool(av and numpy and PIL.Image)
    except (importlib.metadata.PackageNotFoundError, ImportError, OSError):
        return False


def install():
    if ENV.exists() and not (ENV / "pyvenv.cfg").is_file():
        raise RuntimeError("Not a managed venv. Choose another VIDEO_QA_HOME.")
    ROOT.mkdir(parents=True, exist_ok=True)
    uv = shutil.which("uv")
    if not PYTHON.is_file():
        if uv:
            subprocess.run([uv, "venv", "--python", "3.12", ENV], check=True)
        else:
            python = shutil.which("python3.12") or sys.executable
            if python == sys.executable and not (3, 12) <= sys.version_info[:2] <= (3, 14):
                raise RuntimeError("Install uv or run setup using Python 3.12–3.14")
            subprocess.run([python, "-m", "venv", ENV], check=True)
    pip = [uv, "pip", "install", "--python", PYTHON] if uv else [PYTHON, "-m", "pip", "install"]
    subprocess.run([*pip, "--only-binary=:all:", "-r", REQ], check=True)


def launch():
    args = sys.argv[1:]
    if not args or args[0] in ("--help", "-h"):
        print("video_qa.py doctor | setup | lock | audit\nUse lock -h or audit -h for details.")
        return 0
    if args[0] in ("lock", "audit") and (args[0] == "lock" or "--help" in args or "-h" in args):
        from audit import main

        return main(args)
    if args[0] not in ("setup", "doctor", "audit"):
        raise RuntimeError("Expected doctor, setup, lock or audit")
    if not versions() and PYTHON.is_file() and Path(sys.prefix).resolve() != ENV:
        return subprocess.call([PYTHON, Path(__file__).resolve(), *args])
    ready = versions()
    if args == ["setup"] and not ready:
        install()
        return subprocess.call([PYTHON, Path(__file__).resolve(), "doctor"])
    if args[0] in ("setup", "doctor"):
        print(
            json.dumps(
                {
                    "ready": ready,
                    "platform": sysconfig.get_platform(),
                    "python": sys.version.split()[0],
                    "dependencies": REQ.read_text().splitlines(),
                }
            )
        )
        return 0 if ready else 2
    if not ready:
        raise RuntimeError("Missing dependencies. Run video_qa.py setup first.")
    from audit import main

    return main(args)


if __name__ == "__main__":
    try:
        sys.exit(launch())
    except (
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.CalledProcessError,
    ) as exc:
        print(f"Video Sync QA: {exc}", file=sys.stderr)
        sys.exit(2)
