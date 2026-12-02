# 架构与当前边界

## 三个阶段

1. **组合**：创建带类型关系和描述信息的 optic。这个阶段不访问业务数据。
2. **准备**：选择解释器与效果策略，将 focus callback 提升成整体程序，包装为可读的 `Read` / `Update` / `CheckedUpdate` / `AsyncUpdate`。Patch 另外准备地址树和读写计划。
3. **执行**：将普通数据交给已准备好的 callable。同步操作直接返回结果，异步操作在 coroutine 被等待时访问数据、执行 callback 和重建。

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

## 异步执行

a4 为同一开放 recipe 增加独立的 `AsyncFunctionP` / `AsyncFastP`。已知派生操作直接等待焦点，普通同步解释器不承担异步分派。`AsyncUpdate` 包装一个可复用程序，每次调用创建独立 coroutine。[异步合同](async.md)

同步的自定义 `wander` 无法在自身的 Python 调用栈中直接 `await`。异步回退因此在每次执行时先记录 Applicative 指令，再按 Python walk 的构造次序迭代求值；指令值可以被复用，callback 只在到达对应 effect 时执行。这保留开放扩展能力，但需要与指令数成正比的暂存空间。内置 `each_list` 快路径直接循环，不使用该指令表。

a5 增加路径感知的顺序异步解释器。Result 在首个 issue 处退出，Validated 使用执行局部的列表按访问顺序累积问题。两者共用同步 checked 执行的路径、结果拆箱和重建门槛，也复用 a4 的延迟指令表。对应的公开接口以不同结果类型约束 callback。 [异步效果合同](async-effects.md)

## a6：共享结构和效果，分离执行表示

准备层中，`ProfunctorP[P]` 记录同一套基本/派生操作合同，`P` 是具体后端产出的 callable 表示；`Applicative[V]` 约束通用 walk 的值组合。同步与异步参考后端共享派生操作，不再用同步解释器作为异步解释器父类。`_CheckedAlgebra` 为两种 checked runner 共同准备地址及派生操作，`Run` / `_CheckedApp` 共享失败语义。没有新增公开类型或运行时 HKT/Protocol 检查。

效果策略在准备时选择。checked 成功焦点直接拆箱；内部路径复用静态后缀，以原始整数表示已知列表下标，只有错误发生时构造公开的 `Path`。已知 arity 调用避免临时参数元组；直接 runner 仍内联失败依赖的重建抑制。同步操作不承担 coroutine 创建、awaitable 检测或每焦点统一解释循环的成本。异步操作仍惰性执行、逐个 await，通用 walk 仍使用有限 tape；普通异常及取消传播不变。

Patch 保留单父级重建树，复用 checked 拒绝处理而不变成逐焦点写入的 Traversal；异步 Patch 和有界并发不是本次改动。关于 generator 统一内核的实测代价、checked 性能、准备成本及后续计划，见 [a6 效果解释设计](effect-interpreters-a6.md)。

## a7：复用 Patch 地址计划，分离顺序编辑执行

[a6 合并后审阅](review-0.1.0a6.md) 验证了 checked 优化的实际收益及定律边界，并复现了模型跨字段不变量无法由逐次异步 Lens 重建满足的场景。

`patch_async` 复用同步 Patch 的 `_prepare_plan`、`_read_values`、`_commit` 与根 validator 结果规则；prepare 时解释 `Edit` / `AsyncEdit` 的不同 callback 表示、解析地址树。同步 Patch 继续直接执行，Async Patch 按序 await，不建立新的通用 recipe AST、计划缓存或调度器。混合同步编辑的 async 适配只存在于异步计划中，不通过检测 payload 是否 awaitable 来分派。运行局部值及 `Run` 不保存在计划中。

所有焦点先读取，所有编辑成功后才按依赖重建，每个父节点一次；只在根成功后运行最终 validator（同步或异步），保持 Pydantic/普通异常/取消的各自边界。参见 [Async Patch 合同](async-patch.md) 和 [a7 测量](release-0.1.0a7.md)。

## 依据

- [Profunctor Optics: Modular Data Accessors](https://www.cs.ox.ac.uk/people/jeremy.gibbons/publications/poptics.pdf)
- [标准 `Traversing` / `wander`](https://hackage-content.haskell.org/package/profunctors-5.6.2/docs/Data-Profunctor-Traversing.html)
- [Python dataclasses](https://docs.python.org/3/library/dataclasses.html)
- [分发 Python 类型信息](https://typing.python.org/en/latest/spec/distributing.html)
