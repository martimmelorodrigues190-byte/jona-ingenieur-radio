# -*- coding: utf-8 -*-
"""Verification REELLE de la musique avec ton compte Spotify (a lancer apres « Connecter Spotify » dans la fenetre).

Parcours verifie sur le vrai Spotify : proposition, acceptation, annonce de tes playlists, choix a la voix (phrase dite par
une voix de synthese puis transcrite par la vraie transcription de Jona), lecture effective lue sur Spotify, question
« tu le veux a combien ? » et reglage du volume a la voix, volume jamais baisse quand Jona parle, pause sur information
critique sans toucher au volume, playlist ambigue, annulation, appareil indisponible.

Spotify doit etre ouvert sur ton PC, Assetto Corsa ferme (le test prend la main sur ta musique). Pendant le test le volume
de Spotify passe par 30 et 40 % ; a la fin, la lecture et le volume de depart sont remis. Jona ne parle pas (aucun son de
Jona). Cout : quelques transcriptions OpenAI (moins d'un centime).
Lancer : python test_spotify_reel.py"""
import array, io, os, random, re, subprocess, sys, tempfile, time, wave

if "acs.exe" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq acs.exe", "/NH"], capture_output=True, text=True).stdout.lower():
    print("Assetto Corsa est ouvert : ce test prendrait la main sur ta musique en pleine session. Relance-le apres.")
    sys.exit(4)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
for _s in (sys.stdout, sys.stderr):      # emojis dans les noms de playlists : la console Windows ne doit pas planter
    try:
        _s.reconfigure(errors="replace")
    except Exception:
        pass
import jona_core as J
import jona_spotify as S

TMP = tempfile.mkdtemp(prefix="jona_spotify_reel_")
J.RADIO_FILE = os.path.join(TMP, "radio.log")
J.TRACK_FILE = os.path.join(TMP, "donnees_circuits.json")
LOGS = []
S.set_logger(lambda *a: LOGS.append(" ".join(str(x) for x in a)))
heard = []
J.radio = lambda who, text: heard.append((who, text))
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("OK   " if cond else "ECHEC") + f" {name}" + (f" -> {detail}" if detail else ""))


class M:
    def __init__(self, pri, kind):
        self.pri, self.kind = pri, kind


class SilentVoice:
    """Remplace la voix de Jona : note ce qu'il dirait, ne joue rien."""
    def __init__(self):
        self.hold, self.current, self.q, self.awaiting_until, self.silenced, self.streaming = False, None, [], 0.0, False, None
        self.msgs, self.said = [], []

    def say(self, text, pri=1, kind=None, emotion="neutre", valid=None, t_detect=None, topic=None, style=None, source=None, meta=None):
        self.msgs.append(text)
        print(f"      Jona : {text}")

    def answer_ready(self):
        pass

    def apply_volume(self):
        pass

    def purge(self, *a, **k):
        pass


prof = J.Profile(os.path.join(TMP, "profil.json"))   # copie : ton vrai profil n'est jamais modifie par le test
prof.data.update(J.Profile().data)
prof.data["music_duck"], prof.data["music_crit_pause"] = False, True      # reglages par defaut verifies ici
m = S.Music(prof, None, start_threads=False)
print("connexion a Spotify (jeton chiffre de ce PC)...")
m._job_start()
print(f"  {m.status} - {m.detail}")
if not m.connected:
    print("\nSpotify n'est pas connecte : ouvre la fenetre de Jona, onglet Musique, puis « Connecter Spotify ».")
    sys.exit(2)
names = [p["name"] for p in m.playlists]
check("compte et playlists reels lus", m.user and len(names) > 0, f"{m.user}, {len(names)} playlists : {', '.join(names[:8])}")
print("  appareils :", ", ".join(f"{d['name']} ({d['type']}{', actif' if d.get('is_active') else ''})" for d in m.devices) or "aucun")
dev = m._find_device(m.devices)
if not dev:
    print("\nAucun ordinateur visible dans Spotify : ouvre l'application Spotify sur ce PC, puis relance ce test.")
    sys.exit(3)
check("ton PC visible comme appareil Spotify", dev is not None, f"{dev['name']} ({dev['type']})")

# compteur des commandes envoyees a Spotify (pour verifier qu'aucune lecture n'est lancee a tort)
sent = []
_call = m.api.call


def counted(method, path, query=None, body=None):
    sent.append((method, path.split("?")[0]))
    return _call(method, path, query, body)


m.api.call = counted


def plays():
    return sum(1 for x in sent if x == ("PUT", "/v1/me/player/play"))


s0 = m._poll_state()
start = {"playing": s0["is_playing"], "volume": s0["volume"] if s0["volume"] is not None else dev.get("volume_percent"),
         "device": s0["device_id"]}
print(f"  etat de depart : {'lecture' if s0['is_playing'] else 'arret'}, volume {s0['volume']}, appareil {s0['device_name']}")
if s0["is_playing"]:
    m.api.pause(s0["device_id"])
    time.sleep(0.8)
    m._poll_state()

ai = J.OpenAI(J.load_api_key())
voice = SilentVoice()
m.voice = voice
eng = J.Engineer(ai, voice, prof, J.Phrases(os.path.join(TMP, "r.json")))
eng.music = m
m.hold_fn = lambda: eng.phase == "incident"


def wav_of(text):
    """Phrase dite par une voix de synthese, convertie comme le micro (16 kHz)."""
    pcm = array.array("h", ai.speech_pcm(text, "alloy", "neutre", 1.0, "consigne"))
    xs = [v / 32768.0 for v in pcm]
    for f in (J._Biquad("lp", 7000), J._Biquad("lp", 7000)):
        xs = f.run(xs)
    n = int(len(xs) / 1.5) - 1
    out = array.array("h", (int(max(-32767, min(32767, 32768 * (xs[int(i * 1.5)] * (1 - (i * 1.5) % 1) + xs[int(i * 1.5) + 1] * ((i * 1.5) % 1)))))
                            for i in range(n)))
    noise = array.array("h", (random.randint(-60, 60) for _ in range(int(16000 * 0.3))))
    bio = io.BytesIO()
    with wave.open(bio, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes((noise + out + noise).tobytes())
    return bio.getvalue()


def pilot(text):
    """Le pilote parle (voix de synthese) -> vraie transcription -> Jona -> Spotify."""
    n = len(voice.msgs)
    print(f"  Pilote (voix) : « {text} »")
    heard.clear()
    eng.handle_speech(wav_of(text), eng.stt_prompt(), None, time.time())
    m.drain(20)
    got = [t for w, t in heard if w.startswith("Pilote")]
    print(f"      transcrit : « {got[-1] if got else '?'} »")
    return voice.msgs[n:]


# ---------------------------------------------------------------- 1. proposition -> lecture effective
eng.phase, eng.load = "attente", "calme"
m.last_busy, m.offer_t, m.refused_session = 0.0, 0.0, False
prof.data["music_refused_at"], prof.data["music_offers"] = 0, True
eng.music_moment(time.time(), True, 0)
check("proposition au moment calme", voice.msgs and voice.msgs[-1] in S.OFFERS, voice.msgs[-1] if voice.msgs else "")
r = pilot("Oui, vas-y !")
group = list(m.chat.group)
check("acceptation -> annonce de playlists reelles (par petits groupes)", r and group and all(p["name"] in names for p in group)
      and len(group) <= 3, r[-1] if r else "")
target = group[1] if len(group) > 1 else group[0]
r = pilot("La deuxième" if len(group) > 1 else "La première")
st = m._poll_state()
check("choix a la voix -> lecture effective sur ton PC (lue sur Spotify)",
      st["is_playing"] and st["device_id"] == dev["id"] and S.same_playlist(st["context_uri"], target["uri"]),
      f"{target['name']} | en lecture={st['is_playing']} sur {st['device_name']} | morceau : {st['track']}")
check("confirmation breve avec le bon nom", r and S.spoken(target["name"]) in r[-1], r[-1] if r else "")
check("premiere musique -> Jona demande a combien mettre le son", r and "tu le veux à combien" in r[-1], r[-1] if r else "")

# ---------------------------------------------------------------- 2. volume pendant que Jona parle
def reported_volume(cond, limit=5.0):
    """Spotify n'affiche le nouveau volume qu'environ 2 s apres la commande : on attend qu'il apparaisse."""
    end, v = time.time() + limit, None
    while time.time() < end:
        v = m.api.state()
        v = ((v or {}).get("device") or {}).get("volume_percent")
        if v is not None and cond(v):
            break
        time.sleep(0.3)
    return v


m.api.volume(55, dev["id"])                 # depart different de la reponse : sinon un echec passerait pour une reussite
reported_volume(lambda v: v == 55)
m.st["volume"] = 55
r = pilot("Mets-la à quarante pour cent")
v_ans = reported_volume(lambda v: v == 40)
check("reponse « Mets-la a quarante pour cent » (voix) -> 55 -> 40 % (lu sur Spotify)", v_ans == 40 and r and "40 %" in r[-1],
      f"{r[-1] if r else ''} | Spotify {v_ans} %")
m.api.volume(30, dev["id"])
reported_volume(lambda v: v == 30)
m.st["volume"] = 30
r = pilot("Monte un peu la musique")
v40 = reported_volume(lambda v: v == 40)
check("« Monte un peu la musique » -> 30 + 10 = 40 % (lu sur Spotify)", v40 == 40, f"{r[-1] if r else ''} | Spotify {v40} %")
m.api.volume(30, dev["id"])
reported_volume(lambda v: v == 30)

# ---------------------------------------------------------------- 2. Jona parle : le volume n'est plus jamais baisse tout seul
t = time.time()
voice.current = M(1, "pos")
for k in range(6):
    m.radio_step(t + k * 0.5)
    time.sleep(0.5)
voice.current = None
m.radio_step(time.time())
time.sleep(2.5)
v_after_talk = reported_volume(lambda v: v == 30, 1.0)
check("Jona parle -> volume de la musique inchange (30 %)", v_after_talk == 30, f"{v_after_talk} %")

# ---------------------------------------------------------------- 3. information critique
voice.q = [M(0, "incident")]
t = time.time()
m.radio_step(t)
time.sleep(1.0)
paused = not m._poll_state()["is_playing"]
voice.q = []
time.sleep(m.CRIT_HOLD_S + 0.3)
m.radio_step(time.time())
v_after = reported_volume(lambda v: v == 30)
s_after = m._poll_state()
check("information critique -> musique en pause", paused)
check("ensuite -> reprise, volume intact", s_after["is_playing"] and v_after == 30,
      f"lecture={s_after['is_playing']}, volume {v_after} %")

# ---------------------------------------------------------------- 4. playlist ambigue (si ton compte en a)
words = {}
for p in m.playlists:
    for w in set(S.norm(p["name"]).split()):
        if len(w) >= 3 and w not in S.STOP and not w.isdigit():
            words.setdefault(w, []).append(p["name"])
amb = sorted(((w, ns) for w, ns in words.items() if len(ns) >= 2), key=lambda x: (len(x[1]), -len(x[0])))
same = [n for n in set(names) if names.count(n) >= 2]
if same or amb:
    word = (S.strip_cmd(S.norm(same[0])) or same[0]) if same else amb[0][0]
    r = pilot(f"Mets ma playlist {word}")
    check("playlist ambigue -> precision courte", m.chat.mode == "disambig" and r and "?" in r[-1], r[-1] if r else "")
    r = pilot("Annule")
    check("... puis « annule »", m.chat.mode is None)
else:
    print("  (aucune playlist ambigue dans ton compte : ce cas reste verifie seulement en simulation)")

# ---------------------------------------------------------------- 5. annulation
before = plays()
r = pilot("Mets de la musique")
r2 = pilot("Annule")
check("annulation : aucune lecture lancee", plays() == before and m.chat.mode is None and r2 and r2[-1] in S.CANCELS,
      r2[-1] if r2 else "")

# ---------------------------------------------------------------- 6. appareil indisponible
saved = prof.data.get("spotify_device")
prof.data["spotify_device"] = {"id": "appareil-inexistant", "name": "Enceinte de test", "type": "Speaker"}
before = plays()
other = next((p for p in m.playlists if p["id"] != target["id"] and p.get("total") != 0 and names.count(p["name"]) == 1
              and S.norm(p["name"])), target)
m.recent.clear()
m.chat.reset()
eng.answer(f"Mets ma playlist {other['name']}", None, t_detect=time.time())
m.drain(20)
check("appareil indisponible -> explication precise, rien d'annonce a tort", plays() == before and voice.msgs
      and "n'est pas disponible" in voice.msgs[-1], voice.msgs[-1] if voice.msgs else "")
prof.data["spotify_device"] = saved

# ---------------------------------------------------------------- 7. doublon
m.recent.clear()
nb = sum(1 for x in sent if x == ("POST", "/v1/me/player/next"))
utt = time.time()
m.run(("next",), utt=utt)
m.run(("next",), utt=utt)
m.drain(20)
check("meme demande deux fois -> une seule commande", sum(1 for x in sent if x == ("POST", "/v1/me/player/next")) == nb + 1)

# ---------------------------------------------------------------- remise en etat
s = m._poll_state()
if s["is_playing"] and not start["playing"]:
    m.api.pause(s["device_id"])
if start["volume"] is not None and s["device_id"]:
    try:
        m.api.volume(start["volume"], s["device_id"])
    except S.SpotifyError as e:
        print("  volume de depart non remis :", e.kind)
print(f"  remis : {'lecture' if start['playing'] else 'pause'}, volume {start['volume']}")
check("aucun jeton dans les journaux", not any(re.search(r"[A-Za-z0-9_\-]{60,}", l) for l in LOGS))
n_ok = sum(1 for _, ok, _ in results if ok)
print(f"\n{n_ok}/{len(results)} verifications reussies sur le vrai Spotify")
sys.exit(0 if n_ok == len(results) else 1)
