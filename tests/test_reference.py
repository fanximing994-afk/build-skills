"""Offline protocol fixtures. Reviewer labels and motion tracks are synthetic."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "skills" / "build-skills"
SCRIPT = TARGET / "scripts" / "evidence.py"


class ReferenceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.w = Path(tmp.name)
        (self.w / "inputs").mkdir()
        (self.w / "evidence").mkdir()
        self.source = "inputs/reference.txt"
        self.output = "evidence/output.txt"
        self.record = "evidence/comparison.json"
        self.write(self.source, "light, centered")
        self.spec = {"kind": "static", "mode": "calibrate", "source": self.source,
                     "checks": {"canvas": "light", "center_x": [0.48, 0.52]}}
        self.case = {"covers": ["R"], "task": "check the card", "expect": "same hierarchy",
                     "reference": self.spec}
        self.plan = {"requirements": {"R": "same effect"}, "inputs": [self.source],
                     "cases": {"X": self.case}}
        self.doc = {"source": self.source, "artifact": self.output,
                    "observed": {"canvas": "light", "center_x": 0.5},
                    "review": {"basis": "independent-open", "severity": "none",
                               "difference": "synthetic fixture", "retest": "fixture rechecked"}}
        self.row = {"status": "PASS", "observation": "fixture", "comparison": self.record,
                    "evidence": [self.output, self.record]}

    def write(self, name, value):
        (self.w / name).write_text(value if isinstance(value, str) else json.dumps(value), encoding="utf-8")

    def command(self, action, expected, strict=True):
        args = [sys.executable, "-B", str(SCRIPT), action, str(TARGET), str(self.w)]
        proc = subprocess.run(args + (["--reference"] if strict else []), text=True, capture_output=True)
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result["state"], {0: "FROZEN" if action == "freeze" else "COVERED",
                                           1: "INCOMPLETE", 2: "INVALID"}[expected])
        return result

    def submit(self, expected=0):
        self.write("plan.json", self.plan)
        self.command("freeze", 0)
        self.write(self.output, "synthetic output")
        self.write(self.record, self.doc)
        self.write("results.json", {"X": self.row})
        sealed = self.command("seal", expected)
        if expected != 2:
            self.assertEqual(sealed, self.command("check", expected))
        return sealed.get("unresolved", {}).get("X", [])

    def motion(self, played=False):
        self.spec.update(kind="motion", checks={"trigger": "automatic", "enter_ms": [90, 110]},
                         min_fps=40, require_playback=played)
        track = {"method": "played+samples" if played else "samples", "fps": 60, "offset_ms": 0, "speed": 1}
        events, log = "evidence/events.csv", "evidence/playback.txt"
        self.doc["observed"] = {"trigger": "automatic", "enter_ms": 100}
        self.doc["motion"] = {"source": dict(track), "artifact": dict(track), "timebase": "ms",
                              "alignment": "first display", "events": events,
                              "claim": "continuous" if played else "samples", "playback_log": log if played else None}
        self.write(events, "event,source_ms,output_ms\nenter,100,100\n")
        self.row["evidence"].append(events)
        if played:
            self.write(log, "Synthetic test fixture only. No real playback.")
            self.row["evidence"].append(log)
        return self.doc["motion"]

    def test_inclusive_tolerance(self):
        self.doc["observed"]["center_x"] = 0.52
        self.submit()

    def test_functional_success_does_not_override_reference(self):
        self.row["observation"] = "button works"
        self.doc["observed"].update(canvas="dark", center_x=0.2)
        self.assertEqual(len(self.submit(1)), 2)

    def test_report_only(self):
        self.doc["review"]["basis"] = "report-only"
        self.submit(1)

    def test_blocking_reviewer(self):
        self.doc["review"]["severity"] = "blocking"
        self.submit(1)

    def test_missing_record(self):
        del self.row["comparison"]
        self.submit(1)

    def test_blocked_remains_unresolved(self):
        self.row = {"status": "BLOCKED", "evidence": [], "observation": "cannot read output"}
        self.assertEqual(self.submit(1), "BLOCKED")

    def test_undeclared_source(self):
        self.plan["inputs"] = []
        self.write("plan.json", self.plan)
        self.command("freeze", 2)

    def test_no_silent_legacy_upgrade(self):
        del self.case["reference"]
        del self.row["comparison"]
        self.write("plan.json", self.plan)
        self.command("freeze", 2)
        self.command("freeze", 0, False)
        self.write(self.output, "output")
        self.row["evidence"] = [self.output]
        self.write("results.json", {"X": self.row})
        self.command("seal", 0, False)
        self.assertEqual(self.command("check", 0, False)["reference_cases"], 0)
        self.command("check", 2)

    def test_missing_measurement(self):
        del self.doc["observed"]["center_x"]
        self.submit(2)

    def test_invalid_numeric_measurement(self):
        self.doc["observed"]["center_x"] = float("nan")
        self.submit(2)

    def test_bool_is_not_number(self):
        self.spec["checks"]["center_x"] = 1
        self.doc["observed"]["center_x"] = True
        self.submit(1)

    def test_reference_change(self):
        self.submit()
        self.write(self.source, "updated")
        self.command("check", 2)

    def test_evidence_change(self):
        self.submit()
        self.write(self.record, "{}")
        self.command("check", 2)

    def test_samples_only(self):
        self.motion()
        self.submit()

    def test_false_playback(self):
        self.motion()["claim"] = "continuous"
        self.assertIn("仅抽样不能声称双侧连续播放", self.submit(1))

    def test_required_playback_missing(self):
        self.motion()
        self.spec["require_playback"] = True
        self.submit(1)

    def test_one_sided_playback(self):
        self.motion(True)["artifact"]["method"] = "samples"
        self.submit(1)

    def test_no_playback_log(self):
        self.motion(True)["playback_log"] = None
        self.submit(1)

    def test_copied_sample_log_is_not_playback(self):
        data = self.motion(True)
        self.write(data["playback_log"], (self.w / data["events"]).read_text())
        self.submit(1)

    def test_synthetic_playback_metadata(self):
        self.motion(True)
        self.submit()

    def test_sampling_below_threshold(self):
        self.motion()["source"]["fps"] = 10
        self.submit(1)

    def test_wrong_trigger_and_wrong_timing(self):
        self.motion()
        self.doc["observed"].update(trigger="click", enter_ms=190)
        self.assertEqual(len(self.submit(1)), 2)

    def test_transfer_duplicate_input(self):
        self.write("inputs/copy.txt", "light, centered")
        self.plan["inputs"].append("inputs/copy.txt")
        self.spec.update(mode="transfer", base_input=self.source, new_input="inputs/copy.txt")
        self.submit(1)

    def test_runnable_example(self):
        out = self.w / "demo"
        subprocess.run([sys.executable, "-B", str(ROOT / "examples" / "reference_check.py"), str(out)],
                       capture_output=True, check=True)
        self.assertEqual((out / "evidence/journey.txt").read_text().splitlines(),
                         ["walk | 360 | s", "train | 1380 | s", "transfer | 0 | s"])
        self.assertIn("T", json.loads((out / "proof.json").read_text())["unresolved"])


if __name__ == "__main__":
    unittest.main()
