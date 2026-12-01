---
name: magpie-routing-tune
description: >-
  Audit, benchmark, and tune Magpie routing groups, reasoning effort tiers, Jev
  intent-classifier rules, and Alma/Pi/NY agent bindings. Use when new models
  drop, quotas shift, latency spikes appear, or the user asks to review/update
  Magpie routing tables (路由表/路由组/思考档位/Jev分流/模型换代调优).
allowed-tools:
  - Bash
  - Read
metadata:
  version: "1.0.0"
  date: "2026-12-01"
  machines: "Mac (SSOT), txy-sg (remote gateway), ny (Alma + Pi)"
---

# magpie-routing-tune

按「先摸底真源与额度 → 拉最新 Benchmark 档位断崖 → 对齐 Jev 判断层与锁档原则 → 原子落盘并双端验收」的固定套路，迭代 Magpie 路由表与多 Agent 绑定。**永远不靠背旧型号做决定，全部以现场查询结果为准。**

## 1. 先摸底现状（只读）

不要依赖记忆里的旧模型清单，先现场拉四份真源：

```bash
# 1) 本机路由组与各 Agent 当前绑定
magpie groups
magpie group smart && magpie group brain && magpie group worker && magpie group fast
magpie ls

# 2) 本机与远端真实额度（剔除登录过期/无套餐/按量误入的源）
magpie quota
ssh txy-sg 'export PATH=$HOME/.local/bin:$PATH; magpie groups'

# 3) 当天路由日志：按 (served_model, sent_effort) 统计真实 TTFT、总耗时 p50/p90/max 与错误率
#    日志位置：~/.config/magpie/routing/YYYY-MM-DD.jsonl
```

## 2. 拉最新 Benchmark（内置脚本，零依赖）

运行本 skill 自带的拉取脚本，同时拿到 **CursorBench（看思考档位断崖线）** 和 **BenchLM（看综合编码/Agentic/推理排名与定价）**：

```bash
SCRIPT="/Users/pancraslu/WorkingPlace/Coding/AI/pancras-skill/magpie-routing-tune/scripts/fetch_benchmarks.py"

# 默认同时拉 CursorBench + BenchLM coding Top 30
python3 "$SCRIPT"

# 按手头候选模型筛选对比全档位（可重复传 -f）
python3 "$SCRIPT" -f gemini -f opus -f sonnet -f grok -f deepseek -f glm

# 切 BenchLM 维度（coding / agentic / reasoning / overall）或输出 JSON
python3 "$SCRIPT" --source benchlm --category agentic --top 20
python3 "$SCRIPT" --json -f gemini -f grok
```

**看榜单的重点**：
- **CursorBench** 看同一模型在 `Low / Medium / High / Extra High / Max` 间的**分数断崖与步数变化**——找出「绝不能掉下去的低档」和「性价比最高甜点档」。
- **BenchLM** 看跨模型绝对梯队（coding / agentic / reasoning）和标价，决定谁进 `brain`、谁进 `worker`、谁只适合 `fast`。

## 3. 核心架构与调优铁律

### 3.1 路由组职责分层（不写死型号，按角色填池）
- `group/smart`：所有 Agent 默认单入口，按意图分发到 `worker` / `brain` / `fast`（**不要加 `effort >= high → brain` 这类规则**，否则客户端默认带 high 时会把所有简单题都拦截进大脑）。
- `group/brain`：深度思考/架构/审稿/复杂调试（`routing=order`），最强模型甜点档排首位，异构独立额度池排第二顶智商兜底，末尾用本机大池模型垫底防远端隧道断开。
- `group/worker`：主力编码与执行。大量开发时用 `routing=weight` + `stays=auto`（同会话粘住保缓存、多会话按权重分摊大池子），避免单池打爆。
- `group/fast`：标题、工具调用、压缩总结、备选分类器（`routing=order`，极速免费/厚积分池，`levels=low`）。
- `group/write`：手动专用的慢源/长文写稿组，**严禁把慢网页源（如首字超慢的 web 源）混进自动池**。

### 3.2 Jev 判断层（Intent Classifier）——务必显式核查
很多 Agent 和路由默认不知道网关里藏着一层独立意图分类器，调整或排障时必须把它算进链路：
- **作用**：在每轮新消息开始时，由轻量快速免费模型（`classifier`）花 ~0.5s 判断用户意图，只放三处高价值决策：
  1. `smart`：复杂规划/架构/深分析/长文 → `brain`；日常问答/小改/执行 → `worker`；压缩 → `fast`。
  2. `worker`：纯机械任务（查日志、搜文件、跑命令、改配置、简单问答）→ 直派极速执行池（并用 `use-effort=high` 锁档），省掉主力开发池额度并大幅提速。
  3. `brain`：简单短问/压缩 → 轻快大脑；极难架构/硬核 debug → 升档至最强模型的 `:xhigh`。
- **双层兜底（不会单点挂死）**：
  1. `classifierMore` 必须配 `group/fast`（主免费分类器限流/下线时自动切 `fast` 顶上）。
  2. 即使所有分类器都失败或信心不足（`< intent-sure`），Magpie 不报错，直接按无命中走组内默认路由。
- **为什么只用 Jev 做意图分流，不开 `effort=auto`**：Benchmark 证明很多模型掉到 `Low` 会断崖变傻；成员级直接锁死安全甜点档（`:high` / `:xhigh`）更稳，还省一次分类调用。

### 3.3 思考档位、防长尾与防卡死
- **成员级锁档杀长尾**：子代理常不传 `effort`（`None`），容易触发上游默认深度思考导致 200s+ 极端长尾。在成员 ID 后显式加 `:high` / `:xhigh` 锁死底线与上限；**注意嵌套 `group/<id>` 不接受 `:effort` 后缀**，在规则里用 `use-effort=` 控制。
- **组级放开 `levels`**：不设 `levels` 时 Magpie 取所有成员支持档位的交集（会被上限只有 `high` 的成员截断掉 `xhigh`）。显式设 `levels=low,medium,high,xhigh`（缺档成员 Magpie 自动映射最近档位）。
- **首字超时 `firstToken` 防死卡**：给 `worker`（如 30s）和 `fast`（如 20s）配 `firstToken`，防止上游静默卡死直到客户端 499 才断开且不切换。注：`magpie group set` CLI 暂未暴露该字段，需按 `group/build` 同格式对 `providers.json` 做原子 JSON 更新。
- **池子卫生**：
  - 共用额度池（如同一上游的强/弱两兄弟）优先把额度留给强模型，弱的移出自动池。
  - 按量计费中转（如 `apiget`）不要混进免费自动池。
  - 定期从 `auto-*` 组摘除已过期或无套餐的失效源。

## 4. 变更红线与多端同步

1. **改前必备份**：每次改 `~/.config/magpie/providers.json` 前先留时间戳备份 `providers.json.bak.YYYYMMDD-HHMMSS`。
2. **严禁回写脱敏占位符**：部分运行环境的命令 stdout 会把 43 位 base64url 模型 ID 脱敏为 `{{SECRET_xxx}}`。修改配置时必须用 Python 直接读磁盘 `providers.json` 获取真值，再调用 `magpie` CLI 或临时文件 + `os.replace` 原子写盘，写完校验文件中无 `{{SECRET_` 残留且 JSON 合法。
3. **Alma 专家绑定**：Magpie 的 `when=subagent` 规则认不出 Alma 子代理，必须在 Mac 与 NY 两端 Alma 的 `agents.profiles` 中显式绑定（规划/设计/审稿类 → `group/brain`，开发/调研/运维类 → `group/worker`，`toolModel` & `autoCompact.summaryModel` → `group/fast`）。
4. **Mac 是 SSOT，改完必刷 NY 缓存**：
   - 刷新 NY Alma 模型能力缓存（更新 `reasoningLevels`）：
     `ssh ny 'curl -s -X POST http://127.0.0.1:23001/api/providers/<mac-magpie-provider-id>/models/fetch'`
   - 改 NY Pi 必须直接改 `/root/.pi/agent/settings.json` 与 `models.json`（NY 上的 `magpie pi` 操作的是 NY 本地 Magpie，不含 Mac 的 `group/*`）。

## 5. 实测验收清单

每次改完路由表，必须用真请求 + 日志双重验证才算收工：
1. 走 `http://127.0.0.1:3425/v1/chat/completions` 分别打一次 `smart`（简单/复杂）、`worker`（机械/编码）、`brain`（简单/极难）、`fast`。
2. 读 `~/.config/magpie/routing/YYYY-MM-DD.jsonl` 新增条目，核对 `rule.n`、Jev `classified.intent`、实际 `served` 模型、`sent_effort`、`status=200` 与耗时。
3. 核对 Mac 与 NY Alma 的 `capabilities.reasoningLevels` 与 Magpie 上游 `/v1/models` 一致。
