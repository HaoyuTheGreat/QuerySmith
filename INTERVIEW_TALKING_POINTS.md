# SqlAssistant — Interview Talking Points

> 这个文件记录项目中每个有讲点的设计决策、工程取舍、踩坑经历。
> 每做完一个决策或解决一个问题，就追加一条。面试前直接翻这个文件复习。

---

## 1. Security-first：只读 service account（不可妥协的设计边界）

**决策（Decision）：**
在写任何 SQL 执行代码之前，先创建一个**专用的只读 GCP service account**
（`sqlassistant-reader`），只授予：
- `roles/bigquery.dataViewer`（只读查看数据）on `whale_tracker` dataset
- `roles/bigquery.jobUser`（能提交查询 job）on project

**为什么（Why）：**
这是一个 **LLM 应用（LLM application）**—— Claude 会生成 SQL 并执行。
如果用的 service account 有写权限，哪怕 prompt 里写了"你只能 SELECT"，
也不能依赖 LLM 自觉。一旦 Claude 生成 `DELETE` / `DROP` / `UPDATE`，
数据就真的被改了。

**设计原则（Design principle）：**
**Defense in depth（纵深防御）** —— 不信任 LLM 输出，在基础设施层
（infrastructure layer）强制约束。就算 prompt 被越狱（jailbreak）、
Claude 搞错了、代码里 SQL 校验（validation）有 bug，GCP 层也会直接
拒绝非 SELECT 语句，因为这个账号根本没有写权限。

**为什么不复用 SWT 的 service account：**
SWT（SmartWalletsTracker）的 runner/scheduler SA 有写权限——它们要
insert 数据到 `raw_swaps`、`analyzed_swaps` 等表。复用就等于把写权限
暴露给 LLM，违反 **principle of least privilege（最小权限原则）**。

**面试可以怎么讲：**
> "I treated the LLM as untrusted input. Even though the prompt constrains it
> to SELECT queries, I enforced read-only access at the IAM layer with a
> dedicated service account. Defense in depth — the GCP layer rejects writes
> regardless of what the model generates."

---

## 2. Bootstrap 顺序：安全边界先于代码（Security boundaries before code）

**决策（Decision）：**
在写任何 Python 之前，先完成：SA 创建 → IAM 授权 → `.gitignore` → `git init`。
连接测试脚本是**最后**才写，也是第一个验证端到端（end-to-end）能跑通的东西。

**为什么（Why）：**
如果顺序反了——先 `git init`、先写代码、再配 IAM——会有两个风险：
1. **Key 可能意外进 git 历史**。Git 历史里的 secret 即使后面 delete 也很难根除
   （要 rewrite history、force push），而且提交过的 key 必须 revoke
2. **权限配置错误发现得晚**。SA 如果多给了权限，代码跑得通就不会报错，
   问题藏到事故时才暴露（**failure mode 失败模式是"静默过度授权"**）

**第一次 smoke test 的产出：**
```
[OK] Connected. `wallets` table has 281 rows.
```
一行输出同时证明了 5 件事：`.env` 加载 OK、key 路径对、IAM 认证通过、
`jobUser` + `dataViewer` 组合正确、dataset 可读。**信息密度高的测试胜过一堆
unit test** —— 这是 smoke test 的设计哲学。

**面试可以怎么讲：**
> "I set up credentials and .gitignore before writing any code. The first script I
> wrote was a smoke test that proved the IAM chain worked end-to-end in one line
> of output. Getting the security boundary right first meant I never had to
> panic-rotate keys later."

---

## 3. `bq_client.py`：单一瓶颈 + 分层 guardrails

**决策（Decision）：**
把 `google-cloud-bigquery` SDK 包进 `BQClient` 类，作为所有 BQ 调用
的**单一瓶颈（single chokepoint）**，强制两类 guardrail：
1. **Query timeout** —— 服务端 + 客户端双层
2. **Row cap** —— SQL 层自动注入 LIMIT + 结果层循环截断双层

**为什么（Why）：**
LLM 生成的 SQL 不可信。可能忘加 `LIMIT` 扫百万行的 `raw_swaps`，可能写
笛卡尔积跑几分钟不收手，可能让 agent loop 因为某次慢查询整个吊死。
把防护栏集中在**一个文件、一个类**里，保证"所有 BQ 流量都走同样的规则"——
而不是散在各个调用点、容易漏一处就破功。

**设计原则（Design principles）：**

- **Wrapper pattern（包装器模式）**：底层 SDK 功能全但"锋利"，包一层后
  只暴露我允许的接口。将来想换成 Snowflake、或者加审计日志（audit log）
  都只改这一个文件。

- **Defense in depth 的两个维度：**
  - **Timeout：** server-side (`job_timeout_ms`) 控制 GCP 端**资源消耗**
    —— BQ 会真的 abort job、停止计费；client-side (`.result(timeout=...)`)
    控制 Python 端**阻塞时间** —— 网络挂了也不会无限等。
  - **Row cap：** SQL `LIMIT` 控制 BigQuery **扫描字节数**（billing 层，
    BQ 按扫描量而不是返回量计费）；结果截断控制 Python **内存**（stability 层）。
  - 每一层解决**不同的失败模式**，单独都不够。

**面试可以怎么讲：**
> "I wrapped the BQ SDK in a BQClient class — a single chokepoint for all DB
> calls. Guardrails are layered: query timeout on both server and client,
> and row cap as both injected SQL LIMIT and result-level truncation. Each
> layer solves a different failure mode — the SQL LIMIT controls billing
> (bytes scanned); result truncation controls memory. Either alone has holes;
> together they close them."

---

## 4. Engineering-complete ≠ Operationally-ready

**观察（Observation）：**
`exchange_wallets` 表已经建好、schema 定义清楚、pipeline 里的过滤逻辑
（`ingest_wallets.py` 里 `cex_set = bq.fetch_exchange_wallet_addresses()`）
也接进来了 —— 但表本身**目前是空的**。

这不是"没做完"，是**工程和运营分属两个阶段**：
- **Engineering work（工程工作）**：把系统的"结构"建起来 —— 表、接口、
  过滤逻辑、上下游接线。一次性，可以版本控制。
- **Operational work（运营工作）**：往系统里**喂具体的值** ——
  比如手动加 Binance / Coinbase 的 hot wallet 地址。持续性，属于 runbook。

**面试可以怎么讲：**
> "There's a distinction I try to be explicit about: engineering completion
> vs operational readiness. The exchange_wallets filter was engineering-complete
> on day one — schema, query, pipeline hook all in place — but populating it
> with known CEX addresses is an operational task that belongs in the runbook,
> not the codebase. Confusing the two leads to two failure modes: you either
> ship half-implemented code thinking 'the data will come', or you delay
> shipping infrastructure waiting for data that doesn't exist yet. Separating
> them lets you ship the engineering cleanly and treat data population as its
> own track."

**为什么值得讲：**
- 显示你理解**生产系统生命周期（lifecycle）**，不是"代码写完就结束"的学生思维
- 用简单的二元切分（engineering/operational）回答一个容易被问到的问题：
  "你的项目看起来某某功能没数据，是没做完吗？" → "不，infra 完成了，
  数据填充是 operational 不是 engineering"

---
