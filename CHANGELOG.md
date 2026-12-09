# Changelog

All notable changes to PyArch-CLI are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/);
versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.4.2] - 2026-12-09

### Added

- `pyarch --version` (`-V`).
- `pyarch init` without a name asks for the project name and database
  (only in an interactive terminal).
- `pyarch db init` and `pyarch db upgrade` work for SQLite projects: they run
  Alembic locally, without Docker.
- `pyarch add cache <module>` enables Redis caching for an already generated
  module. It refuses when the module files were edited after generation.
- Commands print next steps: `init`, `generate module`, `add integration`,
  `add cache`, `db init`.
- `generate module` shows the normalized module name and the URL prefix.
- The manifest records protected modules (`protected_modules`); `pyarch info`
  shows protected and cached modules.
- End-to-end test suite (`tests/e2e`) that drives the real CLI: generation,
  rollback of failed commands, and the generated Docker Compose stack.
  Run with `uv run pytest -m e2e`; CI runs it in a separate `e2e` job.
- `CHANGELOG.md` and a release checklist in `docs/development.md`.

### Changed

- Output of `uv`, `alembic` and `docker` is hidden behind a progress spinner;
  when a command fails, its last 40 output lines are shown with the error.
- Postgres database commands check that Docker is installed and running first.
- CLI help no longer says "Layered".

### Fixed

- mypy errors in source editing and integration tests.

## [0.4.1] - 2026-11-30

### Fixed

- `generate module` rejects a module whose table or URL prefix collides with an
  existing module or with the auth tables (`users`, `refresh_sessions`).
- `PATCH` with `"title": null` returns 422 instead of 500.
- The generated CI workflow passes: it sets the environment, starts a Postgres
  service, and generates auth keys.
- An unavailable Redis no longer slows every request: connection retries are off
  and Redis is skipped for `REDIS__FAILURE_COOLDOWN_SECONDS` after a failure.
- `docker compose` starts the `api` service after `redis`.
- File system errors are reported without a traceback; the rollback error is not masked.
- The generated README runs the app with `uvicorn`.
- mypy passes on the generated `tests/conftest.py`.
- `init` rejects invalid project names and refuses to create a project inside another one.
- The CLI exits quietly when stdout is closed (for example, `| head`).

### Changed

- README split into user documentation under `docs/`.

[Unreleased]: https://github.com/Allcode-1/pyarch/compare/v0.4.2...HEAD
[0.4.2]: https://github.com/Allcode-1/pyarch/compare/v0.4.1...v0.4.2
[0.4.1]: https://github.com/Allcode-1/pyarch/compare/v0.4.0...v0.4.1
