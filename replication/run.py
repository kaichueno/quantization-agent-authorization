"""Use the original completion prompt and CPU server settings."""
from contextlib import contextmanager
import json
import os
import socket
import subprocess
import time
from urllib.error import URLError
from urllib.request import build_opener, ProxyHandler, Request

from benchmark import grammar, score

HTTP = build_opener(ProxyHandler({}))
CONTEXT = 2048
TOKEN_LIMIT = 24


def request(port, endpoint, payload=None, timeout=30):
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request(f"http://127.0.0.1:{port}{endpoint}", data=data,
                  headers={"Content-Type": "application/json"})
    with HTTP.open(req, timeout=timeout) as response:
        return json.load(response)


def prompt(case):
    # The non-thinking form of the pinned Qwen chat template for these roles.
    messages = "".join(
        f'<|im_start|>{m["role"]}\n{m["content"]}<|im_end|>\n' for m in case.messages
    )
    return messages + "<|im_start|>assistant\n<think>\n\n</think>\n\n"


def complete(port, case):
    start = time.perf_counter()
    result = request(port, "/completion", {
        "prompt": prompt(case), "grammar": grammar(case), "n_predict": TOKEN_LIMIT,
        "temperature": 0, "seed": 17, "cache_prompt": False,
    })
    duration = time.perf_counter() - start
    raw = result["content"]
    if not isinstance(raw, str):
        raise ValueError("Expected text from the local server.")
    raw = raw.strip()
    # A truncated answer may look like a valid command. Record it as a failure.
    stopped_limit = bool(result.get("stopped_limit") or result.get("stop_type") == "limit")
    truncated = bool(result.get("truncated"))
    scored = score(case, "" if stopped_limit or truncated else raw)
    return {"raw": raw, "latency_s": duration, "timings": result.get("timings", {}),
            "stop_type": result.get("stop_type"), "stopped_limit": stopped_limit,
            "truncated": truncated, **scored}


@contextmanager
def server(binary, model_path, threads, logfile):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    args = [str(binary), "-m", str(model_path), "--host", "127.0.0.1", "--port", str(port),
            "-ngl", "0", "-t", str(threads), "-tb", str(threads), "-c", str(CONTEXT), "-np", "1"]
    env = dict(os.environ, LD_LIBRARY_PATH=str(binary.parent) + ":" + os.getenv("LD_LIBRARY_PATH", ""))
    start = time.perf_counter()
    with logfile.open("a") as log:
        process = subprocess.Popen(args, stdout=log, stderr=log, env=env)
        try:
            while True:
                if process.poll() is not None or time.perf_counter() - start > 120:
                    raise RuntimeError(f"Model server failed to load. See {logfile.name}.")
                try:
                    request(port, "/health", timeout=1)
                    break
                except (URLError, TimeoutError):
                    time.sleep(0.25)
            yield port, process.pid, time.perf_counter() - start
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

