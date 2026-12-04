# Entity History Migrator — architektura a pravidla vlastnictví historie

**Datum:** 2026-12-04  
**Implementovaný stav:** 0.8.23  
**Plánovaná revize:** 0.9.x  
**Repository:** [Combinatix/entity-history-migrator](https://github.com/Combinatix/entity-history-migrator)  
**Výchozí větev:** `feature/orphanic-0.8.0`  
**Dokumentační checkpoint:** [`5dc056f`](https://github.com/Combinatix/entity-history-migrator/commit/5dc056feed1e19c7d6590458ee9b0e6ddb7703a5)

Tento dokument popisuje odpovědnosti jednotlivých komponent EHM, implementovaná pravidla verze 0.8.23 a dohodnutý směr revize vlastnictví historie pro 0.9.x. Vychází z checkpointů uložených v repozitáři a zachovává přehled z navazující diskuse. Plánované chování není dosud implementováno. Otevřené otázky nejsou schválenou specifikací implementace.

## 1. Architektura EHM

Entity History Migrator (EHM) je nadřazená Home Assistant custom integration, která obsahuje dva funkční moduly — **Migrator** a **Orphanic** — a společnou technickou infrastrukturu.

```mermaid
flowchart TD
    EHM[Entity History Migrator]
    EHM --> M[Migrator: správa vlastnictví historie]
    EHM --> O[Orphanic: detekce opuštěné historie]
    M --- T[Timeline]
    M --- J[Journal]
    M --- L[Ledger logic]
    M --- OW[Ownership]
    M --- R[Migrator Repairs]
    O --- S[Scanner]
    O --- C[Scan cache]
    O --- I[Ignore List]
    O --- OR[Orphanic Repairs]
    M --> W[Worker: vykonávání historických operací]
    W --> B[History Backend]
    S --> B
    B --> DB[(InfluxDB)]
    DB --- H[Historie entit]
    DB --- LM[Ledger metadata]
```

Schéma znázorňuje logické uspořádání. Orphanic Scanner přistupuje k backendu samostatně, mimo Worker. Ve verzi 0.8.23 Orphanic nepoužívá Worker a nemůže mazat historii. Společný Worker pro historické operace obou modulů je plánován s Orphanic Deletion v 0.10.x.

### 1.1 Registry Listener

**Umístění:** `__init__.py`

Naslouchá událostem Home Assistant Entity Registry:

- Create — vytvoření entity.
- Rename — přejmenování entity.
- Delete — odstranění entity.
- Restore — obnovení entity se stejnou registry identitou.

Udržuje pomocnou evidenci registry identit v RAM. Při odstranění entity tak ví, jaké Registry Entry ID měla, přestože již v registru není.

Předává relevantní lifecycle události do Timeline a zakládá příslušné požadavky na zpracování. Ve verzi 0.8.23 běžný Create aktualizuje cache; nezakládá samostatnou událost Create v Timeline ani požadavek na analýzu historie nové entity. Při rozpoznaném návratu stejné identity zaznamenává Restore a řeší původní Deletion Repair.

### 1.2 Timeline

**Umístění:** `migrator/timeline.py`  
**Úložiště:** `.storage/entity_history_migrator.timeline`

**Odpovídá na otázku: Co se s entitou stalo a kdy?**

Je to chronologická evidence skutečných lifecycle událostí. Nezaznamenává průběh migrací ani fyzické přesouvání dat. V 0.8.23 obsahuje Rename, Delete a Restore.

Příklad:

| Čas | Registry ID | Událost | Entity ID |
|---|---|---|---|
| 10:00 | A | Rename | `sensor.aaa` → `sensor.bbb` |
| 11:00 | A | Delete | `sensor.bbb` |
| 12:00 | A | Restore | `sensor.bbb` |
| 13:00 | A | Rename | `sensor.bbb` → `sensor.ccc` |

Z Timeline lze odvodit, kdy entita používala konkrétní Entity ID. Timeline je neměnná evidence minulosti. Dokončení migrace její historické události nemění.

### 1.3 Journal

**Umístění:** `migrator/journal.py`  
**Úložiště:** `.storage/entity_history_migrator.journal`

**Odpovídá na otázku: Co máme udělat a v jakém stavu je zpracování?**

Eviduje požadavky, výsledky analýzy, rozhodnutí uživatele, schválené operace a jejich průběh.

| Stav | Význam |
|---|---|
| `pending` | Čeká na analýzu |
| `analyzing` | Probíhá analýza |
| `ready` | Připraveno k automatické migraci |
| `conflict` | Čeká na rozhodnutí uživatele |
| `approved_merge` | Schválený Merge |
| `approved_delete` | Schválený Delete |
| `approved_custom_target` | Schválená archivace |
| `migrating` | Probíhá databázová operace |
| `completed` | Operace dokončena |
| `no_source` | Není co migrovat (v rozsahu aktuální analýzy) |
| `ignored` | Konflikt ignorován |
| `superseded` | Nahrazeno novější revizí |
| `retry` | Čeká na opakování analýzy |
| `failed` | Zpracování selhalo |

Journal poskytuje trvalý stav potřebný k obnově rozpracovaných operací po restartu HA; neznamená to automatické opakování každé operace ve stavu `failed`. Samostatně eviduje také schválené požadavky na řešení historie smazaných entit (`queued`, `review`, `failed`).

### 1.4 Ledger

**Umístění:** `migrator/ledger.py`  
**Úložiště:** InfluxDB, measurement `_entity_history_migrator_meta`

**Odpovídá na otázku: Komu historie patří a kde se fyzicky nachází?**

Ledger eviduje jednotlivé historické segmenty, jejich vlastníka, časový rozsah, fyzické umístění a operace, které nad nimi proběhly.

Příklad aktuálního pohledu na segmenty:

| Registry ID | Logické ID | Fyzické ID | Od | Do |
|---|---|---|---|---|
| A | `sensor.aaa` | `sensor.ccc` | 08:00 | 10:00 |
| A | `sensor.bbb` | `sensor.ccc` | 10:00 | 11:00 |
| A | `sensor.bbb` | `sensor.ccc` | 12:00 | 13:00 |

V tomto příkladu již Migrator přesunul všechny uvedené segmenty pod `sensor.ccc`.

Ledger je append-only evidence. Nová operace přidává další metadata záznam, který popisuje změnu stavu příslušného segmentu. Staré záznamy zůstávají pro audit.

Ledger není samostatně běžící proces.

### 1.5 Ownership

**Umístění:** `migrator/ownership.py`

**Odpovídá na otázku: Jaké časové intervaly patřily konkrétní entitě?**

Z lifecycle událostí odvozuje časová okna vlastnictví jednotlivých aliasů. Nejde o samostatné úložiště ani background task, ale o výpočetní logiku používanou Migratorem.

V 0.9.x zde budeme řešit rozšířený model vyhodnocování vlastnictví.

### 1.6 Worker

**Umístění:** `worker.py`

**Odpovídá za skutečné vykonávání práce.**

Worker pravidelně kontroluje Journal, vyhledává požadavky ke zpracování, analyzuje historii, provádí migrace a ověřuje výsledky.

Současné pořadí priorit:

1. Schválená archivace.
2. Schválené odstranění konfliktní historie.
3. Schválený Merge.
4. Automatická migrace ve stavu Ready.
5. Schválené řešení historie smazané entity.
6. Analýza nových požadavků.

Worker používá interval kontroly fronty 5 sekund. Mezi jednotlivými jobs má prodlevu 10 sekund. Výchozí settling delay po přejmenování je 60 sekund.

Worker není jediným zapisovatelem do Ledgeru. Od 0.8.19 používá s Registry Listenerem, startup reconciliation a Repairs společný `history_lock` pro celé databázové operace. Zámek se nedrží během čekání na další úlohu. Stávající `worker_lock` nadále chrání životní cyklus Workeru.

### 1.7 Repairs

**Umístění:** `migrator/repairs.py`, `orphanic/repairs.py`

Zajišťují komunikaci s uživatelem prostřednictvím nativního HA rozhraní Repairs.

Zobrazují informace o historii, počtech záznamů, jednotkách a možnostech řešení. Schválená rozhodnutí Migratoru předávají do Journalu.

Samotné historické operace provádí Worker. Některé současné Migrator Repair flows však mohou při přípravě podkladů aktualizovat Ledger metadata.

### 1.8 History Backend

**Umístění:** `backends/`

Odděluje Migrator a Orphanic od konkrétní databázové technologie.

Poskytuje funkce pro čtení historie, počítání záznamů, kopírování, mazání a přístup k Ledgeru.

Veškeré Flux dotazy jsou soustředěny v `influxdb_flux.py`. Díky tomu můžeme později podporovat jiné databáze bez kompletního přepisování Migratoru.

### 1.9 Orphanic

**Umístění:** `orphanic/`

Nezávislý detektor historických dat, jejichž Entity ID již v HA neexistuje.

Má vlastní Scanner, Ignore List, RAM cache a Repairs.

Scanner je samostatný background task. Nepoužívá Worker a nezkoumá vlastnictví historie.

### 1.10 TraceLog

Od 0.8.23 oddělené SETUP START/DONE a UNLOAD START/DONE (FAILED při false návratu unload platformy), s monotonic duration v sekundách; oddělovací čára je na začátku setup. WORKER START/STOP zůstávají nezávislé. Měří callbacky integrace, ne celý restart HA ani případné ukončení background tasků mimo unload callback. Nastavení loggeru beze změny.

**Umístění:** `trace.py`  
**Společný diagnostický log:** `/config/entity_history_migrator.log`

Zaznamenává události, analýzy, operace a výsledky jednotlivých modulů. Používá prefixy `[EHM]`, `[Migrator]` a `[Orphanic]`.

Od 0.8.19 loguje LOCK WAIT/ACQUIRED/RELEASED/CANCELLED a LEDGER APPEND/SKIP/ERROR s identifikátorem operace. Od 0.8.21 se běžné získání a úspěšné uvolnění produkčního zámku neloguje; WAIT, CANCELLED a nestandardní uvolnění zůstávají. Diagnostické testy mají explicitní podrobné logování, zátěžový test pouze souhrn. Zápisy a rotace souboru jsou synchronizované napříč vlákny. Není zdrojem vlastnictví ani podkladem pro automatickou migraci.

---

### 1.11 Diagnostické testy

**Umístění:** `diagnostics_tests.py`, `services.yaml`

Od 0.8.20 je při zapnutém Trace logging dostupná administrátorská Action `entity_history_migrator.run_test`. Od 0.8.21 přijímá `all` nebo šest předem definovaných synchronizačních testů: `lock_contention`, `lock_cancellation`, `lock_holder_cancellation`, `lock_exception`, `lock_stress`, `executor_cancellation`. Parametry contention zůstávají omezené (1–10 sekund, 2–5 úloh včetně držitele). Syntetické úlohy používají skutečný sdílený history_lock a executor, měří čekání a vzájemné vyloučení, vracejí PASS/FAIL/SKIP/ERROR, doby trvání a souhrn. Testy probíhají postupně; obsazený zámek vede k přeskočení testu. Od 0.8.22 po FAIL/ERROR zbývající testy dostanou SKIP. Zátěžový test provádí 200 operací, bez jednotlivých řádků v logu. Neprovádějí databázové zápisy ani změny Timeline, Journalu či Ledgeru. Souběžné diagnostické běhy jsou odmítnuty, při unload se běh zruší a úlohy se dokončí. Test spouštět při nečinném Migratoru; nezastupuje test skutečných souběžných databázových operací.

## 2. Současná pravidla — 0.8.23

### 2.1 Identita entity

Základní pravidlo je, že Entity ID není skutečnou identitou entity. Je pouze jejím názvem neboli aliasem.

Skutečnou identitou je stabilní `registry_entry_id`.

Přejmenováním se tedy mění Entity ID, ale registry identita zůstává stejná.

### 2.2 Časové vlastnictví

Entita vlastní určitý alias během konkrétního časového intervalu.

```text
Registry Entry ID A

08:00         10:00         11:00         12:00         13:00
  |-------------|-------------|-------------|-------------|------> čas
  | sensor.aaa  | sensor.bbb  |   mezera    | sensor.bbb  | sensor.ccc
  |             |             |             |             |
             Rename        Delete        Restore        Rename
```

| Interval | Alias identity A |
|---|---|
| [08:00, 10:00) | `sensor.aaa` |
| [10:00, 11:00) | `sensor.bbb` |
| [11:00, 12:00) | Žádné vlastnictví identity A |
| [12:00, 13:00) | `sensor.bbb` |
| Od 13:00 | `sensor.ccc` |

Intervaly jsou polootevřené `[start, stop)`, takže hraniční timestamp nepatří současně do dvou sousedních intervalů.

Mezera mezi Delete a Restore není automaticky považována za vlastnictví obnovené entity.

### 2.3 Automatická migrace

Při přejmenování Worker odvodí historické intervaly entity a pomocí Ledgeru zjistí, kde se příslušná data nacházejí.

V jednotlivých intervalech zkontroluje zdrojovou a cílovou historii.

| Výsledek analýzy | Rozhodnutí |
|---|---|
| Existuje zdrojová historie, cílové okno je prázdné | Ready |
| Existuje neznámá cílová historie v kontrolovaném okně | Conflict |
| Historie již byla prokazatelně přesunuta | Nepřesouvá se znovu |
| Není zdrojová historie ani detekovaný konflikt | No source |

Při automatické migraci se historie nejprve zkopíruje, následně ověří a teprve potom se odstraní zdrojové záznamy. Ledger zaznamená nové fyzické umístění.

### 2.4 Konflikty

Současné akce:

| Akce | Chování |
|---|---|
| Merge | Sloučit zdrojovou a konfliktní historii |
| Delete | Odstranit konfliktní cílovou historii a migrovat zdrojovou |
| Rename historical data | Archivovat konfliktní historii a migrovat zdrojovou |
| Ignore | Ponechat obě historie beze změny a uzavřít aktuální konflikt |

Merge se nabízí podle vyhodnocené kompatibility jednotek a fyzikálních veličin.

**Zásadní nedostatek:** konflikty hledáme pouze v analyzovaných časových oknech. Cizí historie mimo ně může zůstat nepovšimnuta.

To je předmětem [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2).

### 2.5 Entity Deletion

Při odstranění entity se ukončí aktuální interval vlastnictví.

Pokud je zapnutá příslušná volba, vznikne Deletion Repair a uživatel rozhodne mezi:

- **Keep historical data** — zachovat historii.
- **Delete historical data** — odstranit historii v prokazatelně vlastněných intervalech.

Neznámá historie se v rámci běžné Entity Deletion nemá mazat. Jde o pravidlo současného modelu vlastnictví, jehož úplnost bude v 0.9.x revidována.

### 2.6 Entity Restoration

Pokud se vrátí entita se stejným Registry Entry ID:

| Stav původní Deletion Repair | Chování |
|---|---|
| Čeká na rozhodnutí | Automaticky uzavřít Repair |
| Schváleno | Respektovat rozhodnutí |
| Probíhá | Nechat dokončit |
| Dokončeno | Bez změny |
| Failed / Review | Ponechat k vyřešení |

Schválené mazání se smí vztahovat pouze na příslušnou historii před původním odstraněním entity, nikoliv na nová data po Restore.

### 2.7 Orphanic

Výpočet orphaned entities:

```text
  Všechna fyzická Entity IDs v databázi
− Entity Registry (včetně disabled)
− State Machine
− Ignore List
──────────────────────────────────────
= Orphaned entities (aktivní nálezy)
```

Scan probíhá ručně (Scan, Recheck again nebo vyvolání scanu po odebrání z Ignore Listu). Výsledek je uložen pouze v RAM, Ignore List je persistentní.

Orphanic je globálně blokován při nevyřešených konfliktech, nedokončených migracích, relevantních chybách a otevřených Migrator Repairs.

Orphanic zatím nemůže fyzicky mazat historická data.

---

### Optimalizace a bezpečnost před revizí vlastnictví (0.8.22)

Journal při startup reconciliation používá lokální RAM index podle Registry ID. Persistentní formát se nemění. Pro startup Delete kontrolu se pozitivní důkaz dokončení načte jednou pro každou Registry identitu; jen existující `deleted` a dokončené Keep/Delete bez požadavku v Journalu umožní přeskočení rekonstrukce. Chybějící či nedokončené důkazy a chyby čtení zachovávají recovery. Cache není persistentní ani autoritativní pro další operace. Archive před zápisem znovu ověřuje Registry a State Machine; externí zápisy nejsou atomicky blokovány.

Doctor a další rozšiřování diagnostiky odloženo; prioritou je revize vlastnictví a Orphanic Deletion. Neměníme Settings ani model loggeru.

## 3. Dohodnutá pravidla pro 0.9.x

Tato část představuje nový směr vývoje, nikoliv již implementované chování.

### 3.1 Nové základní pravidlo konfliktů

| Existující historie | Rozhodnutí |
|---|---|
| Žádná | Automatická migrace, pokud je potřebná |
| Prokazatelně stejné Registry Entry ID | Bezpečné automatické sloučení |
| Jiné Registry Entry ID | Conflict Repair |
| Neznámé vlastnictví | Conflict Repair |

**Na časovém překryvu již nezávisí samotný vznik konfliktu.**

```text
Existující historie      Aktuální identita      Rozhodnutí
──────────────────────────────────────────────────────────────
[ Registry A ]          [ Registry A ]         Automaticky*
[ Registry B ]          [ Registry A ]         Conflict Repair
[ Unknown    ]          [ Registry A ]         Conflict Repair

* Pouze pokud nehrozí přepsání nebo ztráta dat.
```

V každém řádku jde o historii pod stejným cílovým Entity ID. I časově oddělené segmenty cizího či neznámého vlastníka představují konflikt.

Kontrola se bude provádět při Create, Rename i Restore, a to i tehdy, když není žádná zdrojová historie k migraci.

### 3.2 Ledger jako autorita vlastnictví

Ledger ponecháme ve stávajícím samostatném measurement v InfluxDB.

Nebudeme přidávat metadata ke každému měření ani vytvářet druhou persistentní kopii Ledgeru.

Rozšíříme zejména schopnost vyhledávat vlastníky historie podle fyzického Entity ID napříč všemi registry identitami.

Nová pravidla:

- Jeden historický záznam nesmí mít dva vlastníky.
- Neprokázané vlastnictví znamená Unknown.
- Keep history neznamená souhlas s převodem vlastnictví.
- Restore nesmí obnovit již zaniklé vlastnictví.
- Nedostupný nebo nekonzistentní Ledger nesmí vést k nebezpečné databázové operaci.

### 3.3 Serializace databázových operací

Namísto výhradního zapisovatele zachováváme zavedenou architekturu s více volajícími a společným `history_lock` (0.8.19). Worker, Registry Listener, startup reconciliation a Migrator Repairs získávají zámek před přípravou nebo změnou Ledgeru a související historie. Celá logická operace včetně verifikace a zápisu metadat probíhá pod zámkem. Zámek přetrvává reload; executor zápis musí doběhnout před jeho uvolněním. Timeline a Journal mají vlastní zámky; lifecycle události a registrace rename revizí nejsou blokovány databázovou operací. Zámek nechrání před externím zapisovatelem ani nenahrazuje obnovu po pádu. Orphanic scan zůstává samostatný a read-only.

V 0.9.x zachováme tuto serializaci při rozšíření pravidel vlastnictví. Nezavádíme novou frontu požadavků na metadata.

### 3.4 Řešení konfliktů

Zachováme existující History Conflict Repair a jeho dialogy. Nebudeme vytvářet paralelní mechanismus.

Ještě musíme definitivně rozhodnout o následujících pravidlech:

| Otázka | Navrhovaný směr |
|---|---|
| Merge při časovém překryvu | Nepovolit |
| Merge cizí historie | Explicitní převod vlastnictví |
| Merge neznámé historie | Explicitní přijetí vlastnictví |
| Ignore | Platnost pouze pro konkrétní posouzený konflikt |
| Archivace | Zachovat audit původu historie |
| Starý Ledger | Bezpečný upgrade bez ztráty evidence |

Tady je potřeba být důslední především při převodu vlastnictví. Pokud historie přejde z entity A na entitu B, entita A si ji nesmí později znovu nárokovat.

Musíme také počítat s tím, že EHM nemůže zabránit samotné HA InfluxDB integraci v zápisu nových hodnot pod již použitým Entity ID. Může ale detekovat konflikt a zabránit nebezpečné automatické migraci.

---

## 4. Shrnutí architektury

| Komponenta | Hlavní odpovědnost | Úložiště / forma |
|---|---|---|
| Registry Listener | Detekce lifecycle událostí | RAM (identity cache) |
| Timeline | Co se stalo | HA `.storage` |
| Journal | Co se má udělat | HA `.storage` |
| Ledger | Komu data patří a kde jsou | InfluxDB |
| Ownership | Vyhodnocení vlastnických intervalů | Výpočetní logika |
| Worker | Vykonávání práce | Background task |
| Repairs | Rozhodování uživatele | HA UI |
| Backend | Přístup k databázi | Databázové rozhraní |
| Orphanic | Detekce opuštěné historie | RAM + persistentní Ignore List |
| TraceLog | Diagnostika | Log soubor |

Není potřeba zásadně předělávat architekturu EHM. Potřebujeme především sjednotit pravidla vlastnictví, rozšířit vyhodnocování Ledgeru a zachovat serializaci jeho databázových operací.

Přesná implementace nového modelu a pravidla Merge a Ignore ještě nejsou definitivně uzavřena.

### Související dokumentace

- [Aktuální předávací checkpoint 0.8.23](checkpoints/Entity_History_Migrator_checkpoint_v0.8.23_handover_2026-12-04.md) — ověřený vývojový základ, výsledky a otevřené testy.
- [History Ownership Revision](https://github.com/Combinatix/entity-history-migrator/blob/5dc056feed1e19c7d6590458ee9b0e6ddb7703a5/docs/checkpoints/Entity_History_Migrator_checkpoint_ownership_revision_2026-12-04.md) — podrobný návrh 0.9.x, otevřené otázky a testovací matice.
- [Předchozí checkpoint verze 0.8.18](https://github.com/Combinatix/entity-history-migrator/blob/8809036e4dc8cda8b92b024619ff202c98f88c2c/docs/checkpoints/Entity_History_Migrator_checkpoint_before_v0.9.0_2026-12-04.md) — implementovaný základ, historické testy; původní roadmapa byla nahrazena.
- [Issue #2](https://github.com/Combinatix/entity-history-migrator/issues/2) — konflikty vlastnictví při opětovném použití Entity ID.

**Správa dokumentu:** Tento dokument je živá architektonická dokumentace. Při schválených změnách aktualizovat příslušné kapitoly a odstranit zastaralé informace, nikoli přidávat dodatky na konec. Pravidla správy projektu: [CONTRIBUTING.md](../CONTRIBUTING.md). Platný plán verzí: [ROADMAP.md](../ROADMAP.md). Uložení tohoto dokumentu není schválením nového buildu ani změny zdrojového kódu.
