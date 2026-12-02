from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from govrule import flow, runs
from govrule.values import Verdict


def _result(rule_id: str = "g00-meta") -> SimpleNamespace:
    return SimpleNamespace(rule_id=rule_id, verdict=Verdict.PASS,
                           findings=[], scanned=1)


def test_run_record_carries_reusable_check_evidence(tmp_path: Path):
    rules = tmp_path / "rules"
    rules.mkdir()
    (rules / "g00.rule").write_text("id: g00\n", encoding="utf-8")
    doc = tmp_path / "doc.md"
    doc.write_text("fact\n", encoding="utf-8")

    rec = runs.build("run", tmp_path, rules, [_result()], 0, "pass",
                     "2026-12-02T00:00:00+00:00",
                     materials=["doc.md"], read_paths=["doc.md"],
                     reason="用户要求复算 J1", reused=True)

    ev = rec["evidence"]
    assert ev["schema"] == "govrule/check-evidence/v1"
    assert ev["reason"] == "用户要求复算 J1"
    assert ev["independent"] is False and ev["reused"] is True
    assert ev["inputs_declared"][0]["digest"] == ev["inputs_observed"][0]["digest"]
    assert ev["environment_digest"].startswith("sha256:")

    path = runs.write(tmp_path / "runs", rec)
    loaded = json.loads(path.read_text(encoding="utf-8"))
    assert loaded["evidence"]["reused"] is True


def test_flow_report_event_records_reason(tmp_path: Path):
    rec = {
        "schema": "govrule/run-record/v2",
        "run_id": "run-1",
        "order_id": "",
        "finished_at": "2026-12-02T00:00:00+00:00",
        "inputs": {},
        "outputs": {"verdict": "pass", "produced": []},
    }
    evs = flow.events_from_run(rec, reason="nightly rebuild")
    report = [e for e in evs if e["kind"] == "report"][0]
    assert report["reason"] == "nightly rebuild"
