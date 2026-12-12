# QuantLab Intelligence

## Repository and deployment plan

QuantLab's Python research modules are already callable from scripts and from the local dashboard. The dashboard serves browser-native HTML and JSON through a loopback HTTP server and loads the local French archives at startup. Its Monte Carlo route invokes the C++ executable. QuantLab's dataset fetchers record source URLs, UTC retrieval times and SHA-256 manifests, and its Python and C++ suites run separately. Keep these interfaces and add intelligence alongside them. The optimizer's NumPy and SciPy pins are separate from the intelligence collector.

Start with a same-origin HTML frontend and a production ASGI Python API, such as FastAPI served by Uvicorn. Keep the browser and API code separate within the repository. Reuse the existing research functions and compiled executable behind bounded job endpoints. The local dashboard can remain a research client during migration. A separate frontend deployment adds a second release pipeline, CORS and auth coordination. Revisit it when independent releases or a richer client justify that work.

The production site should provide an overview, live feed, searchable historical archive, evidence and revision detail pages, regional research, industry exposures, event studies, existing portfolio tools and an admin console for sources and ingestion. Serve public reads with pagination and limits. Use managed OpenID Connect, secure session cookies, CSRF protection on writes and server-enforced reader, reviewer and admin permissions. Keep ingestion and analysis writes private with separate service credentials. Put secrets in the host's secrets facility, and log admin actions without exposing credentials or restricted evidence.

Use managed PostgreSQL for the hosted system and object storage for large raw evidence that licenses permit retaining. Run a separate scheduled job for ingestion and a separately leased queue consumer for analysis. Initially use a Postgres job table and transactional outbox to avoid another service. Use job IDs, unique idempotency keys, lease expiry, bounded retries, dead-letter jobs and cursor checkpoints only after transaction commit. Add per-source schedules, quotas and backoff, an overlapping publication-date window for late items, and periodic wider reconciliation. Isolate failing sources and alert on last successful ingestion, lag, HTTP errors, queue age and retry exhaustion. Chunk historical backfills into date ranges with progress and cancellation. Deploy versioned images via CI, apply migrations separately, and test both point-in-time database recovery and evidence restore. Keep scheduled work outside the website process.

| Host | Initial design and cost |
| --- | --- |
| Render | Paid web service at $7/month, entry PostgreSQL at $6/month, and one ingestion cron with a $1/month minimum. About $14/month at the base rates before storage, egress, separately scheduled analysis jobs, inference or higher compute. Cron services require external persistence. [Compute and database rates](https://render.com/pricing), [cron billing and constraints](https://render.com/docs/cronjobs). |
| Google Cloud | Cloud Run API and jobs with Cloud Scheduler, Cloud SQL and object storage. Scheduler includes three jobs per billing account and charges $0.10/job-month above that. API and job compute can be low at small volumes. Cloud SQL is billed separately and is likely the baseline expense. Price in the chosen region before adopting. [Cloud Run](https://cloud.google.com/run/pricing), [Cloud Scheduler](https://cloud.google.com/scheduler/pricing), [Cloud SQL](https://cloud.google.com/sql/pricing). |

Render is the starting recommendation. Keep the development SQLite store on a local disk and migrate it via a versioned import before deploying separate cloud processes. The first slice does not provision cloud resources.

## Sources and rights

| Source | Access, coverage and limits |
| --- | --- |
| Federal Register | Implemented first. Public REST JSON without credentials or a published numeric quota found in the API docs. Published documents since 1994. Use conservative pacing, bounded retries and date slices. Treat the web edition as discovery evidence and retain the GovInfo PDF link where supplied for official verification. Federal material is generally reusable, but third-party content can carry separate rights. A publication date may have day precision only. [API](https://www.federalregister.gov/developers/documentation/api/v1), [official editions](https://www.govinfo.gov/app/collection/FR). |
| GovInfo | Public government publications with key-based API access and public bulk data for selected collections. The Federal Register collection dates to 1936. Older scanned issues may require OCR. Review package rights and the limits of the selected key before backfill. [Federal Register coverage](https://www.govinfo.gov/help/fr), [API](https://www.govinfo.gov/features/api), [bulk data](https://www.govinfo.gov/bulkdata). |
| Congress.gov | Key required. The API documents 5,000 requests/hour and up to 250 rows per page. Use separate bill and action endpoints. Check coverage by Congress, measure type and endpoint. A bill's latest action is insufficient to reconstruct its history. [API](https://api.congress.gov/), [rate limits](https://github.com/LibraryOfCongress/api.congress.gov). |
| NewsAPI | Discovery aggregator. Free plan is development-only, with 100 requests/day, a 24-hour delay and up to a month of search. Business listing is $449/month on monthly billing with up to five years of search and 250,000 requests/month. The content field is truncated to 200 characters. API access does not clear publisher reuse rights. [Pricing](https://newsapi.org/pricing), [response fields](https://newsapi.org/docs/endpoints/everything), [terms](https://newsapi.org/terms). |
| Reuters Connect | Licensed news and archives. Obtain a quote and written terms for historical text depth, API access, quotas, internal retention, model use and web display. Subscription pricing and those limits are contract-specific. [Plans and licensing](https://www.reutersconnect.com/plans-and-pricing). |

Add central bank, statistical agency and international official sources next after checking rights, country coverage and publication timestamps. Reserve publisher integrations for documented retention and display rights. Keep a rights record for each source and expose only permitted fields.

## Identity schema migration plan (v0 to v1)

The pre-migration local SQLite schema was v0: `events` stored source-specific rows, while `revisions.event_id` referenced its integer ID. The migration retains those integer IDs as `source_documents.id`, retains every `(document ID, revision number)` pair and retrieval foreign key, and copies every payload and hash unchanged. Retrieval rows and SHA-256-addressed response bodies are not rewritten. The `publication_date` column becomes nullable metadata. SQLite `user_version` records v1 after successful validation.

During migration, Federal Register document numbers are recovered from the original record embedded in each revision payload. For other existing sources, the previous external ID is the fallback identity. If one legacy document ID has one consistent identifier and that identifier occurs on one legacy document, it becomes its stable `source_document_identifier`. Repeated identifiers across distinct legacy IDs, or conflicting identifiers within a single legacy ID, are retained as identity candidates for manual review. Incoming observations that match those candidates enter the review queue. Other sources may use their own stable identifiers and may omit publication dates.

A migration runs under `BEGIN IMMEDIATE` and builds replacement tables before swapping names. It checks foreign-key integrity and row counts before commit. Any exception rolls back the complete schema and data change. Before migrating a real archive, make a byte-for-byte backup and validate the migration on a copy. Recovery is to restore that backup if validation fails; after successful migration, preserve the backup until the application has reopened and verified the v1 archive. There is no destructive downgrade: restore the pre-migration backup to return to v0.

Canonical events are separate from source documents. A reviewer or caller creates a canonical event and explicitly links document IDs using a typed relationship; the archive performs no cross-source clustering.

## Identity review

Ingestion previously tried the external ID before the source identifier and could accept either alone. Federal Register supplies the document number in both fields, so the archive treats them as one piece of evidence. For a matching number it also compares publication date, source and PDF URLs, title, type, agencies, action and correction metadata. A change in one of these fields calls for review. A different publication date alone cannot determine whether a document is new or corrected. Other adapters must supply consistent external and stable identifiers.

The archive adds two tables to v1 without rewriting existing evidence. `identity_observations` preserves the normalized observation, original metadata, first retrieval reference, record hash and observation timestamps. Exact replays update the last-seen timestamp and retain the original review ID. Each retrieval remains in the archive. `identity_decisions` records the operator's rationale, time, outcome and target. Earlier decisions to keep an observation unresolved remain visible. A final confirmation applies only to that exact observation and cannot be overwritten. A distinct document receives a local identity, while the supplied identifiers remain in the observation and revision payload. Later variants sharing that identifier also require review. Legacy identifier-wide resolutions remain stored for audit purposes. Ingestion now requires a decision for each ambiguous observation.

Use the local CLI with an account authorized to write the archive file. Stop ingestion before reviewing and resolving observations. The archive is designed for one active worker. Any future hosted mutation endpoint must require authenticated users with an explicit review permission and record the acting user alongside the existing decision audit data.

```bash
export PYTHONPATH=python-research
python3 -m intelligence identity-list
python3 -m intelligence identity-inspect 1
python3 -m intelligence keep-unresolved 1 --rationale "Need to compare official editions"
python3 -m intelligence confirm-existing 1 42 --rationale "Official edition confirms a corrected date"
python3 -m intelligence confirm-distinct 2 --rationale "Official editions identify separate documents"
python3 -m intelligence identity-history 1
```

## Evidence and timeline model

A source document is a publication with archived revisions. A canonical event is a reviewed grouping for a real-world action. A policy matter groups publications and actions concerning the same underlying regulatory question. Membership is optional and explicit. One document or event can appear in several matters.

Schema v2 adds `policy_matters`, two membership tables, `policy_relationships`, and append-only `relationship_reviews`. Opening v1 adds these tables and sets the version in one SQLite transaction. Existing inputs, including identity decisions and response bytes, stay intact. The v0 upgrade first runs the existing v0-to-v1 migration. If the subsequent v2 upgrade fails, the v1 archive can be reopened and retried. Back up the SQLite archive consistently before upgrading a real dataset.

Relationships connect source documents. The subject points to the document it proposes, finalizes, amends, corrects, withdraws, delays, supersedes or implements. `related_to` is symmetric. Evidence and provenance remain visible separately from review status. Manual suggestions use operator-supplied evidence. Federal Register suggestions cite the archived correction revision and its response hash. An explicit `correction_of` document number can generate a suggestion when the target is already archived and has no known identity ambiguity. Replaying the correction can pick up a target ingested later. Other references, including citations, CFR references, docket IDs, regulation IDs and comment deadlines, are retained as provided and do not establish links. See the [Federal Register client field reference](https://ropengov.github.io/federalregister/reference/fr_get.html).

Review starts at `suggested`. A reviewer can confirm or reject with a rationale, and a later review adds another decision while preserving earlier ones. A timeline includes every archived revision of a directly linked document or one linked through a canonical event, plus relationships touching those documents. Publication date controls ordering, retrieval time breaks date ties, and undated entries come last. Effective dates stay separate. The archive does not calculate a legal status from the sequence. Source metadata changes and contradictory relationships remain available for review.

Run locally from the repository root with an authorized archive account. The existing single-worker rule applies. The local reviewer string is operator-supplied; a hosted service must derive it from the authenticated actor and enforce review permissions server-side.

```bash
export PYTHONPATH=python-research
python3 -m intelligence matter-create "Example rulemaking" --jurisdiction US --organization "Example Agency"
python3 -m intelligence matter-list
python3 -m intelligence matter-associate 1 42 --rationale "Official docket lists this publication"
python3 -m intelligence matter-associate 1 7 --event --rationale "Reviewed agency action"
python3 -m intelligence matter-inspect 1
python3 -m intelligence relationship-suggest 43 42 amends --evidence "See the amendatory instructions"
python3 -m intelligence relationship-list
python3 -m intelligence relationship-inspect 1
python3 -m intelligence relationship-review 1 confirmed --reviewer local-editor --rationale "Verified official text"
python3 -m intelligence matter-timeline 1
```

The local SQLite schema separates source documents, immutable numbered source revisions, retrieval evidence, and canonical events. Source documents retain a source key, a source-specific stable identifier, optional publication-date metadata, and source metadata. A revision points to its retrieval and retains the original source record plus normalized fields. Page bodies remain content-addressed by SHA-256. Re-reading the identical latest source record is idempotent; if a source returns to an earlier version after a correction, that is a new revision. Federal Register document number is the stable identifier when historical identity is unambiguous; publication date is metadata and can be corrected without creating another document. Duplicate or conflicting historical identifiers are preserved and flagged for review, never merged automatically. Explicit document-to-canonical-event relationships are available, but the archive performs no automatic cross-source clustering.

Keep event date, publication timestamp, effective date and first observed time distinct. Preserve nulls and date precision. A final rule publication is separate from its effective date. Production extensions should add effective status assertions, entities (country, organization, company, industry), event relations, source-credibility reviews, and evidence spans keyed to revisions. Keep proposed, announced, introduced, passed by each chamber, enacted, effective, delayed, amended, repealed and corrected assertions separate, each with evidence and applicable dates. Preserve correction documents and link them once the relationship can be verified. A reviewer can merge related records without deleting any original identity.

The hosted schema should key `status_assertions` by event and evidence revision and record status, jurisdiction, event/effective dates, observed time and verification state. `entities` and `event_entities` should store identifiers and roles, with effective intervals for industry, issuer and ticker mappings. `event_relations` should connect event IDs with a relation type and cited evidence. `analyses` and `impact_hypotheses` should store the input revision, model and reviewer version, evidence spans, proposed mechanism, affected entities, horizon, confidence and uncertainty. Preserve superseded assertions and analysis runs for point-in-time reconstruction.

## AI analysis and market research

### Local engine and provider setup

The local engine runs with Python's standard library. It ships with a deterministic `mock` provider that demonstrates the workflow by quoting an archived field. It does not perform live model inference. To add a remote or local model, implement the `Provider` protocol in `providers.py` and supply it through the service registry or register its factory for the CLI. An adapter maps the normalized request to the model, applies the supplied timeout and generation limits, and returns a structured `Response`. It should use structured output if the model supports it and map transient failures to `ProviderError(retryable=True)`. Keep credentials in the environment or in the adapter's credential facility. The job stores the provider name and model ID along with generation settings, pricing, and protocol version. Never use credentials as identifiers or settings.

Use `--model` or set `QUANTLAB_EXTRACT_MODEL` and `QUANTLAB_COMPARE_MODEL` to choose models by task. For a configured provider, routine extraction can use a cheaper model and comparison can use a different model. The mock ignores model variations and reports unknown token counts. `--pricing INPUT OUTPUT` accepts USD per million tokens. Token counts and reported charges come from the adapter when available, and the estimate has its own field. Usage returned with invalid structured output is still retained.

Schema v3 adds `ai_jobs`, `ai_attempts`, `ai_analyses`, and `ai_reviews` in one additive transaction. The v2 archive tables are untouched. Each job pins its revision, configuration, and evidence packet. An identical request returns the existing job. A different revision, task, model, or generation configuration is eligible for its own job. Take a consistent SQLite backup before upgrading an operational archive.

### Evidence and review

The evidence packet includes bounded excerpts from the primary revision, a prior revision where available, and relevant archived documents. The service checks the record and response hashes and, for Federal Register records, verifies the original record occurs in that response. Explicit matter membership and confirmed relationships inform context. Keyword matches can supply additional candidates. Each evidence ID maps to a document ID, revision number, response hash and field path. The provider receives excerpts and context as data. It has no archive write capability or callable tools.

Output is a JSON object with a `claims` array. Every claim supplies `field`, `class`, `text`, `uncertainty`, and evidence with an ID, exact quote, and support explanation. The classes distinguish source-supported facts, source claims, interpretations and hypotheses. Allowed fields include the event, category, actors, jurisdiction, dates, impacts, changes, uncertainties and suggestions. Unsupported details may be omitted and category may be unknown. A matter suggestion identifies a supplied matter. A relationship suggestion identifies a supplied target document and cites both endpoints. Suggestions remain in the analysis even after approval.

```json
{"claims":[{"field":"event","class":"fact","text":"Proposed rule.",
 "uncertainty":"The archive does not establish a later outcome.",
 "evidence":[{"id":1,"quote":"Proposed rule.","support":"The action field identifies the publication."}]}]}
```

Quote validation checks whether the text appears in the cited excerpt. Relevance, entailment and correct classification still require review. The first result starts pending. Approvals and rejections append decisions, and a correction creates a new pending version linked to its parent. Approval records a person's acceptance of the analysis for use and preserves its provenance and claim classes. A future hosted service must authenticate reviewers, authorize review operations and derive reviewer identity server-side. The local CLI uses a supplied reviewer string and local file permissions.

### Local commands

```bash
export PYTHONPATH=python-research
python3 -m intelligence ai-process 42 --revision 1 --task extract --provider mock
python3 -m intelligence ai-process 42 --task compare --enqueue-only
python3 -m intelligence ai-worker-once
python3 -m intelligence ai-jobs
python3 -m intelligence ai-job 1
python3 -m intelligence ai-retry 1
python3 -m intelligence ai-list --pending
python3 -m intelligence ai-inspect 1
python3 -m intelligence ai-review 1 approved --reviewer local-editor --rationale "Compared with the archived publication"
python3 -m intelligence ai-review 1 corrected --reviewer local-editor --rationale "Removed unsupported inference" --correction result.json
python3 -m intelligence archive-search "What changed in the coastal turbine proposal?"
python3 -m intelligence archive-ask "Which archived matters concern port permitting?"
python3 -m intelligence ai-usage
```

Run one active AI worker. The worker commits its claim before contacting the provider and commits completion and the original analysis together. A retryable failure can be requeued with `ai-retry` up to the configured attempt limit. A running job left by a stopped worker can be recovered with `ai-retry JOB --interrupted` after verifying the worker has stopped. A provider call interrupted after submission may have incurred charges that the archive cannot observe. The archive records sanitized failure categories and keeps the attempt history.

Search uses case-folded keyword overlap against local document, matter, and analysis content. It returns matched terms, source references, matter timelines and analysis review status. It scans local rows and limits the number of results per type. `archive-ask` returns the same evidence packet for a natural-language question. The baseline has limited recall and does not generate an answer. Coverage depends on documents already ingested into the local archive.

### Hosted research design

Run extraction on an immutable evidence revision in a queue job keyed by revision, provider model, prompt and schema version. Feed bounded text as data to a model with no tools, code execution, trading access or portfolio write privileges. Validate a strict JSON schema server-side with evidence offsets and quotes verified against the retrieved text. Separate observed facts, source-attributed claims and speculative hypotheses. Require uncertainty, status, entities, time horizon and causal transmission path for each hypothesis. Store results separately from source facts and retain provenance and superseded versions. Route uncertain classifications, contradictions and impactful corrections to reviewer approval. Any new provider should implement the same extraction interface, have fixture tests and document its data-use terms and cost limits.

For event studies, join the earliest verified public timestamp to the asset's exchange calendar and consider the next session for after-hours releases. For date-only sources, use a conservative next-session rule and report a sensitivity check. Store when each revision became available, use point-in-time exposure, membership and price vintages, and flag backfilled records without reliable public availability. Predefine event and estimation windows, benchmark and sector-adjusted returns, volatility tests, corporate-action treatment and overlapping-event rules. Use matched historical events with comparable status and context, report uncertainty and correct for multiple testing. Event windows support temporal association. Causal claims require a separately justified identification design.

## Delivery sequence

1. Local archive, official adapter and backfill entry point.
2. Add source coverage, policy-stage links, review tools and ingestion operations.
3. Migrate storage to Postgres and deploy a private web preview with scheduled ingestion, auth, monitoring and tested backups.
4. Add AI extraction, evaluation and human review before publishing hypotheses.
5. Add point-in-time event studies and validated read-only inputs for existing research tools.

## Run the local archive

Run these commands from the repository root. The archive requires only Python 3.9+ and the standard library.

```bash
PYTHONPATH=python-research python3 -m intelligence backfill --start 2024-01-03 --end 2024-01-05
PYTHONPATH=python-research python3 -m intelligence list --start 2024-01-03 --limit 5
PYTHONPATH=python-research python3 -m intelligence history 1
```

The default archive is `data/intelligence.sqlite3`, ignored by Git. Set `--db` before the subcommand to use another file. Backfill is inclusive by publication date, follows the API's cursor links, requests at most seven days at a time, and waits one second between normal requests. It retries transient network and HTTP failures up to twice. Longer rate-limit cooldowns surface as command failures for the scheduler to handle. Pages commit atomically, so rerunning a partially completed interval retains completed work without duplicating unchanged revisions. Retrieval records still track successful replays. Use `Archive.evidence(sha256)` for the original response bytes.

The adapter preserves Federal Register source categories and records a conservative publication status. It retains an effective date only when supplied by the source and leaves event time and publication time unset when unverified. It does not infer that a published rule is currently in force. Original metadata is collected, with links to full documents. To add a source, implement `SourceAdapter.pages(start, end)`, define its stable identity and source metadata, and cover pagination, dates, revisions and malformed responses with fixtures before registering it in the CLI. Never put credential-bearing request URLs into evidence records. Keep AI adapters separate from source adapters.

Classification uses explicit agency action phrases for proposals, final rules, withdrawals, comment extensions, hearings and notices. Correction indicators take precedence. Other or ambiguous actions are marked `needs_review`; the original action and document type remain in the evidence. This metadata is unofficial and legal text should be verified against GovInfo.

The current SQLite archive should be operated with one active ingestion worker. SQLite locks serialize writes, and a lock timeout raises an error for the caller to retry. A deterministic test holds a write lock, observes a failed write, releases it and successfully retries. This does not establish a guarantee for competing concurrent revisions. Replaying a completed page does not add an unchanged revision. There is no persistent backfill cursor.
