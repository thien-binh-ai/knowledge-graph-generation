"""A (candidate, reference) pair already scored is answered from memory: the model is deterministic and slow."""

import threading

from kg.semantic.bertscore_local import LocalBertScorer


class Model:
    def __init__(self):
        self.calls = []

    def score(self, cands, refs):
        self.calls.append((cands[0], refs[0]))
        return [0.1 * len(cands[0])], [0.1 * len(refs[0])], None


def scorer() -> tuple[LocalBertScorer, Model]:
    s, m = object.__new__(LocalBertScorer), Model()  # no model download: only the caching wrapper is under test
    s._scorer, s._lock, s._scored = m, threading.Lock(), {}
    return s, m


def test_a_repeated_pair_runs_the_model_once_and_gives_the_same_scores():
    s, m = scorer()
    first = s.score("abc", "abcdef")
    assert s.score("abc", "abcdef") == first and m.calls == [("abc", "abcdef")]


def test_the_pair_is_the_key_not_either_text_alone():
    s, m = scorer()
    s.score("abc", "abcdef"), s.score("abc", "xy"), s.score("abcdef", "abc")
    assert len(m.calls) == 3
