#!/usr/bin/env python3
"""
Immich Pulizia Auguri
Pagina web in cui ogni utente Immich attiva/disattiva la pulizia automatica delle
immagini, GIF e video di buongiorno, buonanotte e auguri delle festività
(riconosciuti leggendo il testo con OCR).
"""
import io, json, os, re, secrets, subprocess, sys, tempfile, threading, time, traceback
from datetime import datetime
import requests
from flask import Flask, request, session, redirect, render_template_string, flash

# L'OCR di serie usa tutti i processori per ogni immagine: con più scansioni insieme
# si intralciano e tutto diventa lentissimo. Pochi processori per OCR è molto più veloce.
OCR_THREADS = max(1, int(os.environ.get("OCR_THREADS", "2")))
IMMICH_URL = os.environ.get("IMMICH_URL", "http://immich:2283").rstrip("/")
DATA = os.environ.get("DATA_DIR", "/data")
INTERVAL_H = float(os.environ.get("INTERVAL_HOURS", "6"))
ALBUM = os.environ.get("ALBUM_NAME", "🗑️ Da eliminare - Auguri")
KEEP_ALBUM = os.environ.get("KEEP_ALBUM_NAME", "✋ Non eliminare")
PERMISSIONS = ["asset.read", "asset.view", "asset.download", "asset.delete",
               "album.read", "album.create", "albumAsset.create", "user.read"]
PERM_V = 2   # da aumentare quando cambiano i PERMISSIONS: al prossimo accesso si crea una chiave nuova

KEYWORDS = [
    "buongiorno", "buon giorno", "buonanotte", "buona notte", "buona giornata",
    "buona serata", "buon pomeriggio", "buon risveglio", "sogni d'oro",
    "buon weekend", "buon fine settimana", "buona domenica", "buon lunedi",
    "buon martedi", "buon mercoledi", "buon giovedi", "buon venerdi", "buon sabato",
    "felice giornata", "serena giornata", "serena notte", "dolce notte",
    "buon inizio settimana", "buona settimana",
    "buon natale", "buone feste", "buon anno", "felice anno nuovo", "buona pasqua",
    "buona pasquetta", "buon ferragosto", "buona befana", "buon san valentino",
    "festa della donna", "festa della mamma", "festa del papa", "buon onomastico",
    "buon halloween", "buon carnevale", "buona festa", "tanti auguri", "auguri di",
    "felice natale", "santo natale", "buona vigilia", "buon capodanno",
]

os.makedirs(os.path.join(DATA, "state"), exist_ok=True)
USERS_FILE = os.path.join(DATA, "users.json")
LOCK = threading.Lock()          # protegge users.json
MAX_SCANS = max(1, int(os.environ.get("MAX_SCANS", "2")))
SCANS = threading.BoundedSemaphore(MAX_SCANS)   # quante scansioni insieme (l'OCR è pesante)
RUNNING = set()

# ---------------------------------------------------------------- utilità
def compact(s):
    s = s.lower()
    for a, b in (("à","a"),("è","e"),("é","e"),("ì","i"),("ò","o"),("ù","u"),("’","'")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z]", "", s)

def ocrfix(c):
    """Errori tipici dell'OCR: «rn» letto come «m» (Buongiomo)."""
    return c.replace("rn", "m")

def words(s):
    """Testo in parole semplici: minuscole, senza accenti né punteggiatura."""
    s = s.lower()
    for a, b in (("à","a"),("è","e"),("é","e"),("ì","i"),("ò","o"),("ù","u")):
        s = s.replace(a, b)
    return re.sub(r"[^a-z]+", " ", s).split()

def extra_ok(k):
    """Parole aggiuntive troppo generiche (es. «anno», «buon») prenderebbero anche foto vere."""
    w = words(k)
    return len(w) >= 2 or (len(w) == 1 and len(w[0]) >= 7)

FUZZY_MIN_LEN = 10   # parole di serie lunghe almeno così: tollerano una lettera sbagliata o persa
FUZZY_SCORE = 90

def build_matchers(extra):
    """Parole di serie: cercate anche senza spazi (l'OCR spesso li sbaglia) e con una lettera di
    tolleranza («Suonanotte» vale come «Buonanotte»).
    Parole aggiuntive: solo come parole intere, così «anno» non trova «hanno»."""
    m, seen = [], set()
    for k in KEYWORDS:                 # «buonanotte» e «buona notte» contano come una parola sola
        if compact(k) not in seen:
            seen.add(compact(k))
            m.append((k, ocrfix(compact(k)), None))
    for k in extra:
        if extra_ok(k):
            rx = re.compile(r"(?<![a-z])" + r" ?".join(map(re.escape, words(k))) + r"(?![a-z])")
            m.append((k.strip(), None, rx))
    return m

def load_users():
    with LOCK:
        if os.path.exists(USERS_FILE):
            return json.load(open(USERS_FILE))
        return {}

def save_user(uid, data):
    with LOCK:
        users = json.load(open(USERS_FILE)) if os.path.exists(USERS_FILE) else {}
        if data is None:
            users.pop(uid, None)
        else:
            users[uid] = {**users.get(uid, {}), **data}
        tmp = USERS_FILE + ".tmp"
        json.dump(users, open(tmp, "w"), indent=2, ensure_ascii=False)
        os.replace(tmp, USERS_FILE)

def state_path(uid):
    return os.path.join(DATA, "state", f"{uid}.json")

def immich(method, path, key=None, token=None, **kw):
    h = {"Accept": "application/json"}
    if key: h["x-api-key"] = key
    if token: h["Authorization"] = f"Bearer {token}"
    r = requests.request(method, f"{IMMICH_URL}/api{path}", headers=h, timeout=60, **kw)
    r.raise_for_status()
    if r.content and "json" in r.headers.get("content-type", ""):
        return r.json()
    return r.content

# ---------------------------------------------------------------- motore
MAX_VIDEO_S = float(os.environ.get("MAX_VIDEO_SECONDS", "120"))
FRAMES = int(os.environ.get("FRAMES_PER_VIDEO", "8"))

_OCR = threading.local()

def ocr_engine():
    # PP-OCR (lo stesso tipo di OCR di Immich): legge anche le scritte decorative in corsivo.
    if not hasattr(_OCR, "e"):
        from rapidocr import RapidOCR
        _OCR.e = RapidOCR(params={"Global.log_level": "error",
                                  "EngineConfig.onnxruntime.intra_op_num_threads": OCR_THREADS,
                                  "EngineConfig.onnxruntime.inter_op_num_threads": 1})
    return _OCR.e

def ocr_img(img):
    import numpy as np
    img = img.convert("RGB")
    if max(img.size) > 1600:
        f = 1600 / max(img.size)
        img = img.resize((int(img.width * f), int(img.height * f)))
    r = ocr_engine()(np.array(img)[:, :, ::-1])   # RapidOCR vuole BGR, come OpenCV
    return "\n".join(r.txts or ())

IMMICH_OCR = {"ok": True}   # diventa False se questo Immich non ha l'OCR (versioni prima della 2.2)

def immich_ocr(key, asset_id):
    """Testo già letto da Immich (se ha l'OCR attivo): non costa niente."""
    if not IMMICH_OCR["ok"]:
        return ""
    try:
        return "\n".join(b.get("text", "") for b in immich("GET", f"/assets/{asset_id}/ocr", key=key) or [])
    except requests.HTTPError as e:
        if e.response is not None and e.response.status_code == 404 and "/ocr" in (e.response.url or ""):
            IMMICH_OCR["ok"] = False
        return ""
    except Exception:
        return ""

def seconds(d):
    try:
        h, m, s = (d or "0:0:0").split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)
    except ValueError:
        return 0

NEEDS_RELOGIN = set()   # chiavi API a cui manca un permesso

def frames(key, a):
    """Restituisce i fotogrammi da leggere, uno alla volta."""
    from PIL import Image, ImageSequence
    name = (a.get("originalFileName") or "").lower()
    mime = a.get("originalMimeType") or ""
    if a.get("type") == "VIDEO":
        dur = seconds(a.get("duration"))
        if dur > MAX_VIDEO_S:
            return            # video lunghi = video personali, non li tocco
        n = max(1, FRAMES)
        times = [dur * (i + 0.5) / n for i in range(n)] if dur else [0, 1, 2, 4, 6, 9]
        got = 0
        # «playback» basta il permesso asset.view; «original» serve asset.download
        for path in ("video/playback", "original"):
            url = f"{IMMICH_URL}/api/assets/{a['id']}/{path}"
            with tempfile.TemporaryDirectory() as td:
                for i, t in enumerate(times):
                    out = os.path.join(td, f"{i}.jpg")
                    subprocess.run(["ffmpeg", "-loglevel", "error", "-y",
                                    "-headers", f"x-api-key: {key}\r\n",
                                    "-ss", f"{t:.2f}", "-i", url, "-frames:v", "1", out],
                                   timeout=120, check=False, capture_output=True)
                    if os.path.exists(out):
                        got += 1
                        yield Image.open(out)
            if got:
                return
        # nessun fotogramma: almeno l'anteprima del video
        raw = immich("GET", f"/assets/{a['id']}/thumbnail", key=key, params={"size": "preview"})
        yield Image.open(io.BytesIO(raw))
        return
    if mime in ("image/gif", "image/webp") or name.endswith((".gif", ".webp")):
        try:
            raw = immich("GET", f"/assets/{a['id']}/original", key=key)
        except requests.HTTPError as e:
            if e.response is None or e.response.status_code != 403:
                raise
            # chiave senza asset.download (creata da una versione vecchia): uso l'anteprima
            NEEDS_RELOGIN.add(key)
            raw = immich("GET", f"/assets/{a['id']}/thumbnail", key=key, params={"size": "preview"})
            yield Image.open(io.BytesIO(raw))
            return
        img = Image.open(io.BytesIO(raw))
        total = getattr(img, "n_frames", 1)
        if total > 1:
            step = max(1, total // FRAMES)
            for i, f in enumerate(ImageSequence.Iterator(img)):
                if i % step == 0:
                    yield f.convert("RGB")
            return
        yield img.convert("RGB")
        return
    raw = immich("GET", f"/assets/{a['id']}/thumbnail", key=key, params={"size": "preview"})
    yield Image.open(io.BytesIO(raw))

def match_text(txt, matchers):
    from rapidfuzz import fuzz
    c, spaced = ocrfix(compact(txt)), " ".join(words(txt))
    hits = set()
    for name, comp, rx in matchers:
        if comp:
            if comp in c or (len(comp) >= FUZZY_MIN_LEN and len(c) >= len(comp) - 1
                             and fuzz.partial_ratio(comp, c) >= FUZZY_SCORE):
                hits.add(name)
        elif rx.search(spaced):
            hits.add(name)
    return hits

def analyze(key, a, matchers, min_hits):
    hits = match_text(immich_ocr(key, a["id"]), matchers)
    if len(hits) >= min_hits:
        return sorted(hits)
    for img in frames(key, a):
        hits |= match_text(ocr_img(img), matchers)
        if len(hits) >= min_hits:
            break     # trovato: inutile leggere gli altri fotogrammi
    return sorted(hits)

STOP_REQ = set() # utenti che hanno chiesto di fermare la scansione
PROGRESS = {}    # uid -> stato della scansione in corso, mostrato nella pagina
BATCH = 10       # ogni quanti file trovati applico l'azione (album o cestino)

def scan_user(uid):
    u = load_users().get(uid)
    if not u or uid in RUNNING:
        return
    RUNNING.add(uid)
    PROGRESS[uid] = {"phase": f"In coda: stanno già girando {MAX_SCANS} scansioni di altri utenti, "
                              "parte appena una finisce…",
                     "analyzed": 0, "total": None, "found": 0, "moved": 0,
                     "current": "", "started": now()}
    try:
        with SCANS:
            _scan(uid, u)
    except Exception as e:
        traceback.print_exc()
        save_user(uid, {"last_run": now(), "last_result": f"Errore: {e}"})
    finally:
        RUNNING.discard(uid)
        STOP_REQ.discard(uid)
        PROGRESS.pop(uid, None)

def count_assets(key, body):
    """Quanti file corrispondono alla ricerca (None se Immich non lo dice)."""
    try:
        return int(immich("POST", "/search/statistics", key=key, json=body)["total"])
    except Exception:
        pass
    try:
        st = immich("GET", "/assets/statistics", key=key)
        return int(st["images"] if body.get("type") == "IMAGE" else st["videos"])
    except Exception:
        return None

def protected_ids(key, u):
    """File da non toccare mai: album «Non eliminare» (creato se manca) e, se scelto, i file nei propri album.
    I preferiti si riconoscono direttamente dal file (isFavorite)."""
    albums = immich("GET", "/albums", key=key)
    if not any(a["albumName"] == KEEP_ALBUM for a in albums):
        try:
            albums.append(immich("POST", "/albums", key=key, json={"albumName": KEEP_ALBUM,
                          "description": "Le foto in questo album non vengono mai spostate dalla pulizia auguri."}))
        except requests.HTTPError:
            pass
    ids = set()
    for a in albums:
        if a["albumName"] == ALBUM:
            continue                         # l'album di controllo non protegge
        if a["albumName"] == KEEP_ALBUM or u.get("keep_albums", True):
            try:
                ids.update(x["id"] for x in immich("GET", f"/albums/{a['id']}", key=key).get("assets", []))
            except requests.HTTPError:
                pass
    return ids

def is_protected(a, keep, u):
    return a["id"] in keep or (u.get("keep_favorites", True) and a.get("isFavorite"))

class Mover:
    """Sposta subito, a gruppi, i file trovati: niente resta in sospeso a fine scansione."""
    def __init__(self, key, mode):
        self.key, self.mode, self.album_id, self.pending, self.moved = key, mode, None, [], 0

    def add(self, asset_id):
        self.pending.append(asset_id)
        if len(self.pending) >= BATCH:
            self.flush()

    def flush(self):
        if not self.pending:
            return
        if self.mode == "trash":
            immich("DELETE", "/assets", key=self.key, json={"ids": self.pending, "force": False})
        else:
            if not self.album_id:
                self.album_id = next((a["id"] for a in immich("GET", "/albums", key=self.key)
                                      if a["albumName"] == ALBUM), None) \
                    or immich("POST", "/albums", key=self.key, json={"albumName": ALBUM})["id"]
            immich("PUT", f"/albums/{self.album_id}/assets", key=self.key,
                   json={"ids": self.pending})
        self.moved += len(self.pending)
        self.pending = []

def _scan(uid, u):
    key = u["api_key"]
    matchers = build_matchers(u.get("extra_keywords", []))
    sp = state_path(uid)
    done = set(json.load(open(sp))) if os.path.exists(sp) else set()
    base = {"withDeleted": False}
    if u.get("only_whatsapp"):
        base["originalFileName"] = "-WA"
    types = ["IMAGE"] + (["VIDEO"] if u.get("include_videos", True) else [])
    min_hits = int(u.get("min_hits", 1))
    mover = Mover(key, u.get("mode", "review"))
    pr = PROGRESS[uid]
    pr["phase"] = "Leggo le foto da non toccare…"
    keep = protected_ids(key, u)
    skipped = 0
    pr["phase"] = "Conto i file…"
    totals = [count_assets(key, {**base, "type": t}) for t in types]
    if all(t is not None for t in totals):
        pr["total"] = max(0, sum(totals) - len(done))
    pr["phase"] = "Scansione in corso"
    analyzed, log, stop = 0, [], False

    def checkpoint():
        # prima sposto i file trovati, poi segno come controllati: se il container
        # si ferma a metà, nessun file trovato va perso
        mover.flush()
        pr["moved"] = mover.moved
        json.dump(sorted(done), open(sp, "w"))
        save_user(uid, {"last_found": (log[::-1] + u.get("last_found", []))[:30]})

    for typ in types:
        body = {**base, "type": typ, "page": 1, "size": 500}
        while not stop:
            res = immich("POST", "/search/metadata", key=key, json=body)["assets"]
            for a in res["items"]:
                if a["id"] in done:
                    continue
                if is_protected(a, keep, u):
                    skipped += 1             # non segnata come controllata: se la togli dall'album, viene ripresa
                    continue
                # l'utente può averla disattivata nel frattempo
                if uid in STOP_REQ or (analyzed % 20 == 0 and
                                       not load_users().get(uid, {}).get("enabled")):
                    stop = True
                    break
                pr["current"] = a["originalFileName"]
                try:
                    hits = analyze(key, a, matchers, min_hits)
                except Exception as e:
                    print(f"[{u.get('name')}] {a['originalFileName']}: {e}", file=sys.stderr)
                    continue
                analyzed += 1
                pr["analyzed"] = analyzed
                done.add(a["id"])
                if len(hits) >= min_hits:
                    log.append(f"{a['originalFileName']} → {', '.join(hits)}")
                    pr["found"] = len(log)
                    mover.add(a["id"])
                    pr["moved"] = mover.moved
                if analyzed % 50 == 0:
                    if analyzed % 500 == 0:
                        keep = protected_ids(key, u)   # scansioni lunghe: rileggo gli album ogni tanto
                    checkpoint()
                    tot = f"/{pr['total']}" if pr["total"] else ""
                    print(f"[{u.get('name')}] {analyzed}{tot} analizzati, {len(log)} trovati")
            if not res.get("nextPage"):
                break
            body["page"] = int(res["nextPage"])
    checkpoint()

    dest = "spostati nel cestino" if mover.mode == "trash" else f"aggiunti all'album «{ALBUM}»"
    if analyzed == 0 and u.get("last_result"):
        save_user(uid, {"last_run": now()})   # niente di nuovo: tengo l'ultimo risultato utile
        return
    save_user(uid, {"last_run": now(),
                    "last_result": f"Analizzati {analyzed} nuovi file, {len(log)} {dest}."
                                   + (f" {skipped} protetti e saltati." if skipped else "")
                                   + (" (interrotta)" if stop else "")})
    print(f"[{u.get('name')}] finito: analizzati {analyzed}, trovati {len(log)}")

def now():
    return datetime.now().strftime("%d/%m/%Y %H:%M")

def scheduler():
    time.sleep(30)
    while True:
        for uid, u in load_users().items():
            if u.get("enabled"):
                scan_user(uid)
        time.sleep(INTERVAL_H * 3600)

# ---------------------------------------------------------------- web
app = Flask(__name__)
sk = os.path.join(DATA, "secret.key")
if not os.path.exists(sk):
    open(sk, "w").write(secrets.token_hex(32))
app.secret_key = open(sk).read().strip()
app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True)

PAGE = """<!doctype html><html lang="it"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Pulizia auguri · Immich</title><style>
body{font-family:system-ui,sans-serif;background:#f4f5fb;color:#222;margin:0;padding:24px}
.c{max-width:560px;margin:auto;background:#fff;border-radius:14px;padding:28px;box-shadow:0 2px 12px #0001}
h1{font-size:1.3rem;margin-top:0;color:#4250af}label{display:block;margin:14px 0 4px;font-weight:600}
input[type=text],input[type=email],input[type=password],input[type=number],select{width:100%;padding:9px;border:1px solid #ccd;border-radius:8px;box-sizing:border-box}
button{background:#4250af;color:#fff;border:0;padding:10px 18px;border-radius:8px;cursor:pointer;margin-top:16px}
button.sec{background:#e4e6f3;color:#333}button.red{background:#c0392b}
.row{display:flex;gap:8px;flex-wrap:wrap}.msg{background:#fff4d6;padding:10px;border-radius:8px;margin-bottom:12px}
.sw{display:flex;align-items:center;gap:10px;font-weight:600;margin-top:14px}.sw input{width:20px;height:20px}
small{color:#666;font-weight:400}
.keep{border:1px solid #dde;border-radius:10px;margin-top:16px;padding:4px 14px 12px}.keep legend{font-weight:600;padding:0 6px}
.prog{background:#eef0fb;border-radius:10px;padding:14px;margin-top:18px;font-size:.9rem}
.bar{background:#d6daf2;border-radius:6px;height:12px;margin:8px 0;overflow:hidden}
.bar div{background:#4250af;height:100%;width:5%;transition:width .5s}
.cur{color:#666;font-size:.8rem;margin-top:4px;word-break:break-all}ul{font-size:.85rem;color:#444;padding-left:18px}hr{border:0;border-top:1px solid #eee;margin:22px 0}
</style></head><body><div class="c">
<h1>🧹 Pulizia immagini di auguri</h1>
{% for m in get_flashed_messages() %}<div class="msg">{{m}}</div>{% endfor %}
{% if not u %}
<p>Accedi con il tuo account Immich per attivare la pulizia automatica delle immagini di
<i>buongiorno, buonanotte</i> e degli auguri delle festività.</p>
<form method="post" action="/login">
<label>Email</label><input type="email" name="email" required>
<label>Password</label><input type="password" name="password" required>
<button>Accedi</button></form>
<hr><details><summary>Accedi con una chiave API (per account OAuth)</summary>
<form method="post" action="/login-key"><label>Chiave API <small>(Immich → Impostazioni account → Chiavi API)</small></label>
<input type="password" name="key" required><button>Accedi</button></form></details>
{% else %}
<p>Ciao <b>{{u.name}}</b> 👋</p>
{% if relogin %}<div class="msg">⚠️ Alla tua chiave API manca il permesso <b>asset.download</b>, che serve per leggere GIF e video.
{% if u.api_key_id %}Premi <b>Esci</b> e rientra con email e password: la chiave si aggiorna da sola.
Poi premi <b>Rianalizza tutto</b>, così i video e le GIF già saltati vengono controllati di nuovo.
{% else %}In Immich aggiungi il permesso <b>asset.download</b> alla tua chiave, poi premi <b>Rianalizza tutto</b>.{% endif %}</div>{% endif %}
<form method="post" action="/save">
<label class="sw"><input type="checkbox" name="enabled" {{'checked' if u.enabled}}> Pulizia automatica attiva</label>
<label>Cosa fare con le immagini trovate</label>
<select name="mode">
<option value="review" {{'selected' if u.mode!='trash'}}>Metterle nell'album «{{album}}» (le controllo io)</option>
<option value="trash" {{'selected' if u.mode=='trash'}}>Spostarle nel cestino di Immich</option></select>
<label class="sw"><input type="checkbox" name="include_videos" {{'checked' if u.include_videos != False}}> Controlla anche i video <small>(solo quelli brevi, fino a {{maxv}} s)</small></label>
<label class="sw"><input type="checkbox" name="only_whatsapp" {{'checked' if u.only_whatsapp}}> Solo immagini arrivate da WhatsApp <small>(più veloce, meno rischi)</small></label>
<fieldset class="keep"><legend>✋ Foto da non toccare mai</legend>
<label class="sw"><input type="checkbox" name="keep_favorites" {{'checked' if u.keep_favorites != False}}> Le foto nei <b>preferiti</b> ❤️</label>
<label class="sw"><input type="checkbox" name="keep_albums" {{'checked' if u.keep_albums != False}}> Le foto che ho messo in un <b>mio album</b></label>
<small>Sempre protette: le foto nell'album <b>«{{keep_album}}»</b> (lo trovi in Immich: mettici quello che vuoi salvare).
Una foto rimessa a posto dal cestino o tolta dall'album di controllo non viene più toccata.</small></fieldset>
<label>Parole aggiuntive <small>(separate da virgola; frasi intere, es. «buon compleanno». Buongiorno, buonanotte, Natale, Pasqua, buon anno… ci sono già)</small></label>
<input type="text" name="extra" value="{{', '.join(u.extra_keywords or [])}}" placeholder="es. buon compleanno, un abbraccio">
<label>Parole minime per immagine <small>(2 = più prudente)</small></label>
<input type="number" name="min_hits" min="1" max="5" value="{{u.min_hits or 1}}">
<button>Salva</button></form>
<div class="row">
{% if running %}<form method="post" action="/stop"><button class="red">■ Ferma la scansione</button></form>
{% else %}<form method="post" action="/run"><button class="sec">▶ Esegui ora</button></form>{% endif %}
<form method="post" action="/reset" onsubmit="return confirm('Rianalizzare tutte le immagini da capo?')"><button class="sec">↺ Rianalizza tutto</button></form>
</div>
{% if running %}<div id="prog" class="prog">
<b id="p-phase">Scansione in corso</b>
<div class="bar"><div id="p-bar"></div></div>
<div id="p-text">…</div><div id="p-cur" class="cur"></div></div>
<script>
async function upd(){
  try{
    const r=await fetch('/status'); const p=await r.json();
    if(!p.running){location.reload();return}
    document.getElementById('p-phase').textContent=p.phase;
    const pct=p.total?Math.min(100,Math.round(p.analyzed*100/p.total)):null;
    document.getElementById('p-bar').style.width=(pct??5)+'%';
    document.getElementById('p-text').textContent=
      'Analizzati '+p.analyzed+(p.total?' di circa '+p.total+' ('+pct+'%)':'')+
      ' · trovati '+p.found+' · già spostati '+p.moved+' · iniziata il '+p.started;
    document.getElementById('p-cur').textContent=p.current?('Ora: '+p.current):'';
  }catch(e){}
  setTimeout(upd,3000);
}
upd();
</script>{% endif %}
<hr><b>Ultima esecuzione:</b> {{u.last_run or 'mai'}}<br>{{u.last_result or ''}}
{% if u.last_found %}<ul>{% for f in u.last_found %}<li>{{f}}</li>{% endfor %}</ul>{% endif %}
<hr><div class="row"><form method="post" action="/logout"><button class="sec">Esci</button></form>
<form method="post" action="/forget" onsubmit="return confirm('Rimuovere il tuo account dalla pulizia?')"><button class="red">Rimuovi il mio account</button></form></div>
<p><small>La scansione automatica gira ogni {{interval}} ore · versione {{version}}</small></p>
{% endif %}</div></body></html>"""

class D(dict):
    __getattr__ = dict.get

@app.get("/")
def index():
    uid = session.get("uid")
    u = load_users().get(uid) if uid else None
    if uid and not u:
        session.clear()
    relogin = bool(u) and ((u.get("perm_v", 1) < PERM_V and u.get("api_key_id"))
                           or u.get("api_key") in NEEDS_RELOGIN)
    return render_template_string(PAGE, u=D(u) if u else None, album=ALBUM, relogin=relogin, keep_album=KEEP_ALBUM, version=os.environ.get("APP_VERSION", "dev"),
                                  running=uid in RUNNING, interval=f"{INTERVAL_H:g}", maxv=f"{MAX_VIDEO_S:g}")

def register(me, key, key_id=None, perm_v=1):
    uid = me["id"]
    existing = load_users().get(uid, {})
    save_user(uid, {"name": me.get("name") or me.get("email"), "email": me.get("email"),
                    "api_key": key, "api_key_id": key_id, "perm_v": perm_v,
                    "enabled": existing.get("enabled", False),
                    "mode": existing.get("mode", "review"),
                    "only_whatsapp": existing.get("only_whatsapp", False)})
    session["uid"] = uid

@app.post("/login")
def login():
    try:
        r = immich("POST", "/auth/login", json={"email": request.form["email"],
                                                "password": request.form["password"]})
    except requests.HTTPError:
        flash("Email o password errate.")
        return redirect("/")
    tok = r["accessToken"]
    try:
        uid = r["userId"]
        old = load_users().get(uid)
        if old and old.get("api_key") and old.get("perm_v", 1) >= PERM_V:
            try:
                immich("GET", "/users/me", key=old["api_key"])
                session["uid"] = uid
                return redirect("/")
            except requests.HTTPError:
                pass  # chiave revocata: ne creo una nuova
        k = immich("POST", "/api-keys", token=tok,
                   json={"name": "Pulizia auguri", "permissions": PERMISSIONS})
        if old and old.get("api_key_id"):
            try:   # tolgo la chiave vecchia, con meno permessi
                immich("DELETE", f"/api-keys/{old['api_key_id']}", token=tok)
            except requests.HTTPError:
                pass
        me = immich("GET", "/users/me", token=tok)
        register(me, k["secret"], k["apiKey"]["id"], PERM_V)
    except requests.HTTPError as e:
        flash(f"Impossibile creare la chiave API: {e}")
    finally:
        try: immich("POST", "/auth/logout", token=tok)
        except Exception: pass
    return redirect("/")

@app.post("/login-key")
def login_key():
    key = request.form["key"].strip()
    try:
        me = immich("GET", "/users/me", key=key)
    except requests.HTTPError:
        flash("Chiave API non valida (serve almeno il permesso user.read).")
        return redirect("/")
    register(me, key, perm_v=PERM_V)   # chi la incolla sceglie da sé i permessi
    return redirect("/")

def need_user():
    uid = session.get("uid")
    return uid if uid in load_users() else None

@app.post("/save")
def save():
    uid = need_user()
    if uid:
        f = request.form
        extra = [k.strip() for k in f.get("extra", "").split(",") if k.strip()]
        bad = [k for k in extra if not extra_ok(k)]
        extra = [k for k in extra if extra_ok(k)]
        if bad:
            flash("Non ho salvato " + ", ".join(f"«{k}»" for k in bad) + ": sono parole troppo generiche "
                  "e prenderebbero anche foto vere (es. «anno» c'è in «hanno»). Usa frasi intere, "
                  "come «buon compleanno» o «felice anno nuovo».")
        save_user(uid, {"enabled": "enabled" in f, "mode": f.get("mode", "review"),
                        "only_whatsapp": "only_whatsapp" in f,
                        "include_videos": "include_videos" in f,
                        "keep_favorites": "keep_favorites" in f,
                        "keep_albums": "keep_albums" in f,
                        "extra_keywords": extra,
                        "min_hits": max(1, min(5, int(f.get("min_hits") or 1)))})
        flash("Impostazioni salvate." + (" La pulizia è attiva ✅" if "enabled" in f else " La pulizia è disattivata."))
    return redirect("/")

@app.get("/status")
def status():
    uid = need_user()
    p = PROGRESS.get(uid) if uid else None
    return {"running": bool(uid and uid in RUNNING), **(p or {})}

@app.post("/stop")
def stop_scan():
    uid = need_user()
    if uid and uid in RUNNING:
        STOP_REQ.add(uid)
        flash("Scansione in arresto: i file già trovati restano spostati.")
    return redirect("/")

@app.post("/run")
def run_now():
    uid = need_user()
    if uid and uid not in RUNNING:
        threading.Thread(target=scan_user, args=(uid,), daemon=True).start()
        flash("Scansione avviata: qui sotto vedi l'avanzamento.")
    return redirect("/")

@app.post("/reset")
def reset():
    uid = need_user()
    if uid and os.path.exists(state_path(uid)):
        os.remove(state_path(uid))
        flash("Alla prossima scansione verranno rianalizzate tutte le immagini.")
    return redirect("/")

@app.post("/logout")
def logout():
    session.clear()
    return redirect("/")

@app.post("/forget")
def forget():
    uid = need_user()
    if uid:
        save_user(uid, None)
        if os.path.exists(state_path(uid)):
            os.remove(state_path(uid))
        session.clear()
        flash("Account rimosso. Puoi eliminare anche la chiave «Pulizia auguri» da Immich → Impostazioni account → Chiavi API.")
    return redirect("/")

if __name__ == "__main__":
    threading.Thread(target=scheduler, daemon=True).start()
    from waitress import serve
    print(f"Pulizia auguri {os.environ.get('APP_VERSION', 'dev')} su :8080 → Immich {IMMICH_URL}, ogni {INTERVAL_H:g} ore")
    serve(app, host="0.0.0.0", port=8080, threads=4)
