# Examples — checking-doc-claims-against-code

Report each false or unsupported sentence as its own numbered finding, and open every one with the evidence: **quote the sentence and its location, then quote the code (or table, or section) that contradicts it, with `file:line`.** A finding without the contradicting citation is an opinion and does not belong here. A sentence that holds is never reported, and neither is a sentence that cannot be checked from the checkout (an external service, a deployment setting) — mention that in one line if it matters, not as a defect. Wording, style, units, and citation format are not findings unless a rule from a guideline file the repo's `REVIEW.md` points to makes them one, and then the finding cites that rule. Reporting nothing takes two forms. When the change makes behavioural claims and every one holds, the entire response is exactly "No findings". When the changed prose makes no behavioural claim at all, the lens did not apply — say that in one line starting "Not applicable:" rather than returning a bare "No findings".

## Contents

- [Bad → finding (an absence claim with a counterexample)](#bad--finding-an-absence-claim-with-a-counterexample)
- [Bad → finding (a precedence claim the resolver reverses)](#bad--finding-a-precedence-claim-the-resolver-reverses)
- [Bad → finding (a summary that disagrees with its own table)](#bad--finding-a-summary-that-disagrees-with-its-own-table)
- [Bad → finding (a behaviour change leaves true prose false)](#bad--finding-a-behaviour-change-leaves-true-prose-false)
- [Bad → finding (a plan states proposed behaviour in the present tense)](#bad--finding-a-plan-states-proposed-behaviour-in-the-present-tense)
- [Delegating → a repo writing rule cited, not invented](#delegating--a-repo-writing-rule-cited-not-invented)
- [Good → no finding (claims checked and holding)](#good--no-finding-claims-checked-and-holding)
- [Good → no finding (skipped — no behavioural claim)](#good--no-finding-skipped--no-behavioural-claim)

## Bad → finding (an absence claim with a counterexample)

**Bad:** a PR edits `worker/README.md` to add: *"The worker holds no
credentials; every secret stays with the coordinator."* The same PR adds
`worker/fetch.py`, which reads `GITHUB_TOKEN` from the environment to clone
private repositories.

**Finding (defect, Major).**

> `worker/README.md:14` says the worker "holds no credentials".
> `worker/fetch.py:22` reads `os.environ["GITHUB_TOKEN"]` and passes it to
> `git clone`; `deploy/worker.toml:9` sets that variable for the worker
> process. The sentence is false at this head.

An absence claim is falsified by one instance, so the search is the check:
environment and secret reads, token mints, files written, outbound calls, in
the component the sentence names. Name what you searched. Severity is Major
because a reader deciding what the worker may be trusted with will rely on
this sentence. The fix is the reader's choice of side: move the clone to the
coordinator, or correct the README to say which credential the worker holds
and for how long. Report the disagreement; do not guess which half is wrong.

## Bad → finding (a precedence claim the resolver reverses)

**Bad:** `docs/limits.md` gains: *"A repo's `review_ceiling_usd` takes
precedence over the deployment's API limit."* The resolver is:

```python
def effective_ceiling(repo_ceiling, api_limit):
    if api_limit is not None:
        return min(api_limit, repo_ceiling or api_limit)
    return repo_ceiling
```

**Finding (defect, Major).** The resolver never lets the repo value exceed
the deployment limit: with both set, the smaller wins, so the deployment
limit is the one that takes precedence whenever it is lower. The sentence
holds only when `api_limit` is unset. Quote both, give the case that breaks
it (repo 25, API limit 10 → 10), and state the condition that would make the
sentence true. Check the cases the sentence skips as well — here a repo
value of `0` is falsy, so `repo_ceiling or api_limit` silently replaces a
zero ceiling with the API limit; report that under
`tracing-correctness-and-invariants` if it is a code defect, once.

## Bad → finding (a summary that disagrees with its own table)

**Bad:** a research write-up adds a results table with five rows and the
summary line *"Arm B beat arm A on every repo."* Two of the five rows show
arm A ahead.

**Finding (defect, Minor).**

> The summary at `docs/research/arms.md:8` says "every repo". The table at
> lines 20-26 shows arm A ahead on `repo-c` and `repo-e`. Three of five,
> not five of five.

Recount, then report what the table supports. Minor, because it is narrative
a reader can check against the table beside it; it is still a false sentence
and the reason the lens exists. The common shapes are the summary being
**narrower** than its content or **contradicting** it — this one contradicts.

## Bad → finding (a behaviour change leaves true prose false)

**Bad:** a PR changes `DEFAULT_RETRIES = 3` to `DEFAULT_RETRIES = 5` in
`client/http.py`. It touches no docs. `docs/operations.md:41` says *"Failed
calls are retried three times before the job is marked failed."*

**Finding (defect, Minor; Major if the doc is an operator runbook someone
times an incident against).** The diff made an untouched sentence false.
Search the docs for the changed constant's name and for sentences describing
its behaviour; cite the doc line and the changed line. This is the most
common way a true sentence becomes false, and the diff is the only moment a
reviewer knows which behaviour moved.

## Bad → finding (a plan states proposed behaviour in the present tense)

**Bad:** a plan doc's background section says *"The coordinator currently
reassigns a lease after 30 seconds of silence."* The coordinator has no
lease reassignment; the plan proposes adding it.

**Finding (defect, Minor).** "Currently" is a claim about the code at the
head, and there is no such behaviour (`coordinator/leases.py` has no expiry
path; the only timer is the 10-minute run wall). A later reader of the plan
will believe the safety net exists. Fix: move the sentence to the proposal
and write it as future.

## Delegating → a repo writing rule cited, not invented

**Bad:** the reviewed repo's `REVIEW.md` has a *Repository guidelines*
section pointing to `docs/style/claims.md`, which says *"Results figures
stay out of committed docs; link the run instead."* A PR adds a decision
record quoting a benchmark percentage.

**Finding (defect, Minor), citing the rule:** `docs/style/claims.md`,
"Results figures", applies to the sentence at
`docs/decisions/d42.md:12`. The rule is the repo's, not the lens's: with no
pointer from `REVIEW.md` to that file, this sentence would not be a finding
here. Whether the decision itself is sound is `reviewing-decision-lifecycle`'s
question, not this lens's.

## Good → no finding (claims checked and holding)

A PR adds to `README.md`: *"Leave `APP_EXTRA_PASSES` unset and each job runs
once."* `app/config.py:31` reads the variable with a default of `0`, and
`app/runner.py:88` loops `1 + extra_passes` times; an empty string fails
validation at startup (`app/config.py:35`) rather than reading as unset, which
the sentence does not claim either way. The claim holds.
The entire response is:

No findings

## Good → no finding (skipped — no behavioural claim)

A PR fixes typos in three docs, updates two links, and reflows a paragraph.
Nothing it adds says what the system does.

Not applicable: the changed prose makes no behavioural claim to verify.

<!-- GENERATED — do not hand-edit this file. Vendored by tooling/vendor-skills.sh
     from skills/checking-doc-claims-against-code/examples.md in code-quality-atlas.
     Edit that file and re-run tooling/vendor-skills.sh to refresh this copy. -->
