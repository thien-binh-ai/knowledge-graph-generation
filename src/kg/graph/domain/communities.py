"""Communities of the graph for global questions (GraphRAG-style): groups of densely linked nodes, each summarised
once, so a question about the whole corpus ("what are the main themes?") is answered from a few summaries instead
of walking every node. Pure logic: detection only; the summaries are written by an LLM in the application layer."""

from dataclasses import dataclass, field

from kg.shared.events import DomainEvent


def detect(nodes: list[str], edges: list[tuple[str, str]], min_size: int = 2, rounds: int = 30) -> list[list[str]]:
    """Communities by modularity local moving (the first phase of Louvain) over the undirected graph: each node in
    turn joins the neighbouring community that raises modularity most, until no move helps. A weak bridge between
    two dense groups keeps them apart. Deterministic: nodes are visited in id order and a tie keeps the node where
    it is, else picks the smallest label. A repeated pair adds weight. Groups smaller than min_size (isolated
    nodes) are left out. Largest first, then by smallest member id."""
    adj: dict[str, dict[str, int]] = {n: {} for n in nodes}
    for a, b in edges:
        if a in adj and b in adj and a != b:
            adj[a][b] = adj[a].get(b, 0) + 1
            adj[b][a] = adj[b].get(a, 0) + 1
    degree = {n: sum(adj[n].values()) for n in nodes}
    two_m = sum(degree.values())
    label = {n: n for n in nodes}
    total = dict(degree)  # sum of degrees per community
    order = sorted(nodes)
    for _ in range(rounds if two_m else 0):
        changed = False
        for n in order:
            if not adj[n]:
                continue
            own = label[n]
            total[own] -= degree[n]
            links: dict[str, int] = {}
            for m, w in adj[n].items():
                links[label[m]] = links.get(label[m], 0) + w
            def gain(c):  # modularity change of putting n into c, times m
                return links.get(c, 0) - total.get(c, 0) * degree[n] / two_m
            best_c, best = own, gain(own)
            for c in sorted(links):
                if gain(c) > best + 1e-12:
                    best_c, best = c, gain(c)
            label[n] = best_c
            total[best_c] = total.get(best_c, 0) + degree[n]
            changed |= best_c != own
        if not changed:
            break
    groups: dict[str, list[str]] = {}
    for n in order:
        groups.setdefault(label[n], []).append(n)
    found = [g for g in groups.values() if len(g) >= min_size]
    return sorted(found, key=lambda g: (-len(g), g[0]))


@dataclass
class Community:
    """One summarised community. findings: [{text, nodes: [node names it comes from]}], only from member facts."""

    id: str
    node_ids: list[str]
    title: str
    summary: str
    findings: list[dict] = field(default_factory=list)
    events: list[DomainEvent] = field(default_factory=list, repr=False)

    @classmethod
    def summarised(cls, id: str, node_ids: list[str], reply: dict, names: set[str]) -> "Community":
        """From the summariser's reply; a finding that cites no member node is dropped (it would be unsupported)."""
        findings = []
        for f in reply.get("findings") or []:
            if not isinstance(f, dict) or not str(f.get("text", "")).strip():
                continue
            cited = [n for n in f.get("nodes") or [] if n in names]
            if cited:
                findings.append({"text": str(f["text"]).strip(), "nodes": cited})
        return cls(id, list(node_ids), str(reply.get("title", "")).strip() or "Untitled",
                   str(reply.get("summary", "")).strip(), findings)
