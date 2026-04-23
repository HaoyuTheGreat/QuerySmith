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

## 5. Agentic loop + self-healing via `is_error` flag

**决策（Decision）：**
Agent 的核心不是 single-shot LLM 调用，而是一个 **while loop**：每轮看 Claude 的
`stop_reason` —— `end_turn` 退出、`tool_use` 调工具把结果喂回、其他 abort。
工具结果带 `is_error: bool`，让 Claude 看到错误自己重写 SQL 重试。

**为什么（Why）：**
Text-to-SQL 最大的痛点是 **LLM 生成的 SQL 会错** —— 列名拼错、语法冲突
（比如 `QUALIFY ROW_NUMBER()` 和 `AVG()` 放在同一层 SELECT 就会冲突）。
single-shot 调用碰到这种情况就是死路。Agentic loop 让 Claude 把 BQ 的原始
报错作为下一轮输入，**自己决定怎么修**。

**实测观察到的 self-heal 案例：**
问 "average win rate across all wallets" 时：
- **Iter 1 SQL**：`SELECT AVG(win_rate) ... QUALIFY ROW_NUMBER(...)`
  → BQ 报错：`PARTITION BY expression references column wallet_id which is
  neither grouped nor aggregated`（aggregate 把 `wallet_id` 压没了，
  QUALIFY 找不到它）
- **Iter 2 SQL**：重构成 CTE 先取 latest classification 再 AVG → 成功

另一次跑 Claude 用的是 subquery 写法，**同一个错两种修法** —— 说明 LLM 是
non-deterministic 的，但语义等价、结果一致。

**设计原则：**
- **Don't swallow errors（不藏错误）**：把原始 BQ 报错透传回 Claude，
  `is_error=True` 作为信号。`try/except` 里 `return str(e)` 就行，不需要
  美化 —— Claude 自己看得懂原始报错，美化反而丢细节。
- **max_iterations 兜底**：不相信"Claude 总能修好"，设 10 轮上限防止
  无限循环烧 token。
- **区分"代码能恢复的错"和"人该介入的错"**：SQL 错 → loop 吃下去自愈；
  API 配额 / 网络错 → 直接抛出给 CLI 层，让用户知道是外部问题。

**面试可以怎么讲：**
> "The agent loop is the core of self-correction. Instead of a single API call,
> I keep dispatching tools and feeding results back until Claude says end_turn
> or I hit max_iterations. BigQuery errors pass back with `is_error=True` —
> Claude reads the raw error text and rewrites the SQL next iteration. I watched
> it fail on a QUALIFY/aggregate conflict and recover with a CTE, completely
> unprompted. No retry logic from me — the retry behavior comes from the model."

---

## 6. Multi-turn context persistence（多轮对话持久化）

**决策（Decision）：**
CLI 在 `main()` 里维护一个 `messages: list` 局部变量，每轮 `run_agent` 把新的
user message、Claude 的 response、tool_use + tool_result 都追加进去，下一轮
整个列表再传给 API。全程保留完整对话历史。

**为什么（Why）：**
真实用户不会每句话都重复完整指代：
```
Q1: How many wallets do you have? → 341
Q2: Which one has the highest PnL?         ← "one" = wallets
Q3: Give me the ones marked as market_maker ← "the ones" = wallets
```

"which one" / "the ones" 都是**代词指代（pronoun resolution）**，必须有上下文。
Claude 的 API 是 **stateless** 的 —— 如果每轮传 `messages=[]` 重置，Q2 就相当于
"which one" 这句话没有任何 context，要么瞎猜要么要求澄清。

**实测观察：**
T2 / T3 中 Claude **正确解析了所有代词**，直接出结果，没要求澄清。完全靠
`messages` 历史。

**设计原则：**
- **Stateful conversation layer, stateless model**：LLM API 永远 stateless，
  conversation state 放在客户端（我们的 `messages` 列表）。
- **State 归属要明确**：v1 存在 `main()` 局部变量里 —— session 级，进程退出就丢。
  v2 可以持久化到 SQLite；v3 上 Redis。**存哪里是渐进的，存不存是必须的**。

**代价（trade-off）：**
每轮都要 resend 完整历史 → **input tokens 累积膨胀**。本次 session 实测：
```
T1 input:  5,297 tokens  (baseline)
T2 input:  7,414 tokens  (+40%)
T3 input: 19,131 tokens  (+160%  ← T2 的大表格进了历史)
```
对话越长越贵 —— 这是 multi-turn 架构的**固有代价**，不是 bug。v2 要加
sliding-window trimming 或 summarization 来控制膨胀。

**面试可以怎么讲：**
> "I keep conversation state client-side in a Python list. The Anthropic API is
> stateless — every call I re-send the full history so Claude can resolve
> pronouns like 'which one' or 'the ones'. In testing, a 3-turn session hit 4×
> the input tokens on turn 3 vs turn 1 because the history compounded. In v2
> I'd add sliding-window trimming above some token threshold — accept that
> older turns are less relevant than recent ones."

---

## 7. Cost observability + token compounding

**决策（Decision）：**
`run_agent` 返回的 `usage` dict 里带 `cost_usd`（用模块级 pricing 常量计算）。
CLI 在每轮打印 per-turn cost + session 累计 cost。退出时打印 final summary。

**为什么（Why）：**
LLM 应用有个反直觉的成本特性：**每轮成本不固定**。传统 API 按次收费可预测，
LLM 按 token 收费，而 token 用量取决于 5 个变量：
1. System prompt 大小（固定，~1100 tokens）
2. 用户问题本身
3. **历史消息累积**（multi-turn 的大杀器）
4. Tool 结果长度（1000 行 vs 10 行的 JSON）
5. Self-heal 的迭代次数

没有 observability，**上线前没人能预估月度成本** —— 这是 LLM 项目常见的
"demo 很便宜、生产账单失控"的直接原因。

**设计原则：**
- **Observable by default**：成本数据跟功能一起出，不是事故后补的。就像
  给 web app 加 structured logging，不是等故障了才加。
- **Pricing constants 模块级 + 单点修改**：`INPUT_PRICE_PER_MTOK = 3.00`
  在 `agent.py` 顶部，模型价格变了只改一行。不散落在 `run_agent` 内部。
- **Tokens + USD 都打印**：tokens 是原生数据（调试用）、USD 是人类直觉
  （决策用）。缺一都不够好。

**本次 session 实测数据：**
```
T1: iters=2, cost=$0.0177  (basic count)
T2: iters=2, cost=$0.0354  (top 10 table)
T3: iters=3, cost=$0.0782  (market_maker filter + silent self-heal)
Total: 3 turns, $0.1313
```
T3 贵在两个维度叠加：**input tokens 多**（历史累积）+ **iters 多**（self-heal）。
每一个维度都是 agentic 架构的代价可视化。

**面试可以怎么讲：**
> "I instrumented cost tracking from day one — per-turn and cumulative USD
> printed after every response. LLM apps need this because cost depends on
> prompt size, conversation history, tool result size, and self-heal iterations
> — none of which are fixed. Without visibility, you can't capacity-plan or
> catch regressions where a model starts burning more tokens than expected.
> For v1, printing is enough; in production I'd pipe this into Datadog or
> structured logs."

---
