# LensPy 0.1.0a5

- 新增 `modify_result_async`：异步短路结果解释。
- 新增 `modify_validated_async`：异步累积校验解释。
- 新增可复用 `AsyncCheckedUpdate` 和 Bound 异步便利方法。
- 复用同步路径错误类型；取消和非预期异常原样传播。
- 自定义同步 wander 使用执行局部 Applicative tape。
- 本阶段只提供顺序执行；有界并发、Async Patch 和异步流背压继续延期。

自动化测试、类型检查与 wheel 安装结果以本 PR 对应 commit 的 GitHub Checks 为准。
