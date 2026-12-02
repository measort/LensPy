# 真实 FastAPI 更新接口：三臂对照

本实验采用 [fastapi/full-stack-fastapi-template](https://github.com/fastapi/full-stack-fastapi-template) 的真实 `PUT /api/v1/items/{id}`，固定提交 **`f8c6c147b12bb1c4d3253cc1b06f8b5ef81b10dd`**。使用原来的 `Item`、`ItemUpdate`、`ItemPublic`、items router、JWT 校验和用户查询。没有为 LensPy 增加嵌套数据、批量字段或人为复杂业务。

这是 **原业务 router 的 ASGI 请求全过程** 对照，覆盖请求解析、输入校验、JWT 和权限检查、数据库读取、更新、真实事务提交与 refresh、响应模型校验和 JSON 序列化。它不是完整部署压测：没有 TCP、反向代理、前端、CORS/Sentry 中间件或密码登录；JWT 签发属于 fixture 准备，签名校验仍在每个请求内。

## 比较合同

| 实现 | 更新方式 | 角色 |
| --- | --- | --- |
| `native` | 原样 `model_dump(exclude_unset=True)` → `sqlmodel_update` → 原事务 | 现有项目的实用参照；不为它添加 LensPy 的通用防御逻辑 |
| `handwritten` | 原模型的字典快照 → `source \| changes` → `ItemPublic.model_validate` → 原 ORM 对象更新 | 本场景最简单的候选校验实现 |
| `lenspy` | 相同快照 → 公开 `item` / `edit` / `patch` → 相同 `ItemPublic.model_validate` → 原 ORM 对象更新 | 与手写候选实现比较抽象及准备成本 |

后两臂增加了一个明确需求：**完整候选校验通过前，不修改已有 ORM 对象的字段**。这个需求不是上游现有接口的保证，因此 `native` 的数字单独保留，不能把它称为同一合同的手写实现。

该差异可实际观察：`{"title": null}` 能通过上游 `ItemUpdate` 输入模型；原实现随后在 SQL `NOT NULL` 约束处失败，响应 500；两个候选实现提前响应 422。实验验证三者都不会把失败更新持久化，且紧接着的合法请求能够正常提交。其他 15 个用例要求三臂 HTTP 状态、完整响应和数据库状态一致。

LensPy 在这里操作由原模型生成的平面字典，最终校验交回原 `ItemPublic`，不是直接重建 SQLModel 的持久化实例。原 ORM identity、session 和事务代码保留。`pydantic_field` 的可选字段静态推断和 ORM lifecycle 不是本实验已经解决的能力。

## 代码量

`run.py` 生成可应用到固定上游的完整应用补丁，用 `git apply --check` 检查，并由 `git apply --numstat` 计算。包含路由导入/调用、新辅助模块的全部行（包括空行及错误映射），以及 LensPy 的依赖声明；不只计算路由中的一行调用。

| 相对固定上游的修改 | 新增 | 删除 | 总改动行 |
| --- | ---: | ---: | ---: |
| 原生 | 0 | 0 | 0 |
| 手写候选校验 | 26 | 1 | 27 |
| LensPy 候选校验 | 35 | 1 | 36 |

在这个只有两个平面字段的现有接口上，LensPy 增加 9 行总改动，没有代码量收益。两份候选补丁可在 `patches/` 审阅；对应辅助模块在 `variants/`。共同实验 harness 和数据库 fixture 没有计入任何应用臂的迁移行数，所有 harness 源码另外完整提供。

上游 `uv.lock` 保持原样。LensPy 是通过本地构建 wheel 叠加安装的唯一依赖，报告记录其版本和包源码哈希。这是**本地 wheel 对照实验**，不是已经更新完部署锁文件的上游集成 PR；`lenspy.patch` 中的依赖声明若用于真实部署，仍须为选定发布来源重新生成锁文件。不能将这里 36 行解释为所有部署、测试和运维迁移的总成本。

## 计时边界与公平性

两种候选实现每次请求都创建快照并执行相同最终模型校验。手写代码利用原模型只有标量字段这一事实，直接使用字典合并；没有刻意加通用深复制、错误容器或协议分派来放慢基线。

LensPy 只在模块加载时准备两个固定字段 optic；与请求值相关的 `edit`、`patch`、地址计划、复制、结果解包、模型校验和 ORM 更新都在计时范围内。不会把动态 patch 的准备移到循环外。空 patch 在两种候选实现中均直接返回。

报告包含两层测量：

- `hotpath`：原 endpoint 的 `ItemUpdate.model_dump(exclude_unset=True)` 至 ORM 更新代码块；请求模型已创建，不含 HTTP、SQL 读取/提交或响应编码。原生臂保持直接调用，未添加额外 lambda/helper。
- `asgi`：HTTPX `AsyncClient` 经 `ASGITransport` 调用真实 router 的完整请求过程；包括真实数据库事务，且每个请求都保留真实 JWT 校验及用户查询。

分别测 title、description、两个字段以及空 patch。非空场景交替使用等长 A/B 值，避免反复 PUT 同一值后 SQLAlchemy 跳过 UPDATE。计时外的 SQL 事件 probe 验证 3 次交替请求产生 3 个 UPDATE，3 次空 patch 产生 0 个 UPDATE，随后卸载 probe。

每轮每臂都使用相同初始数据库、预热次数和载荷序列；预热后再重置数据库。臂顺序采用固定种子的随机起始排列加三轮平衡轮转。JSON 保留全部批次样本、执行顺序、中位数、MAD 和最小/最大值。每个样本是整个批次的平均请求时间，**不是单请求 p95/p99**。不对细小差异或共享机器上的单次运行作显著性结论；CI 只检查语义与可运行性，不设置耗时门槛。

## 数据库环境边界

原项目使用 PostgreSQL。本实验使用每臂独立的 SQLite 内存数据库及真实 SQLAlchemy session/commit/refresh，便于可复现地隔离运行。上游 JWT `sub` 是字符串，而 SQLite UUID binder 要求 `uuid.UUID`；共同 fixture 的 `SQLiteSession.get` 只把 `User` 的字符串主键转换成 UUID，再调用正常数据库查询。它不替换 JWT 验证或权限逻辑，也不修改应用补丁。

因此 `asgi` 数字不能外推 PostgreSQL、磁盘持久化、连接池争用、网络延迟或生产负载。原模型及接口保持简单的事实也意味着，这是一项有意保留的外部负面对照，不代表其他真实业务同样没有收益。

## 复现

需要 Git、uv、Python 3.14 和本地构建的 LensPy wheel。上游已经固定自己的 Python 与依赖要求；`uv sync --frozen` 直接使用上游锁文件。以下示例中的 wheel 和 checkout 使用绝对路径：

```bash
git clone https://github.com/fastapi/full-stack-fastapi-template.git /tmp/lenspy-realworld-upstream
git -C /tmp/lenspy-realworld-upstream checkout f8c6c147b12bb1c4d3253cc1b06f8b5ef81b10dd
uv sync --project /tmp/lenspy-realworld-upstream --frozen --package app --no-dev
uv pip install --python /tmp/lenspy-realworld-upstream/.venv/bin/python --no-index --no-deps /absolute/path/to/lenspy-0.1.0a7-py3-none-any.whl
/tmp/lenspy-realworld-upstream/.venv/bin/python /absolute/path/to/LensPy/benchmarks/realworld/run.py \
  --upstream /tmp/lenspy-realworld-upstream \
  --samples 9 --requests 100 --hotpath-iterations 4000 \
  --output /absolute/path/to/realworld.json
```

脚本拒绝错误提交和存在已跟踪修改的上游 checkout；实际补丁仅应用到临时目录。不会连接配置中的 PostgreSQL，也不会修改上游已跟踪源码。Python 导入可能产生被 Git 忽略的字节码缓存。上游数据库连接参数和 JWT 密钥均替换为公开 fixture 值。

修改辅助实现后，先用相同命令的 `--write-patches`（可省略 `--output`）重新生成补丁。`--hot-iterations` 是 `--hotpath-iterations` 的别名。可用 `--samples 3 --requests 6 --hotpath-iterations 100 --warmup-requests 2 --warmup-hotpath 20` 做 CI smoke；所有 16 个正确性用例、拒绝前对象检查、失败后恢复和真实 SQL 更新 probe 仍然执行。

报告固定上游 SHA、关键源码及原始锁文件 SHA-256、生成应用文件与补丁 SHA-256、实验脚本与 LensPy 包源码哈希、Python/依赖版本及平台。正式性能采样应单独运行，避免同时执行类型检查、其他 benchmark 或构建。

## 上游出处与授权

- [原更新 route](https://github.com/fastapi/full-stack-fastapi-template/blob/f8c6c147b12bb1c4d3253cc1b06f8b5ef81b10dd/backend/app/api/routes/items.py)
- [原模型](https://github.com/fastapi/full-stack-fastapi-template/blob/f8c6c147b12bb1c4d3253cc1b06f8b5ef81b10dd/backend/app/models.py)
- [原认证依赖](https://github.com/fastapi/full-stack-fastapi-template/blob/f8c6c147b12bb1c4d3253cc1b06f8b5ef81b10dd/backend/app/api/deps.py)
- [原接口测试](https://github.com/fastapi/full-stack-fastapi-template/blob/f8c6c147b12bb1c4d3253cc1b06f8b5ef81b10dd/backend/tests/api/routes/test_items.py)

补丁保留了少量上游上下文，随附原 MIT 授权文本 `UPSTREAM_LICENSE.txt`，Copyright (c) 2019 Sebastián Ramírez。上游源码不在 LensPy 分发中整库复制。
