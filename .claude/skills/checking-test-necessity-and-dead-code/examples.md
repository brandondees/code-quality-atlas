# Examples — checking-test-necessity-and-dead-code

Report each unnecessary test or dead symbol as its own numbered finding, and open every one with **the evidence: the search you ran (the names you searched for, where, what was found) for dead code, or the plausible mutation the test would survive for a test that cannot fail.** A finding without its search or its mutation is a suspicion and does not belong here. A symbol that is an entry point, framework-registered, exported public API, or reached by reflection or a name-built registry is reachable by construction and is not reported; say so in one line when you exempt one. A symbol with no caller in this checkout but possible consumers outside it is reported as "no caller in this checkout", with that caveat, never as proven dead. Test quality problems in a test that *can* fail (implementation coupling, sleeps, over-mocking) belong to the test-quality lens, not here. Reporting nothing takes two forms. When the change adds tests or symbols or orphans code and every one earns its place, the entire response is exactly "No findings". "Not applicable:" is reserved for a change that touches no test file, adds no function, class, parameter, flag or config key, and removes no code path — a docs-only or comment-only change. A refactor that adds helpers, a new route handler, a test that can fail, or a deletion whose references are all gone all *apply*: when each earns its place the answer is "No findings", never "Not applicable".

## Contents

- [Bad → finding (orphaned by this diff)](#bad--finding-orphaned-by-this-diff)
- [Bad → finding (added, never referenced)](#bad--finding-added-never-referenced)
- [Bad → finding (a test that cannot fail)](#bad--finding-a-test-that-cannot-fail)
- [Bad → finding (a regression test that cannot fail)](#bad--finding-a-regression-test-that-cannot-fail)
- [Bad → finding (a duplicate test)](#bad--finding-a-duplicate-test)
- [Bad → finding (an unreachable branch tested by mocking)](#bad--finding-an-unreachable-branch-tested-by-mocking)
- [Bad → not dead code (a live reference to a deleted symbol)](#bad--not-dead-code-a-live-reference-to-a-deleted-symbol)
- [Delegating → a real test with a real problem](#delegating--a-real-test-with-a-real-problem)
- [Good → no finding (reachable by construction)](#good--no-finding-reachable-by-construction)
- [Good → no finding (every addition earns its place)](#good--no-finding-every-addition-earns-its-place)

## Bad → finding (orphaned by this diff)

**Bad:** a PR replaces the retry loop in `client/fetch.py` with a call to the new `http_retry` helper and deletes the loop. `_backoff_delay(attempt)` in `client/backoff.py` is untouched.

**Findings (Minor).**

1. `client/backoff.py:12` `_backoff_delay` has no caller left.
   Searched `_backoff_delay` (and `backoff_delay`) across the checkout, tests and docs: its definition and `tests/test_backoff.py::test_delay_grows`, nothing else. The loop this diff removes was its last caller; the test keeps it alive.
   Remove the function and the test in this change.

The diff points straight at orphaned code: for each call site removed, search what it called.

## Bad → finding (added, never referenced)

**Bad:** a diff adds `normalize_tenant_id(raw, strict=False)` to `tenants/ids.py` with two unit tests; the PR says "groundwork for the import work".

**Findings (Minor).**

1. `tenants/ids.py:30` `normalize_tenant_id` has no caller outside its own tests.
   Searched the name and `normalize_tenant` across src, tests and docs: only the definition and `tests/test_ids.py:8,15`. No caller exists in this checkout.
   Remove it until the import work lands, or land it with its first caller. Whether the abstraction was worth building is the restraint lens's call.

## Bad → finding (a test that cannot fail)

**Bad:** a new test `test_save` sets `repo.save.return_value = 5` on a mock, calls `svc.save(x)` and asserts `repo.save.return_value == 5`; the result of `svc.save(x)` is never read.

**Findings (Minor).**

1. `tests/test_service.py:21` `test_save` cannot fail for a defect in `Service`.
   It asserts only the canned value the test itself placed on the mock, and never reads the result of `svc.save(x)`. Mutation it survives: any change to `Service.save` at all — returning `None`, passing the wrong argument, skipping the call — because nothing the code does is observed.
   Assert the result of `svc.save(x)` or the arguments `repo.save` receives, or delete the test.
   A test that asserts the *forwarded* value (`assert svc.save(x) == 5`) can fail — returning `None` breaks it — so it is not this finding; any argument-coverage gap in it is the test-quality lens's.

If the test is the only regression test for a bug fix, it is Major, and the missing real regression test is the test-quality lens's finding too.

## Bad → finding (a regression test that cannot fail)

**Bad:** a bug-fix PR for an off-by-one in `paginate()` adds `test_paginate_works`, which calls `paginate(items, page=1, size=10)` and asserts `len(result) <= 10`. The bug was on the last page (page 3 of 25 items dropped 5 items).

**Findings (Major).**

1. `tests/test_paginate.py:9` `test_paginate_works` cannot fail on the bug it was added for.
   Page 1 was never affected, and an upper bound holds even for an empty result. Mutation it survives: revert the fix, so the last page drops items again — the test still passes.
   A bug fix's regression test that cannot fail is Major because it stands in for the real one. Assert the last page (25 items, `page=3, size=10` returns exactly 5); the missing last-page case is also the test-quality lens's finding.

## Bad → finding (a duplicate test)

**Bad:** a PR adds a parametrized row `(5, 0, 10) -> 5` to `test_clamp` (under a new id); an identical row already exists.

**Findings (Minor).**

1. `tests/test_clamp.py:14` the new row repeats an existing case exactly.
   Same inputs `(5, 0, 10)`, same expected `5`, same branch (in range) as the existing row; no mutation of `clamp` can fail the new row without failing the old one. A row at a different in-range value would still constrain a different behaviour (a constant-return mutation), so it would not be a duplicate.
   Delete the row, or replace it with a boundary row (`lo` or `hi` itself).

## Bad → finding (an unreachable branch tested by mocking)

**Bad:** a handler adds `if order is None: return error(404)` after `Order.objects.get(id=oid)`, which raises `DoesNotExist` and never returns `None`; the new test mocks `get` to return `None`.

**Findings (Minor).**

1. `handlers/orders.py:41` the `is None` branch is unreachable.
   `Order.objects.get` raises `DoesNotExist` when nothing matches (Django's documented behaviour; no wrapper in this repo changes it). The test reaches the branch only by making the mock return a value the real call cannot.
   Handle `DoesNotExist` instead and test that.

## Bad → not dead code (a live reference to a deleted symbol)

**Bad:** a PR deletes `utils/slugify.py` and adds nothing; `templates/filters.py`, which the PR does not touch, still has `from utils.slugify import slugify`.

**Findings (Major).**

1. `templates/filters.py:3` imports `slugify` from the module this diff deletes.
   Searched `slugify`: a live import in an untouched file. This is the opposite of dead code — a caller of a removed symbol — so the deletion is incomplete or wrong and the import fails at load. Report it, and route the verdict on the broken import to the correctness lens.

## Delegating → a real test with a real problem

**Delegating:** a test asserts `mock_mailer.send.assert_called_once_with('a@b.c', 'Hi')` for `Notifier.welcome(user)`, with a `time.sleep(2)` before the assertion.

**No finding from this lens.** The test can fail on a real change to `Notifier.welcome`, so it is necessary. Its coupling to the exact call and the sleep belong to the test-quality lens.

## Good → no finding (reachable by construction)

**Good:** a PR removes the only direct call to `handle_webhook_stripe`; the module builds its registry as `{name: globals()[f'handle_webhook_{name}'] for name in SUPPORTED}` with `SUPPORTED = ['stripe', 'paypal']`.

`No findings` — the handler is reached through the name-built registry. Likewise a Flask `@app.route` handler, an exported `__all__` member of a published library, a `__getattr__` target, and a serialization hook are reachable without a visible call; a plain-name search would call them unused and be wrong.

## Good → no finding (every addition earns its place)

**Good:** a PR adds `retry_with_jitter()` and changes three HTTP clients to call it; each client keeps its own test, and each test drives a branch no other test drives.

`No findings`

<!-- GENERATED — do not hand-edit this file. Vendored by tooling/vendor-skills.sh
     from skills/checking-test-necessity-and-dead-code/examples.md in code-quality-atlas.
     Edit that file and re-run tooling/vendor-skills.sh to refresh this copy. -->
