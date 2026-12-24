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

## 有参考要求时启用对照检查

按[参考对照与复验](comparison.md)逐项取证。先固定用户要求和原始判据，再用下方协议锁定候选。对每个参考案例添加 `reference`，单独的功能用例仍可使用原格式。三个命令都加 `--reference`（例如 `python3 scripts/evidence.py freeze TARGET WORK --reference`），以拦下整份计划漏写参考案例的错误。每个已声明的参考案例始终检查，即使调用者漏传开关。旧计划仍可核验原有记录，`reference_cases` 为 0 时不得据此声称符合参考。

**一、在 plan.json 的 cases 中扩展单条用例。** 将原件放在 inputs/，并在计划顶层的 inputs 数组中声明下列 source 路径。同步保存可回查的来源、观察条件和容差依据。若原件无法取得，不得用空文件或说明冒充原件。在项目记录中标记 BLOCKED。原件尚不可用时不要用伪造的来源锁定该案。其余可测部分另行检查，保留草稿，待具备证据再开新一轮。

```json
{
  "covers":["R1"], "task":"在同一画幅显示场次", "expect":"时刻居中，底色保持浅色",
  "reference":{
    "kind":"static", "mode":"calibrate", "source":"inputs/card.png",
    "checks":{"canvas":"light","center_x":[0.48,0.52]}
  }
}
```

- kind 选 static、motion 或 io。checks 的键对应已冻结的区域、事件或输出项。字符串、布尔与数值按值匹配，两个有序有限数字组成的数组表示闭区间。只填写明确承诺验证的特征，不能只写“运行成功”。
- mode 选 calibrate 或 transfer。迁移时在 reference 内另填 base_input、new_input 两个路径，均须列入 inputs。原输入与新输入的字节完全相同会被拦下。不同字节不能证明换了主题，仍要核对业务内容。

**二、在 results.json 的对应结果中指定 comparison 记录。** 例如以下为一项故意误报的反例。成品、对照记录和所有被引用的事件或播放记录都要逐一列入本例 evidence。

```json
{
  "status":"PASS","observation":"按钮工作正常",
  "evidence":["evidence/card.png","evidence/card.json"],
  "comparison":"evidence/card.json"
}
```

**三、把双方定位和测量写入对照记录。** 下面的 card.json 会使前面的 PASS 被拦下。修正成品后重新冻结、复审并封存。不得事后放宽判据。

```json
{
  "source":"inputs/card.png","artifact":"evidence/card.png",
  "observed":{"canvas":"dark","center_x":0.21},
  "review":{"basis":"independent-open","difference":"底色反转，时刻偏左",
            "severity":"blocking","retest":"重开两侧仍有偏差，待修复"}
}
```

observed 须逐项提供标量实测值。basis 取 independent-open、self 或 report-only，仅独立打开双方实际产物可填第一项。severity 取 none、minor 或 blocking。difference 记录关键定位和偏差，retest 写复查动作和结果。未核实项用非 PASS 状态，可省略 comparison。任何口头或文字结论不得超出证据。

**动效增加时间线。** 在 reference 内加正数 min_fps 和布尔值 require_playback。checks 须含字符串 trigger 和至少一个以 _ms 结尾的数值或范围，例如 `{"trigger":"automatic","enter_ms":[90,110]}`。在对照记录内增加以下 motion 对象。示例数据仅表示抽样，不证明连续播放。

```json
{
  "source":{"method":"samples","fps":60,"offset_ms":0,"speed":1},
  "artifact":{"method":"samples","fps":60,"offset_ms":40,"speed":1},
  "timebase":"从各自触发时刻计毫秒","alignment":"成品录制晚起 40 ms，按同一触发点对齐",
  "events":"evidence/events.csv","claim":"samples","playback_log":null
}
```

fps 是实际采样率，不能填播放器标称帧率。保留两侧事件、原始与校准时间、帧号、速度和误差。只有实际连续播放并抽样的一侧才可填 played+samples，同时提供单独的 playback_log 文件路径。两侧均满足时才能声明 continuous。要求播放却只有抽帧、记录缺失、采样率不足或关键差异超限均不得放行。

**读结果。** 不满足判据或缺少必要复审时返回 INCOMPLETE，详见 unresolved。字段错误或证据失效返回 INVALID。脚本只检查声明的范围、实测值与文件一致性，不能读取画面含义、确认实际播放、鉴定审查人身份或判断题材是否真正改变。即便 COVERED，仍需人工或独立执行者对照原件复核，才能决定是否封装。
