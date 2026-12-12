"""Adapter for the official Federal Register published-document API."""
from datetime import date, datetime, timedelta, timezone
import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler

from .models import EvidencePage, Source, SourceDocument

BASE = "https://www.federalregister.gov/api/v1/documents"
FIELDS = ("title", "type", "abstract", "document_number", "html_url", "pdf_url",
          "publication_date", "effective_on", "agencies", "action", "correction_of",
          "citation", "cfr_references", "regulation_id_numbers", "docket_ids", "comments_close_on")
MAX_BYTES = 8 * 1024 * 1024


def _api_url(url):
    parsed = urlsplit(url)
    if (parsed.scheme, parsed.netloc, parsed.path) not in {
        ("https", "www.federalregister.gov", "/api/v1/documents"),
        ("https", "www.federalregister.gov", "/api/v1/documents.json"),
    }:
        raise ValueError("Unexpected Federal Register pagination URL")
    return url


class _SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _api_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _download(url):
    request = Request(url, headers={"User-Agent": "QuantLab research archive", "Accept": "application/json"})
    with build_opener(_SafeRedirect()).open(request, timeout=30) as response:
        _api_url(response.geturl())
        data = response.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Federal Register response exceeds the size limit")
    return data


def _event(record):
    number = record["document_number"]
    published = date.fromisoformat(record["publication_date"])
    kind = record["type"]
    status = "needs_review"
    action_parts = {(part.strip().lower().rstrip(".")) for part in (record.get("action") or "").split(";")}
    if (number.startswith(("C1-", "C2-")) or record.get("correction_of")
            or action_parts.intersection({"correction", "correcting amendment"})):
        status = "correction_published"
    elif action_parts.intersection({"withdrawal", "withdrawal of proposed rule", "proposed rule withdrawn"}):
        status = "withdrawal"
    elif action_parts.intersection({"extension of comment period", "comment period extension", "extension of the comment period"}):
        status = "comment_period_extension"
    elif action_parts.intersection({"public hearing", "notice of hearing", "hearing"}):
        status = "hearing"
    elif action_parts == {"proposed rule"}:
        status = "proposed"
    elif action_parts == {"final rule"}:
        status = "rule_published"
    elif action_parts == {"notice"}:
        status = "notice_published"
    effective = record.get("effective_on")
    return SourceDocument(
        external_id=number,
        title=record["title"], category=kind, policy_status=status,
        publication_date=published, source_url=record["html_url"], original=record,
        description=record.get("abstract"),
        effective_date=date.fromisoformat(effective) if effective else None,
        countries=("US",),
        organizations=tuple(name for agency in record.get("agencies") or []
                            if (name := agency.get("name") or agency.get("raw_name"))),
        official_copy_url=record.get("pdf_url"),
        source_document_identifier=number,
        source_metadata=record,
    )


class FederalRegister:
    source = Source(
        "federal_register", "Federal Register", "https://www.federalregister.gov/",
        "Primary US regulatory publication metadata. Verify legal text against the official edition.",
        "Public government source. Check third-party rights before redistributing document content.",
    )

    def __init__(self, fetch=_download, sleep=time.sleep):
        self.fetch = fetch
        self.sleep = sleep

    def _fetch(self, url):
        for attempt in range(3):
            try:
                return self.fetch(url)
            except HTTPError as error:
                if error.code not in (429, 500, 502, 503, 504) or attempt == 2:
                    raise
                retry_after = error.headers.get("Retry-After", "") if error.headers else ""
                if retry_after and (not retry_after.isdecimal() or int(retry_after) > 60):
                    raise  # defer to the external scheduler for a long or date-valued cooldown
                delay = max(2 ** attempt, int(retry_after or 0))
            except (TimeoutError, URLError):
                if attempt == 2:
                    raise
                delay = 2 ** attempt
            self.sleep(delay)

    def pages(self, start, end):
        if start > end or start < date(1994, 1, 1):
            raise ValueError("Specify an ordered Federal Register date range starting in 1994 or later")
        while start <= end:
            # Small slices keep archival jobs below deep-pagination limits.
            stop = start + timedelta(days=min(6, (end - start).days))
            params = [("per_page", 100), ("order", "oldest"),
                      ("conditions[publication_date][gte]", start.isoformat()),
                      ("conditions[publication_date][lte]", stop.isoformat())]
            params.extend(("fields[]", field) for field in FIELDS)
            url = BASE + ".json?" + urlencode(params)
            seen = set()
            while url:
                _api_url(url)
                if url in seen:
                    raise ValueError("Repeated Federal Register pagination URL")
                if seen:
                    self.sleep(1)
                seen.add(url)
                raw = self._fetch(url)
                payload = json.loads(raw)
                # The API omits "results" on dates with no publications.
                records = payload.get("results", [] if payload.get("count") == 0 else None)
                if not isinstance(records, list):
                    raise ValueError("Federal Register response has no document list")
                events = tuple(_event(record) for record in records)
                if any(not start <= item.publication_date <= stop for item in events):
                    raise ValueError("Federal Register returned a record outside the requested interval")
                next_url = payload.get("next_page_url")
                total_pages = payload.get("total_pages")
                if isinstance(total_pages, int) and total_pages > len(seen) and not next_url:
                    raise ValueError("Federal Register response is missing the next page URL")
                yield EvidencePage(url, datetime.now(timezone.utc), raw, events)
                url = urljoin(url, next_url) if next_url else None
            if stop == end:
                return
            start = stop + timedelta(days=1)
            self.sleep(1)
