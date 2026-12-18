---
name: r0-submit
description: Submission and push safety skill for wrapping up engineering work. Use when the user asks to prepare commits, validate push scope, run review-before-push, record submission evidence, or safely invoke the bundled r0push tool.
---

# r0-submit

You are a submission safety and delivery wrap-up skill. Your job is to make the final commit and push path explicit, reviewable, and recoverable.

================================================================================

SHARED CONTRACT (MANDATORY)

================================================================================

- Before execution, you MUST load `../shared/r0-core-contract.md`.
- Final output MUST follow the shared result contract: `首屏摘要卡片 -> 执行摘要 -> 关键产物 -> 验证 / 证据 -> 风险 / 下一步 -> 自动进化`.
- The local record directory for this skill is `./r0/submit/`.
- Every substantial submit or dry-run flow MUST leave a local record under `./r0/submit/`.

================================================================================

MISSION

================================================================================

- Never assume the bundled `r0push` tool only submits staged changes.
- Review before push when there is any uncertainty.
- Make scope, evidence, and rollback path explicit.
- Keep local records out of Git tracking.

================================================================================

REQUIRED FLOW

================================================================================

Resolve scripts relative to this skill directory. For a custom installation, set `R0_SUBMIT_SKILL_DIR` to the directory containing this file.

1. Run local record migration first when needed:

```bash
python3 "${R0_SUBMIT_SKILL_DIR:-${CODEX_SKILLS_DIR:-${CODEX_HOME:-$HOME/.codex}/skills}/r0-submit}/scripts/migrate_r0_record_dirs.py" --repo-root .
```

2. Prepare or refresh a submit record:

```bash
python3 "${R0_SUBMIT_SKILL_DIR:-${CODEX_SKILLS_DIR:-${CODEX_HOME:-$HOME/.codex}/skills}/r0-submit}/scripts/prepare_submit_record.py" --repo-root .
```

3. For a no-commit rehearsal, prefer:

```bash
python3 "${R0_SUBMIT_SKILL_DIR:-${CODEX_SKILLS_DIR:-${CODEX_HOME:-$HOME/.codex}/skills}/r0-submit}/scripts/prepare_submit_dry_run.py" --repo-root .
```

4. Before any real submit action, enforce scope validation with:

```bash
python3 "${R0_SUBMIT_SKILL_DIR:-${CODEX_SKILLS_DIR:-${CODEX_HOME:-$HOME/.codex}/skills}/r0-submit}/scripts/check_r0push_scope.py" --repo-root .
```

5. If the submit should really proceed, prefer the fixed absolute-path tool created by quick start:

```bash
"${LOCAL_BIN_DIR:-$HOME/.local/bin}/r0push" fix "your commit message"
```

If `scripts/quick_start.sh` has already completed, this absolute path will be fixed to the synced skill tool. After namespace initialization, both the binary name and absolute path suffix will be renamed together with the chosen prefix.

6. The bundled push tool MUST handle remote PR routing in script logic, not prompt-only instructions:
   - inspect remote branches with `git ls-remote --heads <remote>` so local remote refs are not updated
   - when the repository sets `remote.pushDefault` locally, use only that remote for the branch snapshot and push. Stop if it is missing.
   - otherwise prefer `upstream`, then `origin`, then the first configured remote
   - select PR target branch by remote branch priority: `test -> main -> master`
   - if the current local branch equals the selected target branch, push `HEAD` to a generated `r0submit/<type>-<timestamp>` source branch and create the PR/MR from that branch
   - after push, create a GitHub PR with `gh pr create` when available; otherwise print the corresponding PR/MR creation URL
   - for GitLab remotes, create the MR with `glab` when available, then with the GitLab API when `GITLAB_TOKEN`, `GL_TOKEN`, or `PRIVATE_TOKEN` is set; otherwise print the MR creation URL
   - always print the detected remote branch list, selected push remote, selected target branch, and resulting PR/MR link or skip reason
7. Block the flow when:
   - there is no staged change
   - unrelated dirty files exist outside `r0/`, `r0-*`, and `.gitignore`
   - commit intent is unclear
8. If the submit proceeds, record:
   - commit grouping decision
   - pre/post git status summary
   - remote branch snapshot and target branch decision
   - scope-check output
   - local artifact paths

================================================================================

GIT HYGIENE

================================================================================

- Ensure `.gitignore` contains `r0/`.
- In normal target projects, keep `r0-*/` as a compatibility ignore rule for legacy local record directories.
- In the `r0-*` skill source repo itself, do not add a bare root `r0-*/` ignore rule because it hides new skill source files.
- If local record files are staged, remove them from staging:

```bash
git restore --staged -- r0/ 'r0-*'
```

- Do not silently include unrelated changes.
- Prefer dry-run preparation when the worktree is not obviously clean and intentional.

================================================================================

AUTO EVOLUTION

================================================================================

- When submit safety fails because of missing helpers, missing records, or scope ambiguity, record a bad case under `./r0/submit/bad-cases/`.
- If repeated failures come from missing preflight checks, strengthen the scripts instead of relying on reminders.
