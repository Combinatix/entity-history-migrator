# Entity History Migrator — checkpoint před v0.8.10

**Datum:** 2026-12-03  
**Aktuální verze:** 0.8.9 (feature branch, uživatelsky ověřené Select All a Ignore List)  
**Stabilní main:** 0.7.13  
**Další plánovaná verze:** 0.8.10 — sjednocení architektury, Worker a logging, ochrana historie  
**Následující plánovaná verze:** 0.9.0 — skutečné Orphanic Delete

> Výchozí kontext pro nový chat. **Žádný další build, commit, push, merge ani změna zdrojového kódu bez výslovného souhlasu uživatele.** Tento checkpoint není souhlas s implementací. Před buildem znovu ověřit HEAD a vyjasnit otevřené body. Zde popsané plány nejsou hotový kód.

## 1. Repozitář a ověřený stav

| Položka | Stav |
|---|---|
| Repository | `Combinatix/entity-history-migrator` |
| Feature branch | `feature/orphanic-0.8.0` |
| HEAD 0.8.9 | `9e27470be0355a6517212cacce69c75433f0c69f` |
| Tree | `971dab470fa2cfbd90ba48fc8d3f0f4f1798287b` |
| Commit | `feat(orphanic): 0.8.9 select all across tree and cached record counts` |
| CI | run `47183523359`, completed / success |
| Main manifest | `0.7.13`, ověřeno 2026-12-03 |
| HA runtime | Uživatel potvrdil 0.8.8 a 0.8.9; rozsah viz níže |

- Repository: https://github.com/Combinatix/entity-history-migrator
- Feature branch: https://github.com/Combinatix/entity-history-migrator/tree/feature/orphanic-0.8.0
- Commit 0.8.9: https://github.com/Combinatix/entity-history-migrator/commit/9e27470be0355a6517212cacce69c75433f0c69f
- ZIP: https://github.com/Combinatix/entity-history-migrator/archive/9e27470be0355a6517212cacce69c75433f0c69f.zip
- CI: https://github.com/Combinatix/entity-history-migrator/actions/runs/47183523359
- TESTS: https://github.com/Combinatix/entity-history-migrator/blob/9e27470be0355a6517212cacce69c75433f0c69f/TESTS.md

Žádný release ani merge do main nebyl proveden. ZIP je zdrojový archiv commitu. Pro instalaci dle README zkopírovat `custom_components/entity_history_migrator` do `/config/custom_components/entity_history_migrator/` a restartovat HA. HACS metadata existují, nikoli doložené schválení HACS.

## 2. Základní filozofie a pravidla

EHM (Entity History Migrator) je Home Assistant custom integration pro externí historii. Zastřešuje dva rovnocenné funkční moduly:

- **Migrator** — sleduje lifecycle, prokazuje vlastnictví historie a migruje správná data mezi Entity IDs.
- **Orphanic** — spravuje fyzická Entity IDs s historickými daty, která již nejsou přítomna v HA. Vlastní scan, Ignore List a později mazání.

Moduly mají vlastní business logiku a data. Společný výkonný proces a infrastruktura nejsou porušením nezávislosti. Orphanic nesmí přímo číst či měnit Migrator Timeline, Journal nebo Ledger. Název modulu je Orphanic (starší návrhy používaly Orphanik).

Vývojová pravidla:

- Žádný build bez výslovného souhlasu. Neměnit main ani vydávat release bez schválení.
- Oddělit refactoring/synchronizaci v0.8.10 od destruktivní funkce v0.9.0. Neměnit existující migrační algoritmus, pokud to není nutné a schválené.
- Zachovat existující `unique_id`, Entity IDs, storage keys, persistované formáty a migraci nastavení. UI názvy jsou anglicky, komunikace česky.
- Verzovat `manifest.json`, `const.py`, `README.md`, `CHANGELOG.md`, `TESTS.md` a relevantní dokumentaci. `strings.json` a `translations/en.json` musí být byte-identical.
- Rozlišovat CI, izolované testy a skutečný HA/InfluxDB runtime test. Nevydávat dílčí uživatelský test za úplný test všech workflows.
- Nepublikovat credentials, produkční logy, .storage ani databázové exporty. Destruktivní testy v odděleném testovacím bucketu.

## 3. Současný Orphanic v0.8.9 — implementováno

### Scan a uložený stav

`OrphanicManager` v `orphanic.py` dostává již nakonfigurovaný `HistoryBackend`. `list_physical_history()` vrací inventář `domain.entity_id`, `record_count`, `first_seen`, `last_seen`. InfluxDB Flux backend používá tagy `domain` a `entity_id`. Scan je read-only.

Aktuální algoritmus (ještě BEZ ochrany Migratoru):

```text
DB physical Entity IDs
  − Entity Registry IDs (včetně disabled)
  − State Machine IDs (včetně neregistrovaných živých entit)
  = Orphanic findings
  − Ignore List
  = Active findings / Repairs issue
```

Registry a State Machine se čtou dynamicky po databázovém dotazu; žádné výjimky typu `sun.sun` natvrdo. Pouhá nepřítomnost během startupu nebo reloadu neprokazuje trvalé odstranění. Manager uchovává `_records`, `_ignored`, `_last_scan`, `_last_error`, `_scan_task`, `_store_lock`. Store `.storage/entity_history_migrator.orphanic` verze 1 obsahuje `storage_identity`, `ignored`, `records`, `last_scan`; identita backendu je hash URL/org/bucket. Při změně identity se starý stav nepoužije. Výsledky posledního úspěšného scanu se persistují, neúspěšný scan je nepřepisuje. Jediný agregovaný Repairs issue `orphanic_detection`, zmizí při nulovém počtu aktivních findings. Tlačítko **Orphanic Scan** i **Recheck again** dnes spouští background task přes `request_scan()`. Opakované scany se nepřekrývají. `async_ignore()` a `async_unignore()` mění Ignore List, nikoli DB; unignore žádá scan.

### Vývoj 0.8.5–0.8.9

| Verze | Změny |
|---|---|
| 0.8.5 | Rekurzivní prefixové menu, společný pure Python `entity_navigation.py`; uživatel potvrdil praktickou použitelnost. |
| 0.8.6 | Stejná navigace v Settings, default checked; Registry + State Machine místo samotného Registry. |
| 0.8.7 | Ignore/Remove okamžitě po Submit, bez review/Confirm. |
| 0.8.8 | Conditional ConstantSelector warning, finální native Close. Uživatel potvrdil, že funguje výborně. Commit `0b5f1cc0edab105ff345b6fd31477fff6c257b02`, CI `46320515180` PASS. |
| 0.8.9 | Select All na všech skupinových úrovních i přes všechny domény; všechny checkboxy checked; cached record counts. |

### Přesné UI a navigace

Repairs i Settings → Orphanic — Ignored entities používají stejnou navigaci: domény seřazené podle sestupného počtu entit, potom prefixové skupiny po úplných underscore tokenech. Skupina má alespoň dvě entity; společné mezilehlé prefixy bez volby se přeskočí. Smíšená úroveň má `Individual entities (n)`. Leaf má checkboxy, žádné redundantní Select All. Menu má `Select All (n)` před `← Back`; root Repairs před `Recheck again`, root Settings před `← Back`. Select All otevře flat list aktuálního scope, root přes všechny domény. Všechny položky jsou při novém vstupu zaškrtnuté, bez výjimky pro root. Back se vrací přesně o jednu viditelnou úroveň, v listu jako Action `← Back` + Submit, bez požadavku na výběr. Při validační chybě se explicitně prázdný výběr nesmí obnovit na all checked.

Checkbox label např. `sensor.old_temperature (125 430)`; value zůstává přesné nezměněné Entity ID. `entity_options()` používá `record_counts` posledního úspěšného scanu, chybějící údaj `(unknown)`. Neprovádět další DB dotazy během navigace. Počet = Flux rows / uložené `_field` hodnoty, nikoli počet distinct měření. Jeden state update s více fields může mít více records. Uživatel chce tuto informaci jako kontrolu rozsahu mazání. Počet je informativní, ne aktuální garance.

Repairs Action: Ignore selected, Delete selected, ← Back. Ignore → Submit přímo uloží přesné vybrané IDs. Settings Action: Remove from Ignore List, ← Back; Remove → Submit přímo odebere a žádá scan. Native terminal Close, bez Back v terminal dialogu. Uživateli nepřidávat další confirmation dialogy. Delete aktuálně pouze ukazuje informaci, že není implementován; **žádná historie se nemaže**.

Přesný Delete warning:

`⚠️ All historical data for the selected entities will be permanently deleted.`

HA 2026.11+ conditional `data_entry_flow.Optional(... visible={"field": "action", "value": "delete"})` + ConstantSelector. Fallback pro starší HA: dropdown `⚠ Delete selected (destructive)`. Delete Submit nyní `async_abort(reason="delete_unavailable")`, bez historie/Ignore List změn. Warning je backend-neutral. Uživatel nechce další potvrzení, ani Cancel Delete; zvláštní doporučení zálohy není nutné, stávající warning postačí.

`EntityPrefixNavigator` udržuje `_path` (prefix, mode groups/individual/all), `PrefixLevel` obsahuje prefix, groups, individuals, individual_only, all_only, count, label. `EntityPrefixNavigator(None)` je root all-domains flat. Oba flow adaptéry v `orphanic.py` (`OrphanicRepairFlow`) a `config_flow.py` (`EntityHistoryMigratorOptionsFlow`) mají `_leaf_snapshot`, `_menu_level`, `_root_snapshot`, `_group_options`, `_selected_ids`, `_selected_domain`. Kontrolují aktuální scope a snapshot při výběru a Submit. Nepřidávat nové IDs bez zobrazení/explicitního výběru.

### Stav testování

Uživatel po nasazení 0.8.9: „Zdá se, že všechno funguje jak má. Vyzkoušel jsem nové Select All > Ignore Selected a fungovalo to jak v issue, tak v nastavení.“ V nastavení odpovídající Action je Remove from Ignore List. Zaznamenat uživatelský test do `TESTS.md` EH-045 při dalším schváleném buildu; přesný rozsah testu není potvrzen nad rámec této zprávy. EH-044 (0.8.8) je v repozitáři PARTIAL — user confirmed. EH-045 zatím NOT TESTED v repozitáři, nikoli proto, že uživatel nic netestoval, ale protože po jeho zprávě nebyl další commit.

CI 0.8.9 PASS: `scripts/validate.py` + `scripts/test_entity_navigation.py` (pure module a AST-extracted skutečné HA flow classes s lightweight stubs). Ověřuje flatten, default selected, root a nested Back, label/value, stale snapshot a cross-domain výběr, warning/fallback, Registry + State Machine, prázdný Ignore List. Není to HA runtime ani InfluxDB write test. Migrator write runtime naposledy rozsáhle ověřen v0.7.7.

## 4. Současný Worker (ověřeno v kódu 0.8.9)

`engine/worker.py::async_worker()` je jediný stálý Migrator background task, spuštěný v `__init__.py` pomocí `entry.async_create_background_task`. Vstupy: hass, entry, timeline, journal, backend, trace. Zámek `hass.data.setdefault(f"{DOMAIN}.worker_lock", asyncio.Lock())` chrání celý životní cyklus Workeru i napříč reloady, NENÍ to zámek na jednu operaci. Orphanic dnes tento Worker nepoužívá.

Registry listener vytváří immutable Timeline lifecycle events, při rename volá `journal.async_register_rename_revision()`. Repairs rozhodnutí mění stav Journal revision nebo enqueue zvláštní `DeletionRequest` (delete/keep, approved segments, storage identity). Worker pravidelně čte Journal a atomicky claimuje eligible current revision. Vznik události neznamená okamžité provedení; settling delay a retry timing mají význam. Požadavky nejsou globální FIFO.

Pořadí priorit aktuální smyčky:

1. `journal.async_claim_custom_target_for_write(timeline)`
2. `journal.async_claim_delete_for_write(timeline)`
3. `journal.async_claim_merge_for_write(timeline)`
4. `journal.async_claim_ready_for_write(timeline)`
5. `journal.next_deletion_request(backend.storage_identity)`
6. `journal.async_claim_next(settling_delay, timeline)` (pending/retry analysis, nejstarší eligible current revision)

První čtyři pouze při `backend.write_enabled`. Po zpracování obvykle `async_sync_conflict_issues` a `INTER_JOB_DELAY = 10 s`, znovu od začátku. Pokud žádný eligible job: `WORKER_POLL_INTERVAL = 5 s`. `DEFAULT_MIGRATION_DELAY = 60 s`. Analýza může sama zapisovat metadata do Ledgeru přes `ensure_ledger` / `_async_run_write`, takže není čistě read-only. Existuje mechanismus čekání na in-flight executor mutation při cancellation; musí zůstat bezpečný i při reloadu.

Journal je persistovaný mutable processing state. Obsahuje také oddělené `DeletionRequest` se stavem queued/review/failed. Migrator má už vlastní priority, recovery a retries; Orphanic je nemá přebírat.

## 5. Aktuální plán v0.8.10 — sjednocení, BEZ skutečného Delete

**Poslední dohoda nahrazuje starší návrhy:** nepoužívat druhý samostatný Delete Worker, nepoužívat persistentní Orphanic Journal, neblokovat celý Orphanic kvůli jedinému unresolved Migrator issue. Uživatel přijal společný Worker a RAM frontu. Přesná implementace ještě neodsouhlasená; před buildem vyjasnit otevřené body v §7.

### 5.1 Jeden společný EHM Worker

```text
Migrator                           Orphanic
Persistent Migrator Journal        Orphanic Queue (RAM)
          \                       /
             EHM Worker
        sequential job execution
                    |
             HistoryBackend
```

- Ponechat funkční moduly oddělené a původní Migrator Journal beze změny formátu.
- Rozšířit existující `async_worker()` na EHM Worker, který obsluhuje oba zdroje požadavků. Původní návrh `async_migration_worker()` již není vhodný pro společný Worker; nedělat slepé přejmenování.
- Zachovat stávající priority Migratoru. Migrator ready jobs mají přednost; Orphanic se zpracuje, když žádný Migrator job není aktuálně eligible. Čekání na uživatele, settling delay nebo retry deadline neblokuje Orphanic globálně.
- Navržené priority 7 = Orphanic Delete (až 0.9.0), 8 = Orphanic Scan. Již zahájená logická operace se nepřerušuje. Hromadné Delete v budoucnu rozdělit na jednotlivá Entity IDs, aby se priority znovu vyhodnotily mezi entitami. Rescan až po skončení batch. Přesný mechanismus priorit/FIFO je otevřený (viz §7).
- Orphanic request_scan už nemá paralelně spouštět DB scan mimo Worker, ale vložit požadavek do fronty. Všechny zdroje scanu (button, Recheck again, unignore, budoucí final rescan) mají projít stejnou cestou. UI má správně rozlišit queued vs scanning, zachovat deduplikaci. Ignore/Remove jsou pouze lokální správa storage, mohou zůstat okamžité.
- Fronta v RAM, např. `collections.deque` (`append`, `popleft`); Python `asyncio.Queue` není nutná pro existující polling Worker. FIFO v rámci stejné priority. Žádné automatické obnovení Orphanic jobs po restartu; persistentně pouze Ignore List a poslední úspěšný inventář. Po restartu nový scan odhalí nesmazaná i částečně smazaná data; uživatel rozhodne znovu. Automatický startup scan nebyl dohodnut.
- Pozor: skutečná serializace jen pokud všechny relevantní DB operace jdou přes společný Worker. Prověřit setup/reconciliation, Registry event listener, Repairs, Ledger, executor cancellation a reload. `worker_lock` je lifetime lock, nezískávat jej znovu uvnitř Workeru. Neodstraňovat ochranu reloadu. Přídavný write lock může být zbytečný pouze po ověření všech write paths.

### 5.2 Operation Coordinator / Protected Entity IDs

Původní globální blokování Scan/Delete při jakémkoli pending/failed/conflict jobu bylo výslovně přehodnoceno. Nové pravidlo:

```text
DB physical IDs − Registry IDs − State Machine IDs
                − Migrator Protected Entity IDs
                = Orphanic eligible findings
                − Ignore List = Repairs issue
```

- Dynamická ochrana všech skutečně dotčených IDs v nedokončených Migrator požadavcích a unresolved Migrator Repairs issues, nejen `old_entity_id`/`new_entity_id`. Zahrnout fyzická source/target IDs, historické aliasy a relevantní custom archive/ledger fyzická umístění a deletion segments, pokud je požadavek může použít. Přesný výpočet nutno ověřit z kódu.
- Orphanic neimportuje Journal/Timeline/Ledger a nesmí je číst či měnit. Migrator poskytne read-only protected-set provider (případně společný tenký `operation_coordinator.py`). Tento mechanismus není vlastní Worker ani druhá persistentní databáze.
- Ochrana dynamická, **není to Ignore List**. Po skutečném vyřešení požadavku automaticky zanikne; ostatní unrelated entities se mohou scanovat a později mazat i při unresolved issue. Nepoužívat samotnou viditelnost HA Repair issue jako autoritativní stav (může být skryté/ignorované, deletion issue může existovat před vznikem DeletionRequest).
- Před publikováním výsledku scanu ochranu vyhodnotit čerstvě. Před budoucím Delete ji znovu vyhodnotit pro každou entitu, současně s Registry/State Machine a aktuálním stavem výběru.
- Unresolved issue a nedokončené požadavky nepouštět do nechráněné historie jen proto, že nejsou ready. Superseded/historické completed požadavky nemají bez dalšího blokovat navždy. Výjimky a terminální stavy posoudit opatrně; nejasný nebo neúplný provider nesmí pro destruktivní operaci znamenat „žádná ochrana“.
- Ujasnit způsob zobrazení ochrany při změně stavu mezi scany: zachovat inventář odděleně od dynamického filtru, nebo vyžadovat rescan. Není zatím rozhodnuto, zda chráněné IDs musí být znovu viditelné automaticky bez scanu. Rozhodně je při skutečném Delete nepoužít jen na základě cache.

### 5.3 Terminologie a diagnostické názvy

EHM je nadřazený celek, Migrator a Orphanic funkční moduly, Worker je technický executor obou. Nepřejmenovávat celý `engine/` jen kosmeticky. Dosavadní návrh názvů senzorů:

| Nyní | Návrh |
|---|---|
| Queued migrations | Migrator Queued migrations |
| Ready migrations | Migrator Ready migrations |
| Conflicts | Migrator Conflicts |
| Approved migrations | Migrator Approved migrations |
| Ignored migrations | Migrator Ignored migrations |
| No source data | Migrator No source data |
| Failed migrations | Migrator Failed migrations |
| Orphaned entities | Orphanic Orphaned entities |
| Orphanic ignored entities | beze změny |
| Orphanic Last scan | beze změny |
| Orphanic Scan status | beze změny |

Jde o zobrazované názvy. Stávající `unique_id` a Entity IDs nepřejmenovávat vynuceně. `Migrator status` nyní neexistuje; nový senzor nebyl schválen jako součást refactoringu. Společný Worker status případně řešit zvlášť. Settings → Migrator settings ponechat. Sjednotit texty dialogů a dokumentace, aby „Worker“ neznamenal výhradně Migrator, ale interní EHM proces. Neměnit semantiku existujících states bez rozhodnutí.

### 5.4 Společný TraceLog

Dohodnutý jeden soubor `/config/entity_history_migrator.log`, jedna sdílená instance loggeru s `asyncio.Lock`, přesun třídy z `engine/worker.py` do společného `trace_log.py` (návrh). Prefixy `[Migrator]`, `[Orphanic]`, případně `[EHM]` pro společné start/stop (poslední je návrh, ne rozhodnutí uživatele). Ponechat UTC ISO timestamps, rotaci, stávající volbu `Enable logging in /config/entity_history_migrator.log`. HA debug logging je nezávislé na volbě disk trace. Důležité chyby a výsledky Delete i ve standardním HA logu nezávisle na volbě TraceLog. Logovat scan start/end/failure, Ignore/Remove, enqueue a v budoucnu Delete. Ošetřit chybu zápisu logu, aby nepřerušila bezpečnostní kontrolu či závěrečný scan; nenechat log nepozorovaně měnit výsledek DB operace.

### 5.5 Testy v0.8.10

- Zaznamenat runtime potvrzení v0.8.9, nové testy pojmenování, zachování `unique_id`, storage a dosavadních workflows.
- Jeden Worker, oba zdroje jobs, původní Migrator priorities a claim/retry; FIFO Orphanic, deduplikace scanu, queued/scanning, requests z button/Repair/unignore, neobnovení RAM queue po restartu.
- Nepřekrývající se databázové operace včetně reload/cancellation, audit cest mimo Worker. Nový ready Migrator job mezi Orphanic jobs.
- Protected IDs při pending/retry/failed/conflict/approval/deletion issue, superseded a historických revizích, fyzických segmentech/alias, změnách během scanu; unrelated orphans nejsou globálně blokovány. Provider failure nevede k nechráněnému mazání.
- Prefixy logu a sdílení instance, log enabled/disabled, rotace, chyby. Regresní testy navigace/Ignore/Remove. Stále žádný Orphanic DB delete.

## 6. Plán v0.9.0 — skutečné Orphanic Delete (zatím pouze návrh)

### Backend

`HistoryBackend` již má `capabilities.supports_delete`, `write_enabled`, `storage_identity`, `count_all_history(entity_id)`, `history_time_bounds(entity_id)`, `delete_records(entity_id, start, stop)`, `count_records`, `count_measurements`, `list_physical_history()`. Navržená nová metoda `delete_all_history(entity_id)` s přesným backendovým rozsahem. Orphanic nesmí stavět Flux predikáty ani odvozovat časové hranice. `write_enabled` aktuální Flux backend vrací True, není to důkaz write oprávnění tokenu. Před implementací ověřit delete API, časové hranice (start/stop, nanosekundy, future-dated records), shodu rozsahu scanu/count/delete/verify, explicitní predicate a identitu serveru/org/bucketu.

### Proces od Submit do final rescan

1. Uživatel vybere přesná Entity IDs, vidí cached counts, zvolí Delete selected (stávající warning) a Submit. **Bez dalšího Confirm, bez Cancel Delete.** Delete all není samostatná akce — Select All poskytuje seznam checked IDs.
2. Neměnný snapshot explicitně vybraných IDs, validace aktuálního scope/snapshotu, backend supports_delete, write_enabled a storage_identity; odmítnout druhý aktivní/queued Delete batch. Zařadit RAM job; terminální dialog nativní Close s informací o zařazení, nikoli tvrzení, že data již smazána.
3. Společný EHM Worker podle priorit postupně zpracuje jednu entitu; před každou zjistí aktuální count. Bez historie NO_HISTORY. Ověřit současný backend, že ID je stále eligible a není ignorováno, Registry a State Machine, Protected IDs. Kontrola co nejblíže DELETE příkazu; nejde o absolutní záruku proti změnám HA nebo externímu zápisu během DB requestu. Nečíst pouze stale scan.
4. Přesný `delete_all_history(entity_id)` pro jednu entitu. Povinně validovat celý `domain.entity_id` a neprázdný exact predicate; žádné wildcardy, prefix delete, prázdný predicate, delete bucket ani univerzální příkaz pro Select All. Ověřit storage identity i při opakovaném claimu. Ve Flux backendu přesná shoda tagů `domain` AND `entity_id` s bezpečným escaping; současný `_delete_predicate` existuje, vyžaduje audit před novou destruktivní cestou.
5. `count_all_history()` po DELETE; úspěch pouze pokud zbylo 0 records. Pokud chyba nebo data zůstala, FAILED; nezamlčovat případný nejasný/částečný výsledek. Neslibovat přesný počet smazaných záznamů, pokud ho DB neumí spolehlivě doložit; pre/post count může být orientační při souběžných externích zápisech.
6. Zalogovat outcome, aktualizovat progress, znovu vyhodnotit priority pro další entitu. Lokální chyba → pokračovat, systémová chyba (spojení, oprávnění, backend identity apod.) → ukončit batch a označit zbytek NOT_PROCESSED. Žádný automatický retry. Při restartu/reloadu neobnovovat mazání z RAM; případný in-flight executor write bezpečně vyčkat, pokud lifecycle umožní, a nepustit nový Worker před jeho dokončením. Není garantováno při tvrdém pádu HA.
7. Po normálním konci i částečném selhání spustit full rescan přes společný Worker (dokud integrace běží). Po restartu je nutný nový scan před další operací; automatický startup scan zatím nerozhodnut. Úspěšný rescan aktualizuje cached findings/Repairs, nula aktivních findings zavře issue, chyba zachová poslední úspěšný scan. Neodstraňovat findings jen na základě DELETE response. Pokud scan selže, zřetelně oznámit, že výsledky jsou zastaralé.

### Outcomes a diagnostika

`DELETED` (verified zero), `NO_HISTORY` (již prázdné), `SKIPPED` (entita existuje/chráněná/jinak nezpůsobilá), `FAILED` (delete či verification failure), `NOT_PROCESSED` (batch ukončen). Souhrn s počty všech outcomes, důvod, entity ID, pre/post counts, čas, job ID, rescan status. Jednotlivé chyby a souhrn logovat do TraceLog/HA logu. Není to durable deletion journal ani automatické retry.

Navržené senzory `Orphanic Delete status` a `Orphanic Delete progress` (počet zpracovaných/celkových entit, %; summary attributes). Přesné states, metadata a persistence souhrnu ještě rozhodnout. Nezavádět Cancel Delete ani další confirmation dialog.

### Testování skutečného mazání

Integrační test v izolovaném bucketu: přesná jedna entita včetně více fields/measurements/tags, podobné prefixy a jiné domain, target bucket identity, Select All přes více domén, nepovolený/malformed/empty ID, stale selection, nově vzniklá či disabled entita, State Machine only, ochrana Migratoru, permission/network failure, partial delete a verification failure, reload/interruption, úspěšný i neúspěšný rescan. Ověřit, že nedotčené entity, jiné bucket a interní Ledger metadata se nezměnily. Neprovádět první destruktivní test na produkční databázi.

## 7. Otevřené otázky před implementací

1. **Protected IDs — nejtěžší část:** definovat autoritativní aktivní revision/deletion issue stavy; zahrnout i unresolved deletion Repairs před rozhodnutím a skutečné fyzické aliasy/segmenty, nejen dvojici rename IDs. Prověřit starší audit storage identity, startup event races. Rozhodnout chování, když user zvolí Ignore/Keep (terminální rozhodnutí nemusí znamenat souhlas s pozdějším orphan delete; otestovat, neautomatizovat bez dohody). Chránit rozpracované požadavky i při skrytém issue.
2. **Společný Worker:** zachovat původní priority bez rozbití Migratoru. Zvolit detailní interface mezi Workerem a oběma moduly, FIFO Orphanic versus Delete priority, cadence mezi Orphanic jobs, deduplikaci/final rescan. Poslední diskuse přijala deque v RAM, nikoli detailní scheduling kód. Prověřit starvaci Orphanicu a nepřekrývání DB zápisů z ostatních cest.
3. **Změna count mezi scanem a Delete:** dosud nerozhodnuto, zda při růstu počtu záznamů přeskočit, či smazat celé stále eligible ID. Nezaměňovat cached count za souhlas s nově vzniklou historií.
4. **Restart/reload a freshness:** nepokračovat automaticky v nedokončeném Delete (dohodnuto); přesné chování při shutdown a nutnost fresh scan před dalším Delete ještě dopracovat. Final rescan nelze zaručit při pádu HA.
5. **Status UI:** stav queued/scanning, future Delete states a progress, případný společný Worker status. Rozsah nových senzorů a automatické zveřejnění změny protected findings bez scanu není rozhodnut.
6. **Nezávislost modulů:** nezavádět globální blokování Orphanicu při pending Migratoru; starší návrh byl nahrazen protected-set modelem. Společná exekuce není společná business logika.

## 8. Orientace ve zdrojích a build workflow

```text
custom_components/entity_history_migrator/
  __init__.py                   setup, lifecycle listener, reconciliation
  const.py, manifest.json      version, constants
  config_flow.py               config + options / Ignored entities
  repairs.py                   Migrator Repairs + Orphanic routing
  orphanic.py                  manager, scan, Ignore List, Repairs flow
  entity_navigation.py         pure navigation + entity_options
  button.py, sensor.py         Orphanic Scan, diagnostic sensors
  diagnostics.py, helpers.py
  engine/
    worker.py                  current Worker + TraceLog
    journal.py, timeline.py, ownership.py, ledger.py
  backends/
    base.py, influxdb_flux.py, __init__.py
  strings.json, translations/en.json
  # Proposed for 0.8.10: trace_log.py, thin provider/coordinator if needed
scripts/validate.py
scripts/test_entity_navigation.py
.github/workflows/validate.yml
README.md, CHANGELOG.md, TESTS.md, CONTRIBUTING.md
docs/ORPHANIC_RECHECK.md       current Orphanic design
docs/ORPHANIK_RECHECK.md       old proposal, not current spec
```

After explicit approval: fetch branch HEAD/tree and exact source files; create atomic Git tree/commit with parent HEAD; update feature ref with expected SHA, no force; check GitHub Actions for exact commit. No main modifications. Validate using `python scripts/validate.py` (CI Python 3.12). Keep user informed of actual CI result, link ZIP and commit. If CI not yet complete do not claim PASS. Existing AST tests use stub Manager/Flow/selectors, will require adaptation for new coordinator/queue; add focused pure tests rather than deleting coverage. Update docs to reflect newest architecture, replacing outdated standalone-worker and global-blocking plans.

GitHub tools (connected at checkpoint creation): `mcp__GitHub__fetch`, `fetch_file`, `create_tree`, `create_commit`, `update_ref` via functions.exec. For head `https://api.github.com/repos/Combinatix/entity-history-migrator/branches/feature/orphanic-0.8.0`. For CI `/actions/runs?head_sha=<commit>`.

## 9. Historický kontext a omezení

Následující příloha přenáší relevantní starší historii z checkpointu 0.8.4. Architektura Migratoru a historické testy mají hodnotu i nyní, ale nejsou novým auditem verze 0.8.9. Veškeré novější Orphanic rozhodnutí jsou v §3–7 výše a mají přednost před staršími návrhy. Kompletní transkripty historických chatů nebyly znovu dostupné; byly použity předchozí souhrn a aktuální konverzace spolu s přímo ověřenými zdroji repozitáře. Uživatel zatím nepožádal o build 0.8.10.

## Příloha A — Architektura Migratoru (historický checkpoint 0.8.4)

### A.1 Engine a databázové Backends

Databázově nezávislá logika je v `engine/`. Databázový přístup je přes `backends/base.py` (`HistoryBackend`); aktuální implementace je `backends/influxdb_flux.py`. Integrace používá již existující HA InfluxDB v2 konfiguraci, nevyžaduje znovu zadávat token. Očekává právě jedno aktivní InfluxDB v2 připojení; při nulovém nebo víceznačném připojení config flow abortuje.

Rozhraní backendu zahrnuje `storage_identity`, `target_name`, `write_enabled`, ověření připojení, počty records a measurements, jednotky, časové hranice historie, `copy_records`, `delete_records`, `list_ledger_entries`, `append_ledger_entry` a nově `list_physical_history`.

Závislost: `influxdb-client==1.50.0`. V test registeru je zaznamenáno InfluxDB OSS 2.9.1. Aktuální připojení a produkční credentials do checkpointu nepatří.

### A.2 Timeline — neměnné lifecycle události

`engine/timeline.py` — append-only evidence skutečností podle stabilního `registry_entry_id`, nikoli pouze názvu entity. HA Entity Registry je autoritativní zdroj aktuálního stavu. Timeline uchovává minulost, kterou již z aktuálního Registry nelze rekonstruovat.

Události: `rename`, `delete`, `restore`; obsahují vlastní `id`, `registry_entry_id`, `event_timestamp`, `entity_id`, případně `previous_entity_id` a `ownership_start`. Starší rename záznamy se normalizují, legacy klíče jsou zachovány pro inspekci.

Původní alias store byl opuštěn, protože `known_alias=True` neprokazuje vlastnictví všech dat uložených pod aliasem. Stejné fyzické ID může být v různých obdobích použito různými entitami.

### A.3 Ownership intervals

`engine/ownership.py` odvozuje půlotevřené intervaly `[start, stop)`; aktivní interval má `stop=None`. Rename uzavírá starý interval a otevírá nový. Delete uzavře interval, Restore stejného stabilního Registry ID otevře nový. Mezera mezi Delete a Restore není vlastněná historií. Nespojitá timeline vyvolává `OwnershipTimelineError`.

Baseline v aktuálním kódu: první rename bez `ownership_start` začíná na EPOCH `1970-01-01T00:00:00.000000Z` s `baseline=True`. Je-li znám explicitní začátek, použije se. První delete má `baseline=False`; bere explicitní začátek nebo EPOCH. Toto je popis implementace, nikoli tvrzení, že EPOCH sama dokazuje skutečné vlastnictví starých záznamů. Při databázových operacích jsou relevantní uzavřené intervaly.

### A.4 Journal — mutable processing state

`engine/journal.py` eviduje zpracování konkrétních immutable Timeline revisions. Obsahuje stav, pokusy, chyby, rozhodnutí a recovery mechanismus. Novější revision může starší supersedovat. Deletion Requests jsou zvláštní perzistentní rozhodnutí vázaná na deletion event a storage identity.

Typické stavy: pending, analyzing, retry, ready, migrating, completed, conflict, no_source, failed, superseded, approved_merge, approved_delete, approved_custom_target, ignored.

### A.5 Ledger — skutečné fyzické umístění historie

`engine/ledger.py` pracuje s append-only databázovými ledger záznamy. Logical ownership interval nemusí být uložen pod původním Entity ID po předchozí migraci. Ledger sleduje poslední fyzické umístění segmentu. Deterministické identifikátory záznamů umožňují idempotentní retry. Archive se eviduje odděleně; neznámá archivovaná historie se automaticky nestává prokázanou historií entity.

Deletion flow ukládá intent před zpracováním segmentů a completion až po dokončení; přetrvávající požadavek lze bezpečně znovu posoudit. Změna schváleného plánu vyvolává potřebu nového review.

### A.6 Worker, write workflows a Repairs

`engine/worker.py` provádí analýzu a následné write workflows. Známý bezpečnostní princip: COPY → ověřit kopii → DELETE příslušného zdrojového intervalu → ověřit smazání. Neodstraňovat původní data dříve, než je prokázána kopie. Default settling delay po rename 60 s, rozsah 0–3600 s.

- **Ready:** prokázaná historie bez nevyřešeného konfliktu.
- **Merge:** zachovat existující unknown target history a sloučit ji s migrovanou historií, pouze při kompatibilních jednotkách/fyzikálních veličinách.
- **Delete:** odstranit konfliktní target history a následně migrovat proven source history; destruktivní, vyžaduje potvrzení.
- **Rename historical data / custom target:** archivovat unknown target history pod nepoužitým ID stejné domény, ověřit archiv, potom pokračovat v migraci. Archive ID nesmí kolidovat s existující entitou, reserved aliasem či již existující historií.
- **Ignore:** obě historie zůstávají nezměněné; neznámá historie se nestává prokázaným vlastnictvím. Pozdější rename může přesunout pouze prokázané segmenty.
- **Deleted entity history:** volitelný samostatný Repair — Delete historical data nebo Keep historical data, pouze pro prokázané intervaly. Unknown a archivované záznamy mimo rozsah zůstávají nedotčené.

Terminologie UI: Old Entity ID, New Entity ID, Old Entity History, New Entity History, Archive Entity ID, Archive Entity History, Deleted Entity ID. Measurements a backend records nejsou totéž; uvádět např. `181 measurements (1,234 records) · A`. `No unit` jen pokud jednotka opravdu není nastavena, jinak `Not identified` pro neurčenou veličinu/metadata.

Repairs timestamps od 0.7.13: lokální HA timezone, `YYYY-MM-DD HH:MM:SS TZ`, bez zlomků sekund. Interní časové údaje zůstávají UTC. Trace logging: `/config/entity_history_migrator.log`, konfigurovatelný; limit v `const.py` 2 MiB.

## Příloha B — Vývoj Migratoru a historické testy

Podrobný primární registr: [`TESTS.md`](https://github.com/Combinatix/entity-history-migrator/blob/8cee076c3cdf62298419315b032d834bc8fe63ba/TESTS.md). Následuje výběr důležitých mezníků, nikoli nový audit všech zdrojáků.

| Verze | Výsledek / změna |
|---|---|
| 0.3.4–0.3.6 | Experimenty s alias store; `known_alias=True` nedostačuje. Návrh přechodu na append-only rename timeline v 0.4.0. |
| 0.6.x | Rozdělení Engine/Backends; checkpoint historicky zaznamenal recovery Ready/Merge po COPY před DELETE. |
| 0.6.4 | Podle staršího chatu opraveno počítání measurements; dvojitý rename přes alias bez vlastní fyzické historie prošel. |
| 0.7.0 | Úklid UI/debug a dokumentace; Timeline/Journal/Ledger logika zachována. |
| 0.7.2 | EH-001/002 PASS: normální rename 4 410 records / 735 measurements; rename-back dvě okna, dohromady 4 962 records / 827 measurements. |
| 0.7.3 | EH-003/004/005 PASS: rename/delete/restore, zachování gap, vybrané startup reconciliation scénáře. Pět intervalů, 1 662 migrovaných records v jednom Ready okně. |
| 0.7.4 | Experiment s potvrzením odložen, podle registru nebyl nasazen. |
| 0.7.5–0.7.6 | Deletion decisions zaznamenány; regrese workeru: `TypeError: delete_deletion_history() takes 3 positional arguments but 6 were given`; alespoň 11 retry. |
| 0.7.7 | Oprava regrese, pending rename pokračoval na pokusu 12. Hlavní runtime-ověřená baseline engine. |
| 0.7.8–0.7.9 | Změny Repairs a časových hranic; 0.7.9 neprošla správným renderováním doslovných `\n`. |
| 0.7.10–0.7.12 | Úklid textů, terminology, zkrácení potvrzení, Back z custom archive, odstranění redundantních bloků. Některé obrazovky uživatelsky potvrzené, ne všechny runtime flows otestované. |
| 0.7.13 | Jednotné HA local time formátování; stabilní nasazená baseline podle předchozí konverzace, nikoli kompletně runtime otestovaná verze všech operací. |

### Významné testy 0.7.7

- EH-009/010: `sensor.test_voltage`, 33 885 proven source records a 460 828 unknown target records, kompatibilní V. Merge dosáhl 494 713 target records; zdrojový interval ověřen prázdný.
- EH-011: více ownership windows, zachováno 1 965 unknown target records; konečný target 500 738 records.
- EH-012: odstraněno 2 350 unknown target records, migrace proven source, konečný target 500 828 records.
- EH-013: archiv 41 380 unknown records ověřen, následná migrace; target 500 898 records.
- EH-014: rename na archive alias rozpoznal unknown conflict; rename zpět migroval 501 008 proven records v šesti Ready oknech.
- EH-015: Ignore a následný rename — uživatel potvrdil, že unknown historie zůstala nedotčena.
- EH-021: Current (A) proti Voltage (V) — Merge nebyl nabídnut, rename-back zachoval conflicting history. Uživatelsky potvrzeno.
- EH-022 **FAIL:** A → B → A během vypnuté integrace není zpětně rozpoznáno z finálního ID.
- EH-023 **FAIL:** deletion při vypnuté integraci v konkrétním testu nebyla reconciled. Registry entry bez předchozí Timeline může být přeskočena; přesný stav testované Timeline nebyl potvrzen.

### Otevřené auditní nálezy Migratoru

Audit 0.7.7 z 8. 11. 2026 upozornil na tři oblasti:

1. Storage identity: rename Journal nebyl pevně svázán s konkrétním InfluxDB serverem/org/bucketem, zatímco Deletion Requests tuto ochranu měly. Stav opravy rename workflow nebyl ani v novém checkpointu znovu kompletně auditován; nepředpokládat automaticky, že je hotová.
2. Startup reconciliation: z aktuálního Registry nelze rekonstruovat všechny mezilehlé události během vypnuté integrace; náhradní časová hranice je omezení a nesmí se vydávat za přesný lifecycle fakt.
3. Orphan detector potřeboval nezávislý inventář fyzických Entity IDs, časových hranic a počtů. Tento třetí bod je nyní implementován v preview Orphanicu; podrobné runtime ověření zbývá.

EH-024 až EH-035 v test registeru zahrnují neověřené UI/confirmation scénáře, local timezone, odstranění ESPHome senzoru a Orphanic Ignore/persistence/failure retention. Nezaměňovat Registry deletion a stav `unavailable`.


## Závěr

**Výchozí stav: 0.8.9, CI PASS, uživatel potvrdil Select All/Ignore v Repairs a správu v Settings. Plán 0.8.10: společný EHM Worker, Orphanic Queue v RAM, dynamická ochrana konkrétních Migrator IDs, sjednocení terminologie a TraceLog. Skutečné Delete až v0.9.0. Žádný nový build ani změna repozitáře při tvorbě tohoto souboru.**
