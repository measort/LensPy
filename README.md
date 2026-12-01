# LensPy

LensPy 是一个分阶段 Profunctor optics Python 框架，提供类型化访问、不可变更新、同步与顺序异步执行、带路径的 Result / Validated 校验、批量 Patch 和可选 Pydantic v2 适配。核心包只依赖 Python 标准库，要求 Python 3.12 或更高版本。

## 异步 checked

```python
async def check(value: int) -> Result[int]:
    if value < 0:
        return Err(ValidationFailure("must be non-negative"))
    return Ok(value + 1)

checked = each_list(int).modify_result_async(check)
result = await checked([1, -1, 3])
```

`modify_result_async` 在首个问题处短路；`modify_validated_async` 按焦点顺序累积独立问题。取消和非预期异常原样传播。当前不提供有界并发，详见 [异步 checked 合同](docs/async-checked.md)。

## 开发验证

```bash
python -m pip install -e ".[dev,pydantic]"
python -m unittest discover -s tests -v
python tests/check_typing.py --pyright
python -m build
```
