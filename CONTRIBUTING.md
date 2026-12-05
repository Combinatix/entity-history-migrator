# Contributing and project conventions

Thank you for helping improve Entity History Migrator (EHM).

This is the authoritative document for development, documentation, versioning and project-management conventions. It applies to human and AI-assisted development, including a new chat. Update this document in place when a convention changes.

## Repository language policy

English is mandatory for all GitHub content across the owner's projects: documentation (including checkpoints and diagrams), source comments and docstrings, user-facing UI strings and log messages, commit messages, Issues and Pull Requests. Private development conversations may use Czech or another language. Preserve exact identifiers, proper names and literal evidence where required; explain any non-English evidence in English. A translation-only update to a historical checkpoint is permitted if its original facts, dates, status, references and decisions remain unchanged. Do not silently revise historical conclusions.

## 1. Document responsibilities

| File / location | Purpose | Maintenance |
|---|---|---|
| [README.md](README.md) | Current public overview, installation, configuration, usage, safety and links | Update in place; no accumulated release notes or duplicate roadmap |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Project rules, development workflow, versioning, documentation, approvals and handover | Update in place |
| [ROADMAP.md](ROADMAP.md) | Authoritative future milestones and agreed version scope | Update in place; link individual issues; mark tentative plans |
| [Architecture and ownership rules](docs/EHM_Architecture_and_Ownership_Rules.md) | Current architecture, component responsibilities, data ownership, behavior and agreed planned rules | Update relevant sections in place; remove obsolete statements; do not append competing versions of the rules |
| [CHANGELOG.md](CHANGELOG.md) | Historical changes in each integration build/version | Add a new version section, newest first; preserve previous entries |
| [TESTS.md](TESTS.md) | Test scenarios, evidence, status, failures, limitations and regressions | Add or update test results while retaining version-specific history and previous failures |
| docs/checkpoints/ | Dated snapshots of development state and handover context | Create a new dated, descriptive Markdown file; preserve earlier checkpoints as historical records |
| [Orphanic](docs/ORPHANIC.md) | Detailed scanner, cache, Ignore List, Repairs and scan gate behavior | Update in place; architecture contains only the module overview |
| Other docs/ files | Focused design notes when needed | Maintain clear status and link the relevant authoritative document/issue |
| [GitHub Issues](https://github.com/Combinatix/entity-history-migrator/issues) | Bugs, ideas, enhancements, open design questions and actionable work | Create or update individual issues; link related design, roadmap, commits and tests |

### Single source of truth

Do not maintain multiple authoritative copies of the same information. README links to ROADMAP instead of reproducing the milestone list. Architecture documents distinguish **implemented**, **agreed planned** and **open/proposed** behavior. When a rule changes, edit the affected section of the living document, remove contradictory obsolete text, update related links and record the implemented change in CHANGELOG at the corresponding build. Git history and checkpoints preserve previous states; the live architecture document must not become an append-only discussion.

A checkpoint records a specific moment: version and exact source commit, branch, implemented scope, evidence of testing, known limitations, open questions, agreed direction and next steps. It is not a replacement for the living rules or roadmap, and a past checkpoint's plans may be superseded. Do not edit historical checkpoints merely to match today's plan. Use descriptive filenames including a date; multiple checkpoints on one date need distinct subjects.

## 2. Starting or resuming development (including a new chat)

1. Identify repository `Combinatix/entity-history-migrator`, actual working branch and current HEAD; read the manifest for the current source version. Do not infer the latest build or branch from chat history alone.
2. Read this file, [ROADMAP.md](ROADMAP.md), [Architecture and ownership rules](docs/EHM_Architecture_and_Ownership_Rules.md), the latest applicable checkpoint linked from the roadmap, relevant CHANGELOG/TESTS entries and open issues.
3. Inspect the exact relevant source at the verified commit before proposing or implementing a functional change. Treat the code as evidence of actual behavior and the architecture/roadmap as the agreed or proposed design; report discrepancies rather than silently reconcile them.
4. Summarize current state, unresolved decisions and proposed scope. Reuse prior agreed rules. Obtain explicit owner approval for the concrete change and build before implementation.
5. After approved work, update the appropriate living documentation, issue and test register. At major handovers create a checkpoint with the source commit, evidence and next decisions. Do not restart design from scratch or rely exclusively on chat memory.

Current working branch at adoption of these conventions: `feature/orphanic-0.8.0`; main is the stable baseline until the separately approved public release. Verify these values each session rather than treating them as permanent.

## 3. Change approval and development workflow

- Do not change existing functionality or undertake refactoring with behavior changes outside the explicitly approved scope. Proposals, issue creation, roadmap approval and checkpoints are not authorization for implementation.
- No new source build, code commit, push, merge, tag or release without explicit owner approval. An explicit request to save documentation to the repository authorizes only the described documentation changes and their commit on the working branch.
- Before a build, confirm the version and scope, inspect current HEAD and relevant code, and identify affected data formats and regression tests.
- Work on the agreed development branch. Preserve stable main until a separately approved merge. Never force-push or overwrite concurrent work; verify HEAD before updating a ref.
- Keep commits focused and descriptive. Separate migration-engine changes from Repairs wording changes where possible. Do not mix unrelated functional changes into documentation or refactoring commits.
- Verify committed content, changed files, branch HEAD and CI status where applicable. Report source version, commit, test evidence, untested scenarios and any blockers. A commit is not a released build.
- Maintain compatible unique IDs, device identifiers, storage keys, schemas, repair IDs, backend abstraction and existing behavior unless a specific change is approved. Changes to persisted formats require a deliberate upgrade/recovery design.
- Keep native HA UI and English UI text. Use shared code only where it is genuinely shared; avoid needless folders, abstractions and duplicate logic. Maintain the Migrator/Orphanic module boundary and shared infrastructure as described in the architecture document.

## 4. Issues, ideas and roadmap

Use GitHub Issues as the backlog for bugs, enhancements, ideas and unresolved design questions. Search for an existing relevant issue before opening a duplicate. Record the observed behavior or problem, expected behavior, reproduction steps and evidence when available, proposal/alternatives, safety and acceptance criteria. Separate facts from hypotheses. Use appropriate existing labels and link related issues, tests, checkpoints and commits. Do not publish production identifiers, raw logs or secrets.

ROADMAP contains only agreed milestones and clearly identified provisional plans; do not turn every suggestion into a promised release feature. When a milestone changes, update ROADMAP and related issues; change the architecture document only when the design itself changes. Close issues after the fix or agreed disposition and relevant verification, not merely because an idea was documented or source was written. Preserve historical discussion.

## 5. Version and release housekeeping

Use the existing three-part format `MAJOR.MINOR.PATCH`. Before 1.0.0, minor versions represent agreed development milestones and patch versions identify individual builds within a milestone. The owner approves the exact next version. Current milestones are defined in ROADMAP; do not infer them from earlier checkpoints. No automatic version increment merely because a document or issue changes.

When changing the integration version, update both:

- `custom_components/entity_history_migrator/manifest.json`
- `custom_components/entity_history_migrator/const.py`

Also update CHANGELOG with the actual change and TESTS with its test scope/results; update README current source version and affected architecture sections. Distinguish test builds, stable packaged baselines and publicly released versions. Do not reuse a version for materially different source. Record the exact source commit and link the appropriate ZIP/CI run when providing an approved build. A docs-only commit does not change the integration version and does not create a new build/version entry in CHANGELOG.

Before a public release, verify runtime acceptance, installation/upgrade, documented limitations, safety, dependencies, packaging and repository state. Merge to main, create a release tag, publish a release or submit to HACS only after separate explicit approval.

## 6. Data safety and privacy

- Do not commit Home Assistant secrets, InfluxDB tokens, credentials, `.storage` files, database exports, runtime logs, journal/timeline snapshots, or production entity identifiers.
- Use sanitized examples and summaries in repository documentation and issues. Keep private diagnostic exports out of Git.
- Use a disposable InfluxDB bucket for write-operation testing. Back up the target before testing production history.
- Review the exact approved operation scope, storage identity, ownership, revalidation, verification and recovery before destructive changes. Do not use wildcard or unbounded delete as a shortcut. Never promise atomic safety against external writers when the backend cannot guarantee it.

## 7. Repairs text and translations

- `strings.json` is the source English text.
- `translations/en.json` must remain byte-identical to `strings.json`.
- Existing named placeholders such as `{source_label}` are supplied by Python. You may reorder existing placeholders in text, but do not rename or invent them without changing and reviewing the corresponding Python flow.
- In JSON strings, encode line breaks as `\n`. Validate the rendered Markdown in Home Assistant Repairs; JSON validity alone does not prove that the layout is correct.

## 8. Validation and test reporting

Run the static validation script using Python 3.12 or newer:

```bash
python scripts/validate.py
```

This checks Python syntax, JSON validity, byte equality of `strings.json` and `translations/en.json`, and consistency between the manifest and Python version constants. This is static validation only. The repository also contains isolated regression tests and a native Home Assistant compatibility CI job. Check the actual workflow and report its observed outcome. These checks do not replace Home Assistant runtime testing or verification against InfluxDB.

Keep TESTS evidence version-specific. Distinguish static/isolated checks, native HA compatibility, user-confirmed runtime results, direct trace/database evidence, partial results and not-tested scenarios. Keep previous failures and accepted limitations in the test register; do not silently rewrite history or promote untested behavior to PASS. For destructive workflows, test in a disposable bucket and include failure/reload/recovery and scope-verification cases.

### Test register entries

1. Assign the next unused stable ID (`EH-027`, `ST-013`, `FUT-016`, etc.). Do not recycle old IDs.
2. Record the exact integration version and test date.
3. Describe the initial state and action, not just the feature name.
4. Record expected and actual results, including record and measurement counts where relevant.
5. Link or name the supporting log, JSON export, screenshot or user confirmation.
6. Keep previous failures in the register and add a separate row for the version that fixes them.
7. Use **NOT TESTED** when there is no evidence. Do not infer a PASS from static code inspection.

#### New test entry template

```markdown
| ID | Scenario | Version | Status | Result / evidence |
|---|---|---:|---|---|
| EH-XXX | Short, reproducible scenario | 0.x.x | NOT TESTED | Expected result; actual result; evidence filename and timestamp. |
```

