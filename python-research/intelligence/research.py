"""Deterministic keyword retrieval over the local intelligence archive."""
import json
import re

_STOP = set("a an and are did does for from how in is of on or the to was were what when where which who why with".split())


def terms(value):
    return set(re.findall(r"\w+", value.casefold())) - _STOP


def search_archive(archive, question, limit=10, *, include_context=True):
    if not isinstance(question, str) or not question.strip() or len(question) > 2000:
        raise ValueError("Enter a research question of 1 to 2000 characters")
    if type(limit) is not int or not 1 <= limit <= 25:
        raise ValueError("Search limit must be between 1 and 25")
    keywords = terms(question)
    db = archive.connection

    def ranked(rows, fields):
        matches = []
        for row in rows:
            text = " ".join(str(row[field] or "") for field in fields)
            matched = sorted(keywords & terms(text))
            if matched:
                matches.append({**dict(row), "matched_terms": matched})
        return sorted(matches, key=lambda row: (-len(row["matched_terms"]), row["id"]))[:limit]

    documents = ranked(db.execute(
        """SELECT d.id, r.revision, r.payload, t.sha256, t.request_url, t.retrieved_at
           FROM source_documents d JOIN source_revisions r ON r.source_document_id=d.id
           JOIN retrievals t ON t.id=r.retrieval_id
           WHERE r.revision=(SELECT max(revision) FROM source_revisions WHERE source_document_id=d.id)"""),
        ("payload",))
    for item in documents:
        original = json.loads(item.pop("payload"))
        item.update(title=original["title"], publication_date=original.get("publication_date"))
    matters = ranked(archive.matters(), ("title", "description", "category", "organizations", "jurisdiction"))
    if not include_context:
        return {"documents": documents, "matters": matters}
    analyses = ranked(db.execute(
        """SELECT a.id, j.document_id, j.revision, j.provider, j.model, a.output,
                  coalesce(r.outcome, 'pending') AS status
           FROM ai_analyses a JOIN ai_jobs j ON j.id=a.job_id
           LEFT JOIN ai_reviews r ON r.id=(SELECT max(id) FROM ai_reviews WHERE analysis_id=a.id)"""),
        ("output",))
    for item in analyses:
        item.pop("output")
    return {"question": question, "method": "keyword overlap", "documents": documents,
            "matters": matters, "timelines": [archive.timeline(item["id"]) for item in matters],
            "analyses": analyses, "coverage": "Only locally archived sources were searched."}
