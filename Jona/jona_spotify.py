# -*- coding: utf-8 -*-
"""
Musique Spotify pour Jona, par l'API officielle de Spotify (« Web API »).

Connexion : OAuth « Authorization Code + PKCE », la methode officielle pour une application sans secret. La page de
connexion de Spotify s'ouvre dans le navigateur, puis Spotify renvoie sur http://127.0.0.1:8898/callback (adresse locale :
rien ne sort du PC). Le jeton est chiffre par Windows (DPAPI, lie a ta session Windows) dans spotify_jeton.bin. Il n'est
jamais affiche ni ecrit dans les journaux.

Fils : les requetes Spotify passent par deux fils dedies (commandes ; volume et pause pendant la radio). La telemetrie
et la voix ne les attendent jamais : elles lisent seulement un etat en cache.

Regles de Spotify (fevrier 2026, application en mode developpement) : le proprietaire de l'application doit avoir
Premium ; le champ « product » (gratuit ou premium) n'est plus fourni ; le pilotage de la lecture exige Premium ;
dans les playlists, le champ « tracks » s'appelle desormais « items ».
"""
import base64, collections, ctypes, difflib, hashlib, http.client, http.server, json, os, queue, random, re, secrets
import threading, time, unicodedata, urllib.error, urllib.parse, urllib.request, webbrowser
from ctypes import wintypes

HOME = os.path.dirname(os.path.abspath(__file__))
TOKEN_FILE = os.path.join(HOME, "spotify_jeton.bin")
PORT = 8898
REDIRECT_URI = f"http://127.0.0.1:{PORT}/callback"
SCOPES = ("playlist-read-private playlist-read-collaborative user-read-playback-state user-modify-playback-state "
          "user-read-currently-playing user-library-read")
DASHBOARD = "https://developer.spotify.com/dashboard"
PC_NAME = os.environ.get("COMPUTERNAME", "")

_logfn = None


def set_logger(fn):
    global _logfn
    _logfn = fn


def log(*parts):
    line = " ".join(str(p) for p in parts)
    line = re.sub(r"[A-Za-z0-9_\-]{60,}", "***", line)       # jamais de jeton dans les journaux
    if _logfn:
        _logfn("spotify:", line)


# ============================================================================ erreurs et explications
class SpotifyError(Exception):
    def __init__(self, kind, msg="", status=0, retry=0):
        super().__init__(f"{kind}: {msg}")
        self.kind, self.msg, self.status, self.retry = kind, msg, status, retry


def explain(e, device_name=None):
    """Phrase dite au pilote : ce qui bloque et l'action precise a faire."""
    k = e.kind if isinstance(e, SpotifyError) else "api"
    dn = device_name or "ton PC"
    return {
        "auth": "Spotify n'est pas connecté. Dans ma fenêtre, onglet Musique, clique sur « Connecter Spotify ».",
        "premium": "Spotify refuse : piloter la lecture demande un compte Spotify Premium.",
        "no_device": "Je ne vois aucun appareil Spotify. Ouvre l'application Spotify sur ton PC, puis redemande-moi.",
        "device_gone": f"« {dn} » n'est pas disponible dans Spotify. Ouvre l'application Spotify sur ce PC, "
                       "ou choisis un autre appareil dans l'onglet Musique.",
        "restricted": f"Spotify n'accepte pas cette commande sur « {dn} ».",
        "not_allowed": "Spotify refuse l'accès : ton compte doit être autorisé dans l'application Spotify créée pour Jona.",
        "rate": "Spotify me demande de ralentir. Réessaie dans quelques secondes.",
        "net": "Je n'arrive pas à joindre Spotify. Vérifie la connexion internet.",
    }.get(k, "Spotify a renvoyé une erreur, la commande n'est pas passée.")


def login_explain(e):
    k, msg = (e.kind, e.msg or "") if isinstance(e, SpotifyError) else ("api", str(e))
    low = msg.lower()
    if k == "config":
        return msg
    if "redirect" in low:
        return f"Spotify refuse l'adresse de retour : ajoute exactement {REDIRECT_URI} dans « Redirect URIs » de ton app Spotify."
    if "invalid_client" in low or "invalid client" in low:
        return "Spotify ne reconnaît pas ce Client ID : recopie-le depuis le tableau de bord de ton app Spotify."
    if "access_denied" in low:
        return "Connexion refusée dans le navigateur (bouton « Annuler » de Spotify)."
    if "pas de réponse" in low:
        return (f"Pas de retour de Spotify en 3 minutes. Si la page Spotify affiche une erreur, vérifie le Redirect URI "
                f"({REDIRECT_URI}) et le Client ID, puis recommence.")
    return f"Connexion impossible : {msg or k}."


# ============================================================================ jeton chiffre (DPAPI)
class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data, protect):
    crypt32, kernel32 = ctypes.WinDLL("crypt32"), ctypes.WinDLL("kernel32")
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buf = ctypes.create_string_buffer(data, len(data))
    src = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    ent_raw = b"Jona-Spotify"
    ent_buf = ctypes.create_string_buffer(ent_raw, len(ent_raw))
    ent = _Blob(len(ent_raw), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    if protect:
        ok = crypt32.CryptProtectData(ctypes.byref(src), ctypes.c_wchar_p("Jona Spotify"), ctypes.byref(ent), None, None,
                                      1, ctypes.byref(out))
    else:
        ok = crypt32.CryptUnprotectData(ctypes.byref(src), None, ctypes.byref(ent), None, None, 1, ctypes.byref(out))
    if not ok:
        raise OSError("protection Windows (DPAPI) indisponible")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


class TokenStore:
    def __init__(self, path=TOKEN_FILE):
        self.path = path

    def load(self):
        try:
            with open(self.path, "rb") as f:
                return json.loads(_dpapi(f.read(), False).decode("utf-8"))
        except FileNotFoundError:
            return None
        except Exception as e:
            log("jeton illisible :", type(e).__name__)
            return None

    def save(self, tok):
        data = _dpapi(json.dumps(tok).encode("utf-8"), True)
        tmp = self.path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(data)
        os.replace(tmp, self.path)

    def clear(self):
        try:
            os.remove(self.path)
        except FileNotFoundError:
            pass


class MemoryStore:
    """Pour les tests : meme interface, rien sur le disque."""

    def __init__(self, tok=None):
        self.tok = tok

    def load(self):
        return self.tok

    def save(self, tok):
        self.tok = tok

    def clear(self):
        self.tok = None


# ============================================================================ connexion OAuth (PKCE)
class SpotifyAuth:
    AUTH_URL = "https://accounts.spotify.com/authorize"

    def __init__(self, client_id, store=None, post=None):
        self.client_id = (client_id or "").strip()
        self.store = store or TokenStore()
        self.tok = self.store.load()
        self.lock = threading.Lock()
        self._post = post or self._http_post
        self.cancel = threading.Event()

    def has_token(self):
        return bool(self.tok and self.tok.get("refresh_token"))

    @staticmethod
    def _http_post(form):
        req = urllib.request.Request("https://accounts.spotify.com/api/token", data=urllib.parse.urlencode(form).encode(),
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, json.loads(r.read() or b"{}")
        except urllib.error.HTTPError as e:
            try:
                return e.code, json.loads(e.read() or b"{}")
            except Exception:
                return e.code, {}
        except Exception as e:
            raise SpotifyError("net", type(e).__name__)

    def _store_tokens(self, d):
        old = self.tok or {}
        self.tok = {"access_token": d["access_token"], "expires_at": time.time() + int(d.get("expires_in", 3600)) - 60,
                    "refresh_token": d.get("refresh_token") or old.get("refresh_token"),
                    "scope": d.get("scope", old.get("scope", "")), "client_id": old.get("client_id") or self.client_id}
        self.store.save(self.tok)

    def login(self, open_url=webbrowser.open, timeout=180):
        """Ouvre la page de connexion officielle de Spotify et attend le retour sur 127.0.0.1."""
        if not re.fullmatch(r"[0-9a-fA-F]{32}", self.client_id):
            raise SpotifyError("config", "Client ID invalide : il fait 32 caractères (chiffres et lettres a à f). "
                                         "Copie-le depuis le tableau de bord de ton app Spotify.")
        verifier = base64.urlsafe_b64encode(secrets.token_bytes(64)).rstrip(b"=").decode()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(16)
        result = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(h):
                u = urllib.parse.urlparse(h.path)
                if u.path != "/callback":
                    h.send_response(404)
                    h.end_headers()
                    return
                q = urllib.parse.parse_qs(u.query)
                if q.get("state", [""])[0] != state:
                    result["error"] = "state"
                elif "code" in q:
                    result["code"] = q["code"][0]
                else:
                    result["error"] = q.get("error", ["inconnue"])[0]
                msg = ("Connexion à Spotify réussie. Tu peux fermer cet onglet et revenir à Jona." if "code" in result else
                       "Connexion à Spotify refusée ou interrompue. Tu peux fermer cet onglet.")
                page = ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>Jona - Spotify</title></head>"
                        f"<body style='font-family:Segoe UI,sans-serif;padding:40px'><h2>{msg}</h2></body></html>").encode("utf-8")
                h.send_response(200)
                h.send_header("Content-Type", "text/html; charset=utf-8")
                h.send_header("Content-Length", str(len(page)))
                h.end_headers()
                h.wfile.write(page)

            def log_message(h, *a):
                pass

        try:
            srv = http.server.HTTPServer(("127.0.0.1", PORT), Handler)
        except OSError:
            raise SpotifyError("config", f"Le port {PORT} est déjà utilisé sur ce PC : ferme l'autre programme puis recommence.")
        srv.timeout = 0.5
        self.cancel.clear()
        params = {"response_type": "code", "client_id": self.client_id, "scope": SCOPES, "redirect_uri": REDIRECT_URI,
                  "code_challenge_method": "S256", "code_challenge": challenge, "state": state}
        open_url(self.AUTH_URL + "?" + urllib.parse.urlencode(params))
        end = time.time() + timeout
        try:
            while time.time() < end and not result and not self.cancel.is_set():
                srv.handle_request()
        finally:
            srv.server_close()
        if "code" not in result:
            raise SpotifyError("login", result.get("error") or "pas de réponse")
        st, d = self._post({"grant_type": "authorization_code", "code": result["code"], "redirect_uri": REDIRECT_URI,
                            "client_id": self.client_id, "code_verifier": verifier})
        if st != 200 or "access_token" not in d:
            raise SpotifyError("login", f"{d.get('error', '')} {d.get('error_description', '')}".strip() or f"HTTP {st}")
        with self.lock:
            self.tok = None
            self._store_tokens(d)
        log("connexion OAuth reussie")
        return True

    def _adopt_disk(self, rejected=None):
        """Un autre programme de ce PC (fenetre de Jona, test) a pu renouveler le jeton : Spotify invalide alors l'ancien.
        Reprend la copie du disque si elle est plus recente que celle en memoire."""
        disk = self.store.load()
        if not (disk and disk.get("refresh_token")):
            return False
        mine = self.tok or {}
        if (disk.get("refresh_token") != mine.get("refresh_token") or disk.get("expires_at", 0) > mine.get("expires_at", 0)) \
                and disk.get("access_token") != rejected:
            self.tok = disk
            return True
        return False

    def _fresh(self, rejected):
        a = self.tok.get("access_token")
        return a and a != rejected and time.time() < self.tok.get("expires_at", 0)

    def access_token(self, force=False):
        with self.lock:
            if not force and self.has_token() and self._fresh(None):
                return self.tok["access_token"]
            rejected = (self.tok or {}).get("access_token") if force else None
            self._adopt_disk(rejected)
            if not self.has_token():
                raise SpotifyError("auth", "non connecte")
            if self._fresh(rejected):
                return self.tok["access_token"]
            for attempt in (1, 2):
                used = self.tok["refresh_token"]
                st, d = self._post({"grant_type": "refresh_token", "refresh_token": used,
                                    "client_id": self.tok.get("client_id") or self.client_id})
                if st == 200 and "access_token" in d:
                    self._store_tokens(d)
                    return self.tok["access_token"]
                if st not in (400, 401):
                    raise SpotifyError("net", f"renouvellement du jeton : HTTP {st}")
                # refus : si l'autre programme a renouvele entre-temps, sa copie du disque est la bonne
                if attempt == 1 and self._adopt_disk(rejected) and self.tok["refresh_token"] != used:
                    if self._fresh(rejected):
                        return self.tok["access_token"]
                    continue
                log("jeton refuse par Spotify :", d.get("error"), d.get("error_description"))
                disk = self.store.load()
                if not disk or disk.get("refresh_token") == used:
                    self.store.clear()
                self.tok = None
                raise SpotifyError("auth", "connexion expiree ou revoquee")

    def logout(self):
        with self.lock:
            self.tok = None
            self.store.clear()


# ============================================================================ API Web officielle
class SpotifyAPI:
    HOST = "api.spotify.com"
    IDLE_RENEW = 20.0      # une connexion inutilisee depuis plus longtemps est renouvelee avant l'envoi

    def __init__(self, token_fn, transport=None):
        self.token_fn = token_fn
        self.transport = transport or self._https
        self._tl = threading.local()
        self.calls = 0

    def _https(self, method, path, body, token, timeout=6):
        idempotent = method in ("GET", "PUT")
        for attempt in range(2):
            c, used = getattr(self._tl, "c", None), getattr(self._tl, "used", 0.0)
            if c is not None and time.time() - used > self.IDLE_RENEW:
                c.close()
                c = None
            if c is None:
                c = self._tl.c = http.client.HTTPSConnection(self.HOST, timeout=timeout)
            try:
                hdr = {"Authorization": "Bearer " + token}
                data = None
                if body is not None:
                    data = json.dumps(body).encode()
                    hdr["Content-Type"] = "application/json"
                elif method in ("PUT", "POST"):
                    hdr["Content-Length"] = "0"
                c.request(method, path, body=data, headers=hdr)
                r = c.getresponse()
                raw = r.read()
                self._tl.used = time.time()
                return r.status, {k.lower(): v for k, v in r.getheaders()}, raw
            except (http.client.HTTPException, OSError) as e:
                try:
                    c.close()
                except Exception:
                    pass
                self._tl.c = None
                if attempt or not idempotent:     # « suivant » n'est jamais renvoye deux fois
                    raise SpotifyError("net", type(e).__name__)

    def call(self, method, path, query=None, body=None):
        if query:
            q = {k: v for k, v in query.items() if v is not None}
            if q:
                path += ("&" if "?" in path else "?") + urllib.parse.urlencode(q)
        st, hdr, raw = 0, {}, b""
        for attempt in range(2):
            tok = self.token_fn(force=attempt > 0)
            st, hdr, raw = self.transport(method, path, body, tok)
            self.calls += 1
            if st != 401:
                break
        if st in (200, 201, 202, 204):
            if not raw:
                return None
            try:
                return json.loads(raw)
            except ValueError:
                return None
        err = {}
        try:
            err = (json.loads(raw) or {}).get("error") or {}
        except Exception:
            pass
        if isinstance(err, str):
            err = {"message": err}
        msg, reason = str(err.get("message", "")), str(err.get("reason", ""))
        low = msg.lower()
        if st == 401:
            raise SpotifyError("auth", msg, st)
        if st == 429:
            try:
                retry = int(hdr.get("retry-after", "5"))
            except ValueError:
                retry = 5
            raise SpotifyError("rate", msg, st, retry=retry)
        if st == 403 and ("PREMIUM" in reason.upper() or "premium" in low):
            raise SpotifyError("premium", msg, st)
        if st == 403 and ("not registered" in low or "developer dashboard" in low):
            raise SpotifyError("not_allowed", msg, st)
        if st == 404 and (reason == "NO_ACTIVE_DEVICE" or "device" in low):
            raise SpotifyError("no_device", msg, st)
        if st == 403:
            raise SpotifyError("restricted", msg or reason, st)
        raise SpotifyError("api", f"HTTP {st} {msg}".strip(), st)

    # ---------------------------------------------------------------- points d'acces utilises
    def me(self):
        return self.call("GET", "/v1/me") or {}

    def playlists(self, max_n=300):
        out, path = [], "/v1/me/playlists?limit=50"
        while path and len(out) < max_n:
            d = self.call("GET", path) or {}
            out += [p for p in (d.get("items") or []) if p]
            nxt = d.get("next")
            path = nxt.replace("https://api.spotify.com", "") if nxt else None
        return out

    def devices(self):
        return (self.call("GET", "/v1/me/player/devices") or {}).get("devices") or []

    def state(self):
        return self.call("GET", "/v1/me/player")           # None (204) : aucune lecture active

    def play(self, device_id, context_uri=None):
        self.call("PUT", "/v1/me/player/play", {"device_id": device_id}, {"context_uri": context_uri} if context_uri else None)

    def play_uris(self, device_id, uris):
        self.call("PUT", "/v1/me/player/play", {"device_id": device_id}, {"uris": list(uris)})

    def saved_tracks(self, max_n=150):
        """Titres likes (les plus recents d'abord), comme la collection « Titres likes » de Spotify."""
        out, path = [], "/v1/me/tracks?limit=50"
        while path and len(out) < max_n:
            d = self.call("GET", path) or {}
            out += [it["track"]["uri"] for it in (d.get("items") or []) if it and (it.get("track") or {}).get("uri")]
            nxt = d.get("next")
            path = nxt.replace("https://api.spotify.com", "") if nxt else None
        return out[:max_n]

    def pause(self, device_id=None):
        self.call("PUT", "/v1/me/player/pause", {"device_id": device_id})

    def next(self, device_id=None):
        self.call("POST", "/v1/me/player/next", {"device_id": device_id})

    def previous(self, device_id=None):
        self.call("POST", "/v1/me/player/previous", {"device_id": device_id})

    def volume(self, pct, device_id=None):
        self.call("PUT", "/v1/me/player/volume", {"volume_percent": int(max(0, min(100, pct))), "device_id": device_id})


def norm_playlist(p, me_id):
    box = p.get("items") if isinstance(p.get("items"), dict) else (p.get("tracks") if isinstance(p.get("tracks"), dict) else {})
    owner = p.get("owner") or {}
    return {"id": p.get("id"), "uri": p.get("uri") or f"spotify:playlist:{p.get('id')}", "name": (p.get("name") or "").strip(),
            "owner": owner.get("display_name") or owner.get("id") or "", "own": bool(me_id and owner.get("id") == me_id),
            "total": box.get("total") if isinstance(box, dict) else None}


def same_playlist(uri_a, uri_b):
    a, b = (uri_a or "").split(":")[-1], (uri_b or "").split(":")[-1]
    return bool(a) and a == b


# ============================================================================ texte : normalisation et choix
def norm(s):
    s = unicodedata.normalize("NFKD", (s or "").lower().replace("œ", "oe").replace("’", "'"))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s).split())


def spoken(name):
    """Nom lisible par la voix : emojis et symboles retires, le reste tel quel."""
    t = re.sub(r"\b[nN]\s*[°º]\s*(?=\d)", "numéro ", name or "")          # « Ma playlist n°19 » -> « numéro 19 »
    t = " ".join(re.sub(r"[^\w\s'&+\-.,!?:/()]", " ", t).split())
    return t or (name or "").strip()


def join_or(names):
    names = list(names)
    if len(names) <= 1:
        return "".join(names)
    return ", ".join(names[:-1]) + " ou " + names[-1]


STOP = {"ma", "mon", "mes", "la", "le", "les", "l", "de", "du", "des", "d", "un", "une", "playlist", "playliste", "moi",
        "stp", "svp", "the", "a", "et", "en"}
LEAD = re.compile(r"^((oui|ouais|ouai|ok|okay|vas y|alors|euh|bah|ben|bon|plutot|non|et|du coup|allez|jona|jonas|mets plutot)\s+)*"
                  r"((mets|met|mes|mais|lance|lances|joue|envoie|passe|demarre|ecoute|ecouter|je veux|je voudrais|j aimerais|donne|"
                  r"prends|choisis|remets|on ecoute|on met)( moi| nous)?\s+)?"
                  r"((ma|la|une|les|mes|le|celle|celle de)\s+)?((playlist|playliste|play list)\s+)?((de|du|des|d)\s+)?")
TAIL = re.compile(r"(\s+(s il te plait|s il vous plait|stp|svp|merci|please|sur spotify|spotify|alors|maintenant))+$")


def strip_cmd(t):
    t = TAIL.sub("", LEAD.sub("", t, count=1)).strip()
    t = re.sub(r"^(playlist|playliste)\s+", "", t)
    return t


NUM_ALIAS = re.compile(r"\b(?:n|no|num|numero|nr|nb)\s*(?=\d)")


def match_score(q, name):
    """Ressemblance entre ce qui a ete dit et le nom d'une playlist (0 a 1), tolerante aux approximations."""
    nq, nn = NUM_ALIAS.sub("numero ", norm(q)), NUM_ALIAS.sub("numero ", norm(name))
    if not nq or not nn:
        return 0.0
    if nq == nn:
        return 1.0
    r = difflib.SequenceMatcher(None, nq, nn).ratio()
    qt = [w for w in nq.split() if w not in STOP] or nq.split()
    nt = [w for w in nn.split() if w not in STOP] or nn.split()

    def hit(w, pool):
        return max((difflib.SequenceMatcher(None, w, x).ratio() for x in pool), default=0.0) >= 0.7

    name_cov = sum(hit(w, qt) for w in nt) / len(nt)        # part du nom retrouvee dans la phrase
    q_cov = sum(hit(w, nt) for w in qt) / len(qt)           # part de la phrase retrouvee dans le nom
    s = max(r, 0.55 * name_cov + 0.45 * q_cov)
    if name_cov == 1 and q_cov == 1:
        s = max(s, 0.97)
    cq, cn = nq.replace(" ", ""), nn.replace(" ", "")
    if len(cq) >= 3 and cq in cn and cq not in nn.split():
        s = max(s, 0.6 + 0.4 * len(cq) / len(cn))         # « lofi » pour « Lo-fi Beats » (espaces differents)
    if len(cn) >= 3 and cn in cq:
        s = max(s, 0.95)
    return round(s, 3)


ORD_WORDS = {"premiere": 1, "premier": 1, "1ere": 1, "1er": 1, "deuxieme": 2, "2eme": 2, "2e": 2, "seconde": 2, "second": 2,
             "troisieme": 3, "3eme": 3, "3e": 3, "quatrieme": 4, "4eme": 4, "cinquieme": 5, "sixieme": 6,
             "derniere": -1, "dernier": -1, "milieu": 2}
NUM_WORDS = {"un": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6}


def ordinal(t):
    w = t.split()
    if not w or len(w) > 7:
        return None
    for x in w:
        if x in ORD_WORDS:
            return ORD_WORDS[x]
    m = re.search(r"\b(?:numero|num|n|la|le|celle|choix)\s+(\d|un|deux|trois|quatre|cinq|six)\b", t)
    if m:
        v = m.group(1)
        return int(v) if v.isdigit() else NUM_WORDS[v]
    if re.fullmatch(r"(\d|un|deux|trois|quatre|cinq|six)", t):
        return int(t) if t.isdigit() else NUM_WORDS[t]
    return None


MUSIC_HINT = re.compile(r"\b(musique|zik|zic|spotify|playlist|playliste|playlists|morceau|chanson|titres?|likes?|favoris|"
                        r"suivante?|reprends?)\b")
# « mes titres likes », « ma playlist de favoris » : la collection Titres likes de Spotify (sauf si une playlist porte ce nom)
LIKED_RX = re.compile(r"\b(titres? likes?|titre like|sons? likes?|morceaux likes?|chansons? likees?|musiques? likees?|titres? aimes?|"
                      r"chansons? aimees?|mes likes|mes j aime|favoris|favori|liked songs?|liked)\b")
LIKED = {"id": "__titres_likes__", "uri": "jona:titres-likes", "name": "Titres likés", "total": None, "liked": True}
PIT_WORDS = re.compile(r"\b(arret|stand|stands|pit|plan|essence|carburant|litre|litres|pneu|pneus|reparation|repare)\b")
CANCEL = re.compile(r"\b(annule|annuler|laisse tomber|oublie|pas de musique|non merci|rien du tout|finalement non|tant pis|stop)\b")
NEXT_GROUP = re.compile(r"\b(les suivantes|suivantes|suivante|suivants|suivant|la suite|d autres|autres|une autre|un autre|autre chose|"
                        r"encore|quoi d autre|et apres|et sinon|sinon|aucune)\b")
RANDOM = re.compile(r"\b(au hasard|n importe laquelle|n importe|choisis pour moi|choisis toi|surprends moi|comme tu veux|tu choisis)\b")
REPEAT = re.compile(r"\b(repete|redis|tu peux repeter|c etait quoi|quoi deja)\b")
YES = re.compile(r"^(oui|ouais|ouai|yes|ok|okay|d accord|vas y|go|volontiers|carrement|avec plaisir|pourquoi pas|je veux bien|"
                 r"bonne idee|grave|allez|yep|mets en|mets)\b|\b(oui|volontiers|je veux bien|avec plaisir)\b")
NO = re.compile(r"^(non|nan|nope|pas maintenant|plus tard|sans facon|pas envie|pas besoin|laisse|c est bon|ca ira)\b|"
                r"\b(non merci|pas maintenant|pas de musique|pas envie)\b")
MINE = re.compile(r"\b(mienne|la mienne|tienne|la tienne|perso|personnelle|que j ai (faite|cree|creee))\b")
# ---------------------------------------------------------------------------- volume de la musique a la voix
NUM_FR = [("quatre vingt dix", 90), ("quatre vingts", 80), ("quatre vingt", 80), ("soixante quinze", 75), ("soixante dix", 70),
          ("soixante cinq", 65), ("cinquante cinq", 55), ("quarante cinq", 45), ("trente cinq", 35), ("vingt cinq", 25),
          ("soixante", 60), ("cinquante", 50), ("quarante", 40), ("trente", 30), ("vingt", 20), ("quinze", 15), ("dix", 10),
          ("cent", 100), ("la moitie", 50), ("moitie", 50)]
MUSIC_WORD = re.compile(r"\b(musique|spotify|zik|zic|morceau|chanson|playlist)\b")
SON_WORD = re.compile(r"\b(le son|du son|de son|le volume|de volume)\b")
ABOUT_ME = re.compile(r"\b(ta voix|ton volume|ton son|t entends|te comprends|parle|parles|toi)\b")   # la voix de Jona
VOL_UNITS = r"(?! (?:tours?|litres?|secondes?|places?|minutes?|dixiemes?|km))"
VOL_SET = re.compile(r"\b(?:musique|spotify|zik|son|volume)\b(?: de la musique)?(?: (?:a|au|sur|vers))? (?P<v>\d{1,3})"
                     r"(?: ?(?:pour ?cent|pourcent))?\b" + VOL_UNITS)
VOL_UP = re.compile(r"\b(monte|montes|monter|augmente|augmentes|augmenter|remonte|remonter|pousse|plus fort|plus haut|"
                    r"plus de son|plus de volume|son fort|musique fort|son bien fort|musique bien fort)\b")
VOL_DOWN = re.compile(r"\b(baisse|baisses|diminue|descend|moins fort|plus bas|moins de son|moins de volume|plus doucement|"
                      r"trop fort|trop forte)\b")
DEAF = re.compile(r"\bentends? (pas|rien|plus|presque rien|quasi rien|a peine)\b")
# message de course : jamais pris pour une reponse de volume, meme court (« creve », « plus de freins », « box »)
RACE_HINT = re.compile(r"\b(tours?|litres?|secondes?|places?|ecart|position|pneus?|dixiemes?|crev\w*|cass\w*|accident|touche|"
                       r"freins?|moteur|degats?|abime|tete a queue|spin|sorti\w*|drapeau|jaune|rouge|bleu|box|devant|derriere|"
                       r"qui|pourquoi|comment|quoi|est ce|voiture|course|chrono|temps|depasse\w*|attaque|defend\w*)\b")
# fin de phrase qui regle le volume : « … mais plus de son », « … a 40 pour cent » (le debut garde son sens : playlist, lancer)
VOL_TAIL = re.compile(r"\s+(?:(?:mais|et|avec)(?: tu)?(?: (?:mets?|monte|montes|augmente|pousse))? (?:(?:le son|la musique|le volume|du son) )?)?"
                      r"(?:(?:plus|moins) (?:de son|de volume|fort)|(?:bien )?fort|"
                      r"(?:a|au|sur) \d{1,3}(?: ?(?:pour ?cent|pourcent))?|a fond|au max(?:imum)?|plus haut|plus bas)\b.*$")


def fr_number(t):
    """Pourcentage dit en chiffres (« 40 ») ou en mots courants (« quarante », « soixante quinze », « la moitie »)."""
    m = re.search(r"\b(\d{1,3})\b" + VOL_UNITS, t)
    if m:
        return int(m.group(1))
    for words, v in NUM_FR:
        if re.search(rf"\b{words}\b", t):
            return v
    return None


def vol_intent(t, playing=False):
    """Commande de volume de la MUSIQUE contenue dans la phrase (deja normalisee), ou None.
    « le son » / « le volume » sans le mot musique : la musique seulement quand elle joue et que la phrase ne vise pas
    la voix de Jona (« parle plus fort », « monte ton volume » restent pour sa voix)."""
    music = bool(MUSIC_WORD.search(t))
    son = bool(SON_WORD.search(t)) and playing and not ABOUT_ME.search(t)
    if not (music or son):
        return None
    m = VOL_SET.search(t)
    if m:
        return ("vol", max(0, min(100, int(m.group("v")))))
    if re.search(r"\b(a fond|au max|au maximum|plein pot)\b", t):
        return ("vol", 100)
    step = (10 if re.search(r"\b(un peu|un petit peu|legerement|un chouia)\b", t) else
            25 if re.search(r"\b(beaucoup|vraiment|encore plus|bien plus|grave|son fort|son bien fort|musique fort)\b", t) else 15)
    if VOL_UP.search(t) or (music and DEAF.search(t)):
        return ("vol", f"+{step}")
    if VOL_DOWN.search(t):
        return ("vol", f"-{step}")
    return None


RX = {
    "pause": re.compile(r"\b(mets? (la musique |spotify )?en pause|pause (la |de la )?(musique|spotify)|(musique|spotify) en pause|"
                        r"(coupe|arrete|stoppe|stop) (la |le )?(musique|spotify|zik))\b|^(pause|mets pause|met pause)$"),
    "resume": re.compile(r"\b(reprends|reprend|relance|remets|remet|redemarre|reprise de|rallume) (la |le |ma |mes |ta |de la )?"
                         r"(musique|spotify|lecture|zik)\b|\b(musique|spotify) (reprends|reprise)\b|"
                         r"^(reprends|reprend|reprise|lecture|relance|play)( s il te plait| stp| svp| merci)?$|"
                         r"\blectures? (sur|de) (ma |la )?playlist\b|\b(ma |la )?playlist (actuelle|en cours)\b"),
    "next": re.compile(r"\b(morceau|chanson|titre|son|musique|piste) suivante?\b|\b(passe|zappe|saute|skip|change) (le |la |ce |cette )?"
                       r"(morceau|chanson|titre|son|piste)\b|\b(passe|va|vas|saute) au (morceau |titre |son )?suivant\b|"
                       r"^(au )?(suivant|suivante|next|skip|zappe)( s il te plait| stp| svp| merci| please)?$"),
    "prev": re.compile(r"\b(morceau|chanson|titre) (precedente?|d avant)\b|^(precedent|precedente)$"),
    "what": re.compile(r"\b(qu est ce qui passe|c est quoi (ce|cette|le|la) (morceau|chanson|musique|titre|son)|"
                       r"quel (est le |est ce )?(morceau|titre|son)|quelle (est la |est cette )?(chanson|musique))\b"),
    "named": re.compile(r"\b(mets|met|mes|mais|fais|fait|lance|joue|envoie|passe|demarre|ecoute|mettre|lancer|jouer|passer)( moi)? "
                        r"(ma|la|une|mes) (playlist|playliste|play list)(?P<name>( .+)?)$"),
    # « ma playlist X » : la transcription a perdu ou deforme le verbe (« Fais ma playlist… », « Ma playlist MusicBash »)
    "named_loose": re.compile(r"(^|\b(ma|la|une) )(playlist|playliste|play list) (?P<name>.+)$"),
    "other": re.compile(r"\b(une autre|un autre|autre|change|changer|changes) (de )?(playlist|musique|zik)\b|\b(mets|met) autre chose\b"),
    "list": re.compile(r"\b(quelles? (sont )?(mes |les )?playlists?|c est quoi mes playlists?|liste (de )?(mes )?playlists?|"
                       r"mes playlists?)\b"),
    "start": re.compile(r"\b((mets|met|mes|mais|lance|envoie|demarre|joue|allume|je veux|j aimerais|je voudrais|on (met|mets|ecoute)) "
                        r"(moi |nous )?(de la |la |un peu de |du |une |des )?(musique|zik|zic|son)\b|"
                        r"(lance|ouvre|demarre|mets|allume) spotify|de la musique|un peu de musique)|"
                        r"^(la )?musique( s il te plait| stp| svp| please)?$"),
}
OFFERS = ["Tu veux un peu de musique ?", "Tu veux de la musique en attendant ?", "Je te mets de la musique ?"]
PLAY_OK = ["C'est parti : {n}.", "{n}, c'est lancé.", "Musique : {n}."]
CANCELS = ["OK, j'annule.", "Pas de souci, on laisse tomber.", "Ça marche, pas de musique."]
REFUSALS = ["OK, pas de musique.", "Ça marche, pas de musique.", "Reçu, pas de musique."]
ORD_FR = ["première", "deuxième", "troisième", "quatrième", "cinquième", "sixième"]


class Reply:
    def __init__(self, say=None, action=None, emotion="complice", then=None):
        self.say, self.action, self.emotion, self.then = say, action, emotion, then   # then : volume a regler ensuite

    def __repr__(self):
        return f"Reply({self.say!r}, {self.action and self.action[0]})"


class MusicChat:
    """Conversation de choix de musique. Garde le contexte entre deux appuis sur le bouton (2 minutes) ; une phrase qui
    ne concerne pas la musique est laissee a l'ingenieur sans perdre la selection en cours."""
    TTL = {"offer": 45.0, "choose": 120.0, "disambig": 120.0, "volume": 40.0}
    GROUP = 3

    def __init__(self, music):
        self.m = music
        self.lock = threading.RLock()
        self.reset()
        self.t = 0.0

    def reset(self):
        self.mode, self.page, self.group, self.cands, self.order = None, 0, [], [], []
        self.pending_vol = None        # volume demande avec la musique (« mets de la musique a 40 ») : applique apres la lecture
        self.vol_reasked = False       # « tu le veux a combien ? » : reponse incomprise deja redemandee une fois

    def _snapshot(self):
        return (self.mode, self.page, list(self.group), list(self.cands), list(self.order), self.pending_vol, self.t)

    def _restore(self, s):
        self.mode, self.page, self.group, self.cands, self.order, self.pending_vol, self.t = s

    def ask_volume(self, now):
        """Jona vient de demander « tu le veux a combien ? » : la prochaine reponse courte regle le volume."""
        with self.lock:
            self.reset()
            self.mode, self.t = "volume", now

    def active(self, now=None):
        now = now if now is not None else time.time()
        if self.mode and now - self.t > self.TTL[self.mode]:
            if self.mode == "offer":
                log("proposition de musique restee sans reponse")
            else:
                log("selection de musique abandonnee (pas de reponse)")
            self.reset()
        return self.mode

    def offered(self, now):
        with self.lock:
            self.reset()
            self.mode, self.t = "offer", now

    def wants(self, text):
        """Vrai si la phrase peut etre une commande musicale : on attend alors la transcription precise."""
        t = norm(text)
        return bool(self.active() or MUSIC_HINT.search(t) or re.match(r"(mets|met|mais|lance|joue|passe|envoie|remets|reprends)\b", t))

    # ---------------------------------------------------------------- entree
    def handle(self, text, now=None):
        now = now if now is not None else time.time()
        with self.lock:
            t = norm(text)
            eng = norm(self.m.engineer_name())
            for name in {eng, "jona", "jonas"}:
                if name and t.startswith(name + " "):
                    t = t[len(name) + 1:]
            if not t:
                return None
            playing = bool(self.m.st.get("is_playing"))
            extra = vol_intent(t, playing)
            if extra:
                # « ma playlist 19 mais plus de son », « mets de la musique a 40 » : la demande + le volume ensuite
                t2 = VOL_TAIL.sub("", t).strip()
                if t2 and t2 != t and not vol_intent(t2, playing):
                    saved = self._snapshot()
                    r = self._dispatch(t2, now)
                    if r is not None and ((r.action and r.action[0] == "play") or self.mode == "disambig"
                                          or (not playing and self.mode == "choose")):
                        if r.action:
                            r.then = extra
                        else:
                            self.pending_vol = extra
                        self.t = now
                        return r
                    self._restore(saved)          # sinon : simple reglage du volume (« mets la musique a 75 »)
            r = self._dispatch(t, now)
            if r is not None:
                self.t = now
            return r

    def _liked(self, t):
        if not LIKED_RX.search(t):
            return None
        r = self._need_conn()
        if r:
            return r
        q = strip_cmd(t)
        best = max(((match_score(q, p["name"]), p) for p in self.m.playlists), key=lambda x: x[0], default=(0.0, None))
        if best[0] >= 0.85:
            return self._choose(best[1])              # une vraie playlist porte ce nom
        return self._choose(LIKED)

    def _dispatch(self, t, now):
        mode = self.active(now)
        r = self._liked(t)
        if r is not None:
            return r
        if mode in ("choose", "disambig", "offer") and vol_intent(t, bool(self.m.st.get("is_playing"))):
            return self._global(t, now)               # « augmente le volume de la musique » n'est pas la playlist « Musique »
        if mode == "volume":
            r = self._global(t, now)                  # « morceau suivant », « pause musique »… restent des commandes
            if r is not None:
                self.reset()
            else:
                r = self._on_volume(t, now) or self._on_idle(t, now)
        elif mode == "offer":
            r = self._on_offer(t, now) or self._global(t, now)
        elif mode in ("choose", "disambig"):
            r = (self._on_choose(t, now) if mode == "choose" else self._on_disambig(t, now))
            if r is None:
                r = self._global(t, now, in_choice=True)
        else:
            r = self._global(t, now) or self._on_idle(t, now)
        return r

    # ---------------------------------------------------------------- reponse a « tu le veux a combien ? »
    def _on_volume(self, t, now):
        words = t.split()
        if CANCEL.search(t) or NO.match(t):
            self.reset()
            return Reply("OK, je laisse comme ça.")
        if not re.search(r"\d", t) and re.search(r"\b(c est bien|c est bon|c est parfait|comme ca|parfait|ca va|ca me va|nickel|"
                                                 r"impeccable|garde|laisse|ok|d accord|oui|top|super|niquel)\b", t):
            self.reset()
            return Reply("Reçu.")
        if PIT_WORDS.search(t) or RACE_HINT.search(t):
            self.reset()
            return None                                   # message ou question de course : pour l'ingenieur
        v = vol_intent(t, True)
        n = fr_number(t)
        if v is None and n is not None and len(words) <= 7:
            v = ("vol", max(0, min(100, n)))
        if v is None and re.search(r"\b(a fond|au max|au maximum|plein pot)\b", t):
            v = ("vol", 100)
        if v is None and (re.match(r"(mets|met|mes|mais|lance|joue|passe|envoie|ecoute|change|remets)\b", t)
                          or MUSIC_HINT.search(t) or ordinal(t) is not None):
            self.reset()
            return None                                   # autre demande de musique (« mets Racing ») : traitee normalement
        if v is None and len(words) <= 5:
            if re.search(r"\b(plus|monte|augmente|plus fort)\b", t):
                v = ("vol", "+15")
            elif re.search(r"\b(moins|baisse|moins fort)\b", t):
                v = ("vol", "-15")
        if v is None and len(words) <= 4 and not self.vol_reasked:
            self.vol_reasked, self.t = True, now      # mot isole mal transcrit (« Trente » -> « Trap ») : on redemande
            log(f"volume : reponse incomprise « {t} », je redemande")
            return Reply("J'ai pas compris le volume. Dis par exemple « mets la musique à 40 ».", emotion="neutre")
        self.reset()
        return (self._need_conn() or Reply(None, v)) if v else None

    # ---------------------------------------------------------------- commandes valables a tout moment
    def _global(self, t, now, in_choice=False):
        v = vol_intent(t, bool(self.m.st.get("is_playing")))
        if v:
            return self._need_conn() or Reply(None, v)
        if RX["pause"].search(t):
            return self._need_conn() or Reply(None, ("pause",))
        if RX["resume"].search(t):
            st = self.m.st
            if not (st.get("is_playing") or st.get("context_uri") or st.get("track")):
                return self._start_choose(now)        # rien a reprendre : on choisit une playlist
            return self._need_conn() or Reply(None, ("resume",))
        if not in_choice and RX["next"].search(t):
            return self._need_conn() or Reply(None, ("next",))
        if RX["prev"].search(t):
            return self._need_conn() or Reply(None, ("prev",))
        if RX["what"].search(t):
            return self._need_conn() or Reply(None, ("what",))
        return None

    def _need_conn(self):
        if not self.m.connected:
            self.reset()
            return Reply(explain(SpotifyError("auth")), emotion="neutre")
        return None

    # ---------------------------------------------------------------- hors selection
    def _on_idle(self, t, now):
        m = RX["named"].search(t)
        if m:
            name = TAIL.sub("", " " + m.group("name")).strip()
            if not name:
                return self._start_choose(now)            # « mets la playlist, s'il te plait » : on demande laquelle
            r = self._need_conn() or self._by_name(name)
            if r:
                return r
            r = self._start_choose(now)
            r.say = f"Je ne trouve pas « {name} » dans tes playlists. " + (r.say or "")
            return r
        if RX["other"].search(t):
            return self._start_choose(now, exclude_current=True)
        if RX["list"].search(t) or RX["start"].search(t):
            return self._start_choose(now)
        if re.match(r"(mets|met|mais|lance|joue|passe|envoie|ecoute)\b", t) and not PIT_WORDS.search(t) and not re.search(r"\d", t):
            if self.m.connected and self.m.playlists:
                r = self._by_name(t, min_score=0.9)       # « mets Racing » : seulement si le nom est sans ambiguite
                if r:
                    return r
        m = RX["named_loose"].search(t)
        if m and not PIT_WORDS.search(t) and self.m.connected and self.m.playlists:
            name = TAIL.sub("", " " + m.group("name")).strip()
            if name:
                return self._by_name(name, min_score=0.75)  # seulement si le nom ressemble vraiment a une playlist
        return None

    def _start_choose(self, now, exclude_current=False):
        r = self._need_conn()
        if r:
            return r
        cur = self.m.st.get("context_uri") if exclude_current else None
        self.order = [p for p in self.m.playlists if p.get("total") != 0 and not (cur and same_playlist(p["uri"], cur))]
        if not self.order:
            self.reset()
            if not self.m.playlists:
                return Reply("Je ne trouve aucune playlist sur ton compte Spotify.", emotion="neutre")
            return Reply("Tes playlists sont vides sur Spotify, je n'ai rien à lancer.", emotion="neutre")
        self.mode, self.page = "choose", 0
        return Reply(self._present(first=True))

    def _present(self, first=False):
        n = len(self.order)
        pages = max(1, (n + self.GROUP - 1) // self.GROUP)
        wrapped = self.page >= pages
        if wrapped:
            self.page = 0
        self.group = self.order[self.page * self.GROUP:(self.page + 1) * self.GROUP]
        listing = join_or(spoken(p["name"]) for p in self.group)
        if n == 1:
            return f"Tu as une seule playlist : {listing}. Je la lance ?"
        if first:
            pre = f"Tu as {n} playlists. " if n > self.GROUP else ""
            return pre + random.choice(["Tu veux {l} ?", "Plutôt {l} ?", "Je te propose {l}. Laquelle ?"]).format(l=listing)
        if wrapped:
            return f"C'était tout. Je reprends : {listing} ?"
        if self.page == pages - 1:
            return f"Et pour finir : {listing}. Laquelle ?"
        return random.choice(["Sinon : {l} ?", "J'ai aussi {l}. Laquelle ?", "Ensuite : {l} ?"]).format(l=listing)

    # ---------------------------------------------------------------- proposition spontanee
    def _on_offer(self, t, now):
        q = strip_cmd(t)
        if q and not NO.search(q) and not YES.fullmatch(q):
            r = self._by_name(q)
            if r:
                return r
        if NO.search(t) and not YES.match(t):
            self.reset()
            self.m.refused()
            return Reply(random.choice(REFUSALS))
        if YES.search(t) or RX["start"].search(t):
            return self._start_choose(now)
        return None                                   # pas une reponse : la proposition reste en attente

    # ---------------------------------------------------------------- choix d'une playlist
    def _on_choose(self, t, now):
        if PIT_WORDS.search(t) and not MUSIC_HINT.search(t):
            return None                               # une commande de stand n'est pas un choix de musique
        k = ordinal(t)
        if k is not None and not re.search(r"\d{2,}", t):
            g = self.group
            k = len(g) if k == -1 else k
            if 1 <= k <= len(g):
                return self._choose(g[k - 1])
            return Reply(f"Il n'y en a que {len(g)} : {join_or(spoken(p['name']) for p in g)}. Laquelle ?")
        if CANCEL.search(t):
            return self._cancel()
        if RANDOM.search(t):
            return self._choose(random.choice(self.order))
        if REPEAT.search(t):
            return Reply(f"Je répète : {join_or(spoken(p['name']) for p in self.group)}. Laquelle ?")
        r = self._by_name(t)
        if r:
            return r
        if NEXT_GROUP.search(t):
            self.page += 1
            return Reply(self._present())
        if NO.search(t):
            return self._cancel()
        if YES.search(t):
            if len(self.group) == 1:
                return self._choose(self.group[0])
            return Reply(f"Laquelle ? {join_or(spoken(p['name']) for p in self.group)} ?")
        return None

    def _by_name(self, t, pool=None, min_score=0.6):
        q = strip_cmd(t)
        if not q:
            return None
        pool = pool if pool is not None else self.m.playlists
        scored = sorted(((match_score(q, p["name"]), i, p) for i, p in enumerate(pool)), key=lambda x: (-x[0], x[1]))
        if not scored or scored[0][0] < min_score:
            return None
        best = scored[0][0]
        close = [(i, p) for s, i, p in scored if s >= max(min_score, best - 0.08)][:3]
        close = [p for i, p in sorted(close, key=lambda x: x[0])]     # annoncees dans l'ordre de ta bibliotheque
        log(f"choix par le nom « {q} » : " + ", ".join(f"{p['name']} {s}" for s, i, p in scored[:3]))
        if len(close) == 1:
            return self._choose(close[0])
        return self._ask_disambig(close)

    def _ask_disambig(self, cands):
        self.mode, self.cands = "disambig", cands
        names = [spoken(c["name"]) for c in cands]
        if len({norm(c["name"]) for c in cands}) == len(cands):
            return Reply(f"J'en ai {len(cands)} qui correspondent : {join_or(names)}. Laquelle ?")
        labels = []
        for c in cands:
            if c.get("own"):
                labels.append("la tienne")
            elif c.get("owner"):
                labels.append(f"celle de {spoken(c['owner'])}")
            else:
                labels.append(None)
        if None in labels or len(set(labels)) < len(labels):
            labels = [f"celle de {c['total']} titres" if c.get("total") is not None else None for c in cands]
            if None in labels or len(set(labels)) < len(labels):
                labels = [f"la {ORD_FR[i]} de ta liste" for i in range(len(cands))]
        return Reply(f"Tu as {len(cands)} playlists « {names[0]} » : {join_or(labels)} ?")

    def _on_disambig(self, t, now):
        if PIT_WORDS.search(t) and not MUSIC_HINT.search(t):
            return None
        c = self.cands
        k = ordinal(t)
        if k is not None and not re.search(r"\d{2,}", t):
            k = len(c) if k == -1 else k
            if 1 <= k <= len(c):
                return self._choose(c[k - 1])
        if MINE.search(t):
            own = [x for x in c if x.get("own")]
            if len(own) == 1:
                return self._choose(own[0])
        for x in c:
            o = norm(x.get("owner"))
            if o and not x.get("own") and re.search(r"\b" + re.escape(o) + r"\b", t):
                return self._choose(x)
        for n in re.findall(r"\d+", t):
            hit = [x for x in c if x.get("total") == int(n)]
            if len(hit) == 1:
                return self._choose(hit[0])
        if len({norm(x["name"]) for x in c}) == len(c):
            r = self._by_name(t, pool=c, min_score=0.5)
            if r and r.action:
                return r
        if CANCEL.search(t) or NO.match(t):
            return self._cancel()
        if NEXT_GROUP.search(t):
            self.mode = "choose"
            self.order = self.order or [p for p in self.m.playlists if p.get("total") != 0]
            self.page += 1
            return Reply(self._present())
        return None

    def _choose(self, p):
        then = self.pending_vol
        self.reset()
        return Reply(None, ("play", p), then=then)

    def _cancel(self):
        self.reset()
        return Reply(random.choice(CANCELS))


# ============================================================================ controleur
class Music:
    POLL_S = 20.0          # rafraichissement de l'etat de lecture (cache lu par la voix et l'ingenieur)
    RELEASE_S = 1.2        # silence radio avant de remonter la musique
    CRIT_HOLD_S = 4.0      # apres une information critique, la musique reste en pause au moins ce temps
    VOL_LAG_S = 4.0        # le vrai Spotify n'affiche un nouveau volume qu'environ 2 s apres la commande (mesure)
    CRITICAL = ("incident", "car", "danger", "answer")   # messages urgents (priorite 0) de ces types : pause
    OFFER_GAP_S = 45 * 60
    REFUSAL_S = 12 * 3600

    def __init__(self, profile, voice=None, auth=None, api=None, start_threads=True, engineer_name=None):
        self.profile, self.voice = profile, voice
        self.auth = auth or SpotifyAuth(profile.get("spotify_client_id"))
        self.api = api or SpotifyAPI(self.auth.access_token)
        self.hold_fn = lambda: False                   # vrai pendant un incident (fourni par l'ingenieur)
        self.engineer_name = engineer_name or (lambda: profile.get("engineer_name") or "Jona")
        self.lock = threading.RLock()
        self.status, self.detail = "non connecté", "Connecte ton compte Spotify (onglet Musique)."
        self.connected = self.connecting = False
        self.user, self.me_id, self.playlists, self.devices, self.devices_t = None, None, [], [], 0.0
        self.premium = None            # None inconnu ; True : une commande de lecture a reussi ; False : refuse par Spotify
        self.st, self.st_t = {}, 0.0
        self.jobs = queue.Queue()
        self.chat = MusicChat(self)
        self.applied, self.saved_vol, self.ducked_to, self.paused_by_us = "normal", None, None, False
        self.last_busy = self.last_crit = 0.0
        self.backoff_until = 0.0
        self.vol_expect, self.vol_expect_until = None, 0.0
        self.vol_asked = False         # « tu le veux a combien ? » deja demande depuis le lancement de Jona
        self.seen_utts, self.recent = collections.OrderedDict(), {}
        self.offer_t, self.offers_session, self.refused_session = 0.0, 0, False
        self.events = collections.deque(maxlen=40)
        if start_threads:
            threading.Thread(target=self._worker, daemon=True).start()
            threading.Thread(target=self._radio_loop, daemon=True).start()
            if self.auth.has_token():
                self.submit(self._job_start)

    # ---------------------------------------------------------------- file de commandes
    def submit(self, fn, *a):
        self.jobs.put((fn, a))

    def _worker(self):
        while True:
            fn, a = self.jobs.get()
            try:
                fn(*a)
            except Exception as e:
                log("erreur interne :", type(e).__name__, e)

    def drain(self, timeout=10.0):
        """Tests : execute les commandes en attente dans le fil appelant."""
        end = time.time() + timeout
        while time.time() < end:
            try:
                fn, a = self.jobs.get_nowait()
            except queue.Empty:
                return
            fn(*a)

    def _set_status(self, status, detail=""):
        self.status, self.detail = status, detail
        log("etat :", status, "-", detail)

    # ---------------------------------------------------------------- connexion
    def connect(self, client_id, open_url=webbrowser.open):
        client_id = (client_id or "").strip()
        self.profile.set("spotify_client_id", client_id)
        self.profile.save()
        self.auth.client_id = client_id

        def job():
            self.connecting = True
            self._set_status("connexion en cours", "Connecte-toi dans la page Spotify qui vient de s'ouvrir dans ton navigateur.")
            try:
                self.auth.login(open_url)
            except SpotifyError as e:
                self.connected = False
                self._set_status("non connecté", login_explain(e))
                return
            finally:
                self.connecting = False
            self._job_start()
        self.submit(job)

    def disconnect(self):
        self.auth.cancel.set()
        self.auth.logout()
        with self.lock:
            self.connected, self.playlists, self.devices, self.st, self.user = False, [], [], {}, None
            self.applied, self.saved_vol, self.paused_by_us = "normal", None, False
        self.chat.reset()
        self._set_status("non connecté", "Compte Spotify déconnecté ; le jeton a été supprimé de ce PC.")

    def _job_start(self):
        self._set_status("connexion en cours", "Lecture de ton compte Spotify…")
        try:
            me = self.api.me()
            self.user, self.me_id = me.get("display_name") or me.get("id"), me.get("id")
            self._load_playlists()
            self._refresh_devices()
            self.connected = True
            self._poll_state()
            self._update_status()
        except SpotifyError as e:
            self.connected = False
            if e.kind == "premium":
                self.premium = False
            if e.kind == "auth" and e.msg == "non connecte":
                self._set_status("non connecté", "Spotify n'est pas encore connecté sur ce PC : colle ton Client ID "
                                                 "puis clique sur « Connecter Spotify ».")
                return
            self._set_status("erreur", explain(e) if e.kind != "auth" else
                             "La connexion Spotify a expiré ou a été révoquée : clique sur « Connecter Spotify ».")

    def _update_status(self):
        dev = self.device_state()
        prem = {True: "Premium confirmé (lecture pilotée avec succès)", False: "Spotify refuse le pilotage : compte Premium requis",
                None: "Premium exigé par Spotify, confirmé à la première lecture"}[self.premium]
        self._set_status(f"connecté ({self.user})", f"{len(self.playlists)} playlists. Appareil : {dev}. {prem}.")

    def _load_playlists(self):
        raw = self.api.playlists()
        self.playlists = [norm_playlist(p, self.me_id) for p in raw if p.get("id")]
        log(f"{len(self.playlists)} playlists lues")

    def refresh(self):
        """Interface : relit playlists et appareils."""
        def job():
            try:
                self._load_playlists()
                self._refresh_devices()
                self._update_status()
            except SpotifyError as e:
                self._set_status("erreur", explain(e))
        if self.connected:
            self.submit(job)

    # ---------------------------------------------------------------- appareils
    def _refresh_devices(self):
        self.devices, self.devices_t = self.api.devices(), time.time()
        return self.devices

    def preferred(self):
        return self.profile.get("spotify_device") or {}

    def choose_device(self, dev):
        self.profile.set("spotify_device", {"id": dev.get("id"), "name": dev.get("name"), "type": dev.get("type")})
        self.profile.save()
        log("appareil choisi :", dev.get("name"))
        if self.connected:
            self._update_status()

    def _find_device(self, devs):
        pref = self.preferred()
        if pref:
            return (next((d for d in devs if pref.get("id") and d.get("id") == pref["id"]), None) or
                    next((d for d in devs if pref.get("name") and d.get("name") == pref["name"]), None))
        return (next((d for d in devs if d.get("type") == "Computer" and (d.get("name") or "").lower() == PC_NAME.lower()), None)
                or next((d for d in devs if d.get("type") == "Computer"), None))

    def device_state(self):
        pref = self.preferred()
        d = self._find_device(self.devices)
        if d:
            return f"{d['name']} (disponible{'' if pref else ', choisi par défaut'})"
        if pref:
            return f"{pref.get('name')} (introuvable : ouvre Spotify sur cet appareil)"
        return "aucun ordinateur visible (ouvre l'application Spotify sur ton PC)"

    def _target_device(self):
        d = self._find_device(self._refresh_devices())
        if d is None:
            raise SpotifyError("device_gone" if self.preferred() else "no_device")
        if d.get("is_restricted"):
            raise SpotifyError("restricted", d.get("name"))
        return d

    # ---------------------------------------------------------------- etat de lecture
    def _poll_state(self):
        s = self.api.state() or {}
        dev, item, ctx = s.get("device") or {}, s.get("item") or {}, s.get("context") or {}
        summ = {"is_playing": bool(s.get("is_playing")), "device_id": dev.get("id"), "device_name": dev.get("name"),
                "volume": dev.get("volume_percent"), "supports_volume": dev.get("supports_volume", True),
                "context_uri": ctx.get("uri"), "track": item.get("name"), "track_id": item.get("id"),
                "artist": ", ".join(a.get("name", "") for a in item.get("artists") or []) or None,
                "progress_ms": s.get("progress_ms")}
        with self.lock:
            # juste apres une commande de volume, Spotify affiche encore l'ancien niveau : on garde celui envoye
            if self.vol_expect is not None and time.time() < self.vol_expect_until and summ["volume"] is not None:
                summ["volume"] = self.vol_expect
            self.st, self.st_t = summ, time.time()
        return summ

    def _set_volume(self, v, device_id):
        self.api.volume(v, device_id)
        with self.lock:
            self.vol_expect, self.vol_expect_until = v, time.time() + self.VOL_LAG_S
            self.st["volume"] = v

    def _fresh_state(self, max_age):
        return self.st if time.time() - self.st_t <= max_age else self._poll_state()

    def _wait_state(self, pred, timeout):
        end = time.time() + timeout
        while True:
            s = self._poll_state()
            if pred(s):
                return s
            if time.time() >= end:
                return None
            time.sleep(0.35)

    def playlist_by_uri(self, uri):
        return next((p for p in self.playlists if same_playlist(p["uri"], uri)), None)

    def summary(self):
        """Etat reel de la musique, transmis a l'ingenieur pour ses reponses."""
        if not self.connected:
            return {"spotify": "non connecte"}
        s = dict(self.st)
        pl = self.playlist_by_uri(s.get("context_uri"))
        name = pl["name"] if pl else ("Titres likés" if getattr(self, "liked_on", False) and not s.get("context_uri") else None)
        return {"spotify": "connecte", "en_lecture": bool(s.get("is_playing")), "playlist": name,
                "morceau": s.get("track"), "artiste": s.get("artist"), "appareil": s.get("device_name"),
                "volume_musique_pct": s.get("volume"),
                "nombre_de_playlists": len(self.playlists)}

    def stt_names(self, n=20):
        return [p["name"] for p in self.playlists[:n]] if self.connected else []

    # ---------------------------------------------------------------- commandes (pilote)
    def run(self, action, utt=None, reply=None, ask_volume=False, then=None):
        """Lance une commande dans le fil Spotify. Une meme demande n'est jamais executee deux fois.
        ask_volume : a la premiere musique lancee a la voix, Jona demande a quel volume la mettre.
        then : reglage de volume demande dans la meme phrase, applique une fois la lecture confirmee."""
        kind = action[0]
        key = (kind, action[1]["id"] if kind == "play" else repr(action[1:]))
        now = time.time()
        with self.lock:
            if utt is not None:
                if (utt, kind) in self.seen_utts:
                    log(f"commande {kind} ignoree : meme demande deja traitee")
                    return False
                self.seen_utts[(utt, kind)] = now
                while len(self.seen_utts) > 50:
                    self.seen_utts.popitem(last=False)
            if now - self.recent.get(key, 0.0) < (6.0 if kind == "play" else 2.0):
                log(f"commande {kind} ignoree : doublon a {now - self.recent[key]:.1f} s d'intervalle")
                return False
            self.recent[key] = now
        self.submit(self._job_action, action, reply or (lambda ok, text: None), ask_volume, then)
        return True

    def _volume_question(self):
        """« Le son est a 30 %, tu le veux a combien ? » : une fois par lancement de Jona, a la premiere musique."""
        s = self.st
        if self.vol_asked or s.get("volume") is None or not s.get("supports_volume", True):
            return ""
        self.vol_asked = True
        self.chat.ask_volume(time.time())
        return f" Le son est à {s['volume']} %, tu le veux à combien ?"

    def _job_action(self, action, reply, ask_volume=False, then=None):
        if then is not None or not ask_volume:
            self._job_action_1(action, reply, then)
            return
        said = []
        self._job_action_1(action, lambda ok, text: said.append((ok, text)))
        ok, text = said[-1]
        if ok and action[0] == "play":
            text += self._volume_question()
        reply(ok, text)

    def _job_action_1(self, action, reply, then=None):
        kind, dev, ok = action[0], None, False
        try:
            if not self.connected:
                raise SpotifyError("auth")
            if kind == "play":
                dev = self._target_device()
                ok, text = self._do_play(dev, action[1])
                if ok and then is not None and then[0] == "vol":
                    ok_v, text_v = self._do_volume(then[1])     # « …, musique a 60 % » dans la meme reponse
                    text = text.rstrip(".") + ", " + text_v[0].lower() + text_v[1:] if ok_v else text + " " + text_v
            elif kind == "resume":
                dev = self._target_device()
                ok, text = self._do_resume(dev)
            elif kind == "pause":
                ok, text = self._do_pause()
            elif kind in ("next", "prev"):
                ok, text = self._do_skip(kind)
            elif kind == "vol":
                ok, text = self._do_volume(action[1])
            elif kind == "what":
                ok, text = self._do_what()
            else:
                text = "Commande musicale inconnue."
        except SpotifyError as e:
            if e.kind == "premium":
                self.premium = False
            if e.kind == "auth":
                self.connected = False
                self._set_status("erreur", "La connexion Spotify a expiré ou a été révoquée : clique sur « Connecter Spotify ».")
            if e.kind == "rate":
                self.backoff_until = time.time() + e.retry
            text = explain(e, (dev or {}).get("name") or self.preferred().get("name"))
            log(f"commande {kind} : erreur Spotify {e.kind} {e.msg}")
        self.events.append((time.time(), kind, ok, text))
        log(f"commande {kind} : {'OK' if ok else 'ECHEC'} - {text}")
        if self.connected and kind in ("play", "resume") and self.premium is not None:
            self._update_status()
        reply(ok, text)

    def _do_play(self, dev, pl):
        if pl.get("liked"):
            return self._do_play_liked(dev)
        if pl.get("total") == 0:
            return False, f"La playlist « {spoken(pl['name'])} » est vide sur Spotify. Choisis-en une autre."
        cur = self._poll_state()
        if cur.get("is_playing") and same_playlist(cur.get("context_uri"), pl["uri"]):
            self.liked_on = False
            return True, f"{spoken(pl['name'])} tourne déjà."
        self.liked_on = False
        self.api.play(dev["id"], pl["uri"])
        st = self._wait_state(lambda s: s["is_playing"] and s["device_id"] == dev["id"] and same_playlist(s["context_uri"], pl["uri"]), 4.0)
        if st:
            self.premium, self.paused_by_us = True, False
            return True, random.choice(PLAY_OK).format(n=spoken(pl["name"]))
        return False, (f"J'ai envoyé la playlist à Spotify, mais la lecture n'a pas démarré sur « {dev['name']} ». Vérifie que "
                       "l'application Spotify est ouverte sur ce PC et connectée à ton compte.")

    def _do_play_liked(self, dev):
        try:
            uris = self.api.saved_tracks(150)
        except SpotifyError as e:
            if e.kind in ("restricted", "api") and e.status in (401, 403):
                log("titres likes : autorisation manquante (user-library-read)")
                return False, ("Pour tes titres likés, Spotify doit me donner une autorisation de plus : clique une fois sur "
                               "« Connecter Spotify » dans la fenêtre de Jona, puis redemande-les.")
            raise
        if not uris:
            return False, "Je ne trouve aucun titre liké sur ton compte Spotify."
        self.api.play_uris(dev["id"], uris)
        st = self._wait_state(lambda x: x["is_playing"] and x["device_id"] == dev["id"], 4.0)
        if st:
            self.premium, self.paused_by_us, self.liked_on = True, False, True
            return True, random.choice(PLAY_OK).format(n="tes titres likés")
        return False, (f"J'ai envoyé tes titres likés à Spotify, mais la lecture n'a pas démarré sur « {dev['name']} ». "
                       "Vérifie que l'application Spotify est ouverte sur ce PC.")

    def _do_resume(self, dev):
        s = self._poll_state()
        if s["is_playing"]:
            return True, "La musique joue déjà."
        self.api.play(dev["id"])
        if self._wait_state(lambda x: x["is_playing"], 3.0):
            self.premium, self.paused_by_us = True, False
            return True, "La musique reprend."
        return False, f"Spotify n'a pas repris la lecture sur « {dev['name']} »."

    def _do_pause(self):
        s = self._poll_state()
        if not s["is_playing"]:
            self.paused_by_us = False
            return True, "La musique est déjà en pause."
        self.api.pause(s["device_id"])
        self.paused_by_us = False                     # c'est ta decision : pas de reprise automatique
        if self._wait_state(lambda x: not x["is_playing"], 2.5):
            return True, "Musique en pause."
        return False, "Spotify n'a pas mis la musique en pause."

    def _do_skip(self, kind):
        s = self._poll_state()
        if not s["track_id"]:
            return False, "Aucune musique en cours sur Spotify."
        before, prog = s["track_id"], s.get("progress_ms") or 0
        (self.api.next if kind == "next" else self.api.previous)(s["device_id"])
        after = self._wait_state(lambda x: x["track_id"] != before or (kind == "prev" and (x.get("progress_ms") or 0) < min(prog, 3000)), 3.0)
        if after and after["track_id"] != before:
            return True, "Morceau suivant." if kind == "next" else "Morceau précédent."
        if after:
            return True, "Spotify a repris le morceau au début."
        return False, "Spotify n'a pas changé de morceau."

    def _do_volume(self, how):
        with self.lock:
            s = self._fresh_state(5.0)
            if not s.get("device_id"):
                return False, "Aucune musique active sur Spotify : lance d'abord une playlist."
            if not s.get("supports_volume", True):
                return False, f"« {s.get('device_name')} » ne permet pas de régler le volume à distance."
            base = self.saved_vol if (self.applied != "normal" and self.saved_vol is not None) else s.get("volume")
            base = 50 if base is None else base
            if isinstance(how, int):
                target = how
            else:                                     # « + », « - », « +10 », « -25 »
                step = int(how[1:] or 15)
                target = base + (step if how[0] == "+" else -step)
            target = int(max(0, min(100, target)))
            if self.applied != "normal" and self.saved_vol is not None:
                self.saved_vol = target               # appliquee des que je me tais
            else:
                self._set_volume(target, s["device_id"])
        return True, f"Musique à {target} %."

    def _do_what(self):
        s = self._poll_state()
        if not s["track"]:
            return True, "Rien ne joue sur Spotify en ce moment."
        pl = self.playlist_by_uri(s["context_uri"])
        txt = f"C'est « {spoken(s['track'])} »" + (f" de {spoken(s['artist'])}" if s["artist"] else "")
        txt += f", playlist {spoken(pl['name'])}." if pl else "."
        if not s["is_playing"]:
            txt += " En pause."
        return True, txt

    # ---------------------------------------------------------------- propositions spontanees
    def maybe_offer(self, now, calm):
        """Appele par l'ingenieur, sans acces reseau. Renvoie la phrase de proposition, ou None."""
        if not calm or not self.connected or not self.playlists or self.refused_session:
            return None
        if not self.profile.get("music_offers") or self.offers_session >= 2:
            return None
        if now - float(self.profile.get("music_refused_at") or 0) < self.REFUSAL_S or now - self.offer_t < self.OFFER_GAP_S:
            return None
        if self.chat.active(now) is not None or (self.st.get("is_playing") and now - self.st_t < 60):
            return None
        v = self.voice
        if v is not None and (v.hold or v.current is not None or v.q or now < v.awaiting_until or getattr(v, "silenced", False)):
            return None
        if now - self.last_busy < 8:
            return None
        self.offer_t, self.offers_session = now, self.offers_session + 1
        self.chat.offered(now)
        return random.choice(OFFERS)

    def refused(self):
        self.refused_session = True
        self.profile.set("music_refused_at", time.time())
        self.profile.save()
        log("proposition de musique refusee : plus de proposition spontanee pendant 12 h")

    # ---------------------------------------------------------------- priorite a la radio
    def _radio_busy(self):
        v = self.voice
        if v is None:
            return False, False
        cur, q = v.current, list(v.q)
        busy = bool(v.hold or cur is not None or q or time.time() < v.awaiting_until)
        crit = any(m is not None and m.pri == 0 and (m.kind or "").split(":")[0] in self.CRITICAL for m in q + [cur])
        try:
            crit = crit or bool(self.hold_fn())
        except Exception:
            pass
        return busy, crit

    def _radio_loop(self):
        last_poll = 0.0
        while True:
            time.sleep(0.05)
            try:
                now = time.time()
                self.radio_step(now)
                if self.connected and self.applied == "normal" and now - last_poll > self.POLL_S and now >= self.backoff_until:
                    last_poll = now
                    self._poll_state()
            except SpotifyError as e:
                self.backoff_until = time.time() + (e.retry if e.kind == "rate" else 5)
                log("radio/musique :", e.kind, e.msg)
                if e.kind == "auth":
                    self.connected = False
            except Exception as e:
                log("radio/musique erreur interne :", type(e).__name__, e)

    def radio_step(self, now):
        """Pause sur information critique puis reprise (option, active par defaut). Baisse pendant que Jona parle : option,
        desactivee par defaut ; sans elle, le volume de la musique n'est JAMAIS change automatiquement."""
        if not self.connected or now < self.backoff_until:
            return
        duck_on = bool(self.profile.get("music_duck"))
        crit_on = self.profile.get("music_crit_pause") is not False
        busy, crit = self._radio_busy()
        if busy:
            self.last_busy = now
        if crit and crit_on:
            self.last_crit = now
        if crit_on and self.last_crit and now - self.last_crit < self.CRIT_HOLD_S:
            want = "pause"
        elif duck_on and (busy or now - self.last_busy < self.RELEASE_S):
            want = "duck"
        else:
            want = "normal"
        if want == self.applied:
            return
        with self.lock:
            if want == "pause":
                self._to_pause()
            elif want == "duck":
                self._to_duck()
            else:
                self._to_normal()

    def _duck_now(self, s):
        vol = s.get("volume")
        if not s.get("is_playing") or vol is None or not s.get("supports_volume", True):
            return False
        target = max(3, round(vol * float(self.profile.get("music_duck_pct") or 30) / 100.0))
        if vol > target:
            self._set_volume(target, s["device_id"])
            self.saved_vol, self.ducked_to = vol, target
            log(f"musique baissee {vol} -> {target} % (radio)")
        return True

    def _to_duck(self):
        if self.applied == "pause":
            self._resume_if_ours()                    # le volume a ete baisse avant la pause : reprise en douceur
            self.applied = "duck"
            return
        s = self._fresh_state(self.POLL_S + 5)
        if not s.get("is_playing"):
            return                                    # pas de musique : rien a baisser
        self._duck_now(s)
        self.applied = "duck"

    def _to_pause(self):
        s = self._fresh_state(3.0)
        if s.get("is_playing"):
            if self.saved_vol is None and self.profile.get("music_duck"):
                self._duck_now(s)                     # (option baisse) a la reprise, la musique repartira basse
            self.api.pause(s.get("device_id"))
            self.paused_by_us = True
            self.st["is_playing"] = False
            log("musique en pause (information critique)")
        self.applied = "pause"

    def _resume_if_ours(self):
        if not self.paused_by_us:
            return
        self.paused_by_us = False
        s = self._poll_state()
        if s.get("is_playing") or not s.get("device_id"):
            return                                    # tu as relance toi-meme, ou plus rien d'actif
        self.api.play(s["device_id"])
        self.st["is_playing"] = True
        log("musique relancee apres l'information critique")

    def _to_normal(self):
        if self.applied == "pause":
            self._resume_if_ours()
        if self.saved_vol is not None:
            s = self._poll_state()
            cur = s.get("volume")
            near = lambda a, b: a is not None and b is not None and abs(a - b) <= 2
            # Spotify affiche un nouveau volume avec ~2 s de retard : y relire l'ancien niveau n'est pas un reglage du pilote
            if near(cur, self.ducked_to) or near(cur, self.saved_vol):
                self._set_volume(self.saved_vol, s.get("device_id"))
                log(f"musique restauree a {self.saved_vol} %")
            else:
                log(f"volume de la musique modifie pendant la radio ({cur} %) : je le laisse")
        self.saved_vol = self.ducked_to = None
        self.applied = "normal"
