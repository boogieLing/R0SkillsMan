#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
from typing import Any


def load_artifact(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise SystemExit(f"[ERROR] graph artifact not found: {path}")
    return json.loads(path.read_text(encoding="utf-8"))


def compact_node(node: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": node.get("id"),
        "kind": node.get("kind"),
        "name": node.get("name"),
        "qualified_name": node.get("qualified_name"),
        "file_path": node.get("file_path"),
        "line_start": node.get("line_start"),
        "line_end": node.get("line_end"),
        "provenance": node.get("provenance"),
        "confidence": node.get("confidence"),
    }


def limit_rows(rows: list[Any], limit: int) -> list[Any]:
    return rows[: max(0, limit)]


def find_node(nodes: list[dict[str, Any]], needle: str) -> dict[str, Any] | None:
    lowered = needle.lower()
    for node in nodes:
        if needle in {str(node.get("id")), str(node.get("qualified_name")), str(node.get("file_path"))}:
            return node
    for node in nodes:
        if lowered == str(node.get("name", "")).lower():
            return node
    for node in nodes:
        haystack = " ".join(str(node.get(key, "")) for key in ("id", "name", "qualified_name", "file_path")).lower()
        if lowered in haystack:
            return node
    return None


def find_all_symbols(nodes: list[dict[str, Any]], needle: str) -> list[dict[str, Any]]:
    lowered = needle.lower()
    exact = [
        node
        for node in nodes
        if str(node.get("kind")) not in {"file", "export", "external", "unresolved_internal"}
        and lowered
        in {
            str(node.get("id", "")).lower(),
            str(node.get("qualified_name", "")).lower(),
            str(node.get("name", "")).lower(),
        }
    ]
    if exact:
        return exact
    matches = []
    for node in nodes:
        if str(node.get("kind")) in {"file", "export", "external", "unresolved_internal"}:
            continue
        haystack = " ".join(str(node.get(key, "")) for key in ("id", "name", "qualified_name", "file_path")).lower()
        if lowered in haystack:
            matches.append(node)
    return matches


def command_files(artifact: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    files = artifact.get("files", {}).get("flat", [])
    if args.path:
        files = [item for item in files if str(item.get("path", "")).startswith(args.path)]
    if args.language:
        files = [item for item in files if item.get("language") == args.language]
    return {"files": limit_rows(files, args.limit), "count": len(files), "budget": artifact.get("query_surface", {}).get("budget")}


def diagnostics(artifact: dict[str, Any]) -> dict[str, Any]:
    return artifact.get("roadmap_diagnostics", {})


def file_diagnostic_context(artifact: dict[str, Any], file_path: str) -> dict[str, Any]:
    diag = diagnostics(artifact)
    cluster = None
    for item in diag.get("architecture_clusters", []):
        files = []
        files.extend(item.get("hotspots", []) or [])
        files.extend(item.get("entry_candidates", []) or [])
        if file_path in files:
            cluster = item
            break
    scc = None
    for item in diag.get("strongly_connected_components", []):
        if file_path in (item.get("files") or []):
            scc = item
            break
    dag_layer = None
    for item in diag.get("dag_layers", []):
        for component in item.get("sample_components", []) or []:
            if file_path in component:
                dag_layer = item
                break
        if dag_layer:
            break
    centrality = {}
    for key, rows in (diag.get("centrality") or {}).items():
        hit = next((row for row in rows if row.get("path") == file_path), None)
        if hit:
            centrality[key] = hit
    hotspots = []
    for item in diag.get("directory_hotspots", []):
        path = str(item.get("path", ""))
        if path and (file_path == path or file_path.startswith(path.rstrip("/") + "/")):
            hotspots.append(item)
    return {
        "cluster": cluster,
        "scc": scc,
        "dag_layer": dag_layer,
        "centrality": centrality,
        "directory_hotspots": hotspots[:3],
    }


def module_diagnostic_context(artifact: dict[str, Any], path_prefix: str) -> dict[str, Any]:
    diag = diagnostics(artifact)
    clusters = [
        item
        for item in diag.get("architecture_clusters", [])
        if any(str(path).startswith(path_prefix) for path in (item.get("hotspots", []) or []) + (item.get("entry_candidates", []) or []))
    ]
    cycles = [
        item
        for item in diag.get("strongly_connected_components", [])
        if any(str(path).startswith(path_prefix) for path in item.get("files", []) or [])
    ]
    centrality = {
        key: [row for row in rows if str(row.get("path", "")).startswith(path_prefix)]
        for key, rows in (diag.get("centrality") or {}).items()
    }
    hotspots = [
        item
        for item in diag.get("directory_hotspots", [])
        if str(item.get("path", "")).startswith(path_prefix) or path_prefix.startswith(str(item.get("path", "")).rstrip("/") + "/")
    ]
    return {
        "clusters": clusters[:5],
        "cycles": cycles[:5],
        "centrality": {key: rows[:5] for key, rows in centrality.items() if rows},
        "directory_hotspots": hotspots[:5],
    }


def command_architecture(artifact: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    diag = diagnostics(artifact)
    return {
        "summary": diag.get("summary", {}),
        "top_clusters": limit_rows(diag.get("architecture_clusters", []), args.limit),
        "cycles": limit_rows([item for item in diag.get("strongly_connected_components", []) if item.get("size", 0) > 1], args.limit),
        "dag_layers": limit_rows(diag.get("dag_layers", []), args.limit),
        "centrality": {
            key: limit_rows(rows, args.limit)
            for key, rows in (diag.get("centrality") or {}).items()
        },
        "directory_hotspots": limit_rows(diag.get("directory_hotspots", []), args.limit),
        "diagnostic_model": diag.get("diagnostic_model", []),
    }


def command_clusters(artifact: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    rows = diagnostics(artifact).get("architecture_clusters", [])
    if args.layer:
        rows = [row for row in rows if args.layer in str(row.get("layers", ""))]
    return {"clusters": limit_rows(rows, args.limit), "count": len(rows)}


def command_cycles(artifact: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    rows = [item for item in diagnostics(artifact).get("strongly_connected_components", []) if item.get("size", 0) > 1]
    return {"cycles": limit_rows(rows, args.limit), "count": len(rows)}


def command_layers(artifact: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    rows = diagnostics(artifact).get("dag_layers", [])
    return {"dag_layers": limit_rows(rows, args.limit), "count": len(rows)}


def command_hotspots(artifact: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    rows = diagnostics(artifact).get("directory_hotspots", [])
    if args.path:
        rows = [row for row in rows if str(row.get("path", "")).startswith(args.path) or args.path.startswith(str(row.get("path", "")).rstrip("/") + "/")]
    return {"directory_hotspots": limit_rows(rows, args.limit), "count": len(rows)}


def command_module(artifact: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    files = artifact.get("files", {}).get("flat", [])
    module_files = [item for item in files if str(item.get("path", "")).startswith(args.path)]
    nodes = [node for node in artifact.get("nodes", []) if str(node.get("file_path", "")).startswith(args.path)]
    edges = [
        edge
        for edge in artifact.get("edges", [])
        if any(str(edge.get(side, "")).startswith(("file:" + args.path, "function:" + args.path, "class:" + args.path, "method:" + args.path)) for side in ("source", "target"))
    ]
    return {
        "path": args.path,
        "files": limit_rows(module_files, args.limit),
        "symbols": limit_rows([compact_node(node) for node in nodes if node.get("kind") != "file"], args.limit),
        "edges": limit_rows(edges, args.limit),
        "diagnostics": module_diagnostic_context(artifact, args.path),
        "file_count": len(module_files),
        "symbol_count": len(nodes),
        "edge_count": len(edges),
    }


def command_search(artifact: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    query = args.query.lower()
    nodes = artifact.get("nodes", [])
    matches = []
    for node in nodes:
        haystack = " ".join(str(node.get(key, "")) for key in ("name", "qualified_name", "file_path", "kind")).lower()
        if query in haystack:
            matches.append(compact_node(node))
    return {"matches": limit_rows(matches, args.limit), "count": len(matches)}


def command_node(artifact: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    nodes = artifact.get("nodes", [])
    node = find_node(nodes, args.query)
    if not node:
        return {"error": f"node not found: {args.query}"}
    incoming = [edge for edge in artifact.get("edges", []) if edge.get("target") == node.get("id")]
    outgoing = [edge for edge in artifact.get("edges", []) if edge.get("source") == node.get("id")]
    return {
        "node": node,
        "incoming": limit_rows(incoming, args.limit),
        "outgoing": limit_rows(outgoing, args.limit),
        "incoming_count": len(incoming),
        "outgoing_count": len(outgoing),
    }


def edge_maps(artifact: dict[str, Any]) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    outgoing: dict[str, list[dict[str, Any]]] = defaultdict(list)
    incoming: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for edge in artifact.get("edges", []):
        outgoing[str(edge.get("source"))].append(edge)
        incoming[str(edge.get("target"))].append(edge)
    return outgoing, incoming


def edge_key(edge: dict[str, Any]) -> str:
    return f"{edge.get('source')}->{edge.get('target')}:{edge.get('kind')}:{edge.get('line')}"


def command_neighbors(artifact: dict[str, Any], args: argparse.Namespace, direction: str) -> dict[str, Any]:
    nodes = artifact.get("nodes", [])
    node_by_id = {node.get("id"): node for node in nodes}
    node = find_node(nodes, args.query)
    if not node:
        return {"error": f"node not found: {args.query}"}
    outgoing, incoming = edge_maps(artifact)
    source_edges = outgoing.get(str(node.get("id")), []) if direction == "out" else incoming.get(str(node.get("id")), [])
    rows = []
    for edge in source_edges:
        other_id = edge.get("target") if direction == "out" else edge.get("source")
        rows.append({"edge": edge, "node": compact_node(node_by_id.get(other_id, {"id": other_id}))})
    return {"node": compact_node(node), "neighbors": limit_rows(rows, args.limit), "count": len(rows)}


def command_callers(artifact: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    nodes = artifact.get("nodes", [])
    node_by_id = {node.get("id"): node for node in nodes}
    matches = find_all_symbols(nodes, args.symbol)
    if not matches:
        return {"error": f"symbol not found: {args.symbol}", "matches": []}
    _outgoing, incoming = edge_maps(artifact)
    kinds = {"calls", "references", "imports"}
    seen_edges: set[str] = set()
    rows = []
    for match in matches:
        for edge in incoming.get(str(match.get("id")), []):
            if edge.get("kind") not in kinds:
                continue
            key = edge_key(edge)
            if key in seen_edges:
                continue
            seen_edges.add(key)
            rows.append({"edge": edge, "node": compact_node(node_by_id.get(edge.get("source"), {"id": edge.get("source")}))})
    return {"matches": [compact_node(node) for node in matches], "callers": limit_rows(rows, args.limit), "count": len(rows)}


def command_callees(artifact: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    nodes = artifact.get("nodes", [])
    node_by_id = {node.get("id"): node for node in nodes}
    matches = find_all_symbols(nodes, args.symbol)
    if not matches:
        return {"error": f"symbol not found: {args.symbol}", "matches": []}
    outgoing, _incoming = edge_maps(artifact)
    kinds = {"calls", "references", "imports"}
    seen_edges: set[str] = set()
    rows = []
    for match in matches:
        for edge in outgoing.get(str(match.get("id")), []):
            if edge.get("kind") not in kinds:
                continue
            key = edge_key(edge)
            if key in seen_edges:
                continue
            seen_edges.add(key)
            rows.append({"edge": edge, "node": compact_node(node_by_id.get(edge.get("target"), {"id": edge.get("target")}))})
    return {"matches": [compact_node(node) for node in matches], "callees": limit_rows(rows, args.limit), "count": len(rows)}


def command_impact(artifact: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    nodes = artifact.get("nodes", [])
    node_by_id = {str(node.get("id")): node for node in nodes}
    matches = find_all_symbols(nodes, args.symbol)
    if not matches:
        return {"error": f"symbol not found: {args.symbol}", "matches": []}
    outgoing, incoming = edge_maps(artifact)
    container_kinds = {"class", "interface", "struct", "trait", "protocol", "module", "enum"}
    impacted_nodes: dict[str, dict[str, Any]] = {}
    impacted_edges: dict[str, dict[str, Any]] = {}
    visited: set[str] = set()

    def visit(node_id: str, depth: int) -> None:
        if depth > args.depth or node_id in visited:
            return
        visited.add(node_id)
        node = node_by_id.get(node_id)
        if node:
            impacted_nodes[node_id] = node
            if node.get("kind") in container_kinds:
                for edge in outgoing.get(node_id, []):
                    if edge.get("kind") != "contains":
                        continue
                    impacted_edges[edge_key(edge)] = edge
                    visit(str(edge.get("target")), depth)
        if depth >= args.depth:
            return
        for edge in incoming.get(node_id, []):
            impacted_edges[edge_key(edge)] = edge
            visit(str(edge.get("source")), depth + 1)

    for match in matches:
        visit(str(match.get("id")), 0)

    by_file: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for node in impacted_nodes.values():
        by_file[str(node.get("file_path", ""))].append(compact_node(node))
    architecture_context = {
        file_path: file_diagnostic_context(artifact, file_path)
        for file_path in sorted(path for path in by_file if path)
    }
    return {
        "matches": [compact_node(node) for node in matches],
        "depth": args.depth,
        "nodes": limit_rows([compact_node(node) for node in impacted_nodes.values()], args.limit),
        "edges": limit_rows(list(impacted_edges.values()), args.limit),
        "by_file": {file_path: rows for file_path, rows in sorted(by_file.items())},
        "architecture_context": architecture_context,
        "node_count": len(impacted_nodes),
        "edge_count": len(impacted_edges),
    }


def command_exports(artifact: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    nodes = artifact.get("nodes", [])
    exports = [node for node in nodes if node.get("kind") == "export"]
    if args.path:
        exports = [node for node in exports if str(node.get("file_path", "")).startswith(args.path)]
    return {"exports": limit_rows([compact_node(node) for node in exports], args.limit), "count": len(exports)}


def command_routes(artifact: dict[str, Any], args: argparse.Namespace) -> dict[str, Any]:
    routes = artifact.get("framework_routes", [])
    if args.framework:
        routes = [route for route in routes if args.framework.lower() in str(route.get("framework", "")).lower()]
    return {"routes": limit_rows(routes, args.limit), "count": len(routes)}


def command_budget(artifact: dict[str, Any], _args: argparse.Namespace) -> dict[str, Any]:
    return artifact.get("query_surface", {})


def main() -> int:
    parser = argparse.ArgumentParser(description="Query an r0-roadmap graph-artifact JSON file.")
    parser.add_argument("--artifact", required=True, help="Path to graph-artifact-*.json")
    sub = parser.add_subparsers(dest="command", required=True)

    architecture = sub.add_parser("architecture", help="Show r0-roadmap architecture diagnostics.")
    architecture.add_argument("--limit", type=int, default=10)

    clusters = sub.add_parser("clusters", help="List architecture clusters.")
    clusters.add_argument("--layer", default="")
    clusters.add_argument("--limit", type=int, default=20)

    cycles = sub.add_parser("cycles", help="List SCC/cycle diagnostics.")
    cycles.add_argument("--limit", type=int, default=20)

    layers = sub.add_parser("layers", help="List SCC-compressed DAG layers.")
    layers.add_argument("--limit", type=int, default=20)

    hotspots = sub.add_parser("hotspots", help="List directory hotspot diagnostics.")
    hotspots.add_argument("--path", default="")
    hotspots.add_argument("--limit", type=int, default=20)

    module = sub.add_parser("module", help="Show module/file-prefix context with roadmap diagnostics.")
    module.add_argument("path")
    module.add_argument("--limit", type=int, default=50)

    files = sub.add_parser("files", help="List indexed files.")
    files.add_argument("--path", default="")
    files.add_argument("--language", default="")
    files.add_argument("--limit", type=int, default=50)

    search = sub.add_parser("search", help="Search graph nodes.")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=20)

    node = sub.add_parser("node", help="Show one node and its edges.")
    node.add_argument("query")
    node.add_argument("--limit", type=int, default=20)

    deps = sub.add_parser("dependencies", help="Show outgoing dependencies for a node/file.")
    deps.add_argument("query")
    deps.add_argument("--limit", type=int, default=50)

    dependents = sub.add_parser("dependents", help="Show incoming dependents for a node/file.")
    dependents.add_argument("query")
    dependents.add_argument("--limit", type=int, default=50)

    routes = sub.add_parser("routes", help="List framework route signals.")
    routes.add_argument("--framework", default="")
    routes.add_argument("--limit", type=int, default=50)

    callers = sub.add_parser("callers", help="Find callers/references of a symbol.")
    callers.add_argument("symbol")
    callers.add_argument("--limit", type=int, default=20)

    callees = sub.add_parser("callees", help="Find symbols called/referenced by a symbol.")
    callees.add_argument("symbol")
    callees.add_argument("--limit", type=int, default=20)

    impact = sub.add_parser("impact", help="Analyze incoming impact radius for a symbol.")
    impact.add_argument("symbol")
    impact.add_argument("--depth", type=int, default=2)
    impact.add_argument("--limit", type=int, default=100)

    exports = sub.add_parser("exports", help="List exported/public API nodes.")
    exports.add_argument("--path", default="")
    exports.add_argument("--limit", type=int, default=100)

    sub.add_parser("budget", help="Show adaptive output budget and query capabilities.")

    args = parser.parse_args()
    artifact = load_artifact(Path(args.artifact).expanduser().resolve())
    if args.command == "architecture":
        result = command_architecture(artifact, args)
    elif args.command == "clusters":
        result = command_clusters(artifact, args)
    elif args.command == "cycles":
        result = command_cycles(artifact, args)
    elif args.command == "layers":
        result = command_layers(artifact, args)
    elif args.command == "hotspots":
        result = command_hotspots(artifact, args)
    elif args.command == "module":
        result = command_module(artifact, args)
    elif args.command == "files":
        result = command_files(artifact, args)
    elif args.command == "search":
        result = command_search(artifact, args)
    elif args.command == "node":
        result = command_node(artifact, args)
    elif args.command == "dependencies":
        result = command_neighbors(artifact, args, "out")
    elif args.command == "dependents":
        result = command_neighbors(artifact, args, "in")
    elif args.command == "routes":
        result = command_routes(artifact, args)
    elif args.command == "callers":
        result = command_callers(artifact, args)
    elif args.command == "callees":
        result = command_callees(artifact, args)
    elif args.command == "impact":
        result = command_impact(artifact, args)
    elif args.command == "exports":
        result = command_exports(artifact, args)
    elif args.command == "budget":
        result = command_budget(artifact, args)
    else:
        raise SystemExit(f"[ERROR] unknown command: {args.command}")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
