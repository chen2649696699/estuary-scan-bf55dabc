# 同一题面，四次独立试做

**三次满分，一次因读取超量而阻断。** 四份回答都能交回正确的逻辑行。一个实现为了找到下一条记录，在不可能影响结果的分片上提前取了第二个窗口。仅检查输出行无法发现这一问题。

| 2026-12-26 UTC | Antigravity CLI 初始化标识 | 原始分 | 奖励 | 直接证据 |
|---|---|---:|---:|---|
| 14:38:31 | `gemini-4-hydrogen-xhigh` | 100 | 1.00 | [标识](evidence/model/hydrogen/metadata.json) · [回答](evidence/model/hydrogen/response.txt) · [逐项](evidence/model/hydrogen/score.csv) · [完整记录](evidence/model/hydrogen/score.json) |
| 14:38:56 | `gemini-helium-xhigh` | 100 | 1.00 | [标识](evidence/model/helium/metadata.json) · [回答](evidence/model/helium/response.txt) · [逐项](evidence/model/helium/score.csv) · [完整记录](evidence/model/helium/score.json) |
| 14:45:32 | `gemini-4-hydrogen-medium` | 85 | 0.00 | [标识](evidence/model/hydrogenmed/metadata.json) · [回答](evidence/model/hydrogenmed/response.txt) · [逐项](evidence/model/hydrogenmed/score.csv) · [完整记录](evidence/model/hydrogenmed/score.json) |
| 14:45:41 | `gemini-helium-medium` | 100 | 1.00 | [标识](evidence/model/heliummed/metadata.json) · [回答](evidence/model/heliummed/response.txt) · [逐项](evidence/model/heliummed/score.csv) · [完整记录](evidence/model/heliummed/score.json) |

## 试做方法

题面和起始环境定稿后，用 `verify/build_prompt.py` 生成[同一份输入](evidence/model/input.txt)，包含答题格式、英文题面和起始目录的 5 个文件。21,714 字节，SHA-256 为 `fb96425412b126e22715ed0de7ca136d17783824a04006829bcc479608d554b6`。没有答案、隐藏测试、审核意见、先期实验或其他模型输出。早期静态布局原型的试做成绩未用于本表。

通过 Antigravity CLI 1.6.4 在新的空目录中启动独立进程和会话。先按 XHigh 各试一次，再以相同输入和评分器补充一对 Medium 对照。每个组合仅一份回答，未重抽或给出修复反馈。每次调用均显式传入 `--model`、`--effort`、`--no-server`、`--sandbox`、`--disable-slash-commands`、`--output-format stream-json`、`--print-timeout 25m` 和 `--print`，以输入文件的完整 UTF-8 文本为提示。

CLI 的 `init.model` 与请求的标识逐次匹配。四次终态均为 SUCCESS，`num_turns` 为 1，事件类型仅含用户输入和模型回答。`metadata.json` 保留这些实测字段和本地计时、字节数及摘要，未保存账号、主机路径、会话 ID 或内部推理。标识来自客户端返回值，不能替代供应商签名的底层模型版本证明。每份 `response.txt` 原样保存 `result.response` 的 UTF-8 文本。提取器只取两个 Python 围栏的内部字节，不修复排版或逻辑。

首次执行前检查了源码和导入范围。首次评分在普通用户、只读根目录、无网络的 Linux 容器内完成，再用相同规则在原生 CPython 3.12.16 上复跑。这四个观测仅刻画本任务和相应配置，不用来估计整体通过率、推理档位的因果效应或模型排名。

## 可复现的四键反例

[Hydrogen Medium 的逐页结果](evidence/model/hydrogenmed/pages.csv) 中，`future-tail-0` 第 0 页、`two-unknown-heads` 第 0 和 1 页、`seed-731137` 第 1 页超预算。其 599 个主查询的内容均匹配。它用了 4,079 次窗口调用，检查 9,311 个物理键。参考解分别为 4,074 和 9,304。第 121 行测试代码长 127 字符失去 5 分。访问违规扣 10 分且触发阻断，得分 85，最终奖励为零。

四份回答均按交付版评分器重新评分，原文未改。复核中补充了页长和内存检查，以及提前终止重试的补测。早期仅有抛异常的变异时，Hydrogen Medium 的测试未执行到行内容断言，原始分为 83。改用提前返回部分页的同类变异补测，同一方法出现真正的断言失败，因此按[统一规则](RUBRIC.md)计回 2 分。另三份回答的分数和四份回答的最终奖励均未变化。

把相同问题缩减到宽度 1、切面 1、页长 1。片 0 有 `a@1=A` 和 `b@1=B`，片 1 有 `y@2=Y` 和 `z@2=Z`，片 2 为空。扫描区间为 `["", None)`，可从第一页或从下列规范游标开始。

```text
incoming   e1.WyJ4IiwxLCIiLG51bGwsIjAiXQ==
outgoing   e1.WyJ4IiwxLCIiLG51bGwsImEiXQ==
```

返回的唯一行均为 `a=A`，也都发出了正确游标。下一条存活记录为 b，片 1 中不大于 b 的物理键数 N 为 0，允许一次访问。查过 y 后，足以排除片 1 对 a 和 b 的影响。模型代码在当前没有可见候选键时同时推进两个未结束的片，又检查了 z。实际访问两次。[两种入站位置的完整日志](evidence/witness.json) 显示多出的唯一读操作。对这四个键的 15 个真子集逐一复跑均不再触发该问题。此处只主张在这组键上不可再删减。

## 从原文复跑

在完整交付包根目录执行，不发起新的模型调用。复跑会验证本次回答的字节与得分，不要求在线推理再次生成相同结果。

```sh
D=$(mktemp -d)
python3.12 -B verify/build_prompt.py > "$D/input.txt"
cmp "$D/input.txt" evidence/model/input.txt
for label in hydrogen helium hydrogenmed heliummed; do
  python3.12 -B verify/extract.py "$D/$label" "$label"
  python3.12 -I -S -B estuary-scan/tests/grade.py "$D/$label" "$D/$label-report"
  cmp "$D/$label-report/score.json" "evidence/model/$label/score.json"
  cmp "$D/$label-report/pages.csv" "evidence/model/$label/pages.csv"
done
python3.12 -B verify/witness.py > "$D/witness.json"
cmp "$D/witness.json" evidence/witness.json
```

## 补充实验

`python3.12 -B verify/stress.py` 使用独立手工标注的状态表。三个键分别选择 8 种历史，覆盖未来写、空值、删除、旧副本、复活、重叠和本片多个版本。再遍历三种窗口宽度、三种片号轮换和两种初始页长，共 `8³ × 3 × 3 × 2 = 9,216` 次扫描。翻页时迁移数据并加入新版本。

参考解、独立正确实现与四次试做分别执行 12,096 个请求，这个三键子集上均没有逻辑或开销错误。[结果](evidence/stress.json) 与四键反例相互补充。它不覆盖所有可能的输入，也不改变正式分数。
