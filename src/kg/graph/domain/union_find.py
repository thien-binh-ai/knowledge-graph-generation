from collections.abc import Callable


def find(node_id: str, parent_of: Callable[[str], str | None]) -> tuple[str, list[str]]:
    """Root of node_id's merged set, plus the nodes walked on the way (for path compression)."""
    path = []
    while (parent := parent_of(node_id)) is not None:
        path.append(node_id)
        node_id = parent
        if len(path) > 10_000:
            raise RuntimeError("cycle in merged_into")
    return node_id, path
