#!/usr/bin/env python3
"""Bidirectional sync for local r0-* skills and shared support directories across configured roots.

Policy:
- Discover skills by directory name prefix + SKILL.md presence.
- When --source-root is provided, prefer matching roots before falling back to latest tree mtime.
- When --label is provided, limit sync and dirty-target preflight to the named skills / auxiliary paths.
- Sync source -> all other roots.
- Apply mode refuses to write into dirty git targets unless --allow-dirty-targets is set.
- Optional prune removes files only when --prune is set.
"""

from __future__ import annotations

import argparse
import filecmp
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set, Tuple

REPO_ROOT = Path(__file__).resolve().parents[2]
CODEX_HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()
CODEX_SKILLS = Path(os.environ.get("CODEX_SKILLS_DIR") or CODEX_HOME / "skills").expanduser()

IGNORE_NAMES = {".DS_Store", "Thumbs.db", "__pycache__"}
AUXILIARY_PATHS = ("shared", "scripts", ".gitignore")


def should_ignore(path: Path) -> bool:
    return path.name in IGNORE_NAMES or path.suffix == ".pyc"


@dataclass
class SyncStats:
    created_files: int = 0
    updated_files: int = 0
    created_dirs: int = 0
    deleted_files: int = 0
    deleted_dirs: int = 0
    target_only_files: int = 0
    target_only_dirs: int = 0

    def merge(self, other: "SyncStats") -> None:
        self.created_files += other.created_files
        self.updated_files += other.updated_files
        self.created_dirs += other.created_dirs
        self.deleted_files += other.deleted_files
        self.deleted_dirs += other.deleted_dirs
        self.target_only_files += other.target_only_files
        self.target_only_dirs += other.target_only_dirs


@dataclass(frozen=True)
class SyncTarget:
    label: str
    source: Path
    target: Path


@dataclass(frozen=True)
class DirtyTargetFinding:
    label: str
    target: Path
    changes: Tuple[str, ...]


@dataclass(frozen=True)
class StaleManagedLinkFinding:
    label: str
    entry: Path
    target: str


def expand_roots(roots: Iterable[str]) -> List[Path]:
    seen: Set[Path] = set()
    out: List[Path] = []
    for root in roots:
        p = Path(root).expanduser().resolve()
        if p in seen:
            continue
        seen.add(p)
        out.append(p)
    return out


def is_skill_dir(path: Path) -> bool:
    return (path / "SKILL.md").is_file()


def discover_skills(roots: List[Path], prefix: str) -> Dict[str, List[Path]]:
    skills: Dict[str, List[Path]] = {}
    for root in roots:
        if not root.exists():
            continue
        for skill_md in root.rglob("SKILL.md"):
            skill_dir = skill_md.parent.resolve()
            skill_name = skill_dir.name
            if not skill_name.startswith(prefix):
                continue
            skills.setdefault(skill_name, []).append(skill_dir)
    # Deduplicate same real paths per skill.
    for name, paths in list(skills.items()):
        uniq = sorted({p for p in paths})
        skills[name] = uniq
    return skills


def discover_auxiliary_labels(roots: List[Path]) -> Set[str]:
    return {
        aux_path
        for aux_path in AUXILIARY_PATHS
        if any((root / aux_path).exists() for root in roots)
    }


def latest_tree_mtime(path: Path) -> float:
    latest = path.stat().st_mtime
    if path.is_file():
        return latest
    for item in path.rglob("*"):
        if should_ignore(item):
            continue
        try:
            latest = max(latest, item.stat().st_mtime)
        except FileNotFoundError:
            continue
    return latest


def path_belongs_to_root(path: Path, root: Path) -> bool:
    resolved_path = path.resolve()
    return resolved_path == root or root in resolved_path.parents


def select_source(paths: List[Path], preferred_roots: List[Path]) -> Tuple[Path, str]:
    for preferred_root in preferred_roots:
        candidates = [path for path in paths if path_belongs_to_root(path, preferred_root)]
        if candidates:
            return max(candidates, key=latest_tree_mtime), f"preferred-root={preferred_root}"
    return max(paths, key=latest_tree_mtime), "latest-mtime"


def should_copy(src: Path, dst: Path) -> bool:
    if not dst.exists():
        return True
    if not dst.is_file():
        return True
    src_stat = src.stat()
    dst_stat = dst.stat()
    if src_stat.st_size != dst_stat.st_size:
        return True
    # Worktrees frequently refresh mtimes without changing content.
    return not filecmp.cmp(src, dst, shallow=False)


def sync_one_skill(source: Path, target: Path, dry_run: bool, prune: bool) -> SyncStats:
    stats = SyncStats()

    if not target.exists():
        stats.created_dirs += 1
        if not dry_run:
            target.mkdir(parents=True, exist_ok=True)

    source_items: Set[Path] = set()

    for src_path in source.rglob("*"):
        if should_ignore(src_path):
            continue
        rel = src_path.relative_to(source)
        source_items.add(rel)
        dst_path = target / rel

        if src_path.is_dir():
            if not dst_path.exists():
                stats.created_dirs += 1
                if not dry_run:
                    dst_path.mkdir(parents=True, exist_ok=True)
            continue

        if src_path.is_file() and should_copy(src_path, dst_path):
            if dst_path.exists():
                stats.updated_files += 1
            else:
                stats.created_files += 1
            if not dry_run:
                dst_path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src_path, dst_path)

    if not prune and target.exists():
        for dst_path in target.rglob("*"):
            if should_ignore(dst_path):
                continue
            rel = dst_path.relative_to(target)
            if rel in source_items:
                continue
            if dst_path.is_file() or dst_path.is_symlink():
                stats.target_only_files += 1
            elif dst_path.is_dir():
                stats.target_only_dirs += 1

    if prune and target.exists():
        # Remove files/dirs not present in source.
        target_items = sorted(
            (p.relative_to(target) for p in target.rglob("*") if not should_ignore(p)),
            key=lambda p: len(p.parts),
            reverse=True,
        )
        for rel in target_items:
            if rel in source_items:
                continue
            dst_path = target / rel
            if dst_path.is_file() or dst_path.is_symlink():
                stats.deleted_files += 1
                if not dry_run:
                    dst_path.unlink(missing_ok=True)
            elif dst_path.is_dir():
                stats.deleted_dirs += 1
                if not dry_run:
                    shutil.rmtree(dst_path, ignore_errors=True)

    return stats


def format_stats(stats: SyncStats) -> str:
    return (
        f"created_dirs={stats.created_dirs}, created_files={stats.created_files}, "
        f"updated_files={stats.updated_files}, deleted_files={stats.deleted_files}, "
        f"deleted_dirs={stats.deleted_dirs}, target_only_files={stats.target_only_files}, "
        f"target_only_dirs={stats.target_only_dirs}"
    )


def collect_stale_managed_links(
    roots: List[Path],
    prefix: str,
    selected_labels: Optional[Set[str]],
) -> List[StaleManagedLinkFinding]:
    findings: List[StaleManagedLinkFinding] = []
    seen_entries: Set[Path] = set()
    for root in roots:
        if not root.exists():
            continue
        for entry in sorted(root.glob(f"{prefix}*")):
            if selected_labels and entry.name not in selected_labels:
                continue
            if not entry.is_symlink() or entry.exists():
                continue
            resolved_entry = entry.resolve(strict=False)
            if resolved_entry in seen_entries:
                continue
            seen_entries.add(resolved_entry)
            findings.append(
                StaleManagedLinkFinding(
                    label=entry.name,
                    entry=entry,
                    target=entry.readlink().as_posix(),
                )
            )
    return findings


def preflight_stale_managed_links(
    roots: List[Path],
    prefix: str,
    selected_labels: Optional[Set[str]],
) -> None:
    findings = collect_stale_managed_links(roots, prefix=prefix, selected_labels=selected_labels)
    if not findings:
        return

    print("Stale managed link preflight:")
    for finding in findings:
        print(f"{finding.label}: entry={finding.entry} -> {finding.target}")
    raise SystemExit("Refusing to sync through broken managed symlinks. Repair or remove the stale links first.")


def detect_git_repo_root(path: Path) -> Optional[Path]:
    probe = path if path.exists() else path.parent
    completed = subprocess.run(
        ["git", "-C", str(probe), "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        return None
    repo_root = completed.stdout.strip()
    return Path(repo_root).resolve() if repo_root else None


def target_local_changes(path: Path) -> List[str]:
    repo_root = detect_git_repo_root(path)
    if repo_root is None or not path.exists():
        return []

    try:
        rel_path = path.resolve().relative_to(repo_root)
    except ValueError:
        return [f"[scope-error] {path} is outside repo root {repo_root}"]

    completed = subprocess.run(
        ["git", "-C", str(repo_root), "status", "--short", "--untracked-files=all", "--", str(rel_path)],
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        message = completed.stderr.strip() or completed.stdout.strip() or "unknown error"
        return [f"[git-status-error] {repo_root}: {message}"]
    return [line for line in completed.stdout.splitlines() if line.strip()]


def build_sync_targets(
    skills: Dict[str, List[Path]],
    roots: List[Path],
    preferred_roots: List[Path],
    selected_labels: Optional[Set[str]],
) -> List[SyncTarget]:
    targets: List[SyncTarget] = []
    for skill_name in sorted(skills):
        copies = skills[skill_name]
        source, _ = select_source(copies, preferred_roots)
        seen_targets: Set[Path] = set()
        for root in roots:
            target = (root / skill_name).resolve()
            if target == source or target in seen_targets:
                continue
            seen_targets.add(target)
            targets.append(SyncTarget(label=skill_name, source=source, target=target))

    for aux_path in AUXILIARY_PATHS:
        if selected_labels and aux_path not in selected_labels:
            continue
        existing = [root / aux_path for root in roots if (root / aux_path).exists()]
        if not existing:
            continue
        source, _ = select_source(existing, preferred_roots)
        seen_targets: Set[Path] = set()
        for target in existing:
            resolved = target.resolve()
            if resolved == source or resolved in seen_targets:
                continue
            seen_targets.add(resolved)
            targets.append(SyncTarget(label=aux_path, source=source, target=resolved))

    return targets


def collect_dirty_targets(targets: List[SyncTarget]) -> List[DirtyTargetFinding]:
    findings: List[DirtyTargetFinding] = []
    for item in targets:
        changes = target_local_changes(item.target)
        if not changes:
            continue
        findings.append(
            DirtyTargetFinding(
                label=item.label,
                target=item.target,
                changes=tuple(changes),
            )
        )
    return findings


def print_dirty_target_findings(findings: List[DirtyTargetFinding], *, dry_run: bool) -> None:
    heading = (
        "Dirty target preflight (informational during dry-run; apply mode will block by default):"
        if dry_run
        else "Detected local changes in sync targets; apply mode would risk overwriting an active worktree:"
    )
    print(heading)
    for finding in findings:
        print(f"{finding.label}: target={finding.target}")
        for line in finding.changes:
            print(f"  {line}")


def preflight_dirty_targets(
    targets: List[SyncTarget], allow_dirty_targets: bool, *, dry_run: bool
) -> None:
    findings = collect_dirty_targets(targets)
    if not findings:
        return

    print_dirty_target_findings(findings, dry_run=dry_run)

    if dry_run:
        return

    if not allow_dirty_targets:
        raise SystemExit("Refusing to sync into dirty targets. Re-run with --allow-dirty-targets only after manual review.")

    print("[WARN] --allow-dirty-targets enabled; continuing despite dirty target paths.")


def sync_auxiliary_path(
    path_name: str,
    roots: List[Path],
    preferred_roots: List[Path],
    dry_run: bool,
    prune: bool,
) -> SyncStats:
    existing = [root / path_name for root in roots if (root / path_name).exists()]
    stats = SyncStats()
    if not existing:
        return stats

    source, source_reason = select_source(existing, preferred_roots)
    print(f"\n[{path_name}] source={source} ({source_reason})")
    seen_targets: Set[Path] = set()
    for target in existing:
        target = target.resolve()
        if target == source or target in seen_targets:
            continue
        seen_targets.add(target)
        if source.is_file():
            delta = SyncStats()
            if should_copy(source, target):
                if target.exists():
                    delta.updated_files += 1
                else:
                    delta.created_files += 1
                if not dry_run:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
        else:
            delta = sync_one_skill(source, target, dry_run=dry_run, prune=prune)
        stats.merge(delta)
        if any(
            [
                delta.created_dirs,
                delta.created_files,
                delta.updated_files,
                delta.deleted_files,
                delta.deleted_dirs,
                delta.target_only_files,
                delta.target_only_dirs,
            ]
        ):
            print(f"  -> {target}: {format_stats(delta)}")
    if not any(
        [
            stats.created_dirs,
            stats.created_files,
            stats.updated_files,
            stats.deleted_files,
            stats.deleted_dirs,
            stats.target_only_files,
            stats.target_only_dirs,
        ]
    ):
        print("  -> no changes")
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync local r0-* skills across roots.")
    parser.add_argument(
        "--roots",
        nargs="+",
        default=[str(CODEX_SKILLS), str(REPO_ROOT)],
        help="Root directories that contain skills.",
    )
    parser.add_argument(
        "--prefix",
        default="r0-",
        help="Skill directory prefix to include (default: r0-).",
    )
    parser.add_argument(
        "--prune",
        action="store_true",
        help="Delete target-side files that do not exist in the selected source copy.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Plan changes without writing files.",
    )
    parser.add_argument(
        "--source-root",
        action="append",
        default=[],
        help="Preferred source root(s), in priority order, before falling back to newest mtime.",
    )
    parser.add_argument(
        "--allow-dirty-targets",
        action="store_true",
        help="Allow syncing into target paths that already have local git changes.",
    )
    parser.add_argument(
        "--label",
        action="append",
        default=[],
        help="Only sync the named skill or auxiliary path label. Repeatable.",
    )
    args = parser.parse_args()

    roots = expand_roots(args.roots)
    preferred_roots = expand_roots(args.source_root)
    for root in roots:
        if not args.dry_run:
            root.mkdir(parents=True, exist_ok=True)

    discovered_skills = discover_skills(roots, args.prefix)
    auxiliary_labels = discover_auxiliary_labels(roots)
    available_labels = set(discovered_skills) | auxiliary_labels
    if not available_labels:
        print("No matching skills or auxiliary paths found.")
        return 0

    selected_labels = set(args.label)
    unknown_labels = sorted(selected_labels - available_labels)
    if unknown_labels:
        print(f"Unknown label(s): {', '.join(unknown_labels)}")
        print(f"Available labels: {', '.join(sorted(available_labels))}")
        return 2

    skills = {
        skill_name: copies
        for skill_name, copies in discovered_skills.items()
        if not selected_labels or skill_name in selected_labels
    }

    overall = SyncStats()
    print(f"Mode: {'dry-run' if args.dry_run else 'apply'}")
    print(f"Roots: {', '.join(str(r) for r in roots)}")
    if preferred_roots:
        print(f"Preferred source roots: {', '.join(str(r) for r in preferred_roots)}")
    print(f"Skills matched: {len(discovered_skills)}")
    if selected_labels:
        print(f"Selected labels: {', '.join(sorted(selected_labels))}")

    preflight_stale_managed_links(roots, prefix=args.prefix, selected_labels=selected_labels or None)

    sync_targets = build_sync_targets(skills, roots, preferred_roots, selected_labels or None)
    preflight_dirty_targets(
        sync_targets,
        allow_dirty_targets=args.allow_dirty_targets,
        dry_run=args.dry_run,
    )

    for skill_name in sorted(skills):
        copies = skills[skill_name]
        source, source_reason = select_source(copies, preferred_roots)
        print(f"\n[{skill_name}] source={source} ({source_reason})")

        per_skill = SyncStats()
        seen_targets: Set[Path] = set()
        for root in roots:
            target = (root / skill_name).resolve()
            if target == source or target in seen_targets:
                continue
            seen_targets.add(target)
            stats = sync_one_skill(source, target, dry_run=args.dry_run, prune=args.prune)
            per_skill.merge(stats)
            if any(
                [
                    stats.created_dirs,
                    stats.created_files,
                    stats.updated_files,
                    stats.deleted_files,
                    stats.deleted_dirs,
                    stats.target_only_files,
                    stats.target_only_dirs,
                ]
            ):
                print(f"  -> {target}: {format_stats(stats)}")

        if not any(
            [
                per_skill.created_dirs,
                per_skill.created_files,
                per_skill.updated_files,
                per_skill.deleted_files,
                per_skill.deleted_dirs,
                per_skill.target_only_files,
                per_skill.target_only_dirs,
            ]
        ):
            print("  -> no changes")

        overall.merge(per_skill)

    for aux_path in sorted(auxiliary_labels):
        if selected_labels and aux_path not in selected_labels:
            continue
        overall.merge(
            sync_auxiliary_path(
                aux_path,
                roots,
                preferred_roots,
                dry_run=args.dry_run,
                prune=args.prune,
            )
        )

    print("\nSummary:")
    print(format_stats(overall))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
