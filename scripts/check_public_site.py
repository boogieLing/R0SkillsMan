"""Catch maintainer-only content in the public site, including embedded skill data."""

from html import unescape
from pathlib import Path
import re
import sys

DOCS = Path(__file__).resolve().parents[1] / "docs"

CHECKS = {
    "仓库发布流程": r"四仓|四端|发布检查|发布预检|远端发布|本仓库|publish-four|sync_all_remotes|mirror-a-legacy|mirror-b|mirror",
    "维护命令": r"R0_SUBMIT_SKILL_DIR|r0push|scripts/|--source-root|--repo-root|operator-guide",
    "本机路径": r"/(?:Users|Volumes|home)/|\$HOME/|~/\.|\./r0/",
    "分支配置": r"remote\.pushDefault|test\s*(?:->|/)\s*main\s*(?:->|/)\s*master|r0submit/",
    "内部核对记录": r"内容核对[：:]|技能源码\s+[a-f0-9]{7,40}\b|提交号|维护检查次数",
}


def main() -> int:
    errors = 0
    paths = [DOCS / "index.html"]
    paths.extend(p for p in (DOCS / "assets/brand").iterdir()
                 if p.suffix in {".json", ".webmanifest", ".svg"})
    for path in paths:
        lines = unescape(path.read_text(encoding="utf-8")).splitlines()
        for label, pattern in CHECKS.items():
            check = re.compile(pattern, re.IGNORECASE)
            for number, line in enumerate(lines, 1):
                if check.search(line):
                    print(f"{path.relative_to(DOCS)}:{number} {label}", file=sys.stderr)
                    errors += 1
    if errors:
        return 1
    print(f"Checked {len(paths)} public files for maintainer-only content.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
