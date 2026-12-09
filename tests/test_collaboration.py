"""V1.0 回归测试。所有 Git 工作区和安装路径都在临时目录内。"""
import json
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "skills/engineering/agent-collaboration/scripts/workspace.py"
MANAGER = ROOT / "scripts/collaboration.py"


class CollaborationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="agent-collaboration-test-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.project = self.root / "project"
        self.project.mkdir()
        self.global_ignore = self.root / "global-ignore"
        global_config = self.root / "gitconfig"
        global_config.write_text(f"[core]\n    excludesFile = {self.global_ignore}\n")
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=str(global_config), GIT_CONFIG_NOSYSTEM="1")
        self.global_ignore.write_bytes(b"# existing global rule\n*.user\n")
        self.manage("git-ignore")
        self.git("init", "--quiet")
        self.ws("init")
        self.task_id = "TASK-0001"

    def call(self, command, cwd=None, stdin=None):
        return subprocess.run([str(arg) for arg in command], cwd=cwd or self.project,
                              env=self.env, input=stdin, text=True, capture_output=True, timeout=15)

    def git(self, *args):
        outcome = self.call(["git", *args])
        self.assertEqual(outcome.returncode, 0, outcome.stderr)
        return outcome.stdout.strip()

    def manage(self, *args, success=True):
        command = [sys.executable, MANAGER, "--codex-home", self.root / "codex",
                   "--codex-skills", self.root / "codex-global", "--workbuddy-home",
                   self.root / "workbuddy", *args]
        outcome = self.call(command)
        self.assertEqual(outcome.returncode == 0, success, outcome.stderr + outcome.stdout[:150])
        return json.loads(outcome.stdout)

    def ws(self, *args, cwd=None, stdin=None, error=None):
        outcome = self.call([sys.executable, SCRIPT, *args], cwd=cwd, stdin=stdin)
        if error:
            self.assertNotEqual(outcome.returncode, 0, outcome.stdout)
            self.assertIn(error, outcome.stderr)
            return
        self.assertEqual(outcome.returncode, 0, outcome.stderr)
        return json.loads(outcome.stdout)

    def change(self, task, command, *args, actor="codex/session", claim=None, **options):
        flags = ["--actor", actor, "--revision", str(task["revision"])]
        if claim:
            flags += ["--claim", claim]
        return self.ws(command, task["id"], *args, *flags, **options)

    def record(self, task, kind, content, actor="codex/session"):
        return self.change(task, "record", kind, "--input", "-", stdin=content, actor=actor,
                           claim=task["execution"]["claim"])

    def ready(self, mode="requirement-driven", kind="feature", depends=()):
        task = self.ws("create", "测试任务", "--mode", mode, "--type", kind, "--actor", "codex/session", *depends)
        task = self.change(task, "advance", "planning")
        task = self.record(task, "design", "# 设计\n使用现有脚本")
        task = self.record(task, "checklist", "# 验收\n返回值为 2")
        return self.change(task, "advance", "ready_for_execution", "--reason", "范围已确认")

    def implementation(self, task, activity, actor="workbuddy/session"):
        task = self.record(task, "progress", activity, actor=actor)
        task = self.record(task, "testing", "执行 " + activity, actor=actor)
        return self.change(task, "advance", "ready_for_review", actor=actor, claim=task["execution"]["claim"])

    def task_json(self, task_id):
        return self.project / ".ai-workspace/tasks" / task_id / "task.json"

    def edit_task(self, task_id, **changes):
        path = self.task_json(task_id)
        task = json.loads(path.read_text())
        task.update(changes)
        path.write_text(json.dumps(task, ensure_ascii=False))
        return task

    def set_initial_changes(self, task_id, changes):
        path = self.task_json(task_id)
        task = json.loads(path.read_text())
        task["execution"]["initial_changes"] = changes
        path.write_text(json.dumps(task, ensure_ascii=False))

    def rename_task(self, old_id, new_id):
        root = self.project / ".ai-workspace/tasks"
        self.edit_task(old_id, id=new_id)
        (root / old_id).rename(root / new_id)

    def edit_config(self, **fields):
        path = self.project / ".ai-workspace/workspace.json"
        config = json.loads(path.read_text())
        config.update(fields)
        path.write_text(json.dumps(config, ensure_ascii=False))

    def workspace_snapshot(self, base=None):
        base = base or self.project / ".ai-workspace"
        return {path.relative_to(base).as_posix(): path.read_bytes()
                for path in sorted(base.rglob("*"))
                if path.is_file() and path.relative_to(base).parts[:1] != ("migrations",)}

    def test_review_supplement_during_rework(self):
        task = self.ready()
        task = self.change(task, "start", actor="workbuddy/session")
        task = self.implementation(task, "运行 feature.py", actor="workbuddy/session")
        task = self.record(task, "review", "首轮打回：缺少边界用例")
        task = self.change(task, "advance", "changes_requested", "--reason", "补齐边界用例")
        task = self.record(task, "review", "打回期补充：导出行数上限同样要覆盖")
        review = (self.project / ".ai-workspace/tasks/TASK-0001/review.md").read_text(encoding="utf-8")
        self.assertIn("首轮打回", review)
        self.assertIn("打回期补充", review)
        self.change(task, "record", "design", "--input", "-", stdin="越界改方案",
                    error="方案只能在规划阶段修订")

    def test_planning_execution_review_and_correction(self):
        task = self.ready("prototype-driven")
        runner = "workbuddy/session"
        self.assertEqual({p.name for p in self.project.iterdir()}, {".git", ".ai-workspace"})
        task = self.change(task, "start", actor=runner)
        code = self.project / "feature.py"
        code.write_text("print(1)\n")
        self.assertEqual(self.call([sys.executable, code]).stdout.strip(), "1")
        task = self.implementation(task, "运行 feature.py 得 1", actor=runner)
        self.change(task, "advance", "completed", "--reason", "缺证据", error="缺少记录 review")
        task = self.record(task, "review", "首轮未通过：预期 2，实际 1")
        task = self.change(task, "advance", "changes_requested", "--reason", "原型验收不通过")
        self.change(task, "start", actor=runner, error="已有变更")
        task = self.change(task, "start", "--accept-dirty", actor=runner)
        code.write_text("print(2)\n")
        self.assertEqual(self.call([sys.executable, code]).stdout.strip(), "2")
        task = self.implementation(task, "运行 feature.py 得 2", actor=runner)
        self.change(task, "advance", "completed", "--reason", "旧审查", error="本轮审查证据")
        task = self.record(task, "review", "复审实际运行通过：2")
        task = self.change(task, "advance", "completed", "--reason", "对照代码及运行结果")
        self.assertEqual(task["status"], "completed")
        review = self.project / ".ai-workspace/tasks/TASK-0001/review.md"
        self.assertIn("首轮未通过", review.read_text())
        self.assertEqual(self.ws("list"), [])

    def test_handoff_conflict_and_recovery(self):
        task = self.ready("iterative")
        def claim(actor):
            return subprocess.Popen([sys.executable, str(SCRIPT), "start", task["id"], "--actor", actor,
                                     "--revision", str(task["revision"])], cwd=self.project, env=self.env,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        contenders = [claim("codex/one"), claim("workbuddy/two")]
        outcomes = [process.communicate(timeout=10) for process in contenders]
        self.assertEqual(sum(process.returncode == 0 for process in contenders), 1, outcomes)
        task = self.ws("show", task["id"])
        owner = task["execution"]["owner"]
        token = task["execution"]["claim"]
        self.change(task, "start", actor="third", error="认领")
        self.change(task, "record", "progress", "--input", "-", actor=owner, stdin="拒绝",
                    error="认领凭据")
        task = self.record(task, "progress", "部分工作已完成", actor=owner)
        task = self.change(task, "handoff", "--input", "-", claim=token, actor=owner,
                           stdin="# 尚未验证\n下一步完成接口")
        self.assertIsNone(task["execution"]["owner"])
        self.assertEqual(task["status"], "in_progress")
        task = self.change(task, "start", actor="next")
        recovered = self.change(task, "recover", "--reason", "确认原进程退出",
                                claim=task["execution"]["claim"], actor="recovery")
        self.assertIsNone(recovered["execution"]["owner"])
        self.change(task, "start", error="版本已变化")
        lock = self.project / ".ai-workspace/.mutation.lock"
        lock.write_text("abandoned")
        self.change(recovered, "start", error="写入锁已占用")
        self.ws("unlock", "abandoned")
        self.assertEqual(self.change(recovered, "start")["status"], "in_progress")

    def test_block_resume_revision_and_dependencies(self):
        task = self.ready()
        prerequisite = task["id"]
        dependent = self.ready("architecture", "refactor", ("--depends", prerequisite))
        self.change(dependent, "start", error="依赖尚未完成")
        task = self.change(task, "start")
        task = self.change(task, "advance", "blocked", "--reason", "接口冲突", "--resume-when", "替代方案获确认",
                           claim=task["execution"]["claim"])
        self.assertIsNone(task["execution"]["owner"])
        self.assertEqual(self.ws("list")[0]["blocker"]["resume_when"], "替代方案获确认")
        task = self.change(task, "advance", "resume", "--reason", "冲突已核实")
        task = self.change(task, "revise", "--reason", "已确认新版设计")
        self.assertEqual(task["plan_revision"], 2)
        self.change(task, "advance", "ready_for_execution", "--reason", "未更新", error="重新保存")
        task = self.record(task, "design", "第二版设计")
        task = self.record(task, "checklist", "第二版验收")
        task = self.change(task, "advance", "ready_for_execution", "--reason", "第二版已确认")
        self.assertEqual(self.change(task, "start")["execution"]["plan_revision"], 2)

    def test_workspace_and_git_isolation(self):
        self.ws("project-record", "project", "--input", "-", stdin="项目入口")
        self.assertEqual((self.project / ".ai-workspace/project.md").read_text().strip(), "项目入口")
        elsewhere = self.root / "second"
        elsewhere.mkdir()
        self.ws("context", cwd=elsewhere, error="非 Git")
        second = self.ws("--project", elsewhere, "init", cwd=elsewhere)
        self.assertNotEqual(second["workspace_id"], self.ws("init")["workspace_id"])
        self.assertEqual(self.ws("--project", elsewhere, "list", cwd=elsewhere), [])
        self.assertFalse((elsewhere / ".ai-workspace/project.md").exists())

        first_task = self.ready()
        self.ws("--project", elsewhere, "show", first_task["id"], error="任务不存在")
        second_task = self.ws("--project", elsewhere, "create", "另一项目的任务",
                              "--mode", "requirement-driven", "--type", "feature", "--actor", "codex/session")
        self.assertEqual(first_task["id"], second_task["id"])
        self.assertEqual(self.ws("show", first_task["id"]), first_task)
        self.assertEqual(self.ws("--project", elsewhere, "show", second_task["id"]), second_task)

        self.ws("project-record", "context", "rules.md", "--input", "-", stdin="本项目规则")
        self.ws("--project", elsewhere, "project-record", "context", "rules.md", "--input", "-",
                stdin="另一项目规则")
        self.assertEqual((self.project / ".ai-workspace/context/rules.md").read_text(), "本项目规则\n")
        self.assertEqual((elsewhere / ".ai-workspace/context/rules.md").read_text(), "另一项目规则\n")

        child = self.project / "child"
        child.mkdir()
        self.assertEqual(self.ws("context", cwd=child)["root"], str(self.project))
        self.ws("--project", child, "list", error="与 Git 工作树根目录")
        self.ws("--project", child, "project-record", "project", "--input", "-",
                stdin="错误项目入口", error="与 Git 工作树根目录")
        self.assertEqual((self.project / ".ai-workspace/project.md").read_text(), "项目入口\n")

        (self.project / "source.py").write_text("print('source')\n")
        self.assertIn("/.ai-workspace/", self.git("check-ignore", "-v", ".ai-workspace/project.md"))
        self.assertEqual(self.git("status", "--porcelain"), "?? source.py")
        self.git("add", "-A")
        self.assertEqual(self.git("diff", "--cached", "--name-only"), "source.py")
        self.git("add", "-f", ".ai-workspace/project.md")
        self.ws("project-record", "project", "--input", "-", stdin="不可写", error="已被 Git 跟踪")

    def test_management_repeat_conflicts_and_restore(self):
        codex = self.root / "codex"
        codex.mkdir()
        rules = codex / "AGENTS.md"
        original = b"# existing user rule without final newline"
        rules.write_bytes(original)
        other = self.root / "codex-global" / "other"
        other.mkdir(parents=True)
        (other / "SKILL.md").write_text("---\nname: other\n---\n")
        initial = self.manage("install")
        self.assertEqual(initial, self.manage("install"))
        self.assertEqual(initial, self.manage("update"))
        for entry in initial:
            folder = Path(entry["path"])
            self.assertTrue((folder / "protocols/task.md").is_file())
            self.assertTrue((folder / "methods/tdd/METHOD.md").is_file())
            self.assertFalse((folder / "methods/tdd/SKILL.md").exists())
        self.assertTrue(self.manage("doctor")[-1]["active"])
        self.assertEqual(rules.read_bytes().count(b"agent-collaboration:begin"), 1)
        with rules.open("ab") as stream:
            stream.write(b"\n# later rule\n")
        skill = Path(initial[0]["path"]) / "SKILL.md"
        original_skill = skill.read_bytes()
        skill.write_bytes(b"user edit")
        self.manage("uninstall", "--agent", "codex", success=False)
        self.assertEqual(skill.read_bytes(), b"user edit")
        skill.write_bytes(original_skill)
        self.manage("uninstall")
        self.assertEqual(rules.read_bytes(), original + b"\n# later rule\n")
        self.assertTrue((other / "SKILL.md").exists())
        collision = other / "SKILL.md"
        collision.write_text("---\nname: agent-collaboration\n---\n")
        rejected = self.manage("install", "--agent", "codex", success=False)
        self.assertIn("同名", rejected[0]["error"])
        self.manage("git-ignore")
        self.assertEqual(self.global_ignore.read_bytes().count(b"/.ai-workspace/"), 1)
        self.manage("restore-ignore")
        self.assertEqual(self.global_ignore.read_bytes(), b"# existing global rule\n*.user\n")

    def test_exploration_and_simple_bugfix(self):
        idea = self.ws("create", "确认初步想法", "--mode", "exploratory", "--type", "analysis",
                       "--actor", "codex/session")
        idea = self.change(idea, "advance", "planning")
        idea = self.record(idea, "analysis", "记录需求目标及验证结论")
        self.assertEqual(self.change(idea, "advance", "completed", "--reason", "分析已交付")["status"], "completed")
        small = self.root / "small"
        small.mkdir()
        snippet = small / "bug.py"
        snippet.write_text("assert 1 + 1 == 3\n")
        self.assertNotEqual(self.call([sys.executable, snippet], cwd=small).returncode, 0)
        snippet.write_text("assert 1 + 1 == 2\n")
        self.assertEqual(self.call([sys.executable, snippet], cwd=small).returncode, 0)
        self.assertFalse((small / ".ai-workspace").exists())

    def test_requirement_driven_incremental_feature(self):
        specification = self.project / "requirements.md"
        specification.write_text("现有入口保留默认行为，输入 --double 返回 2。")
        program = self.project / "feature.py"
        program.write_text("print(1)\n")
        self.git("add", "requirements.md", "feature.py")
        task = self.ws("create", "扩展已有入口", "--type", "enhancement", "--mode", "requirement-driven",
                       "--mode", "iterative", "--actor", "codex/session")
        task = self.change(task, "advance", "planning")
        task = self.record(task, "design", "依据项目根目录 requirements.md，修改已有 feature.py。")
        task = self.record(task, "checklist", "命令无参数得 1，--double 得 2。")
        task = self.change(task, "advance", "ready_for_execution", "--reason", "已有规格明确")
        self.assertEqual(self.call([sys.executable, program, "--double"]).stdout.strip(), "1")
        task = self.change(task, "start", "--accept-dirty", actor="workbuddy/session")
        program.write_text("import sys\nprint(2 if '--double' in sys.argv else 1)\n")
        self.assertEqual(self.call([sys.executable, program]).stdout.strip(), "1")
        self.assertEqual(self.call([sys.executable, program, "--double"]).stdout.strip(), "2")
        self.assertIn("+print(2", self.git("diff", "--", "feature.py"))
        task = self.implementation(task, "两个命令的返回值分别为 1 和 2")
        task = self.record(task, "review", "实际差异保留默认行为；两种输入复跑正确。")
        self.assertEqual(self.change(task, "advance", "completed", "--reason", "验收已核对")["status"], "completed")

    def test_module_numbering_legacy_dependencies_and_filtering(self):
        legacy = self.ws("create", "旧任务", "--type", "analysis", "--mode", "exploratory", "--actor", "plan")
        self.ws("register-module", "MET", "会议", "--path", "meeting", "--path", "meeting_ui")
        self.ws("register-module", "DOC", "公文")
        self.ws("register-module", "MET", "重复", error="已登记")
        unclassified = self.ws("create", "无分类", "--type", "feature", "--mode", "iterative", "--actor", "plan",
                               "--related-module", " doc ")
        self.assertEqual(unclassified["id"], "TASK-0002")
        self.assertEqual(unclassified["related_modules"], ["DOC"])
        task = self.ws("create", "跨模块", "--type", "feature", "--mode", "iterative", "--actor", "plan",
                       "--module", "MET", "--related-module", "DOC", "--depends", legacy["id"])
        other = self.ws("create", "公文任务", "--type", "feature", "--mode", "iterative", "--actor", "plan", "--module", "DOC")
        reverse = self.ws("create", "新任务依赖", "--type", "feature", "--mode", "iterative", "--actor", "plan", "--module", "DOC", "--depends", task["id"])
        self.assertEqual(task["id"], "TASK-MET-0001")
        self.assertEqual(other["id"], "TASK-DOC-0001")
        self.assertEqual(self.ws("show", legacy["id"])["id"], "TASK-0001")
        self.assertEqual([item["id"] for item in self.ws("list", "--module", "MET")], [task["id"]])
        self.assertEqual({item["id"] for item in self.ws("list", "--involves", " doc ")}, {task["id"], other["id"], reverse["id"], unclassified["id"]})
        task = self.change(task, "advance", "planning")
        task = self.record(task, "design", "设计")
        task = self.record(task, "checklist", "验收")
        task = self.change(task, "advance", "ready_for_execution", "--reason", "确认")
        self.change(task, "start", error="依赖尚未完成")
        legacy = self.change(legacy, "advance", "planning")
        legacy = self.record(legacy, "analysis", "完成分析")
        self.change(legacy, "advance", "completed", "--reason", "完成")
        task = self.change(task, "start")
        task = self.change(task, "handoff", "--input", "-", claim=task["execution"]["claim"], stdin="交接")
        task = self.change(task, "start")
        task = self.implementation(task, "验证", actor="codex/session")
        task = self.record(task, "review", "通过")
        self.assertEqual(self.change(task, "advance", "completed", "--reason", "通过")["status"], "completed")

    def test_module_codes_and_inline_registration(self):
        flags = ("--type", "feature", "--mode", "iterative", "--actor", "plan")
        task = self.ws("create", "会议", *flags, "--module", " mtg ", "--module-name", "会议",
                       "--module-path", "meeting", "--module-path", "meeting_ui")
        self.assertEqual(task["id"], "TASK-MTG-0001")
        self.assertEqual(self.ws("modules")["MTG"], {"name": "会议", "paths": ["meeting", "meeting_ui"]})
        second = self.ws("create", "续项", *flags, "--module", "mtg", "--module-name", "会议",
                         "--module-path", "meeting", "--module-path", "meeting_ui")
        self.assertEqual(second["id"], "TASK-MTG-0002")
        self.assertEqual(len(self.ws("list", "--module", " mtg ")), 2)
        before = self.ws("modules")
        self.ws("create", "冲突", *flags, "--module", "mtg", "--module-name", "其他", error="update-module")
        self.ws("create", "冲突", *flags, "--module", "mtg", "--module-path", "other", error="update-module")
        self.ws("create", "缺名称", *flags, "--module", "new", error="--module-name")
        self.ws("create", "非法目录", *flags, "--module", "new", "--module-name", "新分类", "--module-path", "../outside", error="相对路径")
        self.ws("create", "缺模块", *flags, "--module-name", "新分类", error="--module")
        self.assertEqual(self.ws("modules"), before)
        for code in ("a1", "abc123"):
            self.ws("register-module", code, "分类")
            created = self.ws("create", "任务", *flags, "--module", code)
            self.assertEqual(created["id"], f"TASK-{code.upper()}-0001")
        self.ws("update-module", " a1 ", "新名称")
        self.assertEqual(self.ws("modules")["A1"]["name"], "新名称")
        for code in ("a", "123", "abcdefg", "ab-1"):
            self.ws("register-module", code, "无效", error="模块码")

    def test_legacy_module_number_is_read_and_counted(self):
        flags = ("--type", "feature", "--mode", "iterative", "--actor", "plan")
        self.ws("register-module", "met", "会议")
        task = self.ws("create", "旧任务", *flags, "--module", "met")
        root = self.project / ".ai-workspace/tasks"
        old_path = root / task["id"]
        old_id = "TASK-MET-001"
        task["id"] = old_id
        (old_path / "task.json").write_text(json.dumps(task, ensure_ascii=False))
        old_path.rename(root / old_id)
        self.assertEqual(self.ws("show", old_id)["id"], old_id)
        self.assertEqual(self.ws("list", "--module", "met")[0]["id"], old_id)
        self.assertEqual(self.ws("create", "新任务", *flags, "--module", "met")["id"], "TASK-MET-0002")

    def test_inline_registration_rolls_back_on_task_write_failure(self):
        spec = importlib.util.spec_from_file_location("collaboration_workspace", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        project = self.root / "non-git"
        project.mkdir()
        workspace = module.Workspace(str(project))
        workspace.initialize()
        original = workspace.config.read_bytes()
        real_write = module.write_json

        def fail_task_write(path, data):
            if path.name == "task.json":
                raise OSError("模拟任务写入失败")
            return real_write(path, data)

        args = module.parser().parse_args(["--project", str(project), "create", "会议", "--type", "feature",
                                           "--mode", "iterative", "--actor", "plan", "--module", "mtg",
                                           "--module-name", "会议"])
        with patch.object(module, "write_json", side_effect=fail_task_write):
            with self.assertRaisesRegex(OSError, "模拟任务写入失败"):
                module.run(args)
        self.assertEqual(workspace.config.read_bytes(), original)
        self.assertEqual(list(workspace.tasks.iterdir()), [])

    def test_structured_data_and_legacy_backfill(self):
        task = self.ws("create", "旧任务", "--type", "analysis", "--mode", "exploratory", "--actor", "plan")
        path = self.project / ".ai-workspace/tasks" / task["id"] / "task.json"
        for key in ("purpose", "latest_progress", "next_step", "verifications"):
            del task[key]
        path.write_text(json.dumps(task, ensure_ascii=False))
        before = self.ws("show", task["id"])
        payload = json.dumps({"purpose": "核对接口", "verifications": [{"id": "api", "text": "接口", "status": "pending", "evidence": "testing.md:1"}]})
        preview = self.change(before, "backfill-data", "--input", "-", stdin=payload)
        self.assertEqual(preview["changes"]["purpose"], "核对接口")
        self.assertEqual(self.ws("show", task["id"]), before)
        after = self.change(before, "backfill-data", "--apply", "--input", "-", stdin=payload)
        for key in ("status", "history", "execution"):
            self.assertEqual(after[key], before[key])
        self.assertEqual(after["revision"], before["revision"] + 1)
        again = self.change(after, "backfill-data", "--apply", "--input", "-", stdin=payload)
        self.assertEqual(again, after)
        self.change(before, "update-data", "--input", "-", stdin=payload, error="版本已变化")
        self.change(after, "update-data", "--input", "-", stdin='{"verifications":[{"id":"x","text":"x","status":"yes"}]}', error="status 无效")
        diagrams = {"diagrams": [{"id": "f", "type": "flow", "title": "流程", "source": "design.md", "nodes": [{"name": "A", "sub": "", "status": "done", "tag": "完成"}]}, {"id": "b", "type": "benchmark", "title": "对比", "source": "testing.md", "target": 10, "bars": [{"label": "A", "value": 8, "status": "base"}]}]}
        after = self.change(after, "update-data", "--input", "-", stdin=json.dumps(diagrams))
        self.assertEqual(len(after["diagrams"]), 2)
        after = self.change(after, "update-data", "--input", "-", stdin='{"diagrams": []}')
        self.assertNotIn("diagrams", after)
        after = self.change(after, "advance", "planning")
        after = self.record(after, "analysis", "分析")
        after = self.change(after, "advance", "completed", "--reason", "完成")
        history = after["history"][:]
        after = self.change(after, "update-data", "--input", "-", stdin='{"next_step":"现场复核"}')
        self.assertEqual(after["history"], history)
        self.assertEqual(after["status"], "completed")

    def test_complexity_and_model_tier_lifecycle(self):
        legacy = self.ws("create", "存量旧任务", "--type", "analysis", "--mode", "exploratory", "--actor", "plan")
        self.assertIsNone(legacy["complexity"])
        self.assertIsNone(legacy["model_tier"])
        legacy_path = self.project / ".ai-workspace/tasks" / legacy["id"] / "task.json"
        raw_legacy = json.loads(legacy_path.read_text(encoding="utf-8"))
        raw_legacy.pop("complexity", None)
        raw_legacy.pop("model_tier", None)
        legacy_path.write_text(json.dumps(raw_legacy, ensure_ascii=False), encoding="utf-8")

        created = self.ws("create", "复杂任务", "--type", "feature", "--mode", "requirement-driven",
                          "--complexity", "high", "--model-tier", "strong", "--actor", "plan")
        self.assertEqual(created["complexity"], "high")
        self.assertEqual(created["model_tier"], "strong")

        listed = {item["id"]: item for item in self.ws("list")}
        self.assertIsNone(listed[legacy["id"]]["complexity"])
        self.assertIsNone(listed[legacy["id"]]["model_tier"])
        self.assertEqual(listed[created["id"]]["complexity"], "high")
        self.assertEqual(listed[created["id"]]["model_tier"], "strong")

        legacy_show = self.ws("show", legacy["id"])
        preview = self.change(legacy_show, "backfill-data", "--input", "-",
                              stdin='{"complexity":"medium","model_tier":"standard"}')
        self.assertEqual(preview["changes"], {"complexity": "medium", "model_tier": "standard"})
        filled = self.change(legacy_show, "backfill-data", "--apply", "--input", "-",
                             stdin='{"complexity":"medium","model_tier":"standard"}')
        self.assertEqual(filled["complexity"], "medium")
        self.assertEqual(filled["model_tier"], "standard")
        # 已有非空字段不被 backfill-data 覆盖
        unchanged = self.change(filled, "backfill-data", "--apply", "--input", "-",
                                stdin='{"complexity":"low","model_tier":"fast"}')
        self.assertEqual(unchanged, filled)

        self.change(created, "update-data", "--input", "-", stdin='{"complexity":"extreme"}', error="complexity 须为")
        self.change(created, "update-data", "--input", "-", stdin='{"model_tier":"ultra"}', error="model_tier 须为")
        cleared = self.change(created, "update-data", "--input", "-", stdin='{"complexity":null,"model_tier":null}')
        self.assertIsNone(cleared["complexity"])
        self.assertIsNone(cleared["model_tier"])

    def test_structured_data_respects_claim(self):
        task = self.ready()
        task = self.change(task, "start", actor="owner")
        payload = '{"latest_progress":"已核对"}'
        self.change(task, "update-data", "--input", "-", stdin=payload, actor="other", error="认领")
        updated = self.change(task, "update-data", "--input", "-", stdin=payload,
                              actor="owner", claim=task["execution"]["claim"])
        self.assertEqual(updated["execution"], task["execution"])
        self.assertEqual(updated["history"], task["history"])

    def test_concurrent_module_creation(self):
        self.ws("register-module", "MET", "会议")
        command = [sys.executable, str(SCRIPT), "create", "并发任务", "--type", "feature", "--mode", "iterative", "--actor", "plan", "--module", "MET"]
        processes = [subprocess.Popen(command, cwd=self.project, env=self.env, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, text=True) for _ in range(8)]
        for process in processes:
            stdout, stderr = process.communicate(timeout=15)
            if process.returncode:
                self.assertIn("写入锁已占用", stderr)
                self.ws("create", "重试", "--type", "feature", "--mode", "iterative", "--actor", "plan", "--module", "MET")
            else:
                self.assertTrue(json.loads(stdout)["id"].startswith("TASK-MET-"))
        ids = [item["id"] for item in self.ws("list")]
        self.assertEqual(ids, [f"TASK-MET-{number:04d}" for number in range(1, 9)])
        task_path = self.project / ".ai-workspace/tasks"
        (task_path / "TASK-MET-999").mkdir()
        next_task = self.ws("create", "扩展位数", "--type", "feature", "--mode", "iterative", "--actor", "plan", "--module", "MET")
        self.assertEqual(next_task["id"], "TASK-MET-1000")
        self.assertEqual(self.ws("list")[-1]["id"], "TASK-MET-1000")

    def test_migrate_preview_apply_references_and_sequence(self):
        flags = ("--type", "feature", "--mode", "iterative", "--actor", "plan")
        self.ws("register-module", "MTG", "会议", "--path", "meeting")
        self.ws("register-module", "DOC", "公文", "--path", "docs")
        meeting = self.ws("create", "会议历史", *flags)
        docs = self.ws("create", "公文历史", *flags)
        dependent = self.ws("create", "依赖历史", *flags)
        explicit = self.ws("create", "显式归类", *flags)
        explicit_null = self.ws("create", "显式未分类", *flags)
        self.set_initial_changes(meeting["id"], [" M meeting/a.ts", ' M "meeting/会议纪要.ts"'])
        self.set_initial_changes(docs["id"], [" M docs/a.ts"])
        self.set_initial_changes(explicit_null["id"], [" M meeting/b.ts"])
        self.rename_task(meeting["id"], "TASK-0052")
        self.edit_task(dependent["id"], dependencies=["TASK-0052"],
                       verifications=[{"id": "ref", "text": "引用历史证据", "status": "pending",
                                       "evidence": "../TASK-0052/review.md#L2"}],
                       purpose="说明见 TASK-0052 目录，正文编号保持原样")
        self.edit_config(task_assignments={explicit["id"]: "MTG", explicit_null["id"]: None})
        project_md = self.project / ".ai-workspace/project.md"
        project_md.write_text("# 项目\n\n[清单](tasks/TASK-0052/checklist.md)\n")

        before = self.workspace_snapshot()
        preview = self.ws("migrate", "--module", "mtg")
        self.assertEqual(self.workspace_snapshot(), before)
        self.assertEqual(preview["mode"], "preview")
        self.assertEqual([item["from"] for item in preview["migrations"]], ["TASK-0004", "TASK-0052"])
        self.assertEqual([item["to"] for item in preview["migrations"]], ["TASK-MTG-0004", "TASK-MTG-0052"])
        self.assertEqual(preview["migrations"][0]["sources"], ["explicit"])
        self.assertEqual(preview["migrations"][1]["sources"], ["directory"])
        self.assertEqual(preview["skipped"], {"prefixed": 0, "explicit_uncategorized": 1,
                                              "other_module": 1, "unclassified": 1})
        self.assertEqual(preview["conflicts"], [])
        self.assertEqual(preview["assignments"], ["TASK-0004"])
        reference_files = {(item["file"], item["kind"]) for item in preview["references"]}
        self.assertIn(("tasks/TASK-0003/task.json", "dependencies"), reference_files)
        self.assertIn(("tasks/TASK-0003/task.json", "path"), reference_files)
        self.assertIn(("project.md", "link"), reference_files)

        self.ws("migrate", "--module", "MTG", "--apply", "--expect", "wrong-plan",
                "--actor", "mover", error="预览已变化")
        self.ws("migrate", "--module", "MTG", "--apply", "--actor", "mover", error="plan_id")

        applied = self.ws("migrate", "--module", "MTG", "--apply",
                          "--expect", preview["plan_id"], "--actor", "mover")
        self.assertEqual(applied["mode"], "applied")
        root = self.project / ".ai-workspace/tasks"
        self.assertTrue((root / "TASK-MTG-0052/task.json").is_file())
        self.assertTrue((root / "TASK-MTG-0004/task.json").is_file())
        self.assertFalse((root / "TASK-0052").exists())
        self.assertFalse((root / "TASK-0004").exists())
        migrated = self.ws("show", "TASK-MTG-0052")
        self.assertEqual(migrated["id"], "TASK-MTG-0052")
        self.assertEqual(migrated["status"], "draft")
        self.assertEqual(migrated["revision"], meeting["revision"])
        dependent_task = self.ws("show", dependent["id"])
        self.assertEqual(dependent_task["dependencies"], ["TASK-MTG-0052"])
        self.assertEqual(dependent_task["verifications"][0]["evidence"], "../TASK-MTG-0052/review.md#L2")
        self.assertIn("正文编号保持原样", dependent_task["purpose"])
        self.assertIn("TASK-0052", dependent_task["purpose"])
        self.assertIn("tasks/TASK-MTG-0052/checklist.md", project_md.read_text())
        config = json.loads((self.project / ".ai-workspace/workspace.json").read_text())
        self.assertEqual(config["task_assignments"], {explicit_null["id"]: None})
        self.assertEqual({item["id"] for item in self.ws("list", "--module", "MTG")},
                         {"TASK-MTG-0004", "TASK-MTG-0052"})
        all_ids = [item["id"] for item in self.ws("list", "--all")]
        self.assertEqual(len(all_ids), 5)
        self.assertEqual(len(set(all_ids)), 5)
        next_task = self.ws("create", "续号", *flags, "--module", "MTG")
        self.assertEqual(next_task["id"], "TASK-MTG-0053")
        again = self.ws("migrate", "--module", "MTG")
        self.assertEqual(again["migrations"], [])
        noop = self.ws("migrate", "--module", "MTG", "--apply",
                       "--expect", again["plan_id"], "--actor", "mover")
        self.assertEqual(noop["mode"], "applied")
        self.assertIsNone(noop["recovery"])
        self.assertEqual(len(list((self.project / ".ai-workspace/migrations").iterdir())), 1)
        manifest = json.loads((self.project / ".ai-workspace" / applied["recovery"] / "manifest.json").read_text())
        self.assertEqual(manifest["status"], "applied")
        self.assertEqual({item["from"] for item in manifest["migrations"]}, {"TASK-0004", "TASK-0052"})

    def test_migrate_conflict_keeps_sources(self):
        flags = ("--type", "feature", "--mode", "iterative", "--actor", "plan")
        self.ws("register-module", "MTG", "会议", "--path", "meeting")
        task = self.ws("create", "会议历史", *flags)
        self.set_initial_changes(task["id"], [" M meeting/a.ts"])
        root = self.project / ".ai-workspace/tasks"
        (root / "TASK-MTG-01").mkdir()
        (root / "TASK-MTG-01/placeholder.md").write_text("占位\n")
        preview = self.ws("migrate", "--module", "MTG")
        self.assertEqual(len(preview["conflicts"]), 1)
        self.assertIn("TASK-MTG-01", preview["conflicts"][0]["reason"])
        before = self.workspace_snapshot()
        self.ws("migrate", "--module", "MTG", "--apply",
                "--expect", preview["plan_id"], "--actor", "mover", error="冲突")
        self.assertEqual(self.workspace_snapshot(), before)
        self.assertTrue((root / "TASK-0001/task.json").is_file())
        self.assertFalse((root / "TASK-MTG-0001").exists())
        self.assertFalse((self.project / ".ai-workspace/migrations").exists())

    def test_migrate_rolls_back_when_write_fails(self):
        spec = importlib.util.spec_from_file_location("collaboration_migrate", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        project = self.root / "rollback"
        project.mkdir()
        run = module.run
        parser = module.parser
        run(parser().parse_args(["--project", str(project), "init"]))
        run(parser().parse_args(["--project", str(project), "register-module", "MTG", "会议",
                                 "--path", "meeting"]))
        flags = ["--type", "feature", "--mode", "iterative", "--actor", "plan"]
        tasks = [run(parser().parse_args(["--project", str(project), "create", title, *flags]))
                 for title in ("一", "二")]
        base = project / ".ai-workspace"
        for task in tasks:
            path = base / "tasks" / task["id"] / "task.json"
            data = json.loads(path.read_text())
            data["execution"]["initial_changes"] = [" M meeting/a.ts"]
            path.write_text(json.dumps(data, ensure_ascii=False))
        preview = run(parser().parse_args(["--project", str(project), "migrate", "--module", "MTG"]))
        before = {path.relative_to(base).as_posix(): path.read_bytes()
                  for path in sorted(base.rglob("*"))
                  if path.is_file() and path.relative_to(base).parts[:1] != ("migrations",)}
        real_write = module.write_json

        def failing_write(path, data):
            if path.name == "task.json" and path.parent.name == "TASK-MTG-0002":
                raise OSError("模拟迁移写入失败")
            return real_write(path, data)

        args = parser().parse_args(["--project", str(project), "migrate", "--module", "MTG",
                                    "--apply", "--expect", preview["plan_id"], "--actor", "mover"])
        with patch.object(module, "write_json", side_effect=failing_write):
            with self.assertRaisesRegex(OSError, "模拟迁移写入失败"):
                run(args)
        after = {path.relative_to(base).as_posix(): path.read_bytes()
                 for path in sorted(base.rglob("*"))
                 if path.is_file() and path.relative_to(base).parts[:1] != ("migrations",)}
        self.assertEqual(after, before)
        self.assertTrue((base / "tasks/TASK-0001/task.json").is_file())
        self.assertTrue((base / "tasks/TASK-0002/task.json").is_file())
        self.assertFalse((base / "tasks/TASK-MTG-0001").exists())
        self.assertFalse((base / "tasks/TASK-MTG-0002").exists())
        batch = next((base / "migrations").iterdir())
        manifest = json.loads((batch / "manifest.json").read_text())
        self.assertEqual(manifest["status"], "rolled_back")

    def test_migrate_preserves_concurrent_assignment(self):
        spec = importlib.util.spec_from_file_location("collaboration_concurrent", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        project = self.root / "concurrent"
        project.mkdir()
        run = module.run
        parser = module.parser
        run(parser().parse_args(["--project", str(project), "init"]))
        run(parser().parse_args(["--project", str(project), "register-module", "MTG", "会议",
                                 "--path", "meeting"]))
        task = run(parser().parse_args(["--project", str(project), "create", "历史",
                                        "--type", "feature", "--mode", "iterative",
                                        "--actor", "plan"]))
        base = project / ".ai-workspace"
        path = base / "tasks" / task["id"] / "task.json"
        data = json.loads(path.read_text())
        data["id"] = "TASK-0052"
        data["execution"]["initial_changes"] = [" M meeting/a.ts"]
        path.write_text(json.dumps(data, ensure_ascii=False))
        (base / "tasks" / task["id"]).rename(base / "tasks/TASK-0052")
        config_path = base / "workspace.json"
        config = json.loads(config_path.read_text())
        config["task_assignments"] = {"TASK-0052": "MTG"}
        config_path.write_text(json.dumps(config, ensure_ascii=False))
        original = module.Workspace.migration_analysis

        def analysis_with_concurrent_save(self, config, module_name):
            result = original(self, config, module_name)
            fresh = json.loads(self.config.read_text())
            fresh.setdefault("task_assignments", {})["TASK-0099"] = "MTG"
            self.config.write_text(json.dumps(fresh, ensure_ascii=False))
            return result

        preview = run(parser().parse_args(["--project", str(project), "migrate", "--module", "MTG"]))
        with patch.object(module.Workspace, "migration_analysis", analysis_with_concurrent_save):
            run(parser().parse_args(["--project", str(project), "migrate", "--module", "MTG",
                                     "--apply", "--expect", preview["plan_id"], "--actor", "mover"]))
        config = json.loads(config_path.read_text())
        self.assertEqual(config["task_assignments"], {"TASK-0099": "MTG"})
        self.assertTrue((base / "tasks/TASK-MTG-0052/task.json").is_file())

    def test_migrate_keeps_external_references(self):
        flags = ("--type", "feature", "--mode", "iterative", "--actor", "plan")
        self.ws("register-module", "MTG", "会议", "--path", "meeting")
        task = self.ws("create", "会议历史", *flags)
        self.set_initial_changes(task["id"], [" M meeting/a.ts"])
        self.rename_task(task["id"], "TASK-0052")
        (self.project / ".ai-workspace/tasks/TASK-0052/checklist.md").write_text("- [ ] x\n")
        internal = self.project / ".ai-workspace/tasks/TASK-0052/checklist.md"
        project_md = self.project / ".ai-workspace/project.md"
        project_md.write_text(
            "# 项目\n\n"
            "[本地](tasks/TASK-0052/checklist.md)\n\n"
            f"[本机]({internal})\n\n"
            "[逃逸](../outside/tasks/TASK-0052/checklist.md)\n\n"
            "[外部](https://example.com/ws/.ai-workspace/tasks/TASK-0052/checklist.md)\n\n"
            "[绝对](/tmp/other/.ai-workspace/tasks/TASK-0052/checklist.md)\n")
        preview = self.ws("migrate", "--module", "MTG")
        references = {(item["file"], item["kind"], item["old"]) for item in preview["references"]}
        self.assertIn(("project.md", "external", "TASK-0052"), references)
        self.ws("migrate", "--module", "MTG", "--apply", "--expect", preview["plan_id"],
                "--actor", "mover")
        text = project_md.read_text()
        self.assertIn("tasks/TASK-MTG-0052/checklist.md", text)
        self.assertIn(str(internal).replace("TASK-0052", "TASK-MTG-0052"), text)
        self.assertIn("../outside/tasks/TASK-0052/checklist.md", text)
        self.assertIn("https://example.com/ws/.ai-workspace/tasks/TASK-0052/checklist.md", text)
        self.assertIn("/tmp/other/.ai-workspace/tasks/TASK-0052/checklist.md", text)

    def test_migrate_skips_symlinked_directories(self):
        flags = ("--type", "feature", "--mode", "iterative", "--actor", "plan")
        self.ws("register-module", "MTG", "会议", "--path", "meeting")
        task = self.ws("create", "会议历史", *flags)
        self.set_initial_changes(task["id"], [" M meeting/a.ts"])
        self.rename_task(task["id"], "TASK-0052")
        outside = self.root / "outside"
        outside.mkdir()
        note = outside / "notes.md"
        note.write_text("[其他项目](tasks/TASK-0052/checklist.md)\n")
        (self.project / ".ai-workspace/linked").symlink_to(outside)
        preview = self.ws("migrate", "--module", "MTG")
        files = {item["file"] for item in preview["references"]}
        self.assertNotIn("linked/notes.md", files)
        self.ws("migrate", "--module", "MTG", "--apply", "--expect", preview["plan_id"],
                "--actor", "mover")
        self.assertEqual(note.read_text(), "[其他项目](tasks/TASK-0052/checklist.md)\n")

    def test_migrate_reconciles_pending_batches(self):
        flags = ("--type", "feature", "--mode", "iterative", "--actor", "plan")
        self.ws("register-module", "MTG", "会议", "--path", "meeting")
        task = self.ws("create", "会议历史", *flags)
        self.rename_task(task["id"], "TASK-MTG-0001")
        batch = self.project / ".ai-workspace/migrations/20261206T120000-mtg-deadbe"
        batch.mkdir(parents=True)
        manifest = batch / "manifest.json"
        payload = {"schema_version": 1, "status": "pending", "module": "MTG",
                   "migrations": [{"from": "TASK-0001", "to": "TASK-MTG-0001"}]}
        manifest.write_text(json.dumps(payload, ensure_ascii=False))
        preview = self.ws("migrate", "--module", "MTG")
        self.assertEqual(preview["reconciled_batches"], [batch.name])
        self.assertEqual(json.loads(manifest.read_text())["status"], "applied")
        payload["migrations"] = [{"from": "TASK-0009", "to": "TASK-MTG-0009"}]
        ambiguous = self.project / ".ai-workspace/migrations/20261206T120100-mtg-cafe01"
        ambiguous.mkdir()
        (ambiguous / "manifest.json").write_text(json.dumps(payload, ensure_ascii=False))
        self.ws("migrate", "--module", "MTG", error="状态不明")
        self.assertEqual(json.loads((ambiguous / "manifest.json").read_text())["status"], "pending")

    def test_migrate_rolls_back_when_manifest_fails(self):
        spec = importlib.util.spec_from_file_location("collaboration_manifest", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        project = self.root / "manifest"
        project.mkdir()
        run = module.run
        parser = module.parser
        run(parser().parse_args(["--project", str(project), "init"]))
        run(parser().parse_args(["--project", str(project), "register-module", "MTG", "会议",
                                 "--path", "meeting"]))
        task = run(parser().parse_args(["--project", str(project), "create", "历史",
                                        "--type", "feature", "--mode", "iterative",
                                        "--actor", "plan"]))
        base = project / ".ai-workspace"
        path = base / "tasks" / task["id"] / "task.json"
        data = json.loads(path.read_text())
        data["execution"]["initial_changes"] = [" M meeting/a.ts"]
        path.write_text(json.dumps(data, ensure_ascii=False))
        config_path = base / "workspace.json"
        config = json.loads(config_path.read_text())
        config["task_assignments"] = {"TASK-0001": "MTG"}
        config_path.write_text(json.dumps(config, ensure_ascii=False))
        preview = run(parser().parse_args(["--project", str(project), "migrate", "--module", "MTG"]))
        real_write = module.write_json
        original = module.Workspace.migration_analysis

        def failing_write(path, data):
            if path.name == "manifest.json" and data.get("status") == "applied":
                raise OSError("模拟清单写入失败")
            return real_write(path, data)

        def analysis_with_concurrent_save(self, config, module_name):
            result = original(self, config, module_name)
            fresh = json.loads(self.config.read_text())
            fresh.setdefault("task_assignments", {})["TASK-0099"] = "MTG"
            self.config.write_text(json.dumps(fresh, ensure_ascii=False))
            return result

        args = parser().parse_args(["--project", str(project), "migrate", "--module", "MTG",
                                    "--apply", "--expect", preview["plan_id"], "--actor", "mover"])
        with patch.object(module, "write_json", side_effect=failing_write), \
                patch.object(module.Workspace, "migration_analysis", analysis_with_concurrent_save):
            with self.assertRaisesRegex(OSError, "模拟清单写入失败"):
                run(args)
        self.assertTrue((base / "tasks/TASK-0001/task.json").is_file())
        self.assertFalse((base / "tasks/TASK-MTG-0001").exists())
        config = json.loads(config_path.read_text())
        self.assertEqual(config["task_assignments"], {"TASK-0001": "MTG", "TASK-0099": "MTG"})
        manifest = json.loads((next((base / "migrations").iterdir()) / "manifest.json").read_text())
        self.assertEqual(manifest["status"], "rolled_back")

    def test_migration_porcelain_path_parsing(self):
        spec = importlib.util.spec_from_file_location("collaboration_paths", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        paths = module.parse_initial_change_paths([
            " M meeting/a.ts",
            ' M "meeting/a b.ts"',
            "R  meeting/old.ts -> meeting/新.ts",
            "AT meeting/type.ts",
            " M meeting/a -> b.ts",
            ' M "meeting/\\344\\274\\232\\350\\256\\256.txt"',
        ])
        self.assertEqual(paths, ["meeting/a.ts", "meeting/a b.ts", "meeting/新.ts",
                                 "meeting/type.ts", "meeting/a -> b.ts", "meeting/会议.txt"])
        modules = {"MTG": {"name": "会议", "paths": ["meeting", "meeting_ui"]},
                   "DOC": {"name": "公文", "paths": ["docs"]}}
        self.assertEqual(module.match_module_by_initial_changes(
            modules, {"initial_changes": [" M meeting/a.ts", " M meeting_ui/b.ts"]}), "MTG")
        self.assertEqual(module.match_module_by_initial_changes(
            modules, {"initial_changes": [' M "meeting/\\344\\274\\232\\350\\256\\256.ts"']}), "MTG")
        self.assertIsNone(module.match_module_by_initial_changes(
            modules, {"initial_changes": [" M other/a.ts"]}))
        tied = {"ZED": {"name": "乙", "paths": ["meeting"]}, "AAA": {"name": "甲", "paths": ["meeting"]}}
        self.assertEqual(module.match_module_by_initial_changes(
            tied, {"initial_changes": [" M meeting/a.ts"]}), "AAA")
        self.assertEqual(module.match_module_by_initial_changes(
            dict(reversed(list(tied.items()))), {"initial_changes": [" M meeting/a.ts"]}), "AAA")

    def test_migrate_conflict_resolutions_and_single_pass_refs(self):
        flags = ("--type", "feature", "--mode", "iterative", "--actor", "plan")
        self.ws("register-module", "MTG", "会议", "--path", "meeting")
        t1 = self.ws("create", "历史任务一", *flags)
        t2 = self.ws("create", "历史任务二", *flags)
        t3 = self.ws("create", "历史任务三", *flags)
        t4 = self.ws("create", "历史任务四", *flags)
        t5 = self.ws("create", "历史任务五", *flags)
        m1 = self.ws("create", "现有目标一", *flags, "--module", "MTG")
        m2 = self.ws("create", "现有目标二", *flags, "--module", "MTG")
        m3 = self.ws("create", "现有目标三", *flags, "--module", "MTG")
        m4 = self.ws("create", "现有目标四", *flags, "--module", "MTG")
        m5 = self.ws("create", "现有目标五", *flags, "--module", "MTG")
        self.assertEqual([t1["id"], m1["id"]], ["TASK-0001", "TASK-MTG-0001"])
        self.edit_config(task_assignments={
            t1["id"]: "MTG",
            t2["id"]: "MTG",
            t3["id"]: "MTG",
            t4["id"]: "MTG",
            t5["id"]: "MTG",
        })
        project_md = self.project / ".ai-workspace/project.md"
        project_md.write_text(
            "旧引用：[历史1](tasks/TASK-0001/a.md) 与 [目标1](tasks/TASK-MTG-0001/b.md)\n",
            encoding="utf-8",
        )

        # 1. 无 --resolution 时，返回双方摘要且仍禁止执行
        preview = self.ws("migrate", "--module", "MTG")
        self.assertEqual(len(preview["conflicts"]), 5)
        c1 = preview["conflicts"][0]
        self.assertEqual(c1["old_id"], "TASK-0001")
        self.assertEqual(c1["target_id"], "TASK-MTG-0001")
        self.assertEqual(c1["source_task"]["title"], "历史任务一")
        self.assertEqual(c1["target_task"]["title"], "现有目标一")
        self.assertEqual(c1["source_task"]["status"], "draft")

        # 2. 传入 5 种策略预览与执行
        res_args = [
            "--resolution", "TASK-0001=renumber_target",
            "--resolution", "TASK-0002=renumber_source",
            "--resolution", "TASK-0003=skip",
            "--resolution", "TASK-0004=delete_source",
            "--resolution", "TASK-0005=delete_target",
        ]
        resolved_preview = self.ws("migrate", "--module", "MTG", *res_args)
        self.assertEqual(resolved_preview["conflicts"], [])
        self.assertEqual(len(resolved_preview["resolved_conflicts"]), 5)
        self.assertEqual({d["id"] for d in resolved_preview["deletions"]}, {"TASK-0004", "TASK-MTG-0005"})
        self.assertNotEqual(resolved_preview["plan_id"], preview["plan_id"])

        applied = self.ws(
            "migrate", "--module", "MTG", "--apply",
            "--expect", resolved_preview["plan_id"], "--actor", "mover", *res_args
        )
        self.assertEqual(applied["mode"], "applied")
        root = self.project / ".ai-workspace/tasks"
        # renumber_target: TASK-MTG-0001 -> TASK-MTG-0006, TASK-0001 -> TASK-MTG-0001
        self.assertEqual(self.ws("show", "TASK-MTG-0006")["title"], "现有目标一")
        self.assertEqual(self.ws("show", "TASK-MTG-0001")["title"], "历史任务一")
        # renumber_source: TASK-MTG-0002 不动，TASK-0002 -> TASK-MTG-0007
        self.assertEqual(self.ws("show", "TASK-MTG-0002")["title"], "现有目标二")
        self.assertEqual(self.ws("show", "TASK-MTG-0007")["title"], "历史任务二")
        # skip: TASK-0003 与 TASK-MTG-0003 都不动
        self.assertEqual(self.ws("show", "TASK-0003")["title"], "历史任务三")
        self.assertEqual(self.ws("show", "TASK-MTG-0003")["title"], "现有目标三")
        # delete_source: TASK-0004 被删，TASK-MTG-0004 保留
        self.assertFalse((root / "TASK-0004").exists())
        self.assertEqual(self.ws("show", "TASK-MTG-0004")["title"], "现有目标四")
        # delete_target: 原 TASK-MTG-0005 被删，TASK-0005 -> TASK-MTG-0005
        self.assertFalse((root / "TASK-0005").exists())
        self.assertEqual(self.ws("show", "TASK-MTG-0005")["title"], "历史任务五")
        # 单遍替换验证：TASK-0001 -> TASK-MTG-0001（未被二次替换为 0006），TASK-MTG-0001 -> TASK-MTG-0006
        md_text = project_md.read_text(encoding="utf-8")
        self.assertIn("tasks/TASK-MTG-0001/a.md", md_text)
        self.assertIn("tasks/TASK-MTG-0006/b.md", md_text)
        # 备份目录中保留了被删目录
        backup_root = self.project / ".ai-workspace" / applied["recovery"] / "tasks"
        self.assertTrue((backup_root / "TASK-0004/task.json").is_file())
        self.assertTrue((backup_root / "TASK-MTG-0005/task.json").is_file())
        # skipped 的 task_assignments 保留，其余移除
        config = json.loads((self.project / ".ai-workspace/workspace.json").read_text())
        self.assertEqual(config["task_assignments"], {"TASK-0003": "MTG"})

    def test_migrate_conflict_claimed_and_delete_rollback(self):
        spec = importlib.util.spec_from_file_location("collaboration_conflict_rb", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        project = self.root / "conflict-rb"
        project.mkdir()
        run = module.run
        parser = module.parser
        run(parser().parse_args(["--project", str(project), "init"]))
        run(parser().parse_args(["--project", str(project), "register-module", "MTG", "会议"]))
        flags = ["--type", "feature", "--mode", "iterative", "--actor", "plan"]
        src = run(parser().parse_args(["--project", str(project), "create", "历史", *flags]))
        tgt = run(parser().parse_args(["--project", str(project), "create", "目标", *flags, "--module", "MTG"]))
        base = project / ".ai-workspace"
        cfg = json.loads((base / "workspace.json").read_text())
        cfg["task_assignments"] = {src["id"]: "MTG"}
        module.write_json(base / "workspace.json", cfg)

        # 目标任务处于 in_progress 时，renumber_target / delete_target 必须拦截
        tgt_json = base / "tasks" / tgt["id"] / "task.json"
        tgt_data = json.loads(tgt_json.read_text())
        tgt_data["status"] = "in_progress"
        tgt_json.write_text(json.dumps(tgt_data, ensure_ascii=False))
        claimed_preview = run(parser().parse_args([
            "--project", str(project), "migrate", "--module", "MTG",
            "--resolution", "TASK-0001=delete_target",
        ]))
        self.assertEqual(claimed_preview["affected_claimed"], ["TASK-MTG-0001"])
        with self.assertRaises(module.WorkspaceError):
            run(parser().parse_args([
                "--project", str(project), "migrate", "--module", "MTG", "--apply",
                "--expect", claimed_preview["plan_id"], "--actor", "mover",
                "--resolution", "TASK-0001=delete_target",
            ]))

        # 恢复为 draft 后模拟 delete_target 写入失败，验证被删目标完整回滚恢复
        tgt_data["status"] = "draft"
        tgt_json.write_text(json.dumps(tgt_data, ensure_ascii=False))
        ok_preview = run(parser().parse_args([
            "--project", str(project), "migrate", "--module", "MTG",
            "--resolution", "TASK-0001=delete_target",
        ]))
        before = {path.relative_to(base).as_posix(): path.read_bytes()
                  for path in sorted(base.rglob("*"))
                  if path.is_file() and path.relative_to(base).parts[:1] != ("migrations",)}
        real_write = module.write_json

        def failing_write(path, data):
            if path.name == "task.json" and path.parent.name == "TASK-MTG-0001":
                raise OSError("模拟写入失败")
            return real_write(path, data)

        args = parser().parse_args([
            "--project", str(project), "migrate", "--module", "MTG", "--apply",
            "--expect", ok_preview["plan_id"], "--actor", "mover",
            "--resolution", "TASK-0001=delete_target",
        ])
        with patch.object(module, "write_json", side_effect=failing_write):
            with self.assertRaises(OSError):
                run(args)
        after = {path.relative_to(base).as_posix(): path.read_bytes()
                 for path in sorted(base.rglob("*"))
                 if path.is_file() and path.relative_to(base).parts[:1] != ("migrations",)}
        self.assertEqual(after, before)

    def test_migrate_backup_failure_delete_source_claim_plan_invalidation_and_reconcile(self):
        spec = importlib.util.spec_from_file_location("collaboration_rework", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        project = self.root / "rework-cases"
        project.mkdir()
        run = module.run
        parser = module.parser
        run(parser().parse_args(["--project", str(project), "init"]))
        run(parser().parse_args(["--project", str(project), "register-module", "MTG", "会议"]))
        flags = ["--type", "feature", "--mode", "iterative", "--actor", "plan"]
        src = run(parser().parse_args(["--project", str(project), "create", "历史任务", *flags]))
        tgt = run(parser().parse_args(["--project", str(project), "create", "现有目标", *flags, "--module", "MTG"]))
        base = project / ".ai-workspace"
        cfg = json.loads((base / "workspace.json").read_text())
        cfg["task_assignments"] = {src["id"]: "MTG"}
        module.write_json(base / "workspace.json", cfg)

        # 1. 首次及部分 copytree 备份失败时，不得删除源与目标目录
        preview = run(parser().parse_args([
            "--project", str(project), "migrate", "--module", "MTG",
            "--resolution", "TASK-0001=delete_target",
        ]))
        for fail_on_call in (1, 2):
            calls = {"n": 0}
            real_copytree = module.shutil.copytree

            def failing_copytree(s, d, *a, **kw):
                calls["n"] += 1
                if calls["n"] == fail_on_call:
                    raise OSError("模拟备份失败")
                return real_copytree(s, d, *a, **kw)

            with patch.object(module.shutil, "copytree", side_effect=failing_copytree):
                with self.assertRaises(OSError):
                    run(parser().parse_args([
                        "--project", str(project), "migrate", "--module", "MTG", "--apply",
                        "--expect", preview["plan_id"], "--actor", "mover",
                        "--resolution", "TASK-0001=delete_target",
                    ]))
            self.assertTrue((base / "tasks/TASK-0001/task.json").is_file())
            self.assertTrue((base / "tasks/TASK-MTG-0001/task.json").is_file())

        # 2. 冲突目标处于 in_progress 时，delete_source 也必须拦截
        tgt_json = base / "tasks" / tgt["id"] / "task.json"
        tgt_data = json.loads(tgt_json.read_text())
        tgt_data["status"] = "in_progress"
        tgt_data["execution"]["owner"] = "other/exec"
        module.write_json(tgt_json, tgt_data)
        ds_preview = run(parser().parse_args([
            "--project", str(project), "migrate", "--module", "MTG",
            "--resolution", "TASK-0001=delete_source",
        ]))
        self.assertEqual(ds_preview["affected_claimed"], ["TASK-MTG-0001"])
        with self.assertRaises(module.WorkspaceError):
            run(parser().parse_args([
                "--project", str(project), "migrate", "--module", "MTG", "--apply",
                "--expect", ds_preview["plan_id"], "--actor", "mover",
                "--resolution", "TASK-0001=delete_source",
            ]))

        # 3. 预览后更新待删除目标的标题/版本，旧 plan_id 必须失效
        tgt_data["status"] = "draft"
        tgt_data["execution"]["owner"] = None
        module.write_json(tgt_json, tgt_data)
        dt_preview = run(parser().parse_args([
            "--project", str(project), "migrate", "--module", "MTG",
            "--resolution", "TASK-0001=delete_target",
        ]))
        tgt_data["title"] = "目标已更新"
        tgt_data["revision"] = 2
        tgt_data["updated_at"] = "2026-12-07T12:00:00+00:00"
        module.write_json(tgt_json, tgt_data)
        with self.assertRaisesRegex(module.WorkspaceError, "预览已变化"):
            run(parser().parse_args([
                "--project", str(project), "migrate", "--module", "MTG", "--apply",
                "--expect", dt_preview["plan_id"], "--actor", "mover",
                "--resolution", "TASK-0001=delete_target",
            ]))

        # 4. delete_target 迁入完成但最终 manifest.json 落盘前中断，下次预览应正常定性为 applied
        dt_preview2 = run(parser().parse_args([
            "--project", str(project), "migrate", "--module", "MTG",
            "--resolution", "TASK-0001=delete_target",
        ]))
        real_write = module.write_json

        class CrashAppliedManifest(BaseException):
            pass

        def fail_final_manifest(path, data):
            if path.name == "manifest.json" and data.get("status") == "applied":
                raise CrashAppliedManifest("模拟最终清单落盘前进程崩溃")
            return real_write(path, data)

        with patch.object(module, "write_json", side_effect=fail_final_manifest):
            with self.assertRaises(CrashAppliedManifest):
                run(parser().parse_args([
                    "--project", str(project), "migrate", "--module", "MTG", "--apply",
                    "--expect", dt_preview2["plan_id"], "--actor", "mover",
                    "--resolution", "TASK-0001=delete_target",
                ]))
        batch_dir = next((base / "migrations").iterdir())
        manifest_path = batch_dir / "manifest.json"
        after_reconcile = run(parser().parse_args(["--project", str(project), "migrate", "--module", "MTG"]))
        self.assertIn(batch_dir.name, after_reconcile["reconciled_batches"])
        self.assertEqual(json.loads(manifest_path.read_text())["status"], "applied")

    def test_migrate_reconcile_rejects_partial_writes_as_ambiguous(self):
        spec = importlib.util.spec_from_file_location("collaboration_partial_reconcile", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        run = module.run
        parser = module.parser

        # 场景 A：delete_target 在 rename 后、写回目标 task.json 前中断 -> 严禁误标 applied
        project_a = self.root / "partial-a"
        project_a.mkdir()
        run(parser().parse_args(["--project", str(project_a), "init"]))
        run(parser().parse_args(["--project", str(project_a), "register-module", "MTG", "会议"]))
        flags = ["--type", "feature", "--mode", "iterative", "--actor", "plan"]
        src = run(parser().parse_args(["--project", str(project_a), "create", "历史", *flags]))
        run(parser().parse_args(["--project", str(project_a), "create", "目标", *flags, "--module", "MTG"]))
        base_a = project_a / ".ai-workspace"
        cfg_a = json.loads((base_a / "workspace.json").read_text())
        cfg_a["task_assignments"] = {src["id"]: "MTG"}
        module.write_json(base_a / "workspace.json", cfg_a)
        preview_a = run(parser().parse_args([
            "--project", str(project_a), "migrate", "--module", "MTG",
            "--resolution", "TASK-0001=delete_target",
        ]))
        real_write = module.write_json

        class CrashSimulation(BaseException):
            pass

        def crash_before_target_task_json(path, data):
            if path.name == "task.json" and path.parent.name == "TASK-MTG-0001":
                raise CrashSimulation("模拟进程在 rename 后直接崩溃")
            return real_write(path, data)

        with patch.object(module, "write_json", side_effect=crash_before_target_task_json):
            with self.assertRaises(CrashSimulation):
                run(parser().parse_args([
                    "--project", str(project_a), "migrate", "--module", "MTG", "--apply",
                    "--expect", preview_a["plan_id"], "--actor", "mover",
                    "--resolution", "TASK-0001=delete_target",
                ]))
        batch_a = next((base_a / "migrations").iterdir())
        with self.assertRaisesRegex(module.WorkspaceError, "状态不明"):
            run(parser().parse_args(["--project", str(project_a), "migrate", "--module", "MTG"]))
        self.assertEqual(json.loads((batch_a / "manifest.json").read_text())["status"], "pending")

        # 场景 B：引用与归类键已改写、尚未删除目标前中断 -> 严禁误标 rolled_back
        project_b = self.root / "partial-b"
        project_b.mkdir()
        run(parser().parse_args(["--project", str(project_b), "init"]))
        run(parser().parse_args(["--project", str(project_b), "register-module", "MTG", "会议"]))
        src_b = run(parser().parse_args(["--project", str(project_b), "create", "历史", *flags]))
        run(parser().parse_args(["--project", str(project_b), "create", "目标", *flags, "--module", "MTG"]))
        base_b = project_b / ".ai-workspace"
        cfg_b = json.loads((base_b / "workspace.json").read_text())
        cfg_b["task_assignments"] = {src_b["id"]: "MTG"}
        module.write_json(base_b / "workspace.json", cfg_b)
        (base_b / "project.md").write_text("[历史](tasks/TASK-0001/design.md)\n", encoding="utf-8")
        preview_b = run(parser().parse_args([
            "--project", str(project_b), "migrate", "--module", "MTG",
            "--resolution", "TASK-0001=delete_target",
        ]))

        def crash_before_rmtree(path):
            raise CrashSimulation("模拟进程在删目标前直接崩溃")

        with patch.object(module.shutil, "rmtree", side_effect=crash_before_rmtree):
            with self.assertRaises(CrashSimulation):
                run(parser().parse_args([
                    "--project", str(project_b), "migrate", "--module", "MTG", "--apply",
                    "--expect", preview_b["plan_id"], "--actor", "mover",
                    "--resolution", "TASK-0001=delete_target",
                ]))
        batch_b = next((base_b / "migrations").iterdir())
        with self.assertRaisesRegex(module.WorkspaceError, "状态不明"):
            run(parser().parse_args(["--project", str(project_b), "migrate", "--module", "MTG"]))
        self.assertEqual(json.loads((batch_b / "manifest.json").read_text())["status"], "pending")


if __name__ == "__main__":
    unittest.main()
