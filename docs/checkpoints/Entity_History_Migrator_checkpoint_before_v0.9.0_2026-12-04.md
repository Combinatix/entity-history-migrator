# Entity History Migrator — checkpoint před v0.9.0

**Datum:** 2026-12-04  
**Výchozí build:** 0.8.18 (závěrečný stabilizační build řady 0.8.x, uživatelsky ověřený)  
**Stabilní main:** 0.7.13  
**Další milníky:** 0.9.x — Orphanic Deletion; 1.0.0 — první stabilní public release; 2.0.0 — Reference Inspector.

> Výchozí dokument pro další chat a vývoj. Nahrazuje plánovací části checkpointu před 0.8.10; starý dokument zůstává historickým záznamem. Žádný nový build, změna kódu, commit, push, merge ani release bez výslovného souhlasu uživatele. Uložení tohoto checkpointu není souhlas s implementací 0.9.0. Před dalším buildem ověřit HEAD a schválit konkrétní rozsah změn.

## 1. Ověřený výchozí stav repozitáře

| Položka | Hodnota |
|---|---|
| Repository | `Combinatix/entity-history-migrator` |
| Feature branch | `feature/orphanic-0.8.0` |
| Poslední zdrojový commit 0.8.18 | `e90ef856864a67016b0f51d89583c319cff709e9` |
| Tree zdrojového buildu | `c18af9e4af5c4007328bde0eb5ea23eb63142a09` |
| CI 0.8.18 | `47330081970`: validate PASS, native-ha-compatibility PASS |
| Main manifest | 0.7.13, znovu ověřeno 2026-12-04 |
| HA runtime | Uživatel potvrdil 0.8.17 a funkční Settings v 0.8.18; podrobnosti níže |

- [Zdrojový commit 0.8.18](https://github.com/Combinatix/entity-history-migrator/commit/e90ef856864a67016b0f51d89583c319cff709e9)
- [ZIP 0.8.18](https://github.com/Combinatix/entity-history-migrator/archive/e90ef856864a67016b0f51d89583c319cff709e9.zip)
- [CI 0.8.18](https://github.com/Combinatix/entity-history-migrator/actions/runs/47330081970)
- [CI 0.8.17](https://github.com/Combinatix/entity-history-migrator/actions/runs/47326421842)
- [Test Register](../../TESTS.md)
- [Changelog](../../CHANGELOG.md)
- [Předchozí checkpoint](Entity_History_Migrator_checkpoint_before_v0.8.10_2026-12-03.md)

Commit ukládající tento dokument je dokumentační nadstavba nad přesně uvedeným zdrojovým commitem. Nemění verzi, zdrojový kód ani persistentní data. Nebyl proveden merge, tag ani release.

## 2. Filozofie, moduly a hranice odpovědnosti

Entity History Migrator (EHM) je nadřazená Home Assistant custom integration. Každý funkční modul má vlastní business logiku, diagnostiku a Repairs, ale společnou technickou infrastrukturu.

- **Migrator:** kontinuita historie při změnách Entity ID, prokazování vlastnictví pomocí Timeline, Journal a Ledger, řešení konfliktů, deletion a restoration.
- **Orphanic:** inventář fyzických Entity IDs, která již nejsou v HA; vlastní Ignore List, scan, Repairs a v 0.9.x schválené mazání celé historie vybraných orphan IDs.
- **Reference Inspector:** plánovaný třetí modul a Device pro 2.0.0; kontrola referencí na Entity IDs v konfiguraci HA. Není součástí 0.9.x ani podmínkou 1.0.0.

Pravidla:
- Neměnit existující chování Migratoru bez explicitního schválení. Refactoring musí zachovat význam stavů, priorit, vlastnictví a časových hranic.
- Moduly nemají přímo přistupovat k interním datovým strukturám druhého modulu. Orphanic dostává read-only scan gate, ne Journal/Timeline/Ledger. Budoucí Inspector může využít explicitní read-only rozhraní k lifecycle faktům.
- Zachovat existující unique IDs, zařízení, storage keys, formáty a konfiguraci. Neměnit main před dohodnutým public release.
- Nativní HA UI, anglické názvy a dialogy; žádný vlastní frontend. Komunikace česky.
- Nevytvářet složky ani abstrakce bez skutečného důvodu. Společný kód do root modulu, tematické složky pro skutečně související více souborů.
- Verzovat manifest/const/dokumentaci při schválených buildech. `strings.json` a `translations/en.json` musí zůstat shodné.
- CI, izolované testy a reálné HA/InfluxDB runtime testy evidovat odděleně. Nepublikovat soukromé logy, .storage, tokeny ani exporty produkčních dat.

## 3. Architektura 0.8.18 — implementováno

```text
custom_components/entity_history_migrator/
    __init__.py                setup/unload, lifecycle, reconciliation
    migrator/
        __init__.py
        timeline.py            immutable lifecycle facts
        journal.py             persistent processing/approval state
        ledger.py              DB ownership and deletion audit
        ownership.py           ownership analysis
        status.py              diagnostic counts and scan gate
        repairs.py             Migrator repair flows
    orphanic/
        __init__.py
        manager.py             scan, RAM inventory, Ignore List
        repairs.py             Orphanic repair flow
    backends/
        __init__.py            backend creation/connection description
        base.py                backend contract
        influxdb_flux.py       all Flux and InfluxDB-specific operations
    entity_navigation.py       shared prefix navigation and selection flow
    trace.py                   shared TraceLog
    worker.py                  Migrator Worker today; shared in 0.9.x
    config_flow.py             setup and options / Ignored entities
    repairs.py                 HA-required repair dispatch only
    helpers.py                 shared formatting and unit utilities
    sensor.py, button.py, binary_sensor.py
    diagnostics.py, const.py, manifest.json
    brand/, strings.json, translations/
scripts/
    validate.py
    test_entity_navigation.py
    test_refactoring.py
    test_restoration.py
.github/workflows/validate.yml
```

Dva HA Devices: **Migrator** (identifikátor config entry ID) a **Orphanic** (config entry ID + `_orphanic`). Celkem 11 entit, bez změny existujících unique IDs.

| Device | Entity / účel |
|---|---|
| Migrator | Queued, Completed, Skipped, Failed |
| Orphanic | Orphaned entities, Ignored entities, Last scan, Scan status |
| Orphanic | Scan, Clear Scan (buttons); Blocked by Migrator (binary sensor + reason) |

Queued = aktuální nedokončené rename revize (pending/analyzing/retry/ready/migrating/approved*); Completed a Skipped = počty uchovaných terminálních revizí, Skipped = ignored + no_source; Failed = aktuální failed revize. Nejde o počty časových oken ani deletion requests. Diagnostické senzory používají stávající 5s polling. Anglické atributy description jsou vyloučeny z HA Recorderu, dynamický reason zůstává.

### Persistence a backend

- `.storage/entity_history_migrator.timeline` v1: rename/delete/restore podle stabilního Registry ID.
- `.storage/entity_history_migrator.journal` v1, schema `timeline-processing-v1`: rename revize a oddělené deletion requests.
- InfluxDB Ledger `_entity_history_migrator_meta`: vlastnictví segmentů, archive a deletion audit.
- `.storage/entity_history_migrator.orphanic` v1: storage identity + Ignore List. Inventář a Last scan jsou od 0.8.15 pouze v RAM, staré uložené scan údaje se při loadu odstraňují. Po restartu není automatický scan a orphan count / Last scan jsou unknown.
- Storage identity váže data na URL/org/bucket; nelze přesměrovat existující schválené požadavky na jinou databázi.
- Aktuální backend InfluxDB v2, Flux, `influxdb-client==1.50.0`, dědí připojení z HA InfluxDB integration. Token se nezobrazuje ani neduplikuje v Settings.
- Jeden TraceLog, `/config/entity_history_migrator.log`, 2 MiB rotace, prefixy [EHM], [Migrator], [Orphanic]. Volba logging je společná; standardní HA log není závislý na souborovém trace.

### Migrator a Entity Restoration

Registry listener zaznamenává lifecycle fakta; při startupu se rekoncilují prokazatelné chybějící přechody. History migration používá vlastnictví intervalů, ne pouhou shodu názvu. Při neprokazatelném vlastnictví vzniká konflikt a rozhoduje uživatel. Nezměněná logika konfliktů Merge/Delete/Ignore/Rename historical data (archive).

0.8.17 doplnila Entity Restoration. Restore je prokazatelný pouze podle téhož stabilního Registry ID a konkrétní párované Delete–Restore události (i když potom následoval Rename či další Delete).

| Stav původní Entity Deletion při restore | Výsledek |
|---|---|
| Čeká na rozhodnutí | Automaticky uzavřít Repair, žádné mazání historie |
| Schváleno, čeká | Respektovat schválené rozhodnutí |
| Probíhá | Nechat doběhnout |
| Dokončeno | Bez změny dokončeného rozhodnutí |
| Review/failed | Ponechat k vyřešení |

Kontrola při live restore, opožděném vytváření issue i startupu. Timeline je trvalý důkaz, Journal chrání přijaté approvals (včetně souběhu se save), Ledger chrání starší nebo přerušená schválená rozhodnutí. Zastaralý otevřený dialog nesmí schválit novou deletion po restore. Pokud nelze ověřit Ledger, Repair se bezpečně ponechá. Evidence se nemaže, neukládá se falešné uživatelské Keep. Případná schválená deletion se týká pouze vlastněné historie před Delete, ne dat vzniklých po restore; interval nepřítomnosti se nepřivlastňuje. Již fyzicky smazaná data nelze obnovit.

### Orphanic a scan gate

```text
Physical history inventory (backend)
    − Entity Registry IDs (including disabled)
    − live State Machine IDs
    − Ignore List
    = active findings
```

Scan je samostatný read-only background task přes request_scan(), **nikoli Worker job**. Ruční Scan, Recheck again, odebrání z Ignore Listu. Žádný periodický ani startup scan. Jen jeden scan najednou. Backend vrací record_count/first_seen/last_seen; počty jsou field records, ne distinct state updates. Scan cache slouží navigaci, nikoli jako budoucí autorita k mazání.

**Aktuální schválená ochrana: globální blokování Orphanicu Migratorem.** Nahrazuje starší návrhy Protected Entity IDs a začlenění scanů do Workeru. Gate je společná read-only funkce pro Scan a binary sensor; blokuje při zpracování lifecycle změny, unfinished/conflict/failed aktuální migraci, otevřené Migrator Repair a queued/review/failed deletion requestu pro daný storage. Kontrola před/po dotazu. Orphanic issues samy nesmějí blokovat Migrator. Žádné per-ID Protected Entity IDs pro 0.9.x bez nové dohody.

Clear Scan zruší cache, last scan/error/blocked stav a agregovanou Repair, nikoli Ignore List. Automatická invalidace při Registry create/remove/actual rename, ne běžné změně metadat. Generační token + state lock brání publikaci starého scanu po clear. Již běžící dotaz může fyzicky doběhnout, ale jeho zastaralý výsledek se nepoužije. Chybný scan zachová předchozí platný cache, pokud nebyla mezitím invalidována. Ignore/unignore má rollback při chybě persistování; clear selected odstraní pouze vybrané cache records, nemění last scan ani DB.

Jediná agregovaná Repair `orphanic_detection`. Root domény dle count; skupiny po underscore tokenech, redundantní úrovně přeskočit. Select All na root i skupinách otevře flat checked leaf. Back o jednu viditelnou úroveň, i bez checked položek. Stale snapshot validace, žádné neviditelné nově přidané IDs. Od 0.8.17 sdílený EntitySelectionFlow (navigation, snapshots, selection validation) pro Repairs a Ignore List; konkrétní actions a form schema zůstávají v příslušném flow.

Actions v Repairs: Clear selected until next scan (default), Add to Ignore List, Delete history of selected entities from DB, ← Back. Ignore List: Remove from Ignore List, ← Back. Reversible actions po Submit bez dalšího potvrzení. Delete má conditional destructive warning na HA 2026.11+ (fallback warning v dropdownu); v 0.8.18 stále pouze informational Close — **Orphanic nemůže mazat historii**.

Settings: General obsahuje děděné connection info v nativním read-only multiline textovém poli, v pořadí database type/URL/organization/bucket/Verify SSL, pak checkbox logging. Migrator settings obsahuje settling delay a Create a Repair issue when an entity is deleted. Connection info se neukládá do options. Nativní HA subtitle Repair je odvozený od názvu integrace, nemění se. Úvodní titles: Migrator — Resolve history conflict; Migrator — Resolve deleted entity history; Orphanic — Resolve orphaned entity history.

### Worker dnes

Jeden stálý Migrator background task s lifetime lock napříč reloady. Při cancellation čeká na in-flight executor write. Pořadí existujících priorit:
1. approved custom target
2. approved conflict delete
3. approved merge
4. ready migration write
5. queued entity deletion decision
6. pending/retry analysis (eligible po settling delay/retry deadline)

První čtyři s write_enabled. INTER_JOB_DELAY = 10 s; WORKER_POLL_INTERVAL = 5 s; DEFAULT_MIGRATION_DELAY = 60 s. Analýza může zapisovat Ledger metadata. Ne všechny přístupy k DB jsou ve Workeru: setup a registry deletion mohou zapisovat ownership metadata; Repair flows čtou counts/plány a mohou připravovat Ledger. Rozlišovat history mutation, metadata write a read-only query; neprovádět neodsouhlasený přesun existujících cest. Orphanic v 0.8.18 Worker nepoužívá.

## 4. Historie změn 0.8.10–0.8.18

| Verze | Dokončený rozsah |
|---|---|
| 0.8.10 | Společný TraceLog, terminologie modulů |
| 0.8.11 | Oddělená HA Devices, sjednocené Settings |
| 0.8.12 | Čtyři Migrator counts, globální gate, Clear selected |
| 0.8.13 | Scan feedback, popisy entit, stručné dialogy |
| 0.8.14 | Clear Scan a automatická invalidace při lifecycle změně |
| 0.8.15 | RAM inventář, persistentní pouze Ignore List, Scope wildcard labels |
| 0.8.16 | Modulární složky, shared helpers, nativní HA utility, CI s reálnými HA imports |
| 0.8.17 | Entity Restoration, společná navigace, hlavičky Repair |
| 0.8.18 | Kompaktní General, read-only multiline connection display |

## 5. Výsledky testů a omezení

- CI 0.8.18: validate i native-ha-compatibility SUCCESS; nativní job používá HA 2026.11.0 / Python 3.14 a pinned backend dependencies. Statická validace a AST-based isolated regression tests používají Python 3.12. Nejde o reálný InfluxDB write test.
- CI 0.8.17: oba jobs SUCCESS. Uživatel po nasazení potvrdil, že stará Deletion Repair zmizela po Core restartu. Dále potvrdil live restore (Repair zmizí) a automatickou invalidaci scan results při lifecycle změnách. Po výzvě k testům sjednocené navigace a Ignore Listu uvedl „Vše OK“, pouze požadoval kompaktnější General.
- 0.8.18 uživatel: „Hotovo, funguje to. Vypadá to jako zamčené pole s textem.“ Funkční General display potvrzen.
- Nezobecňovat tyto zprávy na vyčerpávající manuální test všech approval races, failed recovery a destruktivních operací. Zkoušky schválené deletion při restore, exact boundaries a částečných chyb v živé DB je potřeba evidovat samostatně. Orphanic Deletion zatím neexistuje.

Známé mezery:
- Failed Migrator revision může trvale blokovat scan; recovery UX/policy není rozhodnuta. Neobcházet gate.
- Ledger metadata writes mimo Worker a lifecycle/reload races je nutné zohlednit v návrhu destruktivní operace. Backend nemá atomickou transakci s HA registry; kontroly omezují riziko, neslibují absolutní ochranu proti externímu zápisu nebo změně v průběhu DELETE.
- Není kompletní pytest/HA integration suite ani doklad schválení HACS. Stabilní public release ještě nevydán.
- Odložené: event-driven diagnostika namísto 5s pollingu, plánované/automatické scany, per-ID protection, failed-operation recovery UX, detailní koordinace dalších modulů.

## 6. Roadmapa — schválený směr

| Verze | Milník |
|---|---|
| 0.8.18 | Uzavřený funkční základ Migratoru a read-only Orphanicu |
| 0.9.x | Skutečná Orphanic Deletion, společný Worker, bezpečnost a testování |
| 1.0.0 | První stabilní public release po dokončení a ověření Deletion |
| 1.x | Opravy, optimalizace a menší vylepšení |
| 2.0.0 | Reference Inspector jako třetí modul/Device |

### 6.1 0.9.x — návrh implementace, dosud NEIMPLEMENTOVÁNO

Zachovat existující Migrator priority. Worker bude technický executor historických operací obou modulů, ne obecný executor všech databázových čtení ani všech budoucích EHM funkcí. Orphanic scan zůstává mimo Worker. Společný Worker zpracovává Orphanic Deletion teprve pokud Migrator nic neblokuje; gate kontrolovat při přijetí a bezprostředně před destruktivní operací. Při novém Migrator work nezahájit další orphan delete. Již zahájenou logickou DB operaci bezpečně dokončit/verifikovat; nepřerušovat executor write.

Předchozí plán RAM fronty pro Orphanic je výchozí návrh (bez durable replay po restartu). Samostatný modul drží explicitní seznam uživatelem schválených IDs a identitu backendu; nepřepisovat Migrator Journal. Přesná implementace job interface, stavů, pozastavení batch při blokaci, audit persistence a recovery ještě vyžaduje souhlas. Neprovádět automatický restart částečně dokončeného destruktivního batch.

Doporučené pořadí kroků pro 0.9.x (konkrétní čísla buildů a změny schválit předem):

1. **Návrh backend contractu a audit safety:** backend-neutral exact whole-history deletion pro jedno ID, prověřit Flux predicate, start/stop, budoucí timestampy, count/delete scope, capabilities a oprávnění. Zachovat ownership metadata a nedotčené entity. Žádný wildcard, prefix delete, prázdný predicate či delete bucket. Orphanic nesmí sestavovat Flux.
2. **Společný Worker a admission:** explicitní snapshot checked IDs, ověřená storage identity, stale selection a gate, jediný queued/active Orphanic batch. Použít stávající warning před Submit bez dalšího Confirm/Cancel Delete (dřívější dohoda). Terminální UI uvádí queued, ne hotovo. Původní Migrator pořadí a chování beze změny. Bez destruktivní akce, dokud není bezpečnostní návrh schválen.
3. **Per-entity deletion:** před každým ID znovu zjistit skutečný fyzický stav, Registry včetně disabled, State Machine, Ignore List, storage identity, backend capability/write a Migrator gate. Skutečné aktuální ID nesmí být orphan podle pouhé zastaralé cache. Vlastní exact delete a následný count verify zero. Znovu vyhodnotit Migrator prioritu mezi jednotlivými entitami. Neslibovat transakční atomicitu s HA registry.
4. **Výsledky, progress a rescan:** jednotlivé outcomes a souhrn, shared TraceLog i HA log při chybách. Předběžné outcomes DELETED (verified zero), NO_HISTORY, SKIPPED, FAILED, NOT_PROCESSED; entity-specific error pokračovat, systemic failure bezpečně zastavit; žádné automatické retry destruktivní akce. Po ukončení batch i partial failure požádat o final full scan stejnou samostatnou read-only cestou jako dnes; pokud gate blokuje, nespouštět scan za cenu obcházení gate (detail deferred/rescan feedback dopracovat). Repair vychází z platného výsledku scanu, ne z pouhého delete response. Reload/hard crash může zabránit rescan; nový explicitní scan před další deletion.
5. **Regrese a release hardening:** automatické testy, nativní HA integration compatibility, disposable test bucket a doložený runtime. Teprve poté public release.

Otevřené otázky před prvním destruktivním buildem:
- Přesný contract `delete_all_history(entity_id)` a jeho bezpečný rozsah. Ověřit, že count zahrnuje totéž co DELETE a následný verify.
- Přesné chování batch při nové Migrator blokaci a cache invalidaci: zda pause nebo označit zbývající NOT_PROCESSED; žádné nebezpečné automatické resume. Oddělit approved snapshot od RAM scan results.
- Co při změně record count od schválení, zvlášť pokud přibyly záznamy. Cached count je pouze informační; policy pro rozsah souhlasu ještě neodsouhlasena.
- Zda a jak uchovat výsledky batch, přesná diagnostika Delete status / progress a semantika queued/running/blocked/failed. Dříve navržena RAM queue, ne nový persistentní Journal; případná změna jen explicitně.
- Serializace history writes a metadata writes mimo Worker; revalidate co nejblíže DELETE; bezpečné ukončení/reload a klasifikace systemic/local errors. Nezměnit Migrator algoritmus pouze kvůli Orphanicu.
- Terminální Migrator Keep/Ignore versus pozdější explicitní Orphanic Delete: nepředpokládat automaticky nové oprávnění k mazání, vyjasnit očekávanou semantiku před release.

### 6.2 Bezpečnostní a testovací kritéria 0.9.x → 1.0.0

- Testovat výhradně v odděleném disposable bucketu při prvních destruktivních operacích. Ověřit exact entity ID, podobné prefixy, stejné object ID v jiné doméně, více fields/measurements/tags, prázdný/malformed ID, internal Ledger a jiný bucket beze změny.
- Recheck před každým Delete: obnovena/nově vytvořena entita, disabled Registry entry, State Machine-only ID, nová migrace, nevyřešená Repair, změna backendu, Ignore List a stale selection. Orphanic se nikdy nesmí dostat před blokující Migrator work.
- Ověřit explicitní Select All s deselection, žádný druhý batch, změněné counts, žádná data, local/systemic failure, permission/network failure, partial delete, verify nonzero, reload/cancellation, crash recovery bez auto-replay.
- Ověřit final rescan po úspěchu/partial failure a při blokaci či chybě; nevydávat zastaralé findings za ověřené. Log a progress musí přesně odlišovat queued, running a skutečný výsledek.
- Regrese všech Migrator flows a Restoration (zejména explicitně schválené deletion, rename po restore, data po restore), Ignore List, cache invalidation, gate, identity entit/devices a storage kompatibilita.
- Před 1.0.0 dokončit README, install/upgrade/safety, podporované HA verze, test register a známá omezení; audit tajných údajů, závislostí, licencí a packaging/HACS metadata. HACS publikaci neprohlašovat za hotovou bez skutečného ověření. Release/merge/tag jen po výslovném schválení uživatele. Požadavek na public release není souhlas s jeho vytvořením nyní.

## 7. Budoucí feature 2.0.0 — Reference Inspector

Záměr: při změně Entity ID zjistit, zda se nerozbily automatizace nebo jiné konfigurační reference, a pomoci s jejich opravou. Třetí samostatný Device vedle Migratoru a Orphanicu, vlastní diagnostics, Repairs a options. Sdílet lifecycle fakta (stabilní Registry ID a historie aliasů), TraceLog a vhodné společné utility přes jasné rozhraní. Nezavádět preventivně třetí Device ani jeho infrastrukturu v 0.9.x.

Předběžný rozsah, nikoli slíbená úplná podpora všech zdrojů: Automations, Scripts, Scenes, Helpers, Dashboards a staticky rozpoznatelné Jinja references. Rozlišit skutečně neplatný odkaz od disabled/unavailable entity, dynamické šablony, reuse starého Entity ID jinou registry identity, chain rename a restore. Historie rename dává kandidáta na opravu, není sama důkazem bezpečné náhrady.

Základní workflow: read-only discovery → report/Repair s old ID, navrženým current ID a konkrétními dotčenými objekty → explicitní schválení změny uživatelem → ověřit aktuální konfiguraci, použít podporovaný HA mechanismus a zkontrolovat výsledek. Automaticky nepřepisovat YAML, .storage ani dynamické templates. Konkrétní API, způsob sledování změn, podpora YAML vs UI konfigurace, reload a rollback budou předmětem návrhu 2.0.0. Nelze garantovat detekci všech dynamicky sestavovaných referencí.

Architektonická podmínka 0.9.x: oddělené moduly, sdílené read-only lifecycle rozhraní tam, kde bude skutečně potřeba, žádný předpoklad, že všechny EHM operace jsou history jobs. Inspector nebude důvodem měnit stávající Migrator/Orphanic bezpečnostní pravidla ani odkládat 1.0.0.

## 8. Před zahájením dalšího buildu

Otevřít tento dokument, ověřit aktuální HEAD, přečíst příslušný zdrojový kód, potvrdit konkrétní design a schválit build. Nepřebírat neplatné návrhy ze starého checkpointu: **global gate, scan mimo Worker, cache pouze RAM, žádný per-ID protected set nyní**. Dokumentace dalších návrhů není autorizace k implementaci. Dalším krokem je diskuse návrhu Orphanic Deletion / shared Worker pro 0.9.0.
