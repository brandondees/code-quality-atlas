# Examples — reading-every-changed-line

Report each concrete defect in a changed line as its own numbered finding, at any severity, and open every one with **the read or grep that confirmed it: the sibling, caller, or definition that proves the mismatch, with its path and line.** A suspicion you did not confirm with a read or a grep is not a finding. This lens owns the plain read, not any category's depth: when a defect needs a trace of invariants, a race analysis, or a security argument, report the concrete line you saw and name the lens that owns the depth. Severity: behaviour that is inverted, reported as success on failure, a missing guard a sibling has, or a stale reader of a renamed value is Major; a docs, example, test-name, or untested-branch mismatch, or a stale comment, is Minor. Pure style the formatter or linter owns is not reported. Reporting nothing takes two forms. When the change touches source code and every changed line agrees with its name, its description, the rest of the change, and its siblings, the entire response is exactly "No findings". "Not applicable:" is reserved for a change that touches no source, config, or test file with behaviour in it, such as a pure image or lockfile change; any change with code in it *applies*, and when it reads clean the answer is "No findings", never "Not applicable".

## Contents

- [Bad → finding (the name or description says one thing, the code does another)](#bad--finding-the-name-or-description-says-one-thing-the-code-does-another)
- [Bad → finding (a sibling already guards)](#bad--finding-a-sibling-already-guards)
- [Bad → finding (the type misses a case the code returns)](#bad--finding-the-type-misses-a-case-the-code-returns)
- [Bad → finding (set under one name, read under another)](#bad--finding-set-under-one-name-read-under-another)
- [Bad → finding (docs or example lines that do not match the code)](#bad--finding-docs-or-example-lines-that-do-not-match-the-code)
- [Bad → finding (a condition that is always true)](#bad--finding-a-condition-that-is-always-true)
- [Delegating → a real concern another lens owns in depth](#delegating--a-real-concern-another-lens-owns-in-depth)
- [Good → no finding (lookalike code that is right)](#good--no-finding-lookalike-code-that-is-right)

## Bad → finding (the name or description says one thing, the code does another)

**Bad:** the PR description says "adds retry tests for both the HTTP and the gRPC client". The diff adds `tests/test_http_retry.py` and a new retry branch in `client/grpc.py`; there is no gRPC test.

**Findings (Minor).**

1. `client/grpc.py:88` the new retry branch has no test.
   Searched `tests/` for `grpc` and for `retry`: only `tests/test_http_retry.py` mentions retry, and it drives the HTTP client. The description claims both.
   Add the gRPC retry test or correct the description.

## Bad → finding (a sibling already guards)

**Bad:** a diff adds `read_upload()` to `uploads/io.py`, which reads the whole request body with `request.read()`.

**Findings (Major).**

1. `uploads/io.py:41` `read_upload` reads the body with no size cap.
   `read_avatar` at `uploads/io.py:17` and `read_attachment` at `uploads/io.py:29`, in the same module, both pass `max_bytes=MAX_BODY`; this one does not.
   Pass `max_bytes=MAX_BODY` like its siblings. The memory-exhaustion argument is the security lens's; this finding is the missing guard.

## Bad → finding (the type misses a case the code returns)

**Bad:** `load_config()` now returns `None` when the file is missing but keeps its `-> Config` annotation, and `main()` reads `.timeout` on the result.

**Findings (Major).**

1. `app/config.py:12` `load_config` can return `None`; its annotation says `Config`.
   `app/main.py:30` calls `load_config().timeout` with no check; a missing file raises `AttributeError` there.
   Annotate `Config | None` and handle the missing case in `main()`.

## Bad → finding (set under one name, read under another)

**Bad:** a diff renames the setting `retry_limit` to `max_retries` in `settings.py` and updates the loader, but `worker.py` still reads `settings.retry_limit`.

**Findings (Major).**

1. `worker.py:55` reads `settings.retry_limit`, which this diff renames to `max_retries`.
   Searched `retry_limit` across the checkout: `worker.py:55` is the only remaining reference; `settings.py:9` now defines `max_retries`.
   Update the reader; every other call site was changed.

## Bad → finding (docs or example lines that do not match the code)

**Bad:** the README's new example calls `connect(host)`, but the diff changes the signature to `connect(host, port)`.

**Findings (Minor).**

1. `README.md:40` the example calls `connect(host)`; `client.py:12` now requires `port`.
   The call raises `TypeError` as written.
   Update the example.

## Bad → finding (a condition that is always true)

**Bad:** a diff guards a new code path in `router.py` with `if ENABLE_NEW_PATH or True:` and the comment "temporary while testing".

**Findings (Major).**

1. `router.py:61` the condition is always true, so the flag does nothing and the `else` path is dead.
   Searched `ENABLE_NEW_PATH`: defined in `settings.py:4`, read only here. The `or True` looks like a debugging leftover shipping live.
   Remove `or True`, or drop the flag.

## Delegating → a real concern another lens owns in depth

**Bad:** the diff adds a loop `for i in range(0, len(items) - 1)` that processes `items[i]`, and its comment says "process every item".

**Findings (Minor).**

1. `batch.py:22` the comment says every item is processed; the loop stops one short, so the last item is skipped.
   Read the surrounding function: nothing handles `items[-1]` afterwards.
   The boundary trace (empty and single-element lists, the off-by-one fix) is `tracing-correctness-and-invariants`'s; this lens reports the mismatch between the comment and the loop.

## Good → no finding (lookalike code that is right)

**Good:** a diff renames a local `n` to `count` throughout one function and updates the two callers that passed it by keyword. A search for `n=` finds nothing left. A new `else` branch handles a state the enum defines and a test names that state.

The entire response is exactly: "No findings".

<!-- GENERATED — do not hand-edit this file. Vendored by tooling/vendor-skills.sh
     from skills/reading-every-changed-line/examples.md in code-quality-atlas.
     Edit that file and re-run tooling/vendor-skills.sh to refresh this copy. -->
