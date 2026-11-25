class Rejected(Exception):
    """An aggregate refused a command; the message is the reason shown to the caller."""


class NotFound(Rejected):
    pass


class UniqueViolation(Rejected):
    """A unique index refused a write; `constraint` names the index."""

    def __init__(self, constraint: str):
        super().__init__(f"conflicts with {constraint}")
        self.constraint = constraint
