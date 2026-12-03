# OpenBB decision note

- Canonical source: `https://github.com/openbq-org/OpenBB` (GitHub API resolved the supplied `OpenBB-finance/OpenBB` URL to this current owner/name); default branch `develop`; reviewed 2026-10-05.
- Domain: Open Data Platform for financial analysts, quants, and AI agents; integrates data providers and exposes data to Python, REST/API, workspace, and agent surfaces.
- Decision fit: evaluate for financial-data integration/research tooling where multiple providers and a reusable data layer matter; do not confuse the open-source data platform with every feature of the separate hosted Workspace product.
- Evidence: canonical repository README describes ODP integration and an API backend; README identifies `pip install openbb` and a local API example.
- Constraints: GitHub API license field is `Other` / `NOASSERTION`; license compatibility is unverified here. Provider data may be licensed, incomplete, delayed, or inaccurate. Financial-data output is not investment advice.
- Evidence freshness: canonical repo API and README reviewed 2026-10-05. Recheck repository identity, component-specific licenses, provider terms, and data coverage before adoption.
