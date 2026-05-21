#!/usr/bin/env python3
from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Iterable


SECURITY_PATTERNS = {
    "dangerous_html": re.compile(r"dangerouslySetInnerHTML|innerHTML\s*="),
    "dynamic_eval": re.compile(r"\beval\s*\("),
    "shell_exec": re.compile(r"\bexec\s*\(|os\.system\s*\(|subprocess\.(Popen|call|run)\s*\("),
    "sql_concat": re.compile(r"SELECT.+\+"),
    "path_traversal": re.compile(r"\.\./"),
    "plain_http": re.compile(r"http://[^\s'\"`]+"),
}

STRUCTURAL_SYMBOL_PATTERNS = [
    re.compile(
        r"^\s*(?:export\s+)?(?:(?:async\s+)?function|class|interface|struct|func|fn)\s+([A-Za-z_][\w]*)",
        re.MULTILINE,
    ),
    re.compile(r"^\s*([A-Za-z_][\w-]*)\s*\(\)\s*\{", re.MULTILINE),
    re.compile(r"^\s*(?:const|let|var)\s+([A-Za-z_][\w]*)\s*=\s*(?:async\s*)?\(", re.MULTILINE),
]


@dataclass
class ReviewSymbol:
    name: str
    kind: str
    file: str
    line_start: int
    line_end: int
    complexity: int
    changed: bool = False
    calls: list[str] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    security_hits: list[str] = field(default_factory=list)
    confidence: str = "high"


@dataclass
class FileContext:
    file: str
    parser: str
    language: str
    lines: int
    changed_ranges: list[tuple[int, int]] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)
    symbols: list[ReviewSymbol] = field(default_factory=list)
    security_hits: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def normalize_target(repo_root: Path, target: str) -> str:
    path = Path(target)
    if path.is_absolute():
        try:
            return path.resolve().relative_to(repo_root).as_posix()
        except ValueError:
            return path.as_posix()
    return path.as_posix().lstrip("./")


def run_git_diff_ranges(repo_root: Path, base: str, targets: list[str]) -> dict[str, list[tuple[int, int]]]:
    if not targets:
        return {}
    try:
        result = subprocess.run(
            ["git", "diff", "--unified=0", base, "--", *targets],
            cwd=repo_root,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return {}
    if result.returncode != 0:
        return {}
    return parse_unified_diff_ranges(result.stdout)


def git_untracked_targets(repo_root: Path, targets: list[str]) -> set[str]:
    try:
        result = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard", "--", *targets],
            cwd=repo_root,
            capture_output=True,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return set()
    if result.returncode != 0:
        return set()
    return {line.strip() for line in result.stdout.splitlines() if line.strip()}


def parse_unified_diff_ranges(diff_text: str) -> dict[str, list[tuple[int, int]]]:
    ranges: dict[str, list[tuple[int, int]]] = {}
    current_file: str | None = None
    file_pattern = re.compile(r"^\+\+\+ b/(.+)$")
    hunk_pattern = re.compile(r"^@@ .+? \+(\d+)(?:,(\d+))? @@")
    for line in diff_text.splitlines():
        file_match = file_pattern.match(line)
        if file_match:
            current_file = file_match.group(1)
            continue
        hunk_match = hunk_pattern.match(line)
        if hunk_match and current_file:
            start = int(hunk_match.group(1))
            count = int(hunk_match.group(2) or "1")
            end = start if count == 0 else start + count - 1
            ranges.setdefault(current_file, []).append((start, end))
    return ranges


def overlaps(line_start: int, line_end: int, ranges: Iterable[tuple[int, int]]) -> bool:
    return any(line_start <= end and line_end >= start for start, end in ranges)


def node_complexity(node: ast.AST) -> int:
    branch_types = (
        ast.If,
        ast.For,
        ast.AsyncFor,
        ast.While,
        ast.Try,
        ast.ExceptHandler,
        ast.BoolOp,
        ast.Match,
        ast.IfExp,
    )
    return 1 + sum(isinstance(child, branch_types) for child in ast.walk(node))


def call_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = call_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return None


def import_names(node: ast.AST) -> list[str]:
    if isinstance(node, ast.Import):
        return [alias.name for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        prefix = "." * node.level + (node.module or "")
        return [f"{prefix}.{alias.name}".strip(".") for alias in node.names] or [prefix]
    return []


def scan_security(text: str) -> list[str]:
    return [name for name, pattern in SECURITY_PATTERNS.items() if pattern.search(text)]


def lines_for_node(source_lines: list[str], start: int, end: int) -> str:
    start_index = max(0, start - 1)
    end_index = min(len(source_lines), end)
    return "\n".join(source_lines[start_index:end_index])


def parse_python_file(path: Path, rel: str, text: str, changed_ranges: list[tuple[int, int]]) -> FileContext:
    lines = text.splitlines()
    context = FileContext(
        file=rel,
        parser="python-ast",
        language="python",
        lines=len(lines),
        changed_ranges=changed_ranges,
        security_hits=scan_security(text),
    )
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError as exc:
        context.errors.append(f"SyntaxError:{exc.lineno}:{exc.msg}")
        return context

    file_imports: list[str] = []
    for node in ast.walk(tree):
        file_imports.extend(import_names(node))
    context.imports = sorted(set(item for item in file_imports if item))

    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        line_start = int(getattr(node, "lineno", 1) or 1)
        line_end = int(getattr(node, "end_lineno", line_start) or line_start)
        source = lines_for_node(lines, line_start, line_end)
        calls = sorted(
            set(
                name
                for child in ast.walk(node)
                if isinstance(child, ast.Call)
                for name in [call_name(child.func)]
                if name
            )
        )
        symbol = ReviewSymbol(
            name=node.name,
            kind="class" if isinstance(node, ast.ClassDef) else "function",
            file=rel,
            line_start=line_start,
            line_end=line_end,
            complexity=node_complexity(node),
            changed=overlaps(line_start, line_end, changed_ranges),
            calls=calls,
            imports=context.imports,
            security_hits=scan_security(source),
        )
        context.symbols.append(symbol)
    context.symbols.sort(key=lambda item: (not item.changed, -item.complexity, item.line_start, item.name))
    return context


def language_for(path: Path) -> str:
    return {
        ".js": "javascript",
        ".jsx": "javascript",
        ".ts": "typescript",
        ".tsx": "typescript",
        ".go": "go",
        ".java": "java",
        ".kt": "kotlin",
        ".swift": "swift",
        ".rs": "rust",
        ".sh": "shell",
        ".sql": "sql",
    }.get(path.suffix.lower(), "unknown")


def parse_structural_file(path: Path, rel: str, text: str, changed_ranges: list[tuple[int, int]]) -> FileContext:
    lines = text.splitlines()
    context = FileContext(
        file=rel,
        parser="structural-scan",
        language=language_for(path),
        lines=len(lines),
        changed_ranges=changed_ranges,
        security_hits=scan_security(text),
    )
    seen_symbols: set[tuple[str, int]] = set()
    for pattern in STRUCTURAL_SYMBOL_PATTERNS:
        for match in pattern.finditer(text):
            line_start = text.count("\n", 0, match.start()) + 1
            key = (match.group(1), line_start)
            if key in seen_symbols:
                continue
            seen_symbols.add(key)
            symbol = ReviewSymbol(
                name=match.group(1),
                kind="symbol",
                file=rel,
                line_start=line_start,
                line_end=line_start,
                complexity=1,
                changed=overlaps(line_start, line_start, changed_ranges),
                security_hits=scan_security(lines[line_start - 1] if line_start <= len(lines) else ""),
                confidence="structural",
            )
            context.symbols.append(symbol)
    context.symbols.sort(key=lambda item: (not item.changed, item.line_start, item.name))
    return context


def analyze_file(repo_root: Path, rel: str, ranges: dict[str, list[tuple[int, int]]], untracked: set[str]) -> FileContext:
    path = repo_root / rel
    changed_ranges = ranges.get(rel, [])
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        return FileContext(
            file=rel,
            parser="unreadable",
            language=language_for(path),
            lines=0,
            changed_ranges=changed_ranges,
            errors=[str(exc)],
        )
    if not changed_ranges and rel in untracked:
        changed_ranges = [(1, max(1, len(text.splitlines())))]
    if path.suffix == ".py":
        return parse_python_file(path, rel, text, changed_ranges)
    return parse_structural_file(path, rel, text, changed_ranges)


def summarize(contexts: list[FileContext]) -> dict[str, object]:
    all_symbols = [symbol for context in contexts for symbol in context.symbols]
    changed_symbols = [symbol for symbol in all_symbols if symbol.changed]
    risky_symbols = [
        symbol
        for symbol in all_symbols
        if symbol.security_hits or symbol.complexity >= 8 or (symbol.changed and len(symbol.calls) >= 8)
    ]
    return {
        "file_count": len(contexts),
        "symbol_count": len(all_symbols),
        "changed_symbol_count": len(changed_symbols),
        "security_file_count": sum(1 for context in contexts if context.security_hits),
        "top_changed_symbols": [asdict(symbol) for symbol in changed_symbols[:20]],
        "review_attention": [asdict(symbol) for symbol in sorted(risky_symbols, key=lambda item: (not item.changed, -item.complexity, item.name))[:20]],
    }


def table(rows: Iterable[Iterable[object]], headers: list[str]) -> str:
    output = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    for row in rows:
        output.append("| " + " | ".join(str(cell).replace("\n", " ") for cell in row) + " |")
    return "\n".join(output)


def render_markdown(payload: dict[str, object]) -> str:
    summary = payload["summary"]
    contexts = payload["files"]
    lines = [
        "# r0-review AST context",
        "",
        f"- Files analyzed: `{summary['file_count']}`",
        f"- Symbols found: `{summary['symbol_count']}`",
        f"- Changed symbols: `{summary['changed_symbol_count']}`",
        f"- Files with security signals: `{summary['security_file_count']}`",
        "",
        "## Changed Symbols",
        "",
    ]
    changed = summary["top_changed_symbols"]
    if changed:
        lines.append(table(((item["file"], item["kind"], item["name"], f"{item['line_start']}-{item['line_end']}", item["complexity"], ", ".join(item["security_hits"])) for item in changed), ["File", "Kind", "Name", "Lines", "Complexity", "Security"]))
    else:
        lines.append("- No changed symbols mapped from git diff ranges. For untracked files, review file-level signals below.")

    lines.extend(["", "## Review Attention", ""])
    attention = summary["review_attention"]
    if attention:
        lines.append(table(((item["file"], item["kind"], item["name"], item["changed"], item["complexity"], len(item["calls"]), ", ".join(item["security_hits"])) for item in attention), ["File", "Kind", "Name", "Changed", "Complexity", "Calls", "Security"]))
    else:
        lines.append("- No AST-level attention signals found.")

    lines.extend(["", "## File Signals", ""])
    lines.append(
        table(
            (
                (
                    item["file"],
                    item["parser"],
                    item["language"],
                    item["lines"],
                    len(item["changed_ranges"]),
                    len(item["symbols"]),
                    ", ".join(item["security_hits"]),
                    "; ".join(item["errors"]),
                )
                for item in contexts
            ),
            ["File", "Parser", "Lang", "Lines", "Diff ranges", "Symbols", "Security", "Errors"],
        )
    )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate AST-assisted review context for changed files.")
    parser.add_argument("--out-dir", default="./r0/review/_artifacts/ast")
    parser.add_argument("--base", default="HEAD")
    parser.add_argument("--repo-root", default=".")
    parser.add_argument("--targets", nargs="+", required=True)
    args = parser.parse_args()

    repo_root = Path(args.repo_root).resolve()
    targets = [normalize_target(repo_root, target) for target in args.targets]
    ranges = run_git_diff_ranges(repo_root, args.base, targets)
    untracked = git_untracked_targets(repo_root, targets)
    contexts = [analyze_file(repo_root, str(target), ranges, untracked) for target in targets]
    payload = {
        "schema_version": 1,
        "base": args.base,
        "summary": summarize(contexts),
        "files": [asdict(context) for context in contexts],
    }

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "ast_context.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    (out_dir / "ast_context.md").write_text(render_markdown(payload), encoding="utf-8")
    print(out_dir / "ast_context.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
