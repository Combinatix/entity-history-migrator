# AGENTS.md — Entity History Migrator

Instructions for AI assistants and coding agents working in this repository. Apply these instructions to the entire repository. [CONTRIBUTING.md](CONTRIBUTING.md) is the authoritative development policy; this file is the entry point, not a second specification.

## Start every development session here

1. Verify the repository, working branch, exact HEAD and integration manifest version. The current development branch for 0.9.x is `feature/ownership-0.9.0`; preserve stable `main`. Do not assume a previous chat summary reflects current source.
2. Read [CONTRIBUTING.md](CONTRIBUTING.md), [ROADMAP.md](ROADMAP.md), [Developer Guide](docs/DEVELOPER_GUIDE.md), the latest applicable [checkpoint](docs/checkpoints/), relevant [CHANGELOG.md](CHANGELOG.md) and [TESTS.md](TESTS.md) entries, and relevant open [issues](https://github.com/Combinatix/entity-history-migrator/issues).
3. Inspect the actual relevant source at the verified commit before making architectural or implementation proposals. Code describes implemented behavior; the Developer Guide and ROADMAP describe agreed design and planned work. Identify discrepancies rather than silently resolving them.
4. Summarize the current state, unresolved decisions and proposed scope. Reuse earlier decisions and working mechanisms before introducing new ones.

At the creation of this file, development is paused after 0.9.5.5. Read the [ownership architecture checkpoint](docs/checkpoints/Entity_History_Migrator_checkpoint_v0.9.5.5_ownership_architecture_2026-12-11.md) before resuming that work. Later approved documentation may supersede this historical checkpoint. Do not treat it as approval for the next build.

## Approval boundaries

- Discussion, analysis, design proposals and approval of documentation are not approval to implement.
- Obtain explicit owner approval for the concrete source change and build version before editing integration source or creating a source commit. A request to save documentation authorizes only the described documentation changes and their commit on the working branch.
- Do not build, push source changes, merge, tag, release, reset metadata or perform destructive tests without the applicable explicit approval. Never force-push or overwrite concurrent work.
- Keep changes within the approved scope. Report blockers, assumptions, discrepancies and unverified behavior.

## Architecture and implementation

- Prefer simple, maintainable solutions. Understand real callers and their required information before designing APIs. Do not invent infrastructure for hypothetical cases.
- Reuse existing tested mechanisms. Avoid parallel algorithms, duplicate ownership inference, unnecessary refactoring and speculative abstractions.
- Respect the existing separation of Ledger, Timeline, Monitoring, database backend, ownership evaluation, decision logic, Journal, Worker and Orphanic. Follow the agreed rules in the Developer Guide.
- Ledger is passive evidence of processed history. Resolve complete revisions before filtering by owner/location. Ownership evaluation consults effective Ledger evidence first, then monitored Timeline evidence; unresolved ownership is Unknown. Never revive stale moved or deleted claims.
- Distinguish ownership evidence from actual physical records. Stored counts and unqueried values are not current physical counts. Keep analysis read-only. Preserve whole-segment identities and immutable time boundaries.
- The possible decomposition of monolithic OA into shared functions is an open design question documented in the checkpoint, not an approved source change. Do not restart the exploratory implementation without reviewing that checkpoint and obtaining approval.
- Preserve storage schemas, identifiers, native Home Assistant compatibility, backend abstraction, locking, durable approval and recovery protections unless explicitly approved otherwise. Keep Orphanic scanning independent.

## Safety and verification

- Protect history and metadata. No silent resets, automatic schema conversions, unreviewed deletes or broadened write scopes. Follow the storage compatibility and data safety policies in CONTRIBUTING.
- Test algorithms and simulated failures in CI. Use explicitly confirmed disposable databases for destructive regressions. Installed diagnostics should exercise real installation-specific resources, preferably read-only.
- Run `python scripts/validate.py` with Python 3.12 or newer when appropriate. Verify native HA tests, package and the actual CI outcome for the exact source commit. Never claim tests passed without evidence.
- Distinguish aggregate counts, ownership correctness, exact data content and recovery verification. A green diagnostic or CI run alone is not production acceptance.
- Never commit secrets, runtime logs, database exports, production entity identifiers or private storage snapshots.

## Documentation and handover

- English is mandatory for all repository content. Use the owner's language in private discussion.
- Maintain one authoritative location for each topic. Update living documentation in place, distinguish implemented, agreed and proposed behavior, and preserve historical checkpoints and changelog entries.
- Record approved builds, exact source commits, test evidence, failures and limitations in the appropriate documents. Documentation-only commits do not increment the integration version.
- At major handovers, create a dated checkpoint under `docs/checkpoints/` that explains the verified state, why decisions were made, open problems and what is not authorized. Record unsuccessful approaches as well as successful results.
- Before ending work, verify the changed files and branch HEAD. Report the actual result, version/commit where relevant, and remaining limitations.
