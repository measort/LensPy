# LensPy 0.1.0a5

从 `ce28efb0d04990b5c0fed2d6821fbed3352f51d4` 接续 a4。两个新入口处理顺序异步的结构化失败。

- `modify_result_async(fn)` 在首个 issue 停止。随后焦点的 callback 和 awaitable 均尚未创建。
- `modify_validated_async(fn)` 按访问顺序累积独立分支的 issue。父级重建依赖的子树失败时跳过该次重建。
- 两者保留 `AsyncUpdate` 的可调用、标准 coroutine、`.compile()` 和描述性 `repr` 合同。命名参数 `require_match` 沿用同步 checked 的行为。

两种效果共用一个支持路径的异步解释器，并复用同步的路径前缀、显式拒绝处理与重建门槛。普通异常与取消直接传播。有界并发延期，后续设计需要先明确任务生命周期、错误与重建顺序、以及输入借用规则。 [异步效果合同](async-effects.md) · [可运行示例](../examples/async_effects.py)

## 结果类型修复

a4 的 `Invalid` 在构造时检查错误集合非空，但运行时仍可能保留调用方传入的可变集合。随后清空该集合会让累积解释器把内部失败标记当作成功值返回。a5 先将错误集合固化为普通元组，再检查非空。显式拒绝如果携带空的错误集合，checked 执行会抛出 `ValueError`。

## 测试和分发

行为测试覆盖同步与异步差分、Lens 更新定律、累积顺序、短路时机、路径与模型重建、取消清理、可重用 callable 和被动表示。mypy 及 Pyright 的 strict 门槛检查源码、正向断言和所有预期错误行。

CI 从 sdist 构建 wheel，在纯核心环境核对已安装文件与 wheel 字节，然后使用同一份 wheel 运行 Python 3.12–3.15 核心和 Python 3.12 的 Pydantic 最低与当前支持版本矩阵。CI 产物包含 wheel 与 sdist。

## 微基准

Windows 上的 CPython 3.12.16。使用已准备操作处理 1,000 个列表元素，每项取 7 轮的执行时间中位数，单位为 μs。手写 checked 循环返回相同的替换结构和错误路径。

| 无 I/O 场景 | 手写 | LensPy |
| --- | ---: | ---: |
| 普通更新（a4 fast） | 59.59 | 60.85 |
| 普通更新（a5 fast） | 59.90 | 59.91 |
| Result 全部成功 | 263.66 | 595.13 |
| Result 第二个焦点拒绝 | 1.71 | 3.27 |
| Validated 全部成功 | 265.63 | 606.91 |
| Validated 每 16 个焦点一个 issue | 353.06 | 675.13 |

无 I/O 的 checked 运行约为手写循环的 1.9–2.3 倍；每个 callback 加一次 `sleep(0)` 时，实测约为 1.2–1.4 倍。普通更新的 a4/a5 对照单独测量，普通 callback 只返回焦点值。 [原始样本](../verification/a5/async-benchmark.json) · [普通更新基准](../benchmarks/async_updates.py) · [checked 基准](../benchmarks/async_effects.py)
