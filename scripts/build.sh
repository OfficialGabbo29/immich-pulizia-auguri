#!/usr/bin/env bash
# =====================================================================
# IMMAGINE DOCKER COSTRUITA SUL SERVER DI BUILD (quello della nonna), un solo comando:
#   bash /mnt/user/Software/Immich_Pulizia_Auguri/build.sh
# Ogni volta:
#   1. lo script si aggiorna da solo da GitHub;
#   2. sul server di build scarica l'ultima versione del codice e costruisce l'immagine;
#   3. la carica su ghcr.io/officialgabbo29/immich-pulizia-auguri (:latest e :sha-xxxxxxx).
# Poi su Unraid: Docker → Check for Updates → Apply Update su immich-pulizia-auguri.
#
# Collegamento al server di build: lo stesso di Personal Finance
# (/mnt/user/Software/Personal_Finance/remoto/, impostato con «pf-apk.sh remoto imposta …»).
# Se non c'è, o con IPA_QUI=1, l'immagine si costruisce su questo server.
# Token GitHub (classic, permessi repo + write:packages): lo stesso di pf-server.sh,
# oppure firma/github-token accanto a questo script.
# Ctrl+C smette solo di guardare il registro: la costruzione va avanti.
# =====================================================================
main() {
  set -euo pipefail
  local BASE=${IPA_DIR:-$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)}
  local REPO=OfficialGabbo29/immich-pulizia-auguri GH_USER=OfficialGabbo29
  local IMAGE=ghcr.io/officialgabbo29/immich-pulizia-auguri
  local PF=${IPA_PF_DIR:-/mnt/user/Software/Personal_Finance}
  local RD=${IPA_REMOTO:-$PF/remoto}
  local ME; ME=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/$(basename "${BASH_SOURCE[0]}")
  mkdir -p "$BASE/firma" "$BASE/log"; chmod 700 "$BASE/firma"

  # 1. Si aggiorna da solo (una volta per esecuzione).
  if [ -z "${IPA_AGGIORNATO:-}" ]; then
    local NEW="$BASE/.build.sh.nuovo"
    if curl -fsSL --max-time 30 "https://raw.githubusercontent.com/$REPO/main/scripts/build.sh" -o "$NEW" 2>/dev/null \
      && bash -n "$NEW" && ! cmp -s "$NEW" "$ME"; then
      cat "$NEW" > "$ME"; rm -f "$NEW"
      echo "▸ Script aggiornato all'ultima versione."
      IPA_AGGIORNATO=1 exec bash "$ME" "$@"
    fi
    rm -f "$NEW"
  fi

  # 2. Token GitHub per caricare l'immagine su ghcr.io.
  local TF="$BASE/firma/github-token"
  [ -s "$TF" ] || { [ -s "$PF/pf-server/firma/github-token" ] && TF="$PF/pf-server/firma/github-token"; }
  if [ ! -s "$TF" ]; then
    TF="$BASE/firma/github-token"
    [ -t 0 ] || { echo "✗ Manca il token GitHub ($TF)."; exit 1; }
    echo "Serve un token GitHub per caricare l'immagine su ghcr.io."
    echo "GitHub → Settings → Developer settings → Personal access tokens → Tokens (classic): spunta repo e write:packages"
    local T; read -rsp "Incolla il token e premi Invio: " T; echo
    [ ${#T} -ge 20 ] || { echo "✗ Token troppo corto: l'incolla non ha funzionato."; exit 1; }
    printf '%s' "$T" > "$TF"; chmod 600 "$TF"
  fi
  local TOKEN; TOKEN=$(cat "$TF")

  # 3. Dove si costruisce: sul server di build, se il collegamento c'è.
  local -a SH
  local DOVE RB
  if [ -z "${IPA_QUI:-}" ] && [ -s "$RD/indirizzo" ] && [ -s "$RD/chiave" ]; then
    local R_HOST R_PORTA=22 R_UTENTE=root R_DIR=/mnt/user/Software/Personal_Finance
    # shellcheck disable=SC1091
    . "$RD/indirizzo"
    SH=(ssh -i "$RD/chiave" -p "$R_PORTA" -o UserKnownHostsFile="$RD/known_hosts" -o StrictHostKeyChecking=accept-new
        -o IdentitiesOnly=yes -o ServerAliveInterval=30 -o ServerAliveCountMax=6 -o ConnectTimeout=20 -o BatchMode=yes
        -o LogLevel=ERROR "$R_UTENTE@$R_HOST")
    RB="$(dirname "$R_DIR")/Immich_Pulizia_Auguri"
    DOVE="sul server di build $R_HOST"
    "${SH[@]}" true || { echo "✗ Il server di build $R_HOST non risponde. Per costruire qui, una volta: IPA_QUI=1 bash $ME"; exit 1; }
  else
    SH=(bash -c)
    RB="$BASE"
    DOVE="su questo server"
  fi
  echo "▸ La costruzione gira $DOVE"

  # Una costruzione alla volta.
  # shellcheck disable=SC2016
  if "${SH[@]}" "[ -s '$RB/log/build.pid' ] && kill -0 \$(cat '$RB/log/build.pid') 2>/dev/null"; then
    echo "✗ C'è già una costruzione in corso $DOVE: aspetta che finisca."; exit 1
  fi
  "${SH[@]}" "mkdir -p '$RB/log'"
  echo "▸ Accesso a ghcr.io"
  printf '%s' "$TOKEN" | "${SH[@]}" "docker login ghcr.io -u '$GH_USER' --password-stdin > /dev/null" \
    || { echo "✗ Accesso a ghcr.io non riuscito: controlla il token (repo + write:packages)."; exit 1; }

  # 4. Il lavoro vero, scritto in un file e avviato staccato: continua anche se la connessione cade.
  local ID; ID=$(date +%Y-%m-%d_%H-%M-%S)
  local LOG="$RB/log/build-$ID.log" FINE="$RB/log/build-$ID.fine"
  "${SH[@]}" "cat > '$RB/lavoro.sh'" <<LAVORO
set -euo pipefail
cd '$RB'
echo "▸ Scarico l'ultima versione del codice"
SHA=\$(curl -fsSL -H 'Accept: application/vnd.github.sha' https://api.github.com/repos/$REPO/commits/main | cut -c1-7)
rm -rf codice && mkdir codice
curl -fsSL https://codeload.github.com/$REPO/tar.gz/main | tar -xz -C codice --strip-components=1
echo "  Versione: main-\$SHA"
echo "▸ Costruisco l'immagine"
docker build --pull --build-arg APP_VERSION="main-\$SHA" -t '$IMAGE:latest' -t "$IMAGE:sha-\$SHA" codice
echo "▸ Carico l'immagine su ghcr.io"
for I in '$IMAGE:latest' "$IMAGE:sha-\$SHA"; do
  for N in 1 2 3 4 5; do
    if OUT=\$(docker push -q "\$I" 2>&1); then echo "  ✓ \$I"; break; fi
    [ "\$N" = 5 ] && { echo "  ✗ \$I: \$OUT"; exit 1; }
    echo "  … riprovo tra \$((N * 10)) secondi (\$N/5)"; sleep \$((N * 10))
  done
done
docker image prune -f > /dev/null 2>&1 || true
ls -t log/build-*.log 2>/dev/null | tail -n +11 | xargs -r rm -f
echo
echo "✓ Fatto: versione main-\$SHA pronta su ghcr.io."
LAVORO
  # shellcheck disable=SC2016
  "${SH[@]}" "cd '$RB' && nohup setsid bash -c 'bash lavoro.sh > $LOG 2>&1 < /dev/null; echo \$? > $FINE' > /dev/null 2>&1 < /dev/null & echo \$! > '$RB/log/build.pid'"
  echo "  Registro: $LOG"
  echo "  (Ctrl+C smette solo di guardare: la costruzione va avanti)"
  echo

  # 5. Registro in diretta; se la connessione cade si riattacca dalla riga giusta.
  local N=0 TENT=0 RIGA
  while :; do
    # shellcheck disable=SC2016
    while IFS= read -r RIGA; do printf '%s\n' "$RIGA"; N=$((N + 1)); done < <("${SH[@]}" "tail -n +$((N + 1)) -F '$LOG' 2>/dev/null & T=\$!; while [ ! -f '$FINE' ]; do sleep 3; done; sleep 2; kill \$T" 2>/dev/null)
    if "${SH[@]}" "[ -f '$FINE' ]" 2>/dev/null; then break; fi
    TENT=$((TENT + 1))
    [ "$TENT" -le 240 ] || { echo "✗ Persa la connessione per più di 2 ore: la costruzione forse continua, rilancia più tardi."; exit 1; }
    echo "  … connessione interrotta, riprovo tra 30 secondi ($TENT)"; sleep 30
  done
  local RC; RC=$("${SH[@]}" "cat '$FINE'; rm -f '$FINE' '$RB/log/build.pid'" | tr -dc '0-9'); RC=${RC:-1}
  if [ "$RC" = 0 ]; then
    echo "  Ora su Unraid: Docker → Check for Updates → Apply Update su immich-pulizia-auguri."
    echo "  Se dice \"up-to-date\": Advanced View → Force Update."
  else
    echo "✗ Costruzione non riuscita (codice $RC): guarda il registro qui sopra."
  fi
  return "$RC"
}
main "$@"; exit $?
