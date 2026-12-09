# 跨 Agent 工程协作 V1.0 使用手册

## 日常协作

让 Codex、WorkBuddy 或其他兼容 Agent 打开同一个业务项目目录。确定性来自项目里的 `.ai-workspace/` 和任务编号，开发到任意阶段都可以更换 Agent。

| 场景 | 可直接发送的指令 |
| --- | --- |
| 生成方案 | 「分析当前项目和需求，给出可交接的开发方案，暂时不要修改业务代码。」 |
| 有原型 | 「按这份原型提取字段、交互和验收点，生成方案，暂时不要改代码。」 |
| 执行 | 「执行 TASK-0001，按已确认方案实施并测试，完成后进入待审查。」 |
| 审查 | 「审查 TASK-0001，对照实际代码和测试记录，写入审查结论。」 |
| 整改 | 「执行 TASK-0001 的本轮审查整改，完成后提交本地待审查状态。」 |
| 中途交接 | 「交接 TASK-0001，我要换 Agent，把剩余工作和未验证项写入交接记录。」 |
| 继续 | 在同一项目目录的新会话说「继续 TASK-0001」。 |
| 列出未完成任务 | 「查看当前项目的未完成任务，列出编号、标题、状态和阻塞。」 |
| 很小的修复 | 「修复这个小问题并做定向验证。」可直接完成，无需创建任务编号。 |

首次可说「初始化当前项目的协作工作空间」。有多个任务候选时提供具体编号。工作树或克隆各有工作空间，切换 Agent 时核对项目绝对路径。

## 安装与维护

使用 Python 3.9+。Git 项目还需 Git 2.31+。下列命令在 Skills 源码仓库中执行。

```sh
python3 scripts/collaboration.py git-ignore
python3 scripts/collaboration.py install --agent all
python3 scripts/collaboration.py doctor
python3 scripts/collaboration.py update --agent all
python3 scripts/collaboration.py uninstall --agent workbuddy
```

`--agent` 也可取 `codex` 或 `workbuddy`。安装整包只注册一个协作 Skill，其余工程方法随包作为参考。两端共享同一源码，更新时一起同步更容易核对版本。已有项目级同名技能或其他来源提供同名技能时，先确认启用哪个入口。安装路径、规则和工具适配见 [Codex](../../adapters/codex/README.md) 和 [WorkBuddy](../../adapters/workbuddy/README.md)。Claude Code、Cursor 等可继续通过上游原有方式加载本 Fork 的技能，V1.0 的受管安装器只实现前两者。

管理器会核对安装清单和文件摘要。已有同名目标、编辑过的受管文件及规则冲突会停止对应 Agent 的操作。Codex 原规则备份在规则文件所在目录的 `.agent-collaboration-backups/`。卸载仅移除该 Agent 的受管包和受管规则，保留其他内容及已有业务工作空间。要恢复配置，优先执行卸载移除管理区块；如需从备份恢复，先对比当前规则并保留后续用户修改。配置校验冲突时按相同原则人工核对。

Codex 与 Qoder 使用本协议前，分别检查实际加载的 `agent-collaboration` 路径、来源及 `workspace.py --help`，确认包含 `register-module`、`update-data`、`backfill-data`，迁移历史编号还需 `migrate`。Codex 受管安装可用上面的 update 命令；Qoder 不在此安装器的受管范围内，应通过其当前安装来源更新完整 Skill 包，并先核对同名副本和本地修改。不要只复制脚本，模板和协议必须与脚本一起更新。旧版写入器不能理解模块化编号或维护新增字段，启用新能力前两端都应更新。此操作不会自动迁移已有工作空间。

Git 全局忽略独立管理。已有 `core.excludesFile` 时沿用，未设置时使用 Git 的 XDG 默认文件。停用前确认所有 Agent 已不需要隔离，之后可运行 `python3 scripts/collaboration.py restore-ignore` 移除受管区块。忽略规则只影响未跟踪文件。高优先级规则或强制暂存可能改变结果。提交前检查暂存区，发现工作空间已跟踪时交由用户处理。

## 命令级恢复和证据

| 主题 | 协议 |
| --- | --- |
| 项目和长期知识 | [工作空间](../../skills/engineering/agent-collaboration/protocols/workspace.md) |
| 任务结构、状态及命令 | [任务](../../skills/engineering/agent-collaboration/protocols/task.md) |
| 模式、阶段、执行和审查 | [工作流程](../../skills/engineering/agent-collaboration/protocols/workflow.md) |
| 会话切换、异常认领和残留锁 | [交接](../../skills/engineering/agent-collaboration/protocols/handoff.md) |

使用安装目录中的 `scripts/workspace.py` 管理任务，例如从当前业务项目目录运行：

```sh
python3 ~/.agents/skills/agent-collaboration/scripts/workspace.py list
python3 ~/.agents/skills/agent-collaboration/scripts/workspace.py show TASK-0001
```

每次切换项目先用 `context` 核对项目根目录，然后查询该项目的任务和 `.ai-workspace/` 中的资料。显式指定时在子命令前传入 `--project /实际项目根目录`，非 Git 项目必须传入。如果某个 Agent 只能读文件，仍可阅读方案和已验证证据，任务认领、写入和状态推进由可运行同一脚本的接手者负责。

多个业务模块共用工作空间时，可先使用 `register-module mtg 会议 --path meeting --path meeting_ui` 登记，再创建任务时传入 `--module mtg`。也可在用户确认分类名称和标识后，通过 `create` 的 `--module mtg --module-name 会议 --module-path meeting` 一步登记并创建。其他涉及模块可重复指定 `--related-module`，依赖使用完整编号。新模块编号示例为 `TASK-MTG-0001`，旧模块编号和无分类编号保持有效，已登记模块的工作空间仍可创建无分类任务。`list --module MTG` 查询主归属，`list --involves MTG` 同时查询涉及会议的任务。启用新规则前同步更新各 Agent 安装包和看板读取端。

## 上游同步

```sh
python3 scripts/collaboration.py sync-upstream
python3 scripts/collaboration.py sync-upstream --fetch
python3 tests/test_collaboration.py -v
```

默认检查已抓取的 `upstream/main`，由 `--fetch` 显式抓取最新引用并列出双方改到的文件。检查交集文件、核对上游工程方法变化，再在用户授权范围内处理合并。检查完成后通过 `update --agent all` 分发当前源码。安装包清单记录源码提交及实际打包文件的摘要，未提交的定制也能核对。

## 源码及验证

- [上游清单及定制范围](inventory.md)
- [当前环境和验证报告](verification.md)
