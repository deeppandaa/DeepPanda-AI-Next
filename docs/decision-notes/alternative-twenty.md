# Twenty decision note

- Canonical source: `https://github.com/twentyhq/twenty`; GitHub API identifies a public TypeScript repository, default branch `main`; reviewed 2026-10-05.
- Domain: customizable CRM building blocks, including objects, fields, views, workflows, and agents; README presents apps/configuration as code.
- Decision fit: evaluate for CRM/custom business-object workflows that need a self-hostable or extensible product and a TypeScript/NestJS/React stack.
- Architecture evidence: README identifies Nx, NestJS, PostgreSQL, Redis, React, and app extension tooling; local stack and self-hosted deployment require separate setup.
- Constraints: GitHub API license field is `Other` / `NOASSERTION`; do not assume a permissive open-source license from the screenshots or repository description. Verify the license for the exact edition/components before reuse. CRM migration and data model fit need a separate assessment.
- Evidence freshness: canonical repository README/API reviewed 2026-10-05; recheck current edition, extension API, and license.
