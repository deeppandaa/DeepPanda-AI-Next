# Scrapling decision note

- Canonical source: `https://github.com/D4Vinci/Scrapling`; GitHub API identifies public Python repository, default branch `main`; reviewed 2026-10-05.
- Domain: Python web-scraping framework spanning parsing, fetchers, adaptive element selection, and spider/crawl workflows.
- Decision fit: evaluate when a project needs structured extraction across multiple pages or changing DOMs; use the simplest compliant fetcher first, then add crawl/browser machinery only when required.
- Architecture evidence: `README.md` describes `Fetcher`/sessions, `DynamicFetcher`, spiders, async crawling, checkpoint resume, and MCP/RAG integrations; its source tree separates parser, fetcher, and spider concerns.
- Constraints: repository license is BSD-3-Clause. Scraping must respect site terms, robots policies, privacy, and applicable law. Do not select it on claims about bypassing anti-bot controls; prefer official APIs and permission-based access.
- Evidence freshness: README and GitHub metadata reviewed 2026-10-05. Verify current APIs, optional dependencies, and target-site rules before implementation.
