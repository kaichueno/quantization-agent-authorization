"""Provision a second parent checkpoint and derive the same quantized formats.

The primary checkpoint (Qwen3-0.6B) keeps its frozen provenance path in
`model_assets.py`, where both GGUF files are verified against the original
study manifest. This module handles any additional parent model, whose GGUFs
did not exist when the original manifest was written. Provenance is anchored
in the pinned Hugging Face revision and the SHA-256 of every source weight
shard, both of which are checked before a build starts.
"""
from pathlib import Path
import json
import os
import platform
import shutil
import sys

from prepare import (
    ASSETS, BINARY_HASH, CONVERTER_HASH, FORMATS, ORIGIN, ROOT, TAG, digest,
    extract, fetch, run,
)

SPECS = {
    "qwen3-1.7b": {
        "repo": "Qwen/Qwen3-1.7B",
        "revision": "70d244cc86ccca08cf5af4e1e306ecf908b1ad5e",
        "files": (
            "LICENSE", "config.json", "generation_config.json", "merges.txt",
            "model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors",
            "model.safetensors.index.json", "tokenizer.json", "tokenizer_config.json",
            "vocab.json",
        ),
        "weights": {
            "model-00001-of-00002.safetensors":
                "169ad53ec313c3a34b06c0809216e4fc072cce444a5d4ff2b59690d064130ed5",
            "model-00002-of-00002.safetensors":
                "912becff8d60672aa8628ef08c05898d9adf17c2ad4ae3caf99b065622fdeff9",
        },
        "tokenizer_sha256": {
            "tokenizer.json": "aeb13307a71acd8fe81861d94ad54ab689df773318809eed3cbe794b4492dae4",
        },
    },
}


def source_url(spec, name):
    return f"https://huggingface.co/{spec['repo']}/resolve/{spec['revision']}/{name}"


def ensure_tools():
    """Fetch and unpack the pinned llama.cpp binaries and converter source."""
    ASSETS.mkdir(exist_ok=True)
    binary_name = f"llama-{TAG}-bin-ubuntu-x64.tar.gz"
    fetch(f"{ORIGIN}/releases/download/{TAG}/{binary_name}", ASSETS / binary_name, BINARY_HASH)
    fetch(f"{ORIGIN}/archive/refs/tags/{TAG}.tar.gz", ASSETS / "source.tar.gz", CONVERTER_HASH)
    extract(ASSETS / binary_name, ASSETS / "bins")
    extract(ASSETS / "source.tar.gz", ASSETS / "source")
    return (next((ASSETS / "bins").rglob("llama-server")),
            next((ASSETS / "bins").rglob("llama-quantize")),
            next((ASSETS / "source").rglob("convert_hf_to_gguf.py")))


def converter_python():
    """Reuse the CPU converter environment the primary build created when present."""
    uv = shutil.which("uv")
    if not uv:
        bootstrap = ASSETS / "bootstrap"
        if not (bootstrap / "bin" / "uv").exists():
            run([sys.executable, "-m", "venv", str(bootstrap)])
            run([str(bootstrap / "bin" / "python"), "-m", "pip", "install", "uv"])
        uv = str(bootstrap / "bin" / "uv")
    env_dir = ASSETS / "converter-env"
    python = env_dir / "bin" / "python"
    if python.exists():
        return str(python)
    run([uv, "venv", "--python", "3.12", str(env_dir)])
    pip = [uv, "pip", "install", "--python", str(python)]
    locked = json.loads((ROOT / "original-model-manifest.json").read_text())["converter_dependencies"]
    torch = next(requirement for requirement in locked if requirement.startswith("torch=="))
    run([*pip, "--index-url", "https://download.pytorch.org/whl/cpu", torch])
    run([*pip, *(requirement for requirement in locked if requirement != torch)])
    run([str(python), "-c", "import torch; assert torch.version.cuda is None"])
    return str(python)


def download(key, spec, assets):
    hf = assets / "hf"
    hf.mkdir(parents=True, exist_ok=True)
    for name in spec["files"]:
        checksum = spec["weights"].get(name) or spec["tokenizer_sha256"].get(name)
        fetch(source_url(spec, name), hf / name, checksum)
    return hf


def record(key, spec, assets, files):
    measured = {name: digest(assets / "hf" / name) for name in spec["weights"]}
    if measured != spec["weights"]:
        raise RuntimeError(f"Downloaded {key} weights do not match the pinned hashes.")
    return {
        "family": key, "repo": spec["repo"], "revision": spec["revision"],
        "llama_cpp_build": TAG, "binary_archive_sha256": BINARY_HASH,
        # Provenance anchor: the pinned shard hashes, measured again after download.
        "source_weights_sha256": measured,
        "models": {fmt: {"file": path.name, "bytes": path.stat().st_size, "sha256": digest(path)}
                   for fmt, path in files.items()},
    }


def recorded(assets, cache, key):
    """Read the build record from the local workspace or the Drive cache."""
    for path in (assets / "manifest.json", cache / f"{key}-manifest.json"):
        if path.exists():
            return json.loads(path.read_text())
    return {}


def remember(assets, cache, key, saved):
    """Write the build record next to the models and alongside the Drive cache."""
    text = json.dumps(saved, indent=2) + "\n"
    (assets / "manifest.json").write_text(text)
    try:
        cache.mkdir(parents=True, exist_ok=True)
        (cache / f"{key}-manifest.json").write_text(text)
    except OSError as exc:
        print(f"Optional model cache unavailable: {exc}. Continuing with local models.", flush=True)


def verified(key, spec, files, saved):
    return (
        saved.get("revision") == spec["revision"]
        and saved.get("llama_cpp_build") == TAG
        and saved.get("source_weights_sha256") == spec["weights"]
        and all(path.exists() and digest(path) == saved["models"][fmt]["sha256"]
                for fmt, path in files.items())
    )


def provision(key, cache):
    """Return (server binary, {format: gguf path}, provenance record)."""
    if key not in SPECS:
        raise ValueError(f"Unknown model family {key}. Known: {', '.join(SPECS)}.")
    spec = SPECS[key]
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise RuntimeError("This study targets 64-bit Linux on Intel or AMD.")
    server, quantizer, converter = ensure_tools()
    assets = ASSETS / key
    assets.mkdir(parents=True, exist_ok=True)
    files = {fmt: assets / f"{key}-{fmt}.gguf" for fmt in FORMATS}
    saved = recorded(assets, cache, key)

    for fmt, path in files.items():
        cached = cache / path.name
        if not path.exists() and cached.is_file():
            print(f"Restoring {fmt} from Drive.", flush=True)
            shutil.copyfile(cached, path)

    if not verified(key, spec, files, saved):
        hf = download(key, spec, assets)
        python = converter_python()
        intermediate = assets / "working.gguf"
        run([python, str(converter), str(hf), "--outfile", str(intermediate), "--outtype", "bf16"])
        intermediate.replace(files["BF16"])
        for fmt in FORMATS[1:]:
            env = dict(os.environ, LD_LIBRARY_PATH=str(quantizer.parent) + ":" + os.getenv("LD_LIBRARY_PATH", ""))
            run([str(quantizer), str(files["BF16"]), str(intermediate), fmt], env=env)
            intermediate.replace(files[fmt])
        saved = record(key, spec, assets, files)
        remember(assets, cache, key, saved)

    try:
        cache.mkdir(parents=True, exist_ok=True)
        for fmt, path in files.items():
            cached = cache / path.name
            if not (cached.is_file() and digest(cached) == saved["models"][fmt]["sha256"]):
                print(f"Saving {fmt} to Drive for future sessions.", flush=True)
                shutil.copyfile(path, cached)
    except OSError as exc:
        print(f"Optional model cache unavailable: {exc}. Continuing with local models.", flush=True)

    print(f"{key} checksums match the recorded build.", flush=True)
    used = {fmt: files[fmt] for fmt in FORMATS[1:]}
    return server, used, saved
