# 顺序异步更新合同

`modify_async` 自 `0.1.0a4` 起可用。它把焦点上的 `Callable[[A], Awaitable[B]]` 提升为整体的 `AsyncUpdate[S,T]`，沿用现有 Lens、Prism、affine、Traversal 和显式 Field 的类型关系。

## 创建、调用和等待

```python
import asyncio
from lenspy import each_list


async def describe(value: int) -> str:
    await asyncio.sleep(0)
    return str(value)


update = each_list(int, str).modify_async(describe)
assert update.compile() is update
assert asyncio.run(update([1, 2])) == ["1", "2"]
```

三个时点的工作不同：

| 时点 | 行为 |
| --- | --- |
| `optic.modify_async(fn)` | 解释 source-free recipe，准备程序和有界名称描述 |
| `update(source)` | 创建标准 coroutine，尚未访问 source 或调用焦点 callback |
| `await update(source)` | 读取结构、依次调用并等待 callback，然后重建结果 |

`AsyncUpdate` 可反复调用；每个调用产生新的 coroutine。一个已经等待过的 coroutine 仍遵守 Python 的一次性使用规则。`asyncio.run(update(source))` 适用于程序入口；已有事件循环内使用 `await` 或 `asyncio.create_task`。[Python coroutine 与 task](https://docs.python.org/3.12/library/asyncio-task.html) · [Python runner](https://docs.python.org/3.12/library/asyncio-runner.html)

不使用 `inspect.iscoroutinefunction` 限制 callback。普通函数返回 `Future[B]` 或其他 `Awaitable[B]` 同样有效。返回普通 `B` 的函数应传给同步 `.modify`；如果绕过静态检查传给 `.modify_async`，它会在执行时因不可等待而失败。

绑定便利接口为 `await optic.bind(source).modify_async(fn)`。绑定对象保存 source 的引用，等待时读取当前数据。

## 顺序、失败和资源

已知列表遍历按列表顺序执行一个焦点，等待完成后再执行下一个。单个操作内部没有创建 task、线程、独立事件循环或后台队列。callback 返回的 awaitable 由本次调用直接等待。

普通异常保留原对象并传播。取消也沿当前 `await` 传播，不转换成 `Err` 或 `Invalid`。尚未到达的 callback 不会被调用，其 coroutine 也不会提前创建。失败子树的依赖重建不会继续；已经完成的独立分支可能已经创建临时结果，先前外部副作用没有回滚保证。

资源应由应用或 callback 管理。例如 callback 内的 `async with` 会在异常及正常取消传播时执行退出逻辑；LensPy 本身不取得连接、文件或上下文管理器的所有权。callback 如果自行创建 task、吞掉取消或修改外部状态，相应行为由 callback 的合同决定。[Python task cancellation](https://docs.python.org/3.12/library/asyncio-task.html#task-cancellation)

`.then(fn)` 在更新完成后调用同步后继；`.then_async(fn)` 等待异步后继。两者返回新的 `AsyncUpdate`，保留类型关系和描述：

```python
total = each_list(int).modify_async(increment).then(sum)
# await total([1, 2]) -> int
```

上面的 `increment` 为应用的 `int -> Awaitable[int]` 函数。同步 `.then` 若接收返回 awaitable 的函数，会把它作为普通值返回；需要自动等待时使用 `.then_async`。

## 两种解释器与自定义 wander

`backend="fast"` 为字段、键、Prism、affine 和已知列表遍历准备直接 async 闭包。列表快路径相当于：

```python
result = []
for value in source:
    result.append(await body(value))
```

`backend="reference"` 以基本 `dimap / first / right / wander` 组合保留参考解释。源对象与 callback 的公共合同相同，准备及执行机制可不同。

a6 将普通、异步、visitor 与 checked 的准备合同表达为同一个参数化 Profunctor 代数；已准备的同步和异步程序继续分别执行，不对每个焦点引入通用 coroutine/awaitable 适配。[设计与测量](effect-interpreters-a6.md)

既有 `wander` 接收的是同步 Applicative walk，它不能在自己的调用栈中直接挂起。因此 generic 回退分为两个执行步骤：先用 `pure / map / lift2 / effect` 记录有限的指令，再按 Python walk 的构造顺序迭代求值。callback 只有在解释器到达对应 effect 时才执行。复用同一个指令值会复用已完成结果；左结合 walk 不会形成递归 await 链。

此指令表是一次数据执行的局部状态，不会进入 optic 的全局描述，也不会保留到下一次调用。它需要与指令数成正比的临时空间。内置列表快路径不建立指令表。标准同步执行器及其普通更新不承担这项开销。

自定义 walk 必须有限，并且除所声明的 Applicative 操作外保持纯计算。记录阶段可以枚举全部源值，也可能在首个 callback 前报告枚举错误；它不能获取需要异步清理的资源。对于无限流或需要逐记录背压的输入，应在应用的 `async for` 中调用准备好的操作。

## 借用、重建与模型生态

更新仍按已有 adapter 重建。没有额外的通用 source 快照或深拷贝。未修改分支可以共享；Pydantic adapter 继续在验证前复制候选输入，验证实际等待得到的替换值。

**在整个异步操作完成前，调用方应保持被借用的源结构及焦点稳定。** `reference` / generic walk 会较早保存焦点引用，`fast each_list` 会在每次等待后继续读取列表；外部同时修改该结构时不承诺两者等价。并发调用同一个准备对象处理互不干扰的输入是支持的，框架的执行状态互相独立。

当前适配器的 getter、setter、dataclass 构造和 Pydantic validator 都是同步调用。异步焦点完成后才执行重建和模型验证。耗时同步计算仍会占用事件循环线程；应用可以明确地把适合的工作交给自己的执行器。

## 当前范围

`modify_async` 处理普通更新。a5 提供 `modify_result_async` 与 `modify_validated_async`，分别执行顺序短路与累积校验。源码中的同一套有限指令也用于执行 checked `wander`。 [异步效果合同](async-effects.md)

a7 提供 `edit_with_async` / `patch_async`，顺序等待多个现有可寻址焦点后合并父级重建；用于跨字段最终候选校验而非逐次重建。[异步 Patch 合同](async-patch.md)

行为证据见 [异步测试](../tests/test_async.py)，类型合同见 [正向样例](../tests/typing/positive.py) 和 [反向样例](../tests/typing/negative.py)。
