# Codex 适配

- 技能放入官方用户级 `~/.agents/skills/agent-collaboration`，采用复制式更新；同时检查 `CODEX_HOME/skills` 和系统级目录的同名条目。项目或第三方插件也可能提供同名技能，实际发现结果以当前项目的 Codex 为准。
- 全局规则使用 `${CODEX_HOME:-~/.codex}/AGENTS.md`。已有非空 `AGENTS.override.md` 时合并到实际优先读取的规则文件。仅维护标记区块并保留字节备份。
- 可说「执行 TASK-0001」或用技能选择器显式选择。通过终端调用同一个 Python 工具，目录权限遵守会话沙箱规则。
- 在多层规则中，Codex 从用户层到仓库和子目录读取，项目内更近的规则优先。在当前项目运行时核对实际加载。

官方说明见 [Skills 的发现目录](https://learn.chatgpt.com/docs/build-skills#where-codex-loads-local-skills) 和 [AGENTS.md 规则加载](https://learn.chatgpt.com/docs/agent-configuration/agents-md)。
