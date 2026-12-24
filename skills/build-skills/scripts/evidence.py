#!/usr/bin/env python3
"""Freeze a test plan and release candidate, bind evidence, detect stale reports."""
import argparse
import codecs
import hashlib
import json
import re
import sys
from pathlib import Path

sys.dont_write_bytecode = True
from audit import audit_files, collect  # sibling file, never import the candidate

def require(ok, message):
    if not ok:
        raise ValueError(message)

def digest(data):
    return hashlib.sha256(data).hexdigest()

def nonempty(value):
    return isinstance(value, str) and bool(value.strip())

def unique(pairs):
    item = dict(pairs)
    require(len(item) == len(pairs), "JSON 字段重复")
    return item

def read(work, name):
    f = work/name
    require(not f.is_symlink() and f.is_file(), f"缺少常规文件 {name}")
    data = f.read_bytes()
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique), digest(data)

def write(work, name, data):
    with (work/name).open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, sort_keys=True)

def file_hash(work, s, prefix):
    require(nonempty(s) and s.startswith(prefix + "/") and "\\" not in s
            and ":" not in s and all(c not in ("", ".", "..") for c in s.split("/")),
            f"只接受 {prefix}/ 下的相对文件路径")
    f = work
    for part in s.split("/"):
        f = f / part
        require(not f.is_symlink(), f"证据路径含链接 {s}")
    require(f.is_file() and f.stat().st_size > 0, f"缺少文件或内容为空 {s}")
    h = hashlib.sha256()
    probe = codecs.getincrementaldecoder("utf-8-sig")(errors="replace")
    with f.open("rb") as src:
        for chunk in iter(lambda: src.read(131072), b""):
            h.update(chunk)
            if probe and probe.decode(chunk).strip():
                probe = None
    require(not probe or probe.decode(b"", final=True).strip(), f"只有空白 {s}")
    return h.hexdigest()

def plan_and_version(work, target):
    plan, checksum = read(work, "plan.json")
    require(isinstance(plan, dict) and set(plan) in ({"requirements","cases"},
            {"requirements","cases","inputs"}), "plan.json 字段不符")
    req, cases, inputs = plan["requirements"], plan["cases"], plan.get("inputs", [])
    for block in (req, cases):
        require(isinstance(block, dict) and block and all(re.fullmatch(r"[A-Za-z0-9_-]{1,60}", k)
                for k in block), "要求与用例须按唯一短 ID 建立非空对象")
    require(all(map(nonempty, req.values())), "要求内容不能为空")
    covered = set()
    for key, entry in cases.items():
        require(isinstance(entry, dict) and set(entry) == {"covers","task","expect"}
                and nonempty(entry["expect"]) and nonempty(entry["task"]), f"用例不完整 {key}")
        ids = entry["covers"]
        require(isinstance(ids, list) and ids and all(isinstance(k,str) and k in req for k in ids)
                and len(ids)==len(set(ids)), f"用例引用了无效或重复的要求 {key}")
        covered.update(ids)
    require(covered == set(req), "以下要求没有测试 "+str(sorted(set(req)-covered)))
    require(isinstance(inputs,list) and all(map(nonempty,inputs)) and len(set(inputs))==len(inputs),
            "inputs 需要互异的相对文件路径列表")
    files = collect(target)
    review = audit_files(target.resolve().name, files)
    require(review["ok"], "静态检查失败 "+str(review["errors"]))
    record = {"schema":1, "plan":checksum, "candidate":{k:digest(v) for k,v in files.items()},
              "inputs":{s:file_hash(work,s,"inputs") for s in inputs}}
    return cases, record, review["warnings"]

def run(action, work, target):
    require(work.is_dir() and not work.is_symlink(), "请使用实际工作目录")
    w, t = work.resolve(), target.resolve()
    require(not w.is_relative_to(t) and not t.is_relative_to(w), "用两个互不包含的目录存放验收材料和候选")
    cases, snapshot, warnings = plan_and_version(work,target)
    if action == "freeze":
        require(not any((work/k).exists() for k in ("results.json","proof.json")), "请用独立的新轮次")
        write(work, "lock.json", snapshot)
        return {"state":"FROZEN","cases":len(cases),"warnings":warnings}, 0
    prev, lockhash = read(work,"lock.json")
    for k in snapshot:
        require(isinstance(prev,dict) and prev.get(k)==snapshot[k], f"{k} 已变化，请另开轮次重新核验")
    require(prev==snapshot, "锁定记录字段异常")
    results, r_hash = read(work,"results.json")
    require(isinstance(results,dict) and set(results)<=set(cases),"出现计划外的用例")
    evidence, issues = {}, {}
    for key in cases:
        if key not in results:
            issues[key]="NOT_CHECKED"
            continue
        r=results[key]
        require(isinstance(r,dict) and set(r)=={"status","observation","evidence"}
                and nonempty(r["observation"]), f"{key} 缺少观察记录或格式有误")
        status = r["status"]
        require(status in ("PASS","FAIL","BLOCKED","NOT_CHECKED","NA"),f"{key} 状态无效")
        names = r["evidence"]
        require(isinstance(names,list),f"{key} 证据需要文件列表")
        require(status != "PASS" or names, f"{key} 通过项缺证据")
        for path in names:
            evidence[path] = file_hash(work,path,"evidence")
        if status != "PASS":
            issues[key]=status
    proof = {"lock":lockhash,"results":r_hash,"evidence":evidence,"unresolved":issues}
    if action=="seal":
        write(work,"proof.json",proof)
    else:
        saved,_=read(work,"proof.json")
        require(proof==saved, "证据、结果或锁定记录已变动，不能沿用旧结论")
    return {"state":"INCOMPLETE" if issues else "COVERED", "cases":len(cases),
            "unresolved":issues,"warnings":warnings,
            "scope":"仅核验登记覆盖和文件指纹。语义正确性、独立性及用户确认另查。"}, 1 if issues else 0

if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=["freeze","seal","check"])
    p.add_argument("target", type=Path)
    p.add_argument("work",type=Path)
    args=p.parse_args()
    try:
        report,rc=run(args.action,args.work,args.target)
    except (TypeError, OSError, KeyError, ValueError, RuntimeError, OverflowError) as e:
        report,rc={"state":"INVALID","error":str(e)},2
    print(json.dumps(report,ensure_ascii=False))
    sys.exit(rc)
