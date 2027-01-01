# Local data

QuantLab's raw research datasets are ignored by Git.

**Reuse policy reviewed December 21, 2026:** the [official French Data Library](https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/data_library.html) permits academic-style analysis and derived figures but explicitly prohibits redistribution, including in distributed software. The three downloaded ZIP archives and row-level/reconstructable series are for local research only. Do not include them in Git, a container image, CI artifacts or a hosted API. Keep the hosted build fetch flag at `0`. Retain the provenance manifests and attribute the original source. See [the hosted-pilot data policy](../docs/hosted_pilot_checklist.md#e-market-data-rights-and-permitted-demo-scope).

The daily Fama/French factor archive is retrieved locally with:

```bash
python3 python-research/fetch_french_factors.py
```

The fetcher writes a local JSON manifest with source URL, UTC retrieval time, size, units, and SHA-256. Run the descriptive study with:

```bash
python3 python-research/analyze_market_returns.py
```

The analysis targets `Mkt-RF`, the market's excess return over the risk-free rate. It does not treat that as a total-return index. Review the source's current definitions and reuse terms before redistributing raw data. The library notes that historical files may be revised as source databases change.

The independent VaR comparison also fetches the daily 25 size/book-to-market portfolios:

```bash
python3 python-research/fetch_french_25_portfolios.py
python3 python-research/compare_var_research.py
```

Raw archives remain local and ignored by Git; their provenance manifests are small JSON files that can be tracked. The 25-portfolio experiment uses a synthetic equal-weighted daily composite and is documented in `docs/var_validation_study.md`.

For daily factor regressions, fetch the distinct FF5 archive and run the all-portfolio comparison with:

```bash
python3 python-research/fetch_french_five_factors.py
python3 python-research/run_factor_universe.py --factor-set ff5 --output work/factor_universe_ff5.csv
```

The FF5 fetcher writes the columns Mkt-RF, SMB, HML, RMW, CMA, and RF with a separate provenance manifest. The three-factor archive does not include RMW or CMA. The cross-portfolio CSV and its sidecar contain 25 portfolios, model comparisons, chronological holdout metrics, and source hashes; methods and interpretation are documented in `docs/factor_analysis_engine.md`.
