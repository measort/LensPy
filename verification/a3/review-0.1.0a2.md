# LensPy 0.1.0a2 源码审阅

## 原件与审阅范围

资料空间按版本和项目名搜索，查到一个匹配的 LensPy a2 源码 ZIP。界面也提示部分结果无法加载。所审 ZIP 的 SHA-256 为 `b39cab3ebc07b656b48b397d744da9d4aeea3d79b1f0809d7ad2cc8549dcfb63`。57 个文件包括 10 个 Python 模块、`py.typed`、五份文档、测试、示例、基准与验证记录。ZIP 内没有 wheel。进入本轮时，工作区已有七处基线差异，详见哈希及目录核对记录。[资料空间 a2 原件](https://chatgpt.com/space/file/libfile_e4c8d31fedb481919630e0bf332a0ae1) · [原件核验](a2-artifact.txt)

另行审阅工作区的 `lenspy-0.1.0a2-py3-none-any.whl`。其 SHA-256 为 `97ae6b36443ba5458eb98b1da647443dedff0079e35f1d8c8abd06b5251f01af`，包内模块和 `py.typed` 与 ZIP 逐字节一致，`RECORD` 每个条目的摘要和大小均通过核对。a1 架构对照使用资料空间的 a1 源码 ZIP，SHA-256 为 `9ffa2f0b383bb0b714be4c9abe5cea18b9e77e4a51dc658c3033c97da6a43517`。[资料空间 a1 源码](https://chatgpt.com/space/file/libfile_a5b72afe26e48191bfe1648c43e80e71)

## 缺陷与限制

以下行号来自 a2 ZIP。P1 表示会破坏核心正确性，P2 表示特定输入下的用户可见错误或限制，P3 表示较少见的边界失败。

| 级别 | a2 代码位置 | 实际复现与影响 |
| --- | --- | --- |
| P1 | `src/lenspy/pydantic.py:44–62` | 父模型验证输入复用了原模型的嵌套对象。子模型的 after validator 就地归一化后，父模型拒绝候选。Patch 返回 `Invalid`，原模型嵌套值仍由 2 变成 3。 |
| P2 | `src/lenspy/pydantic.py:51–62` | 声明字段通过别名 `n` 取得 4，同名 extra `number` 为 99。只修改另一个字段也会丢掉该 extra，成功结果看起来正常。 |
| P2 | `src/lenspy/fields.py:129–137` | 删除上述模型已存储的 `number` 后，属性查找回退到同名 extra。普通读取返回 99，checked callback 收到 99，patch 返回成功。声明字段缺失应在读取阶段报告。 |
| P2 | `src/lenspy/_patches.py:107–122` | CPython 3.15.2 上，用同一个 NaN 键分别构造两条 `item` optic，可以绕过重复地址检查。两个回调都运行，后一次写入覆盖前一次。3.12.13 会拒绝同一批次。原因是该地址使用 `Segment` 的 dataclass 相等性，较新的实现逐字段比较。字典查询对同一个键对象保留身份匹配。 |
| P2 | `src/lenspy/_patches.py:128–143` 与 `src/lenspy/pydantic.py:62` | 更新嵌套 Pydantic 叶时，叶模型重建运行 after validator，父模型验证期间又运行一次。把焦点设成 10，最终得到 12。这是每个父级重建一次与整个 schema 中 validator 次数之间的语义边界。 |
| P3 | `src/lenspy/_display.py:80–99` | 1,100 层无法自动展平的 `functools.partial` 在准备操作时触发 `RecursionError`，焦点 callback 尚未执行。 |

Pydantic 问题在 2.11.0 和 2.14.4 复现。下列记录包含解释器版本和可重跑的探针。[复现脚本](reproduce_a2.py) · [复现日志](a2-reproduction.txt) · [Pydantic validators](https://docs.pydantic.dev/2.11/concepts/validators/) · [Pydantic 实例重验证](https://docs.pydantic.dev/2.11/api/config/#pydantic.config.ConfigDict.revalidate_instances)

## a1 架构与兼容性

`FunctionP`、`FastP` 和 `VisitP` 继续解释 a1 的 recipe。a2 新增 checked 解释器与可寻址 patch 计划。a1 的 39 个显式导出均可用，其原始 30 项行为用例在 a1 和 a2 源码上均通过。31 个可内省签名中有 27 个完全相同，另外四个 optic 类构造器增加了可选内部关键字 `_slot_plan`。正常调用的参数合同兼容。[兼容性日志](compatibility.txt)

## 错误语义、短路和累积

通过 `MissingStructure`、`NonMatch` 与 `ValidationFailure` 分别表示结构缺失、要求匹配时的分支未命中与业务拒绝，普通 Python 异常传播。Result 在首个 issue 停止，覆盖 eager 自定义 walk 和后续 getter 的情况。Validated 按遇见顺序累积独立分支的问题，跳过依赖失败值的重建。Pydantic 声明字段被 extra 替代的例外见上表。

## Patch、Pydantic 与回调顺序

内置 patch 先从原值解析地址，然后按声明顺序运行编辑回调，最后自底向上重建。测试覆盖每父地址一次重建、兄弟字段联合验证、根验证仅在候选成功重建后运行，以及独立父级错误累积。Pydantic 已有完整输入验证和结构化错误转换，测试覆盖普通别名、序列化排除字段、extras、RootModel 和嵌套路径。上表所列输入仍会破坏原子性、字段定位或重叠判断。

## 表示与 Lens laws

原测试覆盖 `repr` 不调用焦点 callback 或自定义表示、不消费迭代器，以及精确字典和 dataclass 的 Get–Put、Put–Get、Put–Put 三条 laws。Prism 的 laws 在匹配域内验证。会归一化值或拒绝某些组合的 Pydantic 字段只在模型允许且满足等式的取值域内具有这些 laws。

## 严格类型与打包元数据

CPython 3.12.13 上重跑 ZIP 源码的 57 项测试。用 mypy 2.4.1 和 Pyright 1.1.414 strict 检查全部包实现和 42 条正向类型断言，两者均拒绝 18 个预期错误位置。wheel 为 `py3-none-any`，声明 Python ≥ 3.12，核心依赖为空，`pydantic>=2.11,<3` 为可选 extra。[运行日志](a2-runtime.txt) · [类型检查日志](a2-typing.txt)

## a3 优先级

优先修复 Pydantic 候选隔离、声明字段定位和 extra 静默丢失，同时修复批量地址等价性与 callable 描述深度。嵌套 schema 的验证调用次数沿用 Pydantic 行为。把已经重建的子实例转换为给父 schema 的原始输入，会影响实例重验证、子类型和错误地址，需要单独设计。顺序异步与有界并发留待后续阶段。
