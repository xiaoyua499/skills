# 任务协议 v1

`tasks/<任务编号>/task.json` 是唯一状态来源。新模块任务使用 `TASK-MTG-0001` 格式，各主模块在工作空间内独立递增；旧模块编号如 `TASK-MET-001` 和无分类编号如 `TASK-0049` 继续有效。已登记分类与无分类任务可以共存，不传 `--module` 时使用通用编号。主模块由完整编号确定，`related_modules` 记录其他涉及模块，也可用于无分类任务。依赖保留完整任务编号。模板为 [task.json](../templates/task.json)。Markdown 使用 UTF-8，按需生成，任务文件互相引用时用相对路径。

| 字段 | 约定 |
| --- | --- |
| `revision` | 每次任务写入递增。脚本在短时互斥内读取并比对 |
| `plan_revision` | 初始为 1。已确认方案重大变化时用 `revise` 增加版本，重存设计与清单 |
| `artifact_revisions` | 最近一次登记的证据版本。 progress、testing、review 后续内容追加保留历史 |
| `execution` | 认领者、每次认领的凭据、分支、最初比较基线、开始时间和实际执行方案版本 |
| `dependencies` | 同一项目已有的任务编号。依赖完成后方可开始 |
| `blocker` | 原因、恢复条件及原状态。恢复需说明阻塞如何解除 |
| `roles` | Planner、Executor、Reviewer、Coordinator 的最近记录。同一 Agent 可换角色 |
| `purpose`, `latest_progress`, `next_step` | 可选字符串或 null，分别是有依据的用途、最新进展、当前下一步；未知时留空 |
| `complexity` | 可选字符串或 null：`low`（简单）、`medium`（中等）、`high`（复杂）；`null` 或缺失表示未评估（兼容旧任务） |
| `model_tier` | 可选字符串或 null：`fast`（轻量）、`standard`（标准）、`strong`（强力推理）；未填时按 `complexity` 自动推导（`low→fast`、`medium→standard`、`high→strong`） |
| `verifications` | 可选数组。每项包含唯一字符串 `id`、`text` 和 `status`，状态为 `passed`、`pending`、`failed`、`conflict` 或 `unknown`；可选字符串 `scope`、`evidence`、`missing_reason` |
| `diagrams` | 可选图解数组，无数据时省略，结构见下文 |

```text
draft → planning → ready_for_execution → in_progress → ready_for_review
                                          ↑                  ├─→ completed
                                          └─ changes_requested ←┘
```

分析、调研、审查或仅测试可在规划阶段登记对应证据后完成。活动任务可以阻塞或取消。阻塞保存原阶段并释放执行占用，`resume` 返回该阶段；返回执行中后须重新认领。中途交接保持原状态，执行者字段为空表示当前无人认领。已取消及已完成任务可用 `list --all` 查询。实际未完成或关键证据缺失时保留待审查或阻塞，并说明限制。

## 命令和证据

以下省略脚本前缀。每次写入后以返回的新版本作为后续 `--revision`。使用当前 Agent 加会话标识作为 `--actor`，执行中的写入传入该次认领返回的 `--claim`。认领凭据只用于本地并发检查，勿写入报告或发送给接手者。

| 操作 | 用法 |
| --- | --- |
| 创建 | `create "标题" --type feature --mode requirement-driven --module mtg --related-module DOC --complexity medium --model-tier standard --actor codex/plan`；模块码自动去除首尾空白并转大写，涉及模块、模式及依赖可以重复指定。不传主模块可创建无分类任务，`--complexity` 与 `--model-tier` 均可选 |
| 登记并创建 | 先向用户确认新分类名称和标识，再执行 `create "标题" --type feature --mode requirement-driven --module mtg --module-name 会议 --module-path meeting --actor codex/plan`；目录参数可重复。已有分类信息不一致时须用 `update-module` |
| 迁移历史编号 | `migrate --module MTG` 只读预览（可重复传入 `--resolution <OLD_ID>=<ACTION>` 逐条消解冲突：`renumber_target`/`renumber_source`/`skip`/`delete_source`/`delete_target`）；核对后 `migrate --module MTG --apply --expect <plan_id> --actor <标识>`（附带相同 `--resolution`）执行。未消解冲突、预览变化或存在执行中的受影响任务时拒绝写入 |
| 查找 | `list --module MTG` 按主模块筛选，`list --involves MTG` 包含涉及该模块的任务，`list --all` 包含终态，`show TASK-MTG-0001` 读取完整任务 |
| 状态 | `advance TASK-0001 planning --revision 1 --actor codex/plan` |
| 文档 | `record TASK-0001 design --revision 2 --actor codex/plan --input -`；从标准输入或指定文件读取。`review` 在 `ready_for_review` 与 `changes_requested` 阶段均可追加，打回期补充的整改项也写入 `review.md` |
| 待执行 | `advance … ready_for_execution … --reason "范围、设计及验收条件已确认"` |
| 认领 | `start … --revision <最新版本> --actor workbuddy/exec` |
| 待审查 | 写入本轮 progress 和 testing 后 `advance … ready_for_review … --claim <凭据>`；progress 需含 `## 交付内容`，写明 `### 需人工执行`（如 SQL、配置、脚本；无则写「无」）与 `### 主要交付物` |
| 审查 | 记录本轮 review，再 `advance … completed … --reason "实际验收依据"` 或 `changes_requested`；打回或补充整改时统一写入 review 最新一轮 `## 整改清单`，每项按 `### 序号. [级别] 整改标题`、`- **整改内容**：…`、`- **证据位置**：…`（可选）输出，`--reason` 填本轮打回摘要 |
| 阻塞 | `advance … blocked … --reason "冲突" --resume-when "恢复条件"` |
| 修订 | `revise … --reason "经确认的方案变化"`，回到规划并更新设计和清单 |
| 结构化字段 | `update-data TASK-0001 --revision 2 --actor codex/plan --input data.json`，仅替换 JSON 中列出的字段；数组整体替换 |
| 存量补全 | `backfill-data TASK-0001 --revision 2 --actor codex/plan --input data.json` 预览；核对后加 `--apply` 写入，已有非空字段不覆盖 |

迁移历史编号只处理指定分类下仍为无前缀编号的任务：显式归类或目录匹配命中该分类的任务迁移，显式未分类、其他分类及已有模块前缀的任务跳过。目标编号为 `TASK-<分类标识>-<原数字尾号>`，保留尾号和补零位数；目标编号或目录已存在（包括不同补零位数的同尾号目录）时整批不写入。迁移保留任务状态、内容、历史与版本，同步其他任务的 dependencies、结构化字段中的任务路径和工作空间内的 Markdown 任务路径，并移除已迁移任务的旧显式归类键。URL、盘符路径、其他工作空间的绝对路径，以及 `..` 逃逸出工作空间的相对链接都视为外部引用，不改写并列入预览；Markdown 只遍历工作空间内的普通文件，符号链接目录不跟随。移除旧归类键前重新读取 `workspace.json`，只删除迁移任务的键，保留同期写入的其他配置。写入前按预览的 `plan_id` 复核，备份和清单保存在 `.ai-workspace/migrations/`，部分失败自动回滚（含最终清单写入），重复执行不会重复迁移。上次中断留下的 `pending` 批次先按任务目录状态定性为已迁移或未生效，两者都不成立的批次拒绝再次执行，需先按备份人工核对。预览与执行都用当前工作空间写锁，执行前须取得用户对范围与预览的明确授权。

输入是仅含上述结构化字段的 JSON 对象，例如 `{"purpose":"核对接口","verifications":[{"id":"api","text":"接口核对","status":"pending","scope":"代码层","missing_reason":"尚未核对"}]}`。摘要允许显式设为 null；`update-data` 中 `diagrams: []` 删除该字段。写入受版本、锁和现有认领凭据约束，终态任务也可补充证据；实际变更递增 revision 和 updated_at，不改 status、history、execution 或原文档。无变更不递增版本。执行中已认领任务须由认领者提供凭据。

历史补全逐任务执行，先读取任务及已索引的需求、进展、测试、审查或交接文档，确认摘要仍适用及验证项的范围与证据位置，再提供 JSON。不得从标题推断用途，也不得根据完成状态、勾选或文档存在推断验证通过。没有可靠内容时保持缺失、null 或空数组；多个环境、轮次及冲突证据分别记录。旧 v1 无这些字段仍合法，不需要迁移才能继续使用。空验证列表表示验证情况未知，有任何非 passed 项表示存在未验证项；只有 completed 且至少一项验证并全部 passed 才是完全验证。

图解与 TaskRadar 类型一致：

```json
{"diagrams":[{"id":"flow-1","type":"flow","title":"流程","source":"design.md","nodes":[{"name":"执行","sub":"范围","status":"done","tag":"完成"}]},{"id":"bench-1","type":"benchmark","title":"对比","source":"testing.md","target":100,"bars":[{"label":"基准","value":80,"status":"base"}]}]}
```

flow 节点状态为 `done` 或 `blocked`；benchmark 条目状态为 `base` 或 `rework`，target 和 value 为数字。图解内容须有来源，不从历史文档自动生成。

Git 状态和审查证据由实际分支、基线、暂存、未暂存和相关未跟踪文件组成。命令要求关键记录存在及轮次匹配，内容真实性由 Agent 根据实物与测试证据核验。状态及文档分别原子替换，若命令异常退出，Markdown 可能已写入但尚未登记。先检查 `task.json` 的索引、版本及实际内容，再登记或修复记录，避免盲目重试追加同一段。
