<p align="center"><img src="https://doc.infinovae.net/logo.svg" alt="Infinovae" width="96"></p>

# infinovae

The Python client for the [Infinovae](https://www.infinovae.com) REST API.

- **Every public operation, typed**: `client.invoice.list()`, `client.invoice.validate(id, body)`,
  `client.thirdparty.customers.create(body)`: more than 4,000 operations in over 120 modules, named after the
  API's `operationId`s, with their bodies, queries and answers as `TypedDict`s and their
  enumerations as `Literal`s, from Infinovae's public OpenAPI contract, for mypy, pyright and your
  IDE.
- **Synchronous and asynchronous**: `Infinovae` and `AsyncInfinovae` (asyncio or trio), on
  [httpx](https://www.python-httpx.org).
- **The tedious parts handled**: retries on `429` and `503` (honouring `Retry-After`), an
  `Idempotency-Key` on every POST, refusals as typed exceptions, pages walked for you, files both
  ways, exact money arithmetic, webhook signature verification.

Python 3.10 or later.

```sh
pip install infinovae
# with Money.format() (amounts written in a language and a currency):
pip install "infinovae[format]"
```

## Quick start

```python
import os

from infinovae import Infinovae

infinovae = Infinovae(
    base_url="https://erp.example.com",  # your installation; /api/v1 is added
    token=os.environ["INFINOVAE_TOKEN"],  # inv_…
)

page = infinovae.invoice.list({"status": "validated", "late": True})
print(f"{page['meta']['total']} late invoices")

invoice = infinovae.invoice.validate(draft["id"], {"version": draft["version"]})["data"]
```

How the methods are named: an operation `invoice.lines.list` is `client.invoice.lines.list(...)`,
its segments in snake_case (`thirdparty.customers.bulkShare` is
`client.thirdparty.customers.bulk_share(...)`). The arguments are, in order:

1. the path parameters (`id`, then any other `{param}` of the route, in snake_case);
2. the body (a dict) for an operation that takes one, otherwise the query parameters (a dict);
3. keyword options: `query=…` (for an operation that takes both a body and query parameters),
   `idempotency_key=…`, `headers={…}`, `max_retries=…`, `timeout=…`.

Answers are dicts, decoded from the JSON as it comes (`None` for a `204`, a `File` for a
download), typed as the contract says. Each method's docstring shows its route and the permission
the token needs (``POST /invoices/{id}/validate`` · ``invoice:validate``).

A few names Python could not take as they are:

- a segment starting with a digit gets `_` before it: `realestate.results.2044.get` is
  `client.realestate.results._2044.get()`, `twofactor.users.2fa.get` is
  `client.twofactor.users._2fa.get()`;
- a keyword gets `_` after it: `agenda.import` is `client.agenda.import_(body)`; built-in names
  are fine as method names (`list()`, `print()`, `set()`);
- an operation that is also a namespace is a namespace you can call:
  `client.invoice.deposits(id, body)` and `client.invoice.deposits.…`.

For anything the facade does not cover, `client.request(method, path, query=…, json=…,
multipart=…)` calls any route under `/api/v1`.

### Asynchronous

```python
import asyncio

from infinovae import AsyncInfinovae


async def main() -> None:
    async with AsyncInfinovae("https://erp.example.com", token) as infinovae:
        page = await infinovae.invoice.list({"status": "draft"})
        async for customer in infinovae.thirdparty.customers.list_all({"search": "sarl"}):
            print(customer["name"])


asyncio.run(main())
```

The same namespaces, methods and options, awaited. Use either client as a context manager (or
call `close()` / `await aclose()`) to release its connections.

## Authentication

Create a token in Infinovae under **Settings › API › New token**: choose its rights, the entities
it reaches, the addresses allowed and its calls per minute. It is shown once: copy it into your
program's configuration. See [Create and follow tokens](https://doc.infinovae.net/en/api/jetons.html)
in the guide.

```python
Infinovae(base_url, token="inv_…")
# or a function, asked on every call, to read it from a secret store:
Infinovae(base_url, token=lambda: secrets.get("infinovae"))
# AsyncInfinovae also takes an async function.
```

> **Never send a token to a browser.** A token acts in its owner's name, with their rights. Keep
> it in your server's configuration (an environment variable, a secret store), never in a page,
> a JavaScript file or a repository.

## Errors

A refusal raises an `InfinovaeError` built from the API's `application/problem+json` answer, as
the subclass of its status:

```python
from infinovae import ConflictError, InfinovaeError

try:
    infinovae.invoice.validate(invoice_id, {"version": version})
except ConflictError:
    ...  # 409: read the invoice again, and retry
except InfinovaeError as error:
    error.status       # 403
    error.code         # 'auth.forbidden': stable, machine-readable, what to test
    error.detail       # the variable part: a permission, a field, a value; never a sentence
    error.errors       # [FieldError(path, code, message)] for 'request.validation_failed'
    error.retry_after  # seconds, on a 429 or a 503
    error.rate_limit   # RateLimit(limit, remaining, reset)
    error.request_id   # the server's request id, to quote when asking for help
    error.is_forbidden()  # also is_not_found(), is_conflict(), is_validation(), is_rate_limited(), is_unauthorized()
```

| Status | Exception |
|---|---|
| 400 | `ValidationError` (field errors), else `BadRequestError` |
| 401 | `AuthenticationError` |
| 403 | `PermissionDeniedError` |
| 404 | `NotFoundError` |
| 409 | `ConflictError` |
| 429 | `RateLimitError` |
| 5xx | `ServerError` |

No answer at all (the network failed, or the call timed out) raises an
`InfinovaeConnectionError` (`timed_out` tells which; the httpx exception is its `__cause__`).
Wrong arguments (a missing path parameter, an unknown option) raise `ValueError` or `TypeError`.
The codes are listed in the guide: [Error codes](https://doc.infinovae.net/en/api/erreurs.html).

## Pagination

A paged list answers `{"data": [...], "meta": {"total": …, "page": …, "limit": …}}`. Beside each
paged list there is a pager, named after it with `_all`, that fetches page after page as you
iterate:

```python
for customer in infinovae.thirdparty.customers.list_all({"search": "sarl"}):
    print(customer["name"])

drafts = infinovae.invoice.list_all({"status": "draft"}).to_list()  # mind long lists

# AsyncInfinovae: async for …, await ….to_list()
```

Nothing is fetched until you iterate, and each loop starts again from the first page (or from
the `page` given in the query). Lists the contract marks `x-list: false` are answered whole and
have no pager.

## Retries and timeouts

| Answer | Retried |
|---|---|
| `429 Too Many Requests` | always: it is refused before anything runs. Waits `Retry-After` |
| `503 Service Unavailable` | when the request may be sent twice: GET, PUT, DELETE, or any request carrying an `Idempotency-Key` (every POST does) |
| no answer (network failure, timeout) | same as 503 |

Waits double from 0.5 s up to 8 s, with jitter; a `Retry-After` above `max_retry_after_seconds`
(default 60) is not waited for: the exception is raised with `retry_after` set.

```python
Infinovae(base_url, token, max_retries=2, timeout=60.0, max_retry_after_seconds=60)
infinovae.invoice.list({}, max_retries=0, timeout=5.0)
```

`timeout` (seconds, per attempt) applies to the httpx client the library builds. Passing your own
(`http_client=httpx.Client(...)`, or an `httpx.AsyncClient` for `AsyncInfinovae`), for a proxy or
certificates, set its timeout yourself; a call's own `timeout=` still applies. A client given is
not closed by `close()`.

```python
Infinovae(base_url, token, http_client=httpx.Client(timeout=30, proxy="http://proxy:3128"))
```

The token's rate, as the last answer said it (`X-RateLimit-Limit`, `-Remaining`, `-Reset`), is in
`infinovae.rate_limit`. `on_response=` is called with a `ResponseInfo` on every answer, retries
included, to log or measure.

## Idempotency

Every POST is sent with an `Idempotency-Key` of its own (a random UUID), kept across retries: if
an answer is lost and the request sent again, Infinovae answers it as the first time instead of
creating the record twice. Pass your own key to make a retry safe across processes (a queue job
started again), or `False` to send none:

```python
infinovae.invoice.create(body, idempotency_key=f"order-{order.id}")
```

PUT, PATCH and DELETE take a key too when you give one. Keys are kept 7 days by the server; a
refused request is not kept, so it is tried again when re-sent.

## Money

Infinovae keeps amounts as integers in minor units at a fixed scale: amounts 2, unit prices 5,
quantities 3, rates 4 (`12.34` is `1234`). The contract marks money fields `x-money` and quantity
fields `x-quantity`; the generated types say their scale in a comment, and a method's docstring
names the fields of its body that are amounts or quantities. The helpers never go through a float:

```python
from decimal import Decimal

from infinovae import HALF_AWAY, Money, Scale, from_minor, to_minor

to_minor("123.45", 2)                 # 12345
to_minor(Decimal("123.45"), 2)        # 12345
to_minor("0.0125", Scale.UNIT_PRICE)  # 1250
to_minor("1.005", 2)                  # ValueError: more decimals than the scale (pass HALF_AWAY to round)
to_minor(1.5, 2)                      # TypeError: a float is not exact; pass "1.5"
from_minor(12345, 2)                  # '123.45'

total = Money.from_minor(invoice["totals"]["gross"], Scale.AMOUNT)
str(total + Money.parse("0.10", 2))   # exact
total.to_decimal()                    # Decimal('1234.50')
total.format("fr-FR", "EUR")          # '1 234,50 €' (needs infinovae[format])
```

Amounts are taken as strings, integers (of whole units) or `Decimal`s, never floats. `to_minor()`
refuses an integer past 2^53 - 1, which the API would not read exactly. Send `to_minor()` to the
API: a `Money` turns into its decimal string in a request body, and a `Decimal` is refused there.

## Files

Downloads (PDFs, exports, attachments) answer a `File`:

```python
pdf = infinovae.invoice.pdf.get(invoice["id"])
pdf.filename      # from Content-Disposition, e.g. 'FA2612-0001.pdf'
pdf.content_type  # 'application/pdf'
pdf.content       # the bytes
pdf.save_to(Path("/var/invoices") / Path(pdf.filename or "invoice.pdf").name)
```

Uploads take an `Upload`, bytes, a `pathlib.Path` or an open binary file:

```python
from infinovae import Upload

infinovae.invoice.attachments.create(invoice["id"], {"file": Path("/scans/scan.pdf")})
infinovae.invoice.attachments.create(invoice["id"], {"file": Upload.from_bytes(data, "scan.pdf", "application/pdf")})
with open("/scans/scan.pdf", "rb") as scan:
    infinovae.invoice.attachments.create(invoice["id"], {"file": scan})
```

A plain `str` is sent as text, never read as a path. The upload is held in memory while sent
(attachments are limited in size by the server anyway).

## Webhooks

Infinovae signs each delivery: `x-infinovae-signature` is `v1=` followed by the HMAC-SHA256 of
`<x-infinovae-timestamp>.<raw body>` keyed with the webhook's secret. `verify_webhook()` checks it
in constant time (`hmac.compare_digest`), refuses a timestamp more than 5 minutes away, and returns
the delivery:

```python
import os

from flask import Flask, request

from infinovae import WebhookVerificationError, verify_webhook

app = Flask(__name__)


@app.post("/infinovae/webhook")
def webhook():
    try:
        # get_data(): the raw body; the signature is on the exact bytes received.
        event = verify_webhook(request.get_data(), request.headers, os.environ["INFINOVAE_WEBHOOK_SECRET"])
        # tolerance=300 seconds by default
    except WebhookVerificationError as error:
        return "", 401  # error.code says why: 'bad_signature', 'timestamp_out_of_tolerance'…
    if not already_processed(event.delivery):  # the same delivery may come twice
        queue.enqueue(handle, event.event, event.data, event.record)  # answer fast
    return "", 200
```

The body is taken as bytes (or a `str`, as its UTF-8 bytes), the headers as anything with
`items()` (Flask's, Starlette's, `http.server`'s, a dict, a WSGI environ) or pairs (an ASGI scope's),
their names in any case. With FastAPI: `verify_webhook(await request.body(), request.headers,
secret)`. See [`examples/`](examples) and
[Verify the deliveries' signature](https://doc.infinovae.net/en/webhook/signature.html) and
[the events](https://doc.infinovae.net/en/webhook/evenements.html).

## Types

Bodies, queries and answers are `TypedDict`s; mypy and pyright check the keys and values you send,
and know the type of what you read:

```python
customer = infinovae.thirdparty.customers.get(customer_id)["data"]
customer["name"]  # str
customer["typo"]  # mypy: TypedDict "Customer" has no key "typo"
```

The contract's named schemas are importable for your own annotations
(`from infinovae.types import Invoice, Customer`); an operation's own types are in its module
(`from infinovae._generated.invoice import InvoiceValidateBody`). They describe the dicts: nothing
is validated or converted at run time.

## Examples

In [`examples/`](examples): list customers; create a customer, then a quote, and validate it;
issue an invoice and save its PDF; receive webhooks with Flask, FastAPI or Python's own
`http.server`; list late invoices and read their customers concurrently with asyncio.

## Versioning

The library's version is the Infinovae version whose public contract it was generated from:
`infinovae` 0.49.0 is generated from Infinovae 0.49.0 (`infinovae.CONTRACT_VERSION`). Use the
version matching your installation, or an older one: under `/api/v1` nothing a program uses is
removed without being marked `deprecated` for at least two minor versions first, and an
operation's name never changes once published. See
[API versions and removals](https://doc.infinovae.net/en/api/versions.html).

The types follow the contract: new operations and fields come with new versions. Ignore fields
you do not know, and expect values you do not know in enumerations.

## Size

The generated code is about 7.2 MB in 130 modules (0.8 MB as a wheel): one module per Infinovae
module, imported only when used. `client.invoice` imports the `invoice` module, not the others.
Each module holds its types once and its namespaces twice, for `Infinovae` and `AsyncInfinovae`;
the hand-written layer is about 70 kB.

## For the maintainer: publishing

Releases are published to PyPI by [`.github/workflows/release.yml`](.github/workflows/release.yml)
when a tag `v<version>` is pushed, with PyPI's trusted publishing (no token stored). It needs:

1. the GitHub repository `infinovae/infinovae-python`, with an environment named `pypi`
   (**Settings › Environments**; restrict it to tags `v*`, and add required reviewers if wanted);
2. on [pypi.org](https://pypi.org), signed in, a trusted publisher for the project `infinovae`
   (**Your projects › Publishing**, or, before the first release, **Add a new pending publisher**):
   owner `infinovae`, repository `infinovae-python`, workflow `release.yml`, environment `pypi`.

To release a new Infinovae version: `python scripts/generate.py` against its contract, set
`__version__` in `src/infinovae/_version.py` to it (a test checks it is `CONTRACT_VERSION`), add a
CHANGELOG entry, commit, tag `v<version>`, push the tag. The workflow checks the tag is the
version, runs the checks, builds and publishes.

## License

[MIT](LICENSE). Infinovae itself is licensed under the AGPL; calling its API from your program does
not make your program a derivative work of it.
