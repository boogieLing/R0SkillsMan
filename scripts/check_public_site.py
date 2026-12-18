"""Check public docs and tracked sources for machine-specific details."""

from html import unescape
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"

CHECKS = {
    "仓库发布流程": r"四仓|四端|发布检查|发布预检|远端发布|本仓库|publish-four|sync_all_remotes|git@[^\s:]+:|--remote-group",
    "维护命令": r"R0_SUBMIT_SKILL_DIR|r0push|--source-root|--repo-root|operator-guide",
    "本机路径": r"/(?:Users|Volumes|home)/|\$HOME/|~/\.|\./r0/",
    "分支配置": r"remote\.pushDefault|test\s*(?:->|/)\s*main\s*(?:->|/)\s*master|r0submit/",
    "内部核对记录": r"内容核对[：:]|技能源码\s+[a-f0-9]{7,40}\b|提交号|维护检查次数",
    "维护者说明": r"网站内容维护|何时更新 README|维护原则|部署记录|服务器端的站点目录",
}

SOURCE_CHECKS = {
    "个人目录": r"/(?:Users|Volumes|home)/[\w.-]+/|[a-z]:[\\/]Users[\\/][\w.-]+[\\/]",
    "固定仓库地址": r"(?:git@|ssh://(?:git@)?)(?!github\.com[:/])[\w.-]+[:/][\w.-]+/"
                    r"|https?://(?!github\.com/)[\w.-]+(?::\d+)?/[\w./-]+\.git\b",
    "个人邮箱": r"\b(?!git@)[\w.+-]+@[\w.-]+\.[a-z]{2,}\b",
    "生成任务标识": r"\bexec-[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}\b",
}


def check_lines(path: Path, text: str, rules: dict[str, str]) -> int:
    errors = 0
    lines = unescape(text).splitlines()
    for label, pattern in rules.items():
        check = re.compile(pattern, re.IGNORECASE)
        for number, line in enumerate(lines, 1):
            if check.search(line):
                # Report locations without echoing potentially private values.
                print(f"{path.relative_to(ROOT)}:{number} {label}", file=sys.stderr)
                errors += 1
    return errors


def main() -> int:
    errors = 0
    paths = [ROOT / "README.md", DOCS / "README.md", DOCS / "index.html"]
    paths.extend(ROOT.glob("r0-*/references/**/README.md"))
    paths.extend(p for p in (DOCS / "assets/brand").iterdir()
                 if p.suffix in {".json", ".webmanifest", ".svg"})
    for path in paths:
        # The clone instructions use two public installation commands.
        scripts = r"scripts/" if path.name != "README.md" else (
            r"scripts/(?!(?:sync_skill_links|check_skill_links)\.sh\b)"
        )
        errors += check_lines(path, path.read_text(encoding="utf-8"), {**CHECKS, "内部脚本": scripts})
    if (ROOT / ".git").exists():
        tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
        count = 0
        for name in tracked.decode().split("\0"):
            path = ROOT / name
            if not name or path.is_symlink() or not path.is_file():
                continue
            data = path.read_bytes()
            if b"\0" in data:
                continue
            errors += check_lines(path, data.decode("utf-8"), SOURCE_CHECKS)
            count += 1
        print(f"Scanned {count} tracked text files.")
    if errors:
        return 1
    print(f"Checked {len(paths)} public files for maintainer-only content.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
