# LensPy 0.1.0a7：顺序 Async Patch

下面的原始功能、124 项测试与 Windows 微基准记录对应首次推送的 `79a25d9`。推送后的描述边界修复、许可/issue 模板及真实 FastAPI 项目对比见 [a7 审阅](review-0.1.0a7.md)。本页旧表中的“手写”保留 LensPy 的 callback / 结果包装协议，不能代表应用中内联业务规则的最简手写成本；原始 JSON 保留，新的比较单独记录。

基于已核实的 main 合并提交 [`9d6ccd68`](https://github.com/measort/LensPy/commit/9d6ccd68eea70ceea39f7bdb53bec4b2273a7950)。先完成 [a6 源码审阅](review-0.1.0a6.md) 与独立复测，再确定此阶段：普通和 checked 直达 runner 已获得充分的针对性优化，但异步修改多个受同一跨字段不变量约束的焦点仍缺少类型安全的一次重建入口。

## 变化

- `AsyncEdit[S]` 与 `edit_with_async(optic, fn)`，同一现有单态/可寻址 Lens 上显式等待替换。
- `patch_async(first, *edits, validate=None, validate_async=None)`，混合现有同步 `Edit[S]` 与新 `AsyncEdit[S]`，返回 `AsyncUpdate[S, Validated[S]]`。可编译、重复使用、被动描述、与标准 coroutine 及后继组合。
- 同步与异步 Patch 共用地址树、原始焦点读取、依赖重建及拒绝结果规则。两个编辑 runner 分离；同步 Patch 不创建 coroutine，不探测 awaitable。没有修改 `_engine.py`、`_async.py` 或 `_checked.py` 的 traversal 执行。
- 在准备期拒绝重叠地址、同步 Patch 接入 AsyncEdit 或同时指定两种最终 validator；保持读取/编辑首拒绝停止、独立父级重建 issue 累积。取消沿当前 await 传播，无内部任务、无源快照或并发。
- 增加同步/异步 Patch 的合法域差分、取消/生命周期、类型、模型最终校验与定律边界回归。

[完整接口及错误语义](async-patch.md) · [示例](../examples/async_effects.py)

## 实测

同一 CPython 3.12.16 / Windows 11，a6 精确 Git archive 对比 a7 最终包源码；两轮交替顺序，每轮 6 个样本，30 ms 校准目标。字典存在 64 或 4,096 个键、8 个不重叠编辑，直接代码同样先读原值、使用相同 callback、合并复制并返回 Validated。混合编辑为四个 sync + 四个 async；sleep(0) 为调度而非真实 I/O。已准备操作的 μs 中位数：

| 场景 | a6 | a7 | a7 手写 |
| --- | ---: | ---: | ---: |
| sync Patch 64/8 | 3.287 | 3.352 | 1.189 |
| sync Patch 4096/8 | 12.657 | 12.708 | 10.393 |
| async Patch 64/8，无 sleep | — | 3.725 | 1.738 |
| async Patch 64/8，sleep(0) | — | 17.207 | 14.810 |
| async mixed 64/8，无 sleep | — | 3.728 | 1.793 |
| async mixed 64/8，sleep(0) | — | 10.543 | 8.569 |
| async Patch 4096/8，无 sleep | — | 13.048 | 11.013 |
| async Patch 4096/8，sleep(0) | — | 26.847 | 24.372 |
| async mixed 4096/8，无 sleep | — | 12.982 | 11.045 |
| async mixed 4096/8，sleep(0) | — | 19.962 | 17.772 |
| async Patch 64/8，第二项拒绝 | — | 3.227 | 2.051 |

同步重复执行在此次测量中增加约 2.0%（64 键）、0.4%（4,096 键）；准备耗时 6.907 → 7.129 μs 和 6.800 → 7.340 μs。共享准备与原焦点读 helper 有这点可测成本，不把小幅差异称为零开销。Async Patch 64/8 无 sleep 约手写的 2.14×，4096/8 约 1.18×；每个异步编辑 sleep(0) 时分别约 1.16× 与 1.10×。这是为地址校验、通用计划、路径/失败规则及复用提供的开销对照；没有将失败语义不同的逐焦点重建作为速度基线。

[全部原始样本、迭代数与源码 SHA-256](../verification/a7/patch-benchmark.json)。从仓库根目录复现（使用 a6 精确 archive）：

```text
git archive --format=zip --output=a6.zip 9d6ccd68eea70ceea39f7bdb53bec4b2273a7950 src/lenspy
python -m zipfile -e a6.zip a6
python benchmarks/effect_interpretation.py --source a6=a6/src --source a7=src --samples 6 --rounds 2 --target-ms 30 --match patch --output patch-benchmark.json
```

## 验证与边界

本地 CPython 3.12.16 / Pydantic 2.14.4 最终源码实际运行 124 项行为测试（包括 15 项新增行为/定律测试），全部通过。mypy 2.4.1 与 Pyright 1.1.414 strict 检查 11 个源码模块、88 条正向断言和 54 个预期错误位置，两个 gate 均通过；三个示例、`uv lock --check --offline` 与 diff 检查通过。Patch 基准中 a7 源码和脚本 SHA-256 已与本次最终文件核对。

本阶段保留 [现有 CI](../.github/workflows/ci.yml) 的同一 wheel、Python 3.12–3.15 核心、Pydantic 最低 2.11 与当前支持版、strict mypy/Pyright、示例及隔离分发验证。具体本地与远端检查及产物以此次 PR 的验证记录、Checks 和 Artifacts 为准。

不引入有界并发、自动 schema 字段命名空间、全局 plan cache、codegen 或 opaque walk 泛化优化。下一次选择应由真实工作负载、可观察合同和 profile 而非此微基准单独决定。
