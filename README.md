# 🧹 Immich – Pulizia auguri

*[English below](#english)*

App da affiancare a [Immich](https://immich.app). Trova da sola **immagini, GIF e video** di
*buongiorno*, *buonanotte* e auguri delle festività (le classiche catene di WhatsApp)
leggendone il testo con OCR, e li sposta in un **album di controllo** o nel **cestino di Immich**.

**Ogni utente di Immich** entra nella pagina web con il proprio account e decide da sé se attivarla.

- **OCR moderno (PP-OCR):** legge anche le scritte decorative in corsivo e dorate. Se in Immich è attivo il
  riconoscimento del testo (OCR, da Immich 2.2), usa prima il testo già letto da Immich, che non costa niente.
- **Tolleranza sugli errori di lettura:** nelle parole lunghe una lettera sbagliata o persa va bene
  (*Suonanotte* vale come *Buonanotte*, *Buongiomo* come *Buongiorno*).
- **Immagini:** legge il testo dell'anteprima, anche se è chiaro su sfondo scuro.
- **GIF animate:** legge più fotogrammi lungo l'animazione.
- **Video:** legge più fotogrammi, ma solo nei video brevi (di default fino a 120 s). I video lunghi
  non vengono nemmeno scaricati. Le "GIF" di WhatsApp in Immich sono video MP4, quindi rientrano qui.
- **Funziona su tutta la libreria**, oppure solo sui file arrivati da WhatsApp, a scelta di ogni utente.
- **Sicuro:** il cestino di Immich è recuperabile e non elimina mai in modo definitivo. La modalità predefinita è l'album di controllo.

> **Nota:** le parole cercate sono in italiano. Ogni utente può aggiungerne altre dalla pagina.

## Installazione su Unraid

### Da Community Applications
Cerca **immich-pulizia-auguri** nella scheda **Apps**, clicca *Install*, imposta **Immich URL** e
clicca *Apply*. Fatto.

### Senza Community Applications (template manuale)
Dal terminale di Unraid:
```bash
wget -O /boot/config/plugins/dockerMan/templates-user/my-immich-pulizia-auguri.xml \
  https://raw.githubusercontent.com/OfficialGabbo29/immich-pulizia-auguri/main/unraid/immich-pulizia-auguri.xml
```
Poi apri **Docker → Add Container**, scegli **immich-pulizia-auguri** dal menu *Template*, imposta
**Immich URL** (es. `http://192.168.1.10:2283`) e clicca *Apply*.

### Docker / docker compose (qualsiasi sistema)
```yaml
services:
  immich-pulizia-auguri:
    image: ghcr.io/officialgabbo29/immich-pulizia-auguri:latest
    container_name: immich-pulizia-auguri
    restart: unless-stopped
    ports:
      - "8095:8080"
    environment:
      IMMICH_URL: http://192.168.1.10:2283   # indirizzo del tuo Immich
      INTERVAL_HOURS: 6
    volumes:
      - ./data:/data
```
Se lo aggiungi al `docker-compose.yml` di Immich, puoi usare `IMMICH_URL: http://immich-server:2283`.

## Uso
1. Apri `http://IP-DEL-SERVER:8095`.
2. Accedi con email e password di Immich. La password **non viene salvata**: viene creata nel tuo
   account una chiave API "Pulizia auguri" con i soli permessi necessari. Se entri in Immich con
   OAuth, crea una chiave a mano e usa *Accedi con una chiave API*.
3. Spunta **Pulizia automatica attiva** e scegli:
   - **album di controllo** (consigliato all'inizio) oppure **cestino**
   - **controlla anche i video** sì/no
   - **solo WhatsApp** sì/no
   - **parole aggiuntive** (es. *buon compleanno*, che di default non c'è) e **parole minime** (2 = più prudente)
     Le parole aggiuntive vanno scritte come **frasi intere**: le parole singole troppo generiche (es. *anno*, *buon*)
     vengono rifiutate, perché prenderebbero anche foto vere (*anno* è dentro *hanno*).
4. **Esegui ora** avvia subito una scansione. Poi gira da sola ogni 6 ore e analizza solo i file nuovi.
   Durante la scansione la pagina mostra **l'avanzamento** (file analizzati, trovati e già spostati,
   file in lettura) e un pulsante **Ferma la scansione**. I file trovati vengono spostati **subito,
   a gruppi di 10**, non alla fine: se fermi la scansione o il container si riavvia, quello che è già
   stato trovato resta spostato.

### Foto da non toccare mai
- **Preferiti ❤️:** le foto con il cuoricino in Immich vengono saltate (si può disattivare).
- **Album «✋ Non eliminare»:** l'app lo crea da sola nel tuo Immich. Tutto quello che ci metti dentro viene saltato, sempre.
- **Foto nei tuoi album:** tutto quello che hai messo in un tuo album viene saltato (si può disattivare).
- **Una foto rimessa a posto** dal cestino, o tolta dall'album di controllo, non viene più toccata.
- Le foto protette non vengono segnate come controllate: se le togli dalla protezione, alla scansione dopo vengono controllate.

Ognuno vede e pulisce **solo le proprie foto**. *Rimuovi il mio account* disattiva tutto.

## Variabili

| Variabile | Predefinito | Descrizione |
|---|---|---|
| `IMMICH_URL` | `http://immich:2283` | Indirizzo di Immich (senza `/api`) |
| `INTERVAL_HOURS` | `6` | Ogni quante ore gira la scansione |
| `MAX_VIDEO_SECONDS` | `120` | I video più lunghi vengono ignorati |
| `FRAMES_PER_VIDEO` | `8` | Fotogrammi letti per ogni video o GIF |
| `ALBUM_NAME` | `🗑️ Da eliminare - Auguri` | Nome dell'album di controllo |
| `MAX_SCANS` | `2` | Quanti utenti possono fare la scansione insieme |
| `OCR_THREADS` | `2` | Processori usati da ogni scansione per l'OCR |
| `KEEP_ALBUM_NAME` | `✋ Non eliminare` | Nome dell'album delle foto protette |

## Cose da sapere
- La **prima scansione** di una libreria grande è lenta (circa 1 secondo per foto). Le successive sono rapide.
- L'OCR non legge bene tutte le scritte molto decorate, quindi qualcosa può sfuggire. Al contrario, una foto vera
  con scritto "Buon Natale" (uno striscione, una torta) verrebbe presa: per questo all'inizio conviene l'album di controllo.
- La pagina è pensata per la **rete di casa**. Non esporla su internet senza un reverse proxy con autenticazione.
- Serve una versione recente di Immich (v2 o successive), che supporti le chiavi API con permessi.

## Per chi sviluppa: costruire l'immagine sul server di build

L'immagine non si costruisce più a ogni modifica su GitHub. La costruisce il **server di build**, con lo
stesso collegamento SSH di Personal Finance (`/mnt/user/Software/Personal_Finance/remoto/`).

Solo la prima volta, dal tuo Unraid:
```bash
mkdir -p /mnt/user/Software/Immich_Pulizia_Auguri
curl -fsSL https://raw.githubusercontent.com/OfficialGabbo29/immich-pulizia-auguri/main/scripts/build.sh \
  -o /mnt/user/Software/Immich_Pulizia_Auguri/build.sh
```
Ogni volta:
```bash
bash /mnt/user/Software/Immich_Pulizia_Auguri/build.sh
```
- Lo script **si aggiorna da solo**. Sul server di build scarica il codice, costruisce l'immagine e la carica su
  `ghcr.io/officialgabbo29/immich-pulizia-auguri` (`:latest` e `:sha-xxxxxxx`).
- Il **registro** si vede in diretta. Ctrl+C smette solo di guardarlo: la costruzione va avanti. Se la connessione
  cade, il registro si riattacca da solo.
- Usa lo **stesso token GitHub** di `pf-server.sh`. Se non lo trova, lo chiede una volta.
- **Per costruire sul tuo server**, una volta: `IPA_QUI=1 bash /mnt/user/Software/Immich_Pulizia_Auguri/build.sh`.
  Se il collegamento al server di build non esiste, la costruzione avviene comunque sul tuo server.
- Alla fine, su Unraid: *Docker → Check for Updates → Apply Update*.
- La GitHub Action (anche per ARM) resta disponibile a mano: *Actions → Docker image → Run workflow*.

---

## English

Companion app for [Immich](https://immich.app). It finds "good morning", "good night" and holiday
greeting **images, GIFs and short videos** by reading their text with OCR (PP-OCR via RapidOCR, plus Immich's own OCR when enabled), and moves
them to a review album or to the Immich trash (never permanently deleted). Each Immich user
signs in on the web UI and enables it for their own library. Built-in keywords are **Italian**.
Users can add their own phrases (Latin alphabet).

Install it from Unraid Community Applications, or with the `docker compose` example above
(`ghcr.io/officialgabbo29/immich-pulizia-auguri:latest`, port `8080`, volume `/data`, env `IMMICH_URL`).

Not affiliated with the Immich project. License: MIT.
