# LensPy 0.1.0a2 设计说明

## 一个 optic 与三种执行解释

a1 的 `FunctionP`、`FastP` 和 `VisitP` 分别解释参考更新、专门化更新和只读访问。a2 在同一 recipe 上增加 checked 解释。已有 recipe 使用的 `dimap`、`first`、`right`、`wander` 和派生原语仍然可用。普通操作执行时不分配路径或业务结果对象，可寻址的字段信息在准备阶段保存。

checked recipe 将焦点函数提升为接收值、路径和本次执行状态的程序。Result 遇到第一个 issue 时用内部控制信号退出，可中止已经进入的 eager `wander`。自定义 walk 必须传播这个信号及用户异常。累积模式的 Applicative 使用 `pure`、`map` 和 `lift2`。失败标记会抑制依赖该值的重建，单次执行的 issue 列表保留发现顺序。这样左结合的遍历无需反复拼接错误元组。普通读取仍由独立 visitor 解释。

Missing、分支选择和业务拒绝分别在结构访问、匹配和校验边界处理。读取普通 dict 使用缺失标记区分空键位和键对象抛出的异常。任意 getter 的 `KeyError` 和任意 validator 的 `TypeError` 按 Python 异常传播。应用代码可显式抛出 `ValidationRejected`，以便返回普通值的重建接口也能报告一个或多个业务问题。

## 批量重建与顺序

地址元数据随可组合 Lens 保存，创建分支组合时避免提前展开整条地址。准备 patch 时将地址合成前缀树并检查重叠。执行时先读取树上的原始位置，再单独运行编辑回调，最后自底向上重建。父对象的重建函数接收所有子变更，因此每个父地址最多调用一次。共享引用上的不同地址仍可独立编辑。

黑盒 Lens 的 setter 只能接受一次焦点替换，无法安全合并两个 sibling setter。批量接口要求可以用一个重建操作接收所有兄弟位置。a2 使用已有的严格 dict/list 合同、`dataclasses.replace(source, **changes)` 和 Pydantic 的模型验证输入。dataclass 的 `__init__` 与 `__post_init__` 对最终同级字段运行。可选根级验证器看到还原后的整体候选值。

## Pydantic 验证边界

`model_copy(update=...)` 信任更新数据。把模型实例传给 `model_validate` 也会受 `revalidate_instances` 配置影响。适配器使用完整的 Python 字段输入，借助 Pydantic 2.11 加入的名称和别名选项调用 `model_validate`。直接使用存储值可以保留序列化排除字段，并避开序列化器的表示变换。Pydantic 自身可以根据 schema 重验证嵌套实例并归一化字段，这些行为会在最终候选上发生。LensPy 的重建次数保证以其调用的父级重建器为单位。[Pydantic model_copy](https://docs.pydantic.dev/latest/api/base_model/#pydantic.BaseModel.model_copy) · [Pydantic revalidate_instances](https://docs.pydantic.dev/latest/api/config/#pydantic.config.ConfigDict.revalidate_instances)

## 静态类型和公开表示

Checked 更新沿用 `S, T, A, B`。两个结果族独立，调用方可从结果变体安全提取成功值或 issue。批量编辑以 `Lens[S, A]` 作为自由函数参数，mypy 和 Pyright 都可以检查源与目标类型相同、焦点读写类型相同。异构字段可以加入同一 `Patch[S]`，但其根类型必须一致。访问能力由已生成的地址元数据在准备时验证。

`CheckedUpdate`、`Edit`、`Patch` 和 issue 的 `repr` 使用准备时描述或有界的数据表示。普通的公开对象保留既有格式。类名访问直接使用 Python 的内置描述符，避免执行业务元类中同名的描述符。

## 下一阶段

顺序异步更新需要验证等待位置、异常传播、取消清理和异步资源生命周期。同步 Result 的短路和校验路径可作为可观测基线。显式有界并发放在顺序异步之后。任意自定义 grouped adapter、批量 traversal 和运行时生成代码也留给后续版本。
