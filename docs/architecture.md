# 架构与当前边界

## 三个阶段

1. **组合**：创建带类型关系和描述信息的 optic。这个阶段不访问业务数据。
2. **准备**：选择解释器，将 focus callback 提升成整体程序，包装为可读的 `Read` / `Update`。
3. **执行**：将普通数据交给已准备好的 callable。容器访问、callback 和实际重建发生在这里。

默认采用闭包专门化。基础解释器为优化提供可复核的默认语义；代码生成不是这个 alpha 的执行依赖。

本版本已经实现这三个运行阶段。按项目路线图，已完成核心语义与同步执行的基础工作；类型化公共接口与显式模型字段也已可用。schema 字段命名空间的自动生成仍属于后续工作，公开 optic 种类尚未包含独立的 Iso 类型。

## 能力组合

| 外层 / 内层 | Lens | Prism | Affine traversal | Traversal |
|---|---|---|---|---|
| Lens | Lens | Affine traversal | Affine traversal | Traversal |
| Prism | Affine traversal | Prism | Affine traversal | Traversal |
| Affine traversal | Affine traversal | Affine traversal | Affine traversal | Traversal |
| Traversal | Traversal | Traversal | Traversal | Traversal |

公开类型接口保留这个区别。内部 Profunctor 字典使用少量类型擦除来表达 Python 原生类型系统无法直接表达的高阶抽象；这个边界不扩散到常用的读取和更新签名。

## 派生操作与通用回退

基本能力为 `dimap`、`first`、`right`、`wander`。Lens、Prism、字典键和列表遍历具有默认的基本操作展开。快速后端可以覆盖已知派生操作，仍由相同语义约束其执行。

`wander` 接受标准 Applicative 遍历程序。准备阶段可以消除 optic 组合的解释成本，但未知的遍历程序内部仍可能保留 Applicative 调用。不能将“已准备操作”理解为所有扩展都自动消除了全部分派。

读取使用独立访问解释器，忽略重建函数。已知列表遍历可以逐个发送焦点，并在 visitor 要求停止时立即结束。对自定义 `wander` 的提前终止，内部使用控制流异常；扩展程序不得吞掉该异常或继续执行后续焦点。

## 字段与模型

`Field[S,A]` 包含名称、getter 和重建函数，模型类本身不需要继承库的基类。准备、打印和绑定 token 不调用这些函数。

`dataclass_field` 只覆盖具有具体类注解且 `init=True` 的普通存储字段。类型见证在 token 构造时检查。a2 为生成的字段提供可寻址位置，允许在一次重建中更新同一 dataclass 的多个字段。可选的 Pydantic v2 适配器用最终 Python 输入调用模型的验证入口。[a2 API](a2-api.md)

`root(Model).select(getter)` 为普通 getter 提供类型上下文，保持只读；`root(Model).field(token)` 使用显式字段描述提供写回。只读绑定与可写绑定保留各自能力，不以一个 `__call__` 同时表达绑定、读取与更新。

内置 `item` / `each_list` 的类型见证用于静态类型关系，不充当逐元素验证器。它们的快速路径要求具体的普通 dict/list；模型和其他容器通过显式函数接入。

通过 `dataclasses.replace` 重建会执行模型初始化与 `__post_init__`。只有模型构造遵守对应行为合同，字段 lens 才能满足预期规律；名称和类型注解本身无法证明这些规律。

## 不同种类的失败

普通执行保留严格键访问的 `KeyError`、Prism 的 `Miss` 残值和观察用的 `Missing`。新的 checked 解释器用 `MissingStructure` 表示实际地址缺失，用 `NonMatch` 表示调用方要求匹配的分支未匹配，用 `ValidationFailure` 表示业务拒绝。`Found(None)` 和成功结果中的 `None` 都可以是合法焦点。普通 Python 异常向调用方传播。[a2 设计说明](a2-design.md)

## 后续方向

下一阶段计划加入顺序异步解释，沿用路径和顺序合同并单独验证取消与资源所有权。显式有界并发需要进一步定义遍历顺序、错误选择和取消清理。记录流可通过已经准备好的 callable 接入 Python 的流处理工具。

## 依据

- [Profunctor Optics: Modular Data Accessors](https://www.cs.ox.ac.uk/people/jeremy.gibbons/publications/poptics.pdf)
- [标准 `Traversing` / `wander`](https://hackage-content.haskell.org/package/profunctors-5.6.2/docs/Data-Profunctor-Traversing.html)
- [Python dataclasses](https://docs.python.org/3/library/dataclasses.html)
- [分发 Python 类型信息](https://typing.python.org/en/latest/spec/distributing.html)
