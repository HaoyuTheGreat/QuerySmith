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
