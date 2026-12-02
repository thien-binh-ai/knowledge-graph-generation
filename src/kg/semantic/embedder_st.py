import threading

from kg.shared import settings


class SentenceTransformerEmbedder:
    """Local sentence-transformers model (D8). Loaded in the worker only (D7)."""

    def __init__(self, model_name: str = settings.EMBED_MODEL):
        from sentence_transformers import SentenceTransformer  # heavy import, worker only

        self.model_name = model_name
        self._model = SentenceTransformer(model_name)
        self._lock = threading.Lock()  # one torch model shared by the worker threads; encode is not thread-safe

    def embed(self, texts: list[str]) -> list[list[float]]:
        # e5 models expect a prefix; "query: " is the one recommended for symmetric similarity.
        # no progress bar: at INFO it is on by default, and writing it to a closed terminal raises OSError(EIO)
        with self._lock:
            return self._model.encode([f"query: {t}" for t in texts], normalize_embeddings=True,
                                      show_progress_bar=False).tolist()
