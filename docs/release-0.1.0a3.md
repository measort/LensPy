# LensPy 0.1.0a3

本版依据 a2 源码审阅，修复同步更新中的数据与地址正确性问题。[审阅报告与复现](../verification/a3/review-0.1.0a2.md)

## Pydantic 适配器

- 读取声明字段时使用模型已存储的值。缺失值在普通操作中抛出 `AttributeError`，在 checked 和 patch 中返回 `MissingStructure`。同名 extra 保持独立。
- 批量更新先构造完整的 Python 候选输入，深拷贝后再交给 Pydantic。成功或被拒绝时，验证器对候选可变数据的正常就地修改都在候选副本上发生。该规则也适用于传入的替换值和 RootModel。
- 候选数据需要支持 `copy.deepcopy`，自定义复制应隔离会被验证器修改的值。复制失败会传播原异常。持有不可复制资源的应用可通过显式 `Field` 提供适合自身的重建。普通容器和 dataclass 仍按各自的适配器重建。[Python 深拷贝协议](https://docs.python.org/3.12/library/copy.html)
- 允许的 extra 继续参与验证。extra 与声明字段同名时，当前按字段名构造的输入无法同时容纳两者。普通更新抛出 `ValidationRejected`，checked 与 patch 返回代码为 `shadowed_extra` 的 `ValidationFailure`。位置为模型相对路径 `Segment("validation", name)`。

LensPy 按受影响父地址调用一次重建器，同时把 Pydantic schema 的调用次序交给 Pydantic。嵌套更新可能先验证子模型，随后父模型的 schema 再运行其 validator。编辑回调与根级 `validate` 应对借用的输入保持只读，应用代码的外部副作用由调用方管理。[Pydantic validators](https://docs.pydantic.dev/2.11/concepts/validators/) · [实例重验证配置](https://docs.pydantic.dev/2.11/api/config/#pydantic.config.ConfigDict.revalidate_instances)

## 批量地址与表示

同一个字典键匹配到同一个批量地址，重复修改在准备阶段报 `ValueError`。即使键对象与自身比较为 false，字典仍可通过对象身份找到它。分开存储的两个 NaN 键可以独立编辑。

深层 `partial` 的操作描述在有限深度以 `...` 收尾。创建并打印操作都保持焦点 callback 未执行。

## 兼容性与后续范围

包要求 Python 3.12 或更高版本，核心依赖为 Python 标准库。`pydantic` extra 仍为 `>=2.11,<3`。a2 的 59 个显式导出和 48 个可内省签名均保留，a1 的 30 项与 a2 的 57 项原始测试也在 a3 上通过。顺序异步、并发和嵌套 schema 的 validator 次数设计留待后续阶段。[兼容性日志](../verification/a3/compatibility.txt)

## 验证

| 检查 | 实测结果 |
| --- | --- |
| CPython 3.12.13 源码测试 | 63 项通过 |
| Wheel 隔离安装，Pydantic 2.11.0 与 2.14.4 | 各 63 项通过 |
| Wheel 隔离安装，CPython 3.12.13、3.14.4 与 3.15.2 纯核心 | 各 53 项通过、10 项 Pydantic 测试跳过 |
| mypy 2.4.1 / Pyright 1.1.414 strict | 全部包实现及 42 项正向断言通过，18 个预期错误位置均被拒绝 |
| Ruff 与锁文件 | 通过 |

隔离验证从新环境的 `site-packages` 导入 LensPy，并比较安装后的包文件与 wheel 字节。[源码测试](../verification/a3/source-runtime.txt) · [类型检查](../verification/a3/typing.txt) · [wheel 核验](../verification/a3/packaging.json)
