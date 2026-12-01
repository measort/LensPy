# 变更记录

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
