"""Check the public site and GitHub READMEs for maintainer-only content."""

from html import unescape
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"

CHECKS = {
    "仓库发布流程": r"四仓|四端|发布检查|发布预检|远端发布|本仓库|publish-four|sync_all_remotes|mirror-a-legacy|mirror-b|mirror",
    "维护命令": r"R0_SUBMIT_SKILL_DIR|r0push|--source-root|--repo-root|operator-guide",
    "本机路径": r"/(?:Users|Volumes|home)/|\$HOME/|~/\.|\./r0/",
    "分支配置": r"remote\.pushDefault|test\s*(?:->|/)\s*main\s*(?:->|/)\s*master|r0submit/",
    "内部核对记录": r"内容核对[：:]|技能源码\s+[a-f0-9]{7,40}\b|提交号|维护检查次数",
    "维护者说明": r"网站内容维护|何时更新 README|维护原则|部署记录|服务器端的站点目录",
}


def main() -> int:
    errors = 0
    paths = [ROOT / "README.md", DOCS / "README.md", DOCS / "index.html"]
    paths.extend(ROOT.glob("r0-*/references/**/README.md"))
    paths.extend(p for p in (DOCS / "assets/brand").iterdir()
                 if p.suffix in {".json", ".webmanifest", ".svg"})
    for path in paths:
        lines = unescape(path.read_text(encoding="utf-8")).splitlines()
        # The clone instructions use two public installation commands.
        scripts = r"scripts/" if path.name != "README.md" else (
            r"scripts/(?!(?:sync_skill_links|check_skill_links)\.sh\b)"
        )
        for label, pattern in {**CHECKS, "内部脚本": scripts}.items():
            check = re.compile(pattern, re.IGNORECASE)
            for number, line in enumerate(lines, 1):
                if check.search(line):
                    print(f"{path.relative_to(ROOT)}:{number} {label}", file=sys.stderr)
                    errors += 1
    if errors:
        return 1
    print(f"Checked {len(paths)} public files for maintainer-only content.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
