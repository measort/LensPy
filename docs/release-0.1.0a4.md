# LensPy 0.1.0a4

本版在 GitHub `0.1.0a3` 的同步合同上增加顺序异步解释，修复审阅中发现的对象表示问题，并把类型及 wheel 安装验证接入 CI。[a3 审阅](review-0.1.0a3.md)

## 可复用的异步操作

`optic.modify_async(fn)` 返回 `AsyncUpdate[S,T]`；每次 `update(source)` 产生一个标准 coroutine。callback 的输入/输出焦点类型、整体 source/target 类型，以及 Lens / Prism / Traversal 的组合关系继续由公开泛型约束。

操作准备、调用 `repr` 和仅创建 coroutine 都不执行业务 callback。`await` 之后，框架按遍历顺序等待焦点，再调用既有重建函数。callback 可以是 async 函数、异步方法，或返回 `Future` 等 awaitable 的普通函数。

`.compile()` 保留同一个描述对象；`.then` 接同步后继，`.then_async` 接异步后继。绑定入口为 `await optic.bind(source).modify_async(fn)`。[API 和所有权合同](async.md) · [可运行例子](../examples/async_records.py)

默认 fast 后端直接等待已知派生操作。reference 与不透明 `wander` 以执行局部的有限 Applicative 指令表处理同步 walk。后者可能提前枚举结构，但不会提前调用 callback 或创建其 awaitable。异常和取消直接传播，callback 自己管理的资源按普通 `async with` 规则清理。等待期间借用输入应保持稳定。

本版没有改变同步 `_engine.py` 的执行逻辑。Pydantic 适配器仍在获得实际替换值后进行候选隔离和模型验证；同步 getter、重建器和 validator 仍由调用线程执行。

## 对象表示

函数元数据在拼接前截取，名称上限为 120 字符；正常函数名及绑定方法保持既有格式。checked 执行器、内部中止对象及 Patch 节点增加路径、模式或计数摘要，不展开业务键和递归子树。新异步对象同样有被动的描述表示。

## 验证与工程入口

本阶段增加 19 项行为测试：16 项异步合同，3 项对象表示回归。CPython 3.12.14 / Pydantic 2.14.4 源码运行 **82 项全部通过**。两个严格类型检查器覆盖全部 11 个包模块和 **56 条正向 `assert_type`**；**25 个预期错误位置**全部被拒绝。

| 门槛 | 内容 | 记录 |
| --- | --- | --- |
| 源码行为 | 顺序、类型变化、失败、取消清理、重复调用、字段和 Pydantic | [源码报告](../verification/a4/source-runtime.json) |
| mypy 2.4.1 | 全部实现、正向和反向调用 | [mypy](../verification/a4/mypy.json) |
| Pyright 1.1.414 | 同一套 strict 合同 | [Pyright](../verification/a4/pyright.json) |
| 纯核心 wheel | 新 venv、目录外 `-I`、包文件逐字节核验、无 Pydantic、`py.typed` | [wheel](../verification/a4/wheel-core.json) |

`tests/check_typing.py --pyright` 运行两套类型门槛；`tests/check_wheel.py <wheel>` 运行隔离安装验证。两者支持 `--report-dir`。`dev` extra 新增 Pyright 和构建工具，核心依赖保持为空；更新后的 `uv.lock` 保存开发环境的解析结果。

新增 [GitHub Actions 配置](../.github/workflows/ci.yml) 为 Python 3.12–3.15 的核心环境、Pydantic 最低和当前支持版本、类型检查、sdist 构建及 wheel 安装安排独立 job。配置范围与实际执行状态分开：云端结果以对应 PR 的 Checks 为准。源码发行包带有测试、类型 fixture、示例和设计文档，支持重复执行这些门槛。

## 执行开销的实际测量

新增 [异步基准脚本](../benchmarks/async_updates.py)。准备时间与执行时间分开；所有执行测量复用已准备 callable，使用同一个事件循环、相同 callback 和等价的重建。每个场景取 5 轮样本的中位数。CPython 3.12.14 本机测得：

| 无实际 I/O 的场景 | 等价手写 | fast | reference |
| --- | ---: | ---: | ---: |
| 四层字典，更新一个值 | 0.44 μs | 1.09 μs | 2.27 μs |
| 1,000 个列表元素 | 98.39 μs | 98.78 μs | 1,145.05 μs |

这个结果支持把常用列表遍历保留为直接 await 循环；通用指令回退的分配和解释成本也清楚可见。深层单焦点访问仍有多层 coroutine 的额外成本。它们不是零开销承诺，也不代表真实 I/O、并发吞吐或其他机器的表现。报告另含 `sleep(0)` 调度场景及准备时间，保存原始样本、环境和源码散列。[原始报告](../verification/a4/async-benchmark.json)

## 后续开发顺序

先为异步 Result / Validated 定义路径、短路和独立分支累积，并明确取消不属于业务校验失败。再增加显式有界并发，确定失败选择、在途任务关闭和顺序重建。类型化字段生成与可序列化的受限计划可并行演进；任意 callback 的 `repr` 继续只承担诊断用途。
