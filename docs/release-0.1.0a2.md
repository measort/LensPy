# LensPy 0.1.0a2 开发版

## 已交付

- Checked 更新区分结构缺失、要求匹配的分支未匹配和业务拒绝。Result 在首个 issue 处停止，Validated 收集独立分支的带路径错误。
- 批量修改支持字典键、列表下标、dataclass 字段和 Pydantic 字段。地址全部解析后才执行编辑。受影响的父级一次接收全部同级变更，可选验证器看到最终根候选。
- Pydantic v2 适配器以完整 Python 输入重新验证当前模型，并把错误转换成带路径的 issue。模型别名、序列化排除字段、extras、根模型和嵌套更新均做了验证。嵌套模型遵循自身的 Pydantic 重验证设置。
- a1 的 39 个导出符号仍可用，抽查的 14 个公开签名和 14 个 `repr` 完全一致。现有普通调用无需迁移。

[变更记录](../CHANGELOG.md) · [API 与示例](a2-api.md) · [设计说明](a2-design.md) · [a1 兼容性记录](../verification/a2/a1-compatibility.json)

## 验证

| 检查 | 结果 |
| --- | --- |
| CPython 3.12.13 源码测试 | 57 项通过 |
| CPython 3.15.2 纯核心源码测试 | 51 项通过，6 项 Pydantic 测试跳过 |
| 隔离安装 wheel，纯核心 | 51 项通过，6 项 Pydantic 测试跳过 |
| 隔离安装 wheel，Pydantic 2.11.0 / 2.14.4 | 两套环境各通过 57 项 |
| mypy 2.4.1 strict 和 Pyright 1.1.414 strict | 包实现和 42 项正向类型断言通过，两者均拒绝 18 个预期错误位置 |
| Ruff 0.15.12 | 检查通过 |

隔离测试使用 wheel 安装后的 `site-packages`；每个已安装模块及 `py.typed` 都与 wheel 的原字节一致。[源码测试日志](../verification/a2/source-runtime.txt) · [wheel 校验记录](../verification/a2/packaging.json) · [mypy 日志](../verification/a2/mypy.json) · [Pyright 日志](../verification/a2/pyright.json)

## 对照基准

在同一 Windows CPython 3.12.13 上，以已经准备好的操作计时。表中的单位为微秒每次，取十轮计时的中位数。

| 操作 | a1 | a2 |
| --- | ---: | ---: |
| 修改 16 项字典的一个键 | 0.327 | 0.325 |
| 遍历 256 个字典，逐个修改同一个键 | 46.40 | 44.40 |
| 更新一个 dataclass 字段 | 1.261 | 1.303 |
| 更新 4,096 项字典的八个键 | 102.64 | 17.96 |

最后一项对比 a1 的八次顺序更新与 a2 的一次 batch，输入和输出相同。a1 从原始源码 ZIP 导入。原始 a1 wheel 未找到，ZIP 的七个模块哈希与 a1 wheel 记录一致。[基准原始记录](../verification/a2/benchmark.json)

## 下一阶段

顺序异步更新、取消和资源清理进入下一阶段。显式有界并发会在顺序语义验证后推进。通用黑盒 Lens 的批量重建、批量 traversal、Iso 和代码生成留待后续版本。
