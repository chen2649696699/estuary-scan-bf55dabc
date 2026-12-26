# Estuary · 迁片期间的快照分页

**分布式存储 / Feature Implementation / 专家级 / 单题**　·　CPython 3.12　·　Harbor 1.4 格式

一个导出进程读完第一页就退出。接手的进程拿到一个位置字符串，面对的却是新布局。读取同一页期间，区间还可能拆分、合并或退役。旧副本没有立即清空，写入也没有停。要给现有存储引擎增加跨片分页，让最终导出恰好等于第一页开始时的可见数据。

[英文题面](estuary-scan/instruction.md) · [评分及阻断条件](RUBRIC.md) · [参考解说明](DESIGN.md) · [四份原始回答及分数](TRIAL.md) · [四键失败样本](evidence/witness.json) · [权利与来源](RIGHTS.md)

> **发题时只给学习者导出目录。** 完整交付包含答案、试做输出及隐藏测试。用下方第一条命令生成 8 个白名单文件，在目录外保留评分器。使用 Harbor 时，把完整的 `estuary-scan/` 交给编排器，只把题面和 `/app` 暴露给被测模型。

## 三步验收

在本说明所在目录运行。只需标准库，无需密钥。使用临时目录保存导出和复跑结果，交付清单只核对原包。

```sh
OUT=$(mktemp -d)
python3.12 -B verify/export.py "$OUT/learner"
python3.12 -B verify/accept.py
python3.12 -B verify/calibrate.py "$OUT/replay" --only reference hydrogen hydrogenmed
```

第一步生成题面与 Docker 构建目录。第二步从零生成 47 组打分结果，比对逐页明细、模型试做和额外的有限状态实验。它校验已保存的 Harbor 结果，实际启动 Harbor 的命令见下文。第三步把三组有代表性的报告写入 `$OUT/replay/`，便于逐页排查。

## 如何判断结果

| 对照 | 实得分 / 100 | Harbor 奖励 | 读法 |
|---|---:|---:|---|
| 起始工程，接口未实现 | 5 | 0.00 | 仅修改范围项通过，有阻断项 |
| 参考解 | 100 | 1.00 | 每一页与独立逻辑日志一致 |
| Gemini Hydrogen · XHigh | 100 | 1.00 | 原始回答直接提取，未补代码 |
| Gemini Helium · XHigh | 100 | 1.00 | 使用带覆盖标记的堆归并 |
| Gemini Hydrogen · Medium | 85 | 0.00 | 行和游标全部正确，4 个查询超出分片读取预算 |
| Gemini Helium · Medium | 100 | 1.00 | 6 个自带测试识别全部指定错误 |
| 先读全表再切页 | 75 | 0.00 | 结果正确，物理访问超限 |
| 暗中保留旧窗口 | 90 | 0.00 | 访问量正确，旧对象随输入累积 |
| 只写四个基础测试 | 88 | 0.88 | 测试能跑，没有识别六个指定缺陷中的任何一个 |

表中参考解和起始工程还独立执行了 Harbor `oracle` 与 `nop`。其他行由相同的评分器在干净目录中运行。详见 [47 组对照矩阵](evidence/matrix.csv)、[原生复跑命令及输出](evidence/run.txt)、[Harbor 评分器原始输出](evidence/harbor-stdout.txt)、[Harbor 实跑摘录](evidence/harbor.json) 与 [试做方法](TRIAL.md)。

**一个可手算的反例。** 从 8 个键中先取 `A1 B1`。随后插入两键、删除两键、更新两值并迁移副本。按新表偏移量续读会再导出一个 `B1`，只记末键会漏掉 `C1`。按最初版本续读的尾部是 `C1 D1 E1 F1 G1 I1`。七个断点分别错了 7、7、0 次。[21 行实测](evidence/cuts.csv) 可用 `python3.12 -B verify/cuts.py` 重建。

## 原生运行与参考补丁

下列命令在仓库根目录执行，适合检查随附的、已经审阅过的程序。对来源不明的提交，请在隔离容器内评分。评分器中的源码规则并非操作系统级安全边界。

```sh
T="$PWD/estuary-scan"
D=$(mktemp -d)
cp -R "$T/environment/worktree" "$D/work"
sh "$T/solution/solve.sh" "$D/work"
(cd "$D/work" && python3.12 -B -m unittest -v test_store test_paging && python3.12 -B demo.py)
python3.12 -I -S -B "$T/tests/grade.py" "$D/work" "$D/log"
cat "$D/log/reward.txt"
```

示例应输出版本 3 的 `a=A`，再输出版本 3 的 `c=C` 并结束。`test_store` 4 项加 `test_paging` 13 项全部通过。希望审查差异时，可在未修改的起始目录应用 [reference.patch](reference.patch)。它和 `solve.sh` 是两种等价的安装方式，只需选择一种。

```sh
D=$(mktemp -d)
cp -R estuary-scan/environment/worktree "$D/work"
PATCH="$PWD/reference.patch"
(cd "$D/work" && git apply --check "$PATCH" && git apply "$PATCH")
cmp "$D/work/estuary/paging.py" estuary-scan/solution/paging.py
cmp "$D/work/test_paging.py" estuary-scan/solution/test_paging.py
```

## Docker 与 Harbor

首次构建需要取得 Dockerfile 固定摘要的 Python 官方基础镜像。Harbor 的 Docker 后端可能另取自己的网络控制镜像。镜像和工具就绪后，题目代码、参考解、测试和试做重放均不需要网络。完整复跑命令以 Linux 或启用文件共享的 Docker Desktop 为例。

```sh
docker build -t estuary-eval:local estuary-scan/environment
docker run --rm --network none --read-only --cap-drop=ALL --security-opt no-new-privileges \
  --user 65534:65534 --pids-limit 80 --cpus 1 --memory 700m \
  --tmpfs /tmp:rw,nosuid,nodev,size=128m \
  --mount "type=bind,src=$PWD,dst=/kit,readonly" -w /kit \
  estuary-eval:local python -B verify/accept.py
```

以上是买方自验容器，挂载了整个交付包。不要把这个容器作为学习者环境。学习者只需从 `$OUT/learner/environment` 构建，不挂载 `/kit`。挂载内容需允许容器内普通用户读取。

已在 Linux amd64、Harbor 0.31.0、Docker Engine 29.1.3、Compose 2.40.3 上验证。已装 Harbor 时直接运行以下命令，未安装时可在独立 Python 3.12 虚拟环境中安装 `harbor==0.31.0`。`--jobs-dir` 指向交付目录外的日志目录。

```sh
D=$(mktemp -d)
harbor run -p "$PWD/estuary-scan" -a oracle -n 1 --jobs-dir "$D" --job-name estuary-oracle --delete -q
harbor run -p "$PWD/estuary-scan" -a nop -n 1 --jobs-dir "$D" --job-name estuary-nop --delete -q
```

## 交付索引

- `estuary-scan/environment/worktree/` 提供三片存储、旧点查及有界窗口 API、计数器、起始接口、迁移示例和回归测试。
- `estuary-scan/tests/` 含逻辑日志判定、事件与布局、读取预算、进程交接、寿命探针和变异测试。`estuary-scan/solution/` 含参考实现及完整测试。
- `verify/` 可重建模型输入、从每份原文中提取两份源码、生成反例、校验交付和复跑评分。`evidence/` 留存原始试做及结构化结果。
- [sources.csv](sources.csv) 逐文件列明大小、SHA-256、来源与用途。外部工具和许可单列在 [dependencies.csv](dependencies.csv)。原始清单不包含自身，也不包含运行时产生的缓存。
