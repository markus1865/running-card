## What changes

<!-- One or two sentences. -->

## Why

<!-- The problem or the request. Link the issue. -->

## Test

I ran these commands and I looked at the PNG files:

1. `python -m py_compile running_card.py examples/make_examples.py`
2. `python -m pytest -q`
3. `python running_card.py examples/demo.gpx --output /tmp/demo.png`
4. `python running_card.py examples/dagersheim-waldlauf.fit --output /tmp/race.png`

## Checks

1. [ ] The README matches the new behaviour.
2. [ ] I added or updated a test when the behaviour changed.
3. [ ] I ran `python examples/make_examples.py` when the card output changed.
4. [ ] The change needs no new dependency, or the README lists the dependency.
5. [ ] The `test` check passes.

## Review

1. One approval is needed.
2. The `test` check must pass.
3. Each review thread is resolved.
4. The repository owner can bypass these rules.

## Security

Do not report a security problem in a public pull request. Read `SECURITY.md`.
