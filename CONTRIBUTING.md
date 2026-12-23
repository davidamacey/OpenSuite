# Contributing to OpenSuite

Thank you for helping. OpenSuite is released under the
[GNU Affero General Public License v3.0](LICENSE); a contribution is offered under the same licence,
and by sending it you say that you have the right to.

## Report a problem or suggest something

Open an issue with the bug report or feature request template. Report a vulnerability privately, as
[SECURITY.md](SECURITY.md) says.

This repository is public: leave LAN addresses, host names, e-mail addresses, personal names,
credentials and your own media or transcripts out of issues, logs and screenshots.

## Send a change

1. Fork and create a branch from `main`.
2. Set up the tools:

   ```bash
   python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
   (cd frontend && npm ci)
   (cd docs-site && npm ci)
   .venv/bin/pre-commit install
   ```

   Put [hadolint](https://github.com/hadolint/hadolint/releases/tag/v2.17.0) 2.17.0 on your `PATH`;
   the Dockerfile hook runs it, and CI uses that version.
3. Add or change tests with the code, and see a new test fail before your fix.
4. Run the checks:

   ```bash
   .venv/bin/pre-commit run --all-files
   .venv/bin/pre-commit run --all-files --hook-stage pre-push
   .venv/bin/pytest
   (cd frontend && npm test && npm run build)
   ```

5. Open a pull request against `main`.

Commits follow [Conventional Commits](https://www.conventionalcommits.org/), and hooks are never
skipped. The rules for the code are in the docs:
[contributing](docs-site/docs/development/contributing.md) and
[testing](docs-site/docs/development/testing.md).
