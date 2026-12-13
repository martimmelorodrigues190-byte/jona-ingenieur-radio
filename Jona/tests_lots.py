# -*- coding: utf-8 -*-
"""Corrections tirees de la vraie course de 100 tours du 7 decembre : classement du jeu faux pres de la ligne, silence,
alertes a ignorer, plan d'arrets du pilote, rappels, voix de secours, strategie de course longue, ingenieur « humain »,
musique.  python -I tests_lots.py"""
import collections, json, math, os, re, sys, time
REAL_SLEEP = time.sleep

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_jona as TJ
import tests_weekend as TW
import jona_core as J

check, results, TMP = TJ.check, TJ.results, TJ.TMP
L = TW.L


class GlitchSession(TW.Session):
    """Comme en vrai sur le circuit du 7 decembre : la ligne de chronometrage est un peu apres l'origine de la piste. Le
    compteur de tours change 3 % plus loin que la position sur la piste, et le classement en direct d'AC fait chuter
    pendant quelques secondes chaque voiture qui passe la ligne."""
    line_off = 0.03

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.ac_wrong = 0
        self.jona_wrong = 0
        self.ticks = 0

    def lc(self, i):
        return max(0, math.floor(self.prog[i] - self.line_off))

    def push(self, now, spl, v):
        spl = self.prog[0] % 1                 # comme AC : toutes les positions au meme instant
        g, p, c = J.Graphics(), J.Physics(), J.Cars()
        g.status, g.session, g.numberOfLaps = 2, self.session, self.laps
        g.completedLaps, g.normalizedCarPosition = self.lc(0), spl
        g.iCurrentTime, g.iLastTime, g.iBestTime = int((now - self.lap_start) * 1000), self.last_ms, self.best_ms
        g.currentSectorIndex = min(2, int(spl * 3))
        g.distanceTraveled = max(0.0, self.prog[0]) * L
        g.isInPitLane, g.isInPit = int(self.in_pit), int(self.in_box)
        p.speedKmh, p.fuel, p.airTemp, p.roadTemp, p.rpms, p.gear = v * 3.6, max(0.0, self.fuel), 24, 31, 7000, 4
        p.localVelocity[2] = v
        for i in range(4):
            p.tyreCoreTemperature[i] = 85
            p.wheelsPressure[i], p.tyreWear[i] = 27.5, self.wear[i]
        c.numVehicles = self.N
        true_order = sorted(range(self.N), key=lambda i: -self.prog[i])
        ac_order = sorted(range(self.N), key=lambda i: -(self.lc(i) + self.prog[i] % 1))      # comme AC : faux pres de la ligne
        for i in range(self.N):
            vv = c.vehicleInfo[i]
            vv.isConnected, vv.driverName, vv.carModel = 1, self.names[i].encode(), b"ks_mercedes_amg_gt3"
            vv.lapCount, vv.splinePosition, vv.speedMS = self.lc(i), self.prog[i] % 1, self.speed[i]
            vv.carRealTimeLeaderboardPosition = ac_order.index(i)
            vv.carLeaderboardPosition = i
            vv.lastLapTimeMS = int(L / self.base[i] * 1000) if i else self.last_ms
            vv.bestLapMS = vv.lastLapTimeMS
        g.position = ac_order.index(0) + 1
        self.e.update(now, g, p, self.s, [(i, c.vehicleInfo[i]) for i in range(self.N)])
        if self.e.started:
            self.ticks += 1
            self.ac_wrong += ac_order.index(0) != true_order.index(0)
            self.jona_wrong += self.e.state.get("pilote", {}).get("position") != true_order.index(0) + 1


def fresh(wk):
    wk.e.ignored.clear()
    wk.e.driver_plan, wk.e.reminders = None, []
    wk.v.mute_level = 0


def ask(wk, text):
    n = len(wk.v.msgs)
    wk.e.answer(text)
    return " ".join(m["text"] for m in wk.v.msgs[n:])


# ============================================================================ lot 1 : classement et fausses alertes
def test_glitch(wk):
    fresh(wk)
    S = GlitchSession(wk, 2, laps=30, fuel=100.0, tank=100.0, in_pit=False, dt=0.25)
    S.run_to_lap(9)
    evs = [e for _, e in wk.e.events]
    drops = [m for m in S.msgs() if m["kind"] == "incident"]
    check("classement : le classement en direct d'AC se trompe bien pres de la ligne dans la simulation",
          S.ac_wrong > 50, f"{S.ac_wrong} instants faux sur {S.ticks}")
    check("classement : la position calculee par Jona reste juste (aucune fausse chute a la ligne)",
          S.jona_wrong <= S.ticks * 0.002, f"{S.jona_wrong} instants faux sur {S.ticks}")
    check("classement : aucune alerte « tu as perdu 3 places, ça va ? » sans raison (98 fois le 7 decembre)",
          not drops and not any("incident du pilote" in e for e in evs), str([m["text"] for m in drops][:3]))
    laps = [e for e in evs if e.startswith("tour ")]
    check("classement : la position notee a chaque tour est la vraie (plus de « P24 » a la ligne)",
          all(re.search(r"P[1-8]\b", e) for e in laps), str(laps[-4:]))


def test_real_drop(wk):
    fresh(wk)
    S = TW.Session(wk, 2, laps=30, fuel=100.0, tank=100.0, in_pit=False, dt=0.25)
    S.run_to_lap(2)
    S.run(60)
    base0 = S.base[0]
    S.base[0] = 4.0                        # vrai ralentissement : la voiture se traine (sortie, probleme)
    S.run(14)
    S.base[0] = base0
    S.run(15)
    evs = [e for _, e in wk.e.events]
    check("classement : une vraie perte de places en ralentissant reste signalee",
          any("incident du pilote : drop" in e for e in evs) or any(m["kind"] == "incident" for m in S.msgs()),
          str([e for e in evs if "place" in e or "incident" in e][-5:]))


def test_slow_cars_one_alert(wk):
    fresh(wk)
    S = TW.Session(wk, 2, laps=30, fuel=100.0, tank=100.0, in_pit=False, dt=0.25)
    S.run_to_lap(2)
    S.run(30)
    me = S.prog[0]
    for i in (2, 3, 4):                                    # trois voitures arretees au meme endroit, 600 m devant
        S.prog[i] = math.floor(me) + (me % 1) + 600 / L + i * 0.0003
        S.base[i] = 0.01
    n = len(S.msgs())
    S.run(25)
    dang = [m["text"] for m in S.msgs()[n:] if m["kind"] == "danger"]
    check("trafic : plusieurs voitures arretees au meme endroit -> une seule alerte, pas une par voiture",
          len(dang) == 1, str(dang))


def test_estimates_need_hit(wk):
    fresh(wk)
    e = wk.e
    S = TW.Session(wk, 2, laps=30, fuel=100.0, tank=100.0, in_pit=False, dt=0.25)
    S.run_to_lap(3)
    e.car_rep = {"niveau": 0, "comportement_estime": {"puissance_relative_pct": 70, "reponse_direction_gauche_pct": 65}}
    e.incident_times = []
    p = J.Physics()
    for i in range(4):
        p.tyreCoreTemperature[i] = 85
    p.rpms = 7000
    e.coord.active.clear()
    e.detect_mechanical(J.time.time(), p, True, 200, False, None)
    keys = list(e.coord.active)
    check("voiture : pas d'estimation « moteur atteint, 77 % » sans choc ni degat mesure", not any(k in keys for k in
          ("puissance", "direction_gauche")), str(keys))
    e.incident_times = [J.time.time() - 30]
    e.cooldown.pop("power_loss", None)
    e.detect_mechanical(J.time.time(), p, True, 200, False, None)
    check("voiture : apres un choc, l'estimation de puissance reste donnee", "puissance" in e.coord.active, str(list(e.coord.active)))
    import jona_phrases as PH
    check("phrases : plus de « 79 % de d'habitude »", not any("de d'habitude" in t for c in PH.C.values() for t in c))


# ============================================================================ lot 1 : consignes du pilote
def test_mute_levels(wk):
    fresh(wk)
    mo = J.muted_out
    check("silence : l'essentiel passe (box, carburant, danger, drapeau, dernier tour, rappel)",
          not any(mo(2, 1, k) for k in ("pit:box", "pit", "danger", "flag", "lap:last", "info:end", "reminder")))
    check("silence : les commentaires ne passent plus (ecarts, positions, tour, analyses)",
          all(mo(2, p, k) for p, k in ((1, "gap"), (1, "pos"), (2, "lap"), (2, "insight:strategie"), (2, "info"))))
    check("silence total : seulement securite et appel au box",
          not mo(3, 1, "pit:box") and not mo(3, 0, "danger") and mo(3, 1, "pit") and mo(3, 0, "incident"))
    check("parle moins : plus d'ecarts ni de positions, la strategie reste", mo(1, 1, "gap") and mo(1, 2, "lap") and not mo(1, 1, "pit"))
    check("silence : les reponses au pilote passent toujours", not mo(3, 3, "answer"))
    for phrase, lvl in (("Silence, ingénieur.", 2),
                        ("Tais-toi jusqu'à nouvel ordre. Ferme-la. Tu ne dis plus rien jusqu'à nouvel ordre.", 2),
                        ("Tu peux reparler.", 0), ("Parle un peu moins s'il te plaît.", 1), ("Silence total.", 3),
                        ("Fin du silence.", 0)):
        txt = ask(wk, phrase)
        check(f"silence : « {phrase} » -> niveau {lvl}", wk.v.mute_level == lvl, txt)
    wk.e.last_alert = (J.time.time(), "drop")
    txt = ask(wk, "Ingénieur, silence, je t'ai dit que ça ne servait à rien de me reprendre sur le début du circuit, "
                  "que c'était un bug du circuit. Donc silence.")
    check("silence + bug : les deux consignes sont appliquees (silence ET alerte ignoree)",
          wk.v.mute_level == 2 and "positions" in wk.e.ignored, txt)
    ask(wk, "Tu peux reparler.")
    ask(wk, "Reparle-moi des positions.")
    check("consignes : « reparle-moi des positions » les remet", "positions" not in wk.e.ignored)


def test_ignore(wk):
    fresh(wk)
    txt = ask(wk, "Au début du circuit, tu remarques à chaque fois une baisse de mes positions, une chute des positions, "
                  "ne prends pas en compte, c'est un bug de la carte.")
    check("ignorer : la phrase du 7 decembre desactive vraiment les alertes de position", "positions" in wk.e.ignored, txt)
    txt = ask(wk, "Arrête de me parler des écarts.")
    check("ignorer : « arrete de me parler des ecarts » (sans couper toute la radio)",
          "ecarts" in wk.e.ignored and wk.v.mute_level == 0, txt)
    txt = ask(wk, "Ne me propose plus de musique.")
    check("ignorer : plus de propositions de musique", "propositions_musique" in wk.e.ignored, txt)
    S = TW.Session(wk, 2, laps=30, fuel=100.0, tank=100.0, in_pit=False, dt=0.25)
    S.run_to_lap(4)
    bad = [m["text"] for m in S.msgs() if m["kind"] in ("pos", "gap")]
    check("ignorer : aucune annonce de position ni d'ecart ensuite", not bad, str(bad[:3]))
    fresh(wk)


def test_driver_plan(wk):
    fresh(wk)
    S = TW.Session(wk, 2, laps=30, tank=40.0, fuel=40.0, cons=3.0, in_pit=False, dt=0.5)
    txt = ask(wk, "Donc là, pour te faire un petit topo, on est à 30 tours de course, je m'arrêterai tour 10, tour 20. "
                  "Je ferai deux arrêts et à chaque fois, je mettrai des médiums et je rajouterai entre 25 et 30 litres d'essence. "
                  "C'est bon, tu as ça en mémoire ?")
    dp = wk.e.driver_plan or {}
    check("plan pilote : la phrase du 7 decembre est comprise (tours 10 et 20, mediums, 25 a 30 L ; pas « 30 tours »)",
          dp.get("laps") == [10, 20] and dp.get("gomme") == "Medium" and dp.get("carburant") == (25, 30), f"{dp} | {txt}")
    check("plan pilote : confirme tel quel, sans promettre ce qui n'est pas fait", "10 et 20" in txt and "médiums" in txt, txt)
    txt = ask(wk, "Rappelle-moi au tour 6 de vérifier mes pressions.")
    check("rappel : enregistre", wk.e.reminders and wk.e.reminders[0]["lap"] == 6, txt)
    S.run_to_lap(3)
    txt = ask(wk, "Silence, ingénieur.")

    def policy():
        dp = wk.e.driver_plan or {"laps": [], "done": []}
        nxt = [n for n in dp["laps"] if n not in dp["done"]]
        if nxt and f"dplan_now{nxt[0]}" in wk.e.said_once and not S.in_pit and not S.want_pit:
            S.want_pit = True
        return wk.e.phase == "fini"
    n0 = len(S.msgs())
    S.run(4000, until=lambda: policy() or S.my_lap() >= 12)
    msgs = S.msgs()[n0:]
    kinds = collections.Counter(m["kind"] for m in msgs)
    box = [m["text"] for m in msgs if m["kind"] == "pit:box"]
    check("plan pilote : en silence, appel « arret dans 2 tours » puis « box ce tour » au tour prevu",
          len(box) >= 2 and "tour 10" in box[0] and "médiums" in box[-1], str(box))
    check("plan pilote : 2 tours avant, il verifie les litres avec la conso mesuree",
          re.search(r"(carburant c'est bon|ne suffisent pas|réservoir)", box[0]), box[0] if box else "")
    check("rappel : dit au tour 6, meme en silence", any("Rappel" in m["text"] and "tes pressions" in m["text"] for m in msgs),
          str([m["text"] for m in msgs if "Rappel" in m["text"]]))
    check("silence : aucun commentaire d'ecart ou de position pendant le silence",
          not kinds["gap"] and not kinds["pos"] and not kinds["lap"], str(dict(kinds)))
    check("plan pilote : arret fait au tour 10, verifie conforme au plan du pilote",
          S.stops and S.stops[0]["lap"] == 10 and wk.e.pits.results and wk.e.pits.results[-1]["verdict"] == "conforme",
          f"{S.stops} {wk.e.pits.results[-1:] }")
    check("silence : rappel du mode silence a la sortie des stands", any("silence radio" in m["text"] for m in msgs))
    st = wk.e.snapshot()
    sys_msgs = " ".join(m["content"] for m in wk.e.messages(st) if m["role"] == "system")
    check("memoire : l'IA voit le plan du pilote et ce qu'il a dit au depart",
          "plan_d_arrets_du_pilote" in sys_msgs and "je m'arrêterai tour 10" in sys_msgs, sys_msgs[-400:])
    check("engagements : l'IA ne peut plus promettre ce que Jona ne fait pas", "ENGAGEMENTS" in wk.e.persona(st))
    ask(wk, "Tu peux reparler.")
    fresh(wk)


def test_plan_fuel_short(wk):
    fresh(wk)
    S = TW.Session(wk, 2, laps=30, tank=40.0, fuel=40.0, cons=3.0, in_pit=False, dt=0.5)
    ask(wk, "Je rentrerai au tour 15 pour les médiums.")
    check("plan pilote : arret au tour 15 sans litres precises", (wk.e.driver_plan or {}).get("laps") == [15])

    def policy():
        dp = wk.e.driver_plan
        nxt = [n for n in dp["laps"] if n not in dp["done"]]
        if nxt and f"dplan_now{nxt[0]}" in wk.e.said_once and not S.in_pit and not S.want_pit:
            S.want_pit = True
        return S.my_lap() >= 16
    S.run(4000, until=policy)
    adv = [m["text"] for m in S.msgs() if "j'avance ton arrêt" in m["text"]]
    check("plan pilote : 40 L ne tiennent pas 15 tours -> Jona avance l'arret et le dit", adv, str(adv))
    check("plan pilote : jamais en panne seche", S.min_fuel > 0, f"minimum {S.min_fuel:.1f} L")
    check("plan pilote : sans litres dits par le pilote, Jona met ce qu'il faut (calcul)",
          S.stops and S.stops[0]["add"] > 20, json.dumps(S.stops))
    fresh(wk)


# ============================================================================ lot 1 : voix de secours sans internet
def test_lot1_backup_voice(wk):
    class Player:
        def __init__(s):
            s.played = []

        def write(s, b):
            pass

        def play(s, path):
            s.played.append(path)

        def stop(s):
            pass

        def set_volume(s, f):
            pass

        def get_volume(s):
            return 1.0

        def playing(s):
            return False

    class DeadAI:
        def speech_stream(s, *a, **k):
            raise OSError("reseau injoignable (simulation)")
            yield b""

        def speech_pcm(s, *a, **k):
            raise OSError("reseau injoignable (simulation)")

    fake_time, fake_sleep, real_conn = J.time.time, J.time.sleep, J.socket.create_connection
    J.time.time, J.time.sleep = TJ.REAL_TIME, REAL_SLEEP

    def no_net(*a, **k):
        raise OSError("pas de reseau (simulation)")
    J.socket.create_connection = no_net
    try:
        pl = Player()
        v = J.Voice(DeadAI(), J.Profile(os.path.join(TMP, "p_backup.json")), pl)
        t0 = time.time()
        v.say("Box ce tour, pneus médiums, 28 litres.", 1, kind="pit:box")
        while time.time() - t0 < 40 and not any("secours_" in x for x in pl.played):
            time.sleep(0.2)
        got = [x for x in pl.played if "secours_" in x]
        dur = 0.0
        if got:
            import wave
            with wave.open(got[0], "rb") as w:
                dur = w.getnframes() / w.getframerate()
        check("voix de secours : sans internet, l'appel au box est quand meme dit (voix Windows)", got and dur > 1.0,
              f"{got} {dur:.1f} s, voix {v.backup.name}, en {time.time() - t0:.1f} s")
        check("voix de secours : voix francaise trouvee sur ce PC", (v.backup.name or "").lower().find("fr") >= 0
              or "hortense" in (v.backup.name or "").lower() or "julie" in (v.backup.name or "").lower()
              or "paul" in (v.backup.name or "").lower(), str(v.backup.name))
        t1 = time.time()
        v.say("Danger devant, voiture arrêtée.", 0, kind="danger")
        while time.time() - t1 < 20 and len([x for x in pl.played if "secours_" in x]) < 2:
            time.sleep(0.1)
        check("voix de secours : ensuite, plus d'attente du reseau (message suivant en quelques secondes)",
              len([x for x in pl.played if "secours_" in x]) >= 2 and time.time() - t1 < 8, f"{time.time() - t1:.1f} s")
        log = open(J.LOG_FILE, encoding="utf-8").read()
        check("voix de secours : note dans le journal", "SECOURS" in log and "voix en ligne injoignable" in log)
    finally:
        J.socket.create_connection = lambda *a, **k: type("C", (), {"close": lambda s: None})()
        REAL_SLEEP(6)                                   # la sonde voit le reseau revenu et s'arrete
        J.socket.create_connection = real_conn
        try:
            v.backup.close()
        except Exception:
            pass
        J.time.time, J.time.sleep = fake_time, fake_sleep


# ============================================================================ lot 2 : stratege de course longue
class StratSession(TW.Session):
    """Course avec arrets des adversaires (voie des stands a 22 m/s, 25 s au box) et voitures qui suivent mon rythme."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.opp_pits, self.shadow, self.opp_state = {}, set(), {}
        self.exit_truth = {}                   # idx -> (vraie position, ecart reel avec moi en s) a sa sortie

    def opp_speed(self, i, sp, now):
        if i in self.shadow and sp > 0:
            sp = self.base[0] * (1 - 0.002 * (100 - min(self.wear)))     # meme rythme que moi
        st, frac, lapn = self.opp_state.get(i), self.prog[i] % 1, int(self.prog[i])
        if st is None:
            if lapn + 1 in self.opp_pits.get(i, ()) and frac >= 0.96:
                self.opp_state[i] = {"phase": "lane", "lap": lapn + 1}
                self.opp_inpit.add(i)
                return TW.PIT_SPEED
            return sp
        if st["phase"] == "box":
            if now >= st["until"]:
                st["phase"] = "lane"
                self.opp_inbox.discard(i)
                return TW.PIT_SPEED
            return 0.0
        if not st.get("stopped") and lapn >= st["lap"]:
            st.update(phase="box", until=now + 25, stopped=True)
            self.opp_inbox.add(i)
            return 0.0
        if st.get("stopped") and 0.05 <= frac < 0.5:
            del self.opp_state[i]
            self.opp_inpit.discard(i)
            rank = 1 + sum(1 for j in range(self.N) if self.prog[j] > self.prog[i])
            lap_s = L / self.base[0]
            self.exit_truth[i] = (rank, (self.prog[i] - self.prog[0]) * lap_s)
            return sp
        return TW.PIT_SPEED


def run_with_plan(S, wk, last_lap):
    """Le pilote rentre quand Jona l'appelle (plan du pilote ou carburant)."""
    def until():
        k = len(wk.e.pits.results)
        called = any(x.startswith("dplan_now") for x in wk.e.said_once if x not in S.__dict__.setdefault("used", set())) or \
            f"box_now{k}" in wk.e.said_once or f"fuel_crit{k}" in wk.e.said_once
        if called and not S.in_pit and not S.want_pit and len(S.stops) == k:
            S.used.update(x for x in wk.e.said_once if x.startswith("dplan_now"))
            S.want_pit = True
        return S.my_lap() >= last_lap
    S.run(20000, until=until)


def test_lot2_rival_pits(wk):
    fresh(wk)
    S = StratSession(wk, 2, minutes=60, fuel=40.0, tank=80.0, cons=3.0, wear=0.12, in_pit=False, dt=0.5)
    S.opp_pits = {7: [3], 2: [6]}
    S.run_to_lap(1)
    ask(wk, "Je m'arrêterai au tour 8, pneus médiums, plus 10 litres.")      # arret court : la vraie position trompe
    run_with_plan(S, wk, 12)
    texts = [m["text"] for m in S.msgs()]
    proj = [x for x in texts if "Bell" in x and ("ressortir" in x or "Projection" in x or "je le vois" in x)]
    check("strategie : arret d'un rival annonce avec sa position et son ecart a la sortie", proj and re.search(r"P\d", proj[0])
          and re.search(r"(devant|derrière) toi", proj[0]), str(proj or [x for x in texts if "Bell" in x][:4]))
    q_proj = wk.e.rival_proj.get(2, (None, None))
    truth = S.exit_truth.get(2)
    check("strategie : la projection de sortie est juste (position a 1 pres, ecart a 4 s pres)",
          truth and q_proj[0] and abs(q_proj[0] - truth[0]) <= 1 and abs(q_proj[1] - truth[1]) <= 4,
          f"projete P{q_proj[0]} {q_proj[1] and round(q_proj[1], 1)} s / reel P{truth and truth[0]} {truth and round(truth[1], 1)} s")
    out = [x for x in texts if "Bell" in x and ("ressort P" in x or "repart P" in x or "reparti, P" in x or "Sortie des stands pour" in x)]
    check("strategie : a sa sortie, position et ecart reels du rival", out, str([x for x in texts if "Bell" in x]))
    deb = [m["text"] for m in S.msgs() if m["kind"] == "info:stint"]
    check("strategie : bilan du relais pendant l'arret (tours, moyenne, places, prochain relais)",
          deb and "tours" in deb[0] and "moyenne" in deb[0] and "Prochain relais" in deb[0] and re.search(r"P\d", deb[0]), str(deb))
    vp = TW.said(texts, "virtual_pos")
    nums = [int(x) for x in re.findall(r"P(\d)", vp[0])] if vp else []
    check("strategie : apres mon arret, position virtuelle (les autres doivent encore s'arreter)",
          len(nums) == 2 and nums[1] < nums[0], str(vp))
    st = wk.e.state.get("pilote", {}).get("position_virtuelle", "")
    check("strategie : position virtuelle donnee a l'IA avec son hypothese", "hypothese" in st, st)


def test_lot2_pace_and_lapping(wk):
    fresh(wk)
    S = StratSession(wk, 2, minutes=60, fuel=100.0, tank=100.0, cons=3.0, in_pit=False, dt=0.5)
    S.base[1], S.base[6], S.base[7] = 58.0, 43.0, 50.15      # Engel me prendra un tour ; Parente sera double ; Rast revient
    S.prog[7] = 0.001                                         # Rast part 3 s derriere
    S.run_to_lap(10)
    texts = [m["text"] for m in S.msgs()]
    soon = [x for x in TW.said(texts, "lapping_soon") if "Engel" in x]
    now_ = [x for x in TW.said(texts, "lapping_me") if "Engel" in x]
    check("strategie : « le leader va te prendre un tour dans N tours », annonce a l'avance", soon, str(soon))
    check("strategie : puis rappel quand il arrive", now_, str(now_))
    check("strategie : retardataire annonce avant de le rattraper", [x for x in TW.said(texts, "backmarker") if "Parente" in x],
          str(TW.said(texts, "backmarker")))
    pace = [x for c in ("pace_catch", "pace_lose", "pace_threat", "pace_gap_grow") for x in TW.said(texts, c)]
    check("strategie : rythme compare avec la voiture devant/derriere (gain au tour, contact dans N tours)", pace, str(pace))
    per_lap = len([x for x in S.msgs() if x["pri"] in (1, 2)]) / 10
    check("strategie : pas de bavardage (au plus 3 messages par tour en moyenne)", per_lap <= 3, f"{per_lap:.1f} par tour")


def test_lot2_threat(wk):
    fresh(wk)
    S = StratSession(wk, 2, minutes=60, fuel=100.0, tank=100.0, cons=3.0, in_pit=False, dt=0.5, n=3)
    S.prog[0], S.base[1] = 0.08, 50.15                       # Engel part 3,5 s derriere et revient
    S.run_to_lap(7)
    thr = [x for x in TW.said([m["text"] for m in S.msgs()], "pace_threat") if "Engel" in x]
    check("strategie : menace derriere : gain au tour, contact dans N tours, temps cible", thr and re.search(r"dans \d+ tours?", thr[0])
          and re.search(r"\d \d\d \d", thr[0]), str(thr))


def test_lot2_undercut_cover(wk):
    fresh(wk)
    S = StratSession(wk, 2, minutes=60, fuel=33.0, tank=80.0, cons=3.0, wear=0.6, in_pit=False, dt=0.5)
    S.shadow = {3, 5}                       # Estre devant et Vanthoor derriere suivent mon rythme
    S.opp_pits = {5: [9]}
    S.run_to_lap(10)
    texts = [m["text"] for m in S.msgs()]
    uc = TW.said(texts, "undercut_offer")
    check("strategie : bloque derriere Estre, Jona propose l'undercut (sans decider)", uc and "Estre" in uc[0]
          and "je rentre ce tour" in uc[0], str(uc))
    cv = TW.said(texts, "cover_offer")
    check("strategie : Vanthoor (juste derriere) s'arrete, Jona propose de le couvrir", cv and "Vanthoor" in cv[0], str(cv))
    kinds = {m["kind"] for m in S.msgs() if m["text"] in uc + cv}
    check("strategie : les propositions se taisent en mode silence (type « strat »)", kinds == {"strat"} and
          J.muted_out(2, 1, "strat") and not J.muted_out(2, 1, "pit:box"), str(kinds))
    lap = S.my_lap()
    r = ask(wk, "OK je rentre ce tour.")
    check("strategie : « je rentre ce tour » = arret enregistre et appel immediat", wk.e.driver_plan and
          wk.e.driver_plan["laps"] == [lap + 1] and re.search(r"(box|rentre)", r, re.I), f"{wk.e.driver_plan} | {r}")
    r = ask(wk, "Arrête de me proposer l'undercut.")
    check("strategie : « arrête de me proposer l'undercut » est applique", "propositions_strategie" in wk.e.ignored, r)
    wk.e.ignored.discard("propositions_strategie")


# ============================================================================ lot 3 : comme quelqu'un a cote
STYLES = ("urgent", "consigne", "explication")


def test_lot3_braking_zones(wk):
    fresh(wk)
    S = TW.Session(wk, 2, laps=30, fuel=100.0, tank=100.0, in_pit=False, dt=0.25)
    S.brake_input = lambda spl: 1.0 if (0.30 <= spl < 0.32 or 0.70 <= spl < 0.715) else 0.0
    S.run_to_lap(4)
    e = wk.e
    z = e.brake_zones
    check("bon moment : zones de freinage apprises en quelques tours", z and 75 in z and 176 in z and 125 not in z,
          f"{len(z)} cases")
    e.cur_brake, e.cur_speed = 0.0, 50.0
    res = {}
    for spl in (0.29, 0.305, 0.5, 0.69, 0.9):
        e.cur_spl = spl
        res[spl] = e.bad_moment()
    check("bon moment : pas de message juste avant / pendant un freinage, oui en ligne droite",
          res[0.29] and res[0.305] and not res[0.5] and res[0.69] and not res[0.9], str(res))
    e.cur_spl, e.cur_brake = 0.5, 0.8
    check("bon moment : pilote qui freine (meme hors zone connue) = on attend", e.bad_moment())
    e.cur_brake = 0.0
    d = e.mem.get(e.mem_key)
    check("bon moment : zones gardees pour la prochaine session sur ce circuit", d.get("freinages"), str(d.get("freinages"))[:80])


def test_lot3_voice_waits(wk):
    import wave

    class Player:
        def __init__(s):
            s.played = []

        def play(s, path):
            s.played.append((time.time(), path))

        def write(s, b):
            pass

        def stop(s):
            pass

        def set_volume(s, f):
            pass

        def get_volume(s):
            return 1.0

        def playing(s):
            return False

    fake_time, fake_sleep = J.time.time, J.time.sleep
    J.time.time, J.time.sleep = TJ.REAL_TIME, REAL_SLEEP
    try:
        pl = Player()
        v = J.Voice(None, J.Profile(os.path.join(TMP, "p_gate.json")), pl)
        texts = ["Bell à 1,2 seconde devant.", "Danger, voiture arrêtée !", "Tu creuses sur Estre.", "Box dans deux tours."]
        for tx, emo in zip(texts, ("neutre", "alerte", "neutre", "ferme")):
            for style in STYLES:
                p = v.cache_path(tx, emo, style)[0]
                with wave.open(p, "wb") as w:
                    w.setnchannels(1)
                    w.setsampwidth(2)
                    w.setframerate(24000)
                    w.writeframes(b"\0\0" * 2400)
        t_open = [time.time() + 1.5]
        v.quiet_gate = lambda: time.time() < t_open[0]
        t0 = time.time()
        v.say(texts[0], 2, kind="gap", emotion="neutre")
        REAL_SLEEP(0.3)
        v.say(texts[1], 0, kind="danger", emotion="alerte")
        while time.time() - t0 < 6 and len(pl.played) < 2:
            REAL_SLEEP(0.05)
        first = pl.played[0][0] - t0 if pl.played else None
        second = pl.played[1][0] - t0 if len(pl.played) > 1 else None
        check("bon moment : le danger passe tout de suite, meme pendant un freinage", first is not None and first < 1.0,
              f"{first}")
        check("bon moment : le message d'ecart attend la sortie du freinage (pas perdu)", second is not None and second >= 1.4,
              f"{second}")
        t_open[0] = time.time() + 60                            # freinage sans fin (capteur bloque) : au plus 4 s d'attente
        t1 = time.time()
        v.say(texts[3], 1, kind="pit:box", emotion="ferme")
        while time.time() - t1 < 8 and len(pl.played) < 3:
            REAL_SLEEP(0.05)
        third = pl.played[2][0] - t1 if len(pl.played) > 2 else None
        check("bon moment : attente plafonnee (4 s pour un appel stand)", third is not None and 3.5 <= third <= 5.0, f"{third}")
        t_open[0] = 0
    finally:
        J.time.time, J.time.sleep = fake_time, fake_sleep


def test_lot3_followups(wk):
    fresh(wk)
    S = TW.Session(wk, 2, laps=30, fuel=100.0, tank=100.0, in_pit=False, dt=0.5)
    S.tyre_t = 60.0
    S.run(40)
    r = ask(wk, "Mes médiums sont froids, j'ai pas de grip.")
    check("suivi : « pneus froids » est retenu pour y revenir", "pneus_froids" in wk.e.followups, r)
    S.run(30)
    S.tyre_t = 82.0
    S.run(20)
    warm = TW.said([m["text"] for m in S.msgs()], "fu_tyres_warm")
    check("suivi : Jona revient de lui-meme quand les pneus sont chauds (« 82 degrés, tu peux attaquer »)",
          warm and "82 degrés" in warm[0], str(warm))
    r = ask(wk, "Les pneus sont froids ?")
    check("suivi : pneus deja chauds = pas de suivi inutile", "pneus_froids" not in wk.e.followups)
    S.run_to_lap(4)
    ask(wk, "J'ai touché Bell dans le virage.")
    check("suivi : contact retenu", "contact" in wk.e.followups)
    S.run_to_lap(8)
    fu = [x for c in ("fu_contact_same", "fu_contact_diff") for x in TW.said([m["text"] for m in S.msgs()], c)]
    check("suivi : 2 tours apres le contact, Jona donne le rythme mesure depuis", fu and re.search(r"\d \d\d \d", fu[0]), str(fu))
    ask(wk, "OK je vais attaquer maintenant.")
    for k in range(9, 14):
        S.lap_mult[k] = [1.01, 1.01, 1.01]
    S.run_to_lap(13)
    follow = [m["text"] for m in S.msgs() if m["kind"] == "follow"]
    fu = [x for x in follow if "de mieux" in x or "tu as gagné" in x]      # toutes les formulations de fu_push_gain
    check("suivi : apres « je vais attaquer », Jona dit si ca paie (chrono)", fu, str(follow))
    S.tyre_t = None


def test_lot3_long_race_human(wk):
    fresh(wk)
    S = TW.Session(wk, 2, minutes=100, fuel=100.0, tank=100.0, cons=3.0, in_pit=False, dt=1.0)

    def policy():
        k = len(wk.e.pits.results)
        if (f"box_now{k}" in wk.e.said_once or f"fuel_crit{k}" in wk.e.said_once) and not S.in_pit and not S.want_pit:
            S.want_pit = True
        return False
    S.run(100 * 60 + 300, until=lambda: policy() or wk.e.phase == "fini")
    msgs = S.msgs()
    hourly = [m["text"] for m in msgs if m["kind"] == "info:hour"]
    check("course longue : bilan de l'heure en deux phrases (position, rythme, temps restant)", len(hourly) == 1
          and "Une heure de course" in hourly[0] and "Il reste" in hourly[0] and hourly[0].count(".") <= 3, str(hourly))
    drink = [m["text"] for m in msgs if m["kind"] == "info:drink"]
    check("course longue : rappel pour boire a l'heure (pas en fin de course)", len(drink) == 1, str(drink))
    ci = [m for m in msgs if m["kind"] == "checkin"]
    stints = len(wk.e.pits.results) + 1
    check("course longue : petit point une fois par relais, au calme", 1 <= len(ci) <= stints, f"{len(ci)} pour {stints} relais")
    for phrase, topic in (("Arrête de me demander comment je me sens.", "questions"),
                          ("Arrête de me rappeler de boire.", "hydratation"), ("Plus de bilans.", "bilans")):
        r = ask(wk, phrase)
        check(f"course longue : « {phrase} » est applique", topic in wk.e.ignored, r)
    for t in ("questions", "hydratation", "bilans"):
        wk.e.ignored.discard(t)


def test_lot3_weekend_memory(wk):
    fresh(wk)
    e = wk.e
    key = "rt_suzuka||ks_ferrari_488_gt3"
    e.mem.data.pop(key, None)
    S = TW.Session(wk, 0, minutes=60, fuel=60.0)
    S.lap_mult = {k: [1.0, 0.98, 1.0] for k in (4, 5, 6, 7)}
    S.run_to_lap(8)
    d = e.mem.get(key)
    check("memoire : point faible des essais retenu (secteur 2)", d.get("secteur_faible") == 2, str({k: d.get(k) for k in
          ("secteur_faible", "secteur_perte_s")}))
    Q = TW.Session(wk, 1, minutes=15, fuel=30.0)
    n = len(wk.v.msgs)
    Q.run(20)
    deadline = TJ.REAL_TIME() + 3
    while TJ.REAL_TIME() < deadline and not any("secteur 2" in m["text"] for m in wk.v.msgs[n:]):
        REAL_SLEEP(0.05)
    q_greet = [m["text"] for m in wk.v.msgs[n:] if "secteur 2" in m["text"]]
    check("memoire : en qualif, Jona rappelle le point faible des essais", q_greet, str([m["text"] for m in wk.v.msgs[n:]][:4]))
    Q.run_to_lap(3)
    d = e.mem.get(key)
    check("memoire : tour de qualif retenu", d.get("qualif_tour") and d.get("qualif_pos"), str(d.get("qualif_tour")))
    R = TW.Session(wk, 2, laps=3, fuel=30.0, in_pit=False, dt=0.5)
    n = len(wk.v.msgs)
    R.run(5)
    deadline = TJ.REAL_TIME() + 3
    while TJ.REAL_TIME() < deadline and not any("En qualif" in m["text"] for m in wk.v.msgs[n:]):
        REAL_SLEEP(0.05)
    r_greet = [m["text"] for m in wk.v.msgs[n:] if "En qualif" in m["text"]]
    check("memoire : au depart de la course, rappel du tour de qualif", r_greet, str([m["text"] for m in wk.v.msgs[n:]][:4]))
    R.run_to_lap(3)
    R.run(30)
    d = e.mem.get(key)
    last = d.get("derniere_course") or {}
    check("memoire : resultat de la course retenu (position, depart, tours)", last.get("position") and last.get("tours"), str(last))
    msgs = e.messages(e.snapshot())
    check("memoire : donnee a l'IA avec les dates", any("Memoire du circuit" in m["content"] and "qualif_tour" in m["content"]
                                                         for m in msgs))
    last["jour"] = "2026-12-07"
    e.mem.put(key, derniere_course=last)
    P = TW.Session(wk, 0, minutes=60, fuel=60.0)
    n = len(wk.v.msgs)
    P.run(20)
    deadline = TJ.REAL_TIME() + 3
    while TJ.REAL_TIME() < deadline and not any("La dernière fois ici" in m["text"] for m in wk.v.msgs[n:]):
        REAL_SLEEP(0.05)
    p_greet = [m["text"] for m in wk.v.msgs[n:] if "La dernière fois ici" in m["text"]]
    check("memoire : week-end suivant, « la derniere fois ici, le 7/12, tu as fini P.. »", p_greet and "7/12" in p_greet[0],
          str(p_greet or [m["text"] for m in wk.v.msgs[n:]][:4]))


# ============================================================================ lot 5 : memoire de la journee (survit a un redemarrage)
class DayRig:
    """Une application Jona avec sa memoire du jour sur le disque (fichier temporaire), relancable comme en vrai."""

    def __init__(self, wk, path):
        self.clock, self.path = wk.clock, path
        self.start()

    def start(self):
        self.v = TJ.FakeVoice()
        self.ai = TJ.FakeAI()
        prof = J.Profile(os.path.join(TMP, "p_day.json"))
        self.e = J.Engineer(self.ai, self.v, prof, J.Phrases(os.path.join(TMP, "r_day.json")), day_file=self.path)
        self.e.pool = type("P", (), {"submit": lambda s, f: f()})()
        return self


def ai_memory(rig):
    """Le bloc « ce que le pilote t'a dit » envoye a l'IA lors de la derniere question."""
    for m in rig.ai.prompts[-1]:
        if m["role"] == "system" and m["content"].startswith("Ce que le pilote t'a dit"):
            return m["content"]
    return ""


def test_lot5_memory(wk):
    path = os.path.join(TMP, "memoire_du_jour.json")
    if os.path.exists(path):
        os.remove(path)
    real_file = J.DAY_FILE
    real_before = os.path.getmtime(real_file) if os.path.exists(real_file) else None
    rig = DayRig(wk, path)
    ask(rig, "Au début du circuit, tu remarques à chaque fois une baisse de mes positions, une chute des positions, "
             "ne prends pas en compte, c'est un bug de la carte.")
    ask(rig, "Donc là, pour te faire un petit topo, on est à 100 tours de course, je m'arrêterai tour 25, tour 50, tour 75. "
             "Je ferai trois arrêts et à chaque fois, je mettrai des médiums et je rajouterai entre 80 et 86 litres d'essence.")
    ask(rig, "Rappelle-moi au tour 40 de vérifier mes pressions.")
    ask(rig, "Je n'arriverai pas à le rattraper pour l'instant, il est en soft et moi je suis en pneus medium.")
    ask(rig, "Tais-toi jusqu'à nouvel ordre. Ferme-la. Tu ne dis plus rien jusqu'à nouvel ordre.")
    # une course de 4 h ou le pilote parle beaucoup : 60 questions, une toutes les 4 minutes
    for i in range(60):
        rig.clock[0] += 240
        ask(rig, f"Quel est l'écart avec la voiture de devant, question {i} ?")
    mem = ai_memory(rig)
    check("memoire : apres 4 h et 60 questions, l'IA a encore « c'est un bug de la carte » (avant : oublie apres 14 phrases)",
          "bug de la carte" in mem, mem[:200])
    check("memoire : chaque phrase est datee (session, tour, il y a combien de temps)", "il y a 4 h" in mem or "il y a 3 h" in mem, mem[:160])
    check("memoire : le bloc envoye a l'IA reste court (reponse pas ralentie)", len(mem) < 5800, str(len(mem)))
    check("memoire : la question en cours n'est pas repetee dans la memoire", "question 59" not in mem)
    check("memoire : ecrite sur le disque (fichier de test)", os.path.exists(path), path)

    # Jona est ferme puis relance 10 minutes plus tard
    rig.clock[0] += 600
    rig.start()
    e, v = rig.e, rig.v
    dp = e.driver_plan or {}
    check("redemarrage : les alertes de position restent coupees", "positions" in e.ignored, str(e.ignored))
    check("redemarrage : le silence demande reste en place", v.mute_level == 2, str(v.mute_level))
    check("redemarrage : le plan d'arrets est retrouve (tours 25, 50, 75, mediums, 80 a 86 L)",
          dp.get("laps") == [25, 50, 75] and dp.get("gomme") == "Medium" and dp.get("carburant") == (80, 86), str(dp))
    check("redemarrage : le rappel du tour 40 est retrouve", [r.get("lap") for r in e.reminders] == [40], str(e.reminders))
    check("redemarrage : les phrases de la journee et les derniers echanges sont retrouves",
          len(e.notes) >= 60 and len(e.history) == 6, f"{len(e.notes)} {len(e.history)}")
    S = TW.Session(rig, 2, laps=100, fuel=100.0, tank=100.0, in_pit=False, dt=0.25)
    S.run_to_lap(2)
    back = [m["text"] for m in S.msgs() if m["kind"] == "consigne"]
    check("redemarrage : une seule phrase dit ce qui reste en vigueur (silence, alertes coupees, rappel)",
          len(back) == 1 and "silence" in back[0] and "changements de position" in back[0] and "1 rappel" in back[0], str(back))
    bad = [m["text"] for m in S.msgs() if (m["kind"] or "").split(":")[0] in ("pos", "gap") or "place" in m["text"]]
    check("redemarrage : aucune annonce de position ensuite", not bad, str(bad[:3]))
    ask(rig, "Tu te souviens de ce que je t'ai dit sur le début du circuit ?")
    mem = ai_memory(rig)
    check("redemarrage : l'IA voit encore ce que tu as dit avant le redemarrage", "bug de la carte" in mem and "pneus medium" in mem,
          mem[:200])

    # autre circuit : le plan et le rappel de Suzuka ne s'appliquent plus
    rig.e.day_key = "monza|x|ks_ferrari_488_gt3"
    rig.e.mem_key = None
    S2 = TW.Session(rig, 2, laps=20, fuel=100.0, tank=100.0, in_pit=False, dt=0.25)
    S2.run_to_lap(1)
    check("autre circuit : plan et rappels d'avant effaces, consignes gardees",
          rig.e.driver_plan is None and not rig.e.reminders and "positions" in rig.e.ignored)

    # le lendemain (plus de 12 h sans Jona) : on repart de zero
    rig.e.save_day()
    rig.clock[0] += 13 * 3600
    rig.start()
    check("lendemain : plus de 12 h apres, tout repart de zero",
          not rig.e.ignored and rig.v.mute_level == 0 and not rig.e.notes and not rig.e.day_restored)

    # « efface ta memoire »
    ask(rig, "Ignore les écarts.")
    ask(rig, "Silence.")
    r = ask(rig, "Efface ta mémoire.")
    check("effacer : « efface ta mémoire » remet tout a zero", not rig.e.ignored and rig.v.mute_level == 0
          and len(rig.e.notes) <= 1 and "efface" in r, r)
    rig.clock[0] += 60
    rig.start()
    check("effacer : et ca reste efface apres un redemarrage", not rig.e.ignored and rig.v.mute_level == 0
          and not rig.e.day_restored, f"{rig.e.ignored} {rig.v.mute_level}")
    real_after = os.path.getmtime(real_file) if os.path.exists(real_file) else None
    check("tests : rien n'est ecrit dans le vrai dossier de Jona", real_after == real_before, real_file)


# ============================================================================ lot 6 : reactions humaines (tete, dernier tour, arrivee, abandon)
def finish_case(wk, pos, sp=5, lead_lap=None, ahead=None, behind=None, last_start=None, minutes=40, led=0, fastest=False,
                damaged=False):
    """Arrivee jouee directement : etat de fin de course impose, puis finish()."""
    fresh(wk)
    e = wk.e
    e.reset_session()
    now = J.time.time()
    e.started, e.start_time, e.phase, e.is_race, e.start_pos = True, now - minutes * 60, "course", True, sp
    e.last_laps, e.led_laps, e.lead_taken, e.last_lap_start_pos, e.worst_pos = 19, led, None, last_start, sp
    if lead_lap is not None:
        e.lead_taken = {"lap": lead_lap, "n": "Engel", "t": now - 30}
    e.best_ms = 100000
    e.best_other_cur = (99000, "Engel") if not fastest else (101000, "Engel")
    e.car_rep = {"niveau": 2, "niveau_txt": "dégâts moyens", "elements": ["avant gauche"]} if damaged else {"niveau": 0}
    n0, p0 = len(wk.v.msgs), len(e.ai.prompts)
    e.finish(pos, 100000, ahead, behind, 20)
    msgs = wk.v.msgs[n0:]
    end = [m["text"] for m in msgs if m["kind"] == "info:end"]
    deb = [m for m in msgs if m["kind"] == "debrief"]
    prompt = e.ai.prompts[-1][-1]["content"] if len(e.ai.prompts) > p0 else ""
    return end, deb, prompt


def test_lot6_finish_reactions(wk):
    car = lambda n, g: {"nom": n, "_gap": g}
    end, deb, prompt = finish_case(wk, 1, sp=3, lead_lap=19, behind=car("Engel Maro", 0.4), led=1)
    check("arrivee : victoire arrachee dans le dernier tour -> explosion de joie", end and TW.said(end[:1], "win_last_lap"), str(end))
    check("arrivee : puis les faits (parti P3, tours en tete), sans rien inventer",
          len(end) == 2 and "Parti P3" in end[1] and "en tête" in end[1], str(end))
    check("arrivee : debrief chaleureux (joie), ton « fier », faits reels transmis",
          deb and deb[0]["emotion"] == "joie" and "fier" in prompt and '"position": 1' in prompt, prompt[:160])
    end, deb, prompt = finish_case(wk, 1, sp=1, behind=car("Engel", 0.4), led=19)
    check("arrivee : victoire serree -> « pour 4 dixiemes »", TW.said(end[:1], "win_close") and "4 dixièmes" in end[0], str(end))
    check("arrivee : mene de bout en bout -> dit comme tel", len(end) == 2 and "bout en bout" in end[1], str(end))
    end, deb, prompt = finish_case(wk, 1, sp=2, behind=car("Engel", 12.0), minutes=241, led=8)
    check("arrivee : victoire apres 4 h -> « 4 heures de course »", TW.said(end[:1], "win_long") and "4 heures" in end[0], str(end))
    check("arrivee : la duree n'est pas redite dans la phrase de faits", len(end) < 2 or "heures" not in end[1], str(end))
    end, deb, prompt = finish_case(wk, 1, sp=9, behind=car("Engel", 6.0), led=3, fastest=True)
    check("arrivee : victoire en partant de loin + meilleur tour de la course",
          TW.said(end[:1], "win_comeback") and "P9" in end[0] and "meilleur tour de la course" in end[1], str(end))
    end, deb, prompt = finish_case(wk, 2, sp=4, ahead=car("Engel", 0.3), behind=car("Bell", 5.0))
    check("arrivee : P2 a 3 dixiemes du vainqueur -> « si pres », deception et fierte", TW.said(end[:1], "podium_close"), str(end))
    end, deb, prompt = finish_case(wk, 6, sp=6, last_start=4)
    check("arrivee : 2 places perdues dans le dernier tour -> rageant, ton decu",
          TW.said(end[:1], "finish_lost_last") and deb and deb[0]["emotion"] == "decu" and "encourageant" in prompt, str(end))
    end, deb, prompt = finish_case(wk, 12, sp=8, fastest=True)
    check("arrivee : course ratee mais meilleur tour -> il le souligne", any("meilleur tour de la course" in x for x in end), str(end))
    end, deb, prompt = finish_case(wk, 7, sp=7, damaged=True)
    check("arrivee : voiture abimee ramenee -> il le salue", TW.said(end[:1], "finish_damaged"), str(end))
    r = ask(wk, "On a fini septièmes, t'as vu ?")
    sysm = " ".join(m["content"] for m in wk.e.ai.prompts[-1] if m["role"] == "system")
    check("apres l'arrivee : l'IA connait le resultat pour en parler comme un humain", "Resultat de la course" in sysm
          and '"position": 7' in sysm)
    fresh(wk)
    wk.e.race_result = None


def test_lot6_lead_and_last_lap(wk):
    fresh(wk)
    S = TW.Session(wk, 2, laps=8, fuel=100.0, tank=100.0, in_pit=False, n=3, dt=0.25)
    S.base[0] = 53.0                                   # plus rapide que tout le monde : il remonte de P3 a P1
    S.run_to_lap(3)
    lead = [m["text"] for m in S.msgs() if m["kind"] == "pos" and ("TÊTE" in m["text"] or "tête" in m["text"] or "Leader" in m["text"] or "P1" in m["text"])]
    check("course : prise de tete annoncee avec emotion (et le nom du pilote passe)", lead and (TW.said(lead, "lead_taken")
          or TW.said(lead, "lead_taken_nn")), str(lead))
    S.base[0] = 46.0                                   # il ralentit : Engel repasse
    S.run(200, until=lambda: wk.e.state.get("pilote", {}).get("position") == 2)
    S.run(10)
    lost = [m["text"] for m in S.msgs() if m["kind"] == "pos" and TW.said([m["text"]], "lead_lost")]
    check("course : perte de la tete -> encourageant, pas un simple « P2 »", lost, str([m["text"] for m in S.msgs()][-4:]))
    S.base[0] = 56.0
    S.run_to_lap(8)
    S.run(30, until=lambda: wk.e.phase == "fini")
    last = [m["text"] for m in S.msgs() if m["kind"] == "lap:last"]
    check("dernier tour : message selon la situation (en tete, ecart)", last and (TW.said(last, "last_lap_lead")
          or TW.said(last, "last_lap_lead_close")), str(last))
    check("course : resultat retenu (victoire, tours en tete)", (wk.e.race_result or {}).get("resultat") == "win"
          and wk.e.race_result["tours_en_tete"] >= 2, str(wk.e.race_result))
    fresh(wk)
    wk.e.race_result = None


def test_lot6_abandon(wk):
    fresh(wk)
    S = TW.Session(wk, 2, laps=40, fuel=100.0, tank=100.0, in_pit=False, dt=0.25)
    S.run_to_lap(3)
    r = ask(wk, "Je crois que je vais abandonner, c'est fini pour moi.")
    check("abandon : voiture en bon etat -> il verifie avant d'accepter (place, tours restants, tu es sur ?)",
          wk.e.phase == "course" and "rien de grave" in r and "encore" in r and "j'abandonne" in r, r)
    r = ask(wk, "Oui, j'abandonne.")
    check("abandon : confirme -> accepte avec humanite, et dit ou tu en etais", wk.e.phase == "abandon"
          and TW.said([r], "retire_accept") and "Tu étais P" in r, r)
    deb = [m for m in S.msgs() if m["kind"] == "debrief"]
    check("abandon : debrief de soutien (ton calme, faits reels, aucun reproche)", deb and deb[-1]["emotion"] == "calme"
          and "Soutien" in wk.e.ai.prompts[-1][-1]["content"], str(deb[-1:]))
    n = len(wk.v.msgs)
    S.run_to_lap(6)
    chat = [m["text"] for m in wk.v.msgs[n:] if (m["kind"] or "").split(":")[0] in ("lap", "pos", "gap", "insight", "strat", "pit")]
    check("abandon : ensuite, plus de chrono ni de positions ni d'appels au box", not chat, str(chat[:3]))
    moving = [m["text"] for m in wk.v.msgs[n:] if m["kind"] == "consigne"]
    check("abandon : il remarque que tu roules encore a fond et demande si tu repars", moving
          and TW.said(moving, "abandon_moving"), str(moving))
    r = ask(wk, "Finalement je continue.")
    check("abandon : « finalement je continue » -> il reprend tout", wk.e.phase == "course" and TW.said([r], "continue_back"), r)
    r = ask(wk, "Est-ce que je dois abandonner ?")
    check("abandon : une question n'est pas un abandon -> evaluation, c'est toi qui decides",
          wk.e.phase == "course" and "C'est toi qui décides" in r, r)
    r = ask(wk, "Non, je continue.")
    check("abandon : « non, je continue » apres sa question -> on repart", wk.e.phase == "course" and TW.said([r], "continue_back"), r)
    wk.e.car_rep = {"niveau": 4, "niveau_txt": "hors service", "elements": ["moteur"]}
    r = ask(wk, "J'abandonne.")
    check("abandon : voiture hors d'usage -> accepte tout de suite", wk.e.phase == "abandon" and "Tu étais P" in r, r)
    fresh(wk)
    wk.e.race_result = None


def test_lot6_stopped_and_quit(wk):
    fresh(wk)
    S = TW.Session(wk, 2, laps=40, fuel=100.0, tank=100.0, in_pit=False, dt=0.25)
    S.run_to_lap(2)
    e = wk.e
    now = J.time.time()
    e.phase = "incident"
    e.inc = {"t": now, "kind": "contact", "confirmed": True, "pos_before": 5, "traffic_t": 0, "slow_since": None,
             "said_damage": True, "level": 4}
    e.car_rep = {"niveau": 4, "niveau_txt": "hors service", "elements": ["moteur"]}
    S.base[0] = 0.0
    S.run(50)
    asked = [m["text"] for m in S.msgs() if m["kind"] == "recover" and (TW.said([m["text"]], "stopped_ask")
                                                                        or TW.said([m["text"]], "stopped_ask_dead"))]
    check("arret apres incident : il demande d'abord si tu peux repartir (pas d'abandon decide tout seul)",
          asked and e.phase != "abandon", str(asked))
    S.run(130)
    check("arret apres incident : sans reponse 2 min plus tard, il conclut a l'abandon avec douceur", e.phase == "abandon")
    fresh(wk)
    S = TW.Session(wk, 2, laps=40, fuel=100.0, tank=100.0, in_pit=False, dt=0.25)
    S.run_to_lap(2)
    n = len(wk.v.msgs)
    wk.e.race_left()
    t = [m["text"] for m in wk.v.msgs[n:]]
    check("jeu ferme en pleine course : il le dit sans supposer (quittee ou plantage) et dit ou tu en etais",
          t and "tu l'as quittée, ou le jeu s'est fermé" in t[0] and "Tu étais P" in t[0], str(t))
    fresh(wk)
    wk.e.race_result = None


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    wk = TW.Weekend()
    tests = [test_glitch, test_real_drop, test_slow_cars_one_alert, test_estimates_need_hit, test_mute_levels, test_ignore,
             test_driver_plan, test_plan_fuel_short]
    tests += [globals()[n] for n in sorted(globals()) if n.startswith("test_lot") and callable(globals()[n])]
    for f in tests:
        try:
            f(wk)
        except Exception:
            import traceback
            traceback.print_exc()
            check(f.__name__ + " : exception", False)
    J.time.time = TJ.REAL_TIME
    ok = sum(1 for _, c, _ in results if c)
    print(f"\n{ok}/{len(results)} verifications reussies")
    sys.exit(0 if ok == len(results) else 1)
