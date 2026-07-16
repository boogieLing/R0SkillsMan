#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CODEX_DIR="${CODEX_SKILLS_DIR:-$HOME/.codex/skills}"
CLAUDE_DIR="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
WITH_PULL="false"
ALLOW_PARTIAL="false"
BACKUP_ROOT=""
SYNC_COUNT=0
PREFIX=""
declare -a SKILL_DIRS=()
declare -a SOURCE_SKILLS=()
declare -a PULL_REMOTE_CANDIDATES=()

contains_item() {
  local needle="$1"
  shift || true
  local item
  for item in "$@"; do
    if [[ "$item" == "$needle" ]]; then
      return 0
    fi
  done
  return 1
}

get_remote_url() {
  case "$1" in
    github)
      printf '%s' "${R0_REMOTE_URL_GITHUB:-https://github.com/boogieLing/R0SkillsMan.git}"
      ;;
    mirror-a|mirror-a-legacy)
      printf '%s' "${R0_REMOTE_URL_MIRROR_A:-${R0_REMOTE_URL_MIRROR_A_LEGACY:-https://github.com/boogieLing/R0SkillsMan.git}}"
      ;;
    origin)
      printf '%s' "${R0_REMOTE_URL_ORIGIN:-https://github.com/boogieLing/R0SkillsMan.git}"
      ;;
    mirror-b)
      printf '%s' "${R0_REMOTE_URL_MIRROR_B:-https://github.com/boogieLing/R0SkillsMan.git}"
      ;;
    *)
      return 1
      ;;
  esac
}

ensure_repo_remotes() {
  local name url
  for name in github mirror-a-legacy origin mirror-b; do
    url="$(get_remote_url "$name")"
    if git -C "$ROOT_DIR" remote get-url "$name" >/dev/null 2>&1; then
      git -C "$ROOT_DIR" remote set-url "$name" "$url"
    else
      git -C "$ROOT_DIR" remote add "$name" "$url"
    fi
  done
}

current_branch() {
  git -C "$ROOT_DIR" rev-parse --abbrev-ref HEAD
}

update_repo_with_fallback() {
  local branch remote remote_ref
  branch="$(current_branch)"
  if [[ "$branch" == "HEAD" ]]; then
    echo "当前处于 detached HEAD，无法执行 --pull 更新。" >&2
    exit 5
  fi

  ensure_repo_remotes
  PULL_REMOTE_CANDIDATES=(github mirror-a-legacy origin mirror-b)
  for remote in "${PULL_REMOTE_CANDIDATES[@]}"; do
    remote_ref="refs/remotes/$remote/$branch"
    echo "fetch_attempt_remote=$remote"
    if git -C "$ROOT_DIR" fetch --prune "$remote" "+refs/heads/$branch:$remote_ref"; then
      echo "selected_remote=$remote"
      git -C "$ROOT_DIR" merge --ff-only "$remote_ref"
      return
    fi
    echo "fetch_attempt_failed=$remote" >&2
  done

  echo "所有远端 fetch 均失败: ${PULL_REMOTE_CANDIDATES[*]}" >&2
  exit 6
}

usage() {
  cat <<'EOF'
用法:
  sync_skill_links.sh [--pull] [--allow-partial]

说明:
  - 默认仅重建软链接，不执行 git pull
  - --pull: 先按 github -> mirror-a-legacy -> origin -> mirror-b 更新当前分支，再同步软链接
  - 自动探测当前 skill 前缀，例如 r0 / demo / ouo
  - 若检测到当前仓库只包含部分 <prefix>-* skills，脚本会默认阻断，避免把已有链接切到错误来源
  - --allow-partial: 明确允许在部分技能镜像上执行，仅建议在你确认目标行为时使用

可选环境变量:
  CODEX_SKILLS_DIR   覆盖 Codex 目标目录（默认: ~/.codex/skills）
  CLAUDE_SKILLS_DIR  覆盖 Claude 目标目录（默认: ~/.claude/skills）
  R0_REMOTE_URL_GITHUB       覆盖 github 仓库地址
  R0_REMOTE_URL_MIRROR_A        覆盖 mirror-a-legacy 仓库地址
  R0_REMOTE_URL_MIRROR_A_LEGACY  覆盖 mirror-a-legacy 仓库地址
  R0_REMOTE_URL_ORIGIN       覆盖 origin 仓库地址
  R0_REMOTE_URL_MIRROR_B       覆盖 mirror-b 仓库地址
EOF
}

detect_prefix() {
  local contract_file skill_dir

  shopt -s nullglob
  for contract_file in "$ROOT_DIR"/shared/*-core-contract.md; do
    PREFIX="$(basename "$contract_file")"
    PREFIX="${PREFIX%-core-contract.md}"
    if [[ -n "$PREFIX" ]]; then
      return
    fi
  done

  for skill_dir in "$ROOT_DIR"/*-request; do
    [[ -d "$skill_dir" ]] || continue
    PREFIX="$(basename "$skill_dir")"
    PREFIX="${PREFIX%-request}"
    if [[ -n "$PREFIX" ]]; then
      return
    fi
  done

  echo "无法探测当前 skill 前缀: ROOT_DIR=$ROOT_DIR" >&2
  exit 4
}

ensure_link() {
  local src="$1"
  local dst="$2"
  local parent
  local current_target=""
  parent="$(dirname "$dst")"
  mkdir -p "$parent"

  if [[ -L "$dst" ]]; then
    current_target="$(readlink "$dst")"
    if [[ "$current_target" == "$src" ]]; then
      return
    fi
    ln -sfn "$src" "$dst"
    return
  fi

  if [[ -e "$dst" ]]; then
    if [[ -z "$BACKUP_ROOT" ]]; then
      BACKUP_ROOT="$HOME/.skills_link_backup/$(date +%Y%m%d_%H%M%S)"
      mkdir -p "$BACKUP_ROOT"
    fi
    mv "$dst" "$BACKUP_ROOT/$(basename "$dst")"
  fi

  ln -s "$src" "$dst"
}

collect_skill_dirs() {
  local skill_dir
  SKILL_DIRS=()
  SOURCE_SKILLS=()
  for skill_dir in "$ROOT_DIR"/"$PREFIX"-*; do
    [[ -d "$skill_dir" ]] || continue
    SKILL_DIRS+=("$skill_dir")
    SOURCE_SKILLS+=("$(basename "$skill_dir")")
  done
}

count_existing_skill_links() {
  local base_dir="$1"
  [[ -d "$base_dir" ]] || return 0
  find "$base_dir" -maxdepth 1 -mindepth 1 -name "${PREFIX}-*" | wc -l | tr -d ' '
}

count_existing_managed_skill_links() {
  local base_dir="$1"
  local entry skill_name count=0
  [[ -d "$base_dir" ]] || return 0
  while IFS= read -r entry; do
    [[ -n "$entry" ]] || continue
    skill_name="$(basename "$entry")"
    if contains_item "$skill_name" "${SOURCE_SKILLS[@]}"; then
      count=$((count + 1))
    fi
  done < <(find "$base_dir" -maxdepth 1 -mindepth 1 -name "${PREFIX}-*" | sort)
  printf '%s' "$count"
}

assert_safe_source_layout() {
  local current_count="$1"
  local codex_count claude_count codex_total claude_total existing_max

  if [[ "$current_count" -eq 0 ]]; then
    echo "未找到任何 ${PREFIX}-* skill 目录: $ROOT_DIR" >&2
    exit 1
  fi

  if [[ "$ALLOW_PARTIAL" == "true" ]]; then
    return
  fi

  codex_count="$(count_existing_managed_skill_links "$CODEX_DIR")"
  claude_count="$(count_existing_managed_skill_links "$CLAUDE_DIR")"
  codex_total="$(count_existing_skill_links "$CODEX_DIR")"
  claude_total="$(count_existing_skill_links "$CLAUDE_DIR")"
  existing_max="$codex_count"
  if (( claude_count > existing_max )); then
    existing_max="$claude_count"
  fi

  if (( existing_max > current_count )); then
    echo "检测到当前仓库仅含 $current_count 个 ${PREFIX}-* 目录，但目标技能根目录已有更多技能。" >&2
    echo "为避免把现有软链接切到不完整来源，默认停止同步。" >&2
    echo "ROOT_DIR=$ROOT_DIR" >&2
    echo "PREFIX=$PREFIX" >&2
    echo "CODEX_DIR=$CODEX_DIR (managed_count=$codex_count total_prefix_count=$codex_total)" >&2
    echo "CLAUDE_DIR=$CLAUDE_DIR (managed_count=$claude_count total_prefix_count=$claude_total)" >&2
    echo "如确认只想同步当前这部分技能，请显式添加 --allow-partial。" >&2
    exit 2
  fi
}

assert_skill_entrypoints() {
  local skill_dir
  local -a missing=()

  for skill_dir in "${SKILL_DIRS[@]}"; do
    if [[ ! -f "$skill_dir/SKILL.md" ]]; then
      missing+=("$(basename "$skill_dir")")
    fi
  done

  if [[ ${#missing[@]} -gt 0 ]]; then
    echo "以下 ${PREFIX}-* 目录缺少 SKILL.md，停止同步：" >&2
    printf ' - %s\n' "${missing[@]}" >&2
    exit 3
  fi
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --pull)
      WITH_PULL="true"
      shift
      ;;
    --allow-partial)
      ALLOW_PARTIAL="true"
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "未知参数: $1" >&2
      usage
      exit 1
      ;;
  esac
done

if [[ "$WITH_PULL" == "true" ]]; then
  update_repo_with_fallback
fi

detect_prefix
collect_skill_dirs
assert_safe_source_layout "${#SKILL_DIRS[@]}"
assert_skill_entrypoints

for skill_dir in "${SKILL_DIRS[@]}"; do
  skill_name="$(basename "$skill_dir")"

  ensure_link "$skill_dir" "$CODEX_DIR/$skill_name"
  ensure_link "$skill_dir" "$CLAUDE_DIR/$skill_name"
  SYNC_COUNT=$((SYNC_COUNT + 1))
done

echo "同步完成: $SYNC_COUNT 个 skills"
echo "Skill 前缀: $PREFIX"
echo "Codex 目录: $CODEX_DIR"
echo "Claude 目录: $CLAUDE_DIR"
if [[ -n "$BACKUP_ROOT" ]]; then
  echo "备份目录: $BACKUP_ROOT"
fi
