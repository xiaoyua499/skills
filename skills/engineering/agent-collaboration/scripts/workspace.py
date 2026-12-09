#!/usr/bin/env python3
"""管理跨 Agent 工作空间和任务状态。仅依赖 Python 标准库及可选的 Git。"""
import argparse
import contextlib
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import uuid

VERSION = 1
NAME = ".ai-workspace"
TASK_ID = re.compile(r"TASK-(?:[0-9]{4,}|[A-Z][A-Z0-9]{1,5}-[0-9]{3,})")
UNPREFIXED_TASK_ID = re.compile(r"TASK-([0-9]{4,})")
MODULAR_TASK_ID = re.compile(r"TASK-([A-Z][A-Z0-9]{1,5})-([0-9]{3,})")
MODULE_ID = re.compile(r"[A-Z][A-Z0-9]{1,5}")
GIT_STATUS_PREFIX = re.compile(r"^([ MADRCU?!T]{1,2})\s+([\s\S]*)$")
GIT_SIMPLE_ESCAPES = {"a": 7, "b": 8, "f": 12, "n": 10, "r": 13, "t": 9, "v": 11,
                      "\\": 92, '"': 34}
URL_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*://")
WINDOWS_ABSOLUTE = re.compile(r"^[A-Za-z]:[\\/]")
TOKEN_DELIMITERS = set(" \t\r\n\"'()[]{}<>`")
MODES = ("prototype-driven", "requirement-driven", "exploratory", "iterative",
         "bugfix", "architecture", "research")
KINDS = ("feature", "enhancement", "bugfix", "refactor", "research", "analysis", "review", "test")
PLAN = ("requirement", "analysis", "design", "checklist")
ARTIFACTS = PLAN + ("progress", "testing", "review", "handoff")
DIRECT = ("research", "analysis", "review", "test")
PROJECT_DOCS = ("project", "context", "domain", "decisions", "research", "architecture")
TERMINAL = ("completed", "cancelled")
SUMMARY_FIELDS = ("purpose", "latest_progress", "next_step")
COMPLEXITIES = ("low", "medium", "high")
MODEL_TIERS = ("fast", "standard", "strong")
DATA_FIELDS = SUMMARY_FIELDS + ("verifications", "diagrams", "complexity", "model_tier")
VERIFICATION_STATUS = ("passed", "pending", "failed", "conflict", "unknown")
MIGRATION_RESOLUTIONS = ("renumber_target", "renumber_source", "skip", "delete_source", "delete_target")
TRANSITIONS = {
    "draft": ("planning",),
    "planning": ("ready_for_execution", "completed"),
    "in_progress": ("ready_for_review",),
    "ready_for_review": ("completed", "changes_requested"),
}


class WorkspaceError(Exception):
    pass


def require(condition, message):
    if not condition:
        raise WorkspaceError(message)


def module_code(value):
    code = value.strip().upper()
    if not MODULE_ID.fullmatch(code):
        raise argparse.ArgumentTypeError("模块码须为 2–6 位字母或数字，首位为字母")
    return code


def module_paths(paths):
    for path in paths:
        candidate = Path(path)
        require(not candidate.is_absolute() and ".." not in candidate.parts,
                "模块目录须为项目内相对路径")
    return list(dict.fromkeys(paths))


def decode_quoted_git_path(text, start):
    """解码 git 输出的 C 风格引号路径，八进制转义按 UTF-8 还原。"""
    output = bytearray()
    index = start + 1
    while index < len(text):
        char = text[index]
        if char == '"':
            return output.decode("utf-8", "replace"), index + 1
        if char != "\\":
            output.extend(char.encode("utf-8"))
            index += 1
            continue
        escape = text[index + 1] if index + 1 < len(text) else None
        if escape is None:
            return None
        if escape in GIT_SIMPLE_ESCAPES:
            output.append(GIT_SIMPLE_ESCAPES[escape])
            index += 2
            continue
        if "0" <= escape <= "7":
            octal = escape
            index += 2
            while len(octal) < 3 and index < len(text) and "0" <= text[index] <= "7":
                octal += text[index]
                index += 1
            output.append(int(octal, 8))
            continue
        output.extend(escape.encode("utf-8"))
        index += 2
    return None


def read_git_path_token(text, start, stop_at_rename_arrow):
    if text.startswith('"', start):
        return decode_quoted_git_path(text, start)
    arrow = text.find(" -> ", start) if stop_at_rename_arrow else -1
    end = len(text) if arrow == -1 else arrow
    return text[start:end], end


def normalize_change_path(path):
    text = path.replace("\\", "/").strip()
    while text.startswith("./"):
        text = text[2:]
    return text


def parse_initial_change_paths(initial_changes):
    """解析 git status --porcelain v1 的变更路径，重命名只取目标路径。"""
    if not isinstance(initial_changes, list):
        return []
    paths = []
    for entry in initial_changes:
        if not isinstance(entry, str) or not entry.strip():
            continue
        line = entry.strip()
        status_match = GIT_STATUS_PREFIX.match(line)
        status = status_match.group(1) if status_match else ""
        rest = (status_match.group(2) if status_match else line).strip()
        path = None
        if ("R" in status or "C" in status) and rest:
            token = read_git_path_token(rest, 0, True)
            if token and rest.startswith(" -> ", token[1]):
                target = read_git_path_token(rest, token[1] + 4, False)
                path = target[0] if target else None
        if path is None and rest:
            token = read_git_path_token(rest, 0, False)
            path = token[0] if token else None
        normalized = normalize_change_path(path) if path is not None else ""
        if normalized and normalized not in paths:
            paths.append(normalized)
    return paths


def match_module_by_initial_changes(modules, execution):
    """按目录段边界匹配分类，多命中取文件数最多，其次最长目录前缀。"""
    changes = execution.get("initial_changes") if isinstance(execution, dict) else None
    paths = parse_initial_change_paths(changes)
    best = None
    for code, module in sorted(modules.items()):
        module_paths = module.get("paths") or []
        if not module_paths:
            continue
        hits = 0
        prefix_length = 0
        for path in paths:
            matched = False
            for candidate in module_paths:
                if path == candidate or path.startswith(candidate + "/"):
                    matched = True
                    prefix_length = max(prefix_length, len(candidate))
            if matched:
                hits += 1
        if hits and (best is None or hits > best[1] or (hits == best[1] and prefix_length > best[2])):
            best = (code, hits, prefix_length)
    return best[0] if best else None


def task_token_context(text, start, end):
    left = start
    while left > 0 and text[left - 1] not in TOKEN_DELIMITERS:
        left -= 1
    right = end
    while right < len(text) and text[right] not in TOKEN_DELIMITERS:
        right += 1
    return text[left:right]


def is_external_reference(context, workspace, base):
    """URL、盘符路径、工作空间外的绝对路径及逃逸出工作空间的相对路径都不改写。"""
    if URL_SCHEME.match(context) or WINDOWS_ABSOLUTE.match(context):
        return True
    if context.startswith("/"):
        return not context.startswith(str(workspace) + "/")
    if ".." in context.split("/"):
        resolved = os.path.normpath(os.path.join(str(base), context))
        return not resolved.startswith(str(workspace) + "/")
    return False


def replace_task_path_tokens_once(text, replacements, workspace, base):
    """单遍替换带路径边界且属于本工作空间的任务编号，避免连锁重编号时发生双重改写。"""
    if not replacements:
        return text, []
    ordered = sorted(replacements, key=len, reverse=True)
    pattern = re.compile(r"(?<![A-Za-z0-9])(" + "|".join(re.escape(item) for item in ordered) + r")(?![0-9])")
    events = []

    def replace(match):
        old_id = match.group(1)
        new_id = replacements[old_id]
        start, end = match.span()
        before = text[start - 1] if start else ""
        after = text[end] if end < len(text) else ""
        if before != "/" and after != "/":
            return old_id
        if is_external_reference(task_token_context(text, start, end), workspace, base):
            events.append(("external", old_id, new_id))
            return old_id
        events.append(("link", old_id, new_id))
        return new_id

    return pattern.sub(replace, text), events


def replace_task_path_token(text, old_id, new_id, workspace, base):
    """兼容单条替换接口，委托给单遍替换。"""
    updated, events = replace_task_path_tokens_once(text, {old_id: new_id}, workspace, base)
    return updated, any(kind == "external" for kind, _, _ in events)


def workspace_markdown_files(workspace):
    """迁移只改写工作空间内的 Markdown，符号链接目录与文件不跟随。"""
    for current, _, names in os.walk(workspace, followlinks=False):
        for name in sorted(names):
            path = Path(current) / name
            if name.endswith(".md") and not path.is_symlink():
                yield path


def rewrite_task_references(task, replacements, workspace, base):
    """同步 dependencies 精确引用和结构化字段中的任务路径，保留历史与原始变更。"""
    changes = []

    def rewrite(value):
        if isinstance(value, str):
            updated, events = replace_task_path_tokens_once(value, replacements, workspace, base)
            for kind, old_id, new_id in events:
                changes.append(("external" if kind == "external" else "path", old_id, new_id))
            return updated
        if isinstance(value, list):
            return [rewrite(item) for item in value]
        if isinstance(value, dict):
            return {name: rewrite(item) for name, item in value.items()}
        return value

    updated = dict(task)
    dependencies = task.get("dependencies")
    if isinstance(dependencies, list):
        rewritten = list(dependencies)
        for index, dependency in enumerate(rewritten):
            if isinstance(dependency, str) and dependency in replacements:
                changes.append(("dependencies", dependency, replacements[dependency]))
                rewritten[index] = replacements[dependency]
        updated["dependencies"] = rewritten
    for key, value in task.items():
        if key in ("dependencies", "history", "execution"):
            continue
        updated[key] = rewrite(value)
    return updated, changes


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def git(root, *args):
    if not shutil.which("git"):
        return subprocess.CompletedProcess(args, 127, "", "")
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True)


def safe(path):
    require(not path.is_symlink(), f"拒绝读取或写入符号链接 {path}")
    return path


def read_json(path):
    with safe(path).open(encoding="utf-8") as stream:
        data = json.load(stream)
    require(isinstance(data, dict) and data.get("schema_version") == VERSION,
            f"不支持 {path} 的协议版本")
    return data


def atomic_write(path, content):
    safe(path)
    fd, temporary = tempfile.mkstemp(prefix=".write-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            if path.exists():
                os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def write_json(path, data):
    content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    atomic_write(path, content.encode("utf-8"))


def lock_value(path):
    try:
        return safe(path).read_text(encoding="ascii")
    except (OSError, UnicodeError):
        return ""


@contextlib.contextmanager
def locked(directory, filename):
    # 排他创建让不同 Agent 在重新读取版本和写入之间共享同一把短时锁。
    path = directory / filename
    token = uuid.uuid4().hex
    try:
        with path.open("x", encoding="ascii") as stream:
            stream.write(token)
    except FileExistsError:
        existing = lock_value(path) or "空锁"
        raise WorkspaceError(f"写入锁已占用（{existing}），稍后重试。异常退出见人工恢复。")
    try:
        yield
    finally:
        if lock_value(path) == token:
            path.unlink()


def input_text(source):
    if source == "-":
        content = sys.stdin.read()
    else:
        content = Path(source).read_text(encoding="utf-8")
    require(content.strip(), "记录不能为空")
    return content.rstrip() + "\n"


def validate_data(data):
    require(isinstance(data, dict) and data, "输入须为非空 JSON 对象")
    require(not (set(data) - set(DATA_FIELDS)), "输入包含不支持的字段")
    for field in SUMMARY_FIELDS:
        if field in data:
            require(data[field] is None or isinstance(data[field], str), f"{field} 须为字符串或 null")
    if "complexity" in data:
        require(data["complexity"] is None or (isinstance(data["complexity"], str) and data["complexity"] in COMPLEXITIES),
                "complexity 须为 low、medium、high 或 null")
    if "model_tier" in data:
        require(data["model_tier"] is None or (isinstance(data["model_tier"], str) and data["model_tier"] in MODEL_TIERS),
                "model_tier 须为 fast、standard、strong 或 null")
    if "verifications" in data:
        items = data["verifications"]
        require(isinstance(items, list), "verifications 须为数组")
        ids = set()
        for item in items:
            require(isinstance(item, dict), "验证项须为对象")
            require(set(item) <= {"id", "text", "status", "scope", "evidence", "missing_reason"}, "验证项包含未知字段")
            require(all(isinstance(item.get(k), str) and item[k].strip() for k in ("id", "text")), "验证项 id 和 text 须为非空字符串")
            require(item.get("status") in VERIFICATION_STATUS, "验证项 status 无效")
            require(all(isinstance(item[k], str) for k in ("scope", "evidence", "missing_reason") if k in item), "验证项可选字段须为字符串")
            require(item["id"] not in ids, "验证项 id 重复")
            ids.add(item["id"])
    if "diagrams" in data:
        diagrams = data["diagrams"]
        require(isinstance(diagrams, list), "diagrams 须为数组")
        ids = set()
        for diagram in diagrams:
            require(isinstance(diagram, dict), "图解须为对象")
            require(all(isinstance(diagram.get(k), str) and diagram[k].strip() for k in ("id", "title", "source")), "图解 id、title、source 须为非空字符串")
            require(diagram["id"] not in ids, "图解 id 重复")
            ids.add(diagram["id"])
            if diagram.get("type") == "flow":
                require(set(diagram) == {"id", "type", "title", "source", "nodes"} and isinstance(diagram["nodes"], list), "flow 图解格式无效")
                for node in diagram["nodes"]:
                    require(isinstance(node, dict) and set(node) == {"name", "sub", "status", "tag"}, "flow 节点格式无效")
                    require(all(isinstance(node[k], str) for k in ("name", "sub", "tag")) and node["status"] in ("done", "blocked"), "flow 节点字段无效")
            elif diagram.get("type") == "benchmark":
                require(set(diagram) == {"id", "type", "title", "source", "target", "bars"} and isinstance(diagram["bars"], list), "benchmark 图解格式无效")
                require(type(diagram["target"]) in (int, float), "benchmark target 须为数字")
                for bar in diagram["bars"]:
                    require(isinstance(bar, dict) and set(bar) == {"label", "value", "status"}, "benchmark 条目格式无效")
                    require(isinstance(bar["label"], str) and type(bar["value"]) in (int, float) and bar["status"] in ("base", "rework"), "benchmark 条目字段无效")
            else:
                raise WorkspaceError("图解 type 无效")
    return data


class Workspace:
    def __init__(self, project):
        start = Path(project or Path.cwd()).expanduser().resolve(strict=True)
        require(start.is_dir(), f"项目路径必须是目录 {start}")
        result = git(start, "rev-parse", "--show-toplevel")
        self.repository = result.returncode == 0
        if self.repository:
            self.root = Path(result.stdout.rstrip("\r\n")).resolve()
            # 显式项目目录不能被 Git 向上查找的结果替换。
            require(project is None or start == self.root,
                    f"指定的项目目录 {start} 与 Git 工作树根目录 {self.root} 不一致，请核对项目归属")
        else:
            require(project is not None, "非 Git 项目须通过 --project 明确指定目录")
            require(not (start / ".git").exists(), "无法识别 Git 仓库，请检查 Git 环境")
            self.root = start
        require(self.root != Path.home().resolve() and self.root != Path(self.root.anchor),
                "不能在用户主目录或文件系统根目录初始化工作空间")
        self.path = safe(self.root / NAME)
        self.config = self.path / "workspace.json"
        self.tasks = safe(self.path / "tasks")

    def git_state(self):
        if not self.repository:
            return {"branch": None, "head": None, "changes": [], "linked_worktree": False}
        branch = git(self.root, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip() or None
        head = git(self.root, "rev-parse", "--verify", "HEAD").stdout.strip() or None
        local = git(self.root, "rev-parse", "--absolute-git-dir").stdout.strip()
        common = git(self.root, "rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
        changes = git(self.root, "status", "--porcelain=v1", "--untracked-files=all")
        require(changes.returncode == 0, f"无法读取工作区状态 {changes.stderr.strip()}")
        return {"branch": branch, "head": head, "changes": changes.stdout.splitlines(),
                "linked_worktree": bool(common and local != common)}

    def check_isolation(self):
        if not self.repository:
            return
        tracked = git(self.root, "ls-files", "--", NAME)
        require(tracked.returncode == 0 and not tracked.stdout,
                f"{NAME} 已被 Git 跟踪或无法检查索引，请人工处理")
        visible = git(self.root, "ls-files", "--others", "--exclude-standard", "--", NAME)
        require(visible.returncode == 0 and not visible.stdout,
                f"{NAME} 已有可纳入 Git 的文件，请核对优先级更高的忽略规则")
        for relative in (NAME + "/", f"{NAME}/workspace.json", f"{NAME}/project.md",
                         f"{NAME}/tasks/TASK-0000/task.json"):
            result = git(self.root, "check-ignore", "-q", "--", relative)
            require(result.returncode == 0, f"Git 没有忽略 {relative}，请先修复隔离配置")

    def read_config(self):
        require(self.config.is_file(), f"工作空间尚未初始化 {self.path}")
        data = read_json(self.config)
        require(data.get("project_root") == str(self.root),
                "工作空间登记的根目录不同。请核对克隆、Worktree 或目录迁移")
        return data

    def initialize(self):
        self.check_isolation()
        self.path.mkdir(mode=0o700, exist_ok=True)
        with locked(self.path, ".mutation.lock"):
            if self.config.exists():
                return self.read_config()
            data = {"schema_version": VERSION, "project_root": str(self.root),
                    "workspace_id": uuid.uuid4().hex, "created_at": now()}
            write_json(self.config, data)
            return data

    def task_path(self, task_id):
        require(TASK_ID.fullmatch(task_id), f"无效的任务编号 {task_id}")
        return safe(self.tasks / task_id)

    def task(self, task_id):
        path = self.task_path(task_id) / "task.json"
        require(path.is_file(), f"任务不存在 {task_id}")
        task = read_json(path)
        require(task.get("id") == task_id and isinstance(task.get("revision"), int),
                f"任务身份或版本不一致 {path}")
        return task

    def records(self):
        if not self.tasks.exists():
            return []
        return [self.task(path.name) for path in sorted(self.tasks.iterdir())
                if TASK_ID.fullmatch(path.name) and (safe(path) / "task.json").is_file()]

    def create(self, args):
        config = self.read_config()
        modules = config.get("modules", {})
        new_module = None
        if args.module is None:
            require(args.module_name is None and args.module_path is None,
                    "指定模块名称或目录时须提供 --module")
        elif args.module in modules:
            existing = modules[args.module]
            require(args.module_name is None or args.module_name.strip() == existing["name"],
                    "已登记模块名称不一致，请使用 update-module 修改")
            if args.module_path is not None:
                require(module_paths(args.module_path) == existing["paths"],
                        "已登记模块目录不一致，请使用 update-module 修改")
        else:
            require(args.module_name and args.module_name.strip(),
                    "模块尚未登记，请提供非空 --module-name 或先调用 register-module")
            new_module = {"name": args.module_name.strip(), "paths": module_paths(args.module_path or [])}
        related = list(dict.fromkeys(args.related_module))
        require(all(code in modules and code != args.module for code in related),
                "涉及模块须已登记且不同于主模块")
        dependencies = list(dict.fromkeys(args.depends))
        for dependency in dependencies:
            self.task(dependency)
        self.tasks.mkdir(mode=0o700, exist_ok=True)
        prefix = f"TASK-{args.module}-" if args.module else "TASK-"
        suffix = re.compile(r"[0-9]{3,}" if args.module else r"[0-9]{4,}")
        used = [int(path.name[len(prefix):]) for path in self.tasks.iterdir()
                if path.name.startswith(prefix) and suffix.fullmatch(path.name[len(prefix):])]
        number = max(used, default=0) + 1
        task_id = f"{prefix}{number:04d}"
        template = Path(__file__).resolve().parents[1] / "templates" / "task.json"
        task = read_json(template)
        task.update(id=task_id, title=args.title.strip(), type=args.type,
                    modes=list(dict.fromkeys(args.mode)), dependencies=dependencies,
                    created_at=now(), updated_at=now())
        if args.complexity is not None:
            task["complexity"] = args.complexity
        if args.model_tier is not None:
            task["model_tier"] = args.model_tier
        if args.module or related:
            task["related_modules"] = related
        require(task["title"], "任务标题不能为空")
        task["roles"]["planner"] = args.actor
        path = self.task_path(task_id)
        self.check_target(path / "task.json")
        require(not path.exists(), f"任务目录已存在 {path}")
        original_config = None
        if new_module:
            self.check_target(self.config)
            original_config = safe(self.config).read_bytes()
            config.setdefault("modules", {})[args.module] = new_module
            write_json(self.config, config)
        created = False
        try:
            path.mkdir(mode=0o700)
            created = True
            write_json(path / "task.json", task)
        except (OSError, WorkspaceError):
            try:
                if created:
                    path.rmdir()
            finally:
                if original_config is not None:
                    atomic_write(self.config, original_config)
            raise
        return task

    def migration_analysis(self, config, module, resolutions=None):
        modules = config.get("modules")
        modules = modules if isinstance(modules, dict) else {}
        require(module in modules, f"分类尚未登记 {module}")
        assignments = config.get("task_assignments")
        assignments = assignments if isinstance(assignments, dict) else {}
        resolutions = resolutions or {}
        records = {}
        if self.tasks.exists():
            for path in sorted(self.tasks.iterdir()):
                if TASK_ID.fullmatch(path.name) and (safe(path) / "task.json").is_file():
                    records[path.name] = self.task(path.name)

        def summarize(task_id):
            rec = records.get(task_id)
            if not isinstance(rec, dict):
                return None
            return {
                "id": rec.get("id") or task_id,
                "title": rec.get("title"),
                "status": rec.get("status"),
                "updated_at": rec.get("updated_at"),
            }

        skipped = {"prefixed": 0, "explicit_uncategorized": 0, "other_module": 0, "unclassified": 0}
        selected = []
        for task_id in sorted(records, key=lambda item: (int(item.split("-")[-1]), item)):
            if MODULAR_TASK_ID.fullmatch(task_id):
                skipped["prefixed"] += 1
                continue
            match = UNPREFIXED_TASK_ID.fullmatch(task_id)
            if not match:
                skipped["unclassified"] += 1
                continue
            task = records[task_id]
            source = None
            if task_id in assignments:
                value = assignments[task_id]
                if value is None:
                    skipped["explicit_uncategorized"] += 1
                    continue
                if isinstance(value, str) and value in modules:
                    if value == module:
                        source = "explicit"
                    else:
                        skipped["other_module"] += 1
                        continue
            if source is None:
                best = match_module_by_initial_changes(modules, task.get("execution"))
                if best == module:
                    source = "directory"
                elif best is not None:
                    skipped["other_module"] += 1
                    continue
                else:
                    skipped["unclassified"] += 1
                    continue
            target = f"TASK-{module}-{match.group(1)}"
            selected.append({"from": task_id, "to": target, "directory": target,
                             "sources": [source], "digits": match.group(1)})

        existing = sorted(path.name for path in self.tasks.iterdir()) if self.tasks.exists() else []
        target_pattern = re.compile(r"TASK-" + re.escape(module) + r"-([0-9]+)")
        used_numbers = set()
        for name in existing:
            match = target_pattern.fullmatch(name)
            if match:
                used_numbers.add(int(match.group(1)))
        for item in selected:
            used_numbers.add(int(item["digits"]))
        next_number = max(used_numbers) + 1 if used_numbers else 1

        def alloc_next_id(digits_hint):
            nonlocal next_number
            width = max(4, len(digits_hint))
            while next_number in used_numbers:
                next_number += 1
            used_numbers.add(next_number)
            candidate = f"TASK-{module}-{next_number:0{width}d}"
            next_number += 1
            return candidate

        conflicts = []
        resolved_conflicts = []
        deletions = []
        deleted_ids = set()
        protected_targets = set()
        final_migrations = []
        replacements = {}
        seen_targets = set()

        for item in selected:
            number = int(item["digits"])
            conflict_name = None
            for name in existing:
                match = target_pattern.fullmatch(name)
                if match and int(match.group(1)) == number:
                    conflict_name = name
                    break
            if item["to"] in seen_targets:
                conflicts.append({
                    "from": item["from"],
                    "to": item["to"],
                    "old_id": item["from"],
                    "target_id": item["to"],
                    "reason": "批次内目标编号重复",
                    "source_task": summarize(item["from"]),
                    "target_task": None,
                })
            seen_targets.add(item["to"])
            if conflict_name is None:
                final_migrations.append({**item, "kind": "migrate"})
                replacements[item["from"]] = item["to"]
                continue

            source_summary = summarize(item["from"])
            target_summary = summarize(conflict_name)
            action = resolutions.get(item["from"])
            if action is None:
                conflicts.append({
                    "from": item["from"],
                    "to": item["to"],
                    "old_id": item["from"],
                    "target_id": item["to"],
                    "existing_dir": conflict_name,
                    "reason": f"目标编号或目录已存在 {conflict_name}",
                    "source_task": source_summary,
                    "target_task": target_summary,
                })
                continue

            if action == "renumber_target":
                protected_targets.add(conflict_name)
                existing_digits = target_pattern.fullmatch(conflict_name).group(1)
                new_target_id = alloc_next_id(existing_digits)
                final_migrations.append({
                    "from": conflict_name,
                    "to": new_target_id,
                    "directory": new_target_id,
                    "sources": ["renumber_target"],
                    "kind": "renumber_target",
                })
                final_migrations.append({**item, "kind": "migrate"})
                replacements[conflict_name] = new_target_id
                replacements[item["from"]] = item["to"]
                summary = f"现有目标 {conflict_name} 顺延为 {new_target_id}，历史任务 {item['from']} 迁入 {item['to']}"
            elif action == "renumber_source":
                new_source_id = alloc_next_id(item["digits"])
                final_migrations.append({
                    "from": item["from"],
                    "to": new_source_id,
                    "directory": new_source_id,
                    "sources": item["sources"],
                    "kind": "migrate",
                })
                replacements[item["from"]] = new_source_id
                summary = f"保留现有目标 {conflict_name}，历史任务 {item['from']} 顺延为 {new_source_id}"
            elif action == "skip":
                summary = f"跳过 {item['from']}，双方保持原编号"
            elif action == "delete_source":
                protected_targets.add(conflict_name)
                deletions.append({
                    "id": item["from"],
                    "role": "source",
                    "title": (source_summary or {}).get("title"),
                    "status": (source_summary or {}).get("status"),
                    "reason": f"冲突决策：删除历史任务（以现有目标 {conflict_name} 为准）",
                })
                deleted_ids.add(item["from"])
                summary = f"保留现有目标 {conflict_name}，删除历史任务 {item['from']}（自动备份）"
            elif action == "delete_target":
                protected_targets.add(conflict_name)
                deletions.append({
                    "id": conflict_name,
                    "role": "target",
                    "title": (target_summary or {}).get("title"),
                    "status": (target_summary or {}).get("status"),
                    "reason": f"冲突决策：删除现有目标（以历史任务 {item['from']} 为准）",
                })
                deleted_ids.add(conflict_name)
                final_migrations.append({**item, "kind": "migrate"})
                replacements[item["from"]] = item["to"]
                summary = f"删除现有目标 {conflict_name}（自动备份），历史任务 {item['from']} 迁入 {item['to']}"
            else:
                raise WorkspaceError(f"不支持的冲突处理策略：{action}")

            resolved_conflicts.append({
                "old_id": item["from"],
                "target_id": item["to"],
                "existing_dir": conflict_name,
                "action": action,
                "source_task": source_summary,
                "target_task": target_summary,
                "result_summary": summary,
            })

        task_updates = {}
        reference_report = []
        for task_id in sorted(records):
            if task_id in deleted_ids:
                continue
            updated, changes = rewrite_task_references(records[task_id], replacements, self.path,
                                                       self.tasks / task_id)
            if task_id in replacements:
                updated = dict(updated)
                updated["id"] = replacements[task_id]
                changes = changes + [("id", task_id, replacements[task_id])]
            for kind, old_id, new_id in changes:
                reference_report.append({"file": f"tasks/{task_id}/task.json", "kind": kind,
                                         "old": old_id, "new": new_id})
            if updated != records[task_id]:
                task_updates[task_id] = updated

        markdown_updates = {}
        for path in workspace_markdown_files(self.path):
            relative = path.relative_to(self.path)
            if relative.parts and relative.parts[0] == "migrations":
                continue
            if relative.parts and relative.parts[0] == "tasks" and len(relative.parts) > 1 \
                    and relative.parts[1] in deleted_ids:
                continue
            text = safe(path).read_text(encoding="utf-8")
            updated, events = replace_task_path_tokens_once(text, replacements, self.path, path.parent)
            for kind, old_id, new_id in events:
                reference_report.append({"file": relative.as_posix(), "kind": kind,
                                         "old": old_id, "new": new_id})
            if updated != text:
                markdown_updates[path] = updated

        references = []
        seen = set()
        for change in reference_report:
            key = (change["file"], change["kind"], change["old"], change["new"])
            if key not in seen:
                seen.add(key)
                references.append(change)

        removals = sorted(task_id for task_id in (set(replacements) | deleted_ids) if task_id in assignments)
        affected = set(replacements) | set(replacements.values()) | deleted_ids | protected_targets
        for change in references:
            parts = Path(change["file"]).parts
            if parts and parts[0] == "tasks" and len(parts) > 1 and TASK_ID.fullmatch(parts[1]):
                affected.add(parts[1])

        def is_claimed_or_active(task_id):
            rec = records.get(task_id)
            if not isinstance(rec, dict):
                return False
            if rec.get("status") == "in_progress":
                return True
            execution = rec.get("execution") or {}
            return bool(execution.get("owner") or execution.get("claim"))

        def deletion_fingerprint(item):
            rec = records.get(item["id"])
            return [
                item["id"],
                item["role"],
                rec.get("revision") if isinstance(rec, dict) else None,
                rec.get("updated_at") if isinstance(rec, dict) else None,
                rec.get("title") if isinstance(rec, dict) else None,
                rec.get("status") if isinstance(rec, dict) else None,
            ]

        claimed = sorted(task_id for task_id in affected if is_claimed_or_active(task_id))
        payload = {
            "workspace_id": config.get("workspace_id"),
            "module": module,
            "paths": modules[module].get("paths", []),
            "migrations": [[item["from"], item["to"]] for item in final_migrations],
            "deletions": [deletion_fingerprint(item) for item in deletions],
            "resolutions": sorted(resolutions.items()),
            "references": sorted([(change["file"], change["old"], change["new"]) for change in references]),
            "assignments": removals,
            "conflicts": sorted(item["reason"] for item in conflicts),
        }
        plan_id = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True,
                                            separators=(",", ":")).encode("utf-8")).hexdigest()[:16]
        plan = {
            "workspace": {"root": str(self.root), "workspace_id": config.get("workspace_id")},
            "module": {"code": module, "name": modules[module].get("name"),
                       "paths": modules[module].get("paths", [])},
            "plan_id": plan_id,
            "migrations": [{key: item[key] for key in ("from", "to", "directory", "sources", "kind")}
                           for item in final_migrations],
            "references": references,
            "assignments": removals,
            "conflicts": conflicts,
            "resolved_conflicts": resolved_conflicts,
            "deletions": deletions,
            "skipped": skipped,
            "affected_claimed": claimed,
            "external_note": "仅同步选定工作空间 .ai-workspace 内的引用；本项目之外或其他仓库中的路径需人工核对。",
        }
        return {"plan": plan, "records": records, "task_updates": task_updates,
                "markdown_updates": markdown_updates, "assignments": removals,
                "deleted_ids": deleted_ids}

    def reconcile_migrations(self):
        """崩溃遗留的 pending 批次先按目录、任务身份与备份文件状态定性，部分写入时拒绝误标终态。"""
        root = self.path / "migrations"
        if not root.is_dir():
            return []
        reconciled = []
        for batch in sorted(root.iterdir()):
            manifest = batch / "manifest.json"
            if not batch.is_dir() or batch.is_symlink() or not manifest.is_file():
                continue
            data = read_json(manifest)
            if data.get("status") != "pending":
                continue
            items = data.get("migrations") or []
            deleted = set(data.get("deletions") or [])
            origins = {item.get("from") for item in items if item.get("from")}
            targets = {item.get("to") for item in items if item.get("to")}
            final_gone = (origins | deleted) - targets
            added_targets = targets - origins - deleted

            def task_id_matches(dir_name, expected_id):
                task_file = self.tasks / dir_name / "task.json"
                if not task_file.is_file():
                    return False
                try:
                    return read_json(task_file).get("id") == expected_id
                except (WorkspaceError, OSError, ValueError):
                    return False

            def assignments_removed():
                removed = data.get("assignments") or []
                if not removed:
                    return True
                try:
                    current = self.read_config().get("task_assignments") or {}
                except (WorkspaceError, OSError, ValueError):
                    return False
                return not any(task_id in current for task_id in removed)

            def backed_files_intact():
                for rel in data.get("files") or []:
                    backup_file = batch / "files" / rel
                    current_file = self.path / rel
                    if not backup_file.is_file() or not current_file.is_file():
                        return False
                    if rel == "workspace.json":
                        try:
                            prev = json.loads(backup_file.read_text(encoding="utf-8")).get("task_assignments")
                            curr = json.loads(current_file.read_text(encoding="utf-8")).get("task_assignments")
                            if prev != curr:
                                return False
                        except (OSError, ValueError):
                            return False
                    elif current_file.read_bytes() != backup_file.read_bytes():
                        return False
                return True

            moved = (
                (bool(targets) or bool(deleted))
                and all((self.tasks / name).is_dir() for name in targets)
                and not any((self.tasks / name).exists() for name in final_gone)
                and all(
                    task_id_matches(item["to"], item["to"])
                    for item in items
                    if item.get("from") and item.get("to")
                    and (not (batch / "tasks").is_dir() or (batch / "tasks" / item["from"] / "task.json").is_file())
                )
                and assignments_removed()
            )
            intact = (
                not any((self.tasks / name).is_dir() for name in added_targets)
                and all((self.tasks / name).is_dir() for name in (origins | deleted))
                and all(
                    task_id_matches(name, name)
                    for name in (origins | deleted)
                    if (batch / "tasks" / name / "task.json").is_file()
                )
                and backed_files_intact()
            )
            if moved and not intact:
                data["status"] = "applied"
            elif intact and not moved:
                data["status"] = "rolled_back"
            else:
                raise WorkspaceError(f"迁移批次 {batch.name} 状态不明，请先按 {NAME}/migrations/"
                                     f"{batch.name} 的备份核对再执行")
            data["reconciled_at"] = now()
            write_json(manifest, data)
            reconciled.append(batch.name)
        return reconciled

    def migrate(self, args):
        reconciled = self.reconcile_migrations()
        resolutions = {}
        for raw in getattr(args, "resolution", None) or []:
            require("=" in raw, f"冲突处理参数格式错误：{raw}，应为 <任务编号>=<策略>")
            task_id, action = raw.split("=", 1)
            task_id = task_id.strip()
            action = action.strip()
            require(TASK_ID.fullmatch(task_id), f"冲突处理任务编号不合法：{task_id}")
            require(action in MIGRATION_RESOLUTIONS, f"不支持的冲突处理策略：{action}")
            resolutions[task_id] = action
        config = self.read_config()
        analysis = (self.migration_analysis(config, args.module, resolutions=resolutions)
                    if resolutions else self.migration_analysis(config, args.module))
        plan = analysis["plan"]
        if not args.apply:
            return {"mode": "preview", **plan, "reconciled_batches": reconciled}
        require(args.actor, "--apply 须提供 --actor")
        require(args.expect, "--apply 须提供预览返回的 plan_id")
        require(args.expect == plan["plan_id"], "预览已变化，请重新预览后再执行")
        require(not plan["conflicts"], f"存在 {len(plan['conflicts'])} 个编号或目录冲突，未修改任何数据")
        require(not plan["affected_claimed"],
                "存在执行中的受影响任务，请先协调：" + "、".join(plan["affected_claimed"]))
        if not plan["migrations"] and not plan["deletions"]:
            return {"mode": "applied", **plan, "batch": None, "recovery": None,
                    "reconciled_batches": reconciled}
        batch = (datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + args.module.lower()
                 + "-" + uuid.uuid4().hex[:6])
        batch_dir = self.path / "migrations" / batch
        batch_dir.mkdir(parents=True, exist_ok=True)
        moved_origins = {item["from"] for item in plan["migrations"]}
        deleted_ids = analysis["deleted_ids"]
        touched_dirs = []
        for item in plan["migrations"]:
            if item["from"] not in touched_dirs:
                touched_dirs.append(item["from"])
        for item in plan["deletions"]:
            if item["id"] not in touched_dirs:
                touched_dirs.append(item["id"])

        files_to_backup = []
        for task_id in analysis["task_updates"]:
            if task_id not in moved_origins and task_id not in deleted_ids:
                files_to_backup.append(Path("tasks") / task_id / "task.json")
        for path in analysis["markdown_updates"]:
            relative = path.relative_to(self.path)
            if relative.parts and relative.parts[0] == "tasks" and len(relative.parts) > 1 \
                    and (relative.parts[1] in moved_origins or relative.parts[1] in deleted_ids):
                continue
            files_to_backup.append(relative)
        if analysis["assignments"]:
            files_to_backup.append(Path("workspace.json"))

        manifest = {
            "schema_version": VERSION,
            "workspace_id": config.get("workspace_id"),
            "module": args.module,
            "actor": args.actor,
            "plan_id": plan["plan_id"],
            "created_at": now(),
            "status": "pending",
            "migrations": [{"from": item["from"], "to": item["to"], "kind": item.get("kind", "migrate")}
                           for item in plan["migrations"]],
            "deletions": [item["id"] for item in plan["deletions"]],
            "assignments": list(analysis["assignments"]),
            "directories": [],
            "files": [],
        }
        backed_files = {}
        try:
            for dir_name in touched_dirs:
                destination = batch_dir / "tasks" / dir_name
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(self.task_path(dir_name), destination)
                manifest["directories"].append(dir_name)
            for relative in files_to_backup:
                content = (self.path / relative).read_bytes()
                target = batch_dir / "files" / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                atomic_write(target, content)
                backed_files[relative] = content
                manifest["files"].append(relative.as_posix())
            write_json(batch_dir / "manifest.json", manifest)
        except (WorkspaceError, OSError, ValueError):
            shutil.rmtree(batch_dir, ignore_errors=True)
            raise

        try:
            for task_id, task in analysis["task_updates"].items():
                if task_id in moved_origins or task_id in deleted_ids:
                    continue
                self.check_target(self.task_path(task_id) / "task.json")
                write_json(self.task_path(task_id) / "task.json", task)
            for path, text in analysis["markdown_updates"].items():
                self.check_target(path)
                atomic_write(path, text.encode("utf-8"))
            if analysis["assignments"]:
                self.remove_assignments(analysis["assignments"])

            # 第一阶段：先删除需要被覆盖的目标目录，再顺延现有目标，腾出目标编号位置
            for deletion in plan["deletions"]:
                if deletion["role"] == "target":
                    shutil.rmtree(self.task_path(deletion["id"]))
            for item in plan["migrations"]:
                if item.get("kind") != "renumber_target":
                    continue
                source = self.task_path(item["from"])
                destination = self.task_path(item["to"])
                require(not destination.exists(), f"目标目录已存在 {destination.name}")
                os.rename(source, destination)
                if item["from"] in analysis["task_updates"]:
                    self.check_target(destination / "task.json")
                    write_json(destination / "task.json", analysis["task_updates"][item["from"]])

            # 第二阶段：删除历史源目录，并迁入其余历史任务
            for deletion in plan["deletions"]:
                if deletion["role"] == "source":
                    shutil.rmtree(self.task_path(deletion["id"]))
            for item in plan["migrations"]:
                if item.get("kind") == "renumber_target":
                    continue
                source = self.task_path(item["from"])
                destination = self.task_path(item["to"])
                require(not destination.exists(), f"目标目录已存在 {destination.name}")
                os.rename(source, destination)
                if item["from"] in analysis["task_updates"]:
                    self.check_target(destination / "task.json")
                    write_json(destination / "task.json", analysis["task_updates"][item["from"]])

            manifest["status"] = "applied"
            manifest["applied_at"] = now()
            write_json(batch_dir / "manifest.json", manifest)
        except (WorkspaceError, OSError, ValueError):
            self.restore_migration(batch_dir, plan, manifest, backed_files)
            manifest["status"] = "rolled_back"
            manifest["error"] = "写入失败，已按备份恢复"
            try:
                write_json(batch_dir / "manifest.json", manifest)
            except OSError:
                pass
            raise
        plan["mode"] = "applied"
        plan["batch"] = batch
        plan["recovery"] = f"migrations/{batch}"
        plan["reconciled_batches"] = reconciled
        return plan

    def restore_migration(self, batch_dir, plan, manifest, backed_files):
        backed_dirs = set(manifest["directories"])
        for item in plan["migrations"]:
            if item["from"] not in backed_dirs:
                continue
            new = self.tasks / item["to"]
            if new.exists() and (item["to"] not in backed_dirs or (batch_dir / "tasks" / item["to"]).exists()):
                shutil.rmtree(new)
            old = self.tasks / item["from"]
            if old.exists() and (batch_dir / "tasks" / item["from"]).exists():
                shutil.rmtree(old)
        for dir_name in manifest["directories"]:
            backup = batch_dir / "tasks" / dir_name
            if not backup.exists():
                continue
            target = self.tasks / dir_name
            if target.exists():
                shutil.rmtree(target)
            shutil.copytree(backup, target)
        for relative, content in backed_files.items():
            target = self.path / relative
            if relative.as_posix() == "workspace.json" and target.is_file():
                config = read_json(target)
                previous = json.loads(content.decode("utf-8")).get("task_assignments")
                if isinstance(previous, dict):
                    assignments = dict(config.get("task_assignments") or {})
                    for task_id, value in previous.items():
                        assignments.setdefault(task_id, value)
                    config["task_assignments"] = assignments
                write_json(target, config)
            else:
                atomic_write(target, content)

    def remove_assignments(self, task_ids):
        config = self.read_config()
        assignments = config.get("task_assignments")
        if not isinstance(assignments, dict):
            return
        for task_id in task_ids:
            assignments.pop(task_id, None)
        if not assignments:
            config.pop("task_assignments", None)
        self.check_target(self.config)
        write_json(self.config, config)

    def check_target(self, path):
        safe(path)
        if self.repository:
            result = git(self.root, "check-ignore", "-q", "--", str(path.relative_to(self.root)))
            require(result.returncode == 0, f"Git 没有忽略 {path.relative_to(self.root)}")

    def project_record(self, args, content):
        if args.area == "project":
            require(args.name is None, "project 固定写入 project.md")
            path = self.path / "project.md"
        else:
            require(args.name and re.fullmatch(r"[\w-]+\.md", args.name),
                    "请指定单层 Markdown 文件名")
            path = safe(self.path / args.area) / args.name
        self.check_target(path)
        previous = path.read_bytes() if path.exists() else b""
        # 项目记录只增补，修订时注明哪条旧结论被替代。
        separator = b"\n\n" if previous else b""
        path.parent.mkdir(mode=0o700, exist_ok=True)
        atomic_write(path, previous + separator + content.encode("utf-8"))
        return {"path": str(path)}

    def record(self, task, kind, content):
        if kind in PLAN:
            planning = task["status"] in ("draft", "planning")
            if kind == "checklist" and task["status"] == "in_progress":
                # 执行清单的已确认验收点保持原版，完成情况追加在同一文件。
                planning = True
                previous = safe(self.task_path(task["id"]) / "checklist.md").read_text(encoding="utf-8")
                content = previous.rstrip() + "\n\n" + content
            require(planning, "方案只能在规划阶段修订，先执行 revise")
        if kind == "review":
            require(task["status"] in ("ready_for_review", "changes_requested") or
                    (task["status"] == "planning" and task["type"] == "review"),
                    "当前阶段不能写入审查结论")
        path = self.task_path(task["id"]) / f"{kind}.md"
        self.check_target(path)
        if kind in ("progress", "testing", "review") and path.exists():
            previous = path.read_text(encoding="utf-8")
            content = previous.rstrip() + "\n\n" + content
        atomic_write(path, content.encode("utf-8"))
        task["artifacts"][kind] = path.name
        task["artifact_revisions"][kind] = task["revision"] + 1

    def start(self, task, args):
        require(task["status"] in ("ready_for_execution", "changes_requested", "in_progress"),
                "当前任务状态无法开始执行")
        execution = task["execution"]
        require(execution["owner"] is None, f"任务已有执行者 {execution['owner']}")
        for dependency in task["dependencies"]:
            require(self.task(dependency)["status"] == "completed", f"依赖尚未完成 {dependency}")
        state = self.git_state()
        if state["changes"]:
            require(args.accept_dirty, "工作区已有变更。核对 context 后用 --accept-dirty 认领")
        same_plan = execution["plan_revision"] == task["plan_revision"]
        if same_plan and (execution["branch"], execution["last_head"]) != (state["branch"], state["head"]):
            require(args.accept_git_change, "分支或 HEAD 已变化。核对实际代码和交接记录后再确认")
        if not same_plan:
            # 整改及正常交接沿用最初基线。修订方案后仍须审查已有实现。
            if execution["started_at"] is None:
                execution["base_commit"] = state["head"]
            execution["plan_revision"] = task["plan_revision"]
        execution.update(owner=args.actor, claim=uuid.uuid4().hex, branch=state["branch"],
                         last_head=state["head"], started_at=execution["started_at"] or now(),
                         claimed_at=now(), initial_changes=state["changes"])
        task["roles"]["executor"] = args.actor
        task["status"] = "in_progress"

    def transition(self, task, args):
        status = task["status"]
        target = args.target
        if target == "blocked":
            require(status != "blocked", "任务已阻塞")
            require(args.reason and args.resume_when, "阻塞须记录原因和恢复条件")
            task["blocker"] = {"reason": args.reason, "resume_when": args.resume_when,
                               "previous_status": status}
        elif target == "resume":
            require(status == "blocked" and args.reason, "恢复须说明阻塞如何解除")
            target = task["blocker"]["previous_status"]
            task["blocker"] = None
        elif target == "cancelled":
            require(args.reason, "取消须记录原因")
        else:
            require(target in TRANSITIONS.get(status, ()), f"不允许 {status} → {target}")
            if target == "ready_for_execution":
                require(args.reason, "须记录方案达到可执行条件的依据")
                self.require_records(task, "design", "checklist")
                require(all(task["artifact_revisions"][kind] >= task["plan_after_revision"]
                            for kind in ("design", "checklist")),
                        "修订方案后须重新保存设计和验收清单")
            elif target == "ready_for_review":
                execution = task["execution"]
                require(execution["owner"] and execution["plan_revision"] == task["plan_revision"],
                        "需要按当前方案认领并执行")
                self.require_records(task, "progress", "testing", current_claim=True)
                task["review_after_revision"] = task["revision"] + 1
            elif target in ("completed", "changes_requested"):
                require(args.reason, "须记录审查或验收依据")
                if status == "planning":
                    evidence = {"review": "review", "test": "testing"}.get(task["type"], "analysis")
                    require(task["type"] in DIRECT, "代码任务必须先审查")
                    self.require_records(task, evidence)
                else:
                    self.require_records(task, "review")
                    require(task["artifact_revisions"]["review"] > task["review_after_revision"],
                            "须保存本轮审查证据")
                    require(task["execution"]["plan_revision"] == task["plan_revision"],
                            "执行版本与方案版本不一致")
                    task["roles"]["reviewer"] = args.actor
        task["status"] = target
        if target != "in_progress" or status == "blocked":
            self.release(task)

    def require_records(self, task, *kinds, current_claim=False):
        for kind in kinds:
            path = safe(self.task_path(task["id"]) / f"{kind}.md")
            require(task["artifacts"].get(kind) == path.name and path.is_file(),
                    f"缺少记录 {kind}.md")
            if current_claim:
                require(task["artifact_revisions"][kind] > task["execution"]["claim_revision"],
                        f"须记录本次认领后的 {kind}.md")

    def release(self, task):
        task["execution"].update(owner=None, claim=None, claimed_at=None)

    def mutate_task(self, args, content):
        task = self.task(args.id)
        require(task["revision"] == args.revision,
                f"任务版本已变化，实际为 {task['revision']}，请重新读取")
        require(task["status"] not in TERMINAL, "任务已归档")
        execution = task["execution"]
        before_status = task["status"]
        cmd = args.command
        if cmd != "recover" and execution["owner"]:
            require(args.actor == execution["owner"] and args.claim == execution["claim"],
                    f"任务已由 {execution['owner']} 认领，须使用该次认领凭据")
        elif cmd != "recover":
            require(args.claim is None, "任务没有对应的认领记录，请重新读取")
        if task["status"] == "in_progress" and cmd == "record":
            require(execution["owner"], "继续记录实施前须重新认领任务")
        if cmd in ("recover", "handoff") or (cmd == "advance" and args.target in ("blocked", "resume", "cancelled")):
            task["roles"]["coordinator"] = args.actor
        if cmd == "start":
            self.start(task, args)
            execution["claim_revision"] = task["revision"] + 1
        elif cmd == "record":
            self.record(task, args.kind, content)
        elif cmd == "advance":
            self.transition(task, args)
        elif cmd == "revise":
            require(execution["owner"] is None and args.reason, "修订须释放占用并注明原因")
            require(task["status"] not in ("draft", "planning", "blocked"),
                    "当前阶段可直接完善方案，或须先解除阻塞")
            task["plan_revision"] += 1
            task["plan_after_revision"] = task["revision"] + 1
            task["status"] = "planning"
        elif cmd == "handoff":
            self.record(task, "handoff", content)
            self.release(task)
        elif cmd == "recover":
            require(execution["owner"] and args.claim == execution["claim"] and args.reason,
                    "人工释放须核对原认领凭据并记录原因")
            self.release(task)

        task["revision"] += 1
        task["updated_at"] = now()
        if cmd != "record":
            task["history"].append({"revision": task["revision"], "action": cmd,
                                    "actor": args.actor, "from": before_status, "to": task["status"],
                                    "reason": getattr(args, "reason", None), "at": task["updated_at"]})
        write_json(self.task_path(args.id) / "task.json", task)
        return task

    def update_data(self, args, data):
        task = self.task(args.id)
        require(task["revision"] == args.revision, f"任务版本已变化，实际为 {task['revision']}，请重新读取")
        execution = task["execution"]
        if execution["owner"]:
            require(args.actor == execution["owner"] and args.claim == execution["claim"], "任务已认领，须使用认领者及凭据")
        else:
            require(args.claim is None, "任务没有对应的认领记录，请重新读取")
        changes = {}
        for field, value in data.items():
            if args.command == "backfill-data" and field in task and task[field] not in (None, []):
                continue
            if field == "diagrams" and value == []:
                if field in task:
                    changes[field] = value
            elif field not in task or task[field] != value:
                changes[field] = value
        if args.command == "backfill-data" and not args.apply:
            return {"id": args.id, "revision": task["revision"], "changes": changes}
        if not changes:
            return task
        for field, value in changes.items():
            if field == "diagrams" and value == []:
                task.pop(field, None)
            else:
                task[field] = value
        task["revision"] += 1
        task["updated_at"] = now()
        self.check_target(self.task_path(args.id) / "task.json")
        write_json(self.task_path(args.id) / "task.json", task)
        return task


def parser():
    root = argparse.ArgumentParser(description=__doc__)
    root.add_argument("--project", help="确切的项目根目录，非 Git 项目必须指定")
    sub = root.add_subparsers(dest="command", required=True)
    for cmd in ("init", "context"):
        sub.add_parser(cmd)
    sub.add_parser("list").add_argument("--all", action="store_true")
    listing = sub.choices["list"]
    listing.add_argument("--module", type=module_code)
    listing.add_argument("--involves", type=module_code)
    sub.add_parser("show").add_argument("id")
    sub.add_parser("modules")
    for command in ("register-module", "update-module"):
        module = sub.add_parser(command)
        module.add_argument("code", type=module_code)
        module.add_argument("name")
        module.add_argument("--path", action="append", default=[])
    unlock = sub.add_parser("unlock")
    unlock.add_argument("token", help="锁中所示凭据。零字节锁用 empty")
    create = sub.add_parser("create")
    create.add_argument("title")
    create.add_argument("--type", required=True, choices=KINDS)
    create.add_argument("--mode", required=True, action="append", choices=MODES)
    create.add_argument("--depends", default=[], action="append")
    create.add_argument("--module", type=module_code)
    create.add_argument("--module-name")
    create.add_argument("--module-path", action="append")
    create.add_argument("--related-module", type=module_code, action="append", default=[])
    create.add_argument("--complexity", choices=COMPLEXITIES)
    create.add_argument("--model-tier", choices=MODEL_TIERS)
    create.add_argument("--actor", required=True)
    migrate = sub.add_parser("migrate", help="将历史无前缀任务迁移为分类正式编号；默认只读预览")
    migrate.add_argument("--module", type=module_code, required=True)
    migrate.add_argument("--apply", action="store_true", help="按预览计划写入；默认仅预览")
    migrate.add_argument("--expect", help="预览返回的 plan_id，与实际计划一致才执行")
    migrate.add_argument("--actor", help="执行者标识，--apply 时必填")
    migrate.add_argument("--resolution", action="append", default=[],
                         help="冲突处理策略：<OLD_ID>=<ACTION>，支持 renumber_target/renumber_source/skip/delete_source/delete_target")
    project = sub.add_parser("project-record")
    project.add_argument("area", choices=PROJECT_DOCS)
    project.add_argument("name", nargs="?")
    project.add_argument("--input", required=True)
    for command in ("update-data", "backfill-data"):
        data = sub.add_parser(command, help="维护结构化字段" if command == "update-data" else "预览或补全缺失的结构化字段")
        data.add_argument("id")
        data.add_argument("--revision", type=int, required=True)
        data.add_argument("--actor", required=True)
        data.add_argument("--claim")
        data.add_argument("--input", required=True, help="结构化字段 JSON 文件，或 - 从标准输入读取")
        if command == "backfill-data":
            data.add_argument("--apply", action="store_true", help="写入补全结果；默认仅预览")
    for cmd in ("start", "record", "advance", "revise", "handoff", "recover"):
        task = sub.add_parser(cmd)
        task.add_argument("id")
        task.add_argument("--revision", type=int, required=True)
        task.add_argument("--actor", required=True, help="Agent/会话标识")
        task.add_argument("--claim", help="已有执行占用时提供对应凭据")
        if cmd == "start":
            task.add_argument("--accept-dirty", action="store_true")
            task.add_argument("--accept-git-change", action="store_true")
        if cmd == "record":
            task.add_argument("kind", choices=ARTIFACTS[:-1])
        if cmd in ("record", "handoff"):
            task.add_argument("--input", required=True)
        if cmd in ("advance", "revise", "recover"):
            task.add_argument("--reason", required=cmd != "advance")
        if cmd == "advance":
            task.add_argument("target", choices=("planning", "ready_for_execution", "ready_for_review",
                                                  "changes_requested", "completed", "blocked", "resume",
                                                  "cancelled"))
            task.add_argument("--resume-when")
    return root


def run(args):
    workspace = Workspace(args.project)
    cmd = args.command
    if cmd == "init":
        return workspace.initialize()
    if cmd == "context":
        return {"root": str(workspace.root), "workspace": str(workspace.path),
                "configuration": workspace.read_config() if workspace.config.exists() else None,
                "git": workspace.git_state()}
    if cmd == "unlock":
        path = workspace.path / ".mutation.lock"
        observed = lock_value(path)
        expected = "" if args.token == "empty" else args.token
        require(path.is_file() and observed == expected, "写入锁已变化或不存在")
        path.unlink()
        return {"unlocked": str(path)}
    config = workspace.read_config()
    if cmd == "modules":
        return config.get("modules", {})
    if cmd == "show":
        return workspace.task(args.id)
    if cmd == "list":
        fields = ("id", "title", "status", "revision", "plan_revision", "blocker")
        result = []
        for task in workspace.records():
            parts = task["id"].split("-")
            primary = parts[1] if len(parts) == 3 else None
            related = task.get("related_modules", [])
            if not args.all and task["status"] in TERMINAL:
                continue
            if args.module and primary != args.module:
                continue
            if args.involves and args.involves != primary and args.involves not in related:
                continue
            result.append({**{key: task[key] for key in fields},
                           "complexity": task.get("complexity"),
                           "model_tier": task.get("model_tier"),
                           "owner": task["execution"]["owner"], "primary_module": primary,
                           "related_modules": related, "dependencies": task["dependencies"]})
        result.sort(key=lambda task: (task["primary_module"] or "", int(task["id"].split("-")[-1])))
        return result
    workspace.check_isolation()
    content = input_text(args.input) if hasattr(args, "input") else None
    data = None
    if cmd in ("update-data", "backfill-data"):
        data = validate_data(json.loads(content))
    with locked(workspace.path, ".mutation.lock"):
        if cmd in ("register-module", "update-module"):
            config = workspace.read_config()
            require(args.name.strip(), "模块名称不能为空")
            paths = module_paths(args.path)
            modules = config.setdefault("modules", {})
            if cmd == "register-module":
                require(args.code not in modules, "模块码已登记")
            else:
                require(args.code in modules, "模块码尚未登记")
            modules[args.code] = {"name": args.name.strip(), "paths": paths}
            workspace.check_target(workspace.config)
            write_json(workspace.config, config)
            return modules[args.code]
        if cmd == "migrate":
            return workspace.migrate(args)
        if cmd == "create":
            return workspace.create(args)
        if cmd == "project-record":
            return workspace.project_record(args, content)
        if cmd in ("update-data", "backfill-data"):
            return workspace.update_data(args, data)
        return workspace.mutate_task(args, content)


if __name__ == "__main__":
    try:
        print(json.dumps(run(parser().parse_args()), ensure_ascii=False, indent=2))
    except (WorkspaceError, OSError, ValueError, KeyError) as error:
        print(f"工作空间错误：{error}", file=sys.stderr)
        sys.exit(1)
