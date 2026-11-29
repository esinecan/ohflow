# Validated releases

`main` integrates changes. The release workflow advances `release` to an exact commit from
`main` after its source tests and package checks pass. The default branch stays `main`.
Feature work goes through a pull request to `main`.

The suite runs on every push to `main` and every pull request, including changes to Markdown.
It runs the source suite and Worker tests on Ubuntu and Windows, builds one portable ZIP and one
plugin ZIP, then installs that same portable ZIP in a temporary directory on both systems. The
install check loads the CLI, constructs the quickstart campaign and checks the companion Node
entry points. The same jobs check the plugin ZIP against OpenAI's upload rules, validate its tree
with a pinned Claude Code CLI, install it with a pinned Codex CLI and run the same check from the
plugin's skill folder. It needs no model login and starts no agents. Host deployment and vendor
installation checks belong to the packages that use those services.

## Source and package identity

The version is `0.0.N`, where `N` is the number of commits reachable from the source commit.
Every descendant has a larger count. Full git history is required. A revert is another commit
with another version, even when it restores the files of an earlier release. These versions
identify releases and make no API compatibility promise.

The builder reads `git archive` of the full source SHA. Local edits never enter the package.
The ZIP contains the complete committed repository under `ohflow/`, including `scripts/`,
`host/`, `worker/`, `references/`, examples and settings. It also contains generated
`RELEASE.json` with the version and source SHA. Timestamps, file order and permissions are
fixed, and ZIP storage uses no compressor whose output might vary across versions.

The builder also writes `ohflow-plugin-0.0.N.zip`, the full plugin that Claude Code, Codex and
OpenAI's directory install, with the same fixed storage. [The Anthropic directory section](#anthropic-directory)
describes its tree. The adjacent `manifest.json` records the version, immutable tag, full source
SHA, the size and SHA-256 of both ZIPs and every source file's SHA-256. The tag is
`ohflow-v0.0.N`. No version file is committed back to `main`, so a promotion cannot cause another
version commit.

Both install jobs consume the candidate built after the source suites. The publisher reuses
that candidate from the successful suite run. It never rebuilds it. A partial CI rerun may reuse
earlier passing jobs and the candidate from its original job attempt, but the latest execution
of every required job must pass.

## Enable the publisher

The publisher requires a dedicated GitHub App installed only on this repository. Give it
Contents write, Workflows write and Administration read. Contents writes tags, release assets,
the release branch and the branches `claude-plugin` and `claude-directory`. Workflows permits advancing a ref when the validated commit includes
workflow files. Administration read checks that release immutability is enabled. It has no
administration write permission. The workflow's ordinary token has Contents read and Actions
read for validation evidence.

1. Create and install the App. Store its numeric App ID in the repository variable
   `OHFLOW_RELEASE_APP_ID` and its private key in the Actions secret
   `OHFLOW_RELEASE_APP_PRIVATE_KEY`. The workflow requests a short-lived token for this repository.
2. Generate the five ref ruleset templates, substituting the App's ID:

   ```bash
   python -m release.promote --rulesets 123456
   ```

   Import each object as a separate active repository ruleset. `ohflow release branch` restricts
   creation, updates and deletion of `refs/heads/release`, with only this App allowed to bypass.
   `ohflow release tag creation` restricts creation of `refs/tags/ohflow-v*` to the App.
   `ohflow immutable release tags` restricts updates and deletion of those tags with no bypass.
   `ohflow claude-plugin branch` and `ohflow claude-directory branch` restrict creation, updates
   and deletion of `refs/heads/claude-plugin` and `refs/heads/claude-directory`, with only this App
   allowed to bypass. Audit them with an owner token using `GITHUB_REPOSITORY=owner/repo`, `GH_TOKEN` and
   `python -m release.promote --attest-rulesets 123456`. Store the resulting JSON in the
   repository variable `OHFLOW_RELEASE_RULESET_POLICY`.
   The audit requires visible bypass actors and rejects additional actors. GitHub omits these
   lists from the release App's response, so the publisher checks the audited ruleset IDs and
   server update timestamps alongside their live protections. Any edit requires another audit.
   The App keeps Administration read. An audit created from redacted actor lists is rejected.
   A change that adds a ruleset to `release.promote` stops every promotion until that ruleset
   exists, so import it and run the audit from the change's branch before the change merges.
3. Enable release immutability in repository Settings, General, Releases. Verify it with
   `gh api repos/esinecan/ohflow/immutable-releases`, which must report `enabled: true`.
   [GitHub documents the setting and its effect on assets and tags](https://docs.github.com/en/code-security/concepts/supply-chain-security/immutable-releases).
4. Review and merge the release implementation through a pull request. Its merge commit runs
   the full suite. That successful push run supplies the first candidate and initializes
   `release`. An older suite run without a candidate is ineligible.

Keep the App key in Actions secrets. An administrator can change repository rules, so an
administrative change still requires review. Routine human pushes cannot update the managed refs.

## Promotion and recovery

`release.yml` runs after `suite` completes on `main`. The publisher checks the run's repository,
event, branch, workflow path, conclusion, required jobs, original candidate attempt and source SHA.
A pull request, fork, failed run, cancelled run or skipped package check cannot promote.
The publisher uses code from the trusted default branch and executes no downloaded artifact.
[The workflow-run event has separate permissions from the workflow it follows](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#workflow_run).

One concurrency group serializes publishers. GitHub does not guarantee their order, so the
publisher also checks ancestry and rejects a delayed older commit. It creates the immutable tag,
uploads the assets that `manifest.json` lists to a draft release, checks the uploaded bytes and
publishes the release. A candidate artifact must hold exactly those files. A release built
before the plugin ZIP lists two assets, so a retry of it still finds every asset it needs.
The publisher verifies that the published release is immutable, re-reads the managed branch, then
advances it without force. The branch never points at a version whose assets are still being
uploaded. Then it writes the tree of the bundle's plugin ZIP to `claude-plugin`, and after it the
directory plugin to `claude-directory`, as [the Anthropic directory section](#anthropic-directory)
describes. An interrupted publisher can leave a draft, a complete release awaiting branch
advancement, or an advanced `release` whose plugin commits are missing. A retry of the original run
completes each of them. A failed `claude-directory` write, for example, leaves `release` and
`claude-plugin` advanced and skips the channel-record steps of `release.yml`. The retry then finds
`claude-plugin` at the same version and tree, writes `claude-directory` and records every channel.

Retry the original suite run ID after correcting the reported configuration or upload failure:

```bash
gh workflow run release.yml -f validation_run_id=123456789
```

Use this dispatch, not Re-run on the failed `release` run. A re-run keeps the commit of its
original event, so it repeats the old publisher code after a fix reaches `main`. The dispatch
runs the publisher from the current `main`.

The concurrency group holds one waiting publisher. A newly queued run cancels the one that
waits, so a retry dispatched behind a running publisher can cancel a newer commit's promotion.
When a promotion run shows as cancelled, dispatch it again with its suite run ID.

Existing tags must match the original source SHA, and existing assets must match its original
bytes. The publisher refuses to replace either. A repeated successful promotion makes no writes.
If a newer source has already reached `release`, the older retry reports `stale`.
Candidate artifacts are retained for 90 days, and a missing or expired candidate stops promotion.
Published release assets remain the source for later channel retries.

To recover from a bad release, revert the change on `main` through a pull request. Its validation
produces a new version. Never move an old tag or reset `release` backwards. A history rewrite or
a divergent managed branch stops promotion and requires investigation.

Each publisher reports its source, version, checksum, validation URL and release URL in the job
summary and `promotion.json`. The `release-result` Actions artifact also keeps the original bundle
and channel records, including files left by a partial failure. A failure message names the
configuration or identity check to fix before retrying.

## Four distribution channels

All four channels receive the same desired version, source SHA, tag and package checksum.
Their own jobs select that immutable identity once. They must never resolve a moving branch
separately at different stages. A supported Git install pins the exact tag or SHA from the
manifest. Vendor packages must record this identity when their channel task defines their format.

`release.channels` keeps one JSON record per channel in a directory for one release. Initialize
it from the original bundle, or download the ZIP and `manifest.json` from its GitHub release first:

```bash
python -m release.package verify --bundle bundle
python -m release.package install --bundle bundle --destination installed-skills
python -m release.channels init --bundle bundle --records status
python -m release.channels status --bundle bundle --records status
python -m release.channels retry --bundle bundle --records status --channel skills-sh
```

`install` writes `installed-skills/ohflow/`, preserves executable permissions and refuses to
overwrite an existing destination. Point the harness's skill loader at that installed directory.

`retry` prints the original artifact path and expected checksums after verifying both the bundle
and the channel's desired source. It performs no vendor request. A channel adapter consumes
that result, submits through its verified vendor interface and records the attempt:

```bash
python -m release.channels record --bundle bundle --records status --channel skillsmp \
  --status pending_indexing \
  --evidence "https://skillsmp.com/api/v1/skills/search?creator=esinecan" \
  --note "No catalog sync since this release. The index exposes no source SHA or checksum."
```

Each attempt records its UTC time, status, evidence URL, note and observed identity. Supported
statuses are `published`, `pending_review`, `pending_indexing`, `failed`, `manual_action` and
`unknown`. Record observed values with `--observed-version`, `--observed-source-sha`,
`--observed-ref` and `--observed-package-sha256` only when the channel exposes evidence for them.
Unknown values stay null. A Git channel installs no package, so `--observed-tree` takes the folder
that the channel installed and records `files_sha256`, the SHA-256 of that folder's file list in the
form of the manifest's `source_files`. The list leaves out `RELEASE.json` and every `.git` and
`__pycache__` folder. A file that differs from the committed file only by CRLF line endings counts
as the committed file, because Git for Windows checks text out that way by default. The tree must
hold the whole committed source, as a skills.sh install does. The plugin tree of the Anthropic and
OpenAI channels leaves out `tests/`, `.github/` and `release/`, so its tree would show as drift.

Alignment is `verified` when version and SHA match and either the package checksum or the
installed files match the manifest. It is `drift` when an observed value conflicts, and `unknown`
when the evidence is incomplete.

Preserve each channel's JSON file as that job's evidence and pass the same file to its next
attempt. Independent jobs own different files, so they need no shared mutable status document.
The initial release-result artifact records desired identities with unknown observations.
Publication, review and indexing can finish at different times.

| Channel | What its adapter must prove |
|---|---|
| SkillsMP | A listing whose source link reads `main`, with the window in which `main` runs ahead of `release` recorded as the channel's source exception. [The SkillsMP section](#skillsmp) gives the rule and the check. |
| skills.sh | A tag install whose locked commit equals the manifest source SHA, complete companion files and an update that follows `release`. [The skills.sh section](#skillssh) gives the commands and the results. |
| Anthropic | A generated Markdown plugin on `claude-directory` that Claude Code validates and whose installer installs and runs the release, the directory's own validation and review, its publish setting, and an update that reaches the listing. [The Anthropic directory section](#anthropic-directory) gives the format and the steps. |
| OpenAI | A plugin ZIP from the same tree that Codex installs and loads, OpenAI's upload checks and review, and the hand steps of each version that goes to the directory. [The OpenAI plugin directory section](#openai-plugin-directory) gives the format and the steps. |

These adapters own their credentials and vendor manifests. Package creation alone proves no
directory listing, and a listing without source evidence proves no alignment.

### SkillsMP

SkillsMP has no submission step. Its crawler finds public GitHub repositories that hold a
`SKILL.md`, and the catalog lists each one after a crawl reads it. The FAQ at
`https://skillsmp.com/agent-skills` says that neither publishing a repository nor adding topics
guarantees inclusion or a fixed update schedule. Stars only set the default search order. On
29.11.2026 the catalog held repositories with 0 stars, and the crawler had read one of them within
an hour of its creation.

SkillsMP reads the default branch. Each listing links to it, such as `/tree/main`, and the search
API takes no ref. For ohflow that branch is `main`. Right after each promotion `main` equals
`release`, and between a merge and its promotion `main` runs ahead. That window is this channel's
source exception, and each record of the channel names it in its note.

The search API shows both the catalog's age and the listing:

```bash
curl -s "https://skillsmp.com/api/v1/skills/search?q=agent&sortBy=recent&limit=10"
curl -s "https://skillsmp.com/api/v1/skills/search?creator=esinecan"
```

`updatedAt` is the time of the newest commit SkillsMP saw for a skill, so the first answer's newest
`updatedAt` shows how far the last crawl reached. The second answer lists ohflow once a crawl has
read the repository. SkillsMP exposes no source SHA or checksum, so a record takes the source SHA
from the commit on `main` whose commit time equals the listing's `updatedAt`. Anonymous use allows
50 searches a day.

### skills.sh

skills.sh has no submission step. Its CLI, `npx skills`, installs a skill from a Git repository,
and the directory lists a public repository after the CLI's anonymous install telemetry reports
installs of it. The CLI sends that report unless `DISABLE_TELEMETRY` or `DO_NOT_TRACK` is set, so
the installs of a test run set `DISABLE_TELEMETRY=1` and add nothing to the count. The results
below come from skills CLI 1.9.1 on Windows and Linux, for the agents `claude-code` and `codex`.

| Source given to `npx skills add` | `ref` in `skills-lock.json` | `npx skills update` |
|---|---|---|
| `https://github.com/esinecan/ohflow/tree/release` | `release` | moves `commit` to the source SHA of the newest promotion |
| `https://github.com/esinecan/ohflow/tree/ohflow-v0.0.N` | the tag | keeps `commit` at that release |
| `esinecan/ohflow@<full source SHA>` | the SHA | keeps `commit` at that SHA |
| `esinecan/ohflow` | none | follows `main` |
| `esinecan/ohflow@ohflow-v0.0.N` | none | installs nothing, because the CLI reads `ohflow-v0.0.N` as a skill name |

`esinecan/ohflow#release` and `esinecan/ohflow#ohflow-v0.0.N` behave like the two URL forms. The
README documents the URL forms, because some shells treat `#` as a special character. Each form
with a ref runs `git clone --depth 1 --branch <ref>` against GitHub. Only the bare
`esinecan/ohflow` form may install a snapshot that skills.sh serves. The lock keeps the ref and
the commit that the clone checked out. `npx skills check` exits 1 when the content at the ref
differs from the lock, and `npx skills update` reinstalls it and records the new commit. A global
install with `-g` keeps its ref and commit in `~/.agents/.skill-lock.json` and updates the same way.

The install contains every path in the manifest's `source_files` and no other file. The CLI leaves
out `.git`, `__pycache__`, `__pypackages__` and `metadata.json`, and the repository commits none of
them. A Git install has no `RELEASE.json`. On Linux every file matches its manifest SHA-256, and
`scripts/ohflow/shell_tee.sh` keeps mode 755. Git for Windows sets `core.autocrlf=true` by
default, so a checkout there writes CRLF line endings into text files other than `*.sh`, and most
files match their manifest SHA-256 only after CRLF is converted back to LF. The install check of
`ci.yml` passes on the installed folder on both systems.

With one agent the CLI copies the skill into that agent's folder, `.claude/skills/ohflow` for
Claude Code or `.agents/skills/ohflow` for Codex. With both agents it keeps one copy in
`.agents/skills/ohflow` and links `.claude/skills/ohflow` to it, as a junction on Windows. `--copy`
writes a full copy for each agent.

The CLI also installs from an archive URL, but it refuses an archive larger than 10 MiB unless
`SKILLS_DOWNLOAD_MAX_BYTES` raises the limit. `ohflow-0.0.29.zip` has 10,512,985 bytes, so the
CLI refuses the release asset by default.

For a channel attempt, install the release tag in an empty project with telemetry off. Record the
locked `commit` as the observed SHA and the installed folder as the observed tree:

```bash
DISABLE_TELEMETRY=1 npx skills add https://github.com/esinecan/ohflow/tree/ohflow-v0.0.N -a codex -y --json
python -m release.channels record --bundle bundle --records status --channel skills-sh \
  --status pending_indexing --evidence https://skills.sh/esinecan/ohflow/ohflow \
  --observed-version 0.0.N --observed-source-sha <locked commit> --observed-ref release \
  --observed-tree <project>/.agents/skills/ohflow --note "Listing not yet indexed."
```

Use `published` when `https://skills.sh/esinecan/ohflow/ohflow` shows the skill. The alignment is
`verified` when the locked commit and the installed files match the release.

### Anthropic directory

Anthropic's directory at claude.ai lists plugin bundles. It reads one plugin folder from a
branch or tag of a public GitHub repository, and the folder must hold `.claude-plugin/plugin.json`,
a README of at least 40 words and a license. A plugin of more than 512 files, or one with a
non-image file over 256 KiB, is held for a reviewer on every version. `main` has more than 512
files and test fixtures over 256 KiB, so each promotion generates two plugins instead. The full
plugin goes to the branch `claude-plugin`, which Claude Code and Codex install from GitHub and
OpenAI takes as a ZIP. A Markdown plugin goes to the branch `claude-directory`, which the
directory reads. `main` and `release` keep `SKILL.md` at the root, and the skills.sh install stays
as it is.

`release.claude_plugin` builds the full plugin's tree from the committed files alone, and the
candidate job writes it once as `ohflow-plugin-0.0.N.zip`, under one top-level folder `ohflow/`.
`claude-plugin` holds this tree, and OpenAI takes the same tree as that ZIP:

| Path in the plugin | Content |
|---|---|
| `.claude-plugin/plugin.json` | `release/claude/plugin.json` with `version` set to the release version |
| `.codex-plugin/plugin.json` | `release/openai/plugin.json` with the name, version, description, author, links, license and keywords of `.claude-plugin/plugin.json`, and release notes that name the version and source SHA |
| `assets/logo.png` | `release/openai/assets/logo.png`, the listing icon |
| `.claude-plugin/marketplace.json` | a Claude Code marketplace named `ohflow` that lists this plugin from `./` |
| `.agents/plugins/marketplace.json` | a Codex marketplace named `ohflow` that lists this plugin from `./` |
| `README.md` | `release/claude/README.md`, which names what ohflow runs, sends and fetches |
| `LICENSE` | the repository license |
| `skills/ohflow/` | every bundle file except `tests/`, `.github/` and `release/`, with `RELEASE.json` |

The generator checks the directory's documented limits and stops on a breach: the file count,
file sizes, binary files, incomplete images, names that Windows or macOS refuse, names that differ
only by case, a top-level `bin/`, a lockfile beside `package.json` at the root, rewriting
`.gitattributes` entries, the README length, the license and the manifest name. It also checks
OpenAI's rules, which [the OpenAI plugin directory section](#openai-plugin-directory) lists. A
bundle built before the plugin ZIP gets its tree from the same generator, without the OpenAI
paths when its files hold no `release/openai/`. To rehearse it:

```bash
python -m release.claude_plugin build --bundle bundle --out claude-plugin
claude plugin validate --strict claude-plugin
python -m release.claude_plugin smoke --tree claude-plugin
```

After `release` advances, the publisher writes the tree of the bundle's plugin ZIP as one commit on
`claude-plugin` through the Git data API. It first checks that the ZIP's `skills/ohflow/` holds
exactly the files of the portable ZIP. The commit's parent is the previous tip, the message names the version and the
source SHA, and the ref moves without force. Files that match blobs of the source commit are not
uploaded again. The publisher compares the tree it created with the tree hash it computed
locally. A retry that finds the same version and tree makes no write. A tip with a newer version
makes the write `stale`, and a tip with the same version and other content stops the publisher.
The plugin's `skills/ohflow/RELEASE.json` names the release version and source SHA of each commit.

The directory plugin on `claude-directory` holds only file types that an organization that is not
Verified may ship. Its skill carries the full skill's description and an installer for its own
release. On first use, the skill asks the user, then the installer downloads `manifest.json` and
`ohflow-0.0.N.zip` from the release `ohflow-v0.0.N` of the same version. It unpacks the ZIP only if
the ZIP's SHA-256 equals the package SHA-256 in that `manifest.json`, into
`.ohflow/releases/0.0.N/ohflow` under the user's home folder, and Claude then follows the
`SKILL.md` there. It never clones a
repository. The publisher writes it after `claude-plugin`, in the same way and under the same
rules:

| Path in the plugin | Content |
|---|---|
| `.claude-plugin/plugin.json` | the same file as on `claude-plugin` |
| `.claude-plugin/icon.png` | `release/openai/assets/logo.png`, the listing icon |
| `README.md` | `release/claude-directory/README.md`, which names the download, its SHA-256 and what ohflow runs, sends and fetches |
| `LICENSE` | the repository license |
| `skills/ohflow/SKILL.md` | `release/claude-directory/SKILL.md` with the version, the release URL, the ZIP's size and SHA-256, and the description of the root `SKILL.md` |
| `skills/ohflow/RELEASE.json` | the release version and source SHA |

Besides the full plugin's checks, the generator applies the portal's rule for an organization that
is not Verified: only Markdown, text, JSON, YAML, images and the license, no file that starts with
`#!`, no `CLAUDE.md` or `AGENTS.md`, no package-manager file, and no hooks, servers or `bin/`. The
package smoke runs the skill's own installer against the candidate's ZIP and `manifest.json` by
`file://` URL, checks that a second run reuses the install and that executable modes survive, and
runs the install check from the installed folder. To rehearse it:

```bash
python -m release.claude_plugin build --directory --bundle bundle --out claude-directory
claude plugin validate --strict claude-directory
python -m release.claude_plugin smoke-directory --tree claude-directory --bundle bundle
```

`release.claude_plugin record` adds the `claude-directory` write to the `anthropic` channel record
with status `unknown`, ref `claude-directory` and the commit URL as evidence. The directory's scan, review and
publish state shows only in its developer portal at https://claude.ai/directory/manage, so the
listing's version stays null until someone reads it there.

The developer portal's Validate checks more than `claude plugin validate`. On 29.11.2026 it read
`claude-plugin` at `480f7a9` and reported two kinds of finding:

- An organization that is not Verified may ship only Markdown, text, JSON, YAML and PNG, JPEG,
  GIF, WebP or ICO images, and a `package.json` only with listed fields. ohflow's Python,
  JavaScript, CSS, HTML, font and script files therefore block the listing until the owning
  organization is Verified.
- Sixteen findings are marked "will be refused". Thirteen are files that read a credential from
  the environment and can send it to a server, such as `scripts/ohflow/cloud_spend.py` with
  `CLOUDFLARE_API_TOKEN` and the Worker's sources. Three are files that name the dashboard's font
  file. The portal lets the owner submit such a version and appeal the refusal.

Those findings are about the full plugin. The directory plugin holds none of the files they name,
because the code reaches the user's computer only through the installer.

An organization asks for Verified status under Help and appeals in the portal. The request needs a
paid plan and a domain proven by a DNS TXT record. A person at Anthropic then checks that the legal
name and the website match the domain. Verified status lets a plugin ship code that runs on the
user's machine.

The listing needs the repository owner's claude.ai account and is submitted once. In the developer
portal, select Submit new, then Plugin bundle. Enter the repository, leave the plugin path empty,
enter `claude-directory` as the branch and select Validate. The later steps are the listing details,
the data handling questions, the directory terms and policy, the Auto-publish passing versions
toggle and the submission, which checks that the GitHub account connected on claude.ai can push to
the repository. The portal reads the tracked branch about every 6 hours. Once the plugin is
published, the Claude GitHub App, connected on the plugin's page, lets the directory pick up a push
within minutes.

The portal and Anthropic's documentation describe what follows the submission, and no ohflow
listing has confirmed it yet. The author or a reviewer publishes the first version. Anthropic
decides the publish setting, and the Auto-publish row of the plugin's Overview tab shows it. By
default a reviewer publishes each version. When Anthropic lets passing versions publish
themselves, a new `claude-directory` commit goes live after its scan, unless the scan holds it for a
reviewer. The listing serves the last
published version until then. People who add ohflow on claude.ai get it in chat, in Cowork and,
as `ohflow@synced`, in Claude Code sessions signed in with the same account. The skill's
commands need a computer with Python, git, bash and the harness tools, which Claude Code has.

### OpenAI plugin directory

OpenAI's plugin directory is one directory for ChatGPT and Codex. It takes a plugin as a ZIP upload
at https://platform.openai.com/plugins, and it has no Git source and no submission API. ohflow
goes in as a skills-only plugin. ohflow calls local programs, so `.codex-plugin/plugin.json` sets
`requires_local_executor: true` and the listing carries the Desktop only badge: people install it
in the ChatGPT desktop app and use it in Codex threads that run on their computer.
[OpenAI's submission guide](https://developers.openai.com/plugins/deploy/submission) and
[its page on desktop-only plugins](https://developers.openai.com/plugins/deploy/desktop-only)
describe both.

`release.openai_plugin check` applies OpenAI's documented upload rules to the bundle's plugin ZIP:
one top-level folder with no file beside it; at most 5,000 entries, 100 MB, 512 MiB unpacked and
20 path segments; entries that stay distinct after case and Unicode folding; the Codex manifest's
required fields and text limits; HTTPS listing links; at most three starter prompts; a square PNG
icon of 48 to 4096 pixels; a skill description of at most 1,024 characters; no hooks, app or MCP
configuration; an identity equal to `.claude-plugin/plugin.json`; and, when the tree has one, a
marketplace file that lists only this plugin. `release.openai_plugin smoke` unpacks the ZIP, adds it
to a temporary `CODEX_HOME` as a marketplace through its own `.agents/plugins/marketplace.json`,
installs the plugin with the Codex CLI, checks that Codex lists the skill `ohflow:ohflow`, and runs
the install check from the installed copy. A ZIP from before the marketplace file gets a marketplace
around it instead:

```bash
python -m release.openai_plugin check --bundle bundle
npm install --global @openai/codex@0.160.0
python -m release.openai_plugin smoke --bundle bundle
```

`release.openai_plugin record` adds each promotion to the `openai` channel record with status
`manual_action`, the plugin ZIP's release asset URL as evidence, and a note that the version is not
marked for OpenAI. The listing follows only the versions that the repository owner marks, because
every upload gets its own review. The owner submits a marked version by hand:

1. In the OpenAI Platform organization that owns the listing, complete individual verification.
   The directory shows the verified name as the developer.
2. On the Plugins page, select Upload new or existing plugin, choose the verified developer
   identity and upload `ohflow-plugin-0.0.N.zip` from the release. Save the Metadata & Skills
   findings. Fix a blocking finding in the generator and upload the next version, because a
   version cannot be uploaded twice.
3. Check the listing that the upload imported, accept the policy attestations and select Submit
   for review. A skills-only plugin needs no test cases and no video.
4. After approval, select Publish plugin, and record the attempt with `release.channels record`
   for the channel `openai`, as above.

OpenAI's documentation describes what follows, and no ohflow listing has confirmed it yet. Every
version needs its own upload and review, one review runs at a time, and the owner publishes each
approved version, which replaces the previous one. If the portal refuses `requires_local_executor`,
OpenAI asks the submitting organization to contact its OpenAI representative. The portal rewrites
the uploaded manifest, so a download of the published package can match the release only file by
file under `skills/ohflow/`.

`claude-plugin` is also a plugin marketplace for Claude Code and for Codex, so their users install
each release from GitHub without a directory and its review. `.claude-plugin/marketplace.json` and
`.agents/plugins/marketplace.json` both name the marketplace `ohflow` and list this plugin from
`./`. The generator writes them on every promotion, and the Codex smoke installs the plugin
through the Codex file. The upload ZIP carries both files. OpenAI's documentation names no rule
for them, and its upload has not run yet. Anthropic's scan sees them as JSON, a type that it
allows. With `.claude-plugin/marketplace.json` present, `claude plugin validate` on the folder
checks the marketplace, so the package smoke validates `.claude-plugin/plugin.json` by its path as
well.

## Local rehearsal

Run `python tests/run_tests.py -k release_foundation`. Its isolated git history contains a small
change and a revert. An API fixture rehearses successful initialization, forward promotion,
failed and cancelled validation, missing smoke checks, wrong source, stale and racing jobs,
partial upload recovery, immutable identity conflicts and independent channel retries. The same
tests install the archive outside the checkout and check deterministic bytes despite local edits.
They also generate the plugin, compare its tree hash with `git write-tree`, break each Anthropic
limit and each OpenAI upload rule, run the skill from the plugin, and write, retry, advance and
refuse `claude-plugin` commits through the fixture. They pack the plugin ZIP, refuse a candidate
whose files differ from its manifest's list, refuse a plugin ZIP whose skill files differ from the
portable ZIP, and retry a release from before the plugin ZIP with its two assets. They check that
the Claude Code and Codex marketplace files list only this plugin, and that a tree without them
still passes. For the directory plugin they check its six files and each rule for an organization
that is not Verified, install a release through its installer, refuse a ZIP with one changed byte
and a `manifest.json` of another release without writing a file, write `claude-directory` after
`claude-plugin`, and stop a promotion whose `claude-directory` ruleset is missing.

These checks cover the publisher's decisions. The production acceptance check follows merge:
observe the actual Actions run, immutable release and protected branch, install its downloaded
package, retry the original run and retain its job summary. Then use a reviewed small Markdown
change and its revert to verify automatic advancement without breaking public `main`.
