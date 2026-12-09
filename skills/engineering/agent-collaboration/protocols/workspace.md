# 项目工作空间协议 v1

从当前项目根目录运行 `workspace.py context`，核对返回的 `root`。用 `--project` 指定时必须传入确切的项目根目录，Git 项目的路径须与工作树根目录一致，非 Git 项目必须显式指定。根目录不符时先核对项目归属，再读取任务和项目知识。禁止使用用户主目录。每个 Git 工作树和克隆各有自己的工作空间。

任务、模块、依赖、交接、需求、业务规则和决策只在归属项目的 `.ai-workspace/` 中查找和保存。换聊天或换 Agent 时，仅在确认项目根目录一致后接续。切换项目时从新项目的正式文档和工作空间建立上下文，禁止带入旧项目的记录或用其填补缺失资料。

```text
<项目根>/.ai-workspace/
  workspace.json           # 版本、项目根、工作空间标识
  project.md               # 技术栈、模块边界、入口和验证方法
  context/                 # 长期业务规则及来源
  domain/                  # 领域词汇和场景
  decisions/               # 已确认的长期决策及取舍
  research/                # 调研结论、实验及证据等级
  architecture/            # 架构分析及已有问题
  tasks/TASK-0001/          # 各任务的 JSON 和按需创建的文档
```

`init` 建立元数据。后续先读 `project.md` 和与任务相关的项目知识。用 `project-record project --input -` 更新总览，用 `project-record domain glossary.md --input -` 等命令增加事实，更新时注明被替代的结论。生成长期记录时保留日期、来源和适用范围，优先读已有正式文档并引用相对路径。避免写入密钥、账号凭据、个人敏感信息或完整聊天记录。

项目按用户定义的业务分类登记模块。用户决定显示名称、模块标识和可选项目相对目录。模块码为 2–6 位字母或数字，首位必须为字母，命令自动去除首尾空白并转大写，例如 `mtg` 变为 `MTG`。同一模块可关联多个目录，例如 `register-module mtg 会议 --path meeting --path meeting_ui`。用 `modules` 查看登记，用 `update-module` 更新显示名称及完整目录列表，模块码和原任务编号不变。

新建分类前 Agent 必须先向用户确认分类名称和标识，再用 `create "标题" --type feature --mode requirement-driven --actor codex/plan --module mtg --module-name 会议 --module-path meeting` 一步登记并创建任务。新任务编号如 `TASK-MTG-0001`，各主模块独立递增；历史 `TASK-MET-001` 与无分类编号继续有效。已登记模块也允许不传 `--module` 创建无分类任务，并可用 `--related-module` 记录已登记的涉及模块。归属不明确时先向用户确认。

查询指定模块用 `list --module`，包含涉及模块用 `list --involves`。已有模块传入不一致的 `--module-name` 或 `--module-path` 时命令拒绝覆盖，改名或改目录须使用 `update-module`。编号分配与登记复用工作空间写锁，锁占用时重试并重新读取。两份 JSON 分别原子写入，异常退出后应核对分类和任务是否都已写入，再决定如何继续。

已归类但仍使用历史无前缀编号的任务，可用 `migrate --module <分类标识>` 生成只读预览；若存在编号或目录冲突，预览返回双方任务摘要，可重复传入 `--resolution <OLD_ID>=<ACTION>`（支持 `renumber_target` 顺延现有目标、`renumber_source` 顺延历史任务、`skip` 跳过、`delete_source` 删除历史任务、`delete_target` 删除现有目标，删除项自动备份至 `.ai-workspace/migrations/<批次>/`）；核对旧编号、目标编号、受影响引用和冲突后，再加 `--apply --expect <plan_id> --actor <标识>` 执行。迁移保留数字尾号，任务目录和 `task.json.id` 同步改为 `TASK-<分类标识>-<原尾号>`，该分类之后按最高尾号续号。迁移只更新选定工作空间 `.ai-workspace` 内的依赖、结构化任务路径和 Markdown 任务路径；URL、盘符路径、其他工作空间的绝对路径及 `..` 逃逸出工作空间的相对路径不改写，在预览中列为外部引用供人工核对。文档扫描不跟随符号链接目录。上次执行中断留下的 `pending` 批次按任务目录状态自动定性，无法判定的批次拒绝再次迁移。

只读看板先选定项目，再用 `context` 核对工作空间标识及模块登记，用 `list --all` 获取该项目的任务摘要、模块和依赖。切换项目时重新加载所选工作空间的记录。任务由工作空间标识和完整任务编号共同识别，依赖在所属工作空间内解析。旧任务归入未归属，跨模块任务按主模块计数并可按涉及模块筛选。详情使用 `show` 时仅展示所需字段，不展示认领凭据。各客户端应先升级再创建模块编号，旧版无法识别新编号。

Git 项目需要全局忽略 `/.ai-workspace/`。写入命令检查跟踪、现有非忽略文件和目标路径。发现已跟踪、优先级更高的规则导致可见、协议不识别或目录归属不一致时停止写入。未经授权不得清理索引或历史。提交前检查 `git diff --cached --name-only -- .ai-workspace`，禁止强制加入。正式代码、测试、项目配置和正式交付文档遵循项目既有目录规范。
