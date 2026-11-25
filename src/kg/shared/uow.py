from sqlalchemy import Connection, Engine


class UnitOfWork:
    """One transaction per use case (D2). Each module subclasses it and attaches its repositories in _bind."""

    def __init__(self, engine: Engine):
        self._engine = engine

    def __enter__(self):
        self._tx = self._engine.begin()
        self._bind(self._tx.__enter__())
        return self

    def __exit__(self, *exc):
        return self._tx.__exit__(*exc)

    def _bind(self, conn: Connection) -> None:
        raise NotImplementedError
