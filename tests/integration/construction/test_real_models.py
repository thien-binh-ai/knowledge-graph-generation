"""T5: the real local scorer and embedder on fixture pairs. Opt-in: needs `uv sync --extra ml` and ~3 GB of
model downloads, so it runs only with KG_REAL_MODELS=1."""

import os

import pytest

pytestmark = [
    pytest.mark.models,
    pytest.mark.skipif(os.environ.get("KG_REAL_MODELS") != "1", reason="set KG_REAL_MODELS=1 to run real models"),
]

SPAN = "The login request times out after at most 5 seconds."
PAIRS = [  # (draft, expected order: best first)
    "The login request times out after at most 5 seconds.",
    "A login request times out within 5 seconds.",
    "Invoices are archived every quarter by finance.",
]


def test_bertscore_orders_fixture_pairs():
    from kg.semantic.bertscore_local import LocalBertScorer

    scorer = LocalBertScorer()
    scores = [scorer.score(d, SPAN) for d in PAIRS]
    f1 = [2 * p * r / (p + r) for p, r in scores]
    assert f1 == sorted(f1, reverse=True), scores
    assert scores[0][0] >= 0.90 and scores[0][1] >= 0.90


def test_embedder_dimension_matches_the_column():
    from kg.semantic.embedder_st import SentenceTransformerEmbedder
    from kg.shared import settings

    assert len(SentenceTransformerEmbedder().embed(["x"])[0]) == settings.EMBED_DIM
