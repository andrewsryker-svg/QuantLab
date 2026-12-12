"""Provider contract. Adapters must honor the request deadline and omit secrets."""
from dataclasses import dataclass
from typing import Optional, Protocol


@dataclass(frozen=True)
class Request:
    model: str
    task: str
    instructions: str
    schema: dict
    evidence: list
    context: dict
    temperature: float
    max_tokens: int
    timeout_seconds: float


@dataclass(frozen=True)
class Response:
    output: dict
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    total_tokens: Optional[int] = None
    reported_charge_usd: Optional[float] = None


class ProviderError(Exception):
    def __init__(self, *, retryable=False):
        super().__init__("Provider request failed")
        self.retryable = retryable


class Provider(Protocol):
    name: str

    def generate(self, request: Request) -> Response:
        """Return structured output or raise ProviderError. Enforce request timeout."""


class MockProvider:
    name = "mock"

    def generate(self, request):
        evidence = next((e for e in request.evidence
                         if e["primary"] and e["path"] in (["action"], ["title"])), None)
        claims = []
        if evidence:
            quote = evidence["text"][:min(160, request.max_tokens // 2)].strip()
            if quote:
                claims.append({"field": "event", "class": "fact", "text": quote,
                               "uncertainty": "Mock copies a source field without interpreting it",
                               "evidence": [{"id": evidence["id"], "quote": quote,
                                             "support": "Verbatim text in the source field"}]})
        return Response({"claims": claims})


PROVIDERS = {"mock": MockProvider}
