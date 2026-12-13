# -*- coding: utf-8 -*-
"""Tests automatiques de l'ingenieur (sans AC ni son reel). Lancer : python tests_jona.py [--reel]"""
import array, collections, json, math, os, sys, tempfile, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jona_core as J
import jona_phrases as PH

TMP = tempfile.mkdtemp(prefix="jona_tests_")
J.CACHE_DIR = TMP
J.RADIO_FILE = os.path.join(TMP, "radio.log")
J.TRACK_FILE = os.path.join(TMP, "donnees_circuits.json")
J.LOG_FILE = os.path.join(TMP, "jona.log")
REAL_TIME = time.time
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(("OK   " if cond else "ECHEC") + f" {name}" + (f" -> {detail}" if detail else ""))


# ----------------------------------------------------------------------------- faux composants
class FakePlayer:
    def __init__(self):
        self.plays, self.stops, self.vol, self.current = [], 0, 1.0, None

    def play(self, path):
        self.current = path
        self.plays.append((REAL_TIME(), path))

    def stop(self):
        self.stops += 1
        self.current = None

    def set_volume(self, f):
        self.vol = f
        return 0

    def get_volume(self):
        return self.vol


class FakeAI:
    def __init__(self, reply="ReÃ§u."):
        self.reply, self.prompts, self.tts = reply, [], {}

    def chat(self, messages, **kw):
        self.prompts.append(messages)
        return self.reply

    def chat_stream(self, messages, model, max_tokens=120, temperature=0.85, timeout=8, info=None, channel="chat"):
        """Comme le vrai modele en flux : le texte arrive par petits morceaux."""
        self.prompts.append(messages)
        self.models = getattr(self, "models", []) + [model]
        for i in range(0, len(self.reply), 6):
            time.sleep(0.01)
            yield self.reply[i:i + 6]
        if info is not None:
            info["finish"] = "stop"

    def speech_pcm(self, text, voice, emotion, speed=1.2, style="consigne"):
        n = int(J.RATE * min(4.0, 0.06 * len(text)))
        a = array.array("h", (int(9000 * math.sin(2 * math.pi * 220 * i / J.RATE)) for i in range(n)))
        path_key = text
        self.tts[path_key] = True
        return a.tobytes()


class FakeVoice:
    def __init__(self):
        self.msgs, self.purges, self.said, self.silenced = [], [], collections.deque(maxlen=12), False

    mute_level = 0

    def say(self, text, pri=1, kind=None, emotion="neutre", valid=None, t_detect=None, topic=None, style=None):
        if J.muted_out(self.mute_level, pri, kind):
            return
        self.msgs.append({"t": J.time.time(), "text": text, "pri": pri, "kind": kind, "emotion": emotion})

    def purge(self, kinds, stop_current=True):
        self.purges.append((J.time.time(), kinds))

    def prewarm(self, texts):
        pass

    def answer_ready(self):
        pass


def text_of(path, voice):
    for (t, e), p in voice._paths.items():
        if p == path:
            return t
    return None


# ----------------------------------------------------------------------------- 1. profil
def test_profile():
    path = os.path.join(TMP, "profil.json")
    p = J.Profile(path)
    p.set("engineer_name", "Marco")
    p.set("personal_context", "Je m'appelle Martim, 3 ans de sim racing, objectif : finir dans le top 5 sans erreur. "
                              "J'aime qu'on me chambre un peu.")
    p.set("volume", 73)
    p.save()
    q = J.Profile(path)
    check("profil : sauvegarde puis rechargement", q.get("engineer_name") == "Marco" and q.get("volume") == 73
          and "top 5" in q.get("personal_context"))
    eng = J.Engineer(FakeAI(), FakeVoice(), q, J.Phrases(os.path.join(TMP, "r1.json")))
    persona = eng.persona({"pilote": {"nom_dans_le_jeu": "Martim"}})
    check("profil : prenom et contexte utilises par l'IA", "Tu es Marco" in persona and "top 5" in persona)


# ----------------------------------------------------------------------------- 2. course simulee
class Sim:
    def __init__(self, n=8, laps=3):
        self.clock = [1000.0]
        J.time.time = lambda: self.clock[0]
        self.N, self.L = n, 5771.0
        self.v = FakeVoice()
        prof = J.Profile(os.path.join(TMP, "p_sim.json"))
        self.e = J.Engineer(FakeAI(), self.v, prof, J.Phrases(os.path.join(TMP, "r_sim.json")))
        self.e.pool = type("P", (), {"submit": lambda s, f: None})()  # pas d'appels IA en simulation
        self.s = J.Static()
        self.s.track, self.s.carModel, self.s.playerName, self.s.trackSPlineLength = "rt_suzuka", "ks_ferrari_488_gt3", "Martim", self.L
        self.names = ["Martim", "Engel", "Bell", "Estre", "Rigon", "Vanthoor", "Parente", "Rast"][:n]
        self.prog = [0.030, 0.050, 0.045, 0.040, 0.035, 0.025, 0.020, 0.015][:n]
        self.speed = [0.0] * n
        self.dmg, self.laps = 0.0, laps

    def step(self, dt, my_kmh, others, accg=0.0, yaw=0.0):
        self.clock[0] += dt
        self.speed[0] = my_kmh / 3.6
        for i in range(1, self.N):
            self.speed[i] = others[i] if isinstance(others, list) else others
        for i in range(self.N):
            self.prog[i] += self.speed[i] * dt / self.L
        g, p, c = J.Graphics(), J.Physics(), J.Cars()
        g.status, g.session, g.numberOfLaps = 2, 2, self.laps
        g.completedLaps, g.normalizedCarPosition = int(self.prog[0]), self.prog[0] % 1
        g.iCurrentTime, g.iLastTime, g.iBestTime = int((self.clock[0] - 1000) * 1000) % 130000, 130500, 130500
        g.distanceTraveled = self.prog[0] * self.L
        p.speedKmh, p.fuel, p.airTemp, p.roadTemp = my_kmh, 30.0, 26, 29
        p.accG[0], p.localAngularVel[1], p.carDamage[0] = accg, yaw, self.dmg
        for i in range(4):
            p.tyreCoreTemperature[i] = 80
        c.numVehicles = self.N
        order = sorted(range(self.N), key=lambda i: -self.prog[i])
        for rank, i in enumerate(order):
            vv = c.vehicleInfo[i]
            vv.isConnected, vv.driverName, vv.carModel = 1, self.names[i].encode(), b"ks_mercedes_amg_gt3"
            vv.lapCount, vv.splinePosition = int(self.prog[i]), self.prog[i] % 1
            vv.speedMS = self.speed[i]
            vv.carRealTimeLeaderboardPosition = rank
            vv.lastLapTimeMS, vv.bestLapMS = 131000 + i * 300, 130800 + i * 200
        self.e.update(self.clock[0], g, p, self.s, [(i, c.vehicleInfo[i]) for i in range(self.N)])

    def t(self):
        return self.clock[0]


def test_crash_then_overtakes():
    sim = Sim()
    for _ in range(30):
        sim.step(0.1, 0, 0)
    for _ in range(400):                      # depart, on remonte
        sim.step(0.1, 190, 50)
    pos_before = sim.e.state["pilote"]["position"]
    t_crash = sim.t()
    sim.dmg = 12
    sim.step(0.1, 60, 50, accg=5.0)           # choc
    for _ in range(80):                       # immobilise 8 s : plusieurs voitures passent
        sim.step(0.1, 3, 50)
    pos_low = sim.e.state["pilote"]["position"]
    for _ in range(40):
        sim.step(0.1, 90, 50)
    for _ in range(120):
        sim.step(0.1, 160, 50)
    t_back = next((t for t, e in sim.e.events if e == "retour en course"), None)
    after = [m for m in sim.v.msgs if m["t"] >= t_crash]
    first = after[0] if after else None
    during = [m for m in after if t_back is None or m["t"] < t_back]
    check("crash : premiere reaction = l'incident (prioritaire)", first and first["kind"] == "incident" and first["pri"] == 0,
          first and first["text"])
    check("crash : aucune annonce de depassement/ecart/tour pendant l'incident",
          not [m for m in during if m["kind"] in ("pos", "gap", "lap")], str([m["text"] for m in during]))
    check("crash : annonces secondaires purgees au debut de l'incident",
          any(abs(t - t_crash) < 1.0 and "pos" in k for t, k in sim.v.purges))
    check("crash : alerte trafic ou voie libre", any(m["kind"] == "traffic" for m in during),
          str([m["text"] for m in during if m["kind"] == "traffic"]))
    rec = [m for m in during if m["kind"] == "recover"]
    check("crash : bilan de reprise avec les places perdues", rec and f"P{pos_low}" in rec[0]["text"] or
          (rec and str(pos_low) in rec[0]["text"]), f"avant P{pos_before}, apres P{pos_low} : {rec and rec[0]['text']}")
    check("crash : retour en course apres la reprise", t_back is not None)
    n_inc = sum(1 for m in during if m["kind"] == "incident")
    check("crash : pas de reaction repetee au meme incident", n_inc == 1, f"{n_inc} annonce(s) d'incident")
    # on rattrape ensuite : les annonces reprennent
    for _ in range(900):
        sim.step(0.1, 200, 50)
    resumed = [m for m in sim.v.msgs if t_back and m["t"] > t_back and m["kind"] in ("pos", "gap", "lap")]
    check("crash : les infos de course reprennent ensuite", len(resumed) > 0, f"{len(resumed)} annonces apres reprise")
    return sim


# ----------------------------------------------------------------------------- 3-4. interruption / urgence
def make_voice(reply):
    J.time.time = REAL_TIME
    player, ai = FakePlayer(), FakeAI(reply)
    prof = J.Profile(os.path.join(TMP, "p_voice.json"))
    v = J.Voice(ai, prof, player)
    # chemin -> texte pour verifier ce qui a ete joue
    orig = v.audio_file
    v._paths = {}

    def af(text, emotion="neutre", style="consigne"):
        r = orig(text, emotion, style)
        v._paths[(text, emotion)] = r[0]
        return r
    v.audio_file = af
    eng = J.Engineer(ai, v, prof, J.Phrases(os.path.join(TMP, "r_v.json")))
    return v, eng, player, ai


def wait(cond, timeout=6):
    t = REAL_TIME()
    while REAL_TIME() - t < timeout:
        if cond():
            return True
        time.sleep(0.02)
    return False


def played_texts(v, player):
    return [text_of(p, v) for _, p in player.plays]


def test_interrupt():
    v, eng, player, ai = make_voice("Je termine sur les pneus : ils sont dans la fenÃªtre. Devant, c'est Engel Ã  1,2.")
    long_msg = "Pneus avant Ã  quatre-vingt-quinze degrÃ©s, pression parfaite, garde ce rythme encore deux tours."
    v.say(long_msg, 2, kind="tyres", topic="les pneus")
    ok = wait(lambda: v.current is not None)
    time.sleep(0.3)
    stops_before = player.stops
    t0 = REAL_TIME()
    v.pilot_press()
    cut_ms = (REAL_TIME() - t0) * 1000
    check("coupure : la voix s'arrete immediatement a l'appui", ok and player.stops > stops_before and v.current is None,
          f"{cut_ms:.1f} ms")
    v.say("Engel revient, cinq dixiÃ¨mes derriÃ¨re.", 1, kind="gap")
    time.sleep(0.6)
    check("coupure : rien ne parle pendant que le pilote parle", len(player.plays) == 1)
    v.pilot_release(expect_answer=True)
    time.sleep(0.6)
    check("coupure : la reponse au pilote passe avant les annonces secondaires", len(player.plays) == 1)
    it = v.take_interrupted()
    check("coupure : le sujet interrompu est memorise", it and it["text"] == long_msg and it["topic"] == "les pneus")
    eng.answer("C'est qui devant ?", it)
    sys_notes = " ".join(m["content"] for m in ai.prompts[-1] if m["role"] == "system")
    check("reprise : l'IA recoit la consigne 'Je termine surâ€¦, puis je reponds'",
          "Je termine sur les pneus" in sys_notes and "URGENTE" not in sys_notes)
    wait(lambda: len(player.plays) >= 2)
    texts = played_texts(v, player)
    check("reprise : la reponse est jouee juste apres", len(texts) >= 2 and texts[1].startswith("Je termine sur les pneus"),
          str(texts[1:2]))
    time.sleep(1.5)
    texts = played_texts(v, player)
    check("coupure : l'ancien audio n'est jamais rejoue", texts.count(long_msg) == 1, str(texts))


def test_urgent():
    v, eng, player, ai = make_voice("LÃ¨ve le pied et rentre doucement, je surveille le trafic.")
    v.say("Tour en 2 10 5. P7. Engel Ã  1,4 seconde. Encore 3 tours, garde ce rythme rÃ©gulier.", 2, kind="lap", topic="ton tour")
    wait(lambda: v.current is not None)
    time.sleep(0.2)
    v.pilot_press()
    v.pilot_release(expect_answer=True)
    it = v.take_interrupted()
    t0 = REAL_TIME()
    eng.answer("Urgent, j'ai plus de freins !", it)
    sys_notes = " ".join(m["content"] for m in ai.prompts[-1] if m["role"] == "system")
    check("urgence : reponse immediate, sujet precedent abandonne", "URGENTE" in sys_notes and "Je termine" not in sys_notes)
    wait(lambda: len(player.plays) >= 2)
    texts = played_texts(v, player)
    check("urgence : la reponse urgente est jouee tout de suite", len(texts) >= 2 and texts[1].startswith("LÃ¨ve le pied"),
          f"{(REAL_TIME() - t0) * 1000:.0f} ms")


def test_preemption():
    v, eng, player, ai = make_voice("ok")
    v.say("Commentaire long sur le rythme des pneus et la rÃ©gularitÃ© de tes tours prÃ©cÃ©dents.", 2, kind="lap")
    wait(lambda: v.current is not None)
    time.sleep(0.2)
    v.say("Attention, voiture arrÃªtÃ©e devant, 300 mÃ¨tres !", 0, kind="danger")
    wait(lambda: len(player.plays) >= 2)
    texts = played_texts(v, player)
    check("priorite : une alerte urgente coupe une annonce secondaire", len(texts) >= 2 and texts[1].startswith("Attention"))
    # message perime : supprime au lieu d'etre dit en retard
    v2, _, player2, _ = make_voice("ok")
    m = J.Msg("Vieille info", 1, "pos", "neutre", None, None, v2.epoch, None, "consigne")
    m.created -= 10
    with v2.cv:
        v2.q.append(m)
        v2.cv.notify_all()
    time.sleep(0.5)
    check("file : une info perimee est supprimee, pas dite en retard", len(player2.plays) == 0)


# ----------------------------------------------------------------------------- 5. variete
def test_variety():
    J.time.time = REAL_TIME
    ph = J.Phrases(os.path.join(TMP, "r_var.json"))
    out = [ph.pick("gain1", p=7, n="Engel")[0] for _ in range(20)]
    consecutive = sum(1 for a, b in zip(out, out[1:]) if a == b)
    first_words = sum(1 for a, b in zip(out, out[1:]) if a.split()[0] == b.split()[0])
    check("variete : 20 depassements -> phrases differentes", len(set(out)) >= 15 and consecutive == 0,
          f"{len(set(out))} differentes / 20, {first_words} debuts identiques consecutifs")
    laps = [ph.pick("pos_same", p=7)[0] for _ in range(6)]
    check("variete : bilans de tour successifs non repetitifs", len(set(laps)) == 6, " | ".join(laps))
    ph2 = J.Phrases(os.path.join(TMP, "r_var.json"))
    nxt = ph2.pick("gain1", p=7, n="Engel")[0]
    check("variete : memoire conservee apres redemarrage", nxt not in out[-10:], nxt)
    total = sum(len(v) for v in PH.C.values())
    check("catalogue : plusieurs centaines de formulations", total >= 300, f"{total} phrases, {len(PH.C)} situations")
    sim = Sim(n=8, laps=6)
    for _ in range(30):
        sim.step(0.1, 0, 0)
    for _ in range(4000):
        sim.step(0.1, 200, 50)
    pos_msgs = [m["text"] for m in sim.v.msgs if m["kind"] == "pos"]
    lap_msgs = [m["text"] for m in sim.v.msgs if m["kind"] == "lap"]
    check("variete en course : depassements repetes", len(pos_msgs) == len(set(pos_msgs)), " | ".join(pos_msgs))
    check("variete en course : bilans de tour", len(lap_msgs) == len(set(lap_msgs)), " | ".join(lap_msgs))
    emo = {m["kind"]: m["emotion"] for m in sim.v.msgs}
    check("emotions : depassement joyeux, depart enthousiaste", emo.get("pos") == "joie" and emo.get("start") == "joie", str(emo))


# ----------------------------------------------------------------------------- 6 bis. reponse rapide
class SttAI(FakeAI):
    """Transcription rapide et precise simulees, modele lent a demarrer."""

    def __init__(self, fast, precise, slow_start=0.4):
        super().__init__("x")
        self.stt = {"gpt-4o-mini-transcribe": (fast, 0.05), "gpt-4o-transcribe": (precise, 0.3)}
        self.slow_start, self.questions = slow_start, []

    def transcribe(self, wav, prompt, model=None, channel="stt"):
        t, d = self.stt[model]
        time.sleep(d)
        return t

    def chat_stream(self, messages, model, **kw):
        q = messages[-1]["content"]
        self.questions.append(q)
        self.reply = ("Pour les litres, tu as huit litres de marge. Rien a changer." if "litres" in q
                      else "Encore trois tours, garde le rythme. On ne lache rien.")
        time.sleep(self.slow_start)
        yield from FakeAI.chat_stream(self, messages, model, **kw)


def test_fast_answer():
    J.time.time = REAL_TIME
    cp = J.cut_point
    check("decoupe : 1re phrase envoyee a la voix des sa fin", cp("Tu as 0,5 seconde d'avance. L'ecart", 0) == len("Tu as 0,5 seconde d'avance."))
    check("decoupe : virgule decimale jamais coupee, virgule de phrase oui",
          cp("Tu as 0,5 seconde d'avance sur Vanthoor, l'ecart", 0) == len("Tu as 0,5 seconde d'avance sur Vanthoor,") and cp("Il te reste 1,4", 0) is None)
    check("decoupe : morceau trop court pour une bonne intonation garde", cp("P7. Engel", 0) is None)
    v, eng, player, ai = make_voice("Engel est a 1,2 devant. Il perd du temps dans le dernier secteur. Tu peux l'avoir avant la fin si tu gardes ce rythme.")
    t0 = REAL_TIME()
    txt = eng.answer("Je peux avoir Engel ?", t_detect=t0)
    wait(lambda: len(player.plays) >= 2, 6)
    texts = played_texts(v, player)
    check("flux : la reponse est dite morceau par morceau, la 1re phrase d'abord",
          len(texts) >= 2 and texts[0] == "Engel est a 1,2 devant." and txt.startswith("Engel est a 1,2"), str(texts))
    check("flux : modele choisi parmi les modeles de reponse", ai.models and ai.models[-1] in J.ANSWER_MODELS, str(ai.models))
    # transcription rapide differente de la precise : reponse relancee avant de parler
    v2, eng2, player2, _ = make_voice("x")
    ai2 = SttAI("Il reste combien de tours ?", "Il reste combien de litres ?")
    eng2.ai = ai2
    v2.ai = ai2
    eng2.handle_speech(b"wav", "Jona", None, REAL_TIME())
    wait(lambda: len(player2.plays) >= 1, 6)
    time.sleep(0.6)
    texts = [t for t in played_texts(v2, player2) if t]
    check("transcription : corrigee par la version precise avant que la voix ne parte",
          ai2.questions == ["Il reste combien de tours ?", "Il reste combien de litres ?"] and texts
          and texts[0].startswith("Pour les litres") and not any(t.startswith("Encore trois") for t in texts), f"{ai2.questions} -> {texts}")
    v3, eng3, player3, _ = make_voice("x")
    ai3 = SttAI("Il reste combien de tours ?", "Il reste combien de tours.")
    eng3.ai = ai3
    v3.ai = ai3
    eng3.handle_speech(b"wav", "Jona", None, REAL_TIME())
    wait(lambda: len(player3.plays) >= 1, 6)
    check("transcription : meme sens -> une seule reponse, pas de relance", ai3.questions == ["Il reste combien de tours ?"], str(ai3.questions))
    class SlowFirstAI(FakeAI):
        def chat_stream(self, messages, model, **kw):
            self.calls = getattr(self, "calls", 0) + 1
            if self.calls == 1:
                time.sleep(2.5)          # serveur qui traine sur la 1re demande
            yield from FakeAI.chat_stream(self, messages, model, **kw)
    v5, eng5, player5, _ = make_voice("x")
    ai5 = SlowFirstAI("Rigon est a 0,6 devant, tu reviens.")
    eng5.ai = ai5
    t0 = REAL_TIME()
    txt5 = eng5.answer("C'est qui devant ?", t_detect=t0)
    dt5 = REAL_TIME() - t0
    check("relance : si le modele traine, la 2e demande identique repond a sa place",
          ai5.calls == 2 and txt5.startswith("Rigon") and dt5 < 1.8, f"{ai5.calls} demandes, reponse en {dt5:.2f} s")
    v4, eng4, player4, _ = make_voice("x")
    ai4 = SttAI("Mets 28 litres", "Mets 20 litres", slow_start=0)
    eng4.ai = ai4
    v4.ai = ai4
    eng4.handle_speech(b"wav", "Jona", None, REAL_TIME())
    plan = eng4.pits.plan or {}
    check("commande au stand : appliquee sur la transcription precise", plan.get("carburant_a_ajouter_l") == 20, str(plan))


# ----------------------------------------------------------------------------- 6. volume
def test_volume():
    J.time.time = REAL_TIME
    path = os.path.join(TMP, "p_vol.json")
    prof = J.Profile(path)
    player = J.WinPlayer()
    v = J.Voice(FakeAI(), prof, player)
    prof.set("volume", 40)
    v.apply_volume()
    got = player.get_volume()
    check("volume : applique immediatement au son de l'application", abs(got - 0.40) < 0.01, f"{got * 100:.0f} %")
    v.ui_muted = True
    v.apply_volume()
    check("volume : bouton muet", player.get_volume() < 0.01)
    v.ui_muted = False
    prof.save()
    check("volume : conserve au prochain lancement", J.Profile(path).get("volume") == 40)
    prof.set("volume", 100)
    v.apply_volume()


# ----------------------------------------------------------------------------- 7. niveau sonore (API reelle)
def test_loudness_real():
    J.time.time = REAL_TIME
    ai = J.OpenAI(J.load_api_key())
    pcm = ai.speech_pcm("Joli dÃ©passement ! P10, garde ta position.", "ash", "joie")
    raw = array.array("h", pcm)
    rms_in = math.sqrt(sum(x * x for x in raw) / len(raw)) / 32768
    out = J.radio_fx(pcm)
    voiced = [x for x in out if abs(x) > 0.01]
    rms = math.sqrt(sum(x * x for x in voiced) / len(voiced))
    peak = max(abs(x) for x in out)
    check("volume : voix normalisee forte sans saturation", rms > 0.15 and peak <= 0.985,
          f"brut {20 * math.log10(rms_in):.1f} dBFS -> traite {20 * math.log10(rms):.1f} dBFS, crete {peak:.2f}")


def test_ai_real():
    J.time.time = REAL_TIME
    ai = J.OpenAI(J.load_api_key())
    player, prof = FakePlayer(), J.Profile(os.path.join(TMP, "p_real.json"))
    prof.set("personal_context", "Je m'appelle Martim. Je dÃ©bute en GT3 et je veux surtout progresser sans faire d'erreurs.")
    v = J.Voice(ai, prof, player)
    eng = J.Engineer(ai, v, prof, J.Phrases(os.path.join(TMP, "r_real.json")))
    eng.state = {"contexte_sportif": {"session": "course", "circuit": "rt_suzuka", "voiture": "Ferrari 488 GT3",
                                      "categorie": "GT3", "duree": "5 tours"},
                 "situation": {"phase": "course", "charge_pilotage": "normale", "tour_en_cours": 3},
                 "pilote": {"position": 7, "pneus": {"temp_coeur_c_AVG_AVD_ARG_ARD": [88, 90, 86, 87]}},
                 "juste_devant": {"P": 6, "nom": "Maro Engel", "ecart_devant_toi_s": 1.2, "tendance_30s": "l'ecart se reduit de 0,4 s"},
                 "juste_derriere": {"P": 8, "nom": "Rob Bell", "ecart_derriere_toi_s": 2.1}}
    said = []
    v.streaming = None   # texte complet : ce test verifie le contenu, la voix en flux est mesuree a part
    v.say = lambda text, *a, **k: said.append(text)
    eng.answer("C'est qui devant moi ?", {"text": "Pneus dans la fenÃªtre, quatre-vingt-huit degrÃ©s, garde ce rythme.",
                                          "topic": "les pneus", "kind": "tyres", "pri": 2})
    print("   reprise ->", said[-1])
    eng.answer("Urgence, je crois que j'ai crevÃ© Ã  l'arriÃ¨re gauche !", {"text": "Engel Ã  1,2, tu reviens.", "topic": "les Ã©carts",
                                                                          "kind": "gap", "pri": 1})
    print("   urgence ->", said[-1])
    eng.answer("Franchement je fais une bonne course ?")
    print("   ton     ->", said[-1])
    check("IA reelle : reprise annoncee puis reponse", said and "termine" in said[0].lower() and "Engel" in said[0], said[0])
    check("IA reelle : reponse urgente sans reprise du sujet precedent", "termine" not in said[1].lower(), said[1])
    check("IA reelle : rien entre crochets", all("[" not in s for s in said))


if __name__ == "__main__":
    test_profile()
    test_crash_then_overtakes()
    test_interrupt()
    test_urgent()
    test_preemption()
    test_variety()
    test_fast_answer()
    test_volume()
    if "--reel" in sys.argv:
        test_loudness_real()
        test_ai_real()
    J.time.time = REAL_TIME
    ok = sum(1 for _, c, _ in results if c)
    print(f"\n{ok}/{len(results)} tests reussis")




