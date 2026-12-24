#!/usr/bin/env python3
"""Write a compact, immutable state record or verify its evidence before resuming."""
import argparse
import codecs
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile

TEXT = ("goal", "next")
LISTS = ("constraints", "decisions", "open", "done", "failed", "evidence")
KEYS = set(TEXT + LISTS)


def unique_fields(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise ValueError(f"JSON 字段重复 {key!r}")
        data[key] = value
    return data


def nonblank(value):
    return isinstance(value, str) and value.strip() and "\x00" not in value


def validate(state, saved):
    expected = KEYS | {"hashes"} if saved else KEYS
    if not isinstance(state, dict) or set(state) != expected:
        raise ValueError("请检查状态字段")
    for key in TEXT:
        if not nonblank(state[key]):
            raise ValueError(f"{key} 需要非空文本")
    for key in LISTS:
        if not isinstance(state[key], list) or not all(map(nonblank, state[key])):
            raise ValueError(f"{key} 需要非空字符串组成的列表")
    if state["done"] and not state["evidence"]:
        raise ValueError("完成事项必须有证据")
    if saved:
        hashes = state["hashes"]
        if not isinstance(hashes, dict) or set(hashes) != set(state["evidence"]):
            raise ValueError("证据和指纹清单不一致")
        for rel, value in hashes.items():
            if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
                raise ValueError(f"无效的 SHA-256 指纹 {rel}")


def digest(root, rel, require_content):
    path = Path(rel)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("证据需要项目内的相对路径")
    source = (root / path).resolve()
    if root not in source.parents or not source.is_file():
        raise ValueError(f"证据不存在或越界 {rel}")
    h = hashlib.sha256()
    # Stop testing for blank UTF-8 text at the first content byte. Hash raw bytes,
    # including binary material and the entire remainder of a long document.
    probe = codecs.getincrementaldecoder("utf-8-sig")(errors="replace") if require_content else None
    with source.open("rb") as stream:
        for block in iter(lambda: stream.read(65536), b""):
            h.update(block)
            if probe and probe.decode(block).strip():
                probe = None
    if probe and not probe.decode(b"", final=True).strip():
        raise ValueError(f"完成证据为空 {rel}")
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["save", "check"])
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    target = args.path
    if target.is_symlink():
        raise ValueError("不能使用链接")
    base = target.resolve().parent
    saved = args.mode == "check"
    raw = target.read_text(encoding="utf-8") if saved else sys.stdin.read()
    state = json.loads(raw, object_pairs_hook=unique_fields)
    validate(state, saved)
    completed = bool(state["done"])
    if not saved:
        state["hashes"] = {k: digest(base, k, completed) for k in state["evidence"]}
        # Publish only a complete record. A hard link fails if another writer
        # has claimed the same version. Windows rename also refuses to replace.
        payload = json.dumps(state, ensure_ascii=False, indent=2).encode("utf-8")
        with tempfile.TemporaryDirectory(dir=base) as temp:
            staged = Path(temp) / "state.json"
            with staged.open("xb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            if os.name == "nt":
                os.rename(staged, target)
            else:
                os.link(staged, target)
        return

    changed = []
    for rel, expected in state.pop("hashes").items():
        try:
            if digest(base, rel, completed) != expected:
                changed.append(rel)
        except (OSError, ValueError, RuntimeError):
            changed.append(rel)
    if changed:
        sys.exit("证据已失效，重查相关步骤 " + json.dumps(changed, ensure_ascii=False))
    print(json.dumps(state, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, TypeError, ValueError, RuntimeError) as exc:
        sys.exit(str(exc))
