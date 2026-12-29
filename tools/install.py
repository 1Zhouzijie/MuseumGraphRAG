"""Create two repository-local, hash-locked Python environments on Apple Silicon."""
import argparse
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "core/.runtime"


def run(*cmd):
    subprocess.run([str(s) for s in cmd], check=True, cwd=ROOT)


def version(executable, expected):
    identity = subprocess.check_output(
        [str(executable), "-I", "-c",
         "import platform,sys; print(platform.system(), platform.machine(), *sys.version_info[:2])"],
        text=True,
    ).strip()
    if identity != "Darwin arm64 " + expected:
        raise SystemExit(f"Expected Apple Silicon Python {expected.replace(' ', '.')}, got {identity}.")


def install(interpreter, expected, folder, requirements, whl):
    version(interpreter, expected)
    env = CACHE / folder
    if env.is_symlink() or CACHE.is_symlink():
        raise SystemExit("Install inside this checkout, without external symlinks.")
    if not (env / "pyvenv.cfg").is_file():
        run(interpreter, "-I", "-m", "venv", env)
    python = env / "bin/python"
    version(python, expected)
    options = ["--no-index", "--find-links", whl] if whl else []
    run(python, "-I", "-m", "pip", "--disable-pip-version-check", "install",
        "--only-binary=:all:", "--require-hashes", "--no-compile", *options, "-r", requirements)
    run(python, "-I", "-m", "pip", "--disable-pip-version-check", "check")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--main-python", default=sys.executable)
    parser.add_argument("--vision-python", default="python3.12")
    parser.add_argument("--wheels", type=Path, help="Local wheelhouse with main/ and vision/ subfolders")
    args = parser.parse_args()
    os.umask(0o077)
    for exe in (args.main_python, args.vision_python):
        if not shutil.which(exe):
            parser.error(f"Cannot find {exe}. Pass --main-python and --vision-python explicitly.")
    wheels = args.wheels.resolve() if args.wheels else None
    install(args.main_python, "3 9", "python", "requirements.txt", wheels and wheels / "main")
    install(args.vision_python, "3 12", "frontier/venv", "requirements-vision.txt", wheels and wheels / "vision")
    print("Both Python environments are ready.")


if __name__ == "__main__":
    main()

