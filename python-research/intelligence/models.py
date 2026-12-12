"""Source adapter contract and normalized evidence records."""
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Iterator, Optional, Protocol


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    homepage: str
    credibility: str
    rights_note: str


@dataclass(frozen=True)
class SourceDocument:
    external_id: str
    title: str
    category: str
    policy_status: str
    publication_date: Optional[date]
    source_url: str
    original: dict
    description: Optional[str] = None
    event_date: Optional[date] = None
    published_at: Optional[datetime] = None
    effective_date: Optional[date] = None
    countries: tuple = ()
    organizations: tuple = ()
    official_copy_url: Optional[str] = None
    source_document_identifier: Optional[str] = None
    source_metadata: dict = field(default_factory=dict)


# Backward-compatible name used by existing adapters and callers. These are
# source-document observations; canonical policy events have their own model.
Event = SourceDocument


@dataclass(frozen=True)
class CanonicalEvent:
    title: str
    description: Optional[str] = None
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class EvidencePage:
    request_url: str
    retrieved_at: datetime
    raw: bytes
    events: tuple


class SourceAdapter(Protocol):
    source: Source

    def pages(self, start: date, end: date) -> Iterator[EvidencePage]:
        """Yield evidence for the inclusive publication-date interval."""
