#!/usr/bin/env python3
"""安装、更新、卸载和检查跨 Agent 工程协作。"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

REPO = Path(__file__).resolve().parents[1]
NAME = "agent-collaboration"
SOURCE = REPO / "skills" / "engineering" / NAME
sys.dont_write_bytecode = True
sys.path.insert(0, str(SOURCE / "scripts"))
from workspace import VERSION, WorkspaceError, atomic_write, git, locked, require, safe, write_json

MARKER = b"<!-- agent-collaboration:begin -->"
END = b"<!-- agent-collaboration:end -->"
IGNORE = b"/.ai-workspace/"
IGNORE_MARKER = b"# agent-collaboration:begin"
IGNORE_END = b"# agent-collaboration:end"
UPSTREAM = "https://github.com/mattpocock/skills.git"
MANIFEST = ".managed.json"


def data(path):
    safe(path)
    return path.read_bytes() if path.exists() else b""


def digest(content):
    return hashlib.sha256(content).hexdigest()


def checksums(directory):
    result = {}
    for path in sorted(directory.rglob("*")):
        safe(path)
        if path.is_file() and path != directory / MANIFEST:
            result[path.relative_to(directory).as_posix()] = digest(path.read_bytes())
    return result


def content_block(original, start, end):
    if start not in original and end not in original:
        return None
    require(original.count(start) == 1 and original.count(end) == 1, "管理区块标记不完整或重复")
    expression = re.escape(start) + rb"\r?\n[\s\S]*?" + re.escape(end) + rb"\r?\n"
    match = re.search(expression, original)
    require(match is not None, "管理区块格式异常")
    return match


def without_block(original, match, added_separator):
    offset = match.start()
    if added_separator and original[offset-1:offset] == b"\n":
        offset -= 1
    prefix = original[:offset]
    suffix = original[match.end():]
    if prefix and suffix and not prefix.endswith(b"\n") and not suffix.startswith(b"\n"):
        # 后来追加的用户规则仍需与原文件的最后一行分隔。
        prefix += b"\n"
    return prefix + suffix


def replace_config(path, original, updated, backup_dir):
    require(data(path) == original, f"配置已变化，请重新检查 {path}")
    if original == updated:
        return
    if path.exists():
        safe(backup_dir).mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
        backup = backup_dir / f"{path.name}.{stamp}.{uuid.uuid4().hex[:8]}.bak"
        atomic_write(backup, original)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, updated)


def git_ignore_path():
    result = git(REPO, "config", "--global", "--path", "--get", "core.excludesFile")
    if result.returncode == 1:
        result = git(REPO, "config", "--system", "--path", "--get", "core.excludesFile")
    require(result.returncode in (0, 1), "无法读取 Git 用户级忽略配置")
    if result.returncode == 0:
        path = Path(result.stdout.rstrip("\r\n")).expanduser()
        require(path.is_absolute(), "core.excludesFile 为相对路径，请先确认应使用的全局绝对路径")
        return path.resolve()
    xdg = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return (xdg / "git" / "ignore").resolve()


def configure_ignore(remove=False):
    path = git_ignore_path()
    if remove and not path.exists():
        return {"path": str(path), "active": False}
    path.parent.mkdir(parents=True, exist_ok=True)
    with locked(path.parent, f".{path.name}.agent-collaboration.lock"):
        original = data(path)
        existing = content_block(original, IGNORE_MARKER, IGNORE_END)
        if remove:
            if not existing:
                return {"path": str(path), "active": IGNORE in original.splitlines()}
            expected = b"\n".join((IGNORE_MARKER, IGNORE, IGNORE_END, b""))
            require(existing.group() == expected, "忽略区块已经被用户修改")
            updated = without_block(original, existing, added_separator=True)
        else:
            if IGNORE in original.splitlines():
                return {"path": str(path), "active": True}
            require(existing is None, "忽略区块已经被用户修改")
            separator = b"\n" if original else b""
            updated = original + separator + b"\n".join((IGNORE_MARKER, IGNORE, IGNORE_END, b""))
        replace_config(path, original, updated, path.parent / ".agent-collaboration-backups")
    return {"path": str(path), "active": IGNORE in updated.splitlines()}


def config(agent, args):
    codex = Path(args.codex_home or os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser().resolve()
    if agent == "codex":
        root = Path(args.codex_skills or Path.home() / ".agents" / "skills").expanduser().resolve()
        override = codex / "AGENTS.override.md"
        rule = codex / "AGENTS.md"
        if data(override).strip():
            rule = override
        alternates = (root, codex / "skills", Path("/etc/codex/skills"))
        return root, rule, alternates
    workbuddy = Path(args.workbuddy_home or Path.home() / ".workbuddy").expanduser().resolve()
    root = safe(workbuddy / "skills")
    rules = safe(workbuddy / "rules")
    return root, rules / f"{NAME}.md", (root, workbuddy / "skills-marketplace")


def scan_conflicts(roots, target):
    for root in dict.fromkeys(roots):
        if not root.is_dir():
            continue
        # 隐藏目录用于暂存和回滚，不进入 Agent 技能发现。
        for item in root.iterdir():
            if item.name.startswith(".") or item == target or not item.is_dir():
                continue
            entries = [item / "SKILL.md"]
            if not entries[0].is_file() and not item.is_symlink():
                entries = list(item.rglob("SKILL.md"))
            for skill in entries:
                if not skill.is_file():
                    continue
                header = skill.read_text(encoding="utf-8", errors="replace").split("---", 2)
                if len(header) == 3 and re.search(r"(?m)^name:\s*['\"]?agent-collaboration['\"]?\s*$", header[1]):
                    raise WorkspaceError(f"发现同名 Skill {skill}，请确认保留哪个版本")


def pack(destination):
    for path in SOURCE.iterdir():
        if path.name.startswith(".") or path.name == "__pycache__":
            continue
        target = destination / path.name
        if path.is_dir():
            shutil.copytree(path, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        else:
            shutil.copy2(path, target)
    methods = json.loads((REPO / "adapters" / "methods.json").read_text(encoding="utf-8"))
    for method in methods:
        path = REPO / "skills" / method
        target = destination / "methods" / path.name
        shutil.copytree(path, target, ignore=shutil.ignore_patterns("agents", "__pycache__"))
        # 防止递归扫描将配套方法重复注册为独立技能。
        (target / "SKILL.md").rename(target / "METHOD.md")
    shutil.copy2(REPO / "LICENSE", destination / "LICENSE")


def installation(target, agent):
    safe(target)
    require(not target.exists() or target.is_dir(), f"安装路径已被其他文件占用 {target}")
    if not target.exists():
        return None
    path = target / MANIFEST
    require(safe(path).is_file(), f"已有同名 Skill，未发现本安装器清单 {target}")
    record = json.loads(path.read_text(encoding="utf-8"))
    require(record.get("manager") == NAME and record.get("agent") == agent and
            record.get("path") == str(target), f"安装清单身份不符 {target}")
    require(record["files"] == checksums(target), f"安装目录有本地修改，请先备份并核对 {target}")
    return record


def rule_changes(rule, agent, previous, remove):
    original = data(rule)
    desired = (REPO / "adapters" / "global-rules.md").read_bytes()
    rule_existed = previous.get("rule_existed") if previous else rule.exists()
    if agent == "workbuddy":
        require((previous and digest(original) == previous["rule_hash"]) or
                (not previous and not rule.exists()), f"规则已存在或被修改 {rule}")
        replacement = b"" if remove else desired
        return original, replacement, digest(replacement), rule_existed

    found = content_block(original, MARKER, END)
    desired = MARKER + b"\n" + desired + END + b"\n"
    if previous:
        require(found and digest(found.group()) == previous["rule_hash"],
                f"Codex 规则区块已变化 {rule}")
    else:
        require(found is None, f"已有未登记的规则区块 {rule}")
    offset = found.start() if found else len(original)
    suffix = original[found.end():] if found else b""
    if remove:
        updated = without_block(original, found, previous.get("rule_separator"))
        return original, updated, None, rule_existed
    separator = b"\n" if not found and original else b""
    return original, original[:offset] + separator + desired + suffix, digest(desired), rule_existed


def apply_agent(agent, args):
    root, rule, roots = config(agent, args)
    target = root / NAME
    if args.command == "doctor":
        previous = installation(target, agent)
        scan_conflicts(roots, target)
        if previous:
            require(previous["rule"] == str(rule), f"当前生效的规则文件有变化 {rule}")
            rule_changes(rule, agent, previous, False)
            previous = {key: value for key, value in previous.items() if key != "files"}
        return {"agent": agent, "path": str(target), "rule": str(rule), "manifest": previous}
    if args.command == "uninstall" and not target.exists() and not target.is_symlink():
        return {"agent": agent, "已卸载": True}
    require(agent != "workbuddy" or args.workbuddy_home or root.is_dir(),
            "未检测到 WorkBuddy 本地技能目录，请确认客户端或显式指定 --workbuddy-home")
    root.mkdir(parents=True, exist_ok=True)
    remove = args.command == "uninstall"
    with locked(root, f".{NAME}.lock"):
        previous = installation(target, agent)
        if not remove:
            scan_conflicts(roots, target)
        if previous:
            require(previous["rule"] == str(rule), f"当前生效的规则路径变化，请先核对 {previous['rule']}")
        original, updated, rule_hash, rule_existed = rule_changes(rule, agent, previous, remove)
        with tempfile.TemporaryDirectory(prefix=f".{NAME}-", dir=root) as transaction:
            temp = Path(transaction)
            candidate = temp / "new"
            candidate.mkdir()
            if not remove:
                pack(candidate)
                files = checksums(candidate)
                if previous and previous["files"] == files and original == updated:
                    return previous
                commit = git(REPO, "rev-parse", "--verify", "HEAD").stdout.strip()
                record = {"manager": NAME, "agent": agent, "path": str(target),
                          "source": str(REPO), "source_commit": commit,
                          "source_digest": digest(json.dumps(files, sort_keys=True).encode()),
                          "schema_version": VERSION, "method": "copy",
                          "installed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                          "skills": [NAME], "files": files, "rule": str(rule), "rule_hash": rule_hash,
                          "rule_existed": rule_existed,
                          "rule_separator": previous["rule_separator"] if previous else bool(original)}
                write_json(candidate / MANIFEST, record)
            # 先换包，随后应用规则。规则更新失败时恢复原包。
            backup = temp / "previous"
            if previous:
                target.rename(backup)
            try:
                if not remove:
                    candidate.rename(target)
                backup_dir = rule.parent / ".agent-collaboration-backups"
                replace_config(rule, original, updated, backup_dir)
                if remove and not updated and not rule_existed:
                    require(data(rule) == b"", f"规则已变化 {rule}")
                    rule.unlink()
            except (WorkspaceError, OSError):
                if target.exists():
                    target.rename(candidate if not candidate.exists() else temp / "failed")
                if backup.exists():
                    backup.rename(target)
                raise
    if remove:
        return {"agent": agent, "已卸载": True}
    return record


def upstream(fetch):
    configured = git(REPO, "remote", "get-url", "upstream")
    require(configured.returncode == 0 and configured.stdout.strip() == UPSTREAM,
            f"请先在本 Fork 配置 upstream 为 {UPSTREAM}")
    if fetch:
        subprocess.run(["git", "-C", str(REPO), "fetch", "--no-tags", "upstream", "main"], check=True)
    base = git(REPO, "merge-base", "HEAD", "upstream/main").stdout.strip()
    require(base, "找不到共同基线，请先抓取 upstream/main")
    top = git(REPO, "rev-parse", "upstream/main").stdout.strip()
    incoming = git(REPO, "diff", "--name-only", base, top)
    local = git(REPO, "diff", "--name-only", base)
    untracked = git(REPO, "ls-files", "--others", "--exclude-standard")
    for result in (incoming, local, untracked):
        require(result.returncode == 0, "无法比较上游和本地文件")
    overlap = set(incoming.stdout.splitlines()) & set(local.stdout.splitlines() + untracked.stdout.splitlines())
    return {"base": base, "upstream": top, "incoming_paths": incoming.stdout.splitlines(),
            "possible_conflicts": sorted(overlap)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex-home")
    parser.add_argument("--codex-skills")
    parser.add_argument("--workbuddy-home")
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("install", "update", "uninstall", "doctor"):
        sub.add_parser(command).add_argument("--agent", choices=("codex", "workbuddy", "all"), default="all")
    sub.add_parser("git-ignore")
    sub.add_parser("restore-ignore")
    sub.add_parser("sync-upstream").add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    if args.command == "sync-upstream":
        print(json.dumps(upstream(args.fetch), ensure_ascii=False, indent=2))
        return 0
    if args.command in ("git-ignore", "restore-ignore"):
        print(json.dumps(configure_ignore(args.command == "restore-ignore"), ensure_ascii=False, indent=2))
        return 0
    report = []
    issues = False
    agents = ("codex", "workbuddy") if args.agent == "all" else (args.agent,)
    for agent in agents:
        try:
            report.append(apply_agent(agent, args))
        except (WorkspaceError, OSError, ValueError, KeyError) as error:
            report.append({"agent": agent, "error": str(error)})
            issues = True
    if args.command == "doctor":
        path = git_ignore_path()
        report.append({"git_ignore": str(path), "active": IGNORE in data(path).splitlines()})
        manifests = [entry["manifest"] for entry in report if entry.get("manifest")]
        versions = {manifest["schema_version"] for manifest in manifests}
        if len(versions) > 1 or versions and versions != {VERSION}:
            report.append({"error": "安装包与源码的协议版本不一致，请更新对应 Agent"})
            issues = True
        if len({manifest["source_digest"] for manifest in manifests}) > 1:
            report.append({"error": "两个 Agent 使用不同的打包源码快照，请同步更新"})
            issues = True
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(issues)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (WorkspaceError, OSError, ValueError, KeyError, subprocess.CalledProcessError) as error:
        print(f"管理错误：{error}", file=sys.stderr)
        sys.exit(1)
