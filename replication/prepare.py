"""Fetch pinned public inputs and build all three GGUFs from one parent."""
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tarfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / ".assets"
TAG = "b10901"
ORIGIN = "https://github.com/ggml-org/llama.cpp"
REVISION = "c1899de289a04d12100db370d81485cdf75e47ca"
MODEL = f"https://huggingface.co/Qwen/Qwen3-0.6B/resolve/{REVISION}"
WEIGHTS_HASH = "f47f71177f32bcd101b7573ec9171e6a57f4f4d31148d38e382306f42996874b"
BINARY_HASH = "39f81161548723a23ae03476e7ce4b4ca86d64f6a7b417e023346680c47cf699"
CONVERTER_HASH = "2cf2d648c6a8ee94f67a94d8c70479620ba481e01a1d930a9075bc7780ff4f9f"
FORMATS = ("BF16", "Q8_0", "Q4_K_M")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def fetch(url, path, checksum=None):
    if path.exists() and (checksum is None or digest(path) == checksum):
        return
    print(f"Downloading {path.name}", flush=True)
    temp = path.with_suffix(path.suffix + ".partial")
    with urlopen(url, timeout=60) as response, temp.open("wb") as stream:
        shutil.copyfileobj(response, stream)
    if checksum is not None and digest(temp) != checksum:
        raise RuntimeError(f"SHA-256 mismatch for {path.name}")
    temp.replace(path)


def extract(archive, dest):
    if dest.exists():
        return
    stage = dest.with_name(dest.name + ".extracting")
    if stage.exists():
        shutil.rmtree(stage)
    stage.mkdir()
    with tarfile.open(archive) as source:
        source.extractall(stage, filter="data")
    stage.replace(dest)


def run(args, **kwargs):
    subprocess.run(args, check=True, **kwargs)


def prepare():
    if sys.platform != "linux" or platform.machine() != "x86_64":
        raise RuntimeError("This pilot launcher targets 64-bit Linux on Intel or AMD.")
    ASSETS.mkdir(exist_ok=True)
    binary_name = f"llama-{TAG}-bin-ubuntu-x64.tar.gz"
    fetch(f"{ORIGIN}/releases/download/{TAG}/{binary_name}", ASSETS / binary_name, BINARY_HASH)
    fetch(f"{ORIGIN}/archive/refs/tags/{TAG}.tar.gz", ASSETS / "source.tar.gz", CONVERTER_HASH)
    extract(ASSETS / binary_name, ASSETS / "bins")
    extract(ASSETS / "source.tar.gz", ASSETS / "source")
    converter = next((ASSETS / "source").rglob("convert_hf_to_gguf.py"))
    server = next((ASSETS / "bins").rglob("llama-server"))
    quantizer = next((ASSETS / "bins").rglob("llama-quantize"))

    model_dir = ASSETS / "qwen"
    model_dir.mkdir(exist_ok=True)
    for name in ("LICENSE", "config.json", "generation_config.json", "merges.txt",
                 "tokenizer.json", "tokenizer_config.json", "vocab.json", "model.safetensors"):
        fetch(f"{MODEL}/{name}", model_dir / name, WEIGHTS_HASH if name == "model.safetensors" else None)
    files = {fmt: ASSETS / f"qwen3-0.6b-{fmt}.gguf" for fmt in FORMATS}
    previous = ASSETS / "manifest.json"
    if previous.exists():
        saved = json.loads(previous.read_text())
        if saved.get("source_revision") == REVISION and saved.get("llama_build") == TAG and all(
            path.exists() and digest(path) == saved["models"][fmt]["sha256"]
            for fmt, path in files.items()
        ):
            print("All three model checksums verified.", flush=True)
            return

    uv = shutil.which("uv")
    if not uv:
        bootstrap = ASSETS / "bootstrap"
        uv_path = bootstrap / "bin" / "uv"
        if not uv_path.exists():
            run([sys.executable, "-m", "venv", str(bootstrap)])
            run([str(bootstrap / "bin" / "python"), "-m", "pip", "install", "uv"])
        uv = str(uv_path)
    env_dir = ASSETS / "converter-env"
    python = env_dir / "bin" / "python"
    if not python.exists():
        run([uv, "venv", "--python", "3.12", str(env_dir)])
    pip = [uv, "pip", "install", "--python", str(python)]
    locked = json.loads((ROOT / "original-model-manifest.json").read_text())["converter_dependencies"]
    torch = next(requirement for requirement in locked if requirement.startswith("torch=="))
    run([*pip, "--index-url", "https://download.pytorch.org/whl/cpu", torch])
    run([*pip, *(requirement for requirement in locked if requirement != torch)])
    run([str(python), "-c", "import torch; assert torch.version.cuda is None"])
    intermediate = ASSETS / "working.gguf"
    run([str(python), str(converter), str(model_dir), "--outfile", str(intermediate), "--outtype", "bf16"])
    intermediate.replace(files["BF16"])
    for fmt in FORMATS[1:]:
        env = dict(os.environ, LD_LIBRARY_PATH=str(quantizer.parent) + ":" + os.getenv("LD_LIBRARY_PATH", ""))
        run([str(quantizer), str(files["BF16"]), str(intermediate), fmt], env=env)
        intermediate.replace(files[fmt])
    install_report = [uv, "pip", "freeze", "--python", str(python)]
    manifest = {
        "source_revision": REVISION, "source_weights_sha256": WEIGHTS_HASH,
        "llama_build": TAG, "binary_archive_sha256": BINARY_HASH,
        "converter_source_archive_sha256": digest(ASSETS / "source.tar.gz"),
        "converter_dependencies": subprocess.check_output(install_report, text=True).splitlines(),
        "server": str(server.relative_to(ASSETS)),
        "models": {
            fmt: {"file": path.name, "bytes": path.stat().st_size, "sha256": digest(path)}
            for fmt, path in files.items()
        },
    }
    temporary_manifest = ASSETS / "manifest.tmp"
    temporary_manifest.write_text(json.dumps(manifest, indent=2) + "\n")
    temporary_manifest.replace(previous)


if __name__ == "__main__":
    prepare()
