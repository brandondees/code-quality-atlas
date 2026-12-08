# Research — what risk ranking is for, and whether anything may be excluded from review

> Not a taxonomy cluster. Filed 2026-12-08 for
> [Q25](../open-questions.md). It compares the directions Q25 lists
> against what the reviewer does today and against outside evidence:
> change-risk models, review-size studies, what review products
> exclude, and how changes have been hidden where reviewers do not
> look. Every external claim was read on 2026-12-08 from the page it
> cites, by a research pass whose notes say how much of each source
> was read; where that was an abstract or a vendor summary only, the
> entry says so. A claim marked `(verify)` could not be checked against
> a primary source. The Atlas statements are read from `atlas_reviewer/`
> at main `e61a944f`, not run live: the ranking, scope and coverage
> statements were read at `c25bcc30`, and the only change to
> `atlas_reviewer/` between the two is the D1105 summary line, which
> touches none of them. Nothing here is built, and the Q25
> section is a recommendation for the owner, not a decision.

## The short version

- **Q25's "today's behaviour" now describes the one-shot mode only.**
  In the agentic mode, which is the default, no path or ranking rule
  removes a file from a lens's scope. Ranking orders the file listing
  and the unread lists. A file is left unread only when a lens stops
  before reading it, and the review is then incomplete and
  non-approving.
- **No source supports letting a content-derived risk score remove
  files from review.** The strongest published change-risk signal is
  the number of added lines, which the author controls. The one
  industrial case of risk-based exemption found (Meta) puts the score
  behind fixed eligibility gates, inside one company.
- **Every product that excludes files does it by fixed path rules, and
  that class has been used as a hiding place.** A June 2026 disclosure
  put an injection in an image file. One review product excludes
  images by default, and a second returned no findings on it.
- **Recommendation: risk ranks, it never excludes.** Keep the rule the
  code already follows for repo config, state it as the decision, and
  spend the next work on crowd-out tests and on what a lens reads
  first, not on a ranker that reads diff content.

## Where ranking acts in Atlas today

**The tiers.** `diffs.risk_tier` ranks a path into one of seven tiers:
security, supply chain, boundary, other code, config, tests, docs. The
regexes are tried in the order supply chain, tests, docs, security,
config, boundary, and the first match wins; a path that matches none
is other code. A rename or copy takes the riskier tier of its two
paths. Only the diff's header lines are read, for the paths; no hunk
content affects a tier.

**Repo config re-ranks and never drops.** `diffs.rank_files` puts the
paths the reviewed repo's `REVIEW.md` includes first and the paths it
excludes or marks as generated last. Its docstring says the output is
"the same files, never fewer: user config re-ranks, it never drops
(Q25)". D81's Q6 kept user path filters ordering-only "until Q25
decides whether anything may be excluded". The config is read from the
merge base, not the head, so a pull request cannot change the ranking
it is reviewed under, though `repo_config.py` notes the merge base is
still author-controllable in same-repo and stacked pull requests.

**One-shot mode** (`ATLAS_SERVICE_MODE=oneshot`). This is the only
caller of `select_diff`. Files are packed in risk order into a fixed
number of parts. A file that fits in no part is unseen: it goes to no
model call, is named in the draft highest risk first, and makes the
review incomplete. This is the mechanism Q25 describes, and crowd-out
by size applies to it in full.

**Agentic mode** (the default). Ranking enters in these places:

| Place | What ranking does |
|---|---|
| The changed-file listing each lens gets | Orders it, "highest risk first" or by the repo's config |
| The unread lists in the gate and the draft | Orders them by tier, then path |
| The sweep plan | Orders sweep candidates by tier before a capped round-robin |
| The lens picker | Reads the docs tier only, to detect a docs-only change |
| The keep-or-cancel rule on a new push | Treats an all-tests-or-docs push as low stakes |

It does not enter in two places. `diff_file` paging has no controller
order: the lens chooses which file to page next. The unread-files
nudge lists its paths alphabetically, not by risk.

**Scope and exemptions.** A lens's scope defaults to every changed
file. It is narrowed only for a continuation, to that lens's own
unread paths. No changed file is exempt from the must-be-read rule:
there is no handling that excuses a generated file, a lockfile, a
binary, a deleted file or a vendored path, and no size cap that
excuses a large one. A large file is paged, with older pages masked
(D1085, D1092).

**What makes a review incomplete.** D36: any changed file not reviewed
in full turns an approval into a comment and marks the draft
`coverage_complete: false`. D42: an agentic lens is clean only when it
read every file in its scope. D44 runs continuations for the files a
lens left unread, and D58 sends the unread list back once.

**So crowd-out has changed shape.** In agentic mode a large change
cannot push another file out of a packed prompt. It can still consume
a lens's turns, clock or dollars before the lens reaches the other
file. The result is loud (the lens is partial, the review incomplete),
and which files go unread then depends on the order the lens chose to
read in. The listing's risk order is advice to the lens, not a
controller rule.

**One live data point.** The 2026-12-08 review of
[#1093](https://github.com/brandondees/code-quality-atlas/pull/1093)
(eight generated files of similar size, one planted defect each)
ended with 8 of 9 changed files not read in full and no limit stop:
every lens stopped reading by its own choice. On that diff the
binding constraint was not ranking or a budget but how much a lens
decides to read. One run, on a generated diff.

**No crowd-out test exists.** The ranking tests cover tier assignment,
renames, the permutation property of `rank_files` and the one-shot
unseen list. None builds a large high-tier file and asserts what
happens to a risky file behind it.

## What change-risk models can and cannot do

- **Kamei et al., "A Large-Scale Empirical Study of Just-in-Time
  Quality Assurance" (IEEE TSE, 2013).**
  <https://sailresearch.github.io/sail-website/data/pdfs/TSE_ALarge-ScaleEmpiricalStudyOfJust-in-TimeQualityAssurance.pdf>
  Across six open-source and five commercial projects the models
  average 68% accuracy and 64% recall. "Using only 20 percent of the
  effort it would take to inspect all changes, we can identify 35
  percent of all defect-inducing changes", with effort measured as the
  share of modified code. The features are size, diffusion, purpose,
  history and author experience. The data is historical and not
  adversarial. Read as a ranking result it is useful; read as an
  exclusion rule it leaves about a third of defect-inducing changes
  below the line at full effort, and about two thirds at the 20%
  budget.
- **Zeng et al., "Deep Just-in-Time Defect Prediction: How Far Are
  We?" (ISSTA 2021).**
  <https://zhangyuqun.github.io/publications/issta2021.pdf> (abstract
  read.) On about 310,000 changes "the added-line-number feature
  outperforms other traditional features", and logistic regression on
  that one feature can outperform two deep models. The strongest
  signal is one the author sets.
- **Fu and Menzies, "Revisiting Unsupervised Learning for Defect
  Prediction" (FSE 2017).** <https://arxiv.org/abs/1703.00132> Models
  that sort by size alone vary widely between projects, and project by
  project supervised models did better. A size sort is not a
  dependable stand-in for risk.
- **Herzig and Zeller, "The Impact of Tangled Code Changes" (MSR
  2013).**
  <https://www.st.cs.uni-saarland.de/publications/details/herzig-msr-2013>
  Up to 15% of bug fixes are tangled with unrelated changes, and at
  least 16.6% of source files are wrongly tied to bug reports. Labels
  that say which file held the defect are noisy, which bears on any
  per-file ranker trained or scored on them.
- **Meta, "Diff Risk Score" (2025-08-06).**
  <https://engineering.fb.com/2025/08/06/developer-tools/diff-risk-score-drs-ai-risk-aware-software-development-meta/>
  A fine-tuned model scores a diff and its metadata for incident
  likelihood. The uses described are landing lower-risk changes during
  code freezes, reviewer selection and test selection. The post does
  not describe skipping review.
- **Adams et al. (Meta), "Automating Low-Risk Code Review at Meta:
  RADAR, Risk Calibration, and Review Efficiency" (arXiv, May 2026).**
  <https://arxiv.org/abs/2605.30208> (abstract only.) Here risk does
  exempt diffs from human review, as one stage of a funnel:
  eligibility gates, static heuristics, the risk score, an LLM review,
  then deterministic validation. The setting is one company's internal
  code review. How a diff that fails the threshold is routed was
  not read `(verify)`.

What this says for Q25: risk scores rank well enough to order work,
their best feature is attacker-set, and the one exemption precedent
sits inside one company, with fixed gates around the score.

## Review effectiveness and size

- **SmartBear, "Best Practices for Code Review"** (an undated vendor
  page summarizing its Cisco study).
  <https://smartbear.com/learn/code-review/best-practices-for-peer-code-review/>
  It advises reviewing no more than 200 to 400 lines at a time and
  reports a drop in defect density above 500 lines an hour and after
  about 60 minutes. These are human reviewers at one company; the
  primary data set was not opened `(verify)`.
- **Rigby and Bird, "Convergent Contemporary Software Peer Review
  Practices" (ESEC/FSE 2013)** and **Sadowski et al., "Modern Code
  Review: A Case Study at Google" (ICSE-SEIP 2018).**
  <https://research.google/pubs/modern-code-review-a-case-study-at-google/>
  Abstracts only: review parameters converge to similar values across
  companies and open-source projects. Their change-size figures were
  not read `(verify)`.

The human evidence supports asking for smaller changes. It does not
transfer to a per-lens loop directly, and the #1093 run above is the
only Atlas measurement of how much a lens reads on a very large diff.

## What review products exclude

| Product | Documented rule | Who controls it | Says what was skipped |
|---|---|---|---|
| CodeRabbit | Default path exclusions: lock files, `dist`, `node_modules`, generated folders and suffixes, minified output, images, `go.sum`, `*.tfstate`. Above 500 selected files the review is skipped. | `.coderabbit.yaml`: from the head for trusted same-repo pull requests, from the base for forks | Filtered files do not appear in the walkthrough |
| GitHub Copilot code review | A fixed list: lockfiles, `vendor`, `generated`, `dist`, most of `bin`, `*.min.js`, `*.d.ts`, `*.svg`, `*.log`. "Copilot code review will not review the file." | GitHub | No per-review notice documented |
| PR-Agent | Non-code and binary files excluded. Files sorted by the repo's main languages, then by token count descending; patches added until a buffer, the rest listed by name, then "skip the rest of the patches". | The diff itself | The overflow is listed by name up to a hard stop |
| Cursor Bugbot | Skips a pull request over its size limit and asks for a split. Leaves out files marked `linguist-generated` in `.gitattributes`, and does not count them toward the limit. | `.gitattributes`, an ordinary committed file | A comment on the size skip |
| Greptile | `ignorePatterns` are "file patterns to skip". "Settings are read from the source branch of the PR". `autoApprove` is read from the base "so a PR cannot loosen it for itself". | The pull request, except `autoApprove` | Not documented |
| Sourcery | Skips drafts, dependency-bot pull requests, packaging-only changes and diffs over the plan's size cap. | Sourcery | Not documented on the page read |

Sources:
<https://docs.coderabbit.ai/pr-reviews/which-files.md>,
<https://docs.coderabbit.ai/configuration/branch.md>,
<https://docs.github.com/en/copilot/reference/review-excluded-files>,
<https://raw.githubusercontent.com/qodo-ai/pr-agent/main/docs/docs/core-abilities/compression_strategy.md>,
<https://docs.grok.com/build/agents-window/bugbot> (reached by
redirect from cursor.com/docs/bugbot),
<https://www.greptile.com/docs/code-review/greptile-json-reference.md>,
<https://docs.sourcery.ai/reviews.md>.

Three things stand out.

1. **Nobody excludes on a risk score.** Every exclusion is a fixed
   path class or a size cap.
2. **Several let the pull request widen its own exclusions.** Greptile
   reads ignore patterns from the source branch. Bugbot honours
   `linguist-generated`, which any pull request can set. GitHub's
   documentation of that attribute
   (<https://docs.github.com/en/repositories/working-with-files/managing-files/customizing-how-changed-files-appear-on-github>)
   carries no security caveat, and no published abuse of it was found.
   Greptile's own base-branch rule for `autoApprove` shows the vendor
   knows the difference.
3. **PR-Agent's ordering is crowd-out as documented.** Large files in
   the main language go first and the tail is dropped. It is the
   closest match to Atlas's one-shot packing, and it names the dropped
   files.

Atlas already differs on point 2: its path config is read from the
merge base and only re-ranks.

## Changes hidden where reviewers do not look

- **Lockfiles.** Liran Tal (Snyk), 2019-09-24:
  <https://snyk.io/blog/why-npm-lockfiles-can-be-a-security-blindspot-for-injecting-malicious-modules/>
  A lockfile entry was repointed at an attacker's package. Lockfile
  diffs are collapsed and machine-written, so nobody reads them. The
  mitigation offered is a deterministic check in CI.
- **Binary test files.** Russ Cox, "Timeline of the xz open source
  attack", 2024-04-01: <https://research.swtch.com/xz-timeline> The
  backdoor was "well hidden inside some binary test input files".
  A second part was in a build script present only in the release
  tarball, which no repository review could have seen.
- **Invisible characters.** Boucher and Anderson, "Trojan Source"
  (USENIX Security 2023): <https://trojansource.codes/> Bidirectional
  control characters make displayed code differ from what compiles.
- **An excluded file class used against AI reviewers.** ASSET Research
  Group, "GhostCommit", June 2026:
  <https://asset-group.github.io/disclosures/ghostcommit/> (the first
  part of the page was read.) An injection was placed in a PNG
  referenced from an agent convention file. CodeRabbit's default
  config excludes images and Bugbot returned no findings; the
  plain-text variant was flagged high severity. A Cloud Security
  Alliance note of 2026-07-13 recommends reconsidering configs that
  exclude images:
  <https://labs.cloudsecurityalliance.org/research/csa-research-note-ghostcommit-image-prompt-injection-ai-code/>

The file classes most often proposed as safe to skip (lockfiles,
generated output, binaries, test fixtures, images) are the ones these
cases used. Atlas's tier order already ranks supply-chain files high
in any directory. It ranks tests and docs paths low, by location,
ahead of the security match.

## A ranker that reads the diff reads the attacker

- **"Comment and Control"** (Guan, Liu, Zhong, 2026-04-15):
  <https://oddguan.com/blog/comment-and-control-prompt-injection-credential-theft-claude-code-gemini-cli-github-copilot/>
  A pull request title interpolated into a review action's prompt was
  used to exfiltrate credentials.
- **Kudelski Security on PR-Agent** (2024-08-29):
  <https://kudelskisecurity.com/research/careful-where-you-code-multiple-vulnerabilities-in-ai-powered-pr-agent>
  Injected comment text made the bot override its own configuration.
- **Simon Willison, "The lethal trifecta"** (2025-06-16):
  <https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/>
  Detection that stops 95% of attacks is "very much a failing grade".
- **OWASP LLM01:2025:**
  <https://genai.owasp.org/llmrisk/llm01-prompt-injection/> Separate
  and mark untrusted content, and validate output formats with
  deterministic code.

Applied to Q25: a ranker that reads hunks, whether regexes over
content or a model call, takes input the author wrote. If its output
only reorders work, a successful attack costs ordering. If its output
can remove a file from review, a successful attack removes the file.
The harm of a wrong rank is bounded only when rank cannot exclude.

## One adjacent rule

Audit sampling (IAASB, ISA 530, 2013 handbook, paragraph 5(a)):
<https://www.ifac.org/_flysystem/azure-private/publications/files/A027%202013%20IAASB%20Handbook%20ISA%20530.pdf>
Sampling applies procedures to fewer than all items "such that all
sampling units have a chance of selection". Risk may weight the
selection. An item with no chance of selection is outside the sample
design. A comparable statement for risk-based testing (ISO/IEC/IEEE
29119) was looked for and not read `(verify)`.

## The directions Q25 lists, compared

| Direction | What it buys | Cost | Exposure | State in Atlas |
|---|---|---|---|---|
| Review every changed file | Removes exclusion as a mechanism | Calls and time grow with the diff | None added | Agentic scope is already every file; what is missing is lenses reaching them |
| Mark partial coverage incomplete, never approve | A missed file cannot yield an approval | None | Relies on someone acting on COMMENT | Done (D36, D42) |
| Hard-fail on partial coverage | Nothing partial is posted | Loses the findings a partial review did make | None added | Not done; D1100 moved the other way, keeping findings on a stop |
| Adversarial crowd-out tests | Pins the property the question is about | Offline fixtures | None | None exist |
| Content signals from the diff (regex or parse) | Better order within a tier | Moderate; per-language upkeep | Reads author text; evadable and forgeable | Not done |
| A small deterministic classifier | The JIT-model result: useful ordering | Needs labelled data Atlas barely has | Best feature is size, set by the author | Not done; labels are 28 eval-reference files and 11 parity findings |
| A cheap LLM ranking call | Semantic order | One more call a review; another injection surface | Reads author text | Not done |
| Fold ranking into the picker call | No extra call | Couples two decisions in one reply | Reads author text if it sees hunks | Picker today reads the docs tier only |
| Per-file fan-out | Each file gets a fresh context | Calls multiply by files times lenses | None added | Deferred here by D1085, D1092 and the long-diff note |

## What this means for Q25

Q25 asks two things. On the evidence above they have different
answers, and the first is close to settled by what is already built.

**1. May anything be excluded from review? Recommended: no, on any
basis the pull request can influence, and nothing on risk.**

- Risk scores miss a third or more of real defects even on honest
  data, and their strongest feature is size.
- Fixed path classes are how every product excludes, and they are
  where the published attacks hid.
- Atlas already holds this line in three places: agentic scope is
  every changed file, repo config re-ranks and never drops, and no
  file class is exempt from the read rule.

The decision would make that a stated rule instead of an accident of
three implementations. It would also say what remains open under it:
a basis the pull request cannot influence, such as an operator-set
exemption read from outside the repository, is a separate question
this note found no evidence on.

**2. What is risk assessment for? Recommended: ordering first, then
depth and flagging; lens choice stays with the picker.**

- *Ordering has a concrete gap today.* The listing is risk-ordered but
  the lens chooses its own reading order, and the unread nudge is
  alphabetical. If a lens stops early, what it skipped is not
  controlled. Two cheap changes follow: order the nudge by risk, and
  measure from the new `lens summary` lines (D1105) and a second run
  on #1093 whether lenses follow the listing's order at all.
- *Depth* means giving higher tiers more of a lens's budget, or
  running continuations highest risk first. It needs the measurement
  above before a design.
- *Flagging* is free: the draft already names unread files highest
  risk first.

**3. Do the crowd-out tests before any ranker.** Two fixtures, offline:

- one-shot: a large file in a high tier plus a small risky file in a
  lower tier, asserting the risky file is either sent or named unseen
  with the review incomplete;
- agentic: the same shape with a scripted reader that stops early,
  asserting the review is incomplete and the unread file is named.

They pin the property that matters whatever ranker comes later.

**4. Hold content-based ranking.** It was the trigger for Q25 (the
rename ranked as docs). Under a never-exclude rule a wrong tier costs
order, not coverage, so the case for a content ranker is weaker than
when Q25 was written, and each form of it reads author-written text.
If it is built later, its output should be a tier and nothing else,
validated by the controller, and the tests in (3) should already
exist. The labelled data to score one is thin: path-level findings in
`atlas_reviewer/fixtures/eval-references/`, eleven graded findings in
`fixtures/parity-key/`, and a four-row AACR-Bench slice.

**5. Per-file fan-out is a coverage tool, not a ranking one.** It
would answer "a lens stopped before reaching the file", at a cost in
calls of files times lenses. The #1093 run suggests reading depth, not
context, is the binding limit on a very large diff, which is the case
fan-out addresses. It is worth its own measured comparison after the
second live run, under Q26 where the mechanisms live.

**The tier order has one known soft spot worth a look either way.**
Tests and docs are matched before security, so
`tests/fixtures/secrets.yaml` ranks as tests. The xz case hid its
payload in test inputs. Under a never-exclude rule this affects
ordering only, and the fix is a table change with its own tests.

## Not confirmed

- The change-size figures in the Google case study and in Rigby and
  Bird; only abstracts were read.
- The primary SmartBear and Cisco data; only the vendor's summary page
  was read.
- The RADAR paper beyond its abstract.
- Phabricator's `@generated` marker and whether it trusts path config
  over in-file markers; no primary page could be opened.
- Whether Copilot, CodeRabbit or Sourcery list skipped files on the
  pull request; not documented on the pages read.
- Any published abuse of `linguist-generated`; none was found, which
  is not evidence that there is none.
- Whether Atlas's lenses read in the listing's order. Nothing recorded
  so far shows it; the D1105 summary lines do not record read order
  either, so answering it needs the trace or a new field.
- The #528 cal.com benchmark Q25 names as labelled data was not found
  as checked-in data, only as prose.
