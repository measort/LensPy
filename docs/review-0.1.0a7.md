# a7 推送后审阅：表示边界与真实项目验收

## 结论

本轮补齐 MIT 许可、issue 表单和两个操作表示边界，并修正“手写基线”的解释范围。外部验收选用真实 FastAPI 项目的现有平面 CRUD，结果是：**这条路径采用 LensPy 没有代码量收益，变换热点也更慢，应保留直接手写。** 同协议微基准通过不能替代这个应用结论。

审阅基线是 [`79a25d9`](https://github.com/measort/LensPy/commit/79a25d9dfa87c518034799cdd92dd756ddca7ab8)，分支 `codex/sequential-async-patch-a7`、[PR #5](https://github.com/measort/LensPy/pull/5)。已核实该原始提交的 [CI run](https://github.com/measort/LensPy/actions/runs/46706589378) 成功。原来的 a7 Windows 报告仍保留；下文是独立的新实验，不能把两个环境的绝对耗时拼接成趋势。

## 1. 三个审阅问题

### 基线偏袒

旧 `handwritten` 对照要求手写同样调用 callback，并为 checked 成功焦点构造 `Ok` / `Valid`。这能回答“支持同一回调协议时，解释器加了多少成本”，不能回答“业务直接手写要多少成本”。旧 Patch 手写还先生成临时 replacements dict，再复制父 dict 和 update；这也不是最简实现。

更新后的 [微基准](../benchmarks/effect_interpretation.py) 显式分开：

| 实现 | 测量范围 |
| --- | --- |
| `handwritten_callback` | 已知结构、相同 callback / checked 协议与顺序；Patch 保留全部原始读取先于编辑、拒绝路径、一次父级复制 |
| `handwritten_fused` | 将本基准的固定增量／负值检查内联；去掉不必要的逐焦点 callback 和成功包装，作为该业务规则的应用下限 |
| `lenspy` | 真实的可复用操作对象及公开合同 |
| `generator_probe` | 实验性 suspend/resume 内核；不代表完整解释器 |

fused 方案只对声明的输入族、纯业务规则和暂停位置等价，不假装支持任意用户函数。新增六个基准合同测试，覆盖全部 59 个场景的各实现、空列表 identity、源不变、短路与累积、Issue 子类、相对路径、Patch 预读、普通异常、取消及暂停次数。元数据构造的计时边界对齐，版本顺序交替、实现顺序轮转。

历史 a1/a2 的宽字典比较是八次逐次修改与一次批量重建的算法比较，不能单独作为解释器优化幅度。旧报告不重写；相关历史说明已增加范围注记。

### `str` 子类

不能将未复现的问题写成已确认缺陷：基线 `_plain_string` 使用 `str.__str__(value)`，在 CPython 3.12.14、3.13.5、3.14.10 上都返回 exact `str`，没有调用覆盖的字符串钩子。

实际复现的遗漏是直接构造 `Update(fn, HostileString("label"))`：原来的 `repr` 会执行子类 `__format__`。现在所有 `Read` / `Update` / `CheckedUpdate` / `AsyncUpdate` 构造时都拥有规范化的普通字符串；backend 也通过被动的 `safe_repr` 表示。`_plain_string` 与 `Description.label` 使用 builtin `str.__len__`、`str.__getitem__`，先限长再取得 exact `str`，不为截断复制完整的超长子类字符串。元数据上限为 120 字符。

### `Update.then` 描述总长

5,000 段链在基线中使 `_description` 达到 85,007 字符、`repr` 达到 85,031 字符。当前保存的操作描述最多 **2,048 字符**；对应 `Update` 的 `repr` 为 2,072 字符。截断保留 `...`，后续组合不会继续复制不断增长的前缀。相同规则覆盖 `Read.then` 和两种 `AsyncUpdate` 后继组合，直接构造也适用。

这是构造时的限长，而非最后输出时才截断。`__call__` 执行路径没有改变，执行仍为嵌套顺序调用；**不保证任意长度执行链的栈安全**。回归用例在准备／表示阶段禁止调用业务函数、源访问和字符串子类钩子。[固定探针与三个 Python 版本的结果](../verification/a7-review/repr-probe.json)。

## 2. 修正后的微基准给出什么结论

同一 Linux / CPython 3.12.14，原始 a7 与审阅版分别在独立进程导入；每版本两轮，每轮六个样本，15 ms 校准目标。以下是审阅版已准备操作的执行中位数，单位 μs：

| 场景 | 同 callback 手写 | 内联规则手写 | LensPy |
| --- | ---: | ---: | ---: |
| 同步 list，1,000 项 | 42.878 | 19.377 | 45.026 |
| 同步 Validated list，1,000 项成功 | 271.689 | 44.655 | 359.602 |
| 同步 Patch，64 键／8 编辑 | 2.031 | 0.684 | 4.742 |
| 异步 Patch，64 键／8 编辑，无暂停 | 2.840 | 0.821 | 5.310 |

例如只看第一行的 callback 手写，会把 45.026 对 42.878 描述成“接近手写”；业务能内联时，合理对照是 19.377。checked 包装的差距更明显，说明协议本身的成本不能被藏在两边都承担的共同开销中。

表示修复也有准备成本：本轮同步 list 的 LensPy 准备中位数从原始 a7 的 2.890 μs 到 3.969 μs，Validated list 从 3.537 到 4.335 μs。新增规范化在准备阶段运行，不能宣称免费；重复执行应复用操作。原始/审阅版执行代码没有因此改写，不把采样中的小幅时间差归因于新的执行优化。

[原始样本、源码哈希、顺序及迭代数](../verification/a7-review/microbenchmark.json)。本表只描述微基准；应用判断使用下一节。

## 3. 真实 FastAPI 项目

上游是 [fastapi/full-stack-fastapi-template](https://github.com/fastapi/full-stack-fastapi-template)，固定提交 [`f8c6c147b12bb1c4d3253cc1b06f8b5ef81b10dd`](https://github.com/fastapi/full-stack-fastapi-template/tree/f8c6c147b12bb1c4d3253cc1b06f8b5ef81b10dd)。使用实际 [`PUT /api/v1/items/{id}`](https://github.com/fastapi/full-stack-fastapi-template/blob/f8c6c147b12bb1c4d3253cc1b06f8b5ef81b10dd/backend/app/api/routes/items.py)、`Item` / `ItemUpdate` / `ItemPublic`、原 JWT 验证与权限逻辑。它是实际可运行的开源全栈应用模板，不是已经观测过生产流量的部署。

原生更新块很短：

```python
update_dict = item_in.model_dump(exclude_unset=True)
item.sqlmodel_update(update_dict)
```

其后保留原来的 `session.add / commit / refresh`。比较三种实现：

| 方案 | 更新合同 |
| --- | --- |
| native | 原路由原样，直接修改 ORM 字段 |
| handwritten | 对真实模型做字典快照，用 `source | changes` 构造候选，`ItemPublic.model_validate` 成功后更新原 ORM 对象 |
| lenspy | 相同快照、相同最终校验和原 ORM 对象，候选通过公开 `item / edit / patch` 产生 |

后两者具有相同的“候选通过校验前不修改 ORM 字段”合同。native 是现有项目成本参照，合同不同，不拿它的更少工作伪装成严格等价优化。也没有给手写增加通用 callback 或 Result 包装。

LensPy 只在模块加载时构造两个固定字段 optic。请求中的值不同，`edit`、`patch`、地址计划和执行全部每次重新准备，**计入热点与 ASGI 时间**。该实验使用平面字典 optic 与上游 Pydantic 校验；没有假装把 ORM 对象交给纯模型重建器，也没有增加有利于 optics 的人工嵌套数据。

### 完整改动量

对固定上游生成实际可应用补丁，并运行 `git apply --check` / `--numstat`：

| 方案 | 新增行 | 删除行 | 总改动 |
| --- | ---: | ---: | ---: |
| 原生 | 0 | 0 | 0 |
| 手写候选校验 | 26 | 1 | **27** |
| LensPy 候选校验 | 35 | 1 | **36** |

计数包含 route import/调用、完整 helper（含空行和错误映射）以及 LensPy 依赖声明。LensPy 比同合同手写多 **9 行**，没有代码压缩。实验使用上游原 `uv.lock` 加本地 LensPy wheel 叠加安装；没有重新解析部署锁文件，36 行不是完整生产迁移成本。共同实验夹具不属于应用补丁。

[手写补丁](../benchmarks/realworld/patches/handwritten.patch) · [LensPy 补丁](../benchmarks/realworld/patches/lenspy.patch)

### 热点耗时

Linux、CPython 3.14.10；上游锁定 FastAPI 0.141.1、SQLModel 0.0.47、Pydantic 2.13.5。每场景十二轮平衡顺序，每臂每轮预热 600 次、计时 6,000 次。热点包含请求模型 `model_dump`、候选准备/复制/校验及 ORM 更新块，不含 HTTP 和数据库事务。下表为十二个批次均值的中位数，单位 μs：

| 更新场景 | native | 手写候选 | LensPy 候选 |
| --- | ---: | ---: | ---: |
| title | 4.768 | 11.931 | 19.978 |
| description | 4.640 | 14.421 | 22.066 |
| 两字段 | 5.944 | 13.241 | 22.218 |
| 空请求 | 2.261 | 2.043 | 2.076 |

双字段热点约为同合同手写的 **1.68 倍**，增加约 **8.98 μs**。空请求不构造候选，两种 helper 都直接返回；其相近结果不能作为 LensPy 有优势的证据。

### 请求全过程

同一真实 router 挂载到 FastAPI，经 HTTPX ASGI transport 发送请求；保留请求解析、实际 JWT 校验、数据库用户查询、权限判断、真实 SQL 事务、refresh、响应验证和 JSON 编码。每臂每轮预热 24 请求、计时 120 请求；非空请求交替 A/B 值，避免同值写入被 ORM 省略。

下表为中位数 ± MAD（中位数绝对偏差），单位 ms：

| 更新场景 | native | 手写候选 | LensPy 候选 |
| --- | ---: | ---: | ---: |
| title | 3.326 ± 0.324 | 3.267 ± 0.418 | 3.695 ± 0.614 |
| description | 3.447 ± 0.418 | 3.289 ± 0.359 | 3.371 ± 0.332 |
| 两字段 | 2.805 ± 0.090 | 2.830 ± 0.034 | 3.006 ± 0.154 |
| 空请求 | 2.723 ± 0.095 | 2.708 ± 0.090 | 2.636 ± 0.145 |

请求级噪声明显，不能把两字段约 6.2% 的中位数差全部归因于 LensPy，也不应从空请求的反向差值宣称提速。这是批次平均服务时间的样本，**不是单请求 p95/p99 或并发吞吐**。代码量与独立热点结果已经足以否定本场景中的采用收益，不需要把噪声解释成有利的故事。

### 正确性和适用边界

16 个 HTTP 用例 × 3 种实现均通过。覆盖字段省略/null、空请求、额外字段、404/403、缺失/错误 token、422 类型/约束错误、缺失请求体。前 15 个用例要求 HTTP 内容和最终数据库状态三者完全一致。

`title: null` 单独记录合同差异：native 在 SQL NOT NULL 约束处返回 500，两个候选实现提前返回 422。测试既确认数据库不变、失败后下一请求可正常提交，也直接确认候选拒绝没有先修改 detached ORM 对象，避免 rollback 掩盖提前 mutation。成功更新保留 ORM identity 和输入请求。独立 SQL probe 确认每臂三次交替写入产生三条 UPDATE，三次空请求产生零条 UPDATE；probe 在计时前移除。

数据库使用每臂独立的 SQLite 内存数据库，替代上游 PostgreSQL。共同 fixture 只将 User 查询的字符串 UUID 转为 `uuid.UUID`，解决两种数据库 binder 的差异；JWT 和权限函数原样保留。这不是 PostgreSQL 生产性能预测。实验也不包含 TCP、代理、前端、完整 `app.main` 的 CORS/Sentry、密码登录或部署并发。

[完整实验与命令](../benchmarks/realworld/README.md) · [原始样本、环境、补丁统计、逐用例响应、SQL probe 和源码哈希](../verification/a7-review/realworld.json)

## 4. 工程交付与新的验收标准

- 增加 MIT LICENSE，`project.license = "MIT"`、`license-files = ["LICENSE"]`，构建要求 setuptools ≥ 77.0.3。隔离 wheel 门槛检查 SPDX、声明、许可证归档与安装字节。
- 提供错误、功能、性能三类 issue forms；性能表单要求真实场景、合同、完整 diff、最简手写及原始样本，保留空白 issue 入口。模板合并到默认分支后才出现在 GitHub 新建 issue 页面。
- 保留同一 wheel 的 Python 3.12–3.15、可选 Pydantic 最低/当前、类型及分发门槛。新集成 CI 使用固定上游提交及锁文件，安装 distribution job 的同一 wheel，运行真实路由的完整正确性检查与小样本计时。CI 不设置抖动敏感的耗时阈值。
- 本地源码 135 项行为测试通过，strict mypy 2.4.1 / Pyright 1.1.414 继续通过 88 个正向类型断言和 54 个负向错误位置。隔离的无依赖 wheel 环境通过 122 项、跳过 13 个可选 Pydantic 用例，许可证和安装字节校验通过。新增基准回归检查的是测量对象的行为，不把同一实现的自洽性当成外部价值证明。[本地验证摘要](../verification/a7-review/validation.json)。

今后的功能候选应同时给出实际项目任务、上游固定版本、合理的直接实现、整体改动量、真实热点及请求级数据；额外重建／校验语义须单独说明。只有满足业务需求时才纳入类型化 optics，不把“所有读写都经过 LensPy”设为目标。

## 5. 下一步判断

该项目真实暴露了 `pydantic_field(Model, "description", str | None)` 的类型接口缺口：运行时可以接受联合类型表达式，但 strict mypy 2.4.1 对当前 `type[A]` 参数报错并错误地推断 `Field[Model, str]`。这不是本次字典实验已经解决的能力。

下一阶段优先研究能表达 Optional / union / 容器类型的公共字段见证，给实际项目模型增加正负类型合同；再选择确实需要跨字段或嵌套批次修改的真实任务验证表达收益。当前证据不支持优先加入全局计划缓存、通用 codegen 或并发解释器，也不支持把平面 CRUD 改写为 LensPy。动态替换值的准备成本值得继续 profile，但任何可复用计划接口都必须保留可审阅的同合同手写与完整准备计时。
