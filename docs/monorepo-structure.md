# Monorepo Structure

The repository keeps its existing `oxblood-*` runtime names and API paths. The
first monorepo phase only separates deployable applications from shared
infrastructure and scenario content:

```text
apps/
  api/       FastAPI service (also serves the web UI at /app/), migrations, API tests, and API scripts
  web/       React UI (Vite, TypeScript, Tailwind); built into the API image
deploy/      Compose files (everyday, demo, production), the env example and the backup unit
docs/        Guides and runbooks
scenarios/   Scenario catalog (YAML scenarios)
schemas/     Shared JSON schemas
scripts/     Setup, backup, and repository maintenance shell commands
templates/   Proxmox template manifest.yaml, Windows autounattend and cloud-init files
tools/       Provisioning, validation, and operational tools
tests/       Cross-application and repository smoke tests
assets/      Diagrams and the screenshots shown in the README
```

The API image is built from the repository root so it can bundle `schemas/`, `scenarios/`,
`templates/manifest.yaml` and the web UI: a first build stage compiles `apps/web` and the result is
baked in. The everyday Compose file mounts the repository root read-only at `/workdir` only for the
setup/cleanup tooling.

Future infrastructure services can move under an `infrastructure/` directory
as a separate change. This phase intentionally leaves runtime behavior,
container names, image names, VM names, scenario identifiers, and public API
routes unchanged.
