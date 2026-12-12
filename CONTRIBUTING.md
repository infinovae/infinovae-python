# Contributing

Thank you for helping. A few rules keep this library in step with Infinovae.

## The generated code is never edited by hand

Everything under `src/infinovae/_generated/` is written by
`scripts/generate.py` from Infinovae's public contract
(`packages/contracts/openapi.public.json` in the Infinovae repository). A
wrong type or a missing operation is fixed:

- in Infinovae, when the contract says it wrong (the route's schema); or
- in `scripts/generate.py`, when the generation is at fault;

then generated again. A pull request changing `src/infinovae/_generated/` by
hand is not merged, and the tests fail when the generated code is not what
`scripts/generate.py` writes from the contract next door.

```sh
# with Infinovae checked out next to this repository (../infinovae):
python scripts/generate.py
# or with a contract elsewhere:
python scripts/generate.py path/to/openapi.public.json
INFINOVAE_CONTRACT=path/to/openapi.public.json python scripts/generate.py
```

The generator needs only Python 3.10 or later and its standard library.
It refuses, rather than writing code that would not work, a duplicate name,
a name Python cannot take, two names that become the same in snake_case, a
pager colliding with an operation, two classes of the same name, or a
namespace that would shadow a member of the clients.

The generated code is committed: users install from PyPI and never
generate.

## The hand-written layer

`src/infinovae/_client.py` (both clients: requests, retries, idempotency,
errors, pages), `_files.py`, `_money.py`, `_webhook.py`, `_errors.py`,
`_pager.py`, `_types.py`. It depends only on httpx (and anyio and
typing_extensions, which httpx brings). Keep it that way. A change to the
synchronous client is a change to the asynchronous one too: they share
everything but the sending loop.

The same layer exists in the JavaScript and PHP libraries: a change of
behaviour here (a retry rule, a helper) is a change to make there too.

## Checks

```sh
python3 -m venv .venv
.venv/bin/pip install -e . --group dev   # pip 25.1 or later
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy        # strict, the generated code and tests/test_types.py included
.venv/bin/pytest      # unit tests; the integration test is skipped
.venv/bin/python -m build
```

The integration test runs against an Infinovae installation of your own,
read-only: give it a read-only token of a test installation.

```sh
INFINOVAE_URL=https://test.example.com INFINOVAE_TOKEN=inv_… .venv/bin/pytest -m integration
```

## Commits

English messages, signed off (`git commit -s`): by signing off you certify
the [Developer Certificate of Origin](https://developercertificate.org/).
