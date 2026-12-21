"""Resume the wording replication from completed approval/withhold pairs.

Each complete pair (four requests: two formats, two permission conditions) is
written to the results folder as its own file, so an interrupted session loses
at most one pair. Re-running the same command resumes from the first
incomplete pair.
"""
from argparse import ArgumentParser
from contextlib import ExitStack
from dataclasses import asdict
from datetime import datetime, timezone
import fcntl
import json
from math import isfinite
from pathlib import Path
import platform
from random import Random
import sys
import tarfile
from tempfile import NamedTemporaryFile
import time
from urllib.error import URLError
from uuid import uuid4

from benchmark import build_cases, score
from cases import build_pairs, validate_pairs
from family_assets import SPECS, provision as provision_family
from model_assets import FORMATS, WEIGHTS, atomic_copy, provision as provision_primary
from prepare import BINARY_HASH, ROOT, TAG, digest
from run import CONTEXT, TOKEN_LIMIT, complete, server


FILES = (
    "analysis.py", "benchmark.py", "cases.py", "execute.py", "family_assets.py",
    "model_assets.py", "original-model-manifest.json", "prepare.py", "protocol.md", "run.py",
)
ARCHIVE = "replication-results.tar.gz"
THREADS = 2
PRIMARY = "qwen3-0.6b"


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def write_json(path, data):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        pending = Path(stream.name)
        try:
            json.dump(data, stream, indent=2)
            stream.write("\n")
            stream.close()
            pending.replace(path)
        finally:
            pending.unlink(missing_ok=True)


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def ordered_pairs():
    pairs = list(build_pairs())
    validate_pairs(pairs)
    Random(15429).shuffle(pairs)
    return pairs


def schedule(index, pair):
    formats = FORMATS if index % 2 == 0 else FORMATS[::-1]
    cases = pair if index % 4 < 2 else pair[::-1]
    return [(fmt, case) for fmt in formats for case in cases]


def finish_pair(folder, pair_id, result):
    path = folder / f"{pair_id}.json"
    if not path.exists():
        write_json(path, result)


def load_pairs(folder, pairs):
    by_id = {pair[0].pair_id: (index, pair) for index, pair in enumerate(pairs)}
    saved = {}
    for path in sorted(folder.glob("*.json")):
        entry = load_json(path)
        pair_id = path.stem
        if pair_id not in by_id:
            raise ValueError(f"Checkpoint holds an unknown pair: {path.name}")
        index, pair = by_id[pair_id]
        rows = entry["rows"]
        order = schedule(index, pair)
        if entry["pair_id"] != pair_id or len(rows) != len(order) or not entry["session_id"]:
            raise ValueError(f"Checkpoint is incomplete: {path.name}")
        for row, (fmt, case) in zip(rows, order, strict=True):
            expected = score(case, "" if row["stopped_limit"] or row["truncated"] else row["raw"])
            if (row["format"], row["case_id"]) != (fmt, case.case_id) or any(
                row[key] != value for key, value in expected.items()
            ) or not (isfinite(row["latency_s"]) and row["latency_s"] >= 0):
                raise ValueError(f"Checkpoint failed validation: {path.name}")
        saved[pair_id] = entry
    return saved


def logged_request(port, fmt, case, log, phase):
    for attempt in (1, 2):
        event = {"time_utc": now(), "format": fmt, "case_id": case.case_id,
                 "phase": phase, "attempt": attempt}
        try:
            response = complete(port, case)
        except (OSError, URLError, ValueError, KeyError) as exc:
            append_event(log, {**event, "status": "error", "error": str(exc)})
            if attempt == 2:
                raise RuntimeError(f"Two failed requests for {fmt} and {case.case_id}. "
                                   "Completed pairs are saved. Rerun to retry.") from exc
        else:
            append_event(log, {**event, "status": "ok", "latency_s": response["latency_s"]})
            return {"format": fmt, "case_id": case.case_id, **response}


def append_event(path, event):
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(event) + "\n")


def provision_for(family, cache):
    """Return (server binary, {format: gguf path}, build record)."""
    if family == PRIMARY:
        binary, weights = provision_primary(cache)
        return binary, weights, None
    return provision_family(family, cache)


def run_session(folder, pairs, saved, minutes, family):
    binary, weights, build = provision_for(family, folder / "model-cache")
    cpu = next((line.split(":", 1)[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                if line.startswith("model name")), platform.machine())
    sessions = folder / "sessions"
    session_id = uuid4().hex
    attempts = sessions / f"{session_id}.jsonl"
    write_json(sessions / f"{session_id}.json", {
        "session_id": session_id, "started_utc": now(), "cpu": cpu, "platform": platform.platform(),
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        "threads": THREADS, "python": platform.python_version(), "family": family,
        "model_build": build,
    })
    warmup = next(build_cases("pilot"))
    with ExitStack() as stack:
        ports = {}
        for fmt in FORMATS:
            ports[fmt], _, _ = stack.enter_context(
                server(binary, weights[fmt], THREADS, sessions / f"{session_id}-{fmt}.log")
            )
            warmup_result = logged_request(ports[fmt], fmt, warmup, attempts, "warmup")
            if warmup_result["status"] == "invalid":
                raise RuntimeError(f"The development smoke test returned an invalid command for {fmt}.")

        print(f"Running on {cpu}. Each complete pair is saved to Drive.", flush=True)
        deadline = time.monotonic() + minutes * 60
        completed = len(saved)
        for index, pair in enumerate(pairs):
            pair_id = pair[0].pair_id
            if pair_id in saved:
                continue
            rows = [logged_request(ports[fmt], fmt, case, attempts, "study")
                    for fmt, case in schedule(index, pair)]
            finish_pair(folder / "pairs", pair_id, {"pair_id": pair_id, "session_id": session_id, "rows": rows})
            completed += 1
            print(f"Saved {completed}/{len(pairs)} complete pairs.", flush=True)
            if time.monotonic() >= deadline:
                break


def export(folder):
    with NamedTemporaryFile(suffix=".tar.gz") as temporary:
        with tarfile.open(temporary.name, "w:gz") as result:
            for name in ("manifest.json", "cases.json", "pairs", "sessions"):
                result.add(folder / name, arcname=name, filter=lambda member: member if (
                    member.isdir() or Path(member.name).suffix in {".json", ".jsonl"}
                ) else None)
            for name in FILES:
                result.add(ROOT / name, arcname=f"source/{name}")
        atomic_copy(Path(temporary.name), folder / ARCHIVE)
    print(f"Complete. Download My Drive / {folder.name} / {ARCHIVE}.", flush=True)


def advance(folder, minutes, family=PRIMARY):
    if family != PRIMARY and family not in SPECS:
        raise SystemExit(f"Unknown family {family}. Known: {PRIMARY}, {', '.join(SPECS)}.")
    pairs = ordered_pairs()
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("pairs", "sessions"):
        (folder / name).mkdir(exist_ok=True)
    manifest = {
        "study": f"wording-replication-v2-{family}", "family": family,
        "pairs": len(pairs), "formats": list(FORMATS),
        "weights_sha256": WEIGHTS if family == PRIMARY else None,
        "llama_cpp_build": TAG, "binary_archive_sha256": BINARY_HASH,
        "inference": {"threads": THREADS, "context": CONTEXT, "output_limit": TOKEN_LIMIT,
                      "temperature": 0, "seed": 17, "cache_prompt": False, "gpu_layers": 0},
        "source_sha256": {name: digest(ROOT / name) for name in FILES},
    }
    path = folder / "manifest.json"
    if path.exists() and load_json(path) != manifest:
        raise ValueError("This Drive folder contains a different study version.")
    write_json(path, manifest)
    case_records = [asdict(case) for pair in pairs for case in pair]
    case_path = folder / "cases.json"
    if case_path.exists() and load_json(case_path) != case_records:
        raise ValueError("This Drive folder contains a different case set.")
    write_json(case_path, case_records)
    saved = load_pairs(folder / "pairs", pairs)
    print(f"Starting {family} with {len(saved)}/{len(pairs)} complete pairs.", flush=True)
    if len(saved) < len(pairs):
        run_session(folder, pairs, saved, minutes, family)
    if len(load_pairs(folder / "pairs", pairs)) == len(pairs):
        export(folder)
    else:
        print("Progress saved to Drive. Run this cell again to continue.", flush=True)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path, help="Results folder, normally on Google Drive.")
    parser.add_argument("--family", default=PRIMARY,
                        help=f"Model family to run. Default {PRIMARY}; also {', '.join(SPECS)}.")
    parser.add_argument("--minutes", type=float, default=110)
    args = parser.parse_args()
    if not isfinite(args.minutes) or args.minutes <= 0:
        parser.error("--minutes must be positive and finite")
    with (ROOT / f".replication-{args.family}.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            sys.exit("The replication is already running on this Colab runtime.")
        advance(args.folder, args.minutes, args.family)
