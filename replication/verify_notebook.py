"""Check that the Colab notebook embeds the current study sources.

A stale bundle is the one failure that costs a full Colab session: the run
completes, then the results archive is rejected because the manifest hashes do
not match the sources on disk. Run this after every edit to a file in
`execute.FILES`, before uploading the notebook.

    python3 verify_notebook.py
"""
from base64 import b64decode
from io import BytesIO
import json
from pathlib import Path
import sys
from zipfile import ZipFile

from execute import FILES
from prepare import ROOT, digest

# analysis.py only reads stored predictions, so it may change after collection
# without invalidating a completed run. The collection sources may not.
FROZEN = tuple(name for name in FILES if name != "analysis.py")

NOTEBOOK = ROOT.parent / "replication_colab.ipynb"


def bundles(notebook):
    """Yield the decoded source bundles embedded in the notebook's run cells."""
    for cell in notebook["cells"]:
        source = "".join(cell["source"])
        if "bundle = (" not in source:
            continue
        start = source.index("bundle = (")
        end = source.index("\nwith ZipFile", start)
        namespace = {}
        exec(source[start:end], namespace)  # noqa: S102 - trusted, generated notebook
        yield b64decode(namespace["bundle"])


def main():
    notebook = json.loads(NOTEBOOK.read_text(encoding="utf-8"))
    problems = []
    payloads = list(bundles(notebook))
    if not payloads:
        raise SystemExit("No embedded bundle found; regenerate the notebook.")
    for index, payload in enumerate(payloads):
        with ZipFile(BytesIO(payload)) as archive:
            names = set(archive.namelist())
            missing = set(FROZEN) - names
            if missing:
                problems.append(f"bundle {index}: missing {', '.join(sorted(missing))}")
            for name in set(FROZEN) & names:
                embedded = archive.read(name)
                if embedded != (ROOT / name).read_bytes():
                    problems.append(f"bundle {index}: {name} differs from the working copy")
    if problems:
        raise SystemExit("Notebook is stale:\n  " + "\n  ".join(problems))
    print(f"Notebook is current: {len(payloads)} bundle(s), {len(FROZEN)} frozen sources verified.")


if __name__ == "__main__":
    sys.exit(main())
