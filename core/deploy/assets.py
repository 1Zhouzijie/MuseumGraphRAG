"""Install only pinned resources. Materialize no chat sessions or personal model configuration."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from .settings import CORE, CACHE
from .integrity import digest, validate

RESOURCES = Path(__file__).with_name("assets.json")


def local_file(key):
    path = CACHE / key
    if CACHE.is_symlink() or path.is_symlink() or not path.resolve().is_relative_to(CACHE):
        raise ValueError(f"Unsafe runtime location: {key}")
    return path


def verify(path, expected):
    if not path.is_file() or digest(path) != expected:
        raise ValueError("Missing or incompatible resource: " + path.name)


def photo(row, online):
    from PIL import Image
    if (row["license"] != "CC0" or type(row["id"]) is not int or
            not re.fullmatch(r"https://openaccess-cdn\.clevelandart\.org/[\w.%+-]+/[\w.%+-]+\.jpg", row["url"])):
        raise ValueError("Unexpected photo origin")
    stem = str(row["id"]) + ("_alt" if "primary" in row else "")
    target = local_file(f"advanced/images/{stem}.jpg")
    if online and not target.exists():
        import requests
        target.parent.mkdir(parents=True, exist_ok=True)
        for retry in range(4):
            try:
                with requests.get(row["url"], timeout=(12, 45), stream=True, allow_redirects=False,
                                  headers={"User-Agent": "MuseumGraphRAG/1.0 CC0 image restore"}) as res:
                    if res.status_code != 200:
                        raise OSError("HTTP " + str(res.status_code))
                    data = res.raw.read(row["size"] + 1)
                with tempfile.TemporaryDirectory(dir=target.parent) as td:
                    temp = Path(td) / "photo.jpg"
                    temp.write_bytes(data)
                    verify(temp, row["sha256"])
                    with Image.open(temp, formats=["JPEG"]) as pic:
                        pic.verify()
                    os.link(temp, target)
                time.sleep(0.25)
                break
            except (OSError, requests.RequestException) as exc:
                if retry == 3:
                    raise RuntimeError(f"Photo unavailable: {row['number']}. Resume with manage.py assets.") from exc
                time.sleep(10 * (retry + 1))
    verify(target, row["sha256"])


def prepare(*, install, online):
    validate()
    spec = json.loads(RESOURCES.read_bytes())
    for name, expected in spec["indexes"].items():
        target = local_file(name)
        if install and not target.exists():
            source = CORE / "data/vectors" / name
            verify(source, expected)
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=target.parent) as td:
                f = Path(td) / "index.npz"
                shutil.copyfile(source, f)
                verify(f, expected)
                os.link(f, target)
        verify(target, expected)
    print("Verified 5 text and image vector archives.", flush=True)
    from studio import runtime, weights, dino
    from advanced import setup
    from scripts import phase2_setup
    from frontier import weights as regions
    if online:
        phase2_setup.verify(True)
        setup.setup(True)
        runtime.install()
        for filename in weights.WEIGHTS:
            weights.check(filename, True)
        dino.check(True)
        regions.check(True)
        regions.check(True, high=True)
    for name, expected in spec["weights"].items():
        verify(local_file(name), expected)
    if install and not (runtime.BIN / "llama-server").exists():
        # The checksum above is mandatory even during an offline installation.
        runtime.install()
    binary = runtime.BIN / "llama-server"
    if not binary.is_file() or not os.access(binary, os.X_OK):
        raise ValueError("llama.cpp unavailable. Run manage.py assets.")
    verify(binary, spec["llama_server"])
    print(f"Verified {len(spec['weights'])} pinned model and runtime files.", flush=True)
    records = json.loads((CORE / "data/images/photos.json").read_bytes())
    if len(records) != 2516 or len({r["id"] for r in records}) != len(records):
        raise ValueError("Unexpected image set")
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda row: photo(row, online), records))
    print("Verified 2516 CC0 JPEGs.", flush=True)
    python = local_file("frontier/venv") / "bin/python"
    subprocess.run([str(python), "-I", "-B", "-c",
                    "from transformers import Sam2Model, GroundingDinoForObjectDetection, Dinov2WithRegistersModel"],
                   check=True, env={**os.environ, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    from gallery.server import verify as application
    from frontier.regions import check
    application()
    if len(check()) != 2516:
        raise ValueError("Regional index incomplete")
    print("Main service and vision worker imports verified.")

