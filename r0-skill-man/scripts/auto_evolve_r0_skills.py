#!/usr/bin/env python3
"""Conservative auto-evolution for local r0-* skills.

Scope:
- Discover r0-* skills by folder name + SKILL.md.
- Auto-regenerate agents/openai.yaml when missing or stale.
- Validate each processed skill with quick_validate.py.

This script intentionally avoids high-risk content rewrites.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Set, Tuple

from shared_contract_checks import validate_skill_contract

REPO_ROOT = Path(__file__).resolve().parents[2]
CODEX_HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
CODEX_SKILLS = Path(os.environ.get("CODEX_SKILLS_DIR") or CODEX_HOME / "skills").expanduser()
CREATOR_SCRIPTS = CODEX_SKILLS / ".system" / "skill-creator" / "scripts"
GEN_OPENAI_YAML = CREATOR_SCRIPTS / "generate_openai_yaml.py"
QUICK_VALIDATE = CREATOR_SCRIPTS / "quick_validate.py"
ALLOWED_FRONTMATTER_KEYS = {"name", "description", "license", "allowed-tools", "metadata"}
MAX_SKILL_NAME_LENGTH = 64
VALIDATION_FALLBACK_NOTES: Set[str] = set()


@dataclass
class SkillResult:
    path: Path
    status: str
    reason: str


def expand_roots(roots: Iterable[str]) -> List[Path]:
    seen = set()
    out: List[Path] = []
    for root in roots:
        p = Path(root).expanduser().resolve()
        if p in seen:
            continue
        seen.add(p)
        out.append(p)
    return out


def discover_skills(roots: List[Path], prefix: str) -> List[Path]:
    found = set()
    for root in roots:
        if not root.exists():
            continue
        for skill_md in root.rglob("SKILL.md"):
            skill_dir = skill_md.parent.resolve()
            if skill_dir.name.startswith(prefix):
                found.add(skill_dir)
    return sorted(found)


def clean_scalar(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


def parse_simple_mapping(block: str) -> Dict[str, str]:
    data: Dict[str, str] = {}
    for raw_line in block.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        key, value = line.split(":", 1)
        data[key.strip()] = clean_scalar(value)
    return data


def read_frontmatter(skill_md: Path) -> Dict[str, str]:
    text = skill_md.read_text(encoding="utf-8")
    match = re.match(r"^---\n(.*?)\n---", text, re.DOTALL)
    if not match:
        raise ValueError("SKILL.md 缺少有效 frontmatter")
    data = parse_simple_mapping(match.group(1))
    if not data:
        raise ValueError("frontmatter 不是字典结构")
    return data


def fallback_quick_validate(skill_dir: Path) -> Tuple[bool, str]:
    skill_md = skill_dir / "SKILL.md"
    try:
        frontmatter = read_frontmatter(skill_md)
    except Exception as exc:
        return False, f"frontmatter 校验失败: {exc}"

    unexpected_keys = set(frontmatter.keys()) - ALLOWED_FRONTMATTER_KEYS
    if unexpected_keys:
        allowed = ", ".join(sorted(ALLOWED_FRONTMATTER_KEYS))
        unexpected = ", ".join(sorted(unexpected_keys))
        return (
            False,
            f"Unexpected key(s) in SKILL.md frontmatter: {unexpected}. Allowed properties are: {allowed}",
        )

    if "name" not in frontmatter:
        return False, "Missing 'name' in frontmatter"
    if "description" not in frontmatter:
        return False, "Missing 'description' in frontmatter"

    name = frontmatter.get("name", "")
    if not re.match(r"^[a-z0-9-]+$", name):
        return False, f"Name '{name}' should be hyphen-case (lowercase letters, digits, and hyphens only)"
    if name.startswith("-") or name.endswith("-") or "--" in name:
        return False, f"Name '{name}' cannot start/end with hyphen or contain consecutive hyphens"
    if len(name) > MAX_SKILL_NAME_LENGTH:
        return False, f"Name is too long ({len(name)} characters). Maximum is {MAX_SKILL_NAME_LENGTH} characters."

    description = frontmatter.get("description", "")
    if "<" in description or ">" in description:
        return False, "Description cannot contain angle brackets (< or >)"
    if len(description) > 1024:
        return False, f"Description is too long ({len(description)} characters). Maximum is 1024 characters."

    return True, "Skill is valid! (builtin fallback)"


def should_use_builtin_validator(output: str) -> bool:
    return "ModuleNotFoundError: No module named 'yaml'" in output or 'ModuleNotFoundError: No module named "yaml"' in output


def generate_openai_yaml(skill_dir: Path, skill_name: str, dry_run: bool) -> Tuple[bool, str]:
    default_prompt = f"使用 ${skill_name} 执行当前任务，并按技能规范输出中文结构化结果。"
    cmd = [
        "python3",
        str(GEN_OPENAI_YAML),
        str(skill_dir),
        "--interface",
        f"default_prompt={default_prompt}",
    ]
    if not GEN_OPENAI_YAML.is_file():
        return False, "修复 agents/openai.yaml 需要先安装 skill-creator"
    if dry_run:
        return True, "dry-run: 计划重建 agents/openai.yaml"

    completed = subprocess.run(cmd, capture_output=True, text=True)
    if completed.returncode != 0:
        stderr = completed.stderr.strip() or completed.stdout.strip() or "未知错误"
        return False, f"重建 openai.yaml 失败: {stderr}"
    return True, "已重建 agents/openai.yaml"


def quick_validate(skill_dir: Path) -> Tuple[bool, str]:
    if not QUICK_VALIDATE.is_file():
        VALIDATION_FALLBACK_NOTES.add("未安装 skill-creator，已使用内建 frontmatter 校验")
        return fallback_quick_validate(skill_dir)
    cmd = ["python3", str(QUICK_VALIDATE), str(skill_dir)]
    completed = subprocess.run(cmd, capture_output=True, text=True)
    output = completed.stdout.strip() or completed.stderr.strip() or "无输出"
    if completed.returncode == 0:
        return True, output

    if should_use_builtin_validator(output):
        VALIDATION_FALLBACK_NOTES.add("quick_validate.py 缺少 PyYAML，已回退到内建 frontmatter 校验")
        ok, fallback_output = fallback_quick_validate(skill_dir)
        if ok:
            return True, fallback_output
        return False, f"{fallback_output} [fallback after missing PyYAML]"

    return False, output


def read_openai_interface(openai_yaml: Path) -> Dict[str, str]:
    text = openai_yaml.read_text(encoding="utf-8")
    match = re.search(r"^interface:\n((?:  .*\n?)*)", text, re.MULTILINE)
    if not match:
        return {}
    return parse_simple_mapping(match.group(1))


def openai_yaml_issues(openai_yaml: Path, skill_name: str) -> List[str]:
    if not openai_yaml.exists():
        return ["缺少 agents/openai.yaml"]

    interface = read_openai_interface(openai_yaml)
    issues: List[str] = []

    for field in ("display_name", "short_description", "default_prompt"):
        if not interface.get(field):
            issues.append(f"interface.{field} 缺失")

    default_prompt = interface.get("default_prompt", "")
    if f"${skill_name}" not in default_prompt:
        issues.append("default_prompt 未绑定当前 skill token")

    referenced_tokens = {token for token in re.findall(r"\$(r0-[a-z0-9-]+)", default_prompt)}
    if referenced_tokens and referenced_tokens != {skill_name}:
        issues.append("default_prompt 引用了其他 skill token")

    return issues


def process_skill(skill_dir: Path, dry_run: bool) -> SkillResult:
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.exists():
        return SkillResult(skill_dir, "flagged", "缺少 SKILL.md")

    try:
        frontmatter = read_frontmatter(skill_md)
    except Exception as exc:
        return SkillResult(skill_dir, "flagged", f"frontmatter 解析失败: {exc}")

    fm_name = str(frontmatter.get("name", "")).strip()
    if not fm_name:
        return SkillResult(skill_dir, "flagged", "frontmatter 缺少 name")

    if fm_name != skill_dir.name:
        return SkillResult(
            skill_dir,
            "flagged",
            f"frontmatter.name 与目录名不一致: {fm_name} != {skill_dir.name}",
        )

    path_issues = validate_skill_contract(skill_dir)
    if path_issues:
        return SkillResult(skill_dir, "flagged", "；".join(path_issues))

    openai_yaml = skill_dir / "agents" / "openai.yaml"
    yaml_issues = openai_yaml_issues(openai_yaml, fm_name)
    changed = False
    if yaml_issues:
        ok, msg = generate_openai_yaml(skill_dir, fm_name, dry_run=dry_run)
        if not ok:
            return SkillResult(skill_dir, "flagged", msg)
        changed = True

    valid, msg = quick_validate(skill_dir)
    if not valid:
        return SkillResult(skill_dir, "flagged", f"校验失败: {msg}")

    if changed:
        return SkillResult(skill_dir, "updated", "元数据已自动修复并通过校验")
    return SkillResult(skill_dir, "no_change", "No update required")


def main() -> int:
    parser = argparse.ArgumentParser(description="Conservative auto-evolution for r0-* skills.")
    parser.add_argument(
        "--roots",
        nargs="+",
        default=[str(CODEX_SKILLS), str(Path.home() / ".agents" / "skills"), str(REPO_ROOT)],
        help="Skill roots to scan.",
    )
    parser.add_argument("--prefix", default="r0-", help="Skill folder prefix filter.")
    parser.add_argument("--dry-run", action="store_true", help="Plan only, do not modify files.")
    args = parser.parse_args()

    roots = expand_roots(args.roots)
    skills = discover_skills(roots, args.prefix)

    print("自动进化模式:", "dry-run" if args.dry_run else "apply")
    print("扫描根目录:", ", ".join(str(r) for r in roots))
    print("匹配技能数:", len(skills))

    updated: List[SkillResult] = []
    no_change: List[SkillResult] = []
    flagged: List[SkillResult] = []

    for skill_dir in skills:
        result = process_skill(skill_dir, dry_run=args.dry_run)
        if result.status == "updated":
            updated.append(result)
        elif result.status == "no_change":
            no_change.append(result)
        else:
            flagged.append(result)

    print("\nUpdated Skills:")
    if updated:
        for item in updated:
            print(f"- {item.path}: {item.reason}")
    else:
        print("- None")

    print("\nUnmodified Skills:")
    if no_change:
        for item in no_change:
            print(f"- {item.path}: {item.reason}")
    else:
        print("- None")

    print("\nFlagged Skills:")
    if flagged:
        for item in flagged:
            print(f"- {item.path}: {item.reason}")
    else:
        print("- None")

    print("\nSummary:")
    print(
        f"updated={len(updated)}, no_change={len(no_change)}, flagged={len(flagged)}"
    )
    if VALIDATION_FALLBACK_NOTES:
        print("\nValidation Notes:")
        for note in sorted(VALIDATION_FALLBACK_NOTES):
            print(f"- {note}")
    return 0 if not flagged else 2


if __name__ == "__main__":
    raise SystemExit(main())
