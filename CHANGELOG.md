# Changelog

The version of this library is the version of Infinovae whose public
contract it was generated from.

## 0.74.0 — 2026-12-25

Generated from Infinovae 0.74.0's public contract.

## 0.73.0 — 2026-12-24

Generated from Infinovae 0.73.0's public contract.

## 0.72.0 — 2026-12-23

Generated from Infinovae 0.72.0's public contract.

## 0.71.0 — 2026-12-21

Generated from Infinovae 0.71.0's public contract.

## 0.70.0 — 2026-12-20

Generated from Infinovae 0.70.0's public contract.

## 0.69.0 — 2026-12-20

Generated from Infinovae 0.69.0's public contract.

## 0.67.0 — 2026-12-20

Generated from Infinovae 0.67.0's public contract.

## 0.66.0 — 2026-12-19

Generated from Infinovae 0.66.0's public contract.

## 0.65.0 — 2026-12-18

Generated from Infinovae 0.65.0's public contract.

## 0.64.0 — 2026-12-17

Generated from Infinovae 0.64.0's public contract.

## 0.63.0 — 2026-12-17

Generated from Infinovae 0.63.0's public contract.

## 0.62.0 — 2026-12-17

Generated from Infinovae 0.62.0's public contract.

## 0.61.0 — 2026-12-17

Generated from Infinovae 0.61.0's public contract.

## 0.60.0 — 2026-12-16

Generated from Infinovae 0.60.0's public contract.

## 0.59.0 — 2026-12-16

Generated from Infinovae 0.59.0's public contract.

## 0.58.0 — 2026-12-16

Generated from Infinovae 0.58.0's public contract.

## 0.57.0 — 2026-12-15

Generated from Infinovae 0.57.0's public contract.

## 0.56.0 — 2026-12-15

Generated from Infinovae 0.56.0's public contract.

## 0.55.0 — 2026-12-15

Generated from Infinovae 0.55.0's public contract.

## 0.54.0 — 2026-12-14

Generated from Infinovae 0.54.0's public contract.

## 0.53.0 — 2026-12-14

Generated from Infinovae 0.53.0's public contract.

## 0.52.1 — 2026-12-13

Generated from Infinovae 0.52.1's public contract.

## 0.52.0 — 2026-12-13

Generated from Infinovae 0.52.0's public contract.

## 0.51.0 — 2026-12-13

Generated from Infinovae 0.51.0's public contract.

## 0.50.0 — 2026-12-12

First release, generated from Infinovae 0.50.0's public contract.

- Every public operation (more than 4,000 in over 120 modules) as a method named after its
  `operationId` in snake_case: `client.invoice.validate(id, body)`, with
  `TypedDict`s for bodies, queries and answers and `Literal`s for
  enumerations (mypy, pyright, IDEs).
- Two clients on httpx: `Infinovae` and `AsyncInfinovae` (asyncio or trio).
- Retries on 429 (honouring `Retry-After`), 503 and network failures, for
  requests that may be sent twice; an `Idempotency-Key` on every POST.
- `InfinovaeError` from `application/problem+json`, raised as the subclass
  of its status (`NotFoundError`, `ConflictError`, `ValidationError`…), with
  `is_not_found()`, `is_conflict()`, `is_validation()`, `is_rate_limited()`.
- The token's rate from `X-RateLimit-*` (`client.rate_limit`).
- Pagers beside paged lists: `for invoice in client.invoice.list_all()`,
  `async for` with `AsyncInfinovae`.
- Files: downloads as `File` (file name from `Content-Disposition`),
  uploads from bytes, a path, an open file or an `Upload`.
- `Money`, `to_minor()`, `from_minor()`: amounts in minor units from
  strings, integers or `Decimal`s, never floats.
- `verify_webhook()` and `sign_webhook()`.
