"""Build the self-contained Colab notebook from the frozen study sources."""
from base64 import b64encode
from io import BytesIO
import json
from textwrap import wrap
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from execute import FILES, PRIMARY
from prepare import ROOT

STUDIES = (
    ("qwen3-0.6b", "Primary: Qwen3-0.6B", "primary", 240),
    ("qwen3-1.7b", "Secondary: Qwen3-1.7B", "secondary", 240),
)


def run_cell(payload, family, folder, minutes):
    return f'''# @title Run or resume {family}
import base64
from io import BytesIO
from pathlib import Path
import signal
import subprocess
import sys
from zipfile import ZipFile

from google.colab import drive

drive.mount("/content/drive")
my_drive = Path("/content/drive/MyDrive")
if not my_drive.is_dir():
    raise RuntimeError("Google Drive did not mount. Run this cell again and approve the mount prompt.")

folder = Path("/content/replication_v2")
folder.mkdir(exist_ok=True)
bundle = (
{payload}
)
with ZipFile(BytesIO(base64.b64decode(bundle))) as package:
    package.extractall(folder)

results = my_drive / "Replication_v2" / "{folder}"
command = [sys.executable, "-u", str(folder / "execute.py"), str(results),
           "--family", "{family}", "--minutes", "{minutes}"]
print("Running:", " ".join(command), flush=True)
# Colab only shows text that passes through the notebook kernel, so the child
# process is piped back line by line instead of inheriting the file descriptor.
process = subprocess.Popen(command, cwd=folder, start_new_session=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, bufsize=1)
try:
    for line in process.stdout:
        print(line, end="", flush=True)
    status = process.wait()
except KeyboardInterrupt:
    process.send_signal(signal.SIGINT)
    process.wait(timeout=30)
    print("Paused. Run this cell again to resume from the saved pairs.")
else:
    if status:
        raise RuntimeError("The run stopped. See the error above. Completed pairs are saved.")
'''


def progress_cell():
    return '''# @title Show progress for both studies
from datetime import datetime
from pathlib import Path

root = Path("/content/drive/MyDrive/Replication_v2")
for name in ("primary", "secondary"):
    folder = root / name
    pairs = sorted((folder / "pairs").glob("*.json")) if (folder / "pairs").is_dir() else []
    archive = folder / "replication-results.tar.gz"
    newest = (f", newest {datetime.fromtimestamp(pairs[-1].stat().st_mtime):%H:%M:%S}"
              if pairs else "")
    print(f"{name:>9}: {len(pairs):>3}/240 complete pairs{newest}"
          + ("  [archive written]" if archive.exists() else ""))
print("No pair files yet? The model is still downloading or being prepared.")
'''


def cell(kind, source):
    value = {"cell_type": kind, "metadata": {}, "source": source.splitlines(keepends=True)}
    if kind == "code":
        value.update(execution_count=None, outputs=[])
    return value


def build_notebook():
    bundle = BytesIO()
    with ZipFile(bundle, "w") as archive:
        for name in FILES:
            archive.writestr(ZipInfo(name), (ROOT / name).read_bytes(), compress_type=ZIP_DEFLATED)
    payload = "\n".join(f"    {part!r}" for part in wrap(b64encode(bundle.getvalue()).decode(), 100))
    instructions = """# Wording replication (v2)

Two studies share one case set of **240 approval/withhold pairs** (480 cases, 960 requests),
crossed over **40 wording families x 3 operations x 2 calendar variants**.

1. Select **Runtime -> Change runtime type -> CPU**.
2. Run **primary** below. Mount Google Drive when asked. It prints **Saved 1/240 complete pairs**
   and then one line per completed pair. Every pair is written to Drive as soon as its four
   requests finish, so an interruption costs at most one pair.
3. If Colab disconnects, moves to a new machine, or you stop it, run the same cell again. It
   reports **Starting qwen3-0.6b with N/240 complete pairs** and continues from there.
   During model preparation the output area can be quiet for 10-20 minutes; that is normal.
   Run **Show progress** in another cell only after this cell stops, or check the Drive folder.
4. When it prints **Complete**, the archive is in **My Drive / Replication_v2 / primary**.
5. Then run **secondary** the same way. It builds Qwen3-1.7B from the pinned source revision on
   first use and caches the GGUFs on Drive, so later sessions skip that step.
6. Run **Show progress** at any time to see both counts.

Expected cost on 2 CPU threads: about 2 hours for the primary study and about 6 hours for the
secondary study, split over as many sessions as you like. Nothing is lost between sessions.
"""
    notebook = {
        "cells": [
            cell("markdown", instructions),
            *[cell("code", run_cell(payload, family, folder, minutes))
              for family, _, folder, minutes in STUDIES],
            cell("code", progress_cell()),
        ],
        "metadata": {"kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"}},
        "nbformat": 4, "nbformat_minor": 4,
    }
    target = ROOT.parent / "replication_colab.ipynb"
    target.write_text(json.dumps(notebook, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"Wrote {target} ({target.stat().st_size / 1024:.0f} KiB)")


if __name__ == "__main__":
    build_notebook()
