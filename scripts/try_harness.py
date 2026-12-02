"""Chạy thử một lần mỗi agent trên harness, với Claude thật và dữ liệu giả nhỏ (không cần Postgres).

    set -a && . ./.env && set +a && uv run python scripts/try_harness.py [generator|critic|judge|mapper]

Mỗi lần chạy in một dòng log `kg.harness ...` (công cụ đã gọi, token, thời gian), rồi in kết quả.
"""

import logging
import sys

from kg.construction.domain.critique import Span
from kg.construction.infrastructure import harness_critic, harness_generator
from kg.graph.domain.knowledge_node import KnowledgeNode
from kg.graph.infrastructure import harness_judge
from kg.mapping.infrastructure import harness_mapper
from kg.semantic.fakes import FakeEmbedder, FakeLlm

logging.basicConfig(level=logging.WARNING, format="%(name)s %(message)s")
logging.getLogger("kg.harness").setLevel(logging.INFO)

# Một tài liệu nhỏ: quy định về đăng ký học phần
PASSAGES = [
    {"id": "p0", "position": 0, "text": "Sinh viên được đăng ký tối đa 25 tín chỉ mỗi học kỳ."},
    {"id": "p1", "position": 1, "text": "Giới hạn này không áp dụng cho sinh viên năm cuối đang làm khóa luận."},
    {"id": "p2", "position": 2, "text": "Phòng Đào tạo duyệt các đơn xin đăng ký vượt giới hạn."},
]

# Một graph nhỏ đã có sẵn
NODES = [
    {"id": "aaaaaaaa-0000-0000-0000-000000000001", "name": "Phòng Đào tạo", "type": "Đơn vị",
     "aliases": ["PĐT"], "facts": ["Quản lý đăng ký học phần."]},
    {"id": "aaaaaaaa-0000-0000-0000-000000000002", "name": "Học phần", "type": "Khái niệm",
     "aliases": [], "facts": ["Mỗi học phần có số tín chỉ xác định."]},
]


class Graph:
    def nearest_active_roots(self, vector, k):
        return NODES[:k]

    def get_root(self, node_id):
        return next((n for n in NODES if n["id"] == node_id), None)


class Intake:
    def passages(self, document_id, version, ids=None):
        return PASSAGES

    def search_passages(self, document_id, version, vector, k):
        return PASSAGES[:k]


def generator():
    gen = harness_generator.build(FakeLlm(), Graph(), FakeEmbedder())
    nodes, edges = gen.generate("You are Agent 1, a knowledge extractor.", [PASSAGES[2]], [])
    print("NODES:", *nodes, sep="\n  ")
    print("EDGES:", *edges, sep="\n  ")


def critic():
    c = harness_critic.build(Intake(), FakeEmbedder(), None, FakeLlm())
    draft = {"name": "Giới hạn tín chỉ", "facts": ["Mọi sinh viên được đăng ký tối đa 25 tín chỉ mỗi học kỳ."]}
    print("MÂU THUẪN:", c._contradiction(draft, Span(("p0",), PASSAGES[0]["text"]), "doc", 1))


def judge():
    j = harness_judge.build(FakeLlm())
    nodes = [KnowledgeNode(id=n["id"], state="Active", name=n["name"], type=n["type"], aliases=n["aliases"],
                           facts=[{"text": f} for f in n["facts"]]) for n in NODES]
    candidate = {"name": "PĐT", "type": "Phòng ban", "facts": ["Duyệt đơn đăng ký vượt giới hạn tín chỉ."]}
    print("CÙNG NODE?", dict(zip([n.name for n in nodes], j.matches(candidate, nodes))))


def mapper():
    m = harness_mapper.build(FakeLlm(), Graph(), FakeEmbedder())
    print("SIGNALS:", m.extract("Ai duyệt khi tôi muốn đăng ký hơn 25 tín chỉ?", ["query-reading"]))


if __name__ == "__main__":
    for name in sys.argv[1:] or ["generator", "critic", "judge", "mapper"]:
        print(f"\n=== {name}")
        globals()[name]()
