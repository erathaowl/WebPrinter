# WebPrinter

[English](README.md) | Italiano

Applicazione web Python basata su FastAPI per caricare documenti e inviarli alle stampanti configurate sul server. L'interfaccia, attualmente in italiano, usa HTML, AlpineJS e HTMX.

> **Aggiornamento alla [1.4.8](docs/releases/v1.4.8.md)**
>
> La variabile `WEBPRINTER_DRY_RUN` viene ignorata. Prima di fare una prova, aggiungi `dry_run=true` al modulo di `POST /print` oppure apri `/?dry_run=true` nel browser. Senza questo parametro il documento viene inviato alla stampante.

## Funzionalità

- Stampa diretta da iOS con chiave API facoltativa e simulazione per singolo invio.
- Caricamento contemporaneo di più file (fino a tre alla volta) a blocchi, con avanzamento complessivo, anteprima ed eliminazione singola. Ogni lotto supporta fino a 50 file.
- Formati accettati: `.pdf`, `.txt`, `.md`, `.html`, `.htm`, `.png`, `.jpg`, `.jpeg`, `.gif`, `.bmp`, `.tif`, `.tiff`, `.webp`, `.heic`, `.heif`.
- Anteprima dopo il caricamento, espandibile e ridimensionabile, per immagini, PDF e testo; la visualizzazione dipende dal supporto del browser.
- Eliminazione del file caricato prima dell'invio in stampa.
- Scelta della stampante quando ne è disponibile più di una.
- Opzioni di stampa: bianco/nero (predefinito) o colori, da 1 a 99 copie (predefinito: 1), fronte/retro sul lato lungo (disattivato per impostazione predefinita).
- Rilevamento dei PDF cifrati e password separata per ciascun documento protetto.
- Impostazioni di stampa comuni all'intero lotto. Per le immagini sono disponibili **Adatta** (predefinito, conserva tutto) e **Riempi** (ritaglio centrale).
- Elaborazione in background con stato, avanzamento, dettagli degli errori e ID di coda CUPS quando disponibile.
- Monitor della stampante con stato, numero di job in coda, segnalazioni e livelli toner quando disponibili.

## Prerequisiti

- Python 3.14 o successivo e `uv` per l'avvio locale.
- Un backend di stampa configurato:
  - **Linux/macOS:** CUPS con `lp` e `lpstat` disponibili nel `PATH` e almeno una stampante configurata. Per i livelli toner servono anche `ipptool`, il file standard `get-printer-attributes.test` di CUPS e una stampante che esponga gli attributi dei consumabili via IPP.
  - **Windows:** stampante configurata nel sistema, PowerShell con i comandi di gestione stampa e SumatraPDF. L'eseguibile viene cercato nei percorsi standard di installazione oppure nel percorso indicato da `SUMATRA_PDF_PATH`.
- Browser con JavaScript abilitato e accesso a `unpkg.com`: AlpineJS e HTMX vengono caricati da CDN.

Il backend CUPS ha la precedenza quando sono disponibili sia `lp` sia `lpstat`. Entrambi i backend ricevono immagini e file di testo UTF-8 convertiti in PDF A4. Per Markdown e HTML l’anteprima mostra il sorgente. La stampa conserva la struttura di base (titoli, paragrafi, elenchi e blocchi di codice) ma ignora CSS, script e risorse esterne. I livelli toner non sono disponibili con il backend Windows.

## Avvio locale

Dalla directory del progetto:

```bash
uv sync
uv run uvicorn app:app --reload
```

Apri <http://127.0.0.1:8000>. `--reload` è pensato per lo sviluppo; i riavvii azzerano lo stato in memoria.

Il server viene avviato tramite `app:app`: `main.py` è soltanto uno script dimostrativo e non avvia il sito. Il file `.env` è usato da Docker Compose e non viene caricato automaticamente dall'avvio locale; imposta eventuali variabili, come `SUMATRA_PDF_PATH`, nell'ambiente del processo.

## Avvio con Docker e CUPS

L'immagine pronta all'uso è pubblicata su [GitHub Container Registry](https://github.com/erathaowl/WebPrinter/pkgs/container/webprinter):

```bash
docker pull ghcr.io/erathaowl/webprinter:latest
```

Le immagini supportano `linux/amd64` e `linux/arm64`. Per bloccare la versione usa `ghcr.io/erathaowl/webprinter:1.4.8`. La release pubblica anche `v1.4.8` e aggiorna `latest`. Le build da branch possono pubblicare tag `sha-<commit>`. Il container richiede una stampante IPP raggiungibile e compatibile con il modello driverless `everywhere` di CUPS.

### Docker Compose (consigliato)

Serve Docker con il plugin Compose.

1. Clona il repository e prepara la configurazione:

   ```bash
   git clone https://github.com/erathaowl/WebPrinter.git
   cd WebPrinter
   cp .env.example .env
   ```

   Per un'installazione senza Git, scarica soltanto [`compose.yml`](compose.yml) e [`.env.example`](.env.example) nella stessa directory, poi copia `.env.example` in `.env`.
2. Configura le variabili:

   | Variabile | Descrizione |
   | --- | --- |
   | `WEBPRINTER_IMAGE_TAG` | Tag dell'immagine pubblicata (predefinito: `latest`); usa `1.4.8` o un tag SHA pubblicato per selezionare una build. |
   | `PRINTER_NAME` | Nome della coda CUPS da creare, ad esempio `Office_IPP` (obbligatorio). |
   | `PRINTER_ADDRESS` | URI della stampante, ad esempio `ipp://192.168.1.50/ipp/print` (obbligatorio). |
   | `APP_PORT` | Porta HTTP pubblicata sull'host (predefinita: `8000`). |
   | `WEBPRINTER_API_KEY` | Chiave per l’intestazione `X-API-Key` di `POST /print`. Vuota per impostazione predefinita. |
   | `WEBPRINTER_DEBUG` | Attiva i log dettagliati anche per le stampe reali. Predefinito `false`. |
   | `WEBPRINTER_UPLOAD_TTL_MINUTES` | Minuti prima della cancellazione degli upload inutilizzati (predefinito: `60`). |
   | `WEBPRINTER_ARCHIVE_MODE` | `disabled` (default), `opt_in`, `opt_out`, `always`. |
   | `WEBPRINTER_ARCHIVE_DIR` | Cartella archivio permanente (predefinita: `/app/data/archive`). |
   | `WEBPRINTER_ARCHIVE_EXPIRED_UPLOADS` | Conserva gli upload completi scaduti in `opt_out` e `always` (default: `false`). |
   | `WEBPRINTER_ARCHIVE_PDF_PASSWORDS` | Salva nel report le password PDF fornite in chiaro (default: `false`). |

3. Scarica l'immagine pubblicata e avvia il servizio:

   ```bash
   docker compose pull
   docker compose up -d
   ```

Il file [`compose.yml`](compose.yml) usa l'immagine GHCR e conserva i dati in un volume Docker. Apri <http://localhost:8000> oppure usa l'indirizzo dell'host Docker e la porta configurata.

Per aggiornare o cambiare versione, imposta `WEBPRINTER_IMAGE_TAG` in `.env`, poi esegui:

```bash
docker compose pull
docker compose up -d
docker compose logs -f webprinter
```

Dalla 1.4.7 il log di avvio (ad esempio `WebPrinter v1.4.8 starting`), il piè di pagina e `info.version` in `/openapi.json` riportano la versione di `pyproject.toml`. Il pacchetto installato la legge dai metadati della wheel. I tag Git e la variabile `WEBPRINTER_VERSION` non la modificano. La pubblicazione si interrompe se il tag di release differisce dalla versione del progetto. Per verificare direttamente il container, esegui `docker compose exec webprinter curl -fsS http://127.0.0.1:8000/ | grep GitHub`.

Arresta il servizio con `docker compose down`. Il volume viene conservato; `docker compose down -v` lo elimina insieme ai dati memorizzati.

Per compilare localmente dal repository clonato, commenta `image:`, decommenta la sezione `build:` ed esegui `docker compose up -d --build`.

### Docker CLI

In alternativa, puoi avviare l'immagine pubblicata senza Compose:

```bash
# Facoltativo: esporta WEBPRINTER_API_KEY nella shell prima di avviare Docker.
docker run -d \
  --name webprinter \
  --restart unless-stopped \
  -p 8000:8000 \
  -e PRINTER_NAME=Office_IPP \
  -e PRINTER_ADDRESS=ipp://192.168.1.50/ipp/print \
  -e WEBPRINTER_API_KEY \
  -e WEBPRINTER_DATA_DIR=/app/data \
  -v webprinter_data:/app/data \
  ghcr.io/erathaowl/webprinter:latest
```

Sostituisci il nome e l'indirizzo della stampante di esempio con i tuoi valori. Con Docker CLI, modifica `-p 8000:8000` se desideri una porta diversa sull'host.

Apri <http://localhost:8000>, oppure usa la porta configurata sull'host.

Il container installa gli strumenti CUPS e i filtri, avvia `cupsd`, attende che sia pronto e configura la stampante con:

```bash
lpadmin -E -p "$PRINTER_NAME" -v "$PRINTER_ADDRESS" -m everywhere
```

Quindi tenta di abilitare la coda, accettare i job e impostarla come predefinita, e avvia Uvicorn su `0.0.0.0:8000`. Nel Compose attuale, `APP_PORT` nel file `.env` cambia solo la porta dell'host: la porta interna resta `8000`. Il volume conserva SQLite, gli upload e gli archivi salvati in `/app/data` (Compose aggiunge normalmente al nome del volume il prefisso del progetto). Installa WebPrinter su una rete fidata. La configurazione CUPS non è persistente.

## Utilizzo

1. Seleziona uno o più file e premi **Carica file sul server**.
2. Controlla le anteprime, elimina i singoli file se necessario oppure aggiungine altri.
3. Inserisci la password per ciascun PDF protetto.
4. Scegli la stampante e le impostazioni comuni, inclusa **Adatta / Riempi** per le immagini, quindi invia il lotto in stampa.
5. Controlla l'esito di ciascun job nel pannello di stato.

Lo stato del job viene aggiornato ogni **2 secondi**, fino al completamento o all'errore. Il monitor viene caricato all'apertura della pagina e al cambio stampante, poi aggiornato ogni **30 secondi**; il pulsante accanto alla data dell'ultimo aggiornamento consente di disattivare o riattivare il refresh automatico.

### Stampare dal menu Condividi di iOS

#### 1. Crea il comando rapido

1. Apri **Comandi Rapidi** → **+** e scegli il nome **Stampa con WebPrinter**.
2. In **Dettagli**, attiva **Mostra in Condivisione**.
3. Seleziona i tipi di input **File**, **PDF** e **Immagini**.

#### 2. Aggiungi le azioni in ordine

1. **URL** → `http://192.168.1.50:8000/print`. Sostituisci IP e porta con quelli del server sulla tua rete fidata. Mantieni `/print`.
2. **Ottieni contenuti dell’URL** → seleziona l’URL del passaggio precedente.
   - **Metodo:** `POST`
   - **Corpo della richiesta:** **Modulo**
   - **Aggiungi campo:** inserisci `file` e, se necessario, `printer` come indicato sotto.
   - Per la prima prova aggiungi `dry_run` come testo con valore `true`. Se il server richiede la chiave, usa HTTPS e aggiungi `X-API-Key` in **Intestazioni** solo nella richiesta a WebPrinter.
3. **Mostra risultato** → seleziona la risposta di **Ottieni contenuti dell’URL**.

| Campo | Tipo | Valore | Obbligatorio o predefinito |
| --- | --- | --- | --- |
| `file` | File | Seleziona la variabile **Input comando rapido** | Obbligatorio |
| `printer` | Testo | Nome esatto della stampante mostrato in WebPrinter | Facoltativo solo se è registrata una sola stampante, che viene selezionata automaticamente |
| `copies` | Testo | Da `1` a `99` | `1` |
| `color_mode` | Testo | `bw` (bianco e nero) o `color` (colore) | `bw` |
| `duplex` | Testo | `true` (fronte-retro) o `false` (solo fronte) | `false` |
| `image_mode` | Testo | `fit` (adatta) o `fill` (riempi e ritaglia) | `fit` |
| `dry_run` | Testo | `true` per simulare solo questo invio | `false` |

#### 3. Verifica e stampa

La prova riuscita restituisce HTTP 409 con `status: dry_run`. Per stampare, rimuovi il campo `dry_run` oppure impostalo su `false`.

Seleziona **un solo file** o una foto, anche HEIC, poi tocca **Condividi → Stampa con WebPrinter**. La risposta `queued` indica che il server ha messo il documento in coda, non che la stampa sia terminata.

Il comando usa l’impostazione di archiviazione predefinita del server. Per i PDF protetti da password usa l’interfaccia web.

#### PDF aperti in Safari

Safari può condividere la pagina HTML del visualizzatore anziché il PDF. Per i link diretti ai PDF crea una variante del comando precedente:

1. Duplica il comando, chiamalo **Stampa PDF da Safari** e seleziona solo **URL** come tipo di input. Da Safari condividi il **link** al PDF, non una copia della pagina web.
2. Prima dell’URL di WebPrinter, aggiungi **Ottieni contenuti dell’URL** con **Input comando rapido** come URL e metodo **GET**. Salva il risultato con **Imposta variabile** → `Documento`.
3. Per la prima prova aggiungi **Visualizzazione rapida** di `Documento`: verifica che sia il PDF e non una pagina di accesso. Se richiede autenticazione, salva il PDF nell’app File e usa il comando originale.
4. Mantieni l’URL del server e la seconda azione **Ottieni contenuti dell’URL** (`POST`, **Modulo**). Nel campo `file` di tipo **File** scegli `Documento`, non **Input comando rapido** né l’URL. Mostra il risultato della **POST**.

### Chiave API facoltativa

Per richiedere una chiave su `POST /print`, imposta `WEBPRINTER_API_KEY` in `.env`. Con un Compose personalizzato aggiungi `WEBPRINTER_API_KEY: "${WEBPRINTER_API_KEY:-}"` a `services.webprinter.environment` e ricrea il container. Se la variabile è vuota o assente, l’endpoint rimane accessibile senza chiave.

In Comandi Rapidi apri **Ottieni contenuti dell’URL → Intestazioni** e aggiungi `X-API-Key` con il valore configurato sul server. Usa HTTPS. Con una chiave configurata, se l’intestazione manca o è errata ricevi HTTP 401 anche in simulazione. La chiave protegge solo `/print`. La pagina web, `/jobs` e gli upload restano accessibili dalla rete, quindi limita l’accesso al servizio.

### Simulazione di stampa da iOS e dal web

Con la versione 1.4.8 rimuovi `WEBPRINTER_DRY_RUN` dal Compose. La vecchia variabile viene ignorata. Senza il parametro di simulazione la stampa è reale.

- Su iOS aggiungi il campo di testo `dry_run` con valore `true` al modulo multipart di `POST /print`. Vale solo per quella richiesta.
- Nel browser apri `/?dry_run=true`. La pagina mostra un avviso e il pulsante **Simula stampa**. Tutti i documenti inviati da quella pagina vengono simulati. Apri `/` per stampare normalmente, anche in un’altra scheda.
- Puoi usare anche `dryrun=1` in entrambi i casi.

Esempio con chiave configurata nella shell e sul server.

```sh
curl -i -H "X-API-Key: $WEBPRINTER_API_KEY" -F dry_run=true -F file=@sample.pdf https://printer.example.org/print
docker compose logs -f webprinter
```

La simulazione richiede la stampante configurata e salva il PDF pronto per la stampa in `/tmp/webprinter-dry-run-<id>/<job_id>.pdf`. I log dettagliati sono sempre attivi per i lavori simulati, anche con `WEBPRINTER_DEBUG=false`. Per gli altri lavori resta valida l’impostazione globale.

`POST /print` attende il salvataggio e risponde con **HTTP 409**, `status: dry_run`, `job_id` e il percorso in `detail`. Il comando rapido può segnalare un errore HTTP previsto. Un errore di conversione o scrittura restituisce 500, mentre restano validi gli errori di verifica e download. In modalità normale la risposta è 202 con stato `queued`. Il web mostra “Simulazione” e gli eventuali report riportano `dry_run`.

Copia il PDF usando il percorso dei log, ad esempio `docker cp webprinter:/tmp/webprinter-dry-run-ABC/123.pdf ./prova.pdf`. I file si accumulano fino alla rimozione manuale o alla ricreazione del container. Proteggi i PDF, anche quelli decifrati, e i log, che possono contenere URL privati e i primi 8 KiB del testo inviato. Gli archivi configurati separatamente mantengono le proprie regole.

### Download via URL

Da Safari puoi inviare a `POST /print` un file multipart `file` in formato TXT, HTML o HTM contenente come unico testo un URL HTTP(S), ad esempio `https://example.org/foto.jpg?size=large`. WebPrinter usa l’estensione del percorso, ignorando query e frammento per riconoscere il formato. Accetta anche un link HTML con testo uguale a `href`. Testo aggiuntivo, più link o estensioni assenti o sconosciute mantengono la stampa come testo. Un formato supportato ma vietato o un download fallito restituisce 400 senza stampare il link. Questa funzione riguarda solo `/print`.

Se `POST /print` riceve un file HTML senza testo visibile e con un solo elemento `<embed type="application/pdf" src="https://…">`, WebPrinter può scaricare il documento prima di accodarlo. Il tipo deriva da `type` oppure, se assente o `application/octet-stream`, dall’estensione del percorso URL. Non serve un’estensione nel link se `type` è specificato. Non è previsto un campo `url` separato. L’HTML ordinario continua a essere stampato come testo e non vengono seguiti altri link nel documento scaricato.

Configura le seguenti variabili in `.env`, poi ricrea il container con `docker compose up -d --force-recreate webprinter`. Le regole valgono solo per i download effettuati dal server, non per i file inviati direttamente, compresi quelli scaricati dal comando rapido su iOS.

| Variabile | Predefinito | Effetto |
| --- | --- | --- |
| `WEBPRINTER_FETCH_EMBEDDED_PDF` | `true` | Attiva il recupero automatico per tutti i formati ammessi. Con `false` tratta il file come testo normale. |
| `WEBPRINTER_URL_ALLOWED_TYPES` | `*` | Tutti i formati stampabili oppure una lista separata da virgole, ad esempio `pdf,jpg,png`. |
| `WEBPRINTER_URL_HTTPS_ONLY` | `true` | Con `false` ammette anche HTTP non cifrato. |
| `WEBPRINTER_URL_STANDARD_PORTS_ONLY` | `true` | Limita HTTPS alla porta 443 e HTTP alla 80. `false` consente porte personalizzate. |
| `WEBPRINTER_URL_IPV4_ONLY` | `true` | Con `false` permette anche IPv6. |
| `WEBPRINTER_URL_PUBLIC_ONLY` | `true` | Con `false` ammette anche reti private IPv4 (RFC 1918) e IPv6 (ULA). Loopback, link-local e multicast restano bloccati. |
| `WEBPRINTER_URL_MAX_REDIRECTS` | `0` | Numero massimo di reindirizzamenti. `0` li blocca. Ogni destinazione viene ricontrollata. |
| `WEBPRINTER_URL_MAX_MIB` | `25` | Dimensione massima del documento scaricato in MiB. |
| `WEBPRINTER_URL_MAX_VIEWER_KIB` | `64` | Dimensione massima in KiB della pagina da analizzare. Le pagine più grandi vengono trattate come testo normale. |
| `WEBPRINTER_URL_SOCKET_TIMEOUT` | `10` | Secondi di attesa per connessione e operazioni sul socket. |
| `WEBPRINTER_URL_DOWNLOAD_TIMEOUT` | `30` | Secondi per leggere il corpo della risposta, verificati a ogni blocco ricevuto. |
| `WEBPRINTER_URL_VALIDATE_CONTENT` | `true` | Verifica firma PDF, formato delle immagini e testo UTF-8. `false` salta solo questi controlli aggiuntivi, non la lista dei tipi né i normali controlli di stampa sui PDF. |

Formati ammessi: `pdf`, `txt`, `md`, `html`/`htm`, `png`, `jpg`/`jpeg`, `gif`, `bmp`, `tif`/`tiff`, `webp`, `heic`, `heif`. Sono accettati anche il punto iniziale e i tipi MIME corrispondenti. Esempio: `WEBPRINTER_URL_ALLOWED_TYPES=pdf,image/png` consente solo PDF e PNG. Una lista vuota o con formati sconosciuti impedisce l’avvio. Usa interi positivi per dimensioni e tempi, interi non negativi per i reindirizzamenti. Un tipo non consentito o un download fallito restituisce HTTP 400 senza accodare il lavoro.

**Sicurezza:** abilita i download solo su una rete fidata. Consentire reti private permette ai client di effettuare richieste dal server verso servizi interni. Non vengono inviati cookie di Safari né accettati URL con credenziali. La verifica dei certificati HTTPS resta obbligatoria. Anche con `WEBPRINTER_DEBUG=false` le simulazioni possono scrivere URL privati nei log.

## Archiviazione permanente

Il salvataggio permanente è disabilitato per impostazione predefinita. `WEBPRINTER_ARCHIVE_MODE` controlla la scelta disponibile:

- `disabled`: nessun salvataggio e nessuna opzione nell'interfaccia.
- `opt_in`: checkbox inizialmente deselezionata; l'utente può salvare il lotto.
- `opt_out`: checkbox inizialmente selezionata; l'utente può rinunciare.
- `always`: tutti i lotti vengono salvati; nessun controllo nell'interfaccia.

Ogni invio in stampa crea una cartella `jobs/YYYYMMDDTHHMMSSZ_<batch-uuid>/` contenente `files/` con gli originali e `report.json` (timestamp, hash della sessione, IP client, stampante, impostazioni, hash SHA-256 dei file ed esito individuale). Il report viene aggiornato al termine di ogni job; `submitted` significa inviato alla coda di stampa, non stampato fisicamente. Eventuali job interrotti da un riavvio vengono segnalati come `interrupted` all'avvio successivo.

Se `WEBPRINTER_ARCHIVE_EXPIRED_UPLOADS=true` e la modalità è `opt_out` oppure `always`, gli upload **completati** e mai stampati vengono spostati logicamente nell'archivio permanente `expired/` prima della normale pulizia. I caricamenti incompleti vengono eliminati. La regola sugli upload scaduti è indipendente dalla checkbox dei job.

**Riservatezza:** `WEBPRINTER_ARCHIVE_PDF_PASSWORDS=true` inserisce le password PDF fornite nel `report.json` **in chiaro**. Lascia la variabile disabilitata se non ti serve questa informazione. I file archivio non sono serviti tramite HTTP e i permessi delle cartelle/file sono ristretti al processo; proteggi comunque il volume, i backup e gli accessi amministrativi. Se imposti una cartella di archivio esterna a `/app/data`, aggiungi un volume persistente dedicato al Compose.

## Comportamento e limiti attuali

- **“Completato” indica che il backend ha terminato l'invio**, non che il documento sia stato fisicamente stampato. CUPS controlla la presenza del job nella coda locale per circa 12 secondi; SumatraPDF segnala l'esito del proprio processo.
- L'avanzamento di stampa rappresenta le fasi dell'invio, non il numero di pagine stampate.
- I file sono salvati in `/app/data/uploads/` nel container (o nella directory configurata da `WEBPRINTER_DATA_DIR`). Il volume `webprinter_data` conserva file e database SQLite fra i riavvii e le ricreazioni del container. I job terminati eliminano i file anche in caso di errore.
- L'adattamento si applica solo alle immagini: vengono convertite in PDF A4 temporanei, con orientamento verticale/orizzontale automatico. **Adatta** lascia un piccolo margine bianco; **Riempi** ritaglia al centro. La stampa senza bordi fisici dipende dalla stampante e dal driver. Per GIF e WebP animati si stampa il primo fotogramma; per i TIFF multipagina si stampano tutte le pagine.
- Gli upload completati scadono 60 minuti dopo il caricamento, indipendentemente dall'attività del browser; per quelli parziali la scadenza parte dall'ultimo blocco ricevuto. Una pulizia viene eseguita all'avvio e ogni 5 minuti, rimuovendo anche file orfani. Il timeout è configurabile con `WEBPRINTER_UPLOAD_TTL_MINUTES`.
- Un cookie `HttpOnly` identifica la sessione del browser. Refresh e riapertura della pagina recuperano i file ancora validi. I metadati degli upload sono persistiti in SQLite; i job rimangono in memoria. Usa un solo processo Uvicorn, senza `--workers` multipli. Le password dei PDF vanno reinserite dopo il refresh.
- La chiave API copre solo `POST /print`. La pagina web e il percorso di stampa `/jobs` restano accessibili senza chiave. Il server accetta al massimo 5.000 blocchi per upload e non impone un limite totale esplicito in byte.
- Usa l'applicazione solo in una rete fidata. Prima di esporla su reti non fidate, predisponi controlli di accesso, HTTPS e limiti alle richieste, ad esempio tramite reverse proxy. Docker Compose pubblica la porta HTTP senza limitarla a localhost.

## Risoluzione dei problemi

- **HTTP 401**. Verifica che il valore di `X-API-Key` coincida con `WEBPRINTER_API_KEY` e che il proxy inoltri l’intestazione. Dopo una modifica a `.env` ricrea il container.
- **HTTP 409 con `dry_run`**. La simulazione è riuscita. Leggi `detail` o cerca `saved=` nei log per recuperare il PDF.
- **HTTP 422**. Verifica il campo multipart `file` e usa `true` o `false` per `dry_run`.

- **Backend non pronto / nessuna stampante:** verifica i prerequisiti e le stampanti configurate sul server; su CUPS controlla `lpstat -r`, `lpstat -a` e `lpstat -d`.
- **Toner non disponibile:** verifica `ipptool` e il supporto IPP della stampante. L'assenza dei livelli non impedisce la stampa.
- **PDF rifiutato:** verifica che non sia corrotto e che la password sia corretta. Dopo un invio fallito può essere necessario caricare nuovamente il file.
- **Problemi nel container:** consulta `docker compose logs webprinter` e verifica nome, URI e raggiungibilità della stampante dal container.
- **`lpadmin: Success` seguito da un avviso:** CUPS può riportare un errore fuorviante se la stampante non supporta IPP Everywhere o l'URI IPP è errato. Il server web si avvia anche quando la configurazione della stampante fallisce. Controlla `docker compose exec webprinter sh -c 'lpstat -t; tail -n 50 /var/log/cups/error_log'` e verifica URI e compatibilità IPP Everywhere prima di stampare.

## Licenza

Distribuito sotto licenza MIT. Vedi [LICENSE](LICENSE).
