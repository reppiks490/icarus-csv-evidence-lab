# Provenance Contract

The `scan` output is a structural evidence record, not an import approval. It includes byte size, SHA-256, original header positions, logical CSV row count, parser findings, a rough OHLC-like role, and explicit `unverified` provenance fields. Identical hashes identify identical bytes, **not** equivalent market meaning; different hashes may still represent overlapping dates or a later export.

Before a source can influence a backtest, candidate selection, or live decision, a separate signed-off source record must identify:

1. Exact provider, exchange, symbol, contract or continuous-contract convention, and license/redistribution scope.
2. Chart representation (standard OHLC, Heikin Ashi, Renko, footprint, TPO, session profile, etc.), construction parameters, and whether prices are executable.
3. Interval and timestamp meaning (bar open/close, source timezone), RTH/ETH calendar, holiday handling, adjustment and roll rules.
4. Original file SHA-256, export time, publisher/version, parent archive/member, and immutable source URI or local intake ID.
5. First-known availability for **each feature or event** used in a decision. Historical bar timestamps alone do not prove what a live trader could have known. Revised data require revision/receipt history or must be excluded from point-in-time tests.
6. Whether this is raw observed market data, derived chart data, or clearly synthetic fixture data. A derived candle is not an authenticated trade tape or level-2 order book.

Approval states should be `quarantined`, `structurally_checked`, `identity_verified`, `point_in_time_verified`, and only then a separately authorized `research_eligible` or `execution_eligible`. A parser result may advance at most to `structurally_checked`; this CLI intentionally leaves every file quarantined.

## Point-in-time decision frames

`scan` has no as-of notion, so it cannot answer what a decision at a past instant could
have known. `csv_evidence.pointintime.decision_frame` (CLI: `as-of`) answers only that,
and fails closed:

- every row must carry an explicit, timezone-aware availability instant; a bar timestamp
  is never treated as availability;
- rows whose availability is after the decision instant are excluded from the frame, so
  editing or inserting later rows and later revisions cannot move the decision hash;
- `source_id`, `asset`, `timezone`, `schema_version` and `revision` must be declared by
  the caller, because no CSV can prove them; a missing declaration yields
  `eligible=false` and `decision_sha256=null`;
- missing, naive, ragged, duplicated-revision, out-of-order availability or unparseable
  inputs also yield `eligible=false` rather than a partial identity.

A clean frame is evidence for one decision instant only. It is not source approval, not
point-in-time verification of the provider, and never execution authority. Use
`--require-eligible` to make a non-eligible frame fail a pipeline.

**Owner involvement:** most hashes, schemas, and duplicate groups can be generated automatically. Only chart/account facts that are not embedded in the file need confirmation from TradingView export settings, provider documentation, or a trusted collection log. Do not ask the owner to hand-label hundreds of files. Cluster by schema, name, and export batch, then ask about ambiguous groups. Account keys must never be put in a source record.
