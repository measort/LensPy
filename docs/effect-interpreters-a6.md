# 0.1.0a6：统一代数，不统一热路径

这是 a6 阶段的历史设计与测量记录。下文“手写”数值使用相同 callback / checked 包装协议；它不是最简应用代码的下限。修正后的基准分组和真实项目验收见 [a7 审阅](review-0.1.0a7.md)，历史数字没有重写。

## 基线与问题

以 GitHub 上实际存在的 a4/a5 提交为基础，而不是按版本字符串或本地 wheel 推断最新状态（2026-12-02 核实）：

| 阶段 | 精确提交 | PR |
| --- | --- | --- |
| a3 / main | `33a5ca3ad464463cbe1c23132443a3d349bedecb` | 已在 main |
| a4 | `ce28efb0d04990b5c0fed2d6821fbed3352f51d4` | [#1](https://github.com/measort/LensPy/pull/1)，未合并草稿 |
| a5 | `63977581e1fb8adb1ee5aa9e37bb48d9eaa4f462` | [#2](https://github.com/measort/LensPy/pull/2)，未合并草稿 |

a5 的最新提交比 `43d8ed7` 多出 Bound / BoundLens 的异步 checked 便利方法。重复实现 [#3](https://github.com/measort/LensPy/pull/3) 已关闭且未合并。[a4 CI](https://github.com/measort/LensPy/actions/runs/46671516053) 与最新 [a5 CI](https://github.com/measort/LensPy/actions/runs/46688161133) 均成功。a6 的增量基于上述 a5 head，审阅/合并顺序为 a4 → a5 → a6；不直接建立包含两阶段未合并变更的 main PR。

审阅发现 a5 已经共享 recipe、`Run` 和部分 Applicative 数据。重复的主要问题不是公共 optic 类型，而是解释器间的派生操作准备，以及 checked 成功路径的临时路径、动态模式检查和拆箱。a6 不新增公共 API。

## 1. 结构代数（共享，source-free）

[`optics.py`](../src/lenspy/optics.py) 的 `_Writable` 持有 recipe；`outer >> inner` 对 recipe 作函数组合 `outer(p, inner(p, body))`，类型重载继续决定 Lens / Prism / AffineTraversal / Traversal。地址明确的 Lens 另有 `_slot_plan`，只供 Patch 使用。两者都不访问源数据。

| 层 | 统一内容 | 仍独立的内容 |
| --- | --- | --- |
| optic 构造与组合 | 四参数类型、recipe、描述、`dimap / first / right / wander` 能力 | 只读与可写、焦点基数、地址化 Patch |
| 解释准备 | `ProfunctorP[P]` 声明同一程序代数；`prepare_program` 解释一次并验证 callable | `P` 分别为普通、异步、visitor、checked callable |
| 派生操作 | plain reference 的 Lens / Prism / affine / item / each_list 展开；`_CheckedAlgebra[P]` 共享 checked 的地址描述及 Prism 重建适配 | known fast 与 path-aware 的直接闭包覆盖默认展开 |
| Applicative | `Applicative[V]` 描述 `pure / map / lift2`，`V` 是当前解释器的表示 | Identity unboxed、Const visitor、checked FAILED、async tape 指令值 |

`ProfunctorP` 的泛型参数描述整体程序表示，不试图用 Python 泛型伪造高阶类型构造器；已有 `Recipe = Callable[[Any, Any], Any]` 的高级扩展边界保留。`AsyncFunctionP` 不再继承同步 `FunctionP`，两者共享参数化代数及派生操作而非将异步函数视作同步返回值。`Applicative` 是静态协定，不在运行时做 Protocol 检查。

这是开放的、类似 finally-tagless 的表示：recipe 被后端解释成残余程序，而不是预先封闭为一套节点枚举。`prepare_program` 属于准备阶段，执行时不再查询 recipe 或解释器的操作字典（不透明的 `wander` 内部仍使用当前 Applicative）。参考 [Pickering、Gibbons、Wu 的 Profunctor Optics](https://www.cs.ox.ac.uk/people/jeremy.gibbons/publications/poptics.pdf)。

## 2. 效果语义与调度（共享选择，不共享 await）

结构决定焦点与重建依赖关系，效果决定焦点结果和分支组合中的失败，调度决定何时调用并等待焦点。三者不能互相替代：

| 意义 | 成功 | 失败 / 组合 | 调度 |
| --- | --- | --- | --- |
| plain | 值本身，Identity 无包装 | miss 返回残值；普通异常传播；应用重建函数 | sync 直接调用 / async 直接 await |
| Result | `Ok(value)`，成功叶拆箱 | 首个带路径的 issue 中止；不调用随后焦点或创建其 awaitable | sync eager walk 由 `_Abort` 立即退出；async 在当前 await 后退出 |
| Validated | `Valid(value)`，成功叶拆箱 | `Invalid` 非空序列按访问顺序累积；失败值抑制依赖重建，独立分支继续 | 同步直接访问 / 异步逐个等待 |
| 观察 | visitor 收集或首次命中 | 忽略重建；预览提前终止 | 同步，非更新效果 |

[`_checked.py`](../src/lenspy/_checked.py) 把 Result/Validated 的成功类型和拒绝处理函数作为 `_checked_effect` 选择的策略，准备时绑定一次。同步/异步叶都用相同策略，成功直接读 `.value`，错误才调用公共 `Run.reject`。`ValidationRejected` 是 getter、matcher、业务 callback 和 rebuilder 的显式拒绝；getter/matcher/焦点使用焦点路径，重建使用父级路径。无匹配默认保留残值，`require_match` 在准备时捕获。普通 Python 异常不被效果包装。

`Run` 中的 `_Abort(BaseException)` 是短路控制信号，不是外部失败类型；最外层只捕获这个信号并返回 `Err`。Validated 用每次调用自己的 issue 列表和 `FAILED` 值，保持错误连接线性；`_CheckedApp.map / lift2` 在依赖包含失败值时跳过重建，async tape 同样使用此 Applicative。直接闭包中的 `if replacement is FAILED` / `if focus is FAILED` 保留内联，而不为同一判断在每层调用新策略函数。两种效果均不回滚业务 callback 自身的外部副作用。

`AsyncUpdate` 的调用仍创建标准 coroutine，真正访问源在 await 时开始。每次只等待当前焦点，不提前调用后续 callback，不使用 `asyncio.run`、创建 task 或探测返回值是否 awaitable。Python 的 `await` 表达式只接受 awaitable；协程、Future 等由 async 入口的类型和调用方显式区分。[Python await 语义](https://docs.python.org/3.12/reference/expressions.html#await-expression) · [asyncio coroutine 与取消合同](https://docs.python.org/3.12/library/asyncio-task.html#task-cancellation)。LensPy 不捕获 `CancelledError`，不会把取消转换为业务失败；即使 Validated 已累积 issue，取消也沿当前 await 传播。

## 3. 执行后端（source-specific 专门化）

| 后端 | 当前执行表示 | 选择理由 |
| --- | --- | --- |
| `_engine.FunctionP / FastP` | 已准备普通闭包；fast item 一次读取、一次复制，list 用直接列表推导 | 同步无需 coroutine、awaitable 检测或效果分派 |
| `_engine.VisitP` | visitor + 执行局部收集/提前终止 | 不分配写回结构、不调用重建 |
| `_async.AsyncFunctionP / AsyncFastP` | 已准备 async 闭包；known list 直接顺序 await | 保持 callback 创建、调度、异常与重建次序 |
| `_checked._CheckedP / _AsyncCheckedP` | 共享路径与效果状态，分别同步调用或 await | 成功路径无运行时效果模式选择；失败依赖的重建在本地抑制 |
| `_async._AsyncApp` | 仅 opaque Python walk（包括 reference each_list）使用的每次执行有限 tape | 同步 walk 不能直接暂停；先记录、到达 effect 才创建 awaitable；复用指令值不会重复 callback |
| `_patches.Patch` | 准备时地址树、读取与写入计划；运行时按原焦点取值，再重建父级 | 维持 edit 顺序、同一父级一次重建、独立父级错误及最终校验，避免把 Patch 当普通 traversal |

通用同步 `wander` 必须可以在首次 Result 失败时停止自身枚举；强行让它也先建立 tape 会改变后续访问与异常时机。反之，在原同步 walk 的栈里执行 async callback 无法直接 await。因此已有的两种通用回退不能仅通过“统一循环”消除差异。**共享结构规律和效果代数，比共享 Python 调用栈更重要。**

### a6 的热路径改动

1. 检查模式在准备时绑定成功类型和失败处理函数；同步叶直接调用用户函数（只捕获 `ValidationRejected`），异步叶直接等待。成功不再经过 `Run.call(*args)` + `Run.unwrap` 的两次额外调用、每焦点的模式分支或 `typing.cast` 调用。
2. 内部 `_Location` 是不可变元组；已知静态地址预先构造单元素后缀，已知 list 运行时用原始整数下标而非每个焦点构造 `Segment`。这里整数只表示 built-in `each_list` 下标，整数 dict key 仍是准备好的 `Segment("key", key)`，opaque walk 仍用 `visit` 段。到拒绝时才一次 materialize 公共 `Path`，同一批 issue 共用前缀；不改变外部 `tuple[Segment, ...]`。用 tuple concat 避免 starred tuple 的临时列表。
3. `Run.reject` 在错误组上一次选择短路或累积，预绑定 append；exact 内置 issue 直接用固定构造函数复制路径，扩展 dataclass 子类仍用 `replace`，保留附加字段；空前缀保留原 issue。失败累积不反复连接已有错误元组。
4. `Run.call1 / call2` 对已知 arity 的 getter、matcher、map、lift2、put 和 Patch 调用避免打包可变参数；checked 准备捕获其操作引用，Patch 运行时绑定 unary call 一次。仅 generic walk 保留可变参数形式。参考 list walk 预绑定 `lift2`；async tape 仍预绑定执行阶段的 map/lift2。
5. `at_index` 的单地址 put 直接复制列表后替换该下标，不再构造单条 changes dict；Patch 仍使用 grouped changes，因此同一父级的多个编辑不退化为多次重建。

路径及重建语义在 `_checked.py` 的两个 runner 与 `_patches.py` 共用 `Run`。固定地址后缀、已绑定方法和 Patch 的现有读写计划即为小型专门化，不另外建立全局 AST 或运行时代码生成。Patch 的树状重建仍保持历史深度优先顺序，不把父级哈希/重建操作移到其他子树之后。异步 Patch 不属于本次范围。

## 4. 实验方法与选择

[`benchmarks/effect_interpretation.py`](../benchmarks/effect_interpretation.py) 对独立的 a4、a5、a6 源码目录启动相同的 Python 解释器。所有 case 在计时前比较直接代码与 LensPy 的结果（含错误路径），并检查源未改动；保留每轮样本、迭代数、版本、包文件 SHA-256、独立 `cProfile` 调用记录。

- 准备：optic 已构造，计时 `.modify*` / `patch` 等产生可复用操作的开销；直接代码也计时创建其闭包。执行：只运行准备好的操作，异步在同一个事件循环内循环 await，不计事件循环启动。
- list 的长度为 1,000；普通 dictionary 单 Lens、四层 Lens、单 list index、普通 list fast/reference；checked 单 Lens、成功 list、第二项短路、每 16 项失败、全部失败、嵌套字典行和 custom walk；Patch 在 64/4,096 键的 dict 上一次改 8 个键。async 分别为立即返回和每焦点 `sleep(0)`。
- 手写基线针对已知形状和 benchmark callback 做直接读、复制与写入，返回同样的 Result/Validated/路径；精确错误类型直接构造，不计泛化/非法输入的检查成本。没有真实 IO 或并发任务吞吐的测量。a4 未提供 async checked，相关 case 不存在。

从 [原始 a4/a5 提交](#基线与问题) 复现（在仓库根目录，Python 3.12+）：

```text
git archive --format=zip --output=a4.zip ce28efb0d04990b5c0fed2d6821fbed3352f51d4 src/lenspy
git archive --format=zip --output=a5.zip 63977581e1fb8adb1ee5aa9e37bb48d9eaa4f462 src/lenspy
python -m zipfile -e a4.zip a4
python -m zipfile -e a5.zip a5
python benchmarks/effect_interpretation.py --source a4=a4/src --source a5=a5/src --source a6=src --samples 5 --rounds 2 --target-ms 25 --profile --output verification/a6/benchmark.json
```

### 备选方案

- **共享 suspend/resume 内核**：[基准中的 generator probe](../benchmarks/effect_interpretation.py) 使用同一个生成器 `yield` 焦点，sync driver 用 `.send` 恢复，async driver 先 await callback 再恢复。这个小实验只实现纯 list，不宣称实现 checked/cancellation/wander 的全部合同；它用于估计一份结构循环在 Python 热路径中多出的每焦点调度代价。
- **候选 A**：共享 `ProfunctorP` / `Applicative` / checked 派生操作、延迟 Segment、已知 arity 与预绑定调用；但每焦点调用单独的 `_unwrap_result` / `_unwrap_validated`，错误前缀仍使用 `replace`。
- **候选 B（采用）**：在 A 基础上，runner 预绑定成功类型、只在非成功路径调用拒绝处理；内置 issue 使用直接构造。探索样本见 [prototypes.json](../verification/a6/prototypes.json)。最终版本另用 tuple concat 减少路径临时对象；最终对照使用更专门化的手写错误构造，不能直接用探索阶段手写倍率代替最终数字。

### 实测与取舍

Windows 11、CPython 3.12.16；每项 10 个样本（两轮，每轮 5 个，a4→a5→a6、a6→a5→a4），以下为中位数，μs/整个操作，手写数值取 a6 进程中的同样 callback。`—` 为该版本不支持该入口。最终原始样本及 profile：[benchmark.json](../verification/a6/benchmark.json)。

| 已准备操作 | a4 | a5 | a6 | 手写 |
| --- | ---: | ---: | ---: | ---: |
| sync item | 0.151 | 0.153 | 0.149 | 0.077 |
| sync 四层 item | 0.439 | 0.447 | 0.436 | 0.223 |
| sync at_index | 0.335 | 0.337 | 0.296 | 0.067 |
| sync list | 28.18 | 30.73 | 28.50 | 27.89 |
| sync Result 单 item | 1.004 | 1.041 | 0.878 | 0.396 |
| sync Result list 全成功 | 535.48 | 549.99 | 263.89 | 210.79 |
| sync Result 第二项拒绝 | 2.811 | 2.997 | 2.167 | 1.066 |
| sync Validated list 全成功 | 530.72 | 551.16 | 268.15 | 212.97 |
| sync Validated 每 16 项拒绝 | 617.51 | 633.80 | 317.67 | 247.21 |
| sync Validated 全部拒绝 | 1,536.00 | 1,565.45 | 1,004.36 | 763.38 |
| sync Validated 嵌套字典行 | 1,026.19 | 1,030.54 | 664.42 | 349.66 |
| sync Patch，4096 键 / 8 edits | 13.26 | 13.00 | 12.58 | 10.33 |
| async 四层 item，无 sleep | 0.697 | 0.683 | 0.678 | 0.322 |
| async list，无 sleep | 83.35 | 80.68 | 79.57 | 76.52 |
| async Result list，无 sleep | — | 628.52 | 362.44 | 272.52 |
| async Validated list，无 sleep | — | 621.93 | 364.62 | 273.44 |
| async Validated 每 16 项拒绝，无 sleep | — | 698.69 | 421.92 | 312.99 |
| async Validated 全部拒绝，无 sleep | — | 1,666.74 | 1,119.26 | 859.02 |
| async Validated custom walk，无 sleep | — | 1,598.20 | 1,475.63 | 310.98 |
| async list，sleep(0) | 1,611.51 | 1,689.13 | 1,622.16 | 1,604.68 |
| async Result list，sleep(0) | — | 2,364.36 | 2,051.26 | 1,893.16 |
| async Validated list，sleep(0) | — | 2,402.51 | 2,063.54 | 1,918.50 |
| async Validated 每 16 项拒绝，sleep(0) | — | 2,512.25 | 2,131.23 | 1,962.89 |

主要结果：同步 checked 成功 list 比 a5 减少约 51–52% 的执行时间，无 sleep 的异步 checked 成功 list 减少约 41–42%，每焦点 sleep(0) 的同类场景减少约 13–14%。相对直接代码，a6 的成功 checked list 约为 1.25–1.26×（sync）、1.33×（async 无 sleep）、1.08×（async sleep(0)）。带嵌套 Lens 或 generic walk 仍有更多解释成本。普通 fast list / Lens 的差异较小，单 index 更新的 copy 专门化有明确下降（sync 0.337→0.296 μs、async 无 sleep 0.498→0.420 μs）。不从小幅起伏推导普遍的普通后端提速。

准备时间有轻微代价：sync Result list 2.33→2.53 μs，sync Validated list 2.31→2.54 μs；async Result list 2.51→2.72 μs，async Validated list 2.50→2.72 μs。普通 sync list 1.92→2.00 μs，async list 2.07→2.12 μs，Patch 4096/8 6.72→6.77 μs。这些是单次准备的实测，不计在以上重复执行中。

独立 cProfile（30 次成功的 1,000 元素运行）记录 a5 sync Result list 的 `Run.call` 与 `Run.unwrap` 各 30,000 次；a6 在该场景中消除这两层调用。async Result list 的 30,000 次 `Run.unwrap` 同样消除。嵌套字典行仍有实际的 getter、put 和 `Run.call1/call2`；它们是需要保留的业务访问及重建边界。profile 仅用于定位调用次数与热点，不作为无 profiler 的延迟测量。

探索 A/B 中，sync Result list 312.85→283.19 μs，sync Validated 全拒绝 1,449.79→1,010.13 μs，async 无 sleep Validated 全拒绝 1,678.36→1,136.78 μs；也有波动（如单轮 async Validated 成功 list 候选 B 较慢）。采用 B 是因为更小的成功执行路径、固定构造的错误前缀以及整体实测收益，而非某个孤立样本。最终版已使用独立的多轮测量。

共享 generator probe（a6 进程，1,000 元素）同步为 56.84 μs 对比 fast 28.50 μs（1.99×），无 sleep 的异步为 105.64 对比 79.57 μs（1.33×）；sleep(0) 为 1,650.48 对比 1,622.16 μs（1.02×）。即使是一个不含 checked 分派的共享结构循环，逐值 suspend/resume 也有可测代价；IO 调度占主导时差距缩小。这个实验不排除未来某种针对性 lowering 可以更好，但支持当前选择：不使用统一的解释器循环或动态 awaitable 分派来替代已有的两个直达 runner。

## 5. 行为依据与后续问题

新增 [差分与定律测试](../tests/test_effect_algebra.py) 检查：嵌套索引与整数 key 的区别；拒绝时才建立 index Segment；同一错误组共享路径转换；exact issue 与子类的路径/字段保持；成功类型子类与不匹配效果；getter/put 的拒绝路径边界；`dimap` 合成与恒等规律；随机有限列表遍历组合、纯成功提升一致性；长 custom wander 的累积顺序/重建抑制；同步把 awaitable payload 当普通值，不进入异步 tape。原有测试仍约束 callback 次序与数目、标准 coroutine、取消清理、惰性访问、隔离调用、读取短路、Pydantic 与 Patch 的重建/不变性。[类型正向](../tests/typing/positive.py) 和 [负向](../tests/typing/negative.py) 扩大了同一 polymorphic recipe 在六种更新入口中的类型约束，特别拒绝互换 Result/Validated、sync/async 和异步 Patch callback。

以下是设计推论而非对未来性能的承诺：

- 可以继续尝试连续 Lens 或直接 list leaf 的 fusion/小型计划；但必须先有实测收益，并保留 getter 与 rebuild 的顺序、失败路径和一次重建。当前不引入每个焦点的节点标签分派，也不为减少少量 Python 调用而增加另一套大型执行器。
- 不透明 walk 的指令分配/解释仍是较高开销；如果真实业务出现瓶颈，应从记录形式与已知 walk 专门化入手，而不是让普通同步路径普遍承担 tape 或 coroutine 成本。
- 有界并发要求独立确定 Result 的非推测短路、Validated 的确定错误顺序、任务所有权/取消清理和输入借用政策；不将它推入本次顺序 executor 重构。异步 Patch 也需要保留原始焦点与批次校验合同再单独设计。
- 微基准不能证明跨 Python 版本或真实 IO 的吞吐增长，也不作为具有不稳定阈值的 CI 门槛；CI 负责运行时、类型与分发合同。
