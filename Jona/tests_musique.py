# -*- coding: utf-8 -*-
"""Tests de l'integration Spotify, avec un faux serveur Spotify qui imite l'API officielle (memes chemins, memes codes
d'erreur). Aucun appel reseau, aucun son. Lancer : python tests_musique.py"""
import collections, json, os, sys, tempfile, threading, time, urllib.parse, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jona_core as J
import jona_spotify as S

TMP = tempfile.mkdtemp(prefix="jona_musique_")
J.CACHE_DIR = TMP
J.RADIO_FILE = os.path.join(TMP, "radio.log")
J.TRACK_FILE = os.path.join(TMP, "donnees_circuits.json")
J.LOG_FILE = os.path.join(TMP, "jona.log")
LOGS = []
S.set_logger(lambda *a: LOGS.append(" ".join(str(x) for x in a)))
FAKE_TOKEN = "BQ" + "x" * 150
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("OK   " if cond else "ECHEC") + f" {name}" + (f" -> {detail}" if detail else ""))


# ----------------------------------------------------------------------------- faux serveur Spotify
def pl(i, name, total, owner_id="martim_test", owner_name="Martim", old_format=False):
    box = {"href": f"https://api.spotify.com/v1/playlists/p{i}/items", "total": total}
    d = {"id": f"p{i}", "uri": f"spotify:playlist:p{i}", "name": name, "owner": {"id": owner_id, "display_name": owner_name}}
    d["tracks" if old_format else "items"] = box
    return d


PLAYLISTS = [pl(1, "Racing", 42), pl(2, "Rock Classics", 120), pl(3, "Rock FR", 35), pl(4, "Chill du dimanche", 18, old_format=True),
             pl(5, "Années 80", 60), pl(6, "Lo-fi Beats 🎧", 200, "lofigirl", "Lofi Girl"), pl(7, "Racing", 50, "spotify", "Spotify"),
             pl(8, "Vide", 0)]
PC = {"id": "dev-pc", "name": S.PC_NAME or "GALAXIAPC", "type": "Computer", "is_active": False, "is_restricted": False,
      "volume_percent": 60, "supports_volume": True}
PHONE = {"id": "dev-phone", "name": "Téléphone de Martim", "type": "Smartphone", "is_active": False, "is_restricted": False,
         "volume_percent": 80, "supports_volume": True}


class FakeSpotify:
    def __init__(self, devices=(PC, PHONE), premium=True, start_works=True, delay=0.0, library=True):
        self.devices = [dict(d) for d in devices]
        self.library, self.uris, self.extra_playlists = library, None, []
        self.premium, self.start_works, self.delay = premium, start_works, delay
        self.active, self.playing, self.context, self.track, self.progress = None, False, None, 0, 0
        self.calls, self.lock = [], threading.Lock()

    def dev(self, did):
        return next((d for d in self.devices if d["id"] == did), None)

    def __call__(self, method, path, body, token):
        if self.delay:
            time.sleep(self.delay)
        u = urllib.parse.urlparse(path)
        q = {k: v[0] for k, v in urllib.parse.parse_qs(u.query).items()}
        with self.lock:
            self.calls.append((method, u.path, q, body))
            return self.route(method, u.path, q, body, token)

    def ok(self, data=None, status=200):
        return (status, {}, json.dumps(data).encode()) if data is not None else (204, {}, b"")

    def err(self, status, msg, reason=None):
        e = {"status": status, "message": msg}
        if reason:
            e["reason"] = reason
        return status, {}, json.dumps({"error": e}).encode()

    def route(self, method, p, q, body, token):
        if token != FAKE_TOKEN:
            return self.err(401, "The access token expired")
        if p == "/v1/me":
            return self.ok({"id": "martim_test", "display_name": "Martim"})       # sans « product » (fevrier 2026)
        if p == "/v1/me/playlists":
            items = PLAYLISTS + self.extra_playlists
            return self.ok({"items": items, "next": None, "total": len(items)})
        if p == "/v1/me/tracks":
            if not self.library:
                return self.err(403, "Insufficient client scope")
            off = int(q.get("offset", 0))
            items = [{"track": {"uri": f"spotify:track:like{i}", "name": f"Like {i}"}} for i in range(off, min(off + 50, 120))]
            nxt = f"https://api.spotify.com/v1/me/tracks?offset={off + 50}&limit=50" if off + 50 < 120 else None
            return self.ok({"items": items, "next": nxt, "total": 120})
        if p == "/v1/me/player/devices":
            return self.ok({"devices": [dict(d, is_active=(d["id"] == self.active)) for d in self.devices]})
        if p == "/v1/me/player" and method == "GET":
            d = self.dev(self.active)
            if not d:
                return self.ok(None)
            item = ({"id": f"t{self.track}", "name": f"Titre {self.track}", "artists": [{"name": "Artiste"}]}
                    if (self.context or self.uris) else None)
            return self.ok({"is_playing": self.playing, "progress_ms": self.progress, "device": dict(d, is_active=True),
                            "context": {"uri": self.context} if self.context else None, "item": item})
        if not self.premium and method in ("PUT", "POST") and p.startswith("/v1/me/player"):
            return self.err(403, "Player command failed: Premium required", "PREMIUM_REQUIRED")
        did = q.get("device_id") or self.active
        if p == "/v1/me/player/play":
            if not self.dev(did):
                return self.err(404, "Device not found", "NO_ACTIVE_DEVICE")
            if self.start_works:
                self.active = did
                if body and body.get("context_uri"):
                    self.context, self.track, self.progress, self.uris = body["context_uri"], 0, 0, None
                elif body and body.get("uris"):
                    self.context, self.track, self.progress, self.uris = None, 0, 0, list(body["uris"])
                self.playing = True
            return self.ok(None)
        if not self.dev(did):
            return self.err(404, "Player command failed: No active device found", "NO_ACTIVE_DEVICE")
        if p == "/v1/me/player/pause":
            if not self.playing:
                return self.err(403, "Player command failed: Restriction violated", "UNKNOWN")
            self.playing = False
            return self.ok(None)
        if p in ("/v1/me/player/next", "/v1/me/player/previous"):
            self.track += 1 if p.endswith("next") else -1
            self.progress = 0
            return self.ok(None)
        if p == "/v1/me/player/volume":
            self.dev(did)["volume_percent"] = int(q["volume_percent"])
            return self.ok(None)
        return self.err(404, "Service not found")

    def n(self, path, method=None):
        return sum(1 for m, p, q, b in self.calls if p == path and (method is None or m == method))

    def volume(self):
        return (self.dev(self.active) or {}).get("volume_percent")


class FakeAuth:
    def __init__(self):
        self.client_id = "0" * 32
        self.cancel = threading.Event()

    def has_token(self):
        return True

    def access_token(self, force=False):
        return FAKE_TOKEN

    def logout(self):
        pass


class Radio:
    """Les attributs de la voix que lit la musique (file, message en cours, bouton, attente de reponse)."""
    def __init__(self):
        self.hold, self.current, self.q, self.awaiting_until, self.silenced = False, None, [], 0.0, False


class M:
    def __init__(self, pri, kind):
        self.pri, self.kind = pri, kind


class RecVoice(Radio):
    def __init__(self):
        super().__init__()
        self.msgs, self.said, self.streaming = [], collections.deque(maxlen=12), None

    def say(self, text, pri=1, kind=None, emotion="neutre", valid=None, t_detect=None, topic=None, style=None, source=None, meta=None):
        self.msgs.append({"text": text, "pri": pri, "kind": kind})

    def answer_ready(self):
        pass

    def apply_volume(self):
        pass

    def purge(self, kinds, stop_current=True):
        pass

    def texts(self):
        return [m["text"] for m in self.msgs]


class SttAI:
    def __init__(self, fast, precise=None):
        self.fast, self.precise, self.prompts = fast, precise or fast, []

    def transcribe(self, wav, prompt, model=None, channel="stt"):
        self.prompts.append(prompt)
        time.sleep(0.05 if model == J.CFG["stt_model"] else 0.15)
        return self.fast if model == J.CFG["stt_model"] else self.precise

    def chat(self, messages, **kw):
        return "Réponse course."


def make(fake=None, threads=False, profile_name="p.json", voice=None):
    fake = fake or FakeSpotify()
    prof = J.Profile(os.path.join(TMP, profile_name))
    voice = voice or RecVoice()
    api = S.SpotifyAPI(FakeAuth().access_token, transport=fake)
    m = S.Music(prof, voice, auth=FakeAuth(), api=api, start_threads=threads)
    if not threads:
        m._job_start()
    eng = J.Engineer(SttAI("x"), voice, prof, J.Phrases(os.path.join(TMP, "r_" + profile_name)))
    eng.music = m
    m.hold_fn = lambda: eng.phase == "incident"
    return fake, m, eng, voice


def say_pilot(eng, text):
    """Comme une question au bouton : l'ingenieur traite, puis le fil Spotify execute (ici dans le fil du test)."""
    n = len(eng.voice.msgs)
    eng.answer(text, None, t_detect=time.time())
    eng.music.drain()
    return eng.voice.texts()[n:]


# ----------------------------------------------------------------------------- 1. connexion et donnees reelles
def test_connection():
    fake, m, eng, v = make()
    names = [p["name"] for p in m.playlists]
    check("connexion : compte et playlists lus sur Spotify", m.connected and m.user == "Martim" and len(names) == 8, m.status)
    check("playlists : noms exacts, nouveau champ « items » et ancien « tracks » compris",
          names[0] == "Racing" and m.playlists[3]["total"] == 18 and m.playlists[1]["total"] == 120)
    check("playlists : proprietaire connu (les tiennes / suivies)", m.playlists[0]["own"] and not m.playlists[6]["own"]
          and m.playlists[6]["owner"] == "Spotify")
    check("appareil : ton PC choisi par defaut", "disponible" in m.device_state() and PC["name"] in m.device_state(), m.device_state())
    m.choose_device(PHONE)
    m2 = make(profile_name="p.json")[1]
    check("appareil : choix conserve apres redemarrage", m2.preferred().get("id") == "dev-phone")
    check("jeton jamais dans les journaux", not any(FAKE_TOKEN in l or FAKE_TOKEN[:60] in l for l in LOGS))


def test_token_store_and_login():
    store = S.TokenStore(os.path.join(TMP, "jeton.bin"))
    store.save({"refresh_token": "AQ-secret-de-test-123", "access_token": FAKE_TOKEN})
    raw = open(store.path, "rb").read()
    check("jeton chiffre par Windows (DPAPI) sur le disque", b"AQ-secret" not in raw and store.load()["refresh_token"] == "AQ-secret-de-test-123")
    store.clear()
    check("jeton supprime a la deconnexion", store.load() is None)
    # parcours OAuth complet avec le vrai petit serveur local : le « navigateur » revient sur 127.0.0.1:8898/callback
    seen = {}

    def browser(url):
        q = dict(urllib.parse.parse_qsl(urllib.parse.urlparse(url).query))
        seen.update(q)

        def back():
            time.sleep(0.3)
            urllib.request.urlopen(f"{S.REDIRECT_URI}?code=CODE123&state={urllib.parse.quote(q['state'])}", timeout=5).read()
        threading.Thread(target=back, daemon=True).start()

    posted = []

    def post(form):
        posted.append(form)
        return 200, {"access_token": FAKE_TOKEN, "refresh_token": "AQ-refresh", "expires_in": 3600, "scope": S.SCOPES}

    a = S.SpotifyAuth("0123456789abcdef0123456789abcdef", S.MemoryStore(), post=post)
    ok = a.login(open_url=browser, timeout=10)
    check("connexion OAuth PKCE : page Spotify officielle, retour local, jeton obtenu",
          ok and seen.get("code_challenge_method") == "S256" and seen.get("redirect_uri") == S.REDIRECT_URI
          and posted[0].get("code_verifier") and "client_secret" not in posted[0] and a.access_token() == FAKE_TOKEN)
    # deux programmes (fenetre de Jona + test) partagent le meme jeton : Spotify fait tourner le jeton de renouvellement
    shared = S.MemoryStore({"access_token": "A0", "expires_at": 0, "refresh_token": "R0", "client_id": "c" * 32})
    valid = {"R0"}
    n = [0]

    def rotate(form):
        if form["refresh_token"] not in valid:
            return 400, {"error": "invalid_grant", "error_description": "Invalid refresh token"}
        n[0] += 1
        valid.clear()
        valid.add(f"R{n[0]}")
        return 200, {"access_token": f"A{n[0]}", "refresh_token": f"R{n[0]}", "expires_in": 3600}

    app, test = S.SpotifyAuth("c" * 32, shared, post=rotate), S.SpotifyAuth("c" * 32, shared, post=rotate)
    t1 = test.access_token()                       # le test renouvelle : R0 n'est plus valable
    app.tok = dict(app.tok, expires_at=0)          # la fenetre a encore R0 en memoire et doit renouveler
    t2 = app.access_token()
    t3 = app.access_token(force=True)              # Spotify a refuse A1 : vrai renouvellement
    t4 = test.access_token(force=True)             # Spotify refuse A1 au test : il reprend A2 du disque sans renouveler
    check("jeton partage fenetre + test : aucun deconnecte l'autre", t1 == "A1" and t2 == "A1" and t3 == "A2"
          and t4 == "A2" and n[0] == 2 and shared.load() and shared.load()["refresh_token"] == "R2", f"{t1} {t2} {t3} {t4}")
    valid.clear()                                  # acces revoque sur le site de Spotify
    app.tok = dict(app.tok, expires_at=0)
    shared.save(dict(shared.load(), expires_at=0))
    try:
        app.access_token()
        revoked = False
    except S.SpotifyError as e:
        revoked = e.kind == "auth"
    check("acces revoque chez Spotify -> deconnecte proprement", revoked and shared.load() is None and not app.has_token())
    bad = S.SpotifyAuth("pas-un-id", S.MemoryStore())
    try:
        bad.login(open_url=lambda u: None, timeout=1)
        check("Client ID invalide refuse avant d'ouvrir le navigateur", False)
    except S.SpotifyError as e:
        check("Client ID invalide refuse avant d'ouvrir le navigateur", e.kind == "config", S.login_explain(e))


# ----------------------------------------------------------------------------- 2. parcours complet
def test_full_flow():
    fake, m, eng, v = make(profile_name="flow.json")
    # moment calme : au stand, voiture arretee, depuis plus de 20 s
    eng.phase, eng.load, eng.started = "attente", "calme", False
    t0 = time.time()
    calls0 = len(fake.calls)
    eng.music_moment(t0, eng.music_calm(False, 0.0, True), 20)
    check("proposition : pas avant 20 s de calme", not v.msgs)
    eng.music_moment(t0 + 21, eng.music_calm(False, 0.0, True), 20)
    offer = v.texts()[-1] if v.msgs else ""
    check("proposition au calme (au stand, a l'arret)", offer in S.OFFERS and v.msgs[-1]["kind"] == "music_offer", offer)
    check("proposition sans aucun appel reseau (telemetrie jamais ralentie)", len(fake.calls) == calls0)
    r = say_pilot(eng, "Oui, carrément")
    first = r[0] if r else ""
    shown = [p["name"] for p in m.chat.group]
    check("acceptation -> annonce de 3 playlists reelles", len(shown) == 3 and all(n in first for n in ("Racing", "Rock Classics", "Rock FR"))
          and "7 playlists" in first, first)
    r = say_pilot(eng, "Les suivantes")
    check("« les suivantes » -> groupe suivant (emoji retire pour la voix)", r and "Chill du dimanche" in r[0] and "Lo-fi Beats" in r[0]
          and "🎧" not in r[0], r)
    r = say_pilot(eng, "La deuxième")
    check("choix « la deuxième » -> Années 80 lancee sur le PC",
          fake.playing and fake.context == "spotify:playlist:p5" and fake.active == "dev-pc", f"{r} actif={fake.active}")
    check("confirmation breve du nom, apres verification de la lecture", r and "Années 80" in r[-1] and m.premium is True, r)


def test_choices():
    fake, m, eng, v = make(profile_name="choices.json")
    r = say_pilot(eng, "Mets ma playlist rock")
    check("playlist ambigue -> precision courte avec les noms", r and "Rock Classics ou Rock FR" in r[0] and m.chat.mode == "disambig", r)
    r = say_pilot(eng, "Rock FR")
    check("precision -> bonne playlist", fake.context == "spotify:playlist:p3", r)
    r = say_pilot(eng, "Lance la playlist Racing")
    check("meme nom deux fois -> distinction par proprietaire", r and "la tienne ou celle de Spotify" in r[0], r)
    r = say_pilot(eng, "Celle de Spotify")
    check("« celle de Spotify » -> la playlist suivie", fake.context == "spotify:playlist:p7", r)
    r = say_pilot(eng, "Mets ma playlist chill")
    check("formulation approximative (« chill ») reconnue", fake.context == "spotify:playlist:p4", r)
    r = say_pilot(eng, "Lance Spotify")
    check("« Lance Spotify » sans playlist -> il demande laquelle", r and "?" in r[0] and m.chat.mode == "choose", r)
    r = say_pilot(eng, "Combien d'essence il me reste ?")
    check("question de course pendant le choix : laissee a l'ingenieur, choix garde", m.chat.mode == "choose", r)
    r = say_pilot(eng, "Une autre")
    check("« une autre » -> autres propositions", r and "Chill du dimanche" in r[0], r)
    r = say_pilot(eng, "Annule")
    plays = fake.n("/v1/me/player/play")
    check("« annule » -> rien n'est lance", r and r[0] in S.CANCELS and m.chat.mode is None, r)
    r = say_pilot(eng, "La deuxième")
    check("apres annulation, « la deuxième » ne lance rien", fake.n("/v1/me/player/play") == plays)
    r = say_pilot(eng, "Mets ma playlist jazz manouche")
    check("playlist inexistante : jamais inventee, il propose les vraies", r and "Je ne trouve pas" in r[0] and "Racing" in r[0], r)
    say_pilot(eng, "Annule")
    r = say_pilot(eng, "Mets ma playlist vide")
    check("playlist vide sur Spotify : dit honnetement", r and "vide" in r[-1] and fake.context != "spotify:playlist:p8", r)


def test_commands():
    fake, m, eng, v = make(profile_name="cmd.json")
    say_pilot(eng, "Mets ma playlist chill")
    r = say_pilot(eng, "Morceau suivant")
    check("morceau suivant (verifie : le titre a change)", fake.track == 1 and r[-1] == "Morceau suivant.", r)
    r = say_pilot(eng, "Morceau précédent")
    check("morceau precedent", fake.track == 0 and r[-1] == "Morceau précédent.", r)
    r = say_pilot(eng, "Mets la musique en pause")
    check("pause (verifiee)", not fake.playing and r[-1] == "Musique en pause.", r)
    r = say_pilot(eng, "Reprends la musique")
    check("reprise (verifiee)", fake.playing and r[-1] == "La musique reprend.", r)
    vol_voice = eng.profile.get("volume"), eng.profile.get("amp_db")
    r = say_pilot(eng, "Monte la musique")
    check("« monte la musique » -> volume Spotify +15, voix de Jona inchangee",
          fake.volume() == 75 and (eng.profile.get("volume"), eng.profile.get("amp_db")) == vol_voice and r[-1] == "Musique à 75 %.", r)
    eng.profile.set("volume", 60)
    r = say_pilot(eng, "Parle plus fort")
    check("« parle plus fort » -> voix de Jona, musique inchangee", eng.profile.get("volume") == 80 and fake.volume() == 75
          and r[-1].startswith("Ma voix"), r)
    r = say_pilot(eng, "Mets la musique à 40")
    check("volume de la musique a une valeur precise", fake.volume() == 40, r)
    r = say_pilot(eng, "C'est quoi ce morceau ?")
    check("« c'est quoi ce morceau » -> donnees reelles de Spotify", r and "Titre 0" in r[-1] and "Chill du dimanche" in r[-1], r)


# ----------------------------------------------------------------------------- 3. erreurs : rien n'est annonce a tort
def test_errors():
    fake, m, eng, v = make(FakeSpotify(devices=()), profile_name="err1.json")
    r = say_pilot(eng, "Mets ma playlist chill")
    check("aucun appareil : action precise demandee, pas d'annonce de lecture",
          r and "Ouvre l'application Spotify sur ton PC" in r[-1] and fake.n("/v1/me/player/play") == 0, r)
    fake, m, eng, v = make(FakeSpotify(devices=(PHONE,)), profile_name="err2.json")
    m.choose_device(PC)
    r = say_pilot(eng, "Mets ma playlist chill")
    check("appareil choisi indisponible : nomme, solution donnee", r and PC["name"] in r[-1] and "n'est pas disponible" in r[-1], r)
    fake, m, eng, v = make(FakeSpotify(start_works=False), profile_name="err3.json")
    r = say_pilot(eng, "Mets ma playlist chill")
    check("commande acceptee mais lecture non demarree : pas de « c'est parti »",
          r and "n'a pas démarré" in r[-1] and not any("parti" in x or "lancé" in x for x in r), r)
    fake, m, eng, v = make(FakeSpotify(premium=False), profile_name="err4.json")
    r = say_pilot(eng, "Mets ma playlist chill")
    check("compte sans Premium : explique la regle de Spotify", r and "Premium" in r[-1] and m.premium is False, r)
    prof = J.Profile(os.path.join(TMP, "err5.json"))
    m = S.Music(prof, RecVoice(), auth=S.SpotifyAuth("", S.MemoryStore()), start_threads=False)
    eng = J.Engineer(SttAI("x"), m.voice, prof, J.Phrases(os.path.join(TMP, "r_err5.json")))
    eng.music = m
    r = say_pilot(eng, "Mets de la musique")
    check("Spotify non connecte : il dit ou cliquer", r and "Connecter Spotify" in r[0], r)


# ----------------------------------------------------------------------------- 4. priorite a la radio
def test_no_auto_volume():
    """Retour du pilote : la musique ne doit plus baisser toute seule. Par defaut, Jona ne touche jamais au volume."""
    fake, m, eng, v = make(profile_name="noduck.json")
    check("par defaut : baisse automatique desactivee", m.profile.get("music_duck") is False)
    say_pilot(eng, "Mets ma playlist chill")
    m._poll_state()
    sent = lambda: [c for c in fake.calls if c[1] == "/v1/me/player/volume"]
    n0 = len(sent())
    t = time.time()
    v.current = M(1, "pos")                        # Jona parle longtemps
    for k in range(10):
        m.radio_step(t + k * 0.5)
    v.current, v.hold = None, True                 # tu appuies sur le bouton
    m.radio_step(t + 6)
    v.hold = False
    m.radio_step(t + 9)
    check("Jona parle / bouton appuye -> volume jamais touche", fake.volume() == 60 and len(sent()) == n0, fake.volume())
    fake.dev("dev-pc")["volume_percent"] = 85      # tu montes le son toi-meme dans Spotify
    v.current = M(1, "pos")
    m.radio_step(t + 10)
    v.current = None
    m.radio_step(t + 13)
    check("volume monte a la main : jamais rebaisse", fake.volume() == 85 and len(sent()) == n0, fake.volume())
    v.q = [M(0, "incident")]                       # information critique : pause seulement, volume intact
    m.radio_step(t + 14)
    paused = not fake.playing
    v.q = []
    m.radio_step(t + 19)
    check("info critique -> pause puis reprise, volume intact (85 %)", paused and fake.playing and fake.volume() == 85
          and len(sent()) == n0, f"pause={paused}, volume {fake.volume()}")
    m.profile.set("music_crit_pause", False)
    v.q = [M(0, "incident")]
    m.radio_step(t + 25)
    v.q = []
    check("option « pause si info critique » decochee -> musique jamais coupee", fake.playing)


def test_volume_control():
    fake, m, eng, v = make(profile_name="vol.json")
    r = say_pilot(eng, "Mets ma playlist chill")
    check("premiere musique a la voix -> Jona demande le volume", r and "tu le veux à combien" in r[-1] and m.chat.mode == "volume",
          r[-1] if r else "")
    r = say_pilot(eng, "40")
    check("reponse « 40 » -> musique a 40 %", fake.volume() == 40 and r and "40 %" in r[-1], r[-1] if r else "")
    r = say_pilot(eng, "Mets ma playlist Racing")
    say_pilot(eng, "la mienne")
    check("ensuite : plus de question a chaque playlist", not any("combien" in x for x in v.texts()[-2:]), v.texts()[-1])
    cases = [("Monte la musique", 55), ("Baisse un peu la musique", 45), ("Mets la musique à 75% s'il te plaît, je ne l'entends pas", 75),
             ("Monte le son", 90), ("Baisse le son", 75), ("Je n'entends rien à la musique", 90), ("Mets la musique à fond", 100),
             ("Musique à soixante", 100), ("Volume de la musique sur 30", 30), ("La musique est trop forte", 15)]
    bad = []
    for text, want in cases:
        m.recent.clear()
        say_pilot(eng, text)
        if fake.volume() != want:
            bad.append(f"« {text} » -> {fake.volume()} au lieu de {want}")
    check("commandes de volume a la voix (valeur, plus, moins, un peu, a fond, « le son » quand la musique joue)", not bad,
          "; ".join(bad))
    n = len(v.texts())
    m.recent.clear()
    for text in ("Parle plus fort", "Monte ton volume, je t'entends pas"):
        say_pilot(eng, text)
    check("« parle plus fort » / « monte ton volume » -> la musique n'est pas touchee", fake.volume() == 15, v.texts()[n:])


def test_volume_in_same_sentence():
    fake, m, eng, v = make(profile_name="vol2.json")
    m.vol_asked = True
    r = say_pilot(eng, "Je veux ma playlist Années 80 mais plus de son s'il te plaît")
    check("« ma playlist … mais plus de son » -> lecture ET volume +15 (vu en course)",
          fake.playing and fake.context == "spotify:playlist:p5" and fake.volume() == 75 and r and "75 %" in r[-1], r[-1] if r else "")
    say_pilot(eng, "Mets la musique en pause")
    fake.playing = False
    m._poll_state()
    m.recent.clear()
    r = say_pilot(eng, "Mets de la musique à 40")
    r2 = say_pilot(eng, "La deuxième")
    check("« mets de la musique a 40 » -> choix de la playlist, puis lecture a 40 %",
          fake.playing and fake.volume() == 40 and r2 and "40 %" in r2[-1], (r[-1] if r else "") + " | " + (r2[-1] if r2 else ""))
    m.recent.clear()
    r = say_pilot(eng, "Mets la musique à 25")
    check("musique deja en cours : « mets la musique a 25 » -> volume seulement", fake.volume() == 25 and m.chat.mode is None,
          r[-1] if r else "")
    m.chat.ask_volume(time.time())
    n = len(v.texts())
    say_pilot(eng, "Il reste combien de tours, 5 ?")
    check("question de course pendant « tu le veux a combien ? » -> pas prise pour un volume", fake.volume() == 25, v.texts()[n:])
    m.chat.ask_volume(time.time())
    r = say_pilot(eng, "Trap")                     # vu en reel : « Trente » seul transcrit « Trap »
    r2 = say_pilot(eng, "Trente")
    check("reponse incomprise -> Jona redemande une fois, puis « Trente » -> 30 %",
          r and "pas compris le volume" in r[-1] and fake.volume() == 30, (r[-1] if r else "") + f" | {fake.volume()} %")
    m.chat.ask_volume(time.time())
    r = say_pilot(eng, "Tante pour sang")          # vu en reel : « Trente pour cent » mal transcrit -> on redemande
    check("reponse de 3 mots incomprise -> Jona redemande (pas de reponse de course a cote)", r and "pas compris le volume" in r[-1], r)
    m.chat.ask_volume(time.time())
    r = say_pilot(eng, "J'ai crevé")
    check("message de course court pendant la question -> pour l'ingenieur, pas pris pour un volume",
          m.chat.mode is None and not any("pas compris le volume" in x for x in r) and fake.volume() == 30, r)
    m.chat.ask_volume(time.time())
    check("pendant « tu le veux a combien ? », aucune liste de pourcentages dans la consigne de transcription (mesure reelle)",
          "%" not in eng.stt_prompt())
    r = say_pilot(eng, "C'est bien comme ça")
    check("« c'est bien comme ca » -> volume garde", fake.volume() == 30 and m.chat.mode is None, r)


def test_ducking():
    fake, m, eng, v = make(profile_name="duck.json")
    m.profile.set("music_duck", True)              # option « Baisser quand Jona parle » cochee
    m.vol_asked = True
    say_pilot(eng, "Mets ma playlist chill")
    m._poll_state()
    t = time.time()
    v.current = M(1, "pos")                        # Jona parle
    m.radio_step(t)
    check("Jona parle -> musique baissee (60 -> 18 %)", fake.volume() == 18 and m.applied == "duck", fake.volume())
    v.current = None
    m.radio_step(t + 0.6)
    check("pas de remontee entre deux phrases rapprochees", fake.volume() == 18)
    m.radio_step(t + 1.5)
    check("Jona se tait -> niveau precedent restaure (60 %)", fake.volume() == 60 and m.applied == "normal", fake.volume())
    # vrai Spotify : le nouveau volume n'apparait qu'environ 2 s apres la commande ; relire l'ancien niveau ne bloque rien
    real_state = m.api.state

    def stale():
        s = real_state()
        return dict(s, device=dict(s["device"], volume_percent=60)) if s and s.get("device") else s
    v.current = M(1, "pos")
    m.radio_step(t + 1.6)
    m.api.state = stale
    v.current = None
    m.radio_step(t + 1.7)
    m.radio_step(t + 3.0)
    m.api.state = real_state
    check("Spotify affiche encore l'ancien volume -> remontee quand meme (60 %)", fake.volume() == 60, fake.volume())
    # vu en course : juste apres la remontee, un releve de Spotify affiche encore le niveau baisse ; la baisse suivante
    # doit partir du vrai niveau (sinon la musique fond a chaque phrase : 30 -> 9 -> 3)

    def stale_low():
        s = real_state()
        return dict(s, device=dict(s["device"], volume_percent=18)) if s and s.get("device") else s
    m.api.state = stale_low
    m._poll_state()
    m.api.state = real_state
    v.current = M(1, "pos")
    m.radio_step(t + 3.2)
    low = fake.volume()
    v.current = None
    m.radio_step(t + 4.6)
    check("baisses successives : toujours depuis le vrai niveau (60 -> 18, jamais 18 -> 5)", low == 18 and fake.volume() == 60,
          f"{low} % puis {fake.volume()} %")
    # tu changes le volume a la main pendant qu'il parle : ton reglage est garde
    v.current = M(1, "pos")
    m.radio_step(t + 2)
    fake.dev("dev-pc")["volume_percent"] = 45
    v.current = None
    m.vol_expect_until = 0                         # (temps simule) le volume affiche par Spotify est de nouveau a jour
    m.radio_step(t + 4)
    check("volume change a la main pendant la radio : garde", fake.volume() == 45, fake.volume())
    # « monte la musique » pendant que Jona parle : applique a la remontee
    v.hold = True                                  # bouton appuye : musique baissee pour le micro
    m.radio_step(t + 5)
    check("bouton appuye -> musique baissee (reconnaissance de ta voix)", fake.volume() == round(45 * 0.3), fake.volume())
    v.hold = False
    m.run(("vol", "+"))
    m.drain()
    v.current = M(3, "music")
    m.radio_step(t + 5.5)
    v.current = None
    m.radio_step(t + 7)
    check("« monte la musique » pendant la radio -> 60 % a la remontee", fake.volume() == 60, fake.volume())
    # information critique : pause, puis reprise au niveau precedent
    v.q = [M(0, "incident")]
    m.radio_step(t + 8)
    check("information critique -> musique en pause", not fake.playing and m.applied == "pause")
    v.q = []
    m.radio_step(t + 9)
    check("pause tenue quelques secondes apres l'info critique", not fake.playing)
    m.radio_step(t + 12.5)
    check("puis reprise et volume restaure", fake.playing and fake.volume() == 60 and m.applied == "normal", fake.volume())
    eng.phase = "incident"
    m.radio_step(t + 13)
    eng.phase = "course"
    m.radio_step(t + 14)
    check("incident en cours -> musique en pause jusqu'a la fin", not fake.playing)
    m.radio_step(t + 18)
    check("fin d'incident -> reprise", fake.playing)
    v.q = [M(0, "flag")]
    m.radio_step(t + 20)
    check("drapeau (urgent mais court) -> baisse seulement, pas de pause", fake.playing and m.applied == "duck")
    v.q = []
    m.radio_step(t + 22)
    # pause decidee par toi : jamais relancee automatiquement
    say_pilot(eng, "Mets la musique en pause")
    v.q = [M(0, "incident")]
    m.radio_step(t + 30)
    v.q = []
    m.radio_step(t + 36)
    check("musique que tu as mise en pause : pas relancee par la radio", not fake.playing)


# ----------------------------------------------------------------------------- 5. propositions : moments et refus
def test_offers():
    fake, m, eng, v = make(profile_name="offers.json")
    t = time.time()
    eng.phase, eng.load, eng.started = "course", "intense", True
    check("pas de proposition en course (bataille, charge intense)", not eng.music_calm(True, 0.0, True))
    eng.load = "calme"
    check("pas de proposition pendant un arret au stand en course", not eng.music_calm(True, 0.0, True))
    eng.phase = "incident"
    check("pas de proposition pendant un incident", not eng.music_calm(False, 0.0, True))
    eng.phase, eng.started = "fini", True
    check("apres l'arrivee, voiture arretee : moment calme", eng.music_calm(True, 0.0, False))
    eng.phase, eng.started = "attente", False
    v.current = M(1, "pos")
    eng.music_moment(t, True, 0)
    check("pas de proposition pendant que Jona parle", not v.msgs)
    v.current = None
    m.last_busy = 0
    eng.music_moment(t + 30, True, 0)
    check("proposition au calme", len(v.msgs) == 1)
    r = say_pilot(eng, "Non merci")
    check("refus -> « OK, pas de musique »", r and r[0] in S.REFUSALS, r)
    eng.music_moment(t + 4000, True, 0)
    check("refus respecte : pas de nouvelle proposition (meme 1 h apres)", len(v.msgs) == 2)
    fake, m, eng, v = make(profile_name="offers2.json")
    eng.profile.set("music_offers", False)
    eng.music_moment(t, True, 0)
    check("option « propositions spontanees » decochee : aucune proposition", not v.msgs)
    eng.profile.set("music_offers", True)
    eng.music_moment(t, True, 0)
    say_pilot(eng, "Combien de tours ?")
    check("proposition ignoree : pas reposee avant 45 min", m.chat.mode == "offer")
    eng.music_moment(t + 60, True, 0)
    eng.music_moment(t + 1200, True, 0)
    check("une seule proposition dans les 45 min", sum(1 for x in v.msgs if x["kind"] == "music_offer") == 1)
    r = say_pilot(eng, "Mets de la musique")
    check("demande directe toujours possible (« Mets de la musique »)", r and "?" in r[0] and m.chat.mode == "choose", r)


# ----------------------------------------------------------------------------- 6. doublons et independance
def test_dedupe_and_speed():
    fake, m, eng, v = make(profile_name="dup.json")
    say_pilot(eng, "Mets ma playlist chill")
    eng.ai = SttAI("Morceau suivant")
    eng.handle_speech(b"wav", eng.stt_prompt(), None, 1234.5)
    m.drain()
    eng.answer("Morceau suivant", None, t_detect=1234.5)      # la meme demande traitee une 2e fois (relance)
    m.drain()
    check("meme demande reconnue deux fois -> une seule commande", fake.n("/v1/me/player/next") == 1, fake.n("/v1/me/player/next"))
    check("noms des playlists donnes a la transcription", " | " in eng.ai.prompts[0] and "Chill du dimanche" in eng.ai.prompts[0])
    say_pilot(eng, "Mets de la musique")
    eng.ai = SttAI("Racing")
    eng.handle_speech(b"wav", eng.stt_prompt(), None, 1300.0)
    m.drain()
    check("nom de playlist seul (« Racing ») pas pris pour un echo de la transcription", m.chat.mode == "disambig"
          or fake.context in ("spotify:playlist:p1", "spotify:playlist:p7"), v.texts()[-1])
    # Spotify lent (1,5 s par requete) : l'ingenieur rend la main tout de suite
    slow = FakeSpotify(delay=1.5)
    fake, m, eng, v = make(slow, threads=True, profile_name="slow.json")
    time.sleep(5)                                  # connexion (lecture du compte) dans le fil Spotify
    t0 = time.time()
    eng.answer("Mets ma playlist chill", None, t_detect=time.time())
    dt = time.time() - t0
    check("Spotify lent : l'ingenieur n'attend pas (traitement < 0,1 s)", dt < 0.1, f"{dt * 1000:.0f} ms")
    end = time.time() + 15
    while time.time() < end and not any("Chill" in x for x in v.texts()):
        time.sleep(0.1)
    check("... et confirme quand Spotify a vraiment lance", any("Chill" in x for x in v.texts()), v.texts())


def test_chat_phrases():
    fake, m, eng, v = make(profile_name="chat.json")
    c = m.chat
    cases = [("Mets de la musique", "choose"), ("Lance Spotify", "choose"), ("Musique s'il te plaît", None),
             ("Mets-moi la playlist Années 80", "play"), ("Baisse un peu la musique", "vol"), ("Coupe la musique", "pause"),
             ("Chanson suivante", "next"), ("Remets la musique", "resume"), ("Mets 20 litres", None), ("Parle plus fort", None),
             ("Annule l'arrêt", None), ("Combien d'écart avec Hamilton ?", None),
             ("Mes ma playlist Années 80", "play"),          # « Mets » transcrit « Mes » (vu sur le vrai test)
             ("Fais ma playlist « Années 80 »", "play"), ("Ma playlist Années 80", "play"),   # verbe deforme / perdu
             ("Tu me mets la playlist, s'il te plaît ?", "choose"),                         # vu en course : sans nom
             ("Tu peux mettre la playlist Années 80 ?", "play"),
             ("La playlist est trop forte", "vol"), ("Mes pneus sont comment ?", None), ("Mes temps au tour ?", None)]
    bad = []
    for text, want in cases:
        c.reset()
        r = c.handle(text)
        got = None if r is None else (r.action[0] if r.action else c.mode)
        if text == "Musique s'il te plaît":
            want = "choose"
        if text == "Remets la musique":
            want = "resume" if m.st.get("context_uri") else "choose"
        if got != want:
            bad.append(f"{text}: {got} au lieu de {want}")
    check("phrases reconnues (musique) / ignorees (course, stand, voix)", not bad, "; ".join(bad))
    check("nom dit a voix haute : « n°19 » -> « numéro 19 », emoji retire",
          S.spoken("Ma playlist n°19") == "Ma playlist numéro 19" and S.spoken("low cortisol house music 🏡") == "low cortisol house music",
          S.spoken("Ma playlist n°19"))


# ----------------------------------------------------------------------------- lot 4 : les vraies phrases de la course du 7 decembre
def make_real(**kw):
    fake = FakeSpotify(**kw)
    fake.extra_playlists = [pl(9, "Coups de cœur", 70), pl(10, "Ma playlist n°19", 33), pl(11, "Musique", 12)]
    fake, m, eng, v = make(fake, profile_name="real7.json")
    return fake, m, eng, v


def pilot(eng, text, gap=True):
    if gap:
        eng.music.recent.clear()            # en vrai, plusieurs secondes entre deux demandes (pas un doublon)
    return say_pilot(eng, text)


def test_lot4_liked_songs():
    fake, m, eng, v = make_real()
    r = pilot(eng, "Mes titres likés s'il te plaît")
    check("titres likes : « mes titres likés » lance la collection Titres likes",
          fake.playing and fake.uris and fake.uris[0] == "spotify:track:like0" and r and "titres likés" in r[-1], r)
    check("titres likes : l'IA sait ce qui joue", m.summary().get("playlist") == "Titres likés", str(m.summary()))
    r = pilot(eng, "Mets ma playlist de favoris s'il te plaît.")
    check("titres likes : « ma playlist de favoris » aussi (sans demander laquelle)", r and "titres likés" in r[-1]
          and "Laquelle" not in " ".join(r), r)
    r = pilot(eng, "Tu me mets la playlist Coups de cœur s'il te plaît.")
    check("titres likes : « Coups de cœur » reste ta vraie playlist", fake.context == "spotify:playlist:p9", f"{fake.context} {r}")
    fake2, m2, eng2, v2 = make_real(library=False)
    r = pilot(eng2, "Mes titres likés")
    check("titres likes : sans l'autorisation, Jona dit quoi faire (reconnecter une fois), sans rien inventer",
          r and "Connecter Spotify" in r[-1] and not fake2.playing, r)


def test_lot4_volume_phrases():
    fake, m, eng, v = make_real()
    pilot(eng, "Tu me mets la playlist Coups de cœur s'il te plaît.")
    pilot(eng, "Laisse comme ça.")
    vol0 = fake.volume()
    r = pilot(eng, "Je n'entends rien de la musique, tu peux monter le son s'il te plaît ?")
    check("volume : « je n'entends rien de la musique, tu peux monter le son ? » monte la musique",
          fake.volume() > vol0 and "Laquelle" not in " ".join(r), f"{vol0}->{fake.volume()} {r}")
    voice0 = (eng.profile.get("volume"), eng.profile.get("amp_db"))
    vol1, track1 = fake.volume(), fake.track
    r = pilot(eng, "Lance ma playlist Coups de cœur s'il te plaît. Et tu mets le son fort.")
    check("volume : « … Et tu mets le son fort » monte la musique, et la playlist en cours n'est pas relancee",
          fake.volume() > vol1 and fake.track == track1 and fake.n("/v1/me/player/play") == 1, f"{vol1}->{fake.volume()} {r}")
    pilot(eng, "Mets la musique à 50")
    vol2 = fake.volume()
    r1 = pilot(eng, "Monte le son de")
    r2 = pilot(eng, "La musique s'il te plaît.")
    check("volume : phrase coupee en deux (« Monte le son de » + « la musique ») = la musique, pas ma voix",
          vol2 == 50 and fake.volume() > vol2, f"{vol2}->{fake.volume()} {r1} {r2}")
    check("volume : la voix de Jona n'a pas bouge", (eng.profile.get("volume"), eng.profile.get("amp_db")) == voice0)
    eng.music.chat.mode = None
    pilot(eng, "Mets-moi un peu de musique.")
    ctx = fake.context
    r = pilot(eng, "Non, augmente le volume de la musique.")
    check("volume : pendant un choix, « augmente le volume de la musique » ne lance pas la playlist « Musique »",
          fake.context == ctx and fake.context != "spotify:playlist:p11", f"{fake.context} {r}")


def test_lot4_commands():
    fake, m, eng, v = make_real()
    pilot(eng, "Lance ma playlist n° 19")
    check("commandes : « ma playlist n° 19 »", fake.context == "spotify:playlist:p10")
    pilot(eng, "Tu me mets la playlist Coups de cœur s'il te plaît.")
    pilot(eng, "ma playlist numéro 19.")
    check("commandes : « ma playlist numéro 19 » (la playlist s'appelle « n°19 »)", fake.context == "spotify:playlist:p10")
    for phrase in ("Musique suivante", "Suivant s'il te plaît", "Passe au suivant"):
        t0 = fake.track
        r = pilot(eng, phrase)
        check(f"commandes : « {phrase} » = morceau suivant", fake.track == t0 + 1, r)
    for phrase in ("reprend ma musique", "Mes lectures sur ma playlist actuelle.", "Reprends"):
        pilot(eng, "Coupe la musique.")
        r = pilot(eng, phrase)
        check(f"commandes : « {phrase} » = reprise", fake.playing, r)


if __name__ == "__main__":
    for fn in (test_connection, test_token_store_and_login, test_full_flow, test_choices, test_commands, test_errors,
               test_no_auto_volume, test_volume_control, test_volume_in_same_sentence, test_ducking, test_offers,
               test_dedupe_and_speed, test_chat_phrases, test_lot4_liked_songs, test_lot4_volume_phrases, test_lot4_commands):
        try:
            fn()
        except Exception:
            import traceback
            traceback.print_exc()
            check(fn.__name__ + " (exception)", False)
    n_ok = sum(1 for _, ok, _ in results if ok)
    print(f"\n{n_ok}/{len(results)} verifications reussies")
    sys.exit(0 if n_ok == len(results) else 1)
