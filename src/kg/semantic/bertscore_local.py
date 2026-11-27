import threading

from kg.shared import settings


def _device() -> str:
    """CUDA, then Apple GPU (MPS), then CPU. deberta-xlarge is ~7.8 s per pair on a laptop CPU, ~3 s on MPS."""
    import torch

    if settings.BERT_DEVICE != "auto":
        return settings.BERT_DEVICE
    if torch.cuda.is_available():
        return "cuda"
    return "mps" if torch.backends.mps.is_available() else "cpu"


class LocalBertScorer:
    """Local Hugging Face BERTScore with raw P/R (A12). Loaded in the worker only (D7)."""

    def __init__(self, model_type: str = settings.BERT_MODEL):
        from bert_score import BERTScorer  # heavy import, worker only

        self._scorer = BERTScorer(model_type=model_type, rescale_with_baseline=False, device=_device())
        # DeBERTa's tokenizer reports a sentinel max length (~1e30) that the fast tokenizer cannot take.
        tok = self._scorer._tokenizer
        tok.model_max_length = min(tok.model_max_length, 512)
        self._lock = threading.Lock()  # one torch model shared by the worker threads

    def score(self, candidate: str, reference: str) -> tuple[float, float]:
        with self._lock:
            p, r, _ = self._scorer.score([candidate], [reference])
        return float(p[0]), float(r[0])
