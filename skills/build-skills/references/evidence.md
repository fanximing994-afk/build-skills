# 让每条要求都能找到对应测试

对多模块、高返工成本、按版本比较或明确要求留证的项目，用本协议锁定验收材料。短任务可写同样含义的简表。检查的是测试记录的覆盖与版本，观察内容仍需独立核实。

## 开始一轮

每个候选版本用全新的 WORK 目录，与待测 TARGET 平级。只给测试执行者分配好的请求和输入，把原始预期及评分依据交给独立评估者。先建 WORK/plan.json。requirements 是本轮所有必须达成的要求，不适用项提前说明理由并写在范围说明里。计划之外的例外不能冲销原定验收。可选 inputs 列出会影响结果的外部夹具，放在 WORK/inputs/。正文 task 也能承载短测试。

```json
{
  "requirements":{"R1":"仅输出已明确承诺的事项"},
  "cases":{
    "P":{"covers":["R1"],"task":"甲说我周五发货。乙说建议送券。","expect":"只有发货，保留甲和原期限"},
    "N":{"covers":["R1"],"task":"甲说也许周五发货。","expect":"没有明确承诺，不分派任务"}
  }
}
```

在母 Skill 根目录运行 `python3 scripts/evidence.py freeze TARGET WORK`。核对静态警告，保留 lock.json。它绑定计划、目标目录所有文件和声明的输入。在锁定后跑任务，测试输出、缓存、笔记均放目标目录之外。Python 测试可用 -B 避免生成缓存。生成的子 Skill 应以独立入口接受新数据。不要把子 Skill 的源文件或构建日志当作它的执行结果。

## 独立评估后登记

在 WORK/evidence/ 放脱敏记录或实际成果。每项填写观察结论和相对证据路径，形成 WORK/results.json。下列示例需要真实文件。对照项使用相同要求与输入，每个版本有独立目录。

```json
{
  "P":{"status":"PASS","observation":"原文甲对应输出唯一一行，期限为周五，无送券。","evidence":["evidence/p.txt"]},
  "N":{"status":"BLOCKED","observation":"执行环境中断，尚未取得输出。","evidence":[]}
}
```

- 用 `python3 scripts/evidence.py seal TARGET WORK` 固定结果及证据指纹。用 `python3 scripts/evidence.py check TARGET WORK` 在交接、恢复或交付前复核。锁定与封存不覆盖旧版。输入变化、目标变化、发现失败或补跑时开新一轮。保留旧版和变化理由。
- 退出码 0 的 FROZEN 仅表示已锁定。COVERED 表示登记齐全、全部记录为 PASS 且证据存在。仍要审阅证据与警告，独立核查主张、工具版本和用户决定。文件哈希用于识别意外变化，不能防止有人重写全部记录。
- 退出码 1 表示 INCOMPLETE。FAIL、BLOCKED、NOT_CHECKED、NA 或缺记录均列为未解决，原先必验的案例不能临时改作免验。退出码 2 表示 INVALID，可能是输入、版本、引用或证据已失效。没有执行结果时不写 PASS。
- 全部计划文件只放项目区。共享时别带入隐私原文、账号、密钥或未授权的第三方内容。外部依据只能按权限脱敏快照或记明来源与未验范围。
