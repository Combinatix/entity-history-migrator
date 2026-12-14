# Contributing and project conventions

These rules apply to human and AI-assisted development, including new chats.

## Repository language policy

English is mandatory for all GitHub content across the owner's projects: documentation, checkpoints, diagrams, code comments, docstrings, UI strings, logs, commits, issues and pull requests. Private discussions may use Czech or another language. Preserve identifiers, proper names and literal evidence; explain non-English evidence in English. Historical checkpoints may be translated without changing facts, dates, status, references or decisions.

## 1. Document responsibilities

| Document | Responsibility |
|---|---|
| [AGENTS](AGENTS.md) | AI entry point and links to authoritative policies |
| [README](README.md) | User overview, installation, configuration, usage and safety |
| [CONTRIBUTING](CONTRIBUTING.md) | Development, documentation, approvals and handover |
| [ROADMAP](ROADMAP.md) | Agreed milestones and provisional plans |
| [Developer Guide](docs/DEVELOPER_GUIDE.md) | Source structure, component responsibilities, current behavior, ownership rules and planned technical design |
| [CHANGELOG](CHANGELOG.md) | Historical changes per build, newest first |
| [TESTS](TESTS.md) | Test scenarios, evidence, failures, limitations and regressions |
| `docs/checkpoints/` | Dated historical handovers |
| Other `docs/` files | Focused design notes with explicit status and links |
| [GitHub Issues](https://github.com/Combinatix/entity-history-migrator/issues) | Bugs, ideas, enhancements and open decisions |

Maintain one authoritative location per topic. Update living documents in place; remove obsolete statements and link related documents instead of repeating specifications. Distinguish implemented, agreed planned and proposed behavior. Record implemented changes in CHANGELOG at the corresponding build.

README must remain a concise user-facing overview of the current source version only: available features, requirements, installation/configuration, essential limitations and data-safety warnings, and links to the authoritative documents. Do not accumulate historical build descriptions, transition procedures, test logs, detailed architecture or future designs there. Update it in place for each approved build. Keep historical evidence in CHANGELOG, TESTS and checkpoints; keep plans in ROADMAP and technical contracts in the Developer Guide. AGENTS is the short AI entry point, not a second development policy.

Checkpoints record the version, exact source commit, branch, scope, test evidence, limitations, open questions, agreed direction and next steps. Use descriptive dated filenames; distinguish multiple checkpoints on the same date. Preserve historical checkpoints and CHANGELOG entries. A later plan may supersede them; do not rewrite history to match it. Documentation moves, merges and broken historical links may be annotated with dated footnotes linking to the replacement, without changing original facts, decisions or evidence.

## 2. Starting or resuming development (including a new chat)

1. Verify repository `Combinatix/entity-history-migrator`, working branch, HEAD and manifest version. Do not rely on chat history.
2. Read CONTRIBUTING, ROADMAP, Developer Guide, the applicable checkpoint linked from ROADMAP, relevant CHANGELOG/TESTS entries and open issues.
3. Inspect the relevant source at the verified commit before proposing or implementing a functional change. Code defines current behavior; Developer Guide and ROADMAP describe current and planned rules. Report discrepancies.
4. Summarize the state, unresolved decisions and proposed scope. Reuse agreed rules; obtain explicit owner approval for the concrete change and build.
5. After approved work, update the relevant living documents, issues and TESTS. Create a checkpoint at major handovers.

Working branch for 0.9.x: `feature/ownership-0.9.0` (branched from the 0.8.23 documentation baseline). Preserve stable `main` until a separately approved release merge. Verify both each session.

## 3. Change approval and development workflow

- No source build, code commit, push, merge, tag or release without explicit owner approval. Approval of a proposal, issue, roadmap or checkpoint is not implementation approval. A request to save documentation authorizes only the described documentation changes and their commit on the working branch.
- Follow the [Build Checklist](#build-checklist) for each approved source build.
- Work on the agreed branch. Verify HEAD before updating a ref; never force-push or overwrite concurrent work.
- Keep commits focused and descriptive. Separate migration-engine and Repairs wording changes where possible; avoid unrelated functional changes or refactoring outside approved scope.
- Verify committed content, changed files, HEAD and CI. Report version, commit, evidence, untested scenarios and blockers. A commit is not a release.
- Preserve unique IDs, device identifiers, storage keys, schemas, Repair IDs, backend abstraction and existing behavior unless approved otherwise. Review schema changes, reset dependencies and current-format recovery before changing persisted formats.
- Use native HA UI and English text. Share code only where genuinely shared; avoid unnecessary folders, abstractions and duplication. Preserve the Migrator/Orphanic boundary and shared infrastructure.

### Design principles

Prefer simple, readable and maintainable solutions for normal Home Assistant use. Entity IDs should be changed for a good reason, not routinely for its own sake; keeping EHM running minimizes unobserved changes. Do not invent elaborate machinery solely for hypothetical combinations of lifecycle events. Document accepted limitations instead, while retaining explicit approval, exact operation scope, ownership checks and data safety. Reuse existing mechanisms before introducing new persistent stores, abstractions or parallel processing paths.

### Before adding a new function

1. Search the existing codebase for functions that already solve the same or a similar problem. Inspect their implementation, callers and tests.
2. Prefer reusing an existing function over creating a duplicate implementation.
3. If an existing function is close but insufficient, evaluate whether to extend it, wrap it or keep the responsibilities separate. Preserve existing behavior and respect the approved change scope.
4. If no suitable function exists, determine its responsibility, owning module and interface according to the agreed architecture and responsibility boundaries before writing code.
5. Only then implement the function and its appropriate regression tests, subject to the existing owner-approval requirements.

Do not introduce a parallel algorithm or duplicate business logic merely to simplify a new caller.

### CI versus installed diagnostics

Owner-approved 2026-12-10. Put algorithm, model, state-machine, synthetic concurrency, simulated failure and disposable-backend regression tests under scripts/ and run them in CI. Do not ship isolated test fixtures as part of the installed integration. Retain administrator diagnostic Actions only where they exercise installation-specific state or resources (such as the actual shared history lock); prefer read-only checks and keep any deliberate contention bounded and explicitly invoked. A CI reproduction of a live probe is still required where practical; do not duplicate the test implementation. Never use live production data for destructive diagnostics. Record CI and real-installation results separately. New runtime probes require explicit scope approval.

### Development storage compatibility policy

Until the owner explicitly decides otherwise, do not implement backward compatibility for changing EHM persistence formats during development. Do not add legacy schema readers, conversion routines, automatic upgrades, fallback formats or downgrade support merely to retain compatibility with earlier development builds. Keep the current schema explicit and reject incompatible persisted formats rather than silently accepting or resetting them.

For every approved build with an incompatible format change, explicitly notify the owner before installation which exact stores are affected, what must be backed up, and how the current-format stores will be recreated. Identify dependent metadata, pending operations, ownership evidence and database Ledger implications before recommending a reset. Where the native reset workflow cannot establish a safe scope, use an explicit owner-controlled manual maintenance procedure.

Owner-approved policy refinement (2026-12-08): every persistent EHM store must have an independently versioned integer schema, not tied to EHM release numbers. Incompatible schemas must block startup. Offer a fixable native Reset Repair only for a supported older-schema reset with a safe scope, backup and dependency/recovery checks. Newer schemas and unsafe or ambiguous reset scopes must remain blocked without a reset action. Require explicit user confirmation; do not silently reset, discard historical measurements or reset Ledger/related ownership metadata outside a reviewed safe scope. Preserve existing history and metadata evidence through appropriate backups. Normal restart and recovery within the current format remain required. See the [Developer Guide](docs/DEVELOPER_GUIDE.md#094--shared-journal-and-storage-schema-validation) for implementation and TESTS for evidence.

Backward compatibility work resumes only after an explicit owner decision. This policy concerns EHM persistence formats, not native Home Assistant API compatibility.

## 4. Issues, ideas and roadmap

Use Issues as the backlog. Search for duplicates; record the problem, expected behavior, reproduction, evidence, alternatives, safety and acceptance criteria as applicable. Separate facts from hypotheses. Use existing labels and link related design, tests, checkpoints and commits. Follow the privacy rules below.

ROADMAP contains agreed milestones and clearly marked provisional plans, not every suggestion. Update ROADMAP and related issues when milestones change; update Developer Guide when design changes. Close issues after the fix or agreed disposition and relevant verification, not merely after documentation or code changes. Preserve historical discussion.

## 5. Version and release housekeeping

Use `MAJOR.MINOR.PATCH[.BUILD]` (owner-approved 2026-12-09). The first three numeric components identify the functional version; the optional fourth identifies successive service builds within that version.

- Before 1.0.0, follow the agreed functional milestones in ROADMAP (for example 0.9.4 for Segment-based Ledger and 0.9.5 for Ownership & Conflict Resolution).
- Use a positive fourth component for diagnostic extensions, fixes, refactoring and optimizations that do not introduce a new functional milestone: 0.9.4.1, 0.9.4.2, and so on. Increment it for each approved materially different service build. Do not write a redundant .0.
- When advancing the functional version, omit the fourth component and start its service-build sequence at 1 if needed. Numeric ordering must be preserved: 0.9.4 < 0.9.4.1 < 0.9.4.2 < 0.9.4.10 < 0.9.5.
- Retain historical -dev versions and their evidence unchanged. A genuine pre-release suffix may still be used for a candidate that must sort before its intended final functional version; do not use -dev as a substitute for post-milestone service builds.
- The owner approves the exact next version and build scope. A version number alone does not establish stability, runtime acceptance or permission to release. Integration versions remain independent of metadata schema versions.

Compatibility review (2026-12-09): Home Assistant 2026.11.0 pins AwesomeVersion 25.8.0. Its [loader](https://github.com/home-assistant/core/blob/2026.11.0/homeassistant/loader.py) admits SimpleVer and PEP440 in addition to SemVer; [AwesomeVersion's pinned regex](https://github.com/ludeeus/awesomeversion/blob/25.8.0/awesomeversion/utils/regex.py) accepts four numeric components and its [comparison tests](https://github.com/ludeeus/awesomeversion/blob/25.8.0/tests/test_compare.py) explicitly include 1.2.3.4 versus 1.2.3. The [HACS comparison utility](https://github.com/hacs/integration/blob/main/custom_components/hacs/utils/version.py) also uses AwesomeVersion. The EHM static validator verifies that runtime VERSION follows the manifest, and packaging uses the complete manifest version in the ZIP and artifact names. No implementation change is necessary for four-component version strings. Native version ordering and the live 0.9.4.1 installation subsequently passed (see TESTS); HACS publication remains untested. The numbering scheme is not strict SemVer.

### Build Checklist

The authoritative integration version is `custom_components/entity_history_migrator/manifest.json`. Python's `const.VERSION` is derived from that file when the module is imported; do not introduce a second manually maintained runtime version. Schema versions remain independent.

#### Before build

- [ ] Verify repository, working branch, HEAD, stable main and current manifest; follow section 2 and obtain explicit owner approval of scope and version.
- [ ] Review relevant source, existing functions, architecture, open issues, storage compatibility and affected tests. Identify required backups or migration/reset implications before installation; do not perform destructive actions as part of a build.

#### Build

- [ ] Implement only approved changes and appropriate regression tests; preserve existing functionality and data-safety constraints.
- [ ] Set the approved version in `manifest.json` only. Keep the runtime version derived and the full version in packaging.
- [ ] Update README with the concise current-version summary, CHANGELOG with a new build entry, TESTS with scenarios and evidence/status, ROADMAP with source version and milestone status, and Developer Guide with the source version and affected architecture/contracts. Review AGENTS only when its entry instructions need a change; update related issues/checkpoints when applicable. Do not copy specifications or rewrite historical evidence.
- [ ] Check the changed files, documentation links, translation parity, schemas, tests and scope. Run available validation; record unavailable checks rather than claiming success.
- [ ] Commit on the agreed branch after verifying its HEAD. Never force-push.

#### After build

- [ ] Verify the committed tree, exact source commit, changed files, branch HEAD, manifest and CI results. Confirm the package is from the exact validated source and uses the manifest version.
- [ ] Record verified CI and installed-test evidence separately in TESTS; mark missing or pending evidence explicitly. Update ROADMAP acceptance status when supported. Documentation-only follow-ups do not increment the version.
- [ ] Report version, commit, CI/package links, actual test results, untested scenarios, limitations and any installation/reset requirements. No implicit release, merge, tag or destructive installed test.

Distinguish test builds, stable packaged baselines and public releases. Never reuse a version for materially different source. Documentation-only commits and issue changes do not increment the version or add CHANGELOG build entries.

Before public release, verify runtime acceptance, installation/upgrade, limitations, safety, dependencies, packaging and repository state. Main merge, release tag, publication and HACS submission each require explicit approval.

## 6. Data safety and privacy

- Never commit secrets, credentials, InfluxDB tokens, `.storage` files, database exports, runtime logs, journal/timeline snapshots or production entity identifiers.
- Use sanitized examples and summaries; keep private diagnostic exports out of Git.
- Test writes in a disposable InfluxDB bucket. Back up the target before testing production history.
- Review approved scope, storage identity, ownership, revalidation, verification and recovery before destructive changes. No wildcard or unbounded delete shortcuts. Do not claim atomic protection against external writers.

## 7. Repairs text and translations

- `strings.json` is the English source; `translations/en.json` must be byte-identical.
- Python supplies named placeholders (e.g. `{source_label}`). Reordering is allowed; renaming or adding requires corresponding Python changes and review.
- Encode JSON line breaks as `\n`. Verify rendered Markdown in HA Repairs; valid JSON does not establish correct rendering.

## 8. Validation and test reporting

Use Python 3.12 or newer:

```bash
python scripts/validate.py
```

Validation checks Python syntax, JSON, translation equality, version consistency and isolated regressions. CI also runs native HA compatibility checks. Report the actual workflow outcome for the exact commit. Neither static, isolated nor native compatibility checks replace HA runtime and InfluxDB tests.

Keep TESTS version-specific. Distinguish direct trace/database evidence, user confirmation, static/isolated checks, native compatibility, partial results and untested scenarios. Preserve failures and accepted limitations. Test destructive operations in disposable buckets, including scope verification, failures, reload and recovery.

### Test register entries

1. Assign an unused stable ID (EH, ST or FUT); never recycle IDs.
2. Record integration version, test date, initial state and action.
3. Record expected and actual results, with record/measurement counts where relevant.
4. Link or identify the evidence (log, export, screenshot or user report).
5. Preserve failures; record fixes separately. Use NOT TESTED without evidence; source inspection alone is not runtime PASS.

#### New test entry template

```markdown
| ID | Scenario | Version | Status | Result / evidence |
|---|---|---:|---|---|
| EH-XXX | Reproducible scenario | 0.x.x | NOT TESTED | Expected and actual result; evidence and timestamp. |
```
