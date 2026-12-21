"""Provision and verify the two research models, with a reusable Drive cache."""
import json
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile

from prepare import ASSETS, BINARY_HASH, ORIGIN, ROOT, TAG, digest, extract, fetch, prepare


FORMATS = ("Q8_0", "Q4_K_M")
EXPECTED_MANIFEST = json.loads((ROOT / "original-model-manifest.json").read_text())
WEIGHTS = {fmt: EXPECTED_MANIFEST["models"][fmt]["sha256"] for fmt in FORMATS}


def atomic_copy(source, destination):
    with NamedTemporaryFile(dir=destination.parent, delete=False) as stream:
        pending = Path(stream.name)
        try:
            with source.open("rb") as payload:
                shutil.copyfileobj(payload, stream)
            stream.close()
            pending.replace(destination)
        finally:
            pending.unlink(missing_ok=True)


def verified(path, fmt):
    spec = EXPECTED_MANIFEST["models"][fmt]
    return path.is_file() and path.stat().st_size == spec["bytes"] and digest(path) == WEIGHTS[fmt]


def provision(cache):
    ASSETS.mkdir(exist_ok=True)
    paths = {fmt: ASSETS / EXPECTED_MANIFEST["models"][fmt]["file"] for fmt in FORMATS}
    for fmt, path in paths.items():
        cached = cache / path.name
        if not verified(path, fmt) and cached.is_file():
            print(f"Restoring {fmt} from Drive.", flush=True)
            atomic_copy(cached, path)

    if all(verified(path, fmt) for fmt, path in paths.items()):
        binary_name = f"llama-{TAG}-bin-ubuntu-x64.tar.gz"
        fetch(f"{ORIGIN}/releases/download/{TAG}/{binary_name}", ASSETS / binary_name, BINARY_HASH)
        extract(ASSETS / binary_name, ASSETS / "bins")
    else:
        prepare()
        for fmt, path in paths.items():
            if not verified(path, fmt):
                raise RuntimeError(f"Rebuilt {fmt} does not match the archived SHA-256.")

    try:
        cache.mkdir(exist_ok=True)
        for fmt, path in paths.items():
            cached = cache / path.name
            if not verified(cached, fmt):
                print(f"Saving {fmt} to Drive for future sessions.", flush=True)
                atomic_copy(path, cached)
    except OSError as exc:
        print(f"Optional model cache unavailable: {exc}. Continuing with local models.", flush=True)

    print("Both GGUF checksums match the original study.", flush=True)
    return next((ASSETS / "bins").rglob("llama-server")), paths
