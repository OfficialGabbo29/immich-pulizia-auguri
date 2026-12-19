# 🧹 Immich – Pulizia immagini di auguri

Container con una pagina web dove **ogni utente Immich** accede con il proprio account e
attiva/disattiva la pulizia automatica di **immagini, GIF e video** di *buongiorno, buonanotte*
e auguri delle festività (riconosciuti leggendo il testo con OCR).

- **Immagini**: legge il testo dell'anteprima.
- **GIF animate**: legge fino a 8 fotogrammi distribuiti lungo l'animazione.
- **Video**: legge 8 fotogrammi distribuiti lungo il video, solo per i video brevi
  (fino a 120 secondi, modificabile con `MAX_VIDEO_SECONDS`). I video lunghi sono quasi sempre
  personali e non vengono nemmeno scaricati. Le "GIF" di WhatsApp in Immich sono video MP4,
  quindi rientrano qui.

## Installazione su Unraid

### 1. Copia i file sul server
Crea la cartella `/mnt/user/appdata/immich-pulizia-auguri/src` e mettici dentro
`app.py` e `Dockerfile` (dalla condivisione di rete `appdata` oppure con `nano` dal terminale).

### 2. Crea l'immagine (terminale di Unraid, icona `>_` in alto a destra)
```bash
cd /mnt/user/appdata/immich-pulizia-auguri/src
docker build -t immich-pulizia-auguri .
```
Se il progetto è su GitHub, i punti 1 e 2 diventano un solo comando:
```bash
docker build -t immich-pulizia-auguri https://github.com/UTENTE/immich-pulizia-auguri.git
```

### 3. Avvia il container
**Docker → Add Container** e compila:

| Campo | Valore |
|---|---|
| Name | `immich-pulizia-auguri` |
| Repository | `immich-pulizia-auguri` |
| Network Type | `bridge` |
| Port (Container 8080) | Host `8095` |
| Path (Container `/data`) | `/mnt/user/appdata/immich-pulizia-auguri/data` |
| Variable `IMMICH_URL` | `http://IP-DEL-SERVER:2283` |
| Variable `INTERVAL_HOURS` | `6` (ogni quante ore gira) |
| Variable `MAX_VIDEO_SECONDS` | `120` (facoltativa: durata massima dei video da controllare) |

Usa "Add another Path, Port, Variable..." per aggiungere le righe.

Oppure dal terminale, con lo stesso risultato:
```bash
docker run -d --name immich-pulizia-auguri --restart unless-stopped \
  -p 8095:8080 \
  -e IMMICH_URL=http://192.168.1.10:2283 \
  -e INTERVAL_HOURS=6 \
  -v /mnt/user/appdata/immich-pulizia-auguri/data:/data \
  immich-pulizia-auguri
```

### 4. Uso
Ogni utente apre `http://IP-DEL-SERVER:8095`, accede con email e password di Immich
(la password non viene salvata: si crea una chiave API "Pulizia auguri" nel suo account),
poi spunta **Pulizia automatica attiva** e sceglie:
- **Album di controllo** (consigliato all'inizio) oppure **Cestino di Immich**
- **Controlla anche i video** sì/no
- **Solo WhatsApp** sì/no
- parole aggiuntive e livello di prudenza

Ognuno vede e pulisce **solo le proprie foto**. "Rimuovi il mio account" disattiva tutto.

### Aggiornare dopo una modifica ad app.py
```bash
cd /mnt/user/appdata/immich-pulizia-auguri/src && docker build -t immich-pulizia-auguri .
docker rm -f immich-pulizia-auguri
# poi rilancia il comando "docker run" del punto 3 (le impostazioni sono in /data, non si perdono)
```
