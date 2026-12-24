#!/usr/bin/env python3
"""Freeze a test plan and release candidate, bind evidence, detect stale reports."""
import argparse
import codecs
import hashlib
import json
import math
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

def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def valid_goal(goal):
    # Numeric intervals are inclusive. Never treat True as 1.
    return (nonempty(goal) or type(goal) is bool or number(goal)
            or (isinstance(goal, list) and len(goal) == 2 and all(map(number, goal))
                and goal[0] <= goal[1]))


def matches(goal, actual):
    if isinstance(goal, list):
        return number(actual) and goal[0] <= actual <= goal[1]
    if number(goal):
        return number(actual) and goal == actual
    return type(goal) is type(actual) and goal == actual


def validate_reference(spec, inputs):
    require(isinstance(spec, dict), "reference 需要对象")
    motion = spec.get("kind") == "motion"
    fields = {"kind", "mode", "source", "checks"} | ({"min_fps", "require_playback"} if motion else set())
    if spec.get("mode") == "transfer":
        fields.update({"base_input", "new_input"})
        require(spec.get("base_input") in inputs and spec.get("new_input") in inputs,
                "迁移须声明原输入与留出输入")
    require(set(spec) == fields and spec["kind"] in ("static", "motion", "io")
            and spec["mode"] in ("calibrate", "transfer") and spec["source"] in inputs,
            "检查参考类型、模式、字段及已锁定来源")
    checks = spec["checks"]
    require(isinstance(checks, dict) and checks and all(nonempty(k) and valid_goal(v)
            for k, v in checks.items()), "请预先声明可测的参考判据")
    if motion:
        require(any(k.endswith("_ms") and (number(v) or isinstance(v, list)) for k,v in checks.items()),
                "动效至少需要一条以 _ms 结尾的事件时间判据")
        require(number(spec["min_fps"]) and spec["min_fps"] > 0
                and type(spec["require_playback"]) is bool and nonempty(checks.get("trigger")),
                "动效须预定采样率、播放要求与触发方式")


def motion_issues(spec, data, files, hashes, used):
    require(isinstance(data, dict) and set(data) == {
        "source", "artifact", "timebase", "alignment", "events", "claim", "playback_log"
    } and nonempty(data["timebase"]) and nonempty(data["alignment"])
            and data["claim"] in ("samples", "continuous"), "动效对照缺少时间或播放说明")
    events = data["events"]
    require(events in files and hashes[events] not in used, "缺少独立事件记录")
    problems = []
    played = []
    for side in ("source", "artifact"):
        track = data[side]
        require(isinstance(track, dict) and set(track) == {"method", "fps", "offset_ms", "speed"}
                and track["method"] in ("samples", "played+samples")
                and number(track["fps"]) and track["fps"] > 0 and number(track["offset_ms"])
                and number(track["speed"]) and track["speed"] > 0, f"{side} 采样或时间参数无效")
        if track["fps"] < spec["min_fps"]:
            problems.append(side + " 采样率不足")
        played.append(track["method"] == "played+samples")
    log = data["playback_log"]
    if any(played):
        if log not in files or hashes[log] in used or hashes[log] == hashes[events]:
            problems.append("缺少独立播放记录")
    elif log is not None:
        problems.append("仅抽样却登记了播放记录")
    if data["claim"] == "continuous" and not all(played):
        problems.append("仅抽样不能声称双侧连续播放")
    if spec["require_playback"] and (not all(played) or data["claim"] != "continuous"):
        problems.append("未满足连续播放要求")
    return problems


def comparison_issues(work, spec, result, hashes, inputs):
    # Compare declared measurements only. This cannot watch a recording or authenticate the reviewer.
    files = result["evidence"]
    path = result.get("comparison")
    if path is None:
        return ["缺少参考对照记录"]
    require(nonempty(path) and path in files, "对照记录未列入证据")
    doc, checksum = read(work, path)
    require(checksum == hashes[path], "读取期间对照记录发生变化")
    motion = spec["kind"] == "motion"
    fields = {"source", "artifact", "observed", "review"} | ({"motion"} if motion else set())
    require(isinstance(doc, dict) and set(doc) == fields and doc["source"] == spec["source"],
            "对照字段或来源与计划不符")
    artifact = doc["artifact"]
    require(artifact in files and hashes[artifact] != checksum, "缺少独立成品证据")
    observed, review = doc["observed"], doc["review"]
    require(isinstance(observed, dict) and set(observed) == set(spec["checks"])
            and all(nonempty(v) or number(v) or type(v) is bool for v in observed.values()),
            "实测项与锁定判据不符或不是有效标量")
    require(isinstance(review, dict) and set(review) == {"basis", "difference", "severity", "retest"}
            and review["basis"] in ("independent-open", "self", "report-only")
            and review["severity"] in ("none", "minor", "blocking")
            and nonempty(review["difference"]) and nonempty(review["retest"]), "复审记录不完整")
    problems = [f"偏离判据 {k}" for k, v in spec["checks"].items() if not matches(v, observed[k])]
    if review["basis"] != "independent-open":
        problems.append("缺少独立打开双方原件的复审")
    if review["severity"] == "blocking":
        problems.append("存在阻断差异")
    if spec["mode"] == "transfer" and inputs[spec["base_input"]] == inputs[spec["new_input"]]:
        problems.append("迁移输入与原输入完全相同")
    if motion:
        problems += motion_issues(spec, doc["motion"], files, hashes, {checksum, hashes[artifact]})
    return problems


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
        require(isinstance(entry, dict) and set(entry) in ({"covers","task","expect"},
                {"covers","task","expect","reference"})
                and nonempty(entry["expect"]) and nonempty(entry["task"]), f"用例不完整 {key}")
        ids = entry["covers"]
        require(isinstance(ids, list) and ids and all(isinstance(k,str) and k in req for k in ids)
                and len(ids)==len(set(ids)), f"用例引用了无效或重复的要求 {key}")
        covered.update(ids)
    require(covered == set(req), "以下要求没有测试 "+str(sorted(set(req)-covered)))
    require(isinstance(inputs,list) and all(map(nonempty,inputs)) and len(set(inputs))==len(inputs),
            "inputs 需要互异的相对文件路径列表")
    for entry in cases.values():
        if "reference" in entry:
            validate_reference(entry["reference"], inputs)
    files = collect(target)
    review = audit_files(target.resolve().name, files)
    require(review["ok"], "静态检查失败 "+str(review["errors"]))
    record = {"schema":1, "plan":checksum, "candidate":{k:digest(v) for k,v in files.items()},
              "inputs":{s:file_hash(work,s,"inputs") for s in inputs}}
    return cases, record, review["warnings"]

def run(action, work, target, require_reference=False):
    require(work.is_dir() and not work.is_symlink(), "请使用实际工作目录")
    w, t = work.resolve(), target.resolve()
    require(not w.is_relative_to(t) and not t.is_relative_to(w), "用两个互不包含的目录存放验收材料和候选")
    cases, snapshot, warnings = plan_and_version(work,target)
    reference_count = sum("reference" in entry for entry in cases.values())
    require(not require_reference or reference_count, "参考任务至少需要一条锁定的 reference 用例")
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
        spec = cases[key].get("reference")
        fields = {"status", "observation", "evidence"}
        if spec and isinstance(r, dict) and "comparison" in r:
            fields.add("comparison")
        require(isinstance(r,dict) and set(r)==fields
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
        elif spec:
            problems = comparison_issues(work, spec, r, evidence, snapshot["inputs"])
            if problems:
                issues[key] = problems
    proof = {"lock":lockhash,"results":r_hash,"evidence":evidence,"unresolved":issues}
    if action=="seal":
        write(work,"proof.json",proof)
    else:
        saved,_=read(work,"proof.json")
        require(proof==saved, "证据、结果或锁定记录已变动，不能沿用旧结论")
    return {"state":"INCOMPLETE" if issues else "COVERED", "cases":len(cases),
            "unresolved":issues,"warnings":warnings,
            "reference_cases":reference_count,
            "scope":("已比较登记的参考判据。" if reference_count else "未核验参考符合度。")
                    + "仅核验记录、数值与文件指纹。实际内容、独立性、播放与用户确认另查。"}, 1 if issues else 0

if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("action",choices=["freeze","seal","check"])
    p.add_argument("target", type=Path)
    p.add_argument("work",type=Path)
    p.add_argument("--reference", action="store_true", help="要求计划中至少有一个参考用例")
    args=p.parse_args()
    try:
        report,rc=run(args.action,args.work,args.target,args.reference)
    except (TypeError, OSError, KeyError, ValueError, RuntimeError, OverflowError) as e:
        report,rc={"state":"INVALID","error":str(e)},2
    print(json.dumps(report,ensure_ascii=False))
    sys.exit(rc)
