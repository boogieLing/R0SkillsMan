#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CODEX_DIR="${CODEX_SKILLS_DIR:-$HOME/.codex/skills}"
CLAUDE_DIR="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
PYTHON_BIN="${PYTHON_BIN:-}"
SSH_CONNECT_TIMEOUT="${SSH_CONNECT_TIMEOUT:-10}"
BRANCH=""
ALLOW_PARTIAL_SCOPE="false"
DRY_RUN="false"
declare -a TARGET_REMOTES=()
declare -a TRACKED_SKILLS=()
declare -a SCOPE_BLOCKERS=()
declare -a PREFLIGHT_FAILURES=()

usage() {
  cat <<'EOF'
用法:
  sync_all_remotes.sh [--branch <name>] [--remote-group <name>] [--remote <name>]... [--allow-partial-scope] [--dry-run]

说明:
  - 默认只将当前分支推送到 GitHub，优先使用 github 远端
  - 可通过 --branch 指定分支
  - 可重复使用 --remote，只同步明确指定的远端
  - 旧参数 --remote-group publish-four 现在仅选择 GitHub
  - 默认先做 skill scope 与远端 DNS / transport 连通性预检；若当前仓库只是裁剪/部分来源，会阻断远端同步
  - --allow-partial-scope: 明确允许在 partial skill source 上继续远端同步，仅建议在你确认风险时使用
  - --dry-run: 仅执行分支/skill scope/Git 状态/DNS / transport 预检，不实际 push

示例:
  ./scripts/sync_all_remotes.sh
  ./scripts/sync_all_remotes.sh --branch main
  ./scripts/sync_all_remotes.sh --remote github
  ./scripts/sync_all_remotes.sh --branch main --dry-run
EOF
}

resolve_python_bin() {
  if [[ -n "$PYTHON_BIN" && -x "$PYTHON_BIN" ]]; then
    echo "$PYTHON_BIN"
    return 0
  fi
  if command -v python3 >/dev/null 2>&1; then
    command -v python3
    return 0
  fi
  if command -v python3 >/dev/null 2>&1; then
    command -v python3
    return 0
  fi
  if command -v python >/dev/null 2>&1; then
    command -v python
    return 0
  fi
  echo "未找到可用 Python 解释器。" >&2
  return 1
}

add_target_remote() {
  local remote_name="$1"
  local existing

  if [[ ${#TARGET_REMOTES[@]} -gt 0 ]]; then
    for existing in "${TARGET_REMOTES[@]}"; do
      if [[ "$existing" == "$remote_name" ]]; then
        return 0
      fi
    done
  fi

  TARGET_REMOTES+=("$remote_name")
}

add_github_remote() {
  local name url
  for name in github origin; do
    url="$(git -C "$ROOT_DIR" remote get-url --push --all "$name" 2>/dev/null)" || continue
    # A fresh GitHub clone usually calls its only remote origin.
    if [[ "$url" != *$'\n'* && "$url" =~ ^(git@github\.com:|https://github\.com/|ssh://git@github\.com/)[^/]+/[^/]+/?$ ]]; then
      add_target_remote "$name"
      return
    fi
  done
  echo "未找到仅推送到 GitHub 的远端，请检查 github 或 origin 的推送地址。" >&2
  exit 1
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --branch)
      [[ $# -ge 2 ]] || {
        echo "--branch 缺少参数" >&2
        exit 1
      }
      BRANCH="$2"
      shift 2
      ;;
    --remote-group)
      [[ $# -ge 2 ]] || {
        echo "--remote-group 缺少参数" >&2
        exit 1
      }
      if [[ "$2" != "publish-four" ]]; then
        echo "未知远端组: $2" >&2
        exit 1
      fi
      echo "publish-four 已停用，兼容调用只选择 GitHub。" >&2
      add_github_remote
      shift 2
      ;;
    --remote)
      [[ $# -ge 2 ]] || {
        echo "--remote 缺少参数" >&2
        exit 1
      }
      add_target_remote "$2"
      shift 2
      ;;
    --allow-partial-scope)
      ALLOW_PARTIAL_SCOPE="true"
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

has_tracked_skill() {
  local needle="$1"
  local item
  for item in "${TRACKED_SKILLS[@]}"; do
    if [[ "$item" == "$needle" ]]; then
      return 0
    fi
  done
  return 1
}

collect_tracked_skills() {
  TRACKED_SKILLS=()
  while IFS= read -r skill_name; do
    [[ -n "$skill_name" ]] || continue
    TRACKED_SKILLS+=("$skill_name")
  done < <(git -C "$ROOT_DIR" ls-files 'r0-*' | cut -d/ -f1 | sort -u)
}

inspect_link_scope() {
  local label="$1"
  local base_dir="$2"
  local entry skill_name target

  [[ -d "$base_dir" ]] || return 0

  while IFS= read -r entry; do
    [[ -L "$entry" ]] || continue
    skill_name="$(basename "$entry")"
    target="$(readlink "$entry")"
    [[ "$target" == "$ROOT_DIR/"* ]] || continue

    if ! has_tracked_skill "$skill_name"; then
      if [[ -e "$entry" ]]; then
        SCOPE_BLOCKERS+=("$label: $skill_name -> $target (当前仓库未追踪该 skill)")
      else
        SCOPE_BLOCKERS+=("$label: $skill_name -> $target (失效软链，且当前仓库未追踪该 skill)")
      fi
      continue
    fi

    if [[ ! -e "$entry" ]]; then
      SCOPE_BLOCKERS+=("$label: $skill_name -> $target (当前指向本仓库，但软链已失效)")
    fi
  done < <(find "$base_dir" -maxdepth 1 -mindepth 1 -name 'r0-*' | sort)
}

run_scope_preflight() {
  collect_tracked_skills
  SCOPE_BLOCKERS=()

  if [[ ${#TRACKED_SKILLS[@]} -eq 0 ]]; then
    echo "未找到任何被 Git 追踪的 r0-* skill 目录，停止远端同步。" >&2
    exit 1
  fi

  echo "skill scope preflight:"
  echo "tracked_skills: ${TRACKED_SKILLS[*]}"

  inspect_link_scope "codex" "$CODEX_DIR"
  inspect_link_scope "claude" "$CLAUDE_DIR"

  if [[ ${#SCOPE_BLOCKERS[@]} -gt 0 ]]; then
    echo "检测到当前仓库与本地 skill 根目录的受管范围不一致：" >&2
    printf '%s\n' "${SCOPE_BLOCKERS[@]}" | sed 's/^/- /' >&2
    echo "为避免把 partial skill source 误判成“已全量同步”，默认停止远端同步。" >&2
    if [[ "$ALLOW_PARTIAL_SCOPE" != "true" ]]; then
      echo "如确认只想同步当前仓库已追踪的这部分 skills，请显式添加 --allow-partial-scope。" >&2
      exit 2
    fi
    echo "[WARN] 已显式允许 partial scope，继续执行远端同步。" >&2
  fi
}

ensure_clean_worktree() {
  local status_output
  status_output="$(git -C "$ROOT_DIR" status --short --untracked-files=all)"
  if [[ -n "$status_output" ]]; then
    echo "检测到未提交改动，默认停止远端同步：" >&2
    printf '%s\n' "$status_output" >&2
    echo "请先提交、丢弃或同步这些改动后再执行远端同步。" >&2
    exit 3
  fi
}

ensure_not_behind_upstream() {
  local branch_name="$1"
  local branch_ref upstream ahead behind counts

  branch_ref="refs/heads/$branch_name"
  if ! git -C "$ROOT_DIR" show-ref --verify --quiet "$branch_ref"; then
    echo "[INFO] 本地不存在分支 $branch_name，跳过 behind 检查。"
    return 0
  fi

  upstream="$(git -C "$ROOT_DIR" rev-parse --abbrev-ref --symbolic-full-name "${branch_name}@{upstream}" 2>/dev/null || true)"
  if [[ -z "$upstream" ]]; then
    echo "[INFO] 分支 $branch_name 未配置 upstream，跳过 behind 检查。"
    return 0
  fi

  counts="$(git -C "$ROOT_DIR" rev-list --left-right --count "${upstream}...${branch_ref}" | tr '\t' ' ')"
  read -r behind ahead <<<"$counts"
  if [[ "$behind" -gt 0 ]]; then
    echo "目标分支落后 upstream: branch=$branch_name upstream=$upstream behind=$behind ahead=$ahead" >&2
    echo "请先执行 git pull --ff-only 或完成人工复核后再推送。" >&2
    exit 4
  fi

  echo "[OK] upstream preflight: branch=$branch_name upstream=$upstream ahead=$ahead behind=$behind"
}

ensure_head_matches_branch_ref() {
  local branch_name="$1"
  local branch_ref head_sha branch_sha current_branch

  branch_ref="refs/heads/$branch_name"
  if ! git -C "$ROOT_DIR" show-ref --verify --quiet "$branch_ref"; then
    echo "[INFO] 本地不存在分支 $branch_name，跳过 detached-HEAD 一致性检查。"
    return 0
  fi

  current_branch="$(git -C "$ROOT_DIR" branch --show-current)"
  if [[ -n "$current_branch" && "$current_branch" == "$branch_name" ]]; then
    echo "[OK] branch-ref preflight: HEAD is on $branch_name"
    return 0
  fi

  head_sha="$(git -C "$ROOT_DIR" rev-parse HEAD)"
  branch_sha="$(git -C "$ROOT_DIR" rev-parse "$branch_ref")"
  if [[ "$head_sha" != "$branch_sha" ]]; then
    echo "detached HEAD 与目标分支引用不一致: branch=$branch_name head=$head_sha branch_ref=$branch_sha" >&2
    echo "请先把当前提交落到目标分支，或切换到该分支后再执行远端同步。" >&2
    exit 5
  fi

  echo "[OK] branch-ref preflight: detached HEAD matches $branch_name ($head_sha)"
}

extract_remote_host() {
  local remote_url="$1"
  if [[ "$remote_url" =~ ^(ssh|https?)://([^@/]+@)?([^/:]+)(:[0-9]+)?/.*$ ]]; then
    echo "${BASH_REMATCH[3]}"
    return 0
  fi
  if [[ "$remote_url" =~ ^([^@/]+@)?([^:]+):.+$ ]]; then
    echo "${BASH_REMATCH[2]}"
    return 0
  fi
  return 1
}

check_remote_host_resolution() {
  local remote_name="$1"
  local remote_url="$2"
  local remote_host

  if ! remote_host="$(extract_remote_host "$remote_url")"; then
    echo "[INFO] 跳过 DNS 预检: $remote_name ($remote_url)"
    return 0
  fi

  if ! REMOTE_HOST="$remote_host" "$PYTHON_BIN" - <<'PY'
import os
import socket

host = os.environ["REMOTE_HOST"]
try:
    socket.getaddrinfo(host, None)
except OSError as exc:
    print(exc)
    raise SystemExit(1)
PY
  then
    echo "远端主机不可解析: $remote_name ($remote_host)" >&2
    return 1
  fi

  echo "[OK] remote DNS: $remote_name -> $remote_host"
}

check_remote_transport_access() {
  local remote_name="$1"

  local push_url="$2"
  if ! GIT_SSH_COMMAND="ssh -o BatchMode=yes -o ConnectTimeout=$SSH_CONNECT_TIMEOUT -o ServerAliveInterval=10 -o ServerAliveCountMax=2" \
    git -C "$ROOT_DIR" ls-remote "$push_url" HEAD >/dev/null 2>&1; then
    echo "远端传输预检失败: $remote_name (无法完成 git ls-remote HEAD)" >&2
    return 1
  fi

  echo "[OK] remote transport: $remote_name"
}

resolve_branch_name() {
  local current_branch

  current_branch="$(git -C "$ROOT_DIR" branch --show-current)"
  if [[ -n "$current_branch" ]]; then
    echo "$current_branch"
    return 0
  fi

  current_branch="$(git -C "$ROOT_DIR" for-each-ref --points-at HEAD refs/heads --format='%(refname:short)' | head -n 1)"
  if [[ -n "$current_branch" ]]; then
    echo "$current_branch"
    return 0
  fi

  return 1
}

if ! git -C "$ROOT_DIR" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "当前目录不是 Git 仓库: $ROOT_DIR" >&2
  exit 1
fi

PYTHON_BIN="$(resolve_python_bin)"

if [[ -z "$BRANCH" ]]; then
  BRANCH="$(resolve_branch_name || true)"
fi

if [[ -z "$BRANCH" ]]; then
  echo "无法识别当前分支，请使用 --branch 指定。" >&2
  exit 1
fi

if [[ ${#TARGET_REMOTES[@]} -eq 0 ]]; then
  add_github_remote
fi

run_scope_preflight
ensure_clean_worktree
ensure_not_behind_upstream "$BRANCH"
ensure_head_matches_branch_ref "$BRANCH"

echo "准备同步分支: $BRANCH"
echo "目标远端: ${TARGET_REMOTES[*]}"
echo "模式: $([[ "$DRY_RUN" == "true" ]] && echo dry-run || echo apply)"

for remote_name in "${TARGET_REMOTES[@]}"; do
  remote_url=""
  if ! git -C "$ROOT_DIR" remote get-url "$remote_name" >/dev/null 2>&1; then
    PREFLIGHT_FAILURES+=("$remote_name: 远端不存在")
    continue
  fi
  remote_url="$(git -C "$ROOT_DIR" remote get-url --push "$remote_name")"
  if ! check_remote_host_resolution "$remote_name" "$remote_url"; then
    PREFLIGHT_FAILURES+=("$remote_name: DNS 预检失败")
    continue
  fi
  if ! check_remote_transport_access "$remote_name" "$remote_url"; then
    PREFLIGHT_FAILURES+=("$remote_name: 传输预检失败")
    continue
  fi

  if [[ "$DRY_RUN" == "true" ]]; then
    echo "[DRY-RUN] git -C '$ROOT_DIR' push '$remote_name' '$BRANCH'"
  fi
done

if [[ ${#PREFLIGHT_FAILURES[@]} -gt 0 ]]; then
  echo "远端同步预检失败：" >&2
  printf '%s\n' "${PREFLIGHT_FAILURES[@]}" | sed 's/^/- /' >&2
  exit 6
fi

if [[ "$DRY_RUN" != "true" ]]; then
  for remote_name in "${TARGET_REMOTES[@]}"; do
    echo "推送到远端: $remote_name"
    GIT_SSH_COMMAND="ssh -o BatchMode=yes -o ConnectTimeout=$SSH_CONNECT_TIMEOUT" \
      git -C "$ROOT_DIR" push "$remote_name" "$BRANCH"
  done
fi

if [[ "$DRY_RUN" == "true" ]]; then
  echo "全部远端同步预检完成。"
else
  echo "全部远端同步完成。"
fi
