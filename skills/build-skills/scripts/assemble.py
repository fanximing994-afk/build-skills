#!/usr/bin/env python3
"""Assemble a self-contained draft from reviewed inputs. Never run its code."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
from string import Template
import subprocess
import sys
import tempfile

KEYS = ("name", "description", "goal", "inputs", "procedure", "exceptions", "acceptance", "delivery")
MODULE_KEYS = {"path", "when", "action", "verify", "fallback"}


def unique_fields(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"JSON 字段重复 {key!r}")
        data[key] = value
    return data


def clean(key, value):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError(f"{key} 需要非空文本")
    return value.strip()


def within(root, rel):
    if not re.fullmatch(r"(references|assets|agents|scripts|templates)/[\w./-]+", rel) or any(
        part in ("", ".", "..") for part in rel.split("/")
    ):
        raise ValueError(f"非法模块路径 {rel}")
    path = root
    for part in rel.split("/"):
        path = path / part
        if path.is_symlink():
            raise ValueError(f"禁止符号链接 {rel}")
    if not path.is_file() or root not in path.resolve().parents:
        raise ValueError(f"缺少资源 {rel}")
    return path


def read_spec(source):
    spec = json.loads(source.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(spec, dict) or not set(KEYS) <= set(spec) <= set(KEYS) | {"modules"}:
        raise ValueError("检查规范字段")
    values = {key: clean(key, spec[key]) for key in KEYS}
    name = values["name"]
    if len(name) > 64 or not re.fullmatch("[a-z0-9]+(?:-[a-z0-9]+)*", name):
        raise ValueError("名称仅允许小写英文、数字和单连字符")
    desc = values["description"]
    if len(desc) > 1024 or len(desc.splitlines()) != 1 or set(desc) & set("<>"):
        raise ValueError("检查描述长度和字符")
    # Quote only the YAML scalars. Keep the original name for paths and audit checks.
    values["name"] = json.dumps(name)
    values["description"] = json.dumps(desc, ensure_ascii=False)

    modules = spec.get("modules", [])
    if not isinstance(modules, list):
        raise ValueError("modules 需为列表")
    routes, files, seen = [], {}, set()
    for module in modules:
        if not isinstance(module, dict) or set(module) != MODULE_KEYS:
            raise ValueError("检查模块字段")
        item = {k: clean(k, v) for k, v in module.items()}
        path = item["path"]
        if path.casefold() in seen:
            raise ValueError(f"重复模块 {path}")
        seen.add(path.casefold())
        files[path] = within(source.parent, path)
        routes.append(
            f"- 当 {item['when']}，使用 `{path}`。{item['action']}。"
            f"核对{item['verify']}。失败时{item['fallback']}。"
        )
    values["routes"] = "\n## 资源调用\n\n" + "\n".join(routes) + "\n" if routes else ""
    return name, values, files


def audit(script, draft, count):
    result = subprocess.run([sys.executable, "-B", str(script), str(draft)], capture_output=True, text=True)
    if result.returncode:
        raise ValueError(result.stdout or result.stderr or "审查失败")
    report = json.loads(result.stdout, object_pairs_hook=unique_fields)
    if (not isinstance(report, dict) or report.get("ok") is not True or report.get("errors") != []
            or report.get("name") != draft.name or type(report.get("files")) is not int
            or report["files"] != count):
        raise ValueError("审查结果未通过，或名称、文件数量与草稿不符")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("spec", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    name, values, files = read_spec(args.spec.resolve())
    script = Path(__file__).resolve()
    template = (script.parents[1] / "assets" / "child.md").read_text(encoding="utf-8")
    content = Template(template).substitute(values)
    base = args.out.resolve()
    base.mkdir(parents=True, exist_ok=True)
    dest = base / name
    if dest.exists() or dest.is_symlink():
        raise FileExistsError("目标已存在，使用新版本目录")
    with tempfile.TemporaryDirectory(dir=base) as temp:
        draft = Path(temp) / name
        draft.mkdir()
        (draft / "SKILL.md").write_text(content, encoding="utf-8")
        for rel, path in files.items():
            destfile = draft / rel
            destfile.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, destfile)
        report = audit(script.with_name("audit.py"), draft, len(files) + 1)
        if dest.exists() or dest.is_symlink():
            raise FileExistsError("目标冲突")
        os.rename(draft, dest)
        print(json.dumps({"draft": str(dest), "audit": report, "functional_tests": "pending"}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except (KeyError, OSError, ValueError, TypeError, RuntimeError) as exc:
        sys.exit("未交付草稿：" + str(exc))
