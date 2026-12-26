# Install & setup — details

The [README](../README.md) covers the two install paths and the one-command repo
setup at a glance. This page holds the depth: every Claude Code install variant,
how updates reach you per path, the stale-install gotcha (matters most for
routines), keeping an interactive install current, and the `SessionStart` routing
hook.

## Skulto (any `SKILL.md` agent)

[Skulto](https://github.com/asteroid-belt/skulto) is a cross-platform skill
manager that syncs `SKILL.md` skills to Claude Code, Cursor, Windsurf, Copilot, and
25+ other agent tools. Because every lens is a standard `SKILL.md`, this is the
recommended install for anything other than (or in addition to) a Claude Code
plugin:

```bash
brew install asteroid-belt/tap/skulto
skulto add brandondees/code-quality-atlas        # register the repo and sync it
skulto install brandondees/code-quality-atlas -y # install all skills (drop -y to pick interactively)
```

Skulto installs are snapshots — run `skulto pull` (or `skulto update`, which adds a
security re-scan and change report) to refresh to the latest merged commit. To pin
a project's skill set for teammates, `skulto save` writes the current installs to a
`skulto.json` manifest that `skulto sync` reproduces.

## Claude Code (plugin)

In an interactive Claude Code session (terminal CLI, desktop app, or IDE
extension):

```text
/plugin marketplace add brandondees/code-quality-atlas
/plugin install code-quality-atlas@code-quality-atlas
```

Or from a plain shell, non-interactively (add `--scope project` to scope to one
repo):

```bash
claude plugin marketplace add brandondees/code-quality-atlas
claude plugin install code-quality-atlas@code-quality-atlas
```

### Collapsed form (4 entrypoints)

The same marketplace also offers a **collapsed** plugin —
`code-quality-atlas-collapsed` — that installs the suite as **4 entrypoint
skills** (`reviewing-a-change`, `auditing-a-repository`, `reviewing-a-decision`,
`reviewing-an-artifact`) instead of 49, bundling each shape's lenses and loading
them on demand. The collapsed **form** is the one to reach for on
**cloud / account-skill / context-budget-constrained** surfaces; the standalone
form keeps the richest top-level discoverability. Install **one form, not both**.

The `/plugin install` below is the **local CLI / desktop / IDE** path (like the
standalone plugin, it does **not** load in web/cloud — see the callout below). For
the collapsed form **in cloud**, enable it as account skills or vendor it with the
`--collapsed` flag, per [`distribution.md`](distribution.md) (*Two forms*).

```text
/plugin install code-quality-atlas-collapsed@code-quality-atlas
```

### Per-repo settings, for a team

Commit this to a project's `.claude/settings.json` to declare the marketplace and
the wish to have the plugin enabled for **local CLI / desktop / IDE** sessions that
trust the folder. **The snippet alone does not install the plugin** — each person
also runs the two commands below it once:

> **Does not work in Claude Code web/cloud.** `enabledPlugins` /
> `extraKnownMarketplaces` is a CLI-local mechanism — the cloud runtime does not
> run the plugin-install step, so committing this snippet has **no effect** in
> web sessions or routines (the
> [routines docs](https://code.claude.com/docs/en/routines) list "skills
> committed to the cloned repository" and connectors as what loads; plugins are
> not included). For the suite in cloud, see [`distribution.md`](distribution.md):
> enable it as **account skills on claude.ai** (repo-independent, loads in cloud
> automatically) and/or **vendor `.claude/skills/`** into the repo.

```json
{
  "extraKnownMarketplaces": {
    "code-quality-atlas": {
      "source": { "source": "github", "repo": "brandondees/code-quality-atlas" }
    }
  },
  "enabledPlugins": {
    "code-quality-atlas@code-quality-atlas": true
  }
}
```

Then, once per person, from inside the project:

```bash
claude plugin marketplace add brandondees/code-quality-atlas
claude plugin install code-quality-atlas@code-quality-atlas --scope project
```

`claude plugin list` then shows the plugin with `Scope: project`. Without that step no
lens, command, or hook loads, and the only sign is a line in the plugin errors:
`Plugin "code-quality-atlas" is enabled in project settings but isn't installed`.
Checked with Claude Code 2.1.357. In *user* settings (`~/.claude/settings.json`) the
same snippet does install the plugin on its own, but later sessions keep that copy.
Neither form keeps itself current: see "How updates reach you" below.

> **Pinning (issue #388).** The snippet above names no `ref`, so the marketplace
> follows `main`: an install takes whatever commit is there at that moment,
> including its `SessionStart`/`PostToolUse`/`PreToolUse`/`SessionEnd` hooks that then
> run unattended in every session. Claude Code's **marketplace**-source schema (what
> `extraKnownMarketplaces` uses) accepts a `ref` — but only a **branch or
> tag, not a commit SHA**: exact-commit pinning exists only one level down,
> on a *plugin* source inside a marketplace's own `marketplace.json`, a
> schema this repo's consumers can't reach from their own `settings.json`
> (confirmed against Claude Code's own docs, "Marketplace sources vs plugin
> sources" — don't take this at face value either, re-check before relying
> on it, since the schema can change):
>
> ```json
> {
>   "extraKnownMarketplaces": {
>     "code-quality-atlas": {
>       "source": {
>         "source": "github",
>         "repo": "brandondees/code-quality-atlas",
>         "ref": "<branch-or-tag>"
>       }
>     }
>   }
> }
> ```
>
> This repo doesn't currently cut release tags — every update ships as a
> plain commit to `main` (see "How updates reach you" below) — so today a
> `ref` here can only pin to a branch: your own fork's frozen branch, for
> instance, advanced deliberately after you've reviewed what changed. That's
> real integrity over tracking `main` outright, but it is **not** the
> commit-level pin `tooling/vendor-skills.sh` already gives a vendored
> install via `.atlas-vendored` (`distribution.md`'s Channel B) — if you need
> that level of guarantee for the plugin's hooks specifically, vendoring (or
> asking upstream to start cutting tagged releases) is the path, not this
> field.

For the **collapsed** form instead, keep the same `extraKnownMarketplaces` block
(one marketplace serves both) and swap the `enabledPlugins` key to
`"code-quality-atlas-collapsed@code-quality-atlas": true` — enable one form, not
both. Name the same plugin in the `claude plugin install` command above, and in the
uninstall and reinstall commands below; the marketplace's name stays the same.

> **Note:** if installing from a private copy/fork of this repo, the installing
> machine needs git credentials that can read it (`gh` auth or SSH keys; web
> sessions clone with your GitHub credentials).

## How updates reach you

All 49 standalone skills load with provenance intact (4 in the collapsed form — see above), and every merged
commit is available from the marketplace at once. Which install path you used decides
how it reaches your copy, and the known limit below applies to both:

- **Settings-based installs** (the `.claude/settings.json` snippet above) are cached
  like any other install. A new session reuses the copy it has and does not fetch the
  marketplace, so the snippet keeps nothing current. Update as for an interactive
  install, below. Web sessions don't load the plugin at all.
- **Interactive installs** (`/plugin install` on CLI/desktop/IDE) cache the plugin
  and do **not** auto-refresh by default. Either pull manually with
  `/plugin marketplace update code-quality-atlas`, or enable auto-update once
  (`/plugin` → **Marketplaces** → `code-quality-atlas` → **Enable auto-update**).

> **Known limit (issue #1490).** `plugin.json` carries a fixed `version` (`0.1.0`), and
> `claude plugin update` compares that string, not the commit. While it stays fixed, an
> update refreshes the marketplace copy but reports `already at the latest version` and
> leaves the installed plugin as it was; `keep-plugin-current.sh` names such a copy as
> `Still behind`. Auto-update is expected to make the same comparison; that was not tested.
> To move an installed copy to the current commit, refresh the marketplace
> and then reinstall, with the same `--scope` in both commands (`user` if you gave none):
> `claude plugin marketplace update code-quality-atlas`, then
> `claude plugin uninstall code-quality-atlas@code-quality-atlas --scope <scope>`, then
> `claude plugin install code-quality-atlas@code-quality-atlas --scope <scope>`. At
> project scope the two commands also rewrite `.claude/settings.json`; the entries come
> back the same, so discard that diff.

The same mechanics apply to the **collapsed** plugin
(`code-quality-atlas-collapsed`): declared in settings or installed interactively, it
is cached until you update it. Both plugins share the one marketplace, so
`/plugin marketplace update code-quality-atlas` (and `keep-plugin-current.sh`)
refresh whichever form you installed. In **cloud**, neither plugin loads — refresh
the collapsed form by re-enabling its account skills or re-running
`vendor-skills.sh --collapsed` and committing, exactly as for the standalone form.

> **Stale-install gotcha (esp. for routines).** A cached install stays pinned to
> whatever commit it was installed at and can silently run a months-old copy — the tell
> is a session reporting that `commands/atlas-review-pr.md` or `REVIEW.md` is *"not in
> the repo or its history."* The settings snippet does not prevent this. For a repo a
> **cloud routine** reviews, the plugin isn't loaded at all: vendor `.claude/skills/`
> into the repo or enable the suite as account skills, and refresh that copy when you
> want a newer one ([`distribution.md`](distribution.md) has both). For a routine on
> your own machine, reinstall as above on your own schedule. Staying on the copy you
> have is also a choice: every update brings hooks that run unattended. To review
> before you trust, pin the marketplace's `ref` to a branch you control and vet (see
> above — it's branch/tag-level, not a commit SHA) and advance it deliberately.

## Keeping an interactive install current (opt-in)

If you stay on an interactive install and don't want to enable auto-update,
[`../tooling/keep-plugin-current.sh`](../tooling/keep-plugin-current.sh) refreshes
the marketplace clone and updates **every** recorded install at its own scope (user,
project, local), saying for each whether it moved, or that it cannot tell (a plugin
whose marketplace entry names another repo). With no install it does nothing.
While the known limit above stands, that leaves an installed copy of this plugin as it
was, and the reinstall there is what moves it. It reads the installs from
`~/.claude/plugins/installed_plugins.json`, so new projects are picked up automatically. A Claude restart still applies the
staged update — the script only stages it for the next session.

```bash
tooling/keep-plugin-current.sh                       # this plugin, every install
tooling/keep-plugin-current.sh --user-only           # only the user-scope install
tooling/keep-plugin-current.sh other@some-marketplace # any plugin
```

To self-heal every session, add a throttled (once-a-day) `SessionStart` hook to
your **personal** `~/.claude/settings.json` (not committed to any repo),
backgrounded so it never blocks startup:

> **Replace `/abs/path/to/code-quality-atlas/`** in the command below with the
> absolute path to your code-quality-atlas clone — for example,
> `$HOME/code/code-quality-atlas/`. It is a placeholder, not a real path: left
> as-is, the backgrounded command fails with `No such file or directory` —
> now visible in `~/.claude/.keep-plugin-current.log` rather than swallowed.

```json
{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "lf=\"$HOME/.claude/.keep-plugin-current-last\"; ts=$(date +%s); { [ -f \"$lf\" ] && [ $((ts-$(cat \"$lf\"))) -lt 86400 ]; } && exit 0; LF=\"$lf\" nohup bash -c 'bash /abs/path/to/code-quality-atlas/tooling/keep-plugin-current.sh > \"$HOME/.claude/.keep-plugin-current.log\" 2>&1 && date +%s > \"$LF\"' >/dev/null 2>&1 &",
            "timeout": 5
          }
        ]
      }
    ]
  }
}
```

The leading timestamp guard runs the updater at most once a day, so most session
starts exit immediately without a git fetch. Drop the guard to run it every
session. **The throttle stamp is written only after the updater exits 0**
(issue #389 — an earlier version of this snippet stamped *before* running the
updater and sent all its output to `/dev/null`, so a failed update — wrong
path, no network, `claude`/`jq` missing — was invisible and silently blocked
from retrying for a full day). A failure now shows up in
`~/.claude/.keep-plugin-current.log` and gets retried on the very next session
start, since no stamp was written for it. **Trade-off:** the stamp now stays
absent for the whole duration of an update (a marketplace fetch plus a
`claude plugin update` per scope), not just the moment it takes to fork the
background job — so several session starts within that window could each see
a stale stamp and launch their own run. `keep-plugin-current.sh` guards
against that itself with a single-instance lock
(`~/.claude/.keep-plugin-current.lock`); a concurrent run skips with a message
in the log rather than racing the first one's marketplace/plugin updates.

## Automatic routing (SessionStart hook)

For Claude Code, the plugin ships a `SessionStart` hook
([`../hooks/hooks.json`](../hooks/hooks.json) → [`../hooks/route.sh`](../hooks/route.sh))
so the suite is used as designed without you having to name a skill first. On each
session it injects one line of routing guidance into context.

**Both plugin forms carry this hook (and the four below).** The collapsed plugin
has its own copy at [`../collapsed/hooks/`](../collapsed/hooks/), auto-discovered
the same way under its own plugin root — the only difference is `route.sh`'s
message text, which names this form's 4 entrypoint skills (`reviewing-a-change`,
`auditing-a-repository`, `reviewing-a-decision`, `reviewing-an-artifact`) instead
of the standalone plugin's 49 skills, router, and `commands/`, none of which ship
under `collapsed/`'s own source tree.

The two forms need the hook for different reasons. For the **standalone**
plugin: with dozens of skills, individual skill **descriptions** can be dropped from
the model's skill listing (budgeted to ~1% of context, not re-injected after
`/compact`), which makes the lenses easy to overlook on a plain "review this"
request. The **collapsed** form only ships 4 skills, so that mechanism doesn't
apply to it — its own motivation is the context-budget-constrained surfaces it
targets (cloud / account-skill installs, per *Two forms* in
[`distribution.md`](distribution.md)), where a nudge that doesn't depend on the
model choosing to read a description at all is worth more, not less. Either
way, the hook's `additionalContext` is injected verbatim before the first
prompt, so it's reliable where the listing
isn't. The hook is **side-effect-free** —
it only prints to stdout and writes nothing to your repo.

**How the wiring loads.** The hook needs no `hooks` key in
[`../.claude-plugin/plugin.json`](../.claude-plugin/plugin.json): Claude Code
**auto-discovers** a plugin's hook config at the conventional path `hooks/hooks.json`
under the plugin root, so the omission is intentional, not a missing registration
([plugins reference](https://code.claude.com/docs/en/plugins-reference) — *File
locations*). The hook command runs `"${CLAUDE_PLUGIN_ROOT}/hooks/route.sh"`;
`CLAUDE_PLUGIN_ROOT` is a **Claude-Code-provided** environment variable set to the
plugin's install directory for the duration of hook (and command) execution — it is
not something you configure, and it is quoted so the path survives spaces. Outside a
Claude Code plugin install (e.g. a `SKILL.md`-only Skulto install), there is no
plugin runtime, so this hook does not apply — the committed `/atlas-init` routing
block is the portable fallback.

The hook is a per-session *nudge* that works even before a repo is wired; the
committed routing block from `/atlas-init` is the durable, deterministic override.
The two pair together.

> **Cold-first-session caveat.** The hook can only fire once the plugin itself is
> loaded. On the very first session right after install — while a marketplace plugin
> is still being fetched and indexed — both the skill listing *and* this hook may
> arrive after your first message. Every subsequent session, the plugin is cached
> and the hook fires at startup as intended. If a first session misses it, just
> re-send your request or invoke `choosing-review-lenses` directly.

## Self-improvement telemetry (PostToolUse / SessionEnd hooks) — opt-in, off by default

The plugin also ships two telemetry hooks, unrelated to routing: a `PostToolUse` hook
scoped to the `Skill` tool ([`../hooks/log-skill-invocation.sh`](../hooks/log-skill-invocation.sh))
and a `SessionEnd` hook ([`../hooks/queue-session-retro.sh`](../hooks/queue-session-retro.sh)).
Both are stage 1 of the self-improvement loop
([`self-improvement-loop.md`](self-improvement-loop.md), Q17/D17) and both **no-op by
default** — installing the plugin does not turn them on.

**Turning them on.** Add a `feedback:` line to this repo's own
`.code-quality-atlas/preferences.md` (see the template's "Feedback & learnings"
section) or set the `CODE_QUALITY_ATLAS_FEEDBACK_TIER` env var to `local`, `draft`, or
`auto` (the tier ladder in the design doc §5; only `local` — invocation log + a
session-end retro queue — is built so far). Anything else, including an unset or
malformed value, resolves to `off`.

**What `local` writes, and where.** Under `.code-quality-atlas/learnings/` in your
project: `invocations.jsonl` (one line per skill invocation — timestamp, plugin commit
SHA, session id, tool name, and the tool-input payload's byte length, plus a SHA-256
digest when `sha256sum` or `shasum` is on `PATH` (`null` otherwise) — never the payload
itself) and `pending-retro.jsonl` (one line per ended session — timestamp, plugin SHA,
session id, the transcript's basename, end reason — never the full transcript path, which
is an absolute local path). Nothing here is transmitted anywhere
by itself; at tier `local` it stays a file in your own repo for your own team's use
(design doc §5's "D17 note"). Both hooks degrade to a clean no-op (never blocking or
crashing the session) if `jq` is missing or a hook receives malformed input.

## Lens-coverage gate (opt-in, off by default)

Two more hooks check that a posted review used the lenses it names.
[`gate-lens-coverage.sh`](../hooks/lens-coverage/gate-lens-coverage.sh) (`PreToolUse`,
ahead of the GitHub review-posting tools) blocks a review post that credits a finding
to a lens the session never loaded, and says which.
[`track-lens-reads.sh`](../hooks/lens-coverage/track-lens-reads.sh) (`PostToolUse` on
`Skill` and `Read`) keeps the record the gate checks. Both do nothing until the repo's
own `.code-quality-atlas/preferences.md` has the line

```text
lens-coverage-gate: on
```

While it is on, the tracker writes one file per session,
`.claude/.atlas-lens-coverage/<session id>.txt`, holding the names of the atlas skills
loaded so far and nothing else. Keep that folder out of Git: `/atlas-init` adds the
ignore line. A session that loaded no atlas skill at all is not blocked. Neither is any
session on a machine without `jq` (the gate then says on stderr that it did not check)
or in a project whose `.claude` is a symlink (the tracker says it did not write).

Cloud sessions don't load the plugin. There, `tooling/vendor-skills.sh <target-repo-dir>
--with-lens-coverage-hook` commits the same two hooks into the repo.

## Uninstalling

Issue #389: no channel previously documented a removal step. One per channel,
matching the install sections above:

- **Claude Code (plugin).** `/plugin uninstall code-quality-atlas@code-quality-atlas`
  (or `code-quality-atlas-collapsed@code-quality-atlas` for the collapsed form)
  interactively, or non-interactively:
  `claude plugin uninstall code-quality-atlas@code-quality-atlas [--scope project]`.
  If you also added the marketplace with nothing else installed from it,
  `/plugin marketplace remove code-quality-atlas` removes the marketplace too —
  note this uninstalls every plugin still installed from it, so do this only
  after (or instead of) the per-plugin uninstall above.
- **Settings-based marketplace** (`.claude/settings.json`'s `extraKnownMarketplaces`
  / `enabledPlugins`, per the "Pinning" callout above). Remove the
  `code-quality-atlas` entries from both objects and commit the change. That
  only withdraws the declaration: each person who installed the plugin also
  uninstalls it as above, with `--scope project`.
- **Skulto.** `skulto uninstall <slug>` removes one previously-installed skill;
  `skulto remove brandondees/code-quality-atlas` (add `--force` to skip the
  confirmation prompt) deregisters the whole repo and, per Skulto's own docs,
  removes what it installed from it.
- **Repo `.claude/skills/` (vendored).** `tooling/vendor-skills.sh <target-repo-dir>
  --uninstall` removes every skill this tool vendored into that target (from its
  own `.atlas-vendored` marker) plus the marker, `NOTICE.md`, and
  `LICENSE-CC-BY-4.0` it wrote, then review and commit the removal like any other
  vendoring run. Add `--dry-run` to preview first. This does **not** retract
  `--with-lens-coverage-hook`'s separate wiring into the target's
  `.claude/settings.json` — that flag has no prune/uninstall equivalent yet
  (see the script's own `--help`); remove the
  `PostToolUse(Read)`/`PostToolUse(Skill)`/`PreToolUse` hook entries and
  `.claude/hooks/lens-coverage/` by hand if you vendored it.
- **`/atlas-init`'s routing block** (`CLAUDE.md`/`AGENTS.md`). No automated
  removal step exists — delete the block between the
  `<!-- BEGIN code-quality-atlas routing -->` / `<!-- END code-quality-atlas
  routing -->` markers (inclusive) from both files by hand, and commit the
  change alongside whichever channel's own removal above you're doing.
  `/atlas-init` also appends a `.claude/.atlas-lens-coverage/` entry to
  `.gitignore` (issue #551); this isn't removed by the routing-block deletion
  above and is harmless to leave even without the plugin installed, so no
  action is needed there either.
- **Account skills on claude.ai.** Remove each uploaded skill from Settings →
  Features individually — there is no bulk-delete confirmed for this GUI, the
  same asymmetry noted for the upload side in
  [`distribution.md`](distribution.md)'s Channel A.
