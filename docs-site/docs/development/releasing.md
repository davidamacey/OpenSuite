---
sidebar_position: 5
---

# Releasing

A release is one commit on `main` that passed every check, an annotated tag on it, a GitHub release
and the three images on Docker Hub. Versions follow
[Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## 1. Set the version

```bash
echo X.Y.Z > VERSION
# Then the same number in backend/opensuite/__init__.py and pyproject.toml.
(cd frontend && npm version X.Y.Z --no-git-tag-version)
(cd docs-site && npm version X.Y.Z --no-git-tag-version)
PYTHONPATH=backend .venv/bin/python -m opensuite.export_openapi
(cd frontend && npm run types)
.venv/bin/python scripts/docs_reference.py
.venv/bin/pytest tests/unit/test_version.py
```

The last command fails while one of the places still says something else.

## 2. Write the changelog

In `CHANGELOG.md`, move what is under **Unreleased** to a section `[X.Y.Z] - date` and update the
links at the end. Commit all of it.

## 3. Check the commit

```bash
scripts/wave.sh all
```

It needs Docker, Trivy, Chromium and the embedding weights. Fix a failure and run it again; do not
release around it. Then merge to `main`, push and wait until the `ci` and `docs` workflows are green.

Read `scripts/release/trivy-allowlist.txt` and delete the lines whose fix has shipped.

## 4. Try a fresh install

On a machine or virtual machine without a running OpenSuite (the stack's name and ports are fixed),
clone the commit and follow [install](../getting-started/install.md) and
[first run](../getting-started/first-run.md) as written.

## 5. Tag and publish

```bash
git tag -a vX.Y.Z -m "OpenSuite X.Y.Z"
git push origin vX.Y.Z
gh release create vX.Y.Z --verify-tag --title "OpenSuite X.Y.Z" --notes-file NOTES.md
```

`NOTES.md` is the version's changelog section, saved to a file that is not committed.

## 6. Publish the images

From a clean checkout of the tag, signed in to Docker Hub:

```bash
scripts/release/build_push.sh
```

It builds `davidamacey/opensuite-api`, `-web` and `-postgres`, tags each with `VERSION` and
`latest`, and scans each with Trivy. Nothing is pushed unless all three pass. `--no-push` stops after
the scan.
