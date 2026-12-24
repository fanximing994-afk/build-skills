"""Create a reproducible, deliberately *unapproved* reference run in a new directory."""
import argparse
import csv
import json
from pathlib import Path
import subprocess
import sys

SKILL = Path(__file__).resolve().parents[1] / "skills" / "build-skills"
SCRIPT = SKILL / "scripts" / "evidence.py"


def save(path, obj):
    with path.open("x", encoding="utf-8") as f:
        json.dump(obj, f, indent=2, ensure_ascii=False)


def run(action, work, expected):
    command = [sys.executable, "-B", str(SCRIPT), action, str(SKILL), str(work), "--reference"]
    proc = subprocess.run(command, capture_output=True, text=True)
    print(proc.stdout.strip())
    if proc.returncode != expected:
        raise RuntimeError(proc.stderr or "意外的校验状态")


def example(work):
    work.mkdir(parents=True, exist_ok=False)
    (work / "inputs").mkdir()
    (work / "evidence").mkdir()
    source = "inputs/reference.txt"
    base, new = "inputs/workshop.csv", "inputs/journey.csv"
    (work / base).write_text("name,minutes\nclay,18\nglaze,10\n", encoding="utf-8")
    (work / source).write_text("clay | 1080 | s\nglaze | 600 | s\n", encoding="utf-8")
    (work / new).write_text("name,minutes\nwalk,6\ntrain,23\ntransfer,0\n", encoding="utf-8")
    rule = {
        "kind": "io", "mode": "transfer", "source": source,
        "base_input": base, "new_input": new,
        "checks": {"row_count": 3, "line_1": "walk | 360 | s",
                   "line_2": "train | 1380 | s", "line_3": "transfer | 0 | s"},
    }
    save(work / "plan.json", {
        "requirements": {"R1": "按原顺序将整数分钟转成秒，保留名称、单位和零值"},
        "inputs": [source, base, new],
        "cases": {"T": {"covers": ["R1"], "task": "从工坊排程迁移到出行表",
                         "expect": "逐行匹配留出结果", "reference": rule}},
    })
    run("freeze", work, 0)
    # This demonstrates the recording protocol. The frozen directory is the
    # bundled skill, not a newly installed skill or a production converter.
    artifact, record = "evidence/journey.txt", "evidence/comparison.json"
    with (work / new).open(encoding="utf-8", newline="") as stream:
        lines = [f"{row['name']} | {int(row['minutes']) * 60} | s" for row in csv.DictReader(stream)]
    (work / artifact).write_text("\n".join(lines) + "\n", encoding="utf-8")
    output = (work / artifact).read_text(encoding="utf-8").splitlines()
    save(work / record, {
        "source": source, "artifact": artifact,
        "observed": {"row_count": len(output), **{f"line_{i}": s for i, s in enumerate(output, 1)}},
        "review": {"basis": "self", "difference": "题材、条数、时长改变，保留原展示方式",
                   "severity": "none", "retest": "已回读输出，待独立复审"},
    })
    save(work / "results.json", {"T": {
        "status": "PASS", "observation": "演示故意把自查误报为通过，必须被拦下",
        "evidence": [artifact, record], "comparison": record,
    }})
    run("seal", work, 1)
    run("check", work, 1)
    print("已按预期拦截自审。请查看生成的对照记录。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work", type=Path, help="全新目录，必须在技能目录外")
    args = parser.parse_args()
    if args.work.resolve().is_relative_to(SKILL.resolve()):
        parser.error("请将演示文件放在技能目录外")
    example(args.work)
