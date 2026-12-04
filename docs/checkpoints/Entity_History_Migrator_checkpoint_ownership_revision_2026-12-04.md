# Entity History Migrator — checkpoint: revize vlastnictví historie před 0.9.x

**Datum:** 2026-12-04  
**Výchozí verze:** 0.8.18 (feature branch, testovací build)  
**Repository:** Combinatix/entity-history-migrator  
**Branch:** feature/orphanic-0.8.0  
**Issue:** [#2 — Migrator: detect historical data belonging to another registry identity on Entity ID reuse](https://github.com/Combinatix/entity-history-migrator/issues/2)

Tento checkpoint je aktuální výchozí bod pro pokračování vývoje. Nahrazuje roadmapu a plánovací části [předchozího checkpointu](Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md); jeho popis implementované verze, historické testy a ostatní schválené zásady zůstávají platné, pokud nejsou níže výslovně změněny. Původní návrh Orphanic Deletion se přesouvá do 0.10.x a bude znovu posouzen po revizi Ledgeru. Uložení checkpointu není autorizací ke změně kódu ani k buildu.

## 1. Výchozí stav a důkazy

| Položka | Hodnota |
|---|---|
| Zdrojový build 0.8.18 | e90ef856864a67016b0f51d89583c319cff709e9 |
| Poslední dokumentační HEAD před tímto checkpointem | 8809036e4dc8cda8b92b024619ff202c98f88c2c |
| Tree před tímto checkpointem | e7ccc3c067560dcff25d298e68620c0a06dbb5a4 |
| Poslední doložená verze main | 0.7.13 |
| CI zdrojového buildu | [47330081970](https://github.com/Combinatix/entity-history-migrator/actions/runs/47330081970), validate a native-ha-compatibility PASS |
| Runtime | 0.8.17: uživatel potvrdil Restoration a navigaci; 0.8.18: funkční General settings; nově hlášen problém Issue #2 |

- [Test Register](../../TESTS.md), [CHANGELOG](../../CHANGELOG.md), [zdrojový build](https://github.com/Combinatix/entity-history-migrator/commit/e90ef856864a67016b0f51d89583c319cff709e9).
- Při vytváření tohoto dokumentu byl ověřen HEAD feature branch a manifest 0.8.18. Údaje o minulých testech a main jsou převzaty z předchozího checkpointu, nikoli nově opakovaný runtime test.
- Bez změn Pythonu, manifestu, překladů, storage, databáze či release. Žádný merge do main.

## 2. Issue #2: proč potřebujeme revizi

Uživatel smazal counter.aaaa3, v Deletion Repair zvolil Keep history, vytvořil novou entitu counter.aaa a přejmenoval ji na counter.aaaa3. Očekává odlišné registry_entry_id. Conflict Repair nevznikla. Grafana může zobrazovat dřívější a novou historii jako jedinou sérii bez upozornění.

Ověřený stav kódu v 0.8.18:
- worker.py::_run_analysis kontroluje neznámou historii cílového ID uvnitř uzavřených intervalů analyzované registry identity; neprohledává všechny ostatní relevantní cílové intervaly. Při nulovém zdroji může vzniknout no_source, pokud v kontrolovaných oknech není konflikt.
- Timeline obsahuje rename/delete/restore, nikoli obecný create lifecycle event. Obsluha create v __init__.py aktualizuje registry identity cache, zaznamenává případné restore a řeší starou Deletion Repair, ale nezakládá běžnou analýzu nové entity.
- Journal je svázán s latest_rename_revision, včetně claim, approval, current entries a reconciliation. Nestačí přidat jediný nový dotaz do Workeru.
- Ledger je append-only evidence v InfluxDB. list_ledger_entries(registry_entry_id) čte jednu identitu. latest_segment_states vybírá stav přesného intervalu start/stop; archive je audit mimo tracked history, deleted_removed chrání proti oživení intervalu. ensure_ledger doplňuje baseline/observed a rekonstruuje dříve dokončené operace. Deletion používá aktuální fyzické umístění tracked intervalů dané identity.
- Ledger metadata dnes mohou zapisovat Worker, setup/registry deletion a příprava deletion plánu z Repairs. Nejde o jediného zapisovatele.
- Worker Merge zná conflict-only window s nulovým zdrojem, ale dnešní write plan a replay předpokládají původní model. Nelze bez auditu přidat syntetická okna a považovat operaci za bezpečnou.
- InfluxDB copy zachovává timestamp a mění domain/entity_id; delete vybírá fyzické ID a časový rozsah. Záznamy nemají nativní registry_entry_id tag od EHM. Počet field records není počet HA state measurements.
- Orphanic srovnává fyzická IDs s Registry (i disabled) a State Machine a ignoruje vlastnictví. Aktivní ID není orphan, i když obsahuje cizí historii. Toto není chyba Orphanicu.

**Limit důkazu:** reprodukční scénář je hlášen uživatelem; přesná registry IDs, timestampy, skutečné počty, Journal/Timeline/TraceLog a DB obsah pro tento případ dosud nebyly ověřeny. Příčina konkrétního testu je hypotéza podporovaná kódem; výše popsaná mezera algoritmu je ověřena zdrojovým kódem. Nepřipisovat historickým dohodám neověřenou formulaci, že Keep nebo Ignore opravňuje budoucí jinou entitu k převzetí historie.

## 3. Schválený směr 0.9.x

### 3.1 Jedno nadřazené pravidlo

Při Create, Rename i Restore posoudit relevantní existující historii, zejména všechna data pod cílovým fyzickým Entity ID před začátkem jeho aktuálního vlastnického intervalu. Rozsah detekce není omezen na časová okna zdrojové migrace.

| Stav historie | Výsledek |
|---|---|
| Prokazatelně stejný registry_entry_id | Automatická migrace/sloučení vlastní historie, pouze je-li bezpečné |
| Prokazatelně jiný registry_entry_id | Conflict Repair |
| Neznámé nebo nejednoznačné vlastnictví | Conflict Repair; nesmí se automaticky přijmout jako vlastní |
| Žádná cílová historie | Běžná automatická migrace vlastní historie, případně no_source |

Neznámá či cizí historie nesmí být bez upozornění automaticky sloučena s vlastní historií. Platí i pro časově nepřekrývající se data: Grafana používá fyzické ID, nikoli stabilní Registry ID. Konflikt není podmíněn počtem zdrojových záznamů. Skutečný časový překryv je další bezpečnostní problém, protože zápis stejného bodu může přepsat hodnoty. Ani shoda identity není oprávnění k přepsání existujících dat.

### 3.2 Základní pravidla vlastnictví

1. Stabilní registry_entry_id je identita entity; Entity ID je časově platný alias. Nepřenášet vlastnictví pouhou shodou aliasu.
2. Timeline zaznamenává neměnná lifecycle fakta; Rename uzavírá starý a otevírá nový interval, Delete uzavírá interval, Restore stejné identity otevírá nový. Mezera mezi Delete a Restore není vlastněná jen proto, že ID bylo obnoveno.
3. Používat přesné polootevřené intervaly [start, stop), UTC; u otevřeného intervalu vymezit bezpečný konec při operaci. Rozlišovat logical alias/interval, fyzické umístění dat a aktuálního vlastníka. Historie může být přenesena pod jiný alias bez změny timestampů.
4. Ledger je autoritativní evidence prokazatelného vlastnictví a fyzické lokace. Jeden historický záznam nesmí mít dva vlastníky. Konfliktní tvrzení v Ledgeru nejsou důkaz vlastnictví; vyžadují konzervativní vyhodnocení.
5. Keep history zachová historii původní entity; neznamená souhlas s převodem na budoucí identitu. Dříve provedené nebo schválené operace respektovat v jejich konkrétním rozsahu, nikoli z nich odvozovat globální výjimku.
6. Restore stejné identity nesmí automaticky oživit dříve odstraněné nebo převedené vlastnictví. Zachovat pravidlo 0.8.17: unapproved Deletion Repair se uzavírá při přesném Delete–Restore páru; již přijaté queued/review/failed a přerušené Ledger decisions zůstávají respektovány; nikdy nemažou post-delete/post-restore data.
7. Automatické operace se omezují na prokázanou vlastní historii. Destruktivní akce pouze v uživatelem schváleném a znovu ověřeném rozsahu. Pokud vlastnictví nelze bezpečně oddělit, neprovádět destruktivní operaci.
8. Nezapisovat na základě zastaralého plánu; ověřovat identity, aktuální revision, storage identity, scope, capability, counts a riziko kolize před zápisem, copy verify před source delete, následná verifikace a trvalý recovery stav. Samotné počty nedokazují úplnou shodu obsahu ani absenci kolize.
9. Migrator nemůže zaručit, že HA InfluxDB integrace mezitím nezapíše nové stavy pod znovu použité ID. Cílem je odhalit konflikt, nezvětšit ho automatickou migrací a bezpečně jej řešit, nikoli garantovat atomickou kontrolu všech externích zápisů.

### 3.3 Ledger: schválená architektura

Ledger zůstane výhradně v příslušné historické databázi, bez druhé persistentní kopie v HA. Volitelná cache v RAM smí být pouze odvozená, invalidovatelná, scoped ke storage identity. Timeline a Journal zůstávají v HA .storage. Ledger je pasivní evidence, ne agent, vlastní vlákno či scheduler.

EHM eviduje vlastnictví při lifecycle události a změně fyzického umístění/vlastníka, nikoli jako nový atribut každého měření. Nativní HA InfluxDB integrace zapisuje měření; nebudeme vyžadovat její patch, helper pro každý senzor nebo registry_entry_id tag na každém bodu. Velikost metadata má růst zejména s počtem událostí/segmentů/operací, nikoli počtem vzorků.

Konceptuální pohled (nejde o hotové schema):
- storage identity (kontext databáze), registry_entry_id, logical_entity_id, physical_entity_id, start, stop (otevřený nebo uzavřený interval dle designu), stav vlastnictví a operace, event/operation ID a audit čas.
- Dotazy podle registry identity i podle fyzického Entity ID napříč identitami. Reálné historické záznamy v rozsahu, který není důvěryhodně přiřazen, jsou unknown. Nedokládat vlastnictví pouhým vytvořením metadata řádku.
- Oddělit audit minulých faktů, aktuální pohled na vlastníka a umístění, explicitní převody a odstranění. Zajistit jednoznačnou idempotentní rekonciliaci a nemožnost oživit staré ownership claims. Přesná reprezentace dělení intervalů, převodu/archivu, tombstones a open intervals dosud není schválena.
- Ledger musí být dostupný a spolehlivě ověřený před history mutation. Neznámý/legacy/missing Ledger není důvod k automatickému přijetí historie. Starší metadata a Timeline zachovat jako důkazy, jejich skutečný rozsah auditovat; žádný automatický výmaz či plošné přepsání historie.

### 3.4 Worker: jediný zapisovatel do Ledgeru

| Komponenta | Odpovědnost |
|---|---|
| Timeline | Lifecycle fakta (HA .storage) |
| Journal | Durable požadavky, rozhodnutí, stav a recovery (HA .storage) |
| Worker | Analýzy, history mutations a všechny Ledger writes |
| Ledger | Autoritativní evidence vlastnictví a fyzického umístění v databázi |
| Repairs | Read-only podklady, explicitní rozhodnutí → Journal |
| Backends | DB-neutral contract; všechny konkrétní Flux queries uvnitř backendu |

Setup/reconciliation a registry handlers mají předávat potřebu změny Workeru místo přímého metadata write; Repairs smí číst Ledger, nesmí jej při sestavování plánu měnit. Zachovat sekvenční executor a lifetime lock napříč reloady, čekání na in-flight write při cancellation, explicitní approval a recovery. Přesný způsob durable evidence Create/Restore a metadata work, ordering a dependency gate, retry a nové journal schema nejprve navrhnout. Nezaměnit jediného zapisovatele EHM za ochranu před všemi externími zapisovateli do DB.

### 3.5 Conflict Repair — společný workflow

Preferovaný směr: rozšířit existující HistoryConflictRepairFlow, nikoli zavádět paralelní sadu dialogů nebo nový modul. Text **Historical data exists** je návrh vhodného titulku/zprávy, nikoli definitivně schválený překlad či issue ID. Zobrazit vlastní/foreign/unknown historii, scope a časové rozsahy, counts (measurements vs records), jednotky a vysvětlení, jestli je současně potřebná zdrojová migrace. Create může mít pouze target history.

| Akce | Semantika / otevřené podmínky |
|---|---|
| Merge | Explicitní přijetí konfliktní historie, pokud je bezpečné; teprve rozhodnout, kdy nabídnout. Prověřit kompatibilitu veličin/jednotek, skutečný časový překryv a kolize bodů, převod vlastnictví a recovery. Předběžný konzervativní návrh: nepovolit časový překryv. |
| Delete | Odstranit pouze výslovně schválenou foreign/unknown část, pak případně migrovat vlastní historii. Chrání vlastní/live data a původní Ledger claims aktualizuje korektně. |
| Rename historical data | Archivovat konfliktní rozsah na volné ID, copy verify před odstraněním. Auditovat původ, nový fyzický alias a následnou obnovu původního vlastníka; přesná vlastnická semantika archivu ještě otevřená. |
| Ignore | Nemění data ani vlastnictví. Předběžný návrh: vztahovat rozhodnutí jen na konkrétní posouzený konflikt; při nové změně identity/ID znovu analyzovat. Trvání schválení, recheck, gate a případný zákaz Ignore dosud neodsouhlasen. |
| Keep history | Samostatná Deletion Repair, zachová původní historii, nikoliv souhlas s Merge. |

Uživatel explicitně schválil jednoduché rozhodovací pravidlo shodné/jiné/neznámé identity, DB-only Ledger a jediného zapisovatele Worker. Detailní pravidla nabídky Merge, Ignore a převodu/archivu nejsou definitivně dohodnuta. Žádný automatický destructive repair.

## 4. Dopad na kód a návrh etap 0.9.x

| Místo | Předpokládaná změna, dosud neimplementováno |
|---|---|
| __init__.py + migrator/timeline.py | Create a Restore jako relevantní lifecycle/revision události; startup reconciliation a missed events; durable evidence, dedup a cache identity; žádné přímé Ledger writes. |
| migrator/ownership.py | Určit relevantní vlastní, cizí a neznámé intervaly napříč identitami a fyzickými IDs, respektovat mezery, přenesená data, nejednoznačné legacy důkazy. |
| migrator/journal.py | Revize job lifecycle nad rámec latest_rename_revision; identity, event/revision, approved snapshot, supersession, retries, recoverable writes, storage compatibility. |
| migrator/ledger.py | Globální lookup/reconciliation, vlastnictví bez double claims, transfer/delete/archive, neměnné audit řádky, legacy replay bez oživení zaniklých claims. Read-only plánování pro UI. |
| backends/base.py, influxdb_flux.py | Backend-neutral lookup fyzických intervalů a claims, exact predicates, counts a collision checking; přezkoumat půlotevřené boundaries a timestamp precision. |
| worker.py | Jediný Ledger writer; změna analýzy a Ready/Merge/Delete/Archive i deletion/restore workflows, target-only windows, idempotentní recovery, validace plánu a případné multi-identity metadata operace. |
| migrator/repairs.py, root repairs.py, strings/translations, config_flow | Reuse dialogů a dispatch; audit hromadných/individuálních resolutions, stale UI a textů, native HA UI. |
| migrator/status.py, diagnostics.py, sensor.py | Zkontrolovat current revision counts a gate pro nové jobs a konflikty; zachovat IDs. |
| orphanic/ | Detekční algoritmus beze změny. Zachovat globální gate, RAM cache a nezávislost; žádná actual deletion v 0.9.x. Prověřit, že rozšířený Migrator gate pokrývá nový processing/repair stav. |

Navržené pořadí (konkrétní čísla buildů a změny schválit samostatně):
1. Dokončit pravidla a rozhodnout otevřené otázky. Reprodukovat #2 s anonymizovaným TraceLog, Timeline, Journal a DB counts, ověřit stávající ownership model a známé hraniční případy.
2. Navrhnout a otestovat autoritativní Ledger model, query/interval contract a kompatibilitu se současnými uloženými daty. Stanovit bezpečný legacy upgrade a recovery; před implementací odsouhlasit formát.
3. Zajistit Worker-only metadata writes a lifecycle/job bookkeeping; startup a reload ordering, gate. Žádný history write v neověřeném přechodném stavu.
4. Zavést detekci všech relevantních konfliktů při Create, Rename, Restore, včetně target-only historie a stejné identity. Bez neodsouhlasené destruktivní operace.
5. Upravit existující Repair flows a všechny write/resolution workflows. Vyřešit cross-identity Ledger změny, ochranu live data a restart po každé fázi operace.
6. Regrese a reálné testy v disposable bucketu, až potom považovat #2 za vyřešené. Před dalším milníkem ověřit, že žádná funkční změna nemůže porušit základní ownership pravidlo.

## 5. Otevřené otázky před implementací

- Jak prokázat vlastnictví starších dat bez Create metadata nebo při chybějících lifecycle událostech; legacy EPOCH fallback nesmí bez důkazu přivlastnit celou starší historii. Jak rekonstruovat platný stav, pokud existují navzájem neslučitelné Ledger claims. Zda a jak provést jednorázovou read-only kontrolu stávajících aktivních IDs, aniž bychom automaticky změnili uživatelská data či zahltili DB/Repairs.
- Jak normalizovat hranice časových intervalů a detekovat kolizi (překryv intervalů versus skutečné překrývající se body/fields); jak povolit Merge u kompatibilních jednotek, zejména když jednotky vyžadují konverzi. Nedělat tichou konverzi nebo přepis.
- Jak převést ownership z původní identity na novou bez dvojího vlastnictví při selhání mezi data/metadata writes; jak se archiv, přijatá historie a deletion projeví při pozdější Restoration původní entity. Rozlišení immutable audit a aktuálního vlastnictví.
- Jak trvale evidovat otevřené intervaly, Create/Restore/rename job revision, snapshot a storage identity; kompatibilita existujících .storage keys/versions, Ledger measurement a deterministic IDs. Přesný schema návrh není schválen.
- Semantika Ignore, dřívější Merge/Keep/Ignore, nová analýza po změně a blokování Orphanicu; scope approval při nové registry změně. Nepovažovat staré rozhodnutí za neomezené povolení.
- Jak řešit partial write, ambiguous ownership, DB outage, stale plan, failed migration recovery, ztracené eventy během offline, rychlé Create → Rename → Delete, race s externím writerem. Zajistit, že metadata není dodatečně rekonstruováno jako vlastnictví bez důkazu.
- Jak udržet náklady DB dotazů rozumné na velkých bucketech; preferovat cílené lookupy a případnou RAM cache, nikoliv per-record metadata ani další persistentní Ledger.

## 6. Minimální testovací matice 0.9.x

Všechny zde uvedené nové testy jsou plánované, nikoli již provedené.

| Test | Očekávání |
|---|---|
| Keep → nová identita → rename na dřívější ID, i s nulovým zdrojem | Conflict Repair, žádná automatická migrace cizí historie |
| Create přímo na dříve použité ID, unknown/foreign | Conflict Repair |
| Vlastní rename-back A → B → A a více intervalů | Automatická bezpečná migrace vlastní historie, bez falešného foreign konfliktu |
| Same-ID Restore, mezera bez vlastnictví, cizí data v mezeře | Vlastní historie uznána, mezera/cizí data posouzena samostatně; 0.8.17 Deletion Repair pravidla zachována |
| Cizí/unknown historie před, uvnitř a mezi vlastními intervaly | Detekce i bez časového překryvu, žádná automatická adopce |
| Konflikt s nulovou zdrojovou migrací | Správné dialogy, Merge/Delete/Archive podle schválené policy, nikdy delete source = target omylem |
| Merge s nekompatibilní jednotkou nebo kolizí | Žádný nebezpečný zápis; nabídka Merge dle schválené policy |
| Převod, archivace či odstranění historie původního vlastníka → jeho Restore / Delete | Žádné dvojí nebo oživené claims, žádný zásah do nesouvisející historie |
| Ignore/Keep a nová revision/identita | Žádné přenášení globální výjimky, respektování konkrétního rozhodnutí |
| Legacy .storage/Ledger, staré completed journal rows, chybějící claims, konfliktní claims | Bez automatického přivlastnění neznámých dat; bez ztráty audit historie |
| DB nedostupná, změna bucketu, disabled writes, chybná scope | Fail closed, nedestruktivní výsledek |
| Rychlé lifecycle změny, reload, stale Repairs, schválení, crash po jednotlivých krocích copy/delete/metadata | Revalidate, recovery bez double ownership, ochrana aktuálních dat |
| Existující Migrator Delete/Keep/Restore, konflikty, diagnostics a Orphanic gate/navigation/cache | Bez neodsouhlasené regrese |

Zachovat současné static a native HA tests, přidat izolované interval/ownership/plan tests a reálné DB testy s kontrolou timestampů, hodnot, fields, measurements, tags, counts a Ledger evidence. Ověřit scope napříč více doménami a podobnými ID. Nejprve disposable bucket, nikdy bez zálohy na produkci. Statický PASS není důkaz bezpečnosti reálné destruktivní operace.

## 7. Nová schválená roadmapa

| Verze | Obsah |
|---|---|
| 0.8.18 | Výchozí zdrojový stav; žádný další build schválen |
| 0.9.x | Revize vlastnictví, autoritativní DB Ledger, Worker-only Ledger writes, detekce a řešení Issue #2, regrese |
| 0.10.x | Předběžně Orphanic Deletion, shared Worker pro history mutations, bezpečnost a runtime testy |
| 1.0.0 | První stabilní veřejný release až po dokončení a ověření obou modulů včetně Orphanic Deletion |
| 1.x | Údržba a postupná vylepšení |
| 2.0.0 | Reference Inspector, samostatný třetí modul/HA Device; nevyžadován pro 1.0.0 |

### 0.10.x — odložený návrh Orphanic Deletion

Dřívější plán sekce 6 předchozího checkpointu je odložen do 0.10.x, nikoli zrušen. Je plánovací základ, ne autorizace implementace. Nejdříve znovu auditovat po změně ownership/Ledgeru, zejména jak zaznamenat důsledky explicitního orphan deletion do autoritativního Ledgeru, aniž Orphanic sám získá přímý přístup k interním strukturám Migratoru. Worker má provádět history mutations obou modulů; Orphanic scan zůstává samostatný read-only task, nikoli Worker job. Priorita Migratoru, globální gate, žádný per-ID protected set bez nové dohody.

Ponechat stávající nativní UI, explicitní checked IDs, warning před Submit bez dalšího confirmation dialogu dle předchozí dohody, revalidation Registry/State Machine/Ignore List/storage/capabilities/counts/gate před každým exact-ID delete, verify zero, per-ID outcomes a final rescan bezpečnou nezávislou cestou. Žádné wildcard/prefix deletion nebo auto-replay destruktivní fronty. RAM fronta, pause/abort, durable audit, approval scope při změně dat a Keep/Ignore versus Orphanic Delete zůstávají otevřené před 0.10.x. Při změně pravidel zohlednit Ledger a release criteria; žádný funkční Orphanic Delete v 0.9.x.

### 1.0.0 / 2.0.0

Public stable až po ověření 0.9.x a 0.10.x; release hardening, upgrade/safety dokumentace, test register, packaging a schválení uživatele. Main merge, tag/release a případná HACS publikace jen po samostatném explicitním schválení. Reference Inspector: původní návrh sekce 7 předchozího checkpointu zůstává platný; detekce broken entity references v HA konfiguraci, read-only discovery, explicitně schválené opravy, žádný automatický plošný přepis.

## 8. Před zahájením dalšího buildu

Ověřit aktuální branch HEAD, načíst tento checkpoint a přesné relevantní zdroje, dohodnout detailní ownership pravidla a design první etapy. Explicitní souhlas s checkpointem a roadmapou není souhlas s implementací, novým buildem, verzí, commitem kódu, merge ani release. Zachovat English UI, native HA selectors, stávající entity/device unique IDs, backend abstraction, minimální rozumnou strukturu souborů a společný TraceLog. Neměnit stávající funkce mimo schválený rozsah. Nezveřejňovat soukromé logy, .storage exporty ani tokeny.

**Nejbližší krok:** uzavřít návrh pravidel Merge/Ignore, autoritativního Ledgeru a cross-identity recovery; ověřit reprodukci Issue #2; teprve poté schválit první implementační build 0.9.x.
