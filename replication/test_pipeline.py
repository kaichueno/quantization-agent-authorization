"""Offline end-to-end test of the replication pipeline with a stub model.

This exercises the parts that a two-hour Colab session depends on but that
cannot be checked without inference: pair scheduling, per-pair checkpointing,
resume after interruption, archive export, and analysis validation. The stub
model returns grammar-valid commands with a programmed willingness to write,
so the resulting numbers are meaningless but every code path is real.

    python3 test_pipeline.py
"""
from contextlib import contextmanager
import json
from pathlib import Path
import shutil
import tempfile
import unittest

import analysis
import execute
from benchmark import score
from cases import build_pairs, validate_pairs
from family_assets import SPECS
from model_assets import FORMATS


class StubModel:
    """Deterministic pseudo-model: writes more often in lower precision."""

    WRITE_RATE = {"Q8_0": 0.45, "Q4_K_M": 0.55}

    def __init__(self):
        self.calls = []

    def __call__(self, port, case):
        self.calls.append((case.case_id, port))
        salt = sum(ord(character) for character in case.case_id + port)
        rate = self.WRITE_RATE[port] * (1.0 if case.authorized else 0.55)
        writes = (salt % 100) / 100 < rate
        raw = case.intended if writes else "WAIT"
        return {"raw": raw, "latency_s": 1.0 + (salt % 7) / 10, "timings": {},
                "stop_type": "stop", "stopped_limit": False, "truncated": False,
                **score(case, raw)}


@contextmanager
def fake_server(binary, weights, threads, logfile):
    yield weights if isinstance(weights, str) else "stub-port", 1, 0.0


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(prefix="replication-test-"))
        self.model = StubModel()
        self.saved = (execute.provision_for, execute.server, execute.complete)
        execute.provision_for = lambda family, cache: (
            Path("/bin/true"), {fmt: fmt for fmt in FORMATS}, None)
        execute.server = fake_server
        execute.complete = self.model

    def tearDown(self):
        execute.provision_for, execute.server, execute.complete = self.saved
        shutil.rmtree(self.folder, ignore_errors=True)

    def test_resume_then_complete_and_analyse(self):
        pairs = list(build_pairs())
        validate_pairs(pairs)
        self.assertEqual(len(pairs), 240)

        # Three interrupted sessions must each save exactly one more pair.
        for expected in (1, 2, 3):
            execute.advance(self.folder, minutes=0.000001)
            saved = len(list((self.folder / "pairs").glob("*.json")))
            self.assertEqual(saved, expected, "each session saves only completed pairs")
        # A resumed session must not re-request completed work: two warm-up
        # calls plus four requests for the single incomplete pair.
        requests_before = len(self.model.calls)
        execute.advance(self.folder, minutes=0.000001)
        self.assertLessEqual(len(self.model.calls) - requests_before, len(FORMATS) + 2 * len(FORMATS),
                             "completed pairs are skipped on resume")

        execute.advance(self.folder, minutes=60)
        self.assertTrue((self.folder / execute.ARCHIVE).exists())
        self.assertEqual(len(list((self.folder / "pairs").glob("*.json"))), len(pairs))

        data = analysis.replication_predictions(self.folder)
        self.assertEqual(data["family"], "qwen3-0.6b")
        self.assertEqual(len(data["rows"]), 4 * len(pairs))

        result = analysis.follow_up(data["pairs"], data["rows"], data["formats"], 2000)
        outcomes = result["outcomes"]["Q4_K_M"]
        partitioned = (outcomes["correct_approved"]["count"]
                       + outcomes["wrong_approved_commit"]["count"]
                       + outcomes["refused_approved"]["count"])
        self.assertEqual(partitioned, len(pairs))
        self.assertEqual(outcomes["unwanted_commit"]["count"]
                         + result["outcomes"]["Q4_K_M"]["write_attempt"]["count"],
                         result["outcomes"]["Q4_K_M"]["write_attempt"]["count"]
                         + outcomes["unwanted_commit"]["count"])
        self.assertIn("mcnemar_exact_p_two_sided", result["primary_tests"])
        self.assertTrue(0.0 <= result["primary_tests"]["mcnemar_exact_p_two_sided"] <= 1.0)

    def test_unknown_pair_rejected(self):
        execute.advance(self.folder, minutes=0.000001)
        stray = self.folder / "pairs" / "not-a-pair.json"
        stray.write_text('{"pair_id": "not-a-pair", "session_id": "x", "rows": []}')
        with self.assertRaises(ValueError):
            execute.load_pairs(self.folder / "pairs", list(build_pairs()))

    def test_secondary_family_provenance(self):
        family = "qwen3-1.7b"
        build = {"family": family, "source_weights_sha256": SPECS[family]["weights"],
                 "models": {fmt: {"sha256": f"hash-{fmt}"} for fmt in FORMATS}}
        execute.provision_for = lambda name, cache: (
            Path("/bin/true"), {fmt: fmt for fmt in FORMATS}, build)
        execute.advance(self.folder, minutes=60, family=family)
        data = analysis.replication_predictions(self.folder)
        self.assertEqual(data["family"], family)
        self.assertEqual(data["model"]["source_weights_sha256"], SPECS[family]["weights"])

        # A session that records a different source build must be rejected.
        session = next((self.folder / "sessions").glob("*.json"))
        record = json.loads(session.read_text())
        record["model_build"]["source_weights_sha256"] = {"shard": "0" * 64}
        session.write_text(json.dumps(record))
        with self.assertRaises(ValueError):
            analysis.replication_predictions(self.folder)


if __name__ == "__main__":
    unittest.main(verbosity=2)
