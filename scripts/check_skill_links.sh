#!/usr/bin/env bash

set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CODEX_DIR="${CODEX_SKILLS_DIR:-$HOME/.codex/skills}"
CLAUDE_DIR="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"
PREFIX=""
declare -a SOURCE_SKILLS=()
declare -a SOURCE_SKILL_ENTRY_ISSUES=()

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

  echo "[FAIL] 无法探测当前 skill 前缀: ROOT_DIR=$ROOT_DIR" >&2
  exit 5
}

collect_source_skills() {
  local skill_dir
  SOURCE_SKILLS=()
  SOURCE_SKILL_ENTRY_ISSUES=()
  for skill_dir in "$ROOT_DIR"/"$PREFIX"-*; do
    [[ -d "$skill_dir" ]] || continue
    SOURCE_SKILLS+=("$(basename "$skill_dir")")
    if [[ ! -f "$skill_dir/SKILL.md" ]]; then
      SOURCE_SKILL_ENTRY_ISSUES+=("$(basename "$skill_dir")")
    fi
  done
}

print_list() {
  local title="$1"
  shift
  local -a items=("$@")
  echo "$title"
  if [[ ${#items[@]} -eq 0 ]]; then
    echo "- <none>"
    return
  fi
  printf '%s\n' "${items[@]}" | sed 's/^/- /'
}

inspect_target_dir() {
  local label="$1"
  local base_dir="$2"
  local entry skill_name target issue_count=0
  local -a entries=()
  local -a broken=()
  local -a missing_skill=()
  local -a unexpected=()
  local -a missing_expected=()

  if [[ -d "$base_dir" ]]; then
    while IFS= read -r entry; do
      [[ -n "$entry" ]] || continue
      skill_name="$(basename "$entry")"
      entries+=("$skill_name")
      if ! contains_item "$skill_name" "${SOURCE_SKILLS[@]}"; then
        unexpected+=("$skill_name")
      fi
      if [[ -L "$entry" ]]; then
        target="$(readlink "$entry")"
        if [[ ! -e "$entry" ]]; then
          broken+=("$skill_name -> $target")
          issue_count=$((issue_count + 1))
        fi
      fi
      if [[ -e "$entry" && ! -f "$entry/SKILL.md" ]]; then
        missing_skill+=("$skill_name")
        issue_count=$((issue_count + 1))
      fi
    done < <(find "$base_dir" -maxdepth 1 -mindepth 1 -name "${PREFIX}-*" | sort)
  fi

  for skill_name in "${SOURCE_SKILLS[@]}"; do
    if ! contains_item "$skill_name" "${entries[@]}"; then
      missing_expected+=("$skill_name")
      issue_count=$((issue_count + 1))
    fi
  done

  echo "[$label]"
  echo "dir=$base_dir"
  echo "count=${#entries[@]}"
  if [[ ${#entries[@]} -gt 0 ]]; then
    print_list "entries:" "${entries[@]}"
  else
    print_list "entries:"
  fi
  if [[ ${#broken[@]} -gt 0 ]]; then
    print_list "broken_links:" "${broken[@]}"
  else
    print_list "broken_links:"
  fi
  if [[ ${#missing_skill[@]} -gt 0 ]]; then
    print_list "missing_skill_entry:" "${missing_skill[@]}"
  else
    print_list "missing_skill_entry:"
  fi
  if [[ ${#missing_expected[@]} -gt 0 ]]; then
    print_list "missing_expected_entry:" "${missing_expected[@]}"
  else
    print_list "missing_expected_entry:"
  fi
  if [[ ${#unexpected[@]} -gt 0 ]]; then
    print_list "unexpected_foreign_entry:" "${unexpected[@]}"
  else
    print_list "unexpected_foreign_entry:"
  fi
  echo "issue_count=$issue_count"
  echo

  return "$issue_count"
}

main() {
  local source_count status=0

  detect_prefix
  collect_source_skills
  source_count="${#SOURCE_SKILLS[@]}"

  echo "[source]"
  echo "root_dir=$ROOT_DIR"
  echo "prefix=$PREFIX"
  echo "source_count=$source_count"
  print_list "source_skills:" "${SOURCE_SKILLS[@]}"
  if [[ ${#SOURCE_SKILL_ENTRY_ISSUES[@]} -gt 0 ]]; then
    print_list "missing_source_skill_entry:" "${SOURCE_SKILL_ENTRY_ISSUES[@]}"
  else
    print_list "missing_source_skill_entry:"
  fi
  echo

  if (( source_count == 0 )); then
    echo "[FAIL] 当前仓库未找到任何 ${PREFIX}-* skill 目录。" >&2
    status=1
  fi

  if (( ${#SOURCE_SKILL_ENTRY_ISSUES[@]} > 0 )); then
    echo "[FAIL] 当前来源存在缺少 SKILL.md 的 ${PREFIX}-* 目录。" >&2
    status=4
  fi

  if ! inspect_target_dir "codex" "$CODEX_DIR"; then
    status=3
  fi
  if ! inspect_target_dir "claude" "$CLAUDE_DIR"; then
    status=3
  fi

  if (( status == 0 )); then
    echo "[OK] 未发现来源入口缺失、数量异常或失效软链接。"
  else
    echo "[FAIL] skill 链接校验未通过，exit_code=$status" >&2
  fi
  return "$status"
}

main "$@"
