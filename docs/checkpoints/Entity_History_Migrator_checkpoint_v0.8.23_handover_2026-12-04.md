# Checkpoint — 0.8.23 handover před revizí vlastnictví (2026-12-04)

## Zdroj a stav projektu

- Repo `Combinatix/entity-history-migrator`, větev `feature/orphanic-0.8.0`.
- Verze **0.8.23**, přesný zdrojový commit [6df884b32633f492e8a910dd59eae8028d35f170](https://github.com/Combinatix/entity-history-migrator/commit/6df884b32633f492e8a910dd59eae8028d35f170), tree `6b28c2109d33daa58cdafd02119ccc99feb2a42a`.
- [ZIP buildu](https://github.com/Combinatix/entity-history-migrator/archive/6df884b32633f492e8a910dd59eae8028d35f170.zip), [CI 47429614478](https://github.com/Combinatix/entity-history-migrator/actions/runs/47429614478) — validate a native-ha-compatibility PASS.
- Dokumentační předání nemění zdrojový build, verzi, main, tag ani release. Poslední stabilní zabalený baseline 0.7.13.
- Navazujeme na [0.8.22 cleanup](Entity_History_Migrator_checkpoint_end_of_v0.8.x_2026-12-04.md) a [revizi vlastnictví](Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md); historické checkpointy jsou neměnné. Živý plán je [ROADMAP](../../ROADMAP.md), pravidla [CONTRIBUTING](../../CONTRIBUTING.md) a [architektura](../EHM_Architecture_and_Ownership_Rules.md).

## Uzavřený vývojový baseline

- Migrator a read-only Orphanic Scanner jsou dva HA Devices se sdíleným backendem. Orphanic Delete zatím pouze informativní dialog; sken neřeší ownership, používá Registry + State Machine, RAM cache a per-storage Ignore List. Globální gate a generation invalidation, manuální Scan/Recheck/Clear.
- Timeline eviduje Rename/Delete/Restore a stabilní Registry ID; Journal zpracování migrací a požadavky na řešení Delete; Ledger je database-only evidence intervalů a fyzického umístění. Beze změny persistentních formátů.
- Od 0.8.19 sdílený history_lock přes Worker, Registry Listener, startup a Repairs; executor write se při cancellation dokončí před uvolněním. Worker lifecycle lock zachován. Poll 5 s, inter-job delay 10 s.
- 0.8.21: Developer Action run_test (admin, Trace logging), šest syntetických testů all. Běžné úspěšné produkční lock trace potlačeny, WAIT/CANCELLED a abnormal release zůstávají. Doctor a další diagnostické funkce odloženy; žádné nové Settings ani logger levels.
- 0.8.22: RAM index Journal reconciliation; pozitivní důkaz deleted marker + dokončené Keep/Delete bez požadavku v Journalu umožňuje přeskočit rekonstrukci, jinak původní recovery. Načtení pozitivních důkazů jednou na Registry identitu. Ověření archive ID proti Registry a State Machine před zápisy, fail-stop diagnostiky, Node 24 CI.
- 0.8.23: samostatné SETUP/UNLOAD START/DONE, monotonic duration, UNLOAD FAILED při false návratu platform unload; separator na začátku setup. Worker START/STOP samostatné.

## Ověření 0.8.23 a měřicí baseline

| Kontrola | Výsledek |
|---|---|
| CI validate / native-ha-compatibility | PASS / PASS |
| Runtime run_test: all | 6/6 PASS, 0 FAIL/ERROR/SKIP, 10.017 s |
| Core restart, SETUP | 3.054 s |
| Native Reload config entry, SETUP 1 | 2.319 s |
| Native Reload config entry, SETUP 2 | 2.391 s |
| Průměr dvou idle reload setup | 2.355 s |
| UNLOAD callback | 0.002 s oba |
| Celý reload, UNLOAD START → SETUP DONE | 2.324 s / 2.395 s |

Runtime log potvrzuje UNLOAD START → UNLOAD DONE → WORKER STOP → SETUP START → tři Restoration zprávy → WORKER START → SETUP DONE. Worker končí mimo unload callback. Testy obsahují záměrné exception/cancellation, nejsou skutečný souběh databázových zápisů. Předchozí 0.8.22 rovněž oba CI a 6/6 runtime PASS. Viz [TESTS](../../TESTS.md), kde je zachováno historické ověření 0.8.19–0.8.23. CPU a počty skutečných DB dotazů nezměřeny. Starý interval 4.607 s ve 0.8.20 začíná jinou viditelnou událostí; nelze z něj přesně odvodit zrychlení. Stav všech nevyřešených Repairs, crash recovery a souběžné DB write/reload scénáře nejsou plně runtime ověřeny.

## Následující etapa — 0.9.x, ownership

**Issue #2**: při opětovném použití Entity ID může existující cizí/neznámá historie uniknout detekci, i když původní zdroj má nula záznamů. Ověřená implementační mezera; detailní reprodukce a test matrix v [ownership checkpointu](Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md).

- Existující Deletion Repair záměrně zahrnuje pouze prokázanou historii: unknown nebo archived history zůstává nedotčena. Toto bezpečnostní pravidlo zachovat. Neznámá historie se však musí zohlednit v detekci konfliktu při opětovném použití Entity ID; neznamená automatický Delete ani automatický převod vlastnictví.
- Dohodnutý směr: stable registry identity, half-open UTC intervals; prokázaná stejná identita bezpečná automatická migrace; cizí/neznámá historie Conflict Repair i bez časového překryvu. Create/Rename/Restore, target-only/zero-source, cross-identity Ledger lookup.
- Otevřené před implementací: legacy proof, ownership transfer, archive/tombstones, overlap/Merge collision a unit rules, Ignore scope, storage_identity migration Journal, recovery/revalidation a souběh. Nepřidávat per-sample registry metadata ani druhý persistentní Ledger. Prověřit zachování dodatečných tags při COPY.
- Skutečné DB testy v disposable bucketu: přesné timestamps, hodnoty, measurements, fields/tags, fyzická umístění, Ledger, zero-source, reuse, recovery, archive stale target, explicitní scope. Neprohlašovat count verification za důkaz hodnotové shody ani history_lock za ochranu před externími zapisovateli.
- 0.10.x: Orphanic Deletion po ownership revizi přes shared Worker, explicitní scope a warning, revalidation, verification, rescan; durability/recovery pravidla dosud otevřená. 1.0.0 až po obou etapách a release validation; Reference Inspector později 2.0.0. Doctor odložen.

## Handover a úklid dokumentace

- Zastaralý `docs/ORPHANIK_RECHECK.md` z 0.7.12 nahrazen jediným aktuálním [ORPHANIC_RECHECK.md](../ORPHANIC_RECHECK.md). Původní návrh zůstává v Git historii a historických checkpointech. Odkaz FUT-015 aktualizován, původní kontext zachován. Žádné zdrojové soubory ani historické checkpointy odstraněny.
- Repo inventář neobsahuje zřejmé runtime logy, dočasné build artefakty nebo přebytečnou další kopii živé dokumentace. Úplný audit nepoužitých funkcí nebyl dokončen; assets, HA entrypoints, translations, test scripts a historické snapshoty nejsou kandidáty na slepé mazání.
- Přechod na návrh 0.9.x neznamená souhlas s konkrétním buildem. Před změnou vždy potvrdit scope/version podle CONTRIBUTING. Priorita: ownership → Orphanic Deletion, ne další nesouvisející diagnostika.
