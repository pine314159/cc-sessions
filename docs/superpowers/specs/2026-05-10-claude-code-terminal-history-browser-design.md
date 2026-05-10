# Claude Code 终端历史对话浏览器设计稿

**日期：** 2026-05-10  
**状态：** 已确认，可进入实现计划  
**范围：** V1 主线（地基优先）

---

## 1. 问题定义

Claude Code 用户大量工作发生在终端里，但历史对话分散在本地 transcript 中。用户经常只记得模糊线索，比如某个问题主题、某次排障场景、某个项目或分支，却记不住 `session_id`，也不知道会话落在哪个项目目录。桌面侧边栏能浏览历史，终端当前没有同等顺手的找回入口。

V1 要解决不是“再做一个聊天界面”，而是“在不知道 `session_id` 时，如何在几秒内找回正确旧上下文，并立刻继续使用”。

## 2. 目标与非目标

### 2.1 目标

- 从本地 `~/.claude/projects/**/*.jsonl` 建立只读索引
- 支持按关键词、项目、工作目录、分支、时间过滤和检索历史会话
- 让用户在 1-2 次移动内认出目标会话，而不只是在结果里“搜到”它
- 提供三个核心动作：继续会话、打开原始文件、复制 `session_id`
- 对 schema drift、坏行、缺依赖、索引损坏、源文件缺失给出可诊断反馈

### 2.2 非目标

- 不做云同步
- 不做服务端
- 不做全屏重型 TUI 框架
- 不做 Linux / Windows 动作映射
- 不做 `recent/hot sessions`
- 不做增量索引，V1 只做显式全量索引

## 3. 方案选择

考虑过三条路：

1. 直接扫 JSONL + `fzf`
2. SQLite FTS5 + `fzf` 预览器
3. 卡片优先浏览器 + 按需深搜

确认主线为 **SQLite FTS5 + `fzf` 预览器**。

原因：
- 比直接扫文件更稳，能承载排序、snippet、过滤和后续扩展
- 比卡片优先更克制，不会过早把赌注压在表现层
- 能同时解决“找得到”和“认得出”两个核心问题

## 4. 系统架构

```mermaid
flowchart LR
    A[~/.claude/projects/**/*.jsonl] --> B[Transcript Adapter]
    B --> C[Index Builder]
    C --> D[(SQLite / FTS5)]
    D --> E[Search Selector]
    E --> F[Preview Builder]
    E --> G[Action Runner]
    C --> H[index.meta.json]
    H --> I[Doctor]
```

### 4.1 模块边界

#### Transcript Adapter
- 解析 transcript JSONL
- 过滤空内容、hook 成功回显、`<bash-stdout>`、`<bash-stderr>`、纯命令噪音
- 提取首个有效 user 问题
- 在输入不兼容时 fail-closed，避免 silent bad index

#### Index Builder
- 负责全量扫描本地 transcript
- 构建 `sessions`、`messages`、`fts_messages`
- 写入 `index.db.tmp`，成功后原子替换正式库
- 生成 `index.meta.json`

#### Search Selector
- 先做 `project_slug / cwd / git_branch / 时间` 过滤
- 再走 FTS5 召回
- 排序按：FTS 命中质量 → `last_active_at` → `hit_count`

#### Preview Builder
- 输出 `why_matched`
- 输出首个有效 user 问题
- 输出相关 snippet
- 支持 raw transcript fallback
- 源文件缺失时退回索引元数据展示

#### Action Runner
- `resume`：`claude -r <session-id>`
- `open`：`open <source-file>`
- `copy`：`pbcopy`
- 所有动作必须走 argv，不允许 shell 拼接

#### Doctor
- 检查依赖、索引健康、schema/version、锁状态、warning/incompatible/partial 信号

## 5. 数据模型

### 5.1 索引落盘路径

- 索引目录：`~/.cache/ccr/`
- 主数据库：`~/.cache/ccr/index.db`
- 临时数据库：`~/.cache/ccr/index.db.tmp`
- 锁文件：`~/.cache/ccr/index.lock`
- 诊断元数据：`~/.cache/ccr/index.meta.json`

### 5.2 SQLite Schema

#### `sessions`
- `session_id` TEXT PRIMARY KEY
- `project_slug` TEXT
- `project_path` TEXT
- `cwd` TEXT
- `git_branch` TEXT
- `started_at` TEXT
- `last_active_at` TEXT
- `title` TEXT
- `summary` TEXT
- `first_user_prompt` TEXT
- `message_count` INTEGER
- `source_file` TEXT
- `file_mtime` INTEGER

#### `messages`
- `id` INTEGER PRIMARY KEY
- `session_id` TEXT
- `ts` TEXT
- `role` TEXT
- `msg_type` TEXT
- `content` TEXT
- `ordinal` INTEGER

#### `fts_messages`
- FTS5 虚表
- 索引字段：`content`
- 通过 `session_id` 和 `messages.id` 回查原消息

#### `meta`
- `schema_version` INTEGER
- `tool_version` TEXT
- `adapter_version` TEXT
- `built_at` TEXT
- `source_root` TEXT

### 5.3 抽取规则

- `title`：默认取首个有效 user 问题
- `summary`：取前 3 条有效 user 消息和前 2 条有效 assistant 消息，拼接后截断
- `snippet`：按 FTS 命中实时生成，不预生成全量缓存
- `first_user_prompt`：保留未压缩首个有效 user 文本

## 6. CLI 与交互

### 6.1 子命令

- `ccr doctor`
- `ccr index [--rebuild]`
- `ccr search [query]`
- `ccr open <session-id>`

### 6.2 `fzf` 交互动作

- `Enter`：继续会话
- `Ctrl-Y`：复制 `session_id`
- `Ctrl-O`：打开原始 transcript 文件
- `Ctrl-T`：切换 raw transcript preview
- `Ctrl-R`：刷新 preview

### 6.3 结果展示原则

列表项至少展示：
- `title`
- `last_active_at`
- `project_slug`
- `git_branch`

preview 至少展示：
- `why_matched`
- `first_user_prompt`
- `snippet`
- `source_file`
- `session_id`

## 7. 失败模型

### 7.1 必须 fail-closed 的场景

- transcript 缺关键字段，如 `session_id`
- schema version 不兼容
- sqlite 库损坏
- `source_file` 越界
- 非法 `session_id`

这些情况都不能继续假装成功，也不能混入 ready index。

### 7.2 可降级但必须显式提示的场景

- JSONL 某一行损坏
- 未知 `msg_type`
- 源文件已删除
- `claude`、`fzf`、`pbcopy` 缺失
- stale lock
- source 新于 index

### 7.3 状态矩阵

| 场景 | 期望行为 |
| --- | --- |
| 索引库不存在 | 提示先运行 `ccr index` |
| 查询无结果 | 显示 `No matches` |
| 坏 JSONL 行 | 跳过坏行，汇总 warning |
| 数据库损坏 | 拒绝查询并提示重建 |
| 未安装 `fzf` | 明确报错并退出 |
| Claude CLI 不可用 | 禁用 resume 并提示 |
| 原文件已不存在 | preview 降级到索引元数据 |

## 8. 安全边界

- `session_id` 必须经过格式校验
- `source_file` canonicalize 后必须仍在 `~/.claude/projects/`
- 所有外部命令都走 argv 数组
- 不执行 shell 插值，不拼接用户输入进命令字符串
- doctor 输出要给出明确下一步，不能 silent fail

## 9. 性能与体验目标

- 首次全量建索引：p95 < 5s
- warm query：p95 < 300ms
- preview 切换：p95 < 100ms
- raw toggle：p95 < 200ms
- `ccr doctor`：p95 < 1s
- 用户在 3-10 秒内找回目标历史对话
- 用户在 1-2 次列表移动内认出目标 session

## 10. 测试策略

```mermaid
flowchart TD
    A[Adapter contract] --> B[Index lifecycle]
    B --> C[Search correctness]
    C --> D[Preview correctness]
    D --> E[Action safety]
    E --> F[Benchmark]
    F --> G[Recognition eval]
```

### 10.1 测试优先级

1. Adapter contract
2. Index lifecycle
3. Search correctness
4. Preview correctness
5. Action safety
6. Benchmark
7. Recognition eval

### 10.2 关键验收门

- schema drift 不会导致 silent bad index
- 搜索始终读取最后一次成功快照，不读取半成品库
- 特殊字符和中英混合 query 稳定工作
- preview 信息可解释，不是假装智能摘要
- 越界路径和命令注入都被拦住
- recognition eval 用真实历史数据，不允许只跑 synthetic fixtures

## 11. V1 范围结论

V1 采用“地基优先”推进顺序：
1. transcript adapter 契约
2. schema 与 index lifecycle
3. 状态模型和 doctor
4. search / preview / actions
5. benchmark 与 recognition eval

这样先守住“不会静默错”，再追“够快”，最后追“够像桌面侧边栏”。

## 12. 进入实现计划前的锁定项

以下内容已锁定，不在计划阶段重新摇摆：
- 主线是 SQLite FTS5 + `fzf`
- V1 只做 macOS、本地、全量建索引
- `recent/hot sessions` 留到 V1.1
- 安全边界按 argv/path constraint 执行
- 验收必须包含真实 recognition eval
