# LensPy 0.1.0a6

a6 是基于 [最新 a5 提交 `63977581`](https://github.com/measort/LensPy/commit/63977581e1fb8adb1ee5aa9e37bb48d9eaa4f462) 的解释器优化阶段。a4 / a5 PR 尚未合并；本阶段只包含 a5 之上的增量，依次审阅 [a4 #1](https://github.com/measort/LensPy/pull/1)、[a5 #2](https://github.com/measort/LensPy/pull/2)、a6。没有发布到 PyPI 或合并依赖 PR。

## 变化

- `ProfunctorP[P]` 明确共享 optic 解释准备代数，`Applicative[V]` 表达通用 walk 的值组合。同步／异步参考后端共享派生操作，checked 共享地址描述和效果选择；不新增统一运行时分派。
- checked 成功焦点不再先经过可变参数 `Run.call` 再经过按模式拆箱的 `Run.unwrap`。Result / Validated 各自的成功类型和拒绝处理器在准备阶段绑定。
- 已知列表的下标路径段延迟到报告 issue 时创建；静态地址后缀复用。一个错误组只转换一次前缀；内置 issue 使用固定构造函数，扩展 issue 仍使用 `dataclasses.replace`。公开错误路径、顺序与类型保持不变。
- getter、matcher、重建、Applicative map/lift2 和 Patch 的已知 arity 调用避免可变参数打包；单 `at_index` 更新直接复制列表。Patch 仍按历史顺序对每个已寻址父级重建一次。

公共入口、`repr`、成功/错误类型、callback 顺序及数目、标准 coroutine、取消和不可变重建合同不变。同步不创建执行 coroutine；async 仍只在当前焦点处等待，不推测性调用后续 callback。Opaque `wander` 的异步有限 tape 与同步 eager walk 各自保留。没有引入 async Patch、有界并发、全局 AST 或代码生成。

## 实测（而非预估）

同一 Windows / CPython 3.12.16 上从精确 a4/a5 源码及 a6 工作树独立运行；每项取十个执行时间样本的中位数，列表为 1,000 元素，单位 μs。手写使用相同 callback、等价结果、具体 issue 构造和已知数据形状。a4 没有 async checked 入口。

| 已准备操作 | a5 | a6 | 手写 | a6 相对 a5 时间 |
| --- | ---: | ---: | ---: | ---: |
| sync Result list 全成功 | 549.99 | 263.89 | 210.79 | 48% |
| sync Validated list 全成功 | 551.16 | 268.15 | 212.97 | 49% |
| sync Validated 每 16 项拒绝 | 633.80 | 317.67 | 247.21 | 50% |
| async Result list，无 sleep | 628.52 | 362.44 | 272.52 | 58% |
| async Validated list，无 sleep | 621.93 | 364.62 | 273.44 | 59% |
| async Validated list，sleep(0) | 2,402.51 | 2,063.54 | 1,918.50 | 86% |
| sync Patch，4,096 键 / 8 edits | 13.00 | 12.58 | 10.33 | 97% |

准备开销单独计量：sync Result list 由 2.33 增为 2.53 μs，async Result list 由 2.51 增为 2.72 μs。普通 fast 的重复执行差异较小；generic async walk 仍有 tape 记录与执行成本。共享 generator 内核在无 IO 的纯 sync list / async list 上分别为直达 fast 的约 1.99× / 1.33× 时间，因此本阶段采用共享语义与专门化 runner，而不是统一逐焦点调度。该实验不是对所有可能统一实现的性能证明。

[完整设计、备选方案与数据表](effect-interpreters-a6.md) · [最终原始样本及 profile](../verification/a6/benchmark.json) · [探索 A/B 样本](../verification/a6/prototypes.json) · [可复现基准](../benchmarks/effect_interpretation.py)

## 验证

源码上实际完成 109 项行为测试（CPython 3.12.16 / Pydantic 2.14.4），包括新增差分、随机有限遍历定律、扩展 issue、路径与同步隔离测试。mypy 2.4.1 和 Pyright 1.1.414 strict 验证全部 11 个源码模块、75 条正向 `assert_type` 和 42 个预期错误位置；三个示例、`uv lock --check --offline` 和 diff 检查通过。

保持 [CI](../.github/workflows/ci.yml) 的 sdist → wheel 流程、隔离核心安装检查、同一 wheel 的 Python 3.12–3.15 核心与 Pydantic 最低/当前版本矩阵及 strict 类型门槛。最终构建产物与远端各作业结果以 a6 PR 的 Checks 和 Artifacts 为准。
