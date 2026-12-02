# 变更记录

## 0.1.0a7

- 推送后审阅：为所有准备好的操作统一描述总长上限及 `str` 子类归一化；补齐直接构造与长组合链的被动 `repr` 回归。描述限长在构造时完成，不只截断最后输出。
- 补充 MIT LICENSE、SPDX 分发元数据和三类 issue 表单；wheel 门槛校验实际许可证文件。
- 修正基准解释：分开相同 callback 协议与内联业务规则的手写对照，验证基准自己的顺序、短路、路径与取消合同。固定真实 FastAPI 项目、实际更新路由、上游改动量和请求级测量，加入独立集成 CI；详见 [审阅结果](docs/review-0.1.0a7.md)。
- 新增 `edit_with_async` / `AsyncEdit[S]` 和 `patch_async`，支持混合同步与顺序等待的批量编辑，并返回现有 `AsyncUpdate[S, Validated[S]]`。所有地址先解析，编辑读取原焦点、按声明次序等待，父级只重建一次。
- 复用同步 Patch 的地址树、读取计划、checked 拒绝与重建。支持可选同步 `validate` 或异步 `validate_async`，不探测或自动等待普通载荷；原同步 Patch 合同不变。
- 补齐混合编辑、路径、短路、取消/重用、Pydantic 最终候选、纯 disjoint patch 等式和正负类型合同；明确累积 issue 的结合律不能任意重排可拒绝的重建。
- 核实 a6 实际 main 合并与 CI，从精确 a5/a6 源码独立复测；增加原始 Async Patch 基准与同步 Patch 比较。

[a7 发布说明](docs/release-0.1.0a7.md) · [Async Patch 合同](docs/async-patch.md) · [a6 审阅](docs/review-0.1.0a6.md) · [原始基准](verification/a7/patch-benchmark.json)

## 0.1.0a6

- 普通、visitor、checked 与 async 解释在准备阶段共享参数化 Profunctor / Applicative 代数；同步和异步继续使用独立直达 runner，不引入动态 awaitable 分派或全局 AST。
- Result / Validated 的成功类型与拒绝策略提前绑定。checked 列表下标延迟到拒绝时转换为 `Segment`，静态路径后缀复用；错误组共用一次路径转换，内置 issue 直接复制字段并保留扩展 issue 的重建合同。
- 已知 arity 的 checked 及 Patch 调用避免可变参数打包；单 `at_index` 更新直接复制一次列表。Patch 的原焦点读取、一次父级重建与校验顺序不变。
- 增加跨 runner 差分、代数定律、路径与同步隔离回归及类型合同；对精确 a4/a5/a6 源码、手写实现和共享 generator 内核测量准备与重复执行成本。

[a6 发布说明](docs/release-0.1.0a6.md) · [设计与实测](docs/effect-interpreters-a6.md) · [原始基准](verification/a6/benchmark.json)

## 0.1.0a5

- 增加 `modify_result_async` 和 `modify_validated_async`。前者在首个带路径的 issue 处停止，后者按访问顺序累积独立验证错误。两者都返回可复用的 `AsyncUpdate`，绑定对象也提供对应便利方法。
- 修复 `Invalid.errors` 引用可变容器后被清空的问题。空的显式拒绝在 checked 执行时会抛出 `ValueError`。
- CI 使用同一个构建产物运行隔离的 Python 和 Pydantic 矩阵，并提供 wheel 与 sdist 下载。

[a5 发布说明](docs/release-0.1.0a5.md) · [异步效果合同](docs/async-effects.md)

## 0.1.0a4

- 新增 `modify_async`、绑定对象的异步更新和可复用的 `AsyncUpdate`；支持同步 `.then`、异步 `.then_async`、两种后端与描述性 `repr`。
- 默认派生操作按焦点顺序直接 `await`；通用同步 `wander` 通过执行局部的有限 Applicative 指令表接入，保持 callback 顺序并避免提前创建协程。异常和取消向调用方传播。
- 限制函数名称元数据长度；为 checked 执行器与 Patch 内部计划补齐被动、有界的诊断表示。
- 增加异步正负类型合同、分发安装检查、可复现异步基准和 GitHub CI。开发 extra 现在包含两个类型检查器和 `build`。

[a4 发布说明](docs/release-0.1.0a4.md) · [异步合同](docs/async.md) · [a3 源码审阅](docs/review-0.1.0a3.md)

## 0.1.0a3

- Pydantic 重建在 schema 验证前深拷贝候选输入，隔离验证器对嵌套数据的就地归一化。普通模型与 RootModel 都适用。
- Pydantic 字段从声明字段的存储读取。声明字段缺失时，checked 与 patch 报告 `MissingStructure`。名称模式无法同时表示声明字段及同名 extra 时，改为报告 `shadowed_extra`。
- Patch 按底层容器的键等价性判断地址重叠。同一个 NaN 键对象的两条独立 optic 会在准备阶段被拒绝。
- 限制嵌套 callable 描述的深度，准备普通、checked 或批量更新时可处理深层 `functools.partial`。

[a3 发布说明](docs/release-0.1.0a3.md) · [a2 源码审阅](verification/a3/review-0.1.0a2.md)

## 0.1.0a2

- 新增 `modify_result` 和 `modify_validated`，支持带路径的短路和累积执行。可用 `require_match=True` 要求每个经过的 Prism 或 affine 分支匹配。
- 新增 `at_index`、`edit`、`edit_with` 和 `patch`，组合多个现有位置的修改并按父级重建。批量修改可附加一个接收完整候选值的验证函数。
- 新增可选的 `lenspy.pydantic`，以最终候选的 Python 值运行 Pydantic v2 模型校验并转换错误位置。
- 补齐描述对象读取类和方法元数据时的隔离，避免自定义描述符和字符串子类在生成描述时执行。

a1 的公共普通读写、两种 plain 更新后端、异常和对象表示调用方式可直接沿用。使用结构化错误时可按需改用新入口。[API](docs/a2-api.md) · [设计说明](docs/a2-design.md)

## 0.1.0a1

首个可安装开发版，包含类型化 Lens / Prism / Traversal、只读 Getter / Fold、可复用操作和显式 dataclass 字段接入。[a1 阶段记录](docs/milestone-0.1.md)
