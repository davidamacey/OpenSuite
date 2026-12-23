## Description

<!-- What does this change, and why? -->

Closes #

## Testing

<!-- The commands you ran and what they showed. -->

- [ ] `.venv/bin/pre-commit run --all-files`, at both stages
- [ ] `.venv/bin/pytest`
- [ ] `(cd frontend && npm test && npm run build)`, if the web app changed
- [ ] `scripts/wave.sh db`, if queries or migrations changed

## Checklist

- [ ] New behaviour has a test that failed without it
- [ ] Docs are updated, and generated pages regenerated
- [ ] Nothing private is in the diff: addresses, host names, names, e-mails, credentials
- [ ] I offer this contribution under the AGPL-3.0, as [CONTRIBUTING.md](../CONTRIBUTING.md) says
