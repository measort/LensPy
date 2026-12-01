# 顺序异步批量修改（0.1.0a7）

同步 [Patch 合同](a2-api.md#批量修改) 支持共享父节点的原焦点读取与批量重建。a7 允许其中一部分或全部焦点计算是异步的，而不是在每个 await 之后立即重建整棵结构。

```python
from dataclasses import dataclass
from lenspy import (
    Valid, ValidationFailure, ValidationRejected, dataclass_field,
    edit_with_async, field, patch_async,
)

@dataclass(frozen=True)
class Window:
    lower: int
    upper: int

    def __post_init__(self) -> None:
        if self.upper - self.lower != 10:
            raise ValidationRejected(ValidationFailure("width must be ten"))

async def move_bound(value: int) -> int:
    # 应用在这里等待远程计算等异步工作。
    return value + 10

lower = field(dataclass_field(Window, "lower", int))
upper = field(dataclass_field(Window, "upper", int))
move = patch_async(
    edit_with_async(lower, move_bound),
    edit_with_async(upper, move_bound),
)

# 在 async 函数内：
# assert await move(Window(1, 11)) == Valid(Window(11, 21))
```

## 接口与类型

| 入口 | 合同 |
| --- | --- |
| `edit(optic, value)` / `edit_with(optic, fn)` | 现有 `Edit[S]`，同步 replacement 或 `Callable[[A], A]` |
| `edit_with_async(optic, fn)` | `Lens[S,A]` 与 `Callable[[A], Awaitable[A]]` → `AsyncEdit[S]` |
| `patch_async(first, *edits, validate=None, validate_async=None)` | 同一根 S 上一个或多个 `Edit[S] | AsyncEdit[S]` → `AsyncUpdate[S, Validated[S]]` |
| `validate` | 可选同步 `Callable[[S], Validated[S]]` |
| `validate_async` | 可选异步 `Callable[[S], Awaitable[Validated[S]]]`；与 validate 互斥 |

只支持现有可寻址的单态 Lens（item、at_index、适配器字段及其组合）。重复、相交的祖先/后代地址在准备阶段拒绝；同步 `patch` 不能接收 `AsyncEdit`。同步/异步 callback 类型不互换；在 async patch 中复用同步 `Edit` 或 `validate` 时，按同步值处理，即使载荷本身是 awaitable，也不隐式等待它。要等待必须使用显式 async 入口。

操作对象可复用，`compile() is operation`，被动 repr 只描述地址与 callback。该对象调用返回标准 coroutine，可交给 `await`、`asyncio.create_task` 或 `asyncio.run`。准备时可构造/比较地址（包括键的哈希），不会读取业务源或调用/创建 callback 的 awaitable；调用也不会访问源，直到 coroutine 被等待。

## 执行次序及错误

1. **读地址**：按编辑声明的首次出现顺序，先解析所有原始焦点，读共同前缀一次。任意缺失地址或显式读取拒绝都会停止，不调用任何编辑函数。
2. **计算替换**：声明顺序逐个调用同步 edit 或等待 async edit，传入当初读取的原始焦点。每一项仅调用一次；并非预创建所有 awaitable。普通替换可以是任意约定为 A 的值，业务拒绝使用 `ValidationRejected`（可包含多个 issue），而非将 `Invalid` 自动识别成 callback 拒绝。与同步 patch 相同，首个拒绝的编辑停止后续编辑和所有重建，并保留该次拒绝的全部 issue。
3. **重建**：使用同步 Patch 的同一计划与重建器，自底向上、首次出现顺序处理每个父级；一次合并兄弟替换。独立父级的重建拒绝累积，依赖失败子树的父级不重建。
4. **最终校验**：仅完整候选成功时，调用一次明确选择的 `validate` 或等待一次 `validate_async`。允许返回 `Valid(normalized_candidate)` 或 `Invalid(issues)`；也可抛出 `ValidationRejected`。提供两种 validator 会在准备时引发 ValueError，validator 返回不正确的结果类型引发 TypeError。没有 validator 则返回 `Valid(candidate)`。

结构缺失为 `Invalid((MissingStructure(path),))`；读取/编辑拒绝的相对位置添加焦点前缀，重建拒绝添加相关父级前缀，最终校验在根路径。所有 issue 顺序和类型同同步 Patch。普通异常（包括不正确的容器、意外 callback/validator 异常）和 `CancelledError` 原样传播。已失败的操作没有可返回的部分候选；这不是外部事务，不会回滚已执行的 callback 副作用。

Pydantic 的 adapter 仍同步验证最终 Python 候选，且在验证前隔离可变数据；同一 Pydantic 对象的多个字段只在该父级重建时一起验证。dataclass 初始化与用户重建函数也保持同步。

## 取消与借用

操作在调用者的 task 中运行，不内部创建 task；取消沿当前编辑或最终 validator 的 await 传播，callback 自身的 finally/async with 正常清理，后续编辑和 validator 不调用。若在最终 validator 时取消，候选可能已重建，但不会成功返回。callback 或 adapter 自身拥有的副作用与任务由调用者管理。没有并发调度，也不自动将同步重建交给线程。

自第一次读取直到整个操作结束，调用者须维持源结构、焦点和引用的稳定；框架不提供通用 snapshot，不隔离 callback 对借用对象的主动修改。独立调用同一准备对象分别持有本次执行的取值表与 checked 状态。没有跨调用源数据缓存。未受影响分支可结构共享（具体适配器可进行自己的隔离复制）。

`.then(fn)` 和 `.then_async(fn)` 与其他 AsyncUpdate 相同，传给后继的是完整的 `Validated[S]`，而非仅成功值；需在后继按 `Valid` / `Invalid` 分支处理。

[可运行示例](../examples/async_effects.py) · [行为与取消测试](../tests/test_async_patches.py) · [正向类型](../tests/typing/positive.py) · [负向类型](../tests/typing/negative.py) · [a7 发布说明](release-0.1.0a7.md)
