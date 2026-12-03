# Coolify decision note

- Canonical source: `https://github.com/coollabsio/coolify`; GitHub API identifies public PHP repository, default branch `main`; reviewed 2026-10-05.
- Domain: self-hostable PaaS/control plane for deploying applications, databases, and services to servers reachable over SSH.
- Decision fit: evaluate when the requirement is self-managed deployment on a VPS/bare metal and the team accepts server operations. It is not automatically a like-for-like replacement for serverless platforms.
- Architecture evidence: README lists Git providers, Docker/Nixpacks/Railpack build paths, services, domains/HTTPS, logs, backups, webhooks, API/CLI/MCP, and multi-server management.
- Constraints: repository license is Apache-2.0. Self-hosting shifts patching, backups, monitoring, secrets, network security, and recovery responsibilities to the operator; follow current installation docs rather than blindly piping an install script.
- Evidence freshness: README and GitHub metadata reviewed 2026-10-05; pricing and supported versions must be rechecked at decision time.
