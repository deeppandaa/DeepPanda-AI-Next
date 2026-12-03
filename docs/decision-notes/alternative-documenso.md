# Documenso decision note

- Canonical source: `https://github.com/documenso/documenso`; GitHub API identifies it as public, active, TypeScript, default branch `main`; README and API reviewed 2026-10-05.
- Domain: open-source electronic document signing, positioned by its maintainers as a DocuSign alternative; supports self-hosting.
- Decision fit: evaluate for document-signing workflows where ownership/self-hosting and an auditable TypeScript application matter.
- Architecture/operations evidence: README lists TypeScript, React Router v7, Hono, Prisma, PostgreSQL, email templates, PDF/signature libraries; local development requires Node.js 24+ and PostgreSQL, with Docker optional.
- Constraints: GitHub reports AGPL-3.0. Review network-use obligations and current terms with counsel before modifying/hosting it as part of a product. The README says external pull requests are currently limited; verify current contribution policy.
- Do not infer: repository popularity or promotional comparisons do not prove compliance, signature validity in a particular jurisdiction, or lower operating cost.
- Evidence paths: `README.md`, `LICENSE`; official docs at `https://docs.documenso.com/`.
