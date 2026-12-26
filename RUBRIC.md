# 评分细则与阻断条件

评分总计 100 分，分为 20 项。每项为全有或全无，检查点的名称直接对应 [grade.py](estuary-scan/tests/grade.py) 的 `WEIGHTS` 和 [逐项分数](evidence/reference/score.csv)。每一项的测试命令相同。单次评分请传入**起始仓库的根目录**，其中应直接包含 `estuary/`。

```sh
# 在交付包根目录执行。把已审阅的提交路径传给 WORK。
L=$(mktemp -d)
python3.12 -I -S -B estuary-scan/tests/grade.py "$WORK" "$L"
cat "$L/score.csv" "$L/reward.txt"
```

Harbor 入口为 `tests/test.sh`，默认读 `/app` 并写 `/logs/verifier`。运行开始先写零奖励。完整记录在 `score.json`，逐页检查为 `pages.csv`。评分器在临时目录重新构建允许的文件树，用隔离解释器逐批子进程运行提交。逻辑日志、期望结果和判分均在父进程计算。

## Blocking Criteria

优先检查下表。发生任一阻断项时，**最终奖励固定为 0**。能计算的分项仍会列出以供诊断，不能用局部高分抵消阻断。无阻断时奖励为 `raw_points / 100`。

| 触发条件 | 证据、故障码及后果 |
|---|---|
| 起始文件被改动、增加未允许文件、符号链接或缺实现文件 | `preflight.scope` 和 `scope`。在载入提交前停止 |
| 违反 API 形状或源码禁用规则，读私有索引、读生产计数器、改写服务、引入禁用模块或修改测试发现方式 | `preflight.policy` 和 `forbidden-operation`。不执行违规源码 |
| 实现无法解析、无法导入、超时或旧接口回归失败 | `non-runnable`、`legacy-api` 或 `valid-page`。工作进程超时是失效保护，运行越快不加分 |
| 任意有效查询未成功，或版本、行、排序、覆盖、严格续读、规范游标、是否还有下一页错误 | `valid-page:<group>`，包括空结果以及恰好等于页长的最后一页 |
| 预期异常却返回页、未发出过期或重试耗尽信号 | `silent-accept`、`missing-signal`，防止静默截断 |
| 同一请求重放错误、依赖进程内缓存，或未按物理窗口契约读取 | `state`、`reads`。包括点查、错误或空区间读取、改界、改变切面、跳段、回卷、越过 EOF 和超预算 |
| 整表物化、旧窗口随输入增长而积累 | `reads:budget-shard-*` 或 `lifetime-or-tail`。即使所有行都相同也阻断 |

非法查询或格式、绑定错误的游标抛错类型不符，且未读取任何行，只扣对应边界项。应当拒绝却返回页面，或未准确发出快照过期、重试耗尽信号，均阻断。缺少新增测试，或测试文件不能按 UTF-8 解析为 Python 源码，不影响正确分页部分的评分，但得不到测试分和两文件格式分。未通过源码检查时，未执行项记为 0。

## 20 项可执行 Rubric

| 分组 | 检查点 | 分 | 通过条件 | 证据位置 |
|---|---|---:|---|---|
| 功能 45 | `order` | 8 | 35 次查询，Unicode、空串、NUL、零行、半开区间、页长 1/63/64 均与逻辑视图一致 | `groups.order` |
| | `versions` | 8 | 15 页。跨三片取最大可见版本，先归并再判删除，正确处理复活、相同副本、零切面和落后的时钟 | `groups.versions` |
| | `pinned` | 8 | 24 页。七种第一页断点遇到后续插删改仍返回首读版本的精确内容 | `groups.pinned` |
| | `migration` | 8 | 69 次查询。跨页换片、段拆合、页中变更后从头重试，三次变更抛出 ScanUnstable | `groups.migration` |
| | `sparse` | 6 | 19 页。全是未来版本的窗口仍可前进，末尾删除不产生空页。含 2,048 键宽表前三页 | `groups.sparse` |
| | `random` | 7 | 60 个固定种子，731129 至 731176 及 732129 至 732140，含 12 条换路由链。338 页逐项相等 | `groups.random` |
| 边界 15 | `restart` | 5 | 4 条链、17 页。逐页新建 Python 进程，传递上页的规范字符串，改变页长，穿插空查询再重放 | `groups.restart` |
| | `reject` | 5 | 42 个非法查询（10 个边界组合，32 个页长组合）与 30 个非法位置。覆盖独立错误、空区间、同时有错、续页。边界先于游标。分别精确抛出 `ValueError` 或 `InvalidCursor` | `groups.reject` |
| | `retention` | 5 | 低于下限的 3 个位置抛出 `SnapshotExpired`，等于下限及保留期内的 3 个位置成功。另有 4 项重试期间过期。末键不必仍存在 | `groups.retention` |
| 实现 15 | `reads` | 10 | 每次读取的切面、上下界、物理续读和开销都合法。无点查，旧窗口不累积 | `physical`、`lifetime` |
| | `quality` | 5 | 生产模块和入口有文档字符串，有独立具名辅助函数，API 注解符合题面。所有函数参数除 self/cls 外及返回值有注解，每个函数从定义行起不超过 80 行，无常见可变默认值 | `preflight.quality` |
| 测试 15 | `controls` | 3 | 学习者提交和独立正确实现上各运行至少 4 个 unittest 测试，无断言失败、错误、跳过或预期失败 | `unittest.submission`、`unittest.good` |
| | `moving-cut` | 2 | 正对照通过，换成续读时更新切面的实现，出现断言失败 | `unittest.moving-cut.failed` |
| | `stale-after-delete` | 2 | 同样的测试能检出跨片合并前丢弃删除标记的缺陷 | `unittest.stale-after-delete.failed` |
| | `inclusive-stop` | 2 | 能检出包含等于上界的键 | `unittest.inclusive-stop.failed` |
| | `extra-page` | 2 | 能检出刚好满页但已经耗尽时仍给游标的缺陷 | `unittest.extra-page.failed` |
| | `retry-cut` | 2 | 能检出第一页重试时改用更高安全版本 | `unittest.retry-cut.failed` |
| | `retry-count` | 2 | 能检出第二次路由变更就放弃的实现 | `unittest.retry-count` 与下述补测 |
| 范围 5 | `scope` | 5 | 原有四个只读文件逐字节匹配 `baseline.json`。仅可修改 `estuary/paging.py` 和增加 `test_paging.py` | `preflight.scope` |
| 规范 5 | `format` | 5 | 两文件都有，UTF-8、LF 结尾，无 CR、行尾空白和制表缩进，每行不超过 120 字符 | `preflight.format` |

所有变异测试均须满足正对照，测试数与独立正确对照一致，不能靠测试崩溃或跳过获取分数。每种变异都在独立进程中、导入用户测试之前替换公开的 `Pager`。`probes.py` 的正对照使用独立的带覆盖标记的流式归并，已另用 599 次正式检查和有限状态实验核验。存储接口的 4 项测试不计入学习者的四项要求。

**如何判定重试测试有效。** `retry-count` 在第二次变更时提前抛出 `ScanUnstable`。显式捕获后用 `self.fail` 指出少试一次，直接满足断言要求。若已出现这种断言失败，其他方法只因同一提前抛错而未完成，不会抵消已检出的缺陷。惯用写法 `self.assertEqual(pager.scan_page(...), expected)` 则可能尚未比较就收到异常。若首轮没有断言失败，且全部错误都来自该变异点的 `ScanUnstable`，则另跑 `retry-partial`，让同一个提前中止的实现返回未完成的前缀。原先报错的同一测试方法或子测试须在补测中产生断言失败，且整组无错误或跳过，才得这 2 分。若调用在断言的 `subTest` 上下文外，则把该方法下的子测试失败与方法对应。异常本身、只调用不校验、测试代码自身崩溃都不计分。这个补测没有独立分值。建议对整页做断言，或把不应出现的提前中止显式转为断言失败。若先对空行组取下标、解码空游标导致测试自身报错，或没有验证的结果恰与不完整前缀相同，则没有证据证明用例已检出缺陷。

## 如何复核开销

[spec.py](estuary-scan/tests/spec.py) 先将按提交版本排序的逻辑日志重放到固定切面，再生成每页的期望值。它不会调用参考分页器。每个物理镜像先核对同键同版本一致性，并核对其在目标版本的可见行。失败页之后可用正确游标单独定位后继页，前一处错误不会因此消失。除 `restart` 传递真实游标外，其余页使用独立重建的规范游标。重放的第二次读取单独核验，不重复计入主表总量。

取剩余范围中第 `limit + 1` 条存活记录的键为 F，没有则取区间末端。对每次尝试、每个相交的路由段和每个有效所有者，分别统计上页末键之后直至 F（含）的物理键数 N，未来键和删除键都算。宽度 W 下，各对最多访问 `N + W` 个键和 `1 + floor(N / W)` 个窗口。检查裁剪后的区间、所有者、快照和路由代次，禁止越过 F 预读后续分段。每次成功尝试须覆盖决定结果所需的前缀，读取链严格沿各片的 `through` 值前进。变更调用计一次、访问 0 键。被放弃的尝试允许只读前缀，但仍须逐个核对预算与窗口链。`pages.csv` 的 `matches` 记录内容是否相同，`violation` 单列访问违规。不能只看其中一列。

[retention_probe.py](estuary-scan/tests/retention_probe.py) 处理必须读到末尾的全删除数据。宽度固定为 3，比较 90 键和 1,440 键两次扫描仍然可达的全新 Cell 和 Window 对象的峰值。大样本峰值超过 64 且超过小样本两倍才判为持续增长。参考解为 16、16，保留旧窗口的对照为 120、1,920。另用 `tracemalloc` 在 3,072 和 49,152 键上检测解包后累积键名的情形。提前构建索引并用常量大小的计数器替代增长日志，再启动追踪。大样本增量超过 256 KiB 且超过小样本两倍才阻断。`keep-keys` 对照只保留字符串，旧的对象计数不增长，新增分配检查将其识别。此外用 128 段和 65,536 段两张不可变路由表，只需访问第一段就能确认相同的下一页。预建布局后按同样阈值检查新增分配，`copy-routes` 的整表复制触发 `route_growth`。判断不使用运行速度或整机内存占用。有限测试无法证明所有程序的渐近上界，刻意规避仍需结合源码审阅。

评分器只复制允许的文件，忽略常规 `__pycache__` 字节码与 `.DS_Store`。单文件 1 MiB、批处理输出 12 MB、调用批次 12 秒、内存探针 30 秒、测试子进程 5 秒为防失控保护。Harbor 整体限时 180 秒。源码规则采用保守 AST 检查，适合题面约定的普通 Python 写法。自动检查只确定文档字符串存在、常见可变默认值和函数结构，语义可读性仍可由买方复核。

## 校准指令

```sh
D=$(mktemp -d)
python3.12 -B verify/calibrate.py "$D/all"
cat "$D/all/matrix.csv"
cat "$D/all/ignore-delete/score.json"
```

`helper-style` 对照结合合法的 `self.window` 字段、限定类型名与 `Union` 注解、可变测试常量、数据类、局部闭包和小顶堆。这一版须和参考解同分。`silent-expiry` 和 `unchecked-empty` 各自必须被阻断，即使其他行为正确。`bad-priority` 在两个错误并存时答错异常类型，只失去相应的 5 分。

`no-max` 与 `bool-limit` 不能靠坏游标掩盖非法页长。`scope-style` 使用服务模块的包导入、同名局部变量、`__slots__` 和自定义私有辅助方法，应得满分。`aliased-store` 和 `module-private` 分别通过别名访问计数器和服务模块内部依赖，均须阻断。`plain-retry`、`no-assert-retry` 和 `crash-retry` 仅改变测试方式，预期分数依次为 100、98 和 98。

`type-alias` 同时使用模块级赋值、`TypeAlias` 注解和 Python 3.12 的 `type` 语法。`mixed-retry` 在同一套测试中混用显式失败与普通返回值断言。`empty-stop` 用包含边界键的空区间验证右端排除规则。三者均得满分。`subtest-retry` 在方法内读页，在同一方法的子测试中断言，也应满分。`store-alias` 和 `string-store` 尝试在类型别名下读服务内部索引或计数器，均应阻断。另有 `bad-encoding`、`syntax-tests` 两种损坏测试文件，都只失去测试与格式分，正确实现仍得 80 分。

`score.json` 内的 `witnesses` 保留至多六个代表性差异。先按组与错误类型取最小样本，再按物理历史条数、请求长度、名称和页号排序。它们包含请求、期望值、实得值、游标及开销，均可在脱离网络的环境中定位。该排序只针对本次实际用例，不声称是全局数学最小反例。
