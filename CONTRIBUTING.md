# Contributing to `rh`

Run the checks below before every commit/push. The first four are enforced by
`.pre-commit-config.yaml` and `.github/workflows/ci.yml`; the last three are the
release checklist.

## One-time setup

```bash
uv sync --extra dev            # pytest, pyflakes, build, ruff, ty, pre-commit
uv run pre-commit install      # install .git/hooks/pre-commit
```

Run all hooks manually with:

```bash
uv run pre-commit run --all-files
```

## Before every commit

1. **Ruff format** — format Python with the repo's ruff version:

   ```bash
   uv run ruff format .
   uv run ruff format --check .
   ```

2. **Type check** — `ty check` must report no diagnostics (the pre-commit hook
   and CI run it across `src/rh` and `tests`):

   ```bash
   uv run ty check
   ```

3. **Tests** — the full pytest suite must pass:

   ```bash
   uv run pytest -q
   ```

4. **CI rules** — mirror `.github/workflows/ci.yml` locally before pushing:
   - Python 3.11, 3.12 and 3.13 must pass (CI matrix);
   - `uv run pyflakes src/rh tests`;
   - `uv build` succeeds (sdist + wheel in `dist/`);
   - `uv run ruff format --check` and `uv run ty check` pass.
   The pre-commit hooks run the same project-wide checks; the Python matrix and
   the workflow itself are checked by CI after push.

5. **Version bump** — keep the version single-sourced and consistent in
   `pyproject.toml`, `src/rh/__init__.py`, and `uv.lock` (`uv lock` refreshes the
   lockfile):
   - **+0.0.1** (patch) for small bug fixes and internal/tooling changes;
   - **+0.1.0** (minor) for a major feature release;
   - **+1.0.0** (major) for a breaking release.

   ```bash
   uv lock                       # after editing pyproject.toml version
   uv run rh --version           # smoke-check the bumped version
   ```

6. **Changelog, README and docs** — update all three to match the change:
   - add a dated `## [X.Y.Z] — YYYY-MM-DD` section to `CHANGELOG.md` (Added /
     Changed / Fixed / Docs), plus any `[X.Y.Z]` compare link at the bottom;
   - update `README.md` command tables, install instructions and development
     notes when behavior, flags or defaults changed;
   - update `src/rh/skills/research-helper/SKILL.md` and `docs/` when the agent
     contract, phases, artifacts or workflows changed.

7. **Tag change with publish** — release from a clean, green `main`:
   - commit the version bump + changelog/docs, then push `main`;
   - create and push the matching tag (tags use `vX.Y.Z`):

     ```bash
     git tag -a vX.Y.Z -m "vX.Y.Z"
     git push origin main --follow-tags
     ```

   - create the GitHub Release for that tag (`gh release create vX.Y.Z
     --generate-notes`); publishing the release runs
     `.github/workflows/publish.yml` to build and publish to PyPI (or run the
     workflow manually with `workflow_dispatch`);
   - verify the published package and install smoke test:

     ```bash
     uv build
     uv tool install --force rh-cli
     rh --version
     ```

## Scope of the pre-commit hooks

- `ruff-format`: formats staged Python files (auto-fixes and asks you to re-stage).
- `ty-check`: full-project type check.
- `tests`: full `pytest -q` suite.
- `pyflakes`: CI lint over `src/rh` and `tests`.
- `build`: `uv build` package smoke check (CI rule).

Release steps 5–7 (version/changelog/docs/tag/publish) remain manual reviewable
steps; do not tag or publish from a dirty or failing tree.
