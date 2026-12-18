"""Deterministic page-hierarchy reconstruction from URL paths.

A page's parent is the nearest ancestor path that exists in the crawled set,
falling back to the home page. Navigation menus are recorded separately in the
site map; they describe the publisher's menu, not containment.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Hierarchy:
    root: str | None
    parent: dict[str, str | None]
    children: dict[str, list[str]]
    depth: dict[str, int]


def build_hierarchy(page_ids: list[str]) -> Hierarchy:
    ids = set(page_ids)
    root = "home" if "home" in ids else None
    parent: dict[str, str | None] = {}
    for pid in sorted(ids):
        if pid == root:
            parent[pid] = None
            continue
        segments = pid.split("/")
        found: str | None = None
        for i in range(len(segments) - 1, 0, -1):
            candidate = "/".join(segments[:i])
            if candidate in ids:
                found = candidate
                break
        parent[pid] = found if found is not None else root
    children: dict[str, list[str]] = {pid: [] for pid in ids}
    for pid, par in parent.items():
        if par is not None:
            children[par].append(pid)
    for kids in children.values():
        kids.sort()

    depth: dict[str, int] = {}

    def depth_of(pid: str) -> int:
        if pid in depth:
            return depth[pid]
        seen = []
        node: str | None = pid
        d = 0
        while node is not None and parent.get(node) is not None:
            if node in seen:  # defensive: cycles cannot occur with prefix parents
                break
            seen.append(node)
            node = parent[node]
            d += 1
        depth[pid] = d
        return d

    for pid in ids:
        depth_of(pid)
    return Hierarchy(root=root, parent=parent, children=children, depth=depth)
