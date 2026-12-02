import threading

from kg.shared import settings

SCORE_CACHE_MAX = 50_000  # scored pairs kept by one scorer (two short strings and two floats each)


def _device() -> str:
    """CUDA, else CPU. MPS is not picked by default: on real (draft, span) pairs of 150–650 tokens on an
    M-series laptop, deberta-xlarge took ~13 s per pair on MPS (fp32 or fp16) and ~5.6 s on CPU.
    KG_BERT_DEVICE=mps still forces it."""
    import torch

    if settings.BERT_DEVICE != "auto":
        return settings.BERT_DEVICE
    return "cuda" if torch.cuda.is_available() else "cpu"


class LocalBertScorer:
    """Local Hugging Face BERTScore with raw P/R (A12). Loaded in the worker only (D7)."""

    def __init__(self, model_type: str = settings.BERT_MODEL):
        from bert_score import BERTScorer  # heavy import, worker only

        self._scorer = BERTScorer(model_type=model_type, rescale_with_baseline=False, device=_device())
        # DeBERTa's tokenizer reports a sentinel max length (~1e30) that the fast tokenizer cannot take.
        tok = self._scorer._tokenizer
        tok.model_max_length = min(tok.model_max_length, 512)
        self._lock = threading.Lock()  # one torch model shared by the worker threads
        self._scored: dict[tuple[str, str], tuple[float, float]] = {}

    def score(self, candidate: str, reference: str) -> tuple[float, float]:
        """The model is deterministic, so a pair scored before gives the same (P, R): it is kept. This is the
        slowest step of a build (3-7 s a pair on CPU, one pair at a time), and in the builds measured 42% of the
        calls repeated an earlier pair: a draft with one paraphrased fact scores that fact against its window for
        precision and again for recall, and a revised draft re-checks the facts it kept."""
        key = (candidate, reference)
        if key in self._scored:
            return self._scored[key]
        with self._lock:
            if key not in self._scored:  # another lane may have scored it while this one waited for the model
                p, r, _ = self._scorer.score([candidate], [reference])
                if len(self._scored) >= SCORE_CACHE_MAX:
                    self._scored.clear()  # shortcut: drop all when full, like the critic's window cache
                self._scored[key] = (float(p[0]), float(r[0]))
            return self._scored[key]
