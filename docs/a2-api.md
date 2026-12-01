# LensPy 0.1.0a2 API

本页记录 a2 合同。a3 的 Pydantic 字段读取、候选隔离与重复地址变化见发布说明。[a3 发布说明](release-0.1.0a3.md)

## Checked 更新

| 入口 | 焦点函数 | 整体结果 |
| --- | --- | --- |
| `optic.modify_result(fn, require_match=False)` | `A -> Result[B]` | `CheckedUpdate[S, Result[T]]` |
| `optic.modify_validated(fn, require_match=False)` | `A -> Validated[B]` | `CheckedUpdate[S, Validated[T]]` |

`Result[A]` 是 `Ok[A] | Err`。`Validated[A]` 是 `Valid[A] | Invalid`。`Ok` 和 `Valid` 暴露 `.value`，`Err` 暴露 `.error`，`Invalid` 暴露非空的 `.errors` 元组。两种操作对象可重复调用，也可交给 `map`。`.compile()` 返回同一已准备对象。

| Issue | 触发条件 |
| --- | --- |
| `MissingStructure(path)` | 实际的字典键、列表下标或适配器声明字段缺失 |
| `NonMatch(path)` | `require_match=True`，Prism、affine 或自定义 `right` 产生 `Miss` |
| `ValidationFailure(message, path=(), code="invalid")` | 焦点函数、模型校验或重建器明确拒绝输入 |

`Path` 是从外层到内层排列的 `tuple[Segment, ...]`，根路径为 `()`。字典键、列表下标和模型属性的种类分别为 `key`、`index` 和 `field`。一般 Lens、Prism 和 affine 的名字以 `optic` 段表示。自定义 `wander` 的访问顺序以零起始的 `visit` 段表示。低级 `dimap`、`first` 和 `right` 会保持当前路径，以便支持会变换输入形状的 recipe。

焦点函数可返回带相对路径的 issue。LensPy 会以焦点地址为前缀。重建器抛出的 `ValidationRejected(first, *more)` 使用相对父级地址，因此跨字段不变量可以定位到父级或另一个字段。声明字段的 getter 发现字段缺失时，地址定位到该字段。通用 getter、matcher 或 callback 抛出的普通 Python 异常会以原异常向上传播。传入错误容器类型会抛出 `TypeError`。

默认的分支选择遵循普通 Prism 语义。遇到 `Miss(target)` 时保留该分支的 target，并跳过焦点函数。严格匹配模式在相同位置产生 `NonMatch`。空 traversal 的成功结果保留空容器，严格匹配模式下也适用。

`modify_result` 在第一个 issue 处中止访问，后续 getter、matcher 和焦点函数均不执行。`modify_validated` 继续访问独立分支。已失败子树的重建被跳过，成功子树的重建仍可执行并报告本地业务错误。任何 issue 都会让整个操作返回失败值。

## 批量修改

```python
from dataclasses import dataclass
from lenspy import Valid, ValidationFailure, ValidationRejected, dataclass_field, edit, field, patch


@dataclass(frozen=True)
class Window:
    lower: int
    upper: int

    def __post_init__(self):
        if self.upper - self.lower != 10:
            raise ValidationRejected(ValidationFailure("窗口宽度必须为 10"))


lower = field(dataclass_field(Window, "lower", int))
upper = field(dataclass_field(Window, "upper", int))
move = patch(edit(lower, 20), edit(upper, 30))

original = Window(1, 11)
assert move(original) == Valid(Window(20, 30))
assert original == Window(1, 11)
```

- `edit(optic, value)` 和 `edit_with(optic, fn)` 返回 `Edit[S]`。位置可以由 `item`、`at_index` 和适配器字段组合。对于 `at_index`，传入非负整数，索引必须已经存在。通用 Lens、直接构造的 `Field`、Prism 和 traversal 缺少批量重建协议。
- `patch(first, *edits, validate=None)` 返回 `Patch[S]`，执行结果为 `Validated[S]`。重复地址和祖先与后代重叠会在准备时抛出 `ValueError`。
- 执行先按编辑顺序解析源地址，复用已经读取的共同前缀。地址全部可用后，编辑函数按声明顺序各执行一次，接收原始焦点。前两个阶段在首个结构问题或显式拒绝处停止。
- 位置解析和编辑成功后，自底向上重建。独立父级按第一次出现的顺序处理，每个受影响的父级地址最多重建一次。兄弟父级的显式校验失败会累积，依赖失败子树的祖先不会重建。
- `validate(candidate)` 在根候选重建成功后执行一次，可返回 `Valid(normalized_candidate)` 或 `Invalid(issues)`，也可抛出 `ValidationRejected`。失败时调用方拿到 issue，原始输入保留。callback、构造器和验证器应对借用的值保持只读，外部副作用由调用方管理。

普通 `view`、`set` 和 `modify` 保留 a1 的异常和选择语义。`Update.then` 仍然逐步执行，每一步都重建并可触发模型校验。需要合并同一父对象的多个修改时使用 `patch`。

## Pydantic 字段

安装 `pydantic` extra 后，从 `lenspy.pydantic` 导入 `pydantic_field(model, name, focus_type)`。它返回可组合的 `Field[S, A]`。使用声明的 Python 字段名和与模型声明匹配的类型见证，例如 `int` 或 `list[User]`，也支持 `RootModel` 的 `root`。字段约束仍由 Pydantic 执行。

重建以存储的 Python 字段值、允许的 extras 和本次变更生成输入。普通模型以字段名校验，`RootModel` 传入最终根值。校验会运行模型及字段 validators。私有属性、缓存和原来的 `model_fields_set` 状态遵循新建模型的行为。模型 validators 应接受已有字段的 Python 值。需要外部专用输入格式的字段，例如经过解析的 `Json[T]`，需要应用提供自己的转换。

在普通写入中，Pydantic 的 `ValidationError` 转换为 `ValidationRejected` 并作为异常链的 cause。Checked 更新和 patch 返回结构化 issue，`.code` 保留 Pydantic 的错误类型。`loc` 中已知的首级字段为 `field` 段，更深的原生位置用 `validation` 段保留，模型级错误定位到当前模型。传入的嵌套模型实例遵循其 schema 的重验证规则。[Pydantic model_validate](https://docs.pydantic.dev/latest/api/base_model/#pydantic.BaseModel.model_validate) · [Pydantic revalidate_instances](https://docs.pydantic.dev/latest/api/config/#pydantic.config.ConfigDict.revalidate_instances)
