# Checkpoint — konec etapy 0.8.x (2026-12-04)

## Výchozí zdroj

- Repozitář: `Combinatix/entity-history-migrator`, větev `feature/orphanic-0.8.0`.
- Verze 0.8.22, zdrojový commit [f68b78a7e35c116b520f42709c66180c9f58b8c8](https://github.com/Combinatix/entity-history-migrator/commit/f68b78a7e35c116b520f42709c66180c9f58b8c8), tree `49ccb111bd5826465cd35bf95ac5def37c175aab`.
- [ZIP zdrojového buildu](https://github.com/Combinatix/entity-history-migrator/archive/f68b78a7e35c116b520f42709c66180c9f58b8c8.zip), [CI](https://github.com/Combinatix/entity-history-migrator/actions/runs/47426467011).
- Main/release se nemění. Poslední stabilní zabalený baseline 0.7.13.
- Dokumentační commit nad uvedeným zdrojem nepředstavuje další build.

## Doložené testy

0.8.20 CI oba jobs PASS; runtime lock_contention 5/5 úloh, peak_active=1.
0.8.21 CI oba jobs PASS (47423284892); uživatel poskytl výsledek Action all: 6/6 PASS, 0 FAIL/ERROR/SKIP, 10.011 s, stress 20 tasks / 200 operations, peak_active=1; dvojí zrušení executor operace a vstup následníka po dokončení. Nejde o reálnou souběžnou databázovou mutaci.
0.8.22 CI při vytváření checkpointu: native-ha-compatibility: in_progress; validate: success. Runtime zatím neověřen. Doba startupu po změně ani CPU nezměřeny.

## Uzavření 0.8.x — kandidát, podmíněno ověřením

- Zachováno rozdělení Migrator a Orphanic Scanner, sdílený backend a globální history lock. Orphanic dosud nemaže.
- Developer Action run_test: all / šest jednotlivých testů; po FAIL/ERROR zbývající SKIP. Doctor (budoucí diagnostika selhání) a další testovací funkce odloženy ve prospěch cíle Orphanic Deletion.
- Trace logging Settings beze změny. Rutinní úspěšné lock trace potlačeny mimo testy, WAIT/CANCELLED a chybové uvolnění zachovány.
- 0.8.22: Journal reconciliation používá lokální RAM index; startup načte pozitivní dokončení jednou pro Registry identitu a přeskočí rekonstrukci pouze pro existující deleted marker + dokončené Keep/Delete bez požadavku v Journalu. Nejasný stav zachovává původní recovery. Žádné nové persistentní formáty.
- Archivní alias znovu kontrolován proti Registry a State Machine před zápisy, CI actions aktualizovány na Node 24. Externí souběh není atomicky blokován.
- Ověřit restart (dokončené, nevyřešené, obnovené Delete), recovery, ordinary rename, Orphanic scan a run_test: all. Skutečné destruktivní testy výhradně v disposable bucketu. Přechod na 0.9.x až po akceptaci.

## Další směr a známé mezery

Autoritativní [ROADMAP](../../ROADMAP.md), [architektura](../EHM_Architecture_and_Ownership_Rules.md), [test register](../../TESTS.md) a [checkpoint revize vlastnictví](Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) zůstávají platné. Nejde o změnu dohodnuté specifikace 0.9.x.

- 0.9.x: [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2), cross-identity Ledger lookup, známé vs cizí/neznámé vlastnictví, Create/Rename/Restore a nulový zdroj. Vyřešit storage_identity pro migration Journal, ownership transfer, archive/tombstones, Merge collisions/units, Ignore a legacy evidence. Nepřivlastnit neznámou historii bez souhlasu. Prověřit zachování všech relevantních tags při COPY, neprohlásit count verification za důkaz hodnotové shody.
- Zachovat původní history lock; před destruktivními operacemi revalidace a bezpečné recovery. Otevřené skutečné registry/Worker/Repairs races, reload a crash recovery. Bez plošného refaktoringu nebo změny modelu bez schválení.
- 0.10.x: Orphanic Deletion přes sdílený Worker s prioritou Migratoru, explicitní selection a přesný scope, gate, kontrola Registry/State Machine a ownership, verify, recovery. Detailní pravidla po 0.9.x.
- 1.0.0: stabilní veřejná verze po akceptaci obou etap. Doctor a Reference Inspector nejsou podmínkou. Žádný merge/tag/release bez schválení.
