# 0.1.0a3 源码审阅与 a4 范围

审阅基线为 GitHub `main` 的提交 [`33a5ca3ad464463cbe1c23132443a3d349bedecb`](https://github.com/measort/LensPy/commit/33a5ca3ad464463cbe1c23132443a3d349bedecb)，提交说明为 `Initial import of LensPy 0.1.0a3`。在独立 checkout 上运行原始 63 项测试，全部通过；原始源码及正向 fixture 的 mypy strict 检查通过。

审阅覆盖普通解释器、checked 的路径/失败合同、Patch 的地址解析与父级重建、Pydantic 候选隔离、字段类型接口，以及对象表示。a3 已经修复的 NaN 地址、同名 extra、模型候选隔离和深层 partial 问题均按新源码判断。

## 发现与修复

### 函数元数据使操作表示无界增长

`callable_name` 对普通函数直接拼接 `__module__` 和 `__qualname__`。两者各有 100,000 个字符时，普通 `Update` 的表示长度达到 200,043；`CheckedUpdate`、`Read`、`Edit` 和 `Patch` 也存在同一路径。此前的类名称和 optic 描述已有长度限制，函数名称缺少对应限制。

a4 在拼接前限制片段长度，最终名称最多 120 个字符。普通名称和绑定方法沿用既有展示方式。回归同时验证创建操作和调用 `repr` 都不会执行 callback。

### 部分内部诊断对象使用默认表示

`Run`、`_CheckedApp` 和 `_CheckedP` 使用带地址的默认对象表示；后两者会暴露给自定义 recipe / walk 作者。`Slot` 和 `_Node` 的 dataclass 表示会递归展开回调、业务键或子树。带有抛异常 `__repr__` 的业务键可以使 `_Node` 的表示失败。

a4 给这些对象及内部中止对象提供简短模式、路径或计数摘要。回归覆盖深路径、多 issue、业务值和循环子节点，不展开 callback 或业务内容。新增异步解释器、Applicative 及延迟值也具备描述表示。

## 保留的同步设计

在已声明支持域内，没有发现需要阻止下一阶段的同步语义缺陷：

- Result 在首个 issue 终止，Validated 按顺序收集独立子树的错误。
- Patch 先解析全部地址，再执行编辑，最后按父地址重建；编辑读取原始焦点。
- Pydantic 对最终候选进行隔离与 schema 验证，缺失字段和同名 extra 处理符合 a3 文档。
- 同一个准备对象的执行状态为本次调用所有；针对 checked / Patch 的递归重入复验没有串用错误或候选数据。

这些结果是对明确用例和源码的审阅，不是对任意自定义 recipe、validator 或可变对象图的形式证明。极深 optic 的准备及 Patch 重建仍受 Python 递归栈限制；未为本阶段重写它们。Pydantic 嵌套 schema 可能再次执行模型 validator，继续适用 a3 已说明的边界。

## 选择顺序异步作为 a4

现有开放 recipe 已把访问结构和执行解释分开，可以增加异步解释器，而保持同步快速路径独立。a4 因而实现 `AsyncUpdate`、顺序效果、异常/取消传播、标准 awaitable 接入和严格类型合同，同时补充 CI、分发检查和基准。

独立审阅检查了新执行器的局部状态、effect 构造时机、重用、取消和通用 walk 临时空间。公开文档明确：等待期间借用输入应保持稳定；generic 同步 walk 可以先枚举源结构，内置列表快路径逐项等待。

后续优先补齐异步 Result / Validated，然后再设计有界并发；schema 字段生成和可序列化计划可独立推进，避免把任意 Python callback 当作可安全还原的描述。
