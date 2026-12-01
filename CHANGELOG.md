# 变更记录

## 0.1.0a5

- 新增 `modify_result_async` 和 `modify_validated_async`，提供顺序异步短路与错误累积。
- 新增可复用 `AsyncCheckedUpdate` 及 Bound 便利方法。
- 取消与非预期异常原样传播；领域拒绝通过 `ValidationRejected` 表达。
- 增加异步 checked 回归测试与合同文档。

[a5 发布说明](docs/release-0.1.0a5.md) · [异步 checked 合同](docs/async-checked.md)

## Previous releases

See the repository history for 0.1.0a1–0.1.0a4.
