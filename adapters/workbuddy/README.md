# WorkBuddy 适配

- 适配本机 macOS WorkBuddy 5.11.3 的本地开发任务。用户级技能使用 `~/.workbuddy/skills/agent-collaboration`。标准 `SKILL.md` 与协议、模板、脚本同目录分发。客户端数据中的现有自定义技能也使用这一路径。
- 用户级规则写到独立的 `~/.workbuddy/rules/agent-collaboration.md`。此版本自带开发任务运行时从实际配置目录读取 `rules/*.md`。不借用 Claw 的 USER.md、MEMORY.md 或 CodeBuddy IDE 的配置规则。
- 新建本地任务时选择同一个项目目录，启用技能并输入「继续 TASK-0001」。工作空间若不在客户端授权目录中，先选择正确目录或由用户批准相应访问。运行 Python 保持默认权限模式即可按实际授权操作。
- `--workbuddy-home` 用于已核实的自定义配置目录或隔离实验。对其他版本或平台，先确认其实际 Skill 和规则发现机制，再安装。
- 如果客户端列表尚未出现技能，可在新任务的技能选择器查看，按客户端机制重新加载；也可用官方的本地技能导入。已经通过管理脚本安装时，先核对发现路径，避免额外导入第二份。

官方文档见 [配置目录分离](https://www.codebuddy.ai/docs/cli/release-notes/v2.48.0)、[自定义技能](https://www.codebuddy.ai/docs/zh/workbuddy/From-Beginner-to-Expert-Guide/Practice-Cases/Create-Skills) 和 [本地开发任务、目录及权限](https://www.codebuddy.ai/docs/zh/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Task-Bar)。
