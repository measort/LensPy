# 0.1.0a6 合并后审阅与 a7 决策

本文记录 a5/a6 同协议微基准的复测；它证明的范围是库内部改进，不能推出真实应用采用 LensPy 的收益。关于手写基线限制及实际 FastAPI 更新路由的外部对照，参见 [a7 审阅](review-0.1.0a7.md)。

## 1. 已核实的仓库基线（2026-12-02）

GitHub 和本地 Git 一致，审阅从干净的 `main` 开始，而非依据历史发布说明中的未合并状态：

| PR | 实际状态 | main 合并提交 |
| --- | --- | --- |
| [#1](https://github.com/measort/LensPy/pull/1) a4 | 已合并 | `c2dea19ddd644d2ab5c5df6a45a4ec901eac5b48` |
| [#2](https://github.com/measort/LensPy/pull/2) a5 | 已合并 | `830530f3c30a39b48fb2aad276fb208367fd0639` |
| [#3](https://github.com/measort/LensPy/pull/3) 重复 a5 | 已关闭，未合并 | — |
| [#4](https://github.com/measort/LensPy/pull/4) a6 | 已合并到 main | [`9d6ccd68eea70ceea39f7bdb53bec4b2273a7950`](https://github.com/measort/LensPy/commit/9d6ccd68eea70ceea39f7bdb53bec4b2273a7950) |

main 的第二个父提交是 a6 PR head `2c2223e0bfa5e3c9db7f764041c5118744cd2862`；两者的完整树无差异。远程 HEAD 指向 main；远程 tag 列表为空，[Releases](https://github.com/measort/LensPy/releases) 页面显示尚无 release。这是已合并源码版本及 CI 构建产物，不是已打 tag 的 GitHub Release 或 PyPI 发布。

两次 GitHub Actions 的 8 个 job（包括实际构建、安装、测试、示例与类型检查步骤）均观察到 success：

- [PR head run #9](https://github.com/measort/LensPy/actions/runs/46696615500)：artifact [15513852893](https://github.com/measort/LensPy/actions/runs/46696615500/artifacts/15513852893)，ZIP SHA-256 `303b8d5963849f6ea33085a62e566bc673d381a3388420ebb333b62abdf614ac`。
- [main merge run #12](https://github.com/measort/LensPy/actions/runs/46699465913)：artifact [15515960343](https://github.com/measort/LensPy/actions/runs/46699465913/artifacts/15515960343)，ZIP SHA-256 `946e1abeabf41326d75f8a2d7f14c78bdbfdc500da0975b17b0d895bfff1a82b`，metadata head SHA 与 main 合并提交一致。

四个核心 Python（3.12、3.13、3.14、3.15）、Python 3.12 + Pydantic 2.11.0 / 2.14.4、strict mypy/Pyright、sdist → wheel 与隔离安装分别通过。main 的构建日志确认 `lenspy-0.1.0a6.tar.gz` 和 `lenspy-0.1.0a6-py3-none-any.whl`；上述 ZIP digest 是 GitHub artifact metadata，而非此次本地对下载文件重新取哈希。

本地 CPython 3.12.16 / Pydantic 2.14.4 上实际重跑 a6：109 项行为测试通过（RuntimeWarning 视为错误）；mypy 2.4.1、Pyright 1.1.414 strict 对 11 个源码模块及 75 条正向断言通过，42 个预期错误位置全部且仅被拒绝。

## 2. 源码审阅：应共享什么

逐层对照 [a6 设计报告](effect-interpreters-a6.md)、`_engine.py`、`_async.py`、`_checked.py`、`_patches.py`、`optics.py`、`operations.py`、结果对象、两个字段适配器及行为/类型测试：

| 层 | 实际实现与判断 |
| --- | --- |
| optic / recipe | `outer >> inner` 组合 `outer(p, inner(p, body))`。四参数与能力重载在公共层明确；高阶 recipe 仍为擦除边界。 |
| 结构代数 | `ProfunctorP[P]` 是准备（不是逐焦点解释）协定，参数表示具体 runner 的程序类型；`Applicative[V]` 是静态 Protocol，不构造运行时 HKT。plain sync/async reference 共享派生展开，checked 的 `_CheckedAlgebra[P]` 共享路径与 choice 适配。 |
| 执行表示 | `FunctionP/FastP` 为普通闭包、`AsyncFunctionP/AsyncFastP` 为 async 闭包、`VisitP` 为不重建的 visitor；没有每焦点 awaitable 探测或通用节点 dispatch。 |
| checked | `_checked_effect` 在准备时绑定成功类和拒绝函数，两种 runner 共享 `Run.reject`、path materialization、`_CheckedApp` 与失败边界；`FAILED` 的依赖抑制分别内联。仍有 outcome 类型判别、路径元组和业务访问，不是零分配/零分派。 |
| opaque walk | 同步 eager 执行，Result 用 `_Abort(BaseException)` 中止；异步先记录有限 tape，再迭代 await，每次调用持有自己的指令与值。构造顺序决定访问及重建，不能把同步 walk 直接暂停在 async callback 中。 |
| Patch plan | 仅已知单地址 Lens 持有 `SlotPlan`；`flatten_slots` 与 `_insert` 准备只含地址、读取及重建的信息，`_commit` 按树深度优先、首次出现顺序重建。框架的输入值与 `Run` 仅属于每次调用。 |
| reuse | `compile()` 返回已准备对象本身；`_visit` 是每 optic 的 source-free visitor cache。不存在全局跨 callback 的计划缓存、源码生成或统一运行循环。 |

**设计判断：保持共享结构与失败策略、分开的热路径。** 异步和同步不必共享一个运行栈才能共享同一语义描述。已准备闭包消除了 recipe 再解释；Patch 不能被逐焦点写入的 Traversal 取代，因为共享父级的最终候选验证是不同的责任。

### 正确性与定律范围

- a6 的差分测试覆盖四参数类型变化、getter/put 失败路径、整数 key/index 的区分、扩展 issue、惰性 coroutine、短路及累积、Pydantic、repr、路径物化及纯函数的 dimap/Traversal 等式。a4/a5 现有测试还约束 callback 创建次序、取消及独立执行状态。没有在此次复现的支持范围内发现 a6 新引入的行为回归；这不是任意 recipe 的证明。
- Lens 的 GetPut、PutGet、PutPut 必须限定合法定义域，且 getter/put 遵循相应规律、无额外可观察副作用；dataclass 初始化与 Pydantic 验证可能拒绝或归一化，不能据字段名称或类型注解宣称普遍满足这三条规律。
- `Validated` 的非空 issue 元组连接在固定失败/访问序列上满足结合律，**不等于可任意重新结合含拒绝的重建程序**。实测 a5 与 a6 相同：先记录/访问 a=1、b=2、c=-1；c 拒绝两个 issue；左结合的 a/b 重建自身又拒绝，输出两条 visit(2) issue 后再加根路径 pair issue；右结合的 b/c 失败后抑制整个重建，仅输出两条 visit(2) issue。a7 加入定向回归，限定该等式而非改变行为。
- 对 opaque `wander`，在录制时发生普通异常，async 不会调用已经记录的焦点；sync 此前可能已经执行过 callback。现有合同明确这个时机差异。不能把任意异常轨迹、外部副作用、同步/异步的枚举时间宣称完全等价；也不能为了融合或缓存移动 getter、拒绝的 rebuild 或哈希操作。

## 3. 原始数据核验与独立复测

原 [benchmark.json](../verification/a6/benchmark.json) 中 a4/a5/a6 均为两轮、每轮五个样本：从三个精确提交的 Git archive 计算全部包源码 SHA-256，逐一与每轮记录相同；a6 原始 benchmark 脚本哈希一致。重新计算每项准备、执行中位数，全部与报告相同（a4 25 case，a5/a6 各 41 case）。[A/B 探索数据](../verification/a6/prototypes.json) 的两组 26 case 原始样本中位数也逐一一致；其中 B 的 async 成功 Validated list 单轮较慢，故不应以单轮或不同手写错误构造的比较证明全面提速。

在相同 CPython 3.12.16 / Windows 11 上从精确 a5 与合并 a6 archive 再运行，1,000 元素、两轮交替顺序、每轮五个样本、18 ms 校准目标；脚本先断言结果（含路径）相同、输入未修改，准备成本另计。下表为这一次独立复测的中位数，μs/整次已准备操作：

| 场景 | a5 | a6 | a6 手写 |
| --- | ---: | ---: | ---: |
| sync fast list | 28.57 | 29.03 | 28.21 |
| sync 四层 item | 0.437 | 0.446 | 0.229 |
| sync at_index | 0.347 | 0.301 | 0.068 |
| sync Result list 成功 | 551.77 | 267.75 | 212.53 |
| sync Validated list 成功 | 552.68 | 266.26 | 212.10 |
| sync Validated 每 16 项拒绝 | 637.22 | 319.36 | 252.49 |
| sync Validated 嵌套字典行 | 1,027.48 | 682.18 | 335.27 |
| sync Patch 4096/8 | 12.81 | 12.62 | 10.40 |
| async fast list，无 sleep | 80.93 | 81.01 | 77.46 |
| async Result list，无 sleep | 626.30 | 371.19 | 275.77 |
| async Validated list，无 sleep | 626.27 | 367.99 | 277.08 |
| async Validated list，sleep(0) | 2,381.39 | 2,078.63 | 1,918.94 |
| async reference list，无 sleep | 810.05 | 803.73 | 76.68 |
| async Validated custom walk，无 sleep | 1,578.06 | 1,506.76 | 316.70 |

成功 checked list 执行时间下降约 51–52%（sync）、41%（async 无 sleep）、13%（sleep(0)），与 a6 原报告同方向且量级一致。普通 fast 没有明显提速，单 index 专门化可测。a6 sync Result list 准备 2.32 → 2.51 μs、async 2.59 → 2.78 μs；短小或单次调用场景不能忽略准备成本。

独立 profile（30 次 × 1,000 项）：a5 sync Result list 中 `Run.call`、`Run.unwrap` 各 30,000 次，a6 两者均为零；async `Run.unwrap` 从 30,000 次变为零。嵌套 checked row 保留 `call1=30,000`、`call2=28,110`（真正的 getter/rebuilder），并仅拒绝时 materialize。用 [构造次数探针](../verification/a7/a6-review-probe.py) 对 a5/a6 分别执行成功或每 16 项拒绝（每个失败有两条 issue）的 1,000 元素 list：

| 顺序 sync 与 async（结果相同） | a5 运行时 Segment 构造 | a6 运行时 Segment 构造 |
| --- | ---: | ---: |
| 1,000 成功 | 1,000 | 0 |
| 63 项拒绝，126 条 issue | 1,000 | 63 |

由执行次数和源码可核实这里确实省去了 Segment 及成功拆箱调用、已知 arity 的参数打包。还存在每焦点路径元组、返回包装与重建分配；本次没有测量累计全部分配字节或峰值内存，不把构造计数当作总分配量。

共享 generator probe 在 a6 进程中仍约为独立 fast 的 1.97×（sync）、1.33×（async 无 sleep）、1.02×（sleep(0)）。它只实现简单 list，是驱动成本的局部对照，不证明任何可能的统一 lowering 都更慢。opaque async tape/reference 的成本仍高（本次约 4.8× checked 手写、10.5× plain 手写）；这是进一步 profile 的候选热点，而不是已有业务吞吐证据。

[复测原始样本、迭代数、源码 SHA-256、统计及 profile](../verification/a7/a6-reproduction.json)。复现时取 a6 提交自身的脚本（a7 增加了新 Patch case）：

```text
git archive --format=zip --output=a5.zip 63977581e1fb8adb1ee5aa9e37bb48d9eaa4f462 src/lenspy
git archive --format=zip --output=a6.zip 9d6ccd68eea70ceea39f7bdb53bec4b2273a7950 src/lenspy benchmarks/effect_interpretation.py
python -m zipfile -e a5.zip a5
python -m zipfile -e a6.zip a6
python a6/benchmarks/effect_interpretation.py --source a5=a5/src --source a6=a6/src --samples 5 --rounds 2 --target-ms 18 --profile --match /list --match result_list --match validated_list --match validated_mixed --match validated_all_errors --match validated_rows --match validated_wander --match result_early --match patch_4096_8 --match depth4 --match /index --output a6-reproduction.json
```

将 `PYTHONPATH` 分别设置为上述 a5/src 或 a6/src，再用同一 Python 运行 `verification/a7/a6-review-probe.py 0.1.0a5` / `0.1.0a6` 可以复现 Segment 计数、定律边界与下述功能缺口。

## 4. 下一阶段：顺序 Async Patch（设计推论与选择）

实际复现了一个比单次执行的小额优化更明确的用户能力缺口：宽度固定为 10 的 Window，`lower=1, upper=11`，两个异步 callback 都需加 10。连续 `lower.modify_async(...).then_async(upper.modify_async(...))` 会在第一个中间候选 (11,11) 被模型拒绝；同步 `patch` 则一次重建 (11,21)。a6 没有类型安全的异步批量入口。手动提取所有原始焦点再 await、再批量写入是可行绕路，但需要应用重复地址和失败次序处理。

因此 a7 选择在现有 source-free Patch 地址计划上增加顺序 await 的叶执行器，复用原焦点读阶段及一次父级重建；复用 `AsyncUpdate[S, Validated[S]]`，保留同步 Patch 接口，显式区分 AsyncEdit，补齐合法域差分、失败依赖、取消、类型与 Pydantic 测试。[异步 Patch 合同](async-patch.md)

| 其他候选 | 本阶段决策 |
| --- | --- |
| 有界并发 | 延期。必须另定义非推测 Result 短路、最大在途任务数、错误/重建顺序、异常或取消后 await 清理和源借用，不改变既有顺序 API。 |
| 计划缓存 / codegen | 延期。已准备对象与 visitor cache 已能复用；生成或跨 callback 缓存的编译摊销、引用生命周期及失效合同均未实测。准备成本可能是微小一次性操作瓶颈，但不能用全局缓存捕获源对象或替换不透明 recipe。 |
| schema/字段生成 | 延期。显式适配字段已支持核心场景；自动 schema 命名空间须解决类型推断、注解与重建合法域的问题。 |
| 进一步 profile/fusion | 保留候选：实际业务中若 opaque tape 或 checked nested Lens 成为瓶颈，应针对该机制比较分配、调度与语义，不为所有 fast 路径加入新分派。 |

以上微基准并无真实 I/O、生产负载或跨平台吞吐保证；不设不稳定的性能 CI 阈值。
