#!/usr/bin/env bash

set -euo pipefail

if [[ -z "${R0_TEMP_RUNNER:-}" ]]; then
  TMP_BASE="${TMPDIR:-/tmp}"
  TMP_BASE="${TMP_BASE%/}"
  ORIG_SCRIPT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")"
  ORIG_ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
  TEMP_RUNNER="$(mktemp "$TMP_BASE/quick_start.XXXXXX")"
  cp "$ORIG_SCRIPT" "$TEMP_RUNNER"
  chmod +x "$TEMP_RUNNER"
  exec env R0_TEMP_RUNNER=1 R0_ROOT_DIR="$ORIG_ROOT_DIR" bash "$TEMP_RUNNER" "$@"
fi

ROOT_DIR="${R0_ROOT_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)}"
CODEX_DIR="${CODEX_SKILLS_DIR:-$HOME/.codex/skills}"
CLAUDE_DIR="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
LOCAL_BIN_DIR="${LOCAL_BIN_DIR:-$HOME/.local/bin}"
ALLOW_PARTIAL="false"
ALLOW_DIRTY="false"
WITH_PULL="false"
DRY_RUN="false"
NAME=""
BACKUP_ROOT=""
SOURCE_SKILL_COUNT=0
declare -a PULL_REMOTE_CANDIDATES=()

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
  quick_start.sh [--name <prefix>] [--pull] [--allow-dirty] [--allow-partial] [--dry-run]

说明:
  - 一次完成命名初始化、r0push 固定、skill 同步与链接校验
  - --pull 会先按 github -> mirror-a-legacy -> origin -> mirror-b 更新当前分支
  - 默认前缀回退链：--name -> git user.name -> git user.email local-part -> ouo
  - 默认会阻断 dirty worktree；如确认要继续，请显式传 --allow-dirty

可选环境变量:
  CODEX_SKILLS_DIR   覆盖 Codex 技能安装目录（默认: ~/.codex/skills）
  CLAUDE_SKILLS_DIR  覆盖 Claude 技能安装目录（默认: ~/.claude/skills）
  LOCAL_BIN_DIR      覆盖 push 工具固定目录（默认: ~/.local/bin）
  R0_REMOTE_URL_GITHUB       覆盖 github 仓库地址
  R0_REMOTE_URL_MIRROR_A        覆盖 mirror-a-legacy 仓库地址
  R0_REMOTE_URL_MIRROR_A_LEGACY  覆盖 mirror-a-legacy 仓库地址
  R0_REMOTE_URL_ORIGIN       覆盖 origin 仓库地址
  R0_REMOTE_URL_MIRROR_B       覆盖 mirror-b 仓库地址
EOF
}

ensure_link() {
  local src="$1"
  local dst="$2"
  local parent current_target=""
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

parse_key() {
  local key="$1"
  local text="$2"
  printf '%s\n' "$text" | sed -n "s/^${key}=//p" | head -n 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --name)
      NAME="${2:-}"
      if [[ -z "$NAME" ]]; then
        echo "缺少 --name 的参数值" >&2
        exit 1
      fi
      shift 2
      ;;
    --pull)
      WITH_PULL="true"
      shift
      ;;
    --allow-dirty)
      ALLOW_DIRTY="true"
      shift
      ;;
    --allow-partial)
      ALLOW_PARTIAL="true"
      shift
      ;;
    --dry-run)
      DRY_RUN="true"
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

declare -a INIT_CMD=("python3" "$ROOT_DIR/scripts/init_skill_namespace.py" "--repo-root" "$ROOT_DIR")
if [[ -n "$NAME" ]]; then
  INIT_CMD+=("--name" "$NAME")
fi
if [[ "$ALLOW_DIRTY" == "true" ]]; then
  INIT_CMD+=("--allow-dirty")
fi
if [[ "$DRY_RUN" == "true" ]]; then
  INIT_CMD+=("--dry-run")
fi

INIT_OUTPUT_FILE="$(mktemp)"
"${INIT_CMD[@]}" >"$INIT_OUTPUT_FILE"
INIT_OUTPUT="$(cat "$INIT_OUTPUT_FILE")"
rm -f "$INIT_OUTPUT_FILE"
printf '%s\n' "$INIT_OUTPUT"

TARGET_PREFIX="$(parse_key "target_prefix" "$INIT_OUTPUT")"
if [[ -z "$TARGET_PREFIX" ]]; then
  echo "未从 init_skill_namespace.py 输出中解析到 target_prefix" >&2
  exit 1
fi

PUSH_TOOL_NAME="${TARGET_PREFIX}push"
SYNCED_PUSH_TOOL="$CODEX_DIR/${TARGET_PREFIX}-submit/scripts/${PUSH_TOOL_NAME}"
PINNED_PUSH_TOOL="$LOCAL_BIN_DIR/${PUSH_TOOL_NAME}"

if [[ "$DRY_RUN" == "true" ]]; then
  echo "planned_codex_dir=$CODEX_DIR"
  echo "planned_claude_dir=$CLAUDE_DIR"
  echo "planned_synced_push_tool=$SYNCED_PUSH_TOOL"
  echo "planned_pinned_push_tool=$PINNED_PUSH_TOOL"
  exit 0
fi

declare -a SYNC_CMD=("bash" "$ROOT_DIR/scripts/sync_skill_links.sh")
if [[ "$ALLOW_PARTIAL" == "true" ]]; then
  SYNC_CMD+=("--allow-partial")
fi
"${SYNC_CMD[@]}"

bash "$ROOT_DIR/scripts/check_skill_links.sh"

SOURCE_SKILL_COUNT="$(find "$ROOT_DIR" -maxdepth 1 -mindepth 1 -type d -name "${TARGET_PREFIX}-*" | wc -l | tr -d ' ')"

if [[ ! -x "$SYNCED_PUSH_TOOL" ]]; then
  echo "未找到可执行 push 工具: $SYNCED_PUSH_TOOL" >&2
  exit 1
fi

ensure_link "$SYNCED_PUSH_TOOL" "$PINNED_PUSH_TOOL"

echo "target_prefix=$TARGET_PREFIX"
echo "pinned_push_tool=$PINNED_PUSH_TOOL"
echo "synced_push_tool=$SYNCED_PUSH_TOOL"
echo "source_skill_count=$SOURCE_SKILL_COUNT"
echo "codex_dir=$CODEX_DIR"
echo "claude_dir=$CLAUDE_DIR"
if [[ -n "$BACKUP_ROOT" ]]; then
  echo "backup_dir=$BACKUP_ROOT"
fi
echo "[OK] quick start completed."
