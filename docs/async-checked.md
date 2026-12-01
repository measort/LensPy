# 异步 Result 与 Validated

LensPy 0.1.0a5 增加两个顺序异步解释：

- `modify_result_async`: callback 为 `A -> Awaitable[Result[B]]`，首个 `Err` 立即停止后续焦点。
- `modify_validated_async`: callback 为 `A -> Awaitable[Validated[B]]`，按焦点顺序累积独立错误。

路径沿用 `MissingStructure`、`NonMatch`、`ValidationFailure`。callback 的相对路径会追加到当前焦点路径。普通异常原样传播；只有显式 `ValidationRejected` 被解释为领域拒绝；取消不会转成 `Err` 或 `Invalid`。

fast 内置列表后端逐项 await。reference 和自定义同步 `wander` 使用执行局部 Applicative tape；自定义 walk 可能在首个 await 前枚举源值。短路模式在第一个问题后不再执行后续 effect；累积模式继续检查独立焦点。失败分支不重建依赖于失败结果的父节点。

两个方法返回可复用的 `AsyncCheckedUpdate`；每次调用创建新 coroutine。Bound 对象提供相同便利方法。repr 不读取 source、不调用 callback。

本阶段不包含有界并发、Async Patch、异步 getter/setter、AsyncIterable 背压或异步模型 validator。并发需要单独定义错误排序、任务上限、取消清理和借用输入的稳定性。

 
## Sync/async parity

The result and validation wrappers preserve the same output algebra and issue paths as their synchronous counterparts. For a finite optic, use the same pure validation rule to compare `modify_result` with `modify_result_async`, and `modify_validated` with `modify_validated_async`. Async execution adds awaiting but does not reinterpret a missing focus, a Prism residual, or a domain rejection as an arbitrary callback exception.

