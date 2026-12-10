# Local data

QuantLab's research data directory is ignored by Git so raw datasets and API keys are not accidentally committed. The daily Fama/French factor archive is retrieved with:

```bash
python3 python-research/fetch_french_factors.py
```

The fetcher writes a local JSON manifest with source URL, UTC retrieval time, size, units, and SHA-256. Run the descriptive study with:

```bash
python3 python-research/analyze_market_returns.py
```

The analysis targets `Mkt-RF`, the market's excess return over the risk-free rate. It does not treat that as a total-return index. Review the source's current definitions and reuse terms before redistributing raw data. The library notes that historical files may be revised as source databases change.
