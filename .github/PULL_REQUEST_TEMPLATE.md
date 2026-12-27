## Summary

<!-- What does this PR change and why? -->

## Security checklist

- [ ] No secrets, tokens, private keys, or `.env` files committed
- [ ] No AWS/xAI credentials or long-lived bearer tokens in docs or scripts
- [ ] No client data, private cases, client archives, client configuration, or unapproved projects/pages
- [ ] Dependency changes reviewed (lockfile / Dependabot)
- [ ] Destructive or remote-exec paths remain guarded (auth, path jail, confirm flags)

## Test plan

- [ ] `uv run pytest -q`
- [ ] `uv run python -m vcfd.repo_guard check-tree`
- [ ] (If CFD-related) mock and/or Docker OpenFOAM smoke as appropriate
