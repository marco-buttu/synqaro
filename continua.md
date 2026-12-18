# Synqaro — consegna alla prossima chat

**Parti dal remoto.** Il repository è [marco-buttu/synqaro](https://github.com/marco-buttu/synqaro). Per il lavoro sul registry apri il branch [fix-issue-62](https://github.com/marco-buttu/synqaro/tree/fix-issue-62), la [issue #62 con la checklist](https://github.com/marco-buttu/synqaro/issues/62) e il [confronto con main](https://github.com/marco-buttu/synqaro/compare/main...fix-issue-62). Leggi questo file sul branch di lavoro. Dopo il merge, cerca la versione su `main`. Il documento serve anche a una chat senza accesso al PC di Marco e senza la conversazione precedente.

## 1. Prima risposta a Marco

1. Controlla sul remoto lo SHA completo di `main` e del branch, il corpo **e i commenti** della #62, le caselle attuali e l'eventuale PR. Apri i file elencati sotto alla revisione del branch. Un elenco di titoli o i risultati di una ricerca non bastano a stabilire il comportamento approvato.
2. Riporta in italiano lo stato verificato, separando ciò che si vede su GitHub, ciò che Marco ha verificato sul PC e ciò che è ancora da verificare. Indica **un solo prossimo passo**, il suo criterio di riuscita e l'eventuale decisione che spetta a Marco. Se GitHub o un repository privato non sono accessibili, chiedi l'output dei comandi in §4 o i file mancanti. Non chiedere credenziali o token.
3. Lavora nell'ambito autorizzato da Marco. Nella modalità richiesta qui, la chat legge il remoto, prepara e verifica le patch nella propria copia di lavoro quando possibile, e guida Marco nell'applicazione sulla **sua** macchina. Marco esegue i comandi locali e le operazioni Git/GitHub che gli indichi. Non dare per acquisito l'accesso diretto usato da una precedente sessione. Non pubblicare a suo nome senza richiesta.
4. Scrivi istruzioni e spiegazioni a Marco in italiano. Usa l'inglese per codice, test, documentazione tecnica di progetto, messaggi di commit, issue e PR. Indica i rischi concreti e le alternative quando serve una decisione. Prima di una modifica architetturale non concordata, di un allargamento di ambito o del merge finale, chiedi conferma.

Se puoi usare Git in un ambiente isolato della chat, crea **lì** la tua copia per preparare le patch. Se il branch è ancora attivo, usa `git clone --branch fix-issue-62 https://github.com/marco-buttu/synqaro.git`, quindi `git rev-parse HEAD` dalla nuova directory. In alternativa, con il connettore GitHub o dal browser leggi i file del branch e usa un permalink al commit per ogni riferimento rilevante. La copia locale di Marco esiste già.

## 2. Cosa leggere e perché

I link relativi aprono i file della stessa revisione di questo documento. Se ricevi solo il file in allegato, cercane i percorsi nel branch verificato al §1.

| Ordine | Lettura | Cosa ricavarne |
| --- | --- | --- |
| 1 | [AGENTS.md](AGENTS.md), [README](README.md), [visione](docs/project_vision.md), [contesto del progetto](docs/ai_project_context.md) | Regole del repository, obiettivi, decisioni consolidate e questioni aperte. Synqaro è un framework generico per sistemi di controllo. Dummy è il sistema dimostrativo. |
| 2 | [Architettura Device](docs/device.md), in particolare §6, e [interfaccia pubblica](docs/device_public_interface.md) | Un Device è un processo software riavviabile con API tipizzate. Nome logico, categoria, modello hardware, sessione del processo ed endpoint hanno significati distinti. Il client chiama direttamente il Device. |
| 3 | [Separazione framework/sistema](docs/control_system_separation.md), [installazione](docs/control_system_installation.md), [valutazione del riuso](docs/device_reuse_evaluation.md), [infrastruttura](docs/device_infrastructure_design.md) e [relative evidenze](docs/device_infrastructure_acceptance.md) | Distribuzioni installabili separatamente, associazione esplicita del sistema, riuso per composizione, configurazione privata e pubblicazione Core NATS. Nessuna nuova dipendenza obbligatoria per usare le librerie pure del framework. |
| 4 | [Disegno approvato del registry](docs/device_registry_design.md), soprattutto §§5–8, [guida operativa](docs/device_registry.md), [evidenze di accettazione](docs/device_registry_acceptance.md) e [checklist #62](https://github.com/marco-buttu/synqaro/issues/62) | Contratto delle lease, filtri, verifiche prima dell'uso diretto, guasti e criteri osservabili. Confronta il disegno con implementazione, test e revisione realmente provata. |
| 5 | Dummy: [receiver](systems/dummy/docs/receiver_device_design.md), [backend](systems/dummy/docs/fictitious_backend_device_design.md), [verifica backend](systems/dummy/docs/fictitious_backend_device_verification.md), [Simquaro](docs/simquaro.md) | Quali operazioni sono già approvate per i due modelli, come si separano Device e simulatore e quali prove esistono. |

Per un futuro intervento su hardware, capacità o comportamento osservabile, leggi **prima** il [workflow hardware](docs/hardware_integration_workflow.md), tutti i riferimenti obbligatori indicati lì e il contratto applicabile, ad esempio [receiver](systems/dummy/contracts/models/fictitious_receiver.yaml) o [backend](systems/dummy/contracts/models/fictitious_backend.yaml). Il simulatore sostituisce l'hardware nei test. Un risultato in simulazione non certifica l'apparato fisico.

**Mappa del codice per la #62.** In [src/synqaro/registry](src/synqaro/registry) trovi validazione dell'inventario e degli indirizzi, lease, API, CLI, client e worker di registrazione. In [devices/discovery.py](systems/dummy/src/synqaro_dummy/devices/discovery.py) trovi l'integrazione opzionale di Dummy. Per verificare una modifica, parti dai [test del framework](tests/synqaro), dal [test delle opzioni dei Device](systems/dummy/tests/dummy_tests/devices/test_device_registry_options.py), dal [test multiprocesso](systems/dummy/tests/dummy_tests/devices/test_device_registry_processes.py) e dai [test di installazione del framework](tests/test_installation.py) e [di Dummy](systems/dummy/tests/test_backend_installation.py).

## 3. Stato del lavoro e punto di ripresa

Il riferimento funzionale è il [disegno #60](https://github.com/marco-buttu/synqaro/issues/60), approvato e integrato con la [PR #61](https://github.com/marco-buttu/synqaro/pull/61). Per l'implementazione usa la #62 già aperta. Al checkpoint del 18 dicembre 2026 le fasi 1–6 sono completate. La regressione completa sul commit `b707bdb3743a94bd075db3bcd222082ea00001ec` ha dato **1170 passati, 0 saltati, 1 warning** in 255,89 s. La #62 resta aperta per la revisione finale. Questa è la sequenza raggiunta su `fix-issue-62`. Prima di riusarla, confrontala con la checklist viva.

| Fase | Consegna | Revisione di riferimento |
| --- | --- | --- |
| 1 | Inventario dichiarato e lease in memoria, con validazione, concorrenza e scadenza | `f35755f` |
| 2 | Servizio HTTP tipizzato, gruppi, filtri, OpenAPI e CLI autonoma | `1d124e4` |
| 3 | Client di discovery e registrazione con timeout e recupero limitati | `4f11629` |
| 4 | Registrazione opzionale nelle CLI receiver e backend | `ef6c78b` |
| 5 | Due receiver e un backend indipendenti, un quarto Device inattivo, riavvii, isolamento e verifica di identità | `1053b57`. Regressione mirata: 295 passati. Ripetizione del modulo: 18 passati. |
| 6 | Wheel senza extra, registry installato senza Dummy, Device installato standalone e registrato, guida e regressione completa | `b707bdb` è la revisione dei test. Per risultati, ambiente e limiti usa il [registro delle prove](docs/device_registry_acceptance.md). |
| 7 | Revisione finale del branch, evidenze, checklist e PR | È il prossimo punto se sul remoto sono concluse le prime sei caselle. Il merge richiede l'accordo di Marco. |

**Per la fase 7**, esamina l'intero diff da `main` al branch. Dopo `git fetch origin` puoi usare `git log --oneline origin/main..origin/fix-issue-62`, `git diff --stat origin/main...origin/fix-issue-62` e infine `git diff origin/main...origin/fix-issue-62`. Per ciascuno scenario del §8 del disegno associa un test e un risultato. Controlla in particolare che endpoint e sessioni attivi siano univoci, che una vecchia lease non possa agire sulla nuova e che i token non compaiano in discovery o log. Verifica errori HTTP, stabilità delle API Device, dipendenze e installazione. Il registry dichiara quali Device sono conosciuti e quali hanno una lease valida. La raggiungibilità si accerta direttamente, la salute con `/health`, la necessità operativa dipende dal sistema. I gruppi servono alla selezione. Avvio automatico, comandi di gruppo, GUI, HA, collaudo multi-host e controllo di hardware reale sono fuori ambito.

Prepara una patch finale con evidenze, eventuali lacune e stato del piano. Il percorso previsto per versionare il piano originale è `docs/superpowers/plans/2026-12-17-device-registry.md`. Se ancora assente, il piano pubblico sintetico è la checklist #62 e i criteri sono nel §8 del disegno. Per versionare il **testo originale**, chiedi a Marco il file `2026-12-17-device-registry.md` dalla sua Library. La consegna precedente `synqaro-handoff-issue-62.md` riproduce le fasi 5–7. Distingui un'eventuale ricostruzione dall'originale e concordala con Marco. Il confronto del codice e delle prove può proseguire nel frattempo.

**Altre issue.** La [#43](https://github.com/marco-buttu/synqaro/issues/43) riguarda l'applicazione del workflow da parte di un agente. La [#54](https://github.com/marco-buttu/synqaro/issues/54) riguarda la valutazione GUI, la [#31](https://github.com/marco-buttu/synqaro/issues/31) un problema GUI e la [#22](https://github.com/marco-buttu/synqaro/issues/22) il percorso di verifica del receiver, parzialmente documentato. Sono filoni separati. Mantieni la GUI fuori dallo sviluppo corrente. Per risalire alle decisioni chiuse consulta [#38](https://github.com/marco-buttu/synqaro/issues/38) sui contratti, [#45](https://github.com/marco-buttu/synqaro/issues/45) sull'interfaccia, [#47](https://github.com/marco-buttu/synqaro/issues/47) e [#49](https://github.com/marco-buttu/synqaro/issues/49) sui Device, [#50](https://github.com/marco-buttu/synqaro/issues/50) sul riuso, [#51](https://github.com/marco-buttu/synqaro/issues/51) sui pacchetti e [#58](https://github.com/marco-buttu/synqaro/issues/58) sull'infrastruttura.

## 4. Allineare la copia locale di Marco

Dai a Marco i comandi **a blocchi**, indicando per ciascuno cosa controllare. Aspetta l'output quando il passo successivo dipende dal risultato. La prima volta chiedi questo riscontro in sola lettura sul contenuto della working tree:

```sh
cd ~/repos/synqaro
git remote get-url origin
git status --short --branch
git branch --show-current
git rev-parse HEAD
git fetch origin
git ls-remote origin refs/heads/main refs/heads/fix-issue-62
gh issue view 62 --repo marco-buttu/synqaro --comments
gh issue view 62 --repo marco-buttu/synqaro --json state,body
gh pr list --repo marco-buttu/synqaro --head fix-issue-62 --state all
```

Se Marco non usa `gh`, fagli aprire i link della issue e delle PR nel browser. Il corpo della issue, i commenti, i check e le caselle sono disponibili anche lì.

L'origin deve corrispondere al repository atteso (HTTPS o SSH). Se ci sono file modificati, già in staging o non tracciati, chiedi quali appartengono al lavoro e preservali. Se il branch è già stato integrato, riparti dallo stato corrente di `main` e della issue. Se il branch è ancora attivo e la copia è pulita:

```sh
git switch fix-issue-62
git merge --ff-only origin/fix-issue-62
git rev-list --left-right --count HEAD...origin/fix-issue-62
git rev-parse HEAD
```

Se il branch locale manca, usa `git switch --track origin/fix-issue-62` al posto di `git switch fix-issue-62`. Per una patch preparata sulla punta remota, il conteggio atteso è `0 0` e lo SHA deve coincidere con la base dichiarata. In caso di divergenza, ispeziona `git log --left-right --oneline HEAD...origin/fix-issue-62` e concorda come preservare i commit locali. Evita reset, stash, pulizie, rebase e push forzati automatici.

## 5. Preparare, consegnare e applicare una patch

**Compito della chat.** Prepara una patch per incremento su una copia pulita dello SHA concordato. Includi file nuovi, test e documentazione pertinenti. Dopo aver messo in staging nella **tua** copia solo i percorsi previsti, genera un diff applicabile con `git diff --cached --binary --full-index --no-ext-diff HEAD`. Salvalo fuori dalla copia di lavoro, ad esempio `issue-62-phase-7.patch`. Provalo con `git apply --check` su una seconda copia pulita della stessa revisione. Se il tuo ambiente non permette il test o la creazione di allegati, dichiaralo. Puoi consegnare il diff unificato completo in un singolo blocco da salvare senza i delimitatori Markdown.

Consegna il file o il diff a Marco insieme a **branch, SHA base completo, elenco dei percorsi, scopo, test realmente eseguiti, risultati e messaggio di commit**. Per un file scaricabile indica anche il digest di `sha256sum`. Non riutilizzare le vecchie patch delle fasi già pubblicate.

**Compito di Marco**, una volta ricevuto il file. Esempio per la fase 7, da adattare al nome della patch effettivamente consegnata:

```sh
cd ~/repos/synqaro
patch_file="$HOME/Downloads/issue-62-phase-7.patch"
git status --short --branch
git rev-parse HEAD
sha256sum "$patch_file"
git apply --stat "$patch_file"
git apply --check "$patch_file"
```

Confronta SHA base, digest e file attesi **prima** di dare il blocco successivo. Se il controllo fallisce, raccogli l'errore, rileggi il remoto e rigenera la patch sulla base corretta. Non applicare frammenti con `--reject`.

```sh
git apply "$patch_file"
git status --short
git diff --check
git diff
```

I file nuovi appariranno in `git status`; il diff completo, compresi quei file, sarà visibile dopo lo staging. Se la chat ha preparato solo una proposta o istruzioni, non presentarle come modifiche già applicate.

## 6. Test, staging, commit e push

Dalla root, `bash install.sh --dev` prepara la `.venv` se necessario. Per la suite completa servono Linux, Python 3.12+, Google Chrome, `nats-server`, socket locali e dipendenze pip disponibili per i test di installazione. Usa il broker e i percorsi temporanei predisposti dai test. Non occorre reinstallare Synqaro nella home reale di Marco.

```sh
SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -ra tests/test_installation.py systems/dummy/tests/test_backend_installation.py tests/synqaro/test_device_framework_only.py
SYNQARO_REAL_INSTALL_TEST=1 .venv/bin/pytest -ra
```

Per una correzione multiprocesso parti da `.venv/bin/pytest -ra systems/dummy/tests/dummy_tests/devices/test_device_registry_processes.py` e ripeti il modulo. Se cambi codice o test dopo la regressione di accettazione, ripeti le verifiche sul nuovo contenuto. Per una patch esclusivamente documentale verifica link e diff e cita lo SHA già testato. Riporta comando, SHA, ambiente, conteggi, durata, skip e warning effettivi. Uno skip, una suite non eseguita o un test eseguito su un altro commit vanno indicati esplicitamente.

Fornisci sempre i **percorsi reali della patch** e un messaggio inglese specifico. Esempio per una consegna finale che modifichi esattamente i due documenti previsti:

```sh
git add -- docs/device_registry_acceptance.md docs/superpowers/plans/2026-12-17-device-registry.md
git diff --cached --check
git diff --cached --stat
git diff --cached
```

Fai controllare a Marco che i file in staging corrispondano alla consegna. Dopo la verifica:

```sh
git commit -m "Record final Device registry acceptance evidence"
git push origin fix-issue-62
git rev-parse HEAD
git ls-remote origin refs/heads/fix-issue-62
git status --short --branch
```

Lo SHA remoto deve coincidere con il commit locale. Un push respinto richiede un nuovo confronto con il remoto. Aggiorna una casella della issue solo dopo avere verificato le prove e il push. Dalla pagina della #62 modifica **solo** la casella pertinente, conservando il resto della descrizione. Se serve un commento di avanzamento, prepara testo inglese con SHA, comandi, risultati e limiti.

## 7. Issue, PR e chiusura

- **Per una nuova attività**, cerca prima issue esistenti e PR correlate. Concorda con Marco l'ambito. Prepara titolo e corpo in inglese con obiettivo, motivazione, criteri verificabili, esclusioni e riferimenti. Esempio di comando da completare con titolo e file che avrai consegnato: `gh issue create --repo marco-buttu/synqaro --title "TITLE" --body-file /tmp/synqaro-issue.md`. Fatti restituire l'URL. Se si tratta ancora del registry approvato, continua sulla #62.
- **Per un nuovo branch dopo la #62**, usa un checkout pulito e la base concordata. Per esempio, se la nuova issue parte da `main`, fai eseguire `git switch main`, `git pull --ff-only origin main`, `git switch -c NOME-BRANCH`. Sostituisci il nome in tutte le istruzioni di patch, staging e pubblicazione. Al primo push usa `git push -u origin NOME-BRANCH`.
- **Per la PR della #62**, prima controlla se esiste già una PR da `fix-issue-62`. Prepara il corpo in `/tmp/synqaro-pr-62.md` con riepilogo, prove, limiti e `Closes #62`. Dopo il push verificato, per una nuova PR usa `gh pr create --repo marco-buttu/synqaro --base main --head fix-issue-62 --title "Implement Device registry, discovery and logical grouping" --body-file /tmp/synqaro-pr-62.md`. Se esiste già, aggiorna quella.
- **Prima del merge**, chiedi a Marco di controllare `gh pr diff NUMERO`, `gh pr checks NUMERO` e `gh pr view NUMERO --json state,headRefOid,mergeable,url` dalla root. Sostituisci `NUMERO` con il numero effettivo quando gli scrivi. Distingui CI assente da CI superata. Confronta lo SHA della PR con lo SHA pubblicato, il diff con le decisioni approvate e il registro delle prove con i test eseguiti.
- **Solo con l'accordo finale di Marco**, indica il comando di merge secondo la modalità concordata. Ad esempio, se Marco sceglie un merge commit, usa `gh pr merge NUMERO --merge --match-head-commit SHA_COMPLETO`, con i valori verificati. Se nel frattempo cambia lo SHA, riesamina la PR. Dopo il merge controlla `gh pr view NUMERO --json state,mergedAt,mergeCommit`, `gh issue view 62 --json state,closedAt` e `git ls-remote origin refs/heads/main`. Se `Closes #62` ha chiuso la issue, la verifica basta. In caso contrario chiarisci il motivo prima della chiusura manuale. Con working tree pulita, Marco può riallineare la copia locale con `git switch main` e `git pull --ff-only origin main`. Conserva il branch salvo esplicita richiesta di eliminarlo.

**Messaggio iniziale da incollare nella nuova chat**

> Prendi in consegna Synqaro. Leggi `continua.md` su `fix-issue-62` (o su `main` se già integrato), verifica lo stato vivo del repository, della #62 e delle PR, poi leggi i documenti indicati. Dimmi in italiano cosa è già verificato e il prossimo passo. Prepara tu eventuali patch sullo SHA concordato e guidami per blocchi di comandi: sarò io a eseguirli in `~/repos/synqaro`. Mantieni la GUI fuori ambito e chiedimi conferma per modifiche architetturali o per il merge.
