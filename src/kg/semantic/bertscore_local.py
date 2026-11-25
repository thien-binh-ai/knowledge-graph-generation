from kg.shared import settings


class LocalBertScorer:
    """Local Hugging Face BERTScore with raw P/R (A12). Loaded in the worker only (D7)."""

    def __init__(self, model_type: str = settings.BERT_MODEL):
        from bert_score import BERTScorer  # heavy import, worker only

        self._scorer = BERTScorer(model_type=model_type, rescale_with_baseline=False)
        # DeBERTa's tokenizer reports a sentinel max length (~1e30) that the fast tokenizer cannot take.
        tok = self._scorer._tokenizer
        tok.model_max_length = min(tok.model_max_length, 512)

    def score(self, candidate: str, reference: str) -> tuple[float, float]:
        p, r, _ = self._scorer.score([candidate], [reference])
        return float(p[0]), float(r[0])
