#!/usr/bin/env python3
"""Audit a Skill without importing its code. Requires Python 3.9+ and PyYAML."""
import argparse
import ast
import graphlib
import json
import os
import posixpath
import re
import shlex
import tempfile
import unicodedata
import zipfile
from pathlib import Path
from urllib.parse import unquote

import yaml

MAIN = "SKILL.md"
FIELDS = {"name", "description", "license", "compatibility", "allowed-tools", "metadata"}
EXCLUDE = re.compile(
    r"\.git|\.hg|\.svn|\.venv|venv|node_modules|__pycache__|__MACOSX|\.DS_Store|"
    r"\.(?:\w+_)?cache|.*\.(?:py[co]|p12|pfx|pem|key)|\.env(?:\..*)?|"
    r"\.npmrc|\.netrc|id_(?:rsa|ed25519|ecdsa)|\.?(?:credentials?|secrets?)(?:\..*)?", re.I)
SECRET = re.compile(
    rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----|\b(?:AKIA[A-Z0-9]{16}|gh[pousr]_[\w-]{30,}|"
    rb"github_pat_[\w-]{30,}|sk-[\w-]{20,}|AIza[\w-]{35})|"
    rb"""(?i:\b(?:api[_-]?key|access[_-]?token|password|token|secret)\b["']?\s*[:=]\s*["']?[a-z0-9_+/.-]{12,})""")
STUB = re.compile(
    r"\[\s*(?:TODO|FIXME|TBD|待填|待补|待定)|^\s*(?:#+\s*)?(?:TODO|FIXME|TBD|待补充|待填写|待完善)\s*(?:[:：]|\.?\s*$)|"
    r"\{\{[^{}\n]+\}\}|<YOUR_[A-Z_]+>|^## Structuring This Skill\s*$", re.I | re.M)
FENCE = re.compile(r"^[ \t]*(`{3,}|~{3,})[^\n]*\n.*?^[ \t]*\1[ \t]*$", re.M | re.S)
INLINE = re.compile(r"`([^`\n]+)`")
LINK = re.compile(r'(?:\]\(\s*|^ {0,3}\[[^\]\n]+\]:\s*)(?:<([^>\n]+)>|((?:[^\s()]|\([^()\n]*\))+))', re.M)
RESOURCE = re.compile(r"""(?:^|[\s='"])((?:\.{1,2}/)*(?:scripts|references|assets|agents|templates)/[^\s'"`]+)""")


class StrictLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        data = super().construct_mapping(node, deep)
        if len(data) != len(node.value):
            raise yaml.YAMLError("Duplicate key")
        return data


def header(text, folder, errors):
    match = re.match(r"---[ \t]*\n(.*?)^---[ \t]*(?:\n|$)", text, re.S | re.M)
    if not match:
        errors.append("SKILL.md: missing YAML frontmatter")
        return None, text
    body = text[match.end():]
    try:
        meta = yaml.load(match[1], Loader=StrictLoader)
        if not isinstance(meta, dict) or set(meta) - FIELDS:
            raise yaml.YAMLError()
    except (yaml.YAMLError, ValueError, OverflowError, RecursionError, TypeError):
        errors.append("SKILL.md: invalid YAML, duplicate or unsupported field")
        return None, body
    name, desc = meta.get("name"), meta.get("description")
    if not isinstance(name, str) or len(name) > 64 or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        errors.append("SKILL.md: invalid or missing name")
        name = None
    elif name != folder and not re.fullmatch(r"skill-[a-zA-Z0-9_-]+", folder):
        errors.append("SKILL.md: name differs from folder")
    if (not isinstance(desc, str) or not desc.strip() or len(desc) > 1024
            or re.search(r"[<>]", desc) or STUB.search(desc)):
        errors.append("SKILL.md: invalid, missing or unfinished description")
    return name, body


def links(doc, prose, files):
    """Markdown links are document-relative. Bare resource paths are skill-relative."""
    for code in INLINE.findall(prose):
        if code in files and RESOURCE.match(code):
            yield "", code
            continue
        for raw in RESOURCE.findall(code):
            if not raw.endswith("/") and not re.search(r"[*{}<>]", raw):
                yield (posixpath.dirname(doc) if raw.startswith(".") else ""), raw
    for a, b in LINK.findall(INLINE.sub("", prose)):
        raw = a or b
        if not re.match(r"(?i)(?:https?|mailto|tel|ftp|data):|^#|^//", raw):
            yield posixpath.dirname(doc), raw


def shell_paths(body):
    # Only inspect literal resource arguments. Examples in data blocks are inert.
    for match in FENCE.finditer(body):
        start, _, lines = match.group(0).partition("\n")
        tag = start.strip().lstrip("`~").strip().lower()
        if tag not in {"bash", "sh", "shell", "zsh", "console"}:
            continue
        for line in lines.splitlines()[:-1]:
            try:
                words = shlex.split(line, comments=True)
            except ValueError:
                words = line.split()
            for word in words:
                value = word.partition("=")[2] if word.startswith("-") and "=" in word else word
                value = value.removeprefix("./").rstrip(";&|")
                if (RESOURCE.fullmatch(value) and not value.endswith("/")
                        and not re.search(r"[*{}<>$?]", value)):
                    yield "", value


def has_implementation(source):
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            continue
        if isinstance(node, ast.stmt) and not isinstance(node, (
            ast.Pass, ast.Import, ast.ImportFrom, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef
        )):
            return True
    return False


def audit_files(folder, files):
    """Inspect an in-memory mapping of POSIX relative paths to raw bytes."""
    errors, warnings, name = [], [], None
    graph = {path: set() for path in files}
    if MAIN not in files:
        errors.append("Missing SKILL.md")
    canonical = {}
    for path, data in files.items():
        key = unicodedata.normalize("NFC", path).casefold()
        if key in canonical:
            errors.append(f"{path}: path collides with {canonical[key]}")
        canonical[key] = path
        if (posixpath.basename(path) != "__init__.py" and
                (not data.strip() or not data.decode("utf-8-sig", "replace").strip())):
            errors.append(f"{path}: empty resource")
        if path == "agents/openai.yaml":
            if MAIN in graph:
                graph[MAIN].add(path)
            try:
                ui = yaml.load(data.decode("utf-8-sig"), Loader=StrictLoader)
                if not isinstance(ui, dict) or not isinstance(ui.get("interface", {}), dict):
                    raise ValueError()
                for token in ("icon_small", "icon_large"):
                    if token not in ui.get("interface", {}):
                        continue
                    icon = ui["interface"][token]
                    if not isinstance(icon, str):
                        raise ValueError()
                    icon = icon.removeprefix("./")
                    if icon not in files or not icon.startswith("assets/"):
                        errors.append(f"{path}: missing or invalid {token} {icon}")
                    else:
                        graph[path].add(icon)
            except (ValueError, TypeError, yaml.YAMLError, OverflowError, RecursionError):
                errors.append(f"{path}: invalid interface metadata")
        if any(p in ("", ".", "..") or "\\" in p or ":" in p or EXCLUDE.fullmatch(p)
               for p in path.split("/")):
            errors.append(f"{path}: unsafe, private or cache path")
            continue
        if SECRET.search(data):
            errors.append(f"{path}: possible embedded credential")
            continue
        if path.lower().endswith(".py"):
            try:
                source = data.decode("utf-8-sig")
                compile(source, path, "exec")
                if not path.endswith("__init__.py") and not has_implementation(source):
                    errors.append(f"{path}: empty script")
            except (SyntaxError, ValueError, RecursionError) as exc:
                errors.append(f"{path}:{getattr(exc, 'lineno', '?')}: invalid Python")
        if not path.lower().endswith(".md"):
            continue
        try:
            body = data.decode("utf-8-sig").replace("\r\n", "\n")
        except UnicodeError:
            errors.append(f"{path}: invalid UTF-8")
            continue
        if path == MAIN:
            name, body = header(body, folder, errors)
        body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
        prose = FENCE.sub("", body)
        plain = re.sub(r"^[ \t]*#+[^\n]*$", "", prose, flags=re.M)
        if not re.search(r"\w", plain):
            errors.append(f"{path}: no instructions or content")
        if not path.startswith(("assets/", "templates/")) and STUB.search(INLINE.sub("", prose)):
            errors.append(f"{path}: unfinished template")
        for base, raw in [*links(path, prose, files), *shell_paths(body)]:
            rel = unquote(re.split("[?#]", raw)[0])
            dest = posixpath.normpath(posixpath.join(base, rel))
            if dest.startswith(("/", "../")) or dest == ".." or "\\" in rel or ":" in rel:
                errors.append(f"{path}: unsafe local reference")
            elif dest in files:
                graph[path].add(dest)
            elif not any(p.startswith(dest + "/") for p in files):
                errors.append(f"{path}: missing {dest}")
    seen, pending = set(), [MAIN]
    while pending:
        node = pending.pop()
        seen.add(node)
        pending.extend(graph.get(node, set()) - seen)
    for path in sorted(set(files) - seen - {"agents/openai.yaml", "LICENSE", "LICENSE.txt"}):
        warnings.append(f"{path}: not reachable from SKILL.md")
    try:
        graphlib.TopologicalSorter(graph).prepare()
    except graphlib.CycleError as exc:
        warnings.append("Reference cycle: " + " -> ".join(exc.args[1]))
    return dict(ok=not errors, name=name, files=len(files), errors=errors, warnings=warnings)


def collect(root):
    if root.is_symlink() or not root.is_dir():
        raise ValueError("Expected a real Skill directory")
    files = {}
    def fail(exc):
        raise exc
    for folder, dirs, names in os.walk(root, onerror=fail):
        for item in sorted(dirs + names):
            path = Path(folder) / item
            rel = path.relative_to(root).as_posix()
            if path.is_symlink() or EXCLUDE.fullmatch(item):
                raise ValueError(f"{rel}: symlink, cache or private path")
            if item in names:
                if not path.is_file():
                    raise ValueError(f"{rel}: not a regular file")
                files[rel] = path.read_bytes()
    return files


def pack(stream, name, files):
    # Reuse the exact bytes audited above. Never reread the source during packaging.
    with zipfile.ZipFile(stream, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for rel in sorted(files):
            archive.writestr(f"{name}/{rel}", files[rel])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--zip", type=Path)
    args = parser.parse_args()
    report = dict(ok=False, name=None, files=0, errors=[], warnings=[])
    try:
        files = collect(args.path)
        report = audit_files(args.path.resolve().name, files)
        if args.zip and report["ok"]:
            if args.zip.suffix.lower() != ".zip" or args.zip.exists() or args.zip.is_symlink() or args.zip.resolve().is_relative_to(args.path.resolve()):
                raise ValueError("Use a fresh .zip path outside the Skill")
            args.zip.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=args.zip.parent) as tmp:
                archive = Path(tmp) / "skill.zip"
                pack(archive, report["name"], files)
                os.replace(archive, args.zip)
            report["zip"] = str(args.zip)
    except (OSError, ValueError, RuntimeError) as exc:
        report["ok"] = False
        report["errors"].append(str(exc))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
