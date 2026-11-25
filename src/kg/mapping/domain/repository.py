from typing import Protocol

from kg.mapping.domain.mapping_request import MappingRequest


class MappingRequestRepository(Protocol):
    def get(self, id: str) -> MappingRequest | None: ...
    def save(self, r: MappingRequest) -> None: ...


class MappingUnitOfWork(Protocol):
    requests: MappingRequestRepository

    def __enter__(self) -> "MappingUnitOfWork": ...
    def __exit__(self, *exc) -> bool | None: ...
