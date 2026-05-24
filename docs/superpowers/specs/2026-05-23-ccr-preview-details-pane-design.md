# CCR 选择态右侧详情面板设计

## 背景

当前 `ccr search` 进入 `fzf` 选择界面后，终端右侧区域虽然接入了 preview 能力，但呈现形式更像原始字段拼接，无法稳定承担“当前选中结果详情”的职责。用户在左侧移动选择时，左侧列表信息又因为宽度受限看不全，导致选择成本高。

本次目标很明确：**保持现有双栏交互骨架不变，在选择结果时，让右侧区域稳定显示当前数据的结构化详情。**

## 目标

- 左侧继续承担“扫结果、切换选择”职责
- 右侧承担“查看当前选中项详情”职责
- 右侧详情随当前高亮项实时刷新
- 默认显示结构化详情，不默认显示完整原始 transcript
- 保留现有快捷键行为：`Enter`、`ctrl-y`、`ctrl-o`、`ctrl-r`、`ctrl-t`

## 非目标

- 不改搜索排序逻辑
- 不改左侧候选列表字段顺序
- 不做自适应布局
- 不新增快捷键
- 不修改 resume / copy / open 行为

## 方案选择

### 备选方案

1. **推荐：保留现分屏，重做右侧详情模板**
   - 改动集中在 preview 渲染路径
   - 对现有搜索与操作行为零侵入
   - 最贴合本次诉求

2. 保留右侧详情，同时精简左侧列
   - 左侧更聚焦
   - 但会改变现有结果浏览习惯

3. 做终端宽度自适应布局
   - 体验更完整
   - 复杂度和验证成本高，本次不值

### 最终决策

采用方案 1：**保留现有双栏骨架，只把右侧改成稳定的结构化详情面板。**

## 系统架构图

```mermaid
flowchart LR
    A[fzf 当前高亮项] --> B[ccr.cli _preview session_id]
    B --> C[get_hit_by_session_id]
    C --> D[build_preview_text]
    D --> E[右侧详情面板]

    A --> F[Enter / ctrl-y / ctrl-o]
    F --> G[现有动作逻辑]
```

## 模块关系图

```mermaid
classDiagram
    class UI {
        +format_candidates(hits)
        +build_fzf_command(query)
    }

    class CLI {
        +main(argv)
        +_selected_session_id(selection)
    }

    class Search {
        +search_sessions(paths, query, ...)
        +get_hit_by_session_id(paths, session_id)
        +build_preview_text(...)
    }

    class SearchHit {
        +session_id
        +title
        +project_slug
        +git_branch
        +last_active_at
        +why_matched
        +snippet
        +source_file
    }

    UI --> CLI : 生成 fzf 参数
    CLI --> Search : 请求 preview 数据
    Search --> SearchHit : 读取命中项
```

## 目录影响

```text
src/
  ccr/
    cli.py        # 保持 preview 调用路径
    ui.py         # 明确右侧 preview window 行为
    search.py     # 重写结构化详情文本渲染

tests/
  test_actions_ui.py  # 增加 preview window 与详情文本断言
```

## 详细设计

### 1. 保持现有交互主路径

`src/ccr/ui.py` 已经使用 `fzf --preview`，当前主链路成立，不需要更换交互模型。

保留现有调用方式：

- 左侧候选项仍由 `format_candidates()` 生成
- `build_fzf_command()` 继续生成 `fzf` 参数
- `_preview {5}` 继续以 `session_id` 为关键标识触发详情查询
- `src/ccr/cli.py` 中 `_preview` 子命令继续调用 `get_hit_by_session_id()` 和 `build_preview_text()`

这保证本次修改只落在 preview 展示层，不影响主操作链路。

### 2. 明确右侧面板布局行为

在 `src/ccr/ui.py` 中显式设置：

```text
--preview-window=right:50%:wrap
```

这样做有两个目的：

1. 固定右侧详情区位置和占比，避免不同环境下 preview 表现漂移
2. 开启自动换行，避免长文本直接溢出，提升可读性

本次不做根据终端宽度动态切分比例。选择阶段先保证“稳定有详情、能看清内容”。

### 3. 右侧详情面板改为结构化渲染

`src/ccr/search.py` 中的 `build_preview_text()` 从“字段顺序拼接”升级为“结构化详情面板渲染器”。

默认详情字段顺序：

1. 标题
2. 匹配原因（Why matched）
3. 首条用户消息（First user prompt）
4. 命中片段（Snippet）
5. 项目 / 分支 / 最后活跃时间
6. Source file
7. Session ID

建议渲染风格：

- 使用清晰分段标题
- 相邻模块间插空行
- 缺失值统一回退为 `-`
- 不显示冗余说明文案

示意：

```text
Title
redis timeout in prod

Why matched
matched query "redis timeout"

First user prompt
redis timeout in prod

Snippet
redis timeout in prod

Meta
project: demo
branch: master
last_active_at: 2026-05-10T10:10:05Z

Source
/tmp/demo/session.jsonl

Session
7fc111bc-3f09-47f5-800c-92a0f4f458fa
```

### 4. 保留原文模式切换

`ctrl-t` 当前通过写入状态文件切换 `--raw`，再触发 `refresh-preview`。这条路径已经成立，保留不动。

行为定义：

- 默认：结构化详情
- 切换后：显示完整 raw transcript
- 再次切换：回到结构化详情

因此这版既满足“选择时右侧显示当前数据详情”，也不牺牲深挖原文能力。

## 关键流程图

```mermaid
sequenceDiagram
    participant U as 用户
    participant F as fzf
    participant C as ccr.cli _preview
    participant S as search.py

    U->>F: 上下移动选择
    F->>C: 调用 _preview 当前 session_id
    C->>S: get_hit_by_session_id()
    C->>S: build_preview_text(raw=False)
    S-->>C: 结构化详情文本
    C-->>F: 输出详情
    F-->>U: 右侧实时刷新

    U->>F: 按 ctrl-t
    F->>C: 调用 _preview 当前 session_id --raw
    C->>S: build_preview_text(raw=True)
    S-->>C: raw transcript
    C-->>F: 输出原文
```

## 测试设计

修改 `tests/test_actions_ui.py`，覆盖以下点：

1. `build_fzf_command()` 包含 `_preview {5}`
2. `build_fzf_command()` 包含 `--preview-window=right:50%:wrap`
3. `build_preview_text()` 输出结构化详情块，字段顺序稳定
4. `build_preview_text(raw=True)` 仍然包含 raw transcript 内容
5. 现有 `ctrl-y` / `ctrl-o` / `Enter` 行为测试继续通过

## 验收标准

- 执行 `ccr search <query>` 后，左侧移动高亮项，右侧会实时显示当前选中项结构化详情
- 右侧详情至少包含标题、匹配原因、首条用户消息、命中片段、来源、session id
- `ctrl-t` 仍可切换到 raw transcript
- `ctrl-r` 仍可手动刷新 preview
- 现有选择确认与快捷动作不回归

## 风险与控制

### 风险 1：详情文本过长

控制：使用 `wrap`，并保持字段顺序固定，避免信息块混乱。

### 风险 2：字段缺失导致空白区域多

控制：统一缺省值回退为 `-`，不要留空段标题后跟空白内容。

### 风险 3：测试只覆盖文本，不覆盖真实交互

控制：本次先以命令构造和 preview 文本断言做回归保护；实现后再补实际运行验证。

## 实现边界

本次只做“选择态右侧详情面板”增强，不扩展到多面板、自适应布局、字段可配置等能力。后续如果还有宽度问题，再单独做第二轮布局优化。