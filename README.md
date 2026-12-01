# LensPy

LensPy 是一个以分阶段 Profunctor 解释为核心的 Python optics 框架，提供同步访问、不可变更新、带路径的同步和顺序异步校验、同步及异步批量修改，以及可选的 Pydantic v2 接入。`0.1.0a7` 在共享结构代数和独立直达 runner 的基础上支持顺序 Async Patch。核心包只依赖 Python 标准库，要求 Python 3.12 或更高版本。

Optic 描述访问与重建；生成 `Read` / `Update` 操作时完成解释。重复处理数据时运行已准备好的 callable。默认 `fast` 后端为常见字段与列表遍历使用直接闭包，`reference` 后端保留基本组合语义，供扩展和差分验证使用。

## 本地安装与验证

在本目录运行：

```bash
python -m pip install -e .
python -m unittest discover -s tests -v
python examples/records.py
```

上面的安装命令安装当前目录，包名不表示已经发布到 PyPI。源码带有 `py.typed`，静态检查器可读取内联类型信息。

运行项目的静态类型门槛：

```bash
python -m pip install -e ".[dev,pydantic]"
python tests/check_typing.py --pyright
```

类型门槛使用 mypy 2.4.1 和 Pyright 1.1.414，检查全部包实现、正向 `assert_type` 样例和应当被拒绝的调用。只运行 mypy 时可省略 `--pyright`。已有 Node 安装也可使用 `--pyright-cli /path/to/pyright/index.js`。运行 Pydantic 行为测试和适配器类型检查需要安装 `pydantic` extra。

分发验证可以复用同一套命令：

```bash
python -m build
python tests/check_wheel.py dist/lenspy-0.1.0a7-py3-none-any.whl
```

第二条命令在新的纯核心环境中安装 wheel，从源码目录之外运行测试，并核对实际导入位置、包文件、版本及 `py.typed`。两种验证脚本都支持 `--report-dir`，供 CI 保存本次结果。

## 访问和更新字典

```python
from lenspy import item

count = item("count", int)
increment = count.modify(lambda n: n + 1)

source = {"count": 3, "limit": 10}
changed = increment(source)

assert count.view(source) == 3
assert changed == {"count": 4, "limit": 10}
assert source == {"count": 3, "limit": 10}

print(count)
print(increment)
```

`item(key, value_type)` 的显式类型参数确定焦点类型。它适用于实际 `dict` 中已有的键；缺失键抛出 `KeyError`。内置容器快速路径针对具体的 `dict` / `list`；自定义类型用显式 getter 与重建函数接入。

这里的 `value_type`，以及 `each_list` 的类型参数，提供静态类型见证，不逐元素执行运行时验证。传入数据应满足已经声明的类型合同。

`increment` 是带 `__call__` 和可读 `__repr__` 的对象，可以直接传给 `map` 等高阶函数。`.compile()` 返回准备好的操作对象；不会把对象表示降级成无描述的公开闭包。

## 组合与遍历

```python
from lenspy import each_list

numbers = each_list(int)
assert numbers.collect([1, 2, 3]) == [1, 2, 3]
assert numbers.modify(lambda n: n * 2)([1, 2, 3]) == [2, 4, 6]

to_text = each_list(int, str).modify(str)
assert to_text([1, 2, 3]) == ["1", "2", "3"]
```

`.then()` 与 `>>` 都表示从外部结构向内部焦点组合。`collect()` 使用线性累积，`preview()` 在找到首个焦点后停止；`Found(None)` 与无焦点的 `Missing()` 不会混淆。读取器不调用重建函数。

## 带路径的校验和批量修改

```python
from lenspy import Invalid, Segment, Valid, ValidationFailure, each_list, item


def increment(value: int):
    if value < 0:
        return Invalid((ValidationFailure("计数必须非负"),))
    return Valid(value + 1)


counts = each_list(dict[str, int]) >> item("count", int)
checked = counts.modify_validated(increment)
outcome = checked([{"count": 2}, {"count": -1}, {}])
assert isinstance(outcome, Invalid)
assert [issue.path for issue in outcome.errors] == [
    (Segment("index", 1), Segment("key", "count")),
    (Segment("index", 2), Segment("key", "count")),
]
```

`modify_result` 接收返回 `Ok` 或 `Err` 的函数，在第一个问题处停止。`modify_validated` 接收返回 `Valid` 或 `Invalid` 的函数，按遍历顺序收集独立分支的问题。Prism 默认跳过不匹配分支，`require_match=True` 将不匹配报告为 `NonMatch`。

`patch(edit(lower, 20), edit(upper, 30))` 将两个位置的修改准备成一个可复用的 callable。同一父对象的字段在一次重建中写入，父级校验看到的是最终组合。`edit_with` 的函数读取原始焦点。内置位置支持字典键、列表下标、`dataclass_field` 和可选的 Pydantic 字段。[a2 API 与示例](docs/a2-api.md)

## 顺序异步更新

同一个 optic 可以解释成接收异步 callback 的可复用操作：

```python
import asyncio
from lenspy import each_list, item


async def increment(value: int) -> int:
    await asyncio.sleep(0)
    return value + 1


counts = each_list(dict[str, int]) >> item("count", int)
update = counts.modify_async(increment)
assert update.compile() is update

changed = asyncio.run(update([{"count": 1}, {"count": 2}]))
assert changed == [{"count": 2}, {"count": 3}]
print(update)
```

在已有的 async 函数中使用 `await update(source)`，也可以将它产生的 coroutine 交给 `asyncio.create_task`。`AsyncUpdate` 本身可以复用，每次调用都创建新的 coroutine。`bound.modify_async(fn)` 提供同样的绑定便利入口。callback 可以是 `async def`，也可以是返回 `Awaitable[B]` 的普通函数。

焦点按遍历顺序逐个等待。异常或取消会停止后续 callback，当前 callback 自己管理的 `async with` 会沿普通取消路径清理。同步 `.then(fn)` 在更新完成后计算下一步，`.then_async(fn)` 等待下一步。`modify_async` 返回普通更新结果，`modify_result` / `modify_validated` / `patch` 继续使用各自的同步合同。

默认快路径直接逐项等待；不透明的同步 `wander` 与参考遍历需要先记录有限的执行指令，因此可能提前枚举源结构。两种后端都在执行到焦点时才创建其 awaitable。等待期间调用方应保持借用的输入结构稳定。[完整异步合同](docs/async.md) · [可运行示例](examples/async_records.py)

### 异步短路与累积校验

`modify_result_async(fn)` 等待返回 `Ok` 或 `Err` 的 callback，在第一个 issue 处停止。`modify_validated_async(fn)` 等待返回 `Valid` 或 `Invalid` 的 callback，按访问顺序收集独立分支的 issue。绑定对象提供同名便利方法。两者都沿用同步更新的路径与匹配规则，普通异常和取消沿当前调用传播。 [完整合同](docs/async-effects.md) · [可运行示例](examples/async_effects.py)

### 异步批量重建

`patch_async` 与同步 Patch 共用地址计划；一次读出原焦点，按声明顺序逐个计算替换，全部成功后才合并同一父级的写入：

```python
from lenspy import Invalid, Valid, edit, edit_with_async, item, patch_async

async def increment(value: int) -> int:
    return value + 1

update = patch_async(
    edit_with_async(item("lower", int), increment),
    edit(item("upper", int), 21),
)
# 在 async 函数中，await update({"lower": 10, "upper": 20})
# 返回 Valid({"lower": 11, "upper": 21})
```

`edit_with_async` 产生独立的 `AsyncEdit[S]`；`patch_async` 可以混用现有 `Edit[S]`，返回 `AsyncUpdate[S, Validated[S]]`。编辑阶段首个显式拒绝停止后续编辑，同步 adapter 只重建各受影响父级一次；完整候选成功时支持 `validate` 或 `validate_async`。普通异常、取消、路径前缀及借用合同不变，不引入并发。[完整 Async Patch 合同](docs/async-patch.md) · [模型不变量示例](examples/async_effects.py)

## 接入已有 dataclass

模型保持普通 dataclass。外部 `Field[S, A]` 描述如何读取和重建一个字段：

```python
from dataclasses import dataclass
from lenspy import Field, dataclass_field, field


@dataclass(frozen=True, slots=True)
class User:
    name: str
    age: int


class UserFields:
    age: Field[User, int] = dataclass_field(User, "age", int)


age = field(UserFields.age)
birthday = age.modify(lambda n: n + 1)

user = User("Louis", 25)
assert birthday(user) == User("Louis", 26)
assert age.bind(user).view() == 25
```

`dataclass_field` 是一个窄的便利接口：字段必须存在、参与初始化，并且解析后的注解与传入的具体类一致。它不从任意字符串推断静态字段类型；`focus_type` 是显式的类型见证。联合类型、参数化容器和特殊重建应直接声明 `Field`：

```python
from dataclasses import replace

name = Field[User, str](
    "User.name",
    lambda user: user.name,
    lambda user, value: replace(user, name=value),
)
trim_name = field(name).modify(str.strip)
```

dataclass 重建采用 `dataclasses.replace`，会执行模型初始化及 `__post_init__`。需要额外 `InitVar` 或自定义构造参数的模型，应提供专门的 `Field.put`。这里不自动执行值校验或类型转换。

完整可运行例子见 [examples/records.py](examples/records.py)。

## 只读计算与绑定

`root(Model)` 为普通 lambda 提供模型类型上下文；`.select()` 创建只读计算，不推断反向写回函数：

```python
from lenspy import root

name_length = root(User).select(lambda user: len(user.name))
assert name_length.view(user) == 5
assert name_length.bind(user).view() == 5

read_length = name_length.as_callable()
assert list(map(read_length, [user])) == [5]
```

`Root.field(token)` 与 `field(token)` 使用同一个显式字段合同。`Getter` 的绑定对象提供 `view`，`Fold` 的绑定对象提供 `collect` / `preview`；只读对象没有更新接口。

## 自定义 Profunctor 组合

已有基本组合操作可以构建新 optic，无需新增路径节点。例如，以 `first` 聚焦二元组左侧：

```python
from typing import Any
from lenspy import PLens, custom_lens


def left_recipe(p: Any, body: Any) -> Any:
    return p.first(body)


left: PLens[tuple[int, str], tuple[str, str], int, str] = custom_lens(
    left_recipe,
    name="pair.left",
)
assert left.modify(str)((1, "tag")) == ("1", "tag")
assert left.view((1, "tag")) == 1
```

`custom_lens`、`custom_affine`、`custom_traversal` 是高级扩展入口。Python 中的高阶类型擦除集中在 recipe 边界，公开 optic 必须有明确的类型声明。扩展作者负责遵守所声明的 optic 种类、遍历顺序与组合规律；运行时不证明任意 recipe 的正确性。

## 对象与能力

| 类型 | 能力 |
|---|---|
| `PLens[S,T,A,B]` | 单焦点读取和更新 |
| `PPrism[S,T,A,B]` | 分支匹配、构造和更新 |
| `PAffineTraversal[S,T,A,B]` | 零个或一个焦点 |
| `PTraversal[S,T,A,B]` | 有限多焦点访问与更新 |
| `Getter[S,A]` / `Fold[S,A]` | 只读计算与多焦点观察 |
| `Read[S,A]` / `Update[S,T]` | 可复用的普通 callable 操作 |
| `AsyncUpdate[S,T]` | 可复用的顺序异步操作，每次调用产生 `Coroutine[...,T]`（也承载 Async Patch 的 `Validated[S]`） |
| `Edit[S]` / `AsyncEdit[S]` | 同一根类型的可寻址批量编辑，显式区分普通与 awaited callback |
| `Field[S,A]` | 外部模型的类型化访问与重建描述 |

`Lens[S,A]`、`Prism[S,A]`、`AffineTraversal[S,A]`、`Traversal[S,A]` 是源与目标类型相同的常用别名。改变整个列表的元素类型通过四参数接口表达；普通模型字段的写入保持模型声明的字段类型。

## 行为合同

- 创建 optic、准备操作和 `repr` 不执行焦点上的用户 callback，也不读取业务源；高级 recipe 在准备阶段被解释，`dataclass_field` 构造时解析模型注解。
- `Read` / `Update` / `CheckedUpdate` / `AsyncUpdate` 保存的描述最多 2,048 字符，截断保留 `...`；长 `.then` 链不会继续复制不断增长的描述。执行仍是普通嵌套调用，这个表示上限不保证任意深度调用栈安全。
- 默认更新采用重建，保留原输入；用户 callback 自己修改可变焦点时，框架不提供隔离。
- 未修改的分支可以共享；不会自动保持任意对象图的全部别名关系。
- callback 按遍历顺序运行，异常向上传播；先前发生的外部副作用不回滚。
- Prism 的 `Miss[T]` 携带未匹配分支的目标值，`Hit[A]` 携带匹配焦点。
- 绑定对象持有源对象的引用，不是自动创建的数据快照。
- 有限结构 Traversal 与单次消费的记录流是不同接口。

## 当前阶段

`0.1.0a7` 完成顺序 Async Patch，解决逐次异步 Lens 更新使中间模型违反跨字段不变量的问题；继续保持共享准备与失败代数、独立 runner。此次审阅补齐被动、有界的操作描述、MIT 许可与 issue 模板，并将验收推进到真实 FastAPI 项目的更新接口。

性能对照区分保留 callback 协议的手写、内联当前业务规则的手写，以及项目原生实现。历史 a5/a6 的 checked 微基准衡量库内部改进，不表示真实应用应引入 LensPy。真实项目实验保留原生 ORM 更新，另将 LensPy 与相同候选校验合同的 `dict` 合并直接比较；完整改动量和每请求准备成本均计入。参见 [a7 审阅与端到端结果](docs/review-0.1.0a7.md) 和 [复现实验](benchmarks/realworld/README.md)。

[a7 发布说明](docs/release-0.1.0a7.md) · [a6 合并后源码审阅与复测](docs/review-0.1.0a6.md) · [a6 解释器研究](docs/effect-interpreters-a6.md) · [变更记录](CHANGELOG.md) · [架构说明](docs/architecture.md)

## 许可与反馈

LensPy 使用 [MIT License](LICENSE)。错误报告、功能建议和性能比较分别提供 issue 表单；性能问题请同时提供真实使用场景、最简合理手写方案、完整改动量和原始测量数据。
