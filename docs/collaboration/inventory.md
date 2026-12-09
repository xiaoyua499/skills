# 上游清单及定制范围

基线为官方 `main` 的 `abeeaf95660ba9e8b7c753eb38f441ca707a8823`，与开始时本地提交一致。仓库保留原始 MIT 许可证、版权和分桶。基线有 39 个 Skill，20 个工程、7 个生产力、8 个实验、4 个杂项。`deprecated/` 当时只有说明。新增一个协作 Skill，调整一个上游路由条目，其余 38 个原入口保持原文。

## 版本结构

- `skills/engineering/agent-collaboration/` 包含新的唯一协作入口，以及同目录的 `protocols/`、`templates/`、`scripts/workspace.py` 和 Codex 选择器元数据。独立安装包额外携带 14 个上游方法快照及附件，快照文件名为 METHOD.md。
- `adapters/` 包含两种宿主配置说明、一份全局规则源码和方法白名单。`scripts/collaboration.py` 管理安装、更新、卸载、检查、忽略和上游同步。
- `tests/` 存放持久的协议与安装回归用例。`docs/collaboration/` 存放中文手册、这份清单及验证证据。原插件清单和安装入口延续上游结构。
- 上游 `scripts/list-skills.sh` 盘点源码，`scripts/link-skills.sh` 供维护者链接到 Claude Code 和兼容的用户目录。V1.0 安装使用校验式复制。它可保护同名文件，避免同时向 Codex、Claude Code 或其他共享技能目录装入完整上游集。

## 已推广入口

下表「显式」为上游在前置元数据中设置为仅用户调用，通常使用宿主的技能选择方式；「自动」也允许显式调用。V1.0 只独立注册新入口。标注「复用」的上游入口在独立安装包中随附，具体流程由协作协议控制。

| Skill | 触发与推荐使用 | 辅助资源、依赖与产物 | V1.0 |
| --- | --- | --- | --- |
| agent-collaboration | 自动与显式。生成方案、执行、审查、整改、查询、继续、交接 TASK | 本地脚本、协议、模板及 14 个工程方法，产出同一项目的状态与证据 | 新增 |
| ask-matt | 显式。选择原工作流或工程方法 | 各 Skill、PHASE-BOUNDARIES.md、宿主会话或压缩能力 | 增加协作入口 |
| diagnosing-bugs | 自动。难复现的缺陷、性能回归 | 反馈循环、临时复现、必要正式回归测试，附 HITL 脚本模板，读取术语与 ADR | 复用 |
| grill-with-docs | 显式。需要边讨论边沉淀项目领域知识 | 调用 grilling、domain-modeling；记录术语、ADR | 复用 |
| triage | 显式。管理外部请求及标签 | 依赖跟踪器、标签、项目范围；AGENT-BRIEF.md、OUT-OF-SCOPE.md；分类、请求补充及记录 | 原入口 |
| improve-codebase-architecture | 显式。分析结构、提出重构选项 | codebase-design、grilling、domain-modeling、HTML-REPORT.md；分析报告和候选决策 | 复用 |
| setup-matt-pocock-skills | 显式。首次配置上游工程流程 | issue-tracker-github/gitlab/local、triage-labels、domain 模板；写 AGENTS/CLAUDE 类规则与 docs/agents，可能建远程标签 | 原入口 |
| tdd | 自动。按测试接口逐步实施 | tests.md、mocking.md；从红到绿逐个验证外部行为 | 复用 |
| to-spec | 显式。将已有资料提炼规格 | 代码、领域文档、示例及跟踪器；用户故事、实现与测试决定、范围 | 复用 |
| to-tickets | 显式。把规格纵切成可验证工单 | 规格、跟踪器及依赖。上游本地格式分散在 .scratch 的多个 Markdown，远端可用原生依赖 | 复用 |
| wayfinder | 显式。梳理超出单会话的模糊计划 | 跟踪器、决策地图、分支票据；按需使用研究、原型、访谈。上游本地认领以 Markdown Status 行表示 | 原入口 |
| implement | 显式。按规格或工单实施 | 跟踪器、tdd、code-review；上游实施后默认提交 | 复用 |
| implement-spec | 显式。按依赖图执行整份规格 | 多子 Agent、Worktree、集成分支、可能的 PR；tdd、code-review | 原入口 |
| prototype | 自动。探索新 UI 或状态逻辑 | UI.md、LOGIC.md；多个变体或可操作 HTML；上游可能使用临时分支和工单 | 复用 |
| research | 自动。技术调研或查证 | 一手来源、后台 Agent，Markdown 调研结论 | 复用 |
| domain-modeling | 自动。梳理术语、领域规则和 ADR | 术语及 ADR 格式模板、GLOSSARY-MAP、多模块词汇表 | 复用 |
| codebase-design | 自动。设计模块、接口和测试接缝 | DEEPENING、DESIGN-IT-TWICE；接口比较可用子 Agent | 复用 |
| code-review | 自动。审查分支、未完成工作或 PR | tracker 规格、项目规则、Git 比较基准；两条审查轴、上游并行子 Agent | 复用 |
| pr | 自动。撰写 PR 正文 | 领域术语、说明、证据和合并风险，CREDITS 记录归属 | 原入口 |
| retro | 显式。编码会话后的工程复盘 | 会话和代码变更、writing-for-agents；按授权记录流程改进 | 原入口 |
| wizard | 自动。为人为步骤生成交互脚本 | template.sh、浏览器打开和终端命令；可写环境变量与 GitHub secrets，使用前核对授权 | 原入口 |
| grill-me | 显式。无项目文件的方案访谈 | grilling；对话内收敛决策 | 原入口 |
| grilling | 自动。按依赖和重要性访谈 | 现有资料及代码；逐项确认关键假设 | 复用 |
| handoff | 显式。整理当前会话供后续接手 | 已有文档、脱敏、后续 Skill 建议；上游写 OS 临时目录 | 复用 |
| teach | 显式。分阶段学习与练习 | 学习记录、词汇、资源与任务模板；生成学习材料 | 原入口 |
| to-questionnaire | 显式。把素材转成知识检查 | 对话或文档，产出题目及答案组织 | 原入口 |
| wait-what | 显式。用更易懂的语言重新解释 | 领域术语及必要上下文，输出对话说明 | 原入口 |
| writing-for-agents | 自动。写供 Agent 阅读的规则、文档和技能 | SKILL-MECHANICS.md；简化结构、边界与文件引用 | 原入口 |

## 实验和杂项

这些入口保留在源码，协作安装包和推广插件清单均不分发它们。

| Skill | 常用触发、输入、依赖或输出 |
| --- | --- |
| chief-of-staff | 长期目标与多 Agent 委派，使用后台 Agent 和引用式进度页 |
| claude-handoff | Claude 工作流中的即时后台交接，使用交接摘要和 Skill 指针 |
| loop-me | 对当前工作区的工作流程访谈，输出逐项澄清的规范 |
| setup-ts-deep-modules | 用 dependency-cruiser 检查 TypeScript 模块深度，附配置样例并引用 codebase-design |
| software-factory | 规划工程流水线的任务、运行器、跟踪器及观测，含 5 份系统参考 |
| writing-beats | 将原始素材组织为依次展开的叙述节点 |
| writing-fragments | 采集和探索片段式创作素材，使用低结构文本 |
| writing-shape | 根据写作结构和段落作用扩写草稿 |
| git-guardrails-claude-code | 给 Claude Code 安装阻止部分危险 Git 命令的 hook，附 Bash 脚本 |
| migrate-to-shoehorn | 将 TypeScript 测试中的类型断言迁移到 shoehorn |
| scaffold-exercises | 根据课程现有方式创建练习、解答及讲解目录 |
| setup-pre-commit | 设置 Husky、lint-staged、Prettier、类型检查和测试的提交前流程 |

## V1.0 取舍

- 将规格、票据、领域记录、调研和交接统一指向项目工作空间。沿用上游本地票据和上下文指针的思路，由 JSON 管理唯一任务状态及依赖。GitHub、GitLab、自定义 Linear 等原适配继续作为显式上游能力；V1.0 正常流程无需远程任务平台。
- 将实施、审查、交接能力接入同一生命周期。审查两条轴可由单个 Reviewer 完成，跨 Agent 由人切换。保留自动 Worktree 和并行实现的上游入口供单独选择。
- 已有原型的分析、实施和验收由工作流程协议提供。上游 prototype 继续用于探索新设计问题。简单任务可跳过工作空间。
- 两端原样读取同一份协议。工具差异通过宿主加载入口和权限处理，子 Agent、浏览器和宿主专用命令都属于可选能力。
