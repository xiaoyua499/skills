# V1.0 验证报告

验证日期为 2026 年 11 月 24 日。源码位于 `/Users/xiaoyua/code/Projects/skills`。开工时工作区干净并与本地 `origin/main` 一致，复用现有 Fork。最终变更保留在工作区。

| 项目 | 实测情况 |
| --- | --- |
| 系统 | macOS 15.7.5，Apple Silicon，用户目录 `/Users/xiaoyua`，Python 3.9.6，Git 2.50.1 |
| Git 远程 | `origin=https://github.com/xiaoyua499/skills.git`，`upstream=https://github.com/mattpocock/skills.git`。只读抓取官方 `main`，当前共同基线 `abeeaf95660ba9e8b7c753eb38f441ca707a8823` |
| Git 全局配置 | 原有身份、安全目录、代理及 `core.autocrlf=input` 保留。未设置 `core.excludesFile`，将规则附加到生效的 XDG 默认文件 `/Users/xiaoyua/.config/git/ignore` |
| Codex | 使用桌面应用附带 CLI 0.171.0-alpha.13。PATH 中的 npm 入口缺少对应二进制。用户设置在 `~/.codex/config.toml`，该文件未改动 |
| Codex 技能和规则 | `~/.agents/skills/agent-collaboration`，`~/.codex/AGENTS.md`。用附带 CLI 的 App Server 在独立工作目录和临时 `CODEX_HOME` 下，从实际用户级技能目录发现一条已启用记录。原规则 4,171 字节保留，修改前备份位于 `~/.codex/.agent-collaboration-backups/` |
| WorkBuddy | macOS 客户端版本 5.11.3；已有自定义 Skill 和本地发现缓存，应用配置在 `~/.workbuddy`。安装到 `~/.workbuddy/skills/agent-collaboration`，独立规则为 `~/.workbuddy/rules/agent-collaboration.md` |
| WorkBuddy 验证范围 | 已验证实际安装文件、共享资源、受管摘要。用客户端附带的 WorkBuddy 开发运行时和临时配置启动，日志确认加载了用户规则。当前环境未取得客户端技能列表的发现证据，真实 WorkBuddy 对话及端到端交接仍待验证 |
| 其他 Agent | 安装了 Claude Code CLI 2.1.81，已有 `~/.claude/skills`、`~/.claude/settings.json`。存在 `~/.cursor/skills`，未确认 Cursor 客户端及其加载行为。未向两者的专用目录安装或修改配置 |
| 其他既有 Skill | 安装器检测已知用户发现目录中的重名并维护一个独立目录。测试验证原有 Skill 保留，修改过的受管文件会阻止覆盖。安装后的两个包文件摘要一致，协议均为 v1 |

## 实际验证

使用独立临时 Git/非 Git 目录运行 `python3 tests/test_collaboration.py -v`，7 个回归测试通过。用同一任务 CLI 和不同会话标识模拟两个 Agent，业务结果由脚本运行。当前测试不包含模型理解或不同应用登录会话的验证。

| 验证项 | 结果 |
| --- | --- |
| 方案交接、执行、审查 | 模拟 Planner 写设计和验收，Executor 修改并运行临时业务脚本，Reviewer 检查证据后给结论 |
| 两份实际安装包互操作 | 直接运行两个安装目录各自的 `workspace.py`，在同一个临时 Git 项目轮流读写 `TASK-0001`，完成方案、认领、实施、交接、复验和审查。示例业务脚本实测返回 42，任务状态为 completed |
| 中途交接、异常恢复 | 保存下一步，释放认领，其他会话重新认领；通过凭据核对手工释放和清理残留写锁 |
| 审查整改 | 缺审查记录不能完成。首轮失败进入整改，实施并复验后重新审查，保留旧结论并要求本轮证据 |
| 阻塞与方案版本 | 阻塞记录原因和恢复条件，依赖未结束不能执行。方案改版后旧设计及清单无法直接进入待执行 |
| 状态冲突 | 两个独立子进程同时认领，只有一个成功；旧版本及错误凭据的写入被拒绝 |
| 项目知识和隔离 | 两个临时项目获得不同标识，项目入口信息回读成功。未在项目根散落过程记录 |
| Git 实际全局规则 | 用实际用户配置运行 `git check-ignore -v`、`git status --short`、`git add -A`。暂存区只有 `business.py`；单独回归验证已跟踪的工作空间拒绝协作写入 |
| 开发模式 | 脚本覆盖原型对照、仅需求文档、探索式分析、已有入口的增量实施，以及不创建工作空间的独立小缺陷复现与修复。浏览器内的视觉验收未执行 |
| 管理工具 | 各 Agent 的临时安装、重复安装、更新、卸载、冲突保护和配置恢复通过。备份对比确认 Codex 原有规则和 Git 全局忽略原字节保留 |
| 仓库校验 | 原仓库严格 YAML 前置元数据解析通过；插件文件验证、版本校验和 Git 差异格式检查通过 |

当前 Claude Code CLI 不识别仓库规定的 `claude plugin validate . --strict` 选项。实际运行的 `claude plugin validate .claude-plugin/plugin.json` 通过。该 CLI 对仓库原 marketplace.json 的根级 `description` 字段报错，V1.0 保留原 marketplace 文件。

## 剩余验收与扩展

WorkBuddy 新建任务时选择与 Codex 相同的临时项目目录，在技能选择器确认 `agent-collaboration` 已加载，然后发送「执行 TASK-0001」。待审查后切回 Codex，按实际差异和测试证据完成审查。切换到已安装的桌面客户端验证这一往返可补齐真实跨应用验收。

同一代码工作树中的不同任务仍可能碰到同一文件。多个工作树或克隆各自定位工作空间。后续可以按需求补充其他 Agent 安装适配、宿主端技能发现检查和经过验证的跨工作树共享路径。
