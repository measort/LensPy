# 顺序异步 Result 和 Validated

自 `0.1.0a5` 起，可写 optic 提供两个带路径的异步入口。两者复用 [同步 checked 更新](a2-api.md#checked-更新)的结果类型，也保留 `S, T, A, B` 四个类型参数的关系。

| 入口 | 焦点函数 | 准备好的操作 |
| --- | --- | --- |
| `optic.modify_result_async(fn, require_match=False)` | `Callable[[A], Awaitable[Result[B]]]` | `AsyncUpdate[S, Result[T]]` |
| `optic.modify_validated_async(fn, require_match=False)` | `Callable[[A], Awaitable[Validated[B]]]` | `AsyncUpdate[S, Validated[T]]` |

准备阶段只解释 recipe 并生成描述。调用 `update(source)` 创建一个新的标准 coroutine，等待时才读取源和调用焦点函数。callback 可以是 `async def` 或返回 Future 等 awaitable 的普通函数。操作可重复使用，`.compile()` 返回自身，`repr` 描述 optic、callback 名称与匹配模式。

`.then(fn)` 和 `.then_async(fn)` 接收完整的整体结果，包括 `Err` 或 `Invalid`。需要仅在成功时执行下一步的应用可以在后继函数中匹配 `Ok` 或 `Valid`。两个入口共用一个支持路径的解释器。已知 optic 使用直接闭包，通用 `wander` 使用延迟指令。绑定对象也提供 `modify_result_async` 和 `modify_validated_async`，直接处理绑定的源。 [可运行示例](../examples/async_effects.py)

## 代数和执行顺序

同步和异步 checked 解释器使用相同的路径前缀、结果拆箱和重建规则。两种效果共享这些操作，并保留独立的 callback 类型。

| 运算 | Result | Validated |
| --- | --- | --- |
| `pure(x)` | 成功值 `x` | 成功值 `x` |
| `map(f, x)` | 成功时应用 `f` | 成功时应用 `f` |
| `lift2(f, x, y)` | 依次求值，第一个 issue 中止运行，两个值都成功时重建 | 继续求值独立分支，按实际访问次序连接 issue 序列，两个值都成功时重建 |

Result 对应左偏的失败选择。第一个 issue 确定后，解释器立即停止，后续 callback 连创建 awaitable 的机会也没有。Validated 的错误组合是非空序列的连接，在固定的访问顺序下满足结合律。无 issue 时返回 `Valid(value)`。有 issue 时返回 `Invalid(errors)`，成功分支依然可以重建并报告自身的错误，依赖失败值的重建会跳过。两种效果都只返回完整的成功结果或 issue。

这里的结合律只针对固定失败序列的连接，不保证重新排列／结合带拒绝或副作用的重建函数后仍得到相同错误集合。重建依赖失败时会被跳过，改变分组可改变成功执行的重建节点；扩展作者必须保留声明的访问与重建次序。[a6 合并后审阅与反例](review-0.1.0a6.md#正确性与定律范围)

内置 `each_list` 按下标顺序访问，空遍历直接成功。同步 `wander` 先记录有限的 Applicative 指令，再按构造顺序求值。重复引用同一个指令值时，callback 执行一次。计划阶段可在首个 await 前枚举源。walk 自身抛出的 `ValidationRejected` 排在此前已记录的指令之后处理。计划阶段的其他异常立即传播，已记录的 callback 此时尚未启动。自定义 walk 应借用稳定数据，并把需要延后执行的计算放在 `map` 和 `lift2` 中。 [自定义遍历合同](async.md#两种解释器与自定义-wander)

## 路径、异常与取消

| 情况 | 行为 |
| --- | --- |
| 字典键、列表下标或已声明的模型字段缺失 | 报告 `MissingStructure`，路径定位到缺失地址 |
| Prism 或 affine 返回 `Miss(target)` | 默认保留 `target` 并跳过 callback，`require_match=True` 时报告 `NonMatch` |
| 读取预览没有焦点 | `preview` 返回 `Missing()`。声明为 Lens 的自定义 optic 未产生焦点时，`view` 抛出 `NoFocusError` |
| `None` 是匹配到的焦点 | 照常传给 callback |
| callback 返回 `Err` 或 `Invalid` | 在每个 issue 的相对路径前加上焦点地址 |
| getter、matcher、callback 或重建器抛出 `ValidationRejected` | 作为显式业务拒绝处理，访问和 callback 使用焦点路径，重建使用父级路径。Result 取第一个 issue，Validated 保留声明次序 |
| 普通异常、类型不符或 `asyncio.CancelledError` | 沿当前调用传播，包括已累积了业务 issue 的情况 |

`Path` 是从外到内的 `tuple[Segment, ...]`。常见段为 `key`、`index`、`field` 和命名的 `optic`。通用 `wander` 使用从零开始的 `visit` 序号。Pydantic 继续同步验证重建后的候选并保留原生错误码。

a6 在准备时选择 Result / Validated 的效果策略；已知列表下标仅在拒绝时构造 `Segment`，静态地址后缀复用。外部 `Path` 表示、业务错误相对路径前缀和失败依赖的重建规则不变。两个 runner 独立执行同步调用或 await，而不是在每个 callback 上动态探测效果。[a6 设计与实测](effect-interpreters-a6.md)

每次调用在调用方的任务里顺序等待一个焦点。取消通过当前 await 传递，callback 的 `async with` 和 `finally` 按 Python 语义清理。调用方管理 callback 自行创建的任务与外部副作用。

## 输入借用和并发

等待期间，调用方应保持源结构与可变焦点稳定。内置遍历逐项访问，自定义 walk 会在执行前记录焦点引用。同一准备对象可以在互不干扰的输入上独立调用，每次调用使用自己的 issue 列表和指令表。

有界并发延期。推测性启动后续 callback 会破坏 Result 的调用顺序与短路保证。并发验证还需要定义源快照或借用规则、最大任务创建数、按访问顺序收集错误和重建的方式，以及遇到取消或普通异常时如何取消并等待所有已启动任务。a5 的测试覆盖顺序等待、当前任务身份、取消后的资源清理和操作重用。

a7 的 [Async Patch](async-patch.md) 同样顺序 await，但其显式地址批次的读取/编辑阶段在首个拒绝处停止，只有完成所有替换后才合并重建；它不是将 Checked Traversal 的错误策略直接改为批量写入。
