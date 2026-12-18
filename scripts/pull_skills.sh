#!/usr/bin/env bash
# Shared by quick_start.sh and sync_skill_links.sh when --pull is requested.
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
branch="$(git -C "$root" branch --show-current)"
if [[ -z "$branch" ]]; then
  echo "当前处于 detached HEAD，无法执行 --pull 更新。" >&2
  exit 5
fi

source_url="${R0_REMOTE_URL_GITHUB:-https://github.com/boogieLing/R0SkillsMan.git}"
git -C "$root" fetch -- "$source_url" "refs/heads/$branch"
git -C "$root" merge --ff-only FETCH_HEAD
