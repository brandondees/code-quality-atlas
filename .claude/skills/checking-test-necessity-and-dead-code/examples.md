# Examples — checking-test-necessity-and-dead-code

Report each unnecessary test or dead symbol as its own numbered finding, and open every one with **the evidence: the search you ran (the names you searched for, where, what was found) for dead code, or the plausible mutation the test would survive for a test that cannot fail.** A finding without its search or its mutation is a suspicion and does not belong here. A symbol that is an entry point, framework-registered, exported public API, or reached by reflection or a name-built registry is reachable by construction and is not reported; say so in one line when you exempt one. A symbol with no caller in this checkout but possible consumers outside it is reported as "no caller in this checkout", with that caveat, never as proven dead. Test quality problems in a test that *can* fail (implementation coupling, sleeps, over-mocking) belong to the test-quality lens, not here. Reporting nothing takes two forms. When the change adds tests or symbols or orphans code and every one earns its place, the entire response is exactly "No findings". When the change adds no test, no new symbol, and orphans nothing, the lens did not apply — say that in one line starting "Not applicable:".

## Contents

- [Bad → finding (orphaned by this diff)](#bad--finding-orphaned-by-this-diff)
- [Bad → finding (added, never referenced)](#bad--finding-added-never-referenced)
- [Bad → finding (a test that cannot fail)](#bad--finding-a-test-that-cannot-fail)
- [Bad → finding (a duplicate test)](#bad--finding-a-duplicate-test)
- [Bad → finding (an unreachable branch tested by mocking)](#bad--finding-an-unreachable-branch-tested-by-mocking)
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

**Bad:** a new test `test_save` sets `repo.save.return_value = 5` on a mock and asserts `svc.save(x) == 5`; `Service.save` is `return self.repo.save(x)`.

**Findings (Minor).**

1. `tests/test_service.py:21` `test_save` cannot fail for a defect in `Service`.
   It asserts the value the test itself placed on the mock. Mutation it survives: change `Service.save` to call `repo.save` with the wrong argument, or drop the call's arguments entirely — the return value is still the canned `5`.
   Assert what `Service.save` adds (the arguments passed, validation, the error mapping) or delete the test.

If the test is the only regression test for a bug fix, it is Major, and the missing real regression test is the test-quality lens's finding too.

## Bad → finding (a duplicate test)

**Bad:** a PR adds parametrized rows `(6, 0, 10) -> 6` and `(7, 0, 10) -> 7` to `test_clamp`; an existing row `(5, 0, 10) -> 5` already covers the one in-range branch.

**Findings (Minor).**

1. `tests/test_clamp.py:14-15` the two new rows repeat an existing case.
   `clamp` has three branches (below `lo`, in range, above `hi`); `(5, 0, 10)` already drives the in-range one and the new rows drive it again with the same outcome. None drives a boundary.
   Replace them with rows at `lo` and `hi` themselves, or drop them.

## Bad → finding (an unreachable branch tested by mocking)

**Bad:** a handler adds `if order is None: return error(404)` after `Order.objects.get(id=oid)`, which raises `DoesNotExist` and never returns `None`; the new test mocks `get` to return `None`.

**Findings (Minor).**

1. `handlers/orders.py:41` the `is None` branch is unreachable.
   `Order.objects.get` raises `DoesNotExist` when nothing matches (Django's documented behaviour; no wrapper in this repo changes it). The test reaches the branch only by making the mock return a value the real call cannot.
   Handle `DoesNotExist` instead and test that.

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
