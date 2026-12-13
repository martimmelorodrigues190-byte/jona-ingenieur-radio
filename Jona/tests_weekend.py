# -*- coding: utf-8 -*-
"""Week-end de course simule (sans AC) : essais libres, qualification, puis course de 4 heures au temps avec
ravitaillements et pneus. Verifie ce que Jona dit, quand, et qu'il tient la distance.  python -I tests_weekend.py"""
import collections, json, math, os, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_jona as TJ
import jona_core as J

check, results, TMP = TJ.check, TJ.results, TJ.TMP
L = 5771.0
PIT_SPEED = 22.0          # m/s dans la voie des stands


class Weekend:
    """Un seul ingenieur pour tout le week-end (comme dans l'application) ; chaque session repart de reset_session."""

    def __init__(self):
        self.clock = [100000.0]
        J.time.time = lambda: self.clock[0]
        J.TRACK_FILE = os.path.join(TMP, "circuits_weekend.json")
        if os.path.exists(J.TRACK_FILE):
            os.remove(J.TRACK_FILE)
        self.v = TJ.FakeVoice()
        prof = J.Profile(os.path.join(TMP, "p_weekend.json"))
        self.e = J.Engineer(TJ.FakeAI(), self.v, prof, J.Phrases(os.path.join(TMP, "r_weekend.json")))
        self.e.pool = type("P", (), {"submit": lambda s, f: f()})()       # accueil et debrief executes tout de suite
        J.time.sleep = lambda s: None                                       # pas d'attente reelle dans le debrief


class Session:
    def __init__(self, wk, session, minutes=None, laps=0, tank=100.0, fuel=100.0, cons=3.0, wear=0.12, extra=False,
                 in_pit=True, n=8, dt=0.1):
        self.wk, self.e, self.v, self.clock = wk, wk.e, wk.v, wk.clock
        self.session, self.minutes, self.laps, self.dt = session, minutes, laps, dt
        self.tank, self.fuel, self.cons, self.wear_rate = tank, fuel, cons, wear
        self.t0 = self.clock[0]
        self.msg0 = len(self.v.msgs)
        s = self.s = J.Static()
        s.track, s.carModel, s.playerName, s.trackSPlineLength = "rt_suzuka", "ks_ferrari_488_gt3", "Martim", L
        s.maxFuel, s.sectorCount, s.isTimedRace, s.hasExtraLap, s.aidFuelRate = tank, 3, int(bool(minutes)), int(extra), 1.0
        self.N = n
        self.names = ["Martim", "Engel", "Bell", "Estre", "Rigon", "Vanthoor", "Parente", "Rast"][:n]
        self.base = [50.0, 50.6, 49.8, 49.7, 49.6, 49.5, 49.4, 49.3][:n]       # m/s ; Engel est le plus rapide
        if session == 2:
            self.prog = [0.030, 0.050, 0.045, 0.040, 0.035, 0.025, 0.020, 0.015][:n]
        else:
            self.prog = [0.95 - 1.0] + [0.1 * i for i in range(1, n)]          # je pars du box (avant la ligne)
        self.speed = [0.0] * n
        self.lap_start = self.clock[0]
        self.last_ms, self.best_ms = 0, 0
        self.mult = [1.0, 1.0, 1.0]
        self.lap_mult = {}                     # tour -> multiplicateurs de vitesse par secteur
        self.wear = [100.0] * 4
        self.in_pit, self.in_box, self.box_until = in_pit, in_pit, self.clock[0] + (5 if in_pit else 0)
        self.want_pit, self.pending_service, self.stops, self.min_fuel = False, False, [], fuel
        self.hot = False
        self.slow_car = None                   # (idx, until) : voiture lente imposee (qualif, trafic)
        self.opp_inpit, self.opp_inbox = set(), set()   # adversaires dans la voie des stands / arretes au box
        self.tyre_t = None                     # temperature imposee des pneus (sinon 85, ou 104 si « hot »)
        self.e.reset_session()
        self.e.session_key = (session, s.track, s.carModel)
        self.e.last_laps = -1

    def t(self):
        return self.clock[0]

    def my_lap(self):
        return int(self.prog[0]) if self.prog[0] >= 0 else 0

    def step(self):
        dt, now = self.dt, self.clock[0] + self.dt
        self.clock[0] = now
        lap = self.my_lap()
        spl = self.prog[0] % 1.0
        # --- ma voiture : piste, voie des stands, arret au box
        if self.in_box:
            v = 0.0
            if now >= self.box_until:
                self.in_box = False
        elif self.in_pit:
            v = PIT_SPEED
            if 0.05 <= spl < 0.5 and self.prog[0] >= 0:
                self.in_pit = False
        else:
            if self.session == 2 and now - self.t0 < 3:
                v = 0.0                                                  # grille
            else:
                m = self.lap_mult.get(lap + 1, self.mult)[min(2, int(spl * 3))]
                v = self.base[0] * m * (1 - 0.002 * (100 - min(self.wear)))
            if self.want_pit and spl >= 0.96:
                self.in_pit, self.want_pit, self.pending_service = True, False, True
        old = self.prog[0]
        self.prog[0] += v * dt / L
        if math.floor(self.prog[0]) > math.floor(old):                 # passage sur la ligne
            if self.in_pit and self.pending_service:
                self.pending_service = False
                self.service()
            if self.prog[0] >= 1:
                ms = int((now - self.lap_start) * 1000)
                self.last_ms = ms
                if not self.best_ms or ms < self.best_ms:
                    self.best_ms = ms
            self.lap_start = now
        dist = v * dt
        self.fuel -= self.cons * dist / L
        self.min_fuel = min(self.min_fuel, self.fuel)
        self.wear = [w - self.wear_rate * dist / L for w in self.wear]
        # --- adversaires
        for i in range(1, self.N):
            sp = self.base[i]
            if self.slow_car and self.slow_car[0] == i and now < self.slow_car[1]:
                sp = 20.0
            if self.session == 2 and now - self.t0 < 3:
                sp = 0.0
            sp = self.opp_speed(i, sp, now)
            self.speed[i] = sp
            self.prog[i] += sp * dt / L
        self.speed[0] = v
        self.push(now, spl, v)

    def brake_input(self, spl):
        """Pedale de frein a cette position de la piste (0 par defaut ; les tests du bon moment pour parler la changent)."""
        return 0.0

    def opp_speed(self, i, sp, now):
        """Vitesse d'un adversaire a cet instant (les tests de strategie la surchargent : arrets, voiture qui suit)."""
        return sp

    def service(self):
        """Au box : on applique le plan de Jona (comme le pilote dans le menu d'AC) ; carburant en mode « ajout »."""
        plan = self.e.pits.plan or {}
        before, room = self.fuel, self.tank - self.fuel
        add = plan.get("carburant_a_ajouter_l", 0)
        self.fuel = min(self.tank, self.fuel + add)
        tyres = bool(plan.get("pneus"))
        if tyres:
            self.wear = [100.0] * 4
        self.stops.append({"t": self.clock[0] - self.t0, "lap": self.my_lap(), "fuel_before": round(before, 1),
                           "room": round(room, 1), "add": add, "tyres": tyres, "plein": bool(plan.get("plein"))})
        self.in_box, self.box_until = True, self.clock[0] + 25 + add * 0.3

    def push(self, now, spl, v):
        g, p, c = J.Graphics(), J.Physics(), J.Cars()
        g.status, g.session, g.numberOfLaps = 2, self.session, self.laps
        g.completedLaps, g.normalizedCarPosition = self.my_lap(), spl
        g.iCurrentTime, g.iLastTime, g.iBestTime = int((now - self.lap_start) * 1000), self.last_ms, self.best_ms
        g.currentSectorIndex = min(2, int(spl * 3))
        g.distanceTraveled = max(0.0, self.prog[0]) * L
        g.isInPitLane, g.isInPit = int(self.in_pit), int(self.in_box)
        if self.minutes:
            g.sessionTimeLeft = self.minutes * 60000 - (now - self.t0) * 1000
        p.speedKmh, p.fuel, p.airTemp, p.roadTemp, p.rpms, p.gear = v * 3.6, max(0.0, self.fuel), 24, 31, 7000, 4
        p.localVelocity[2] = v
        p.brake = self.brake_input(spl)
        for i in range(4):
            p.tyreCoreTemperature[i] = self.tyre_t if self.tyre_t is not None else (104 if self.hot else 85)
            p.wheelsPressure[i], p.tyreWear[i] = 27.5, self.wear[i]
        c.numVehicles = self.N
        order = sorted(range(self.N), key=lambda i: -self.prog[i])
        bests = {i: (self.best_ms if i == 0 else int(L / self.base[i] * 1000)) for i in range(self.N)}
        by_best = sorted(range(self.N), key=lambda i: (bests[i] <= 0, bests[i]))
        for rank, i in enumerate(order):
            vv = c.vehicleInfo[i]
            vv.isConnected, vv.driverName, vv.carModel = 1, self.names[i].encode(), b"ks_mercedes_amg_gt3"
            vv.lapCount, vv.splinePosition, vv.speedMS = max(0, int(self.prog[i])), self.prog[i] % 1, self.speed[i]
            vv.isCarInPitline, vv.isCarInPit = int(i in self.opp_inpit), int(i in self.opp_inbox)
            vv.carRealTimeLeaderboardPosition = rank
            vv.carLeaderboardPosition = by_best.index(i)
            vv.lastLapTimeMS = bests[i] if i else self.last_ms
            vv.bestLapMS = bests[i] if (i or self.best_ms) else 0
        g.position = (order.index(0) if self.session == 2 else by_best.index(0)) + 1
        self.e.update(now, g, p, self.s, [(i, c.vehicleInfo[i]) for i in range(self.N)])

    def run(self, seconds, until=None):
        end = self.clock[0] + seconds
        while self.clock[0] < end:
            self.step()
            if until and until():
                return True
        return False

    def run_to_lap(self, lap, limit=4000):
        return self.run(limit, until=lambda: self.my_lap() >= lap)

    def msgs(self):
        return self.v.msgs[self.msg0:]

    def texts(self, kind=None):
        return [m["text"] for m in self.msgs() if kind is None or m["kind"] == kind]


def phrases_of(cat):
    import jona_phrases as PH
    pats = []
    for tpl in PH.C[cat]:
        rx = re.escape(tpl.lstrip("~"))
        rx = re.sub(r"\\\{[a-z]+\\\}", ".+?", rx)
        pats.append(re.compile("^" + rx + "$") if False else re.compile(rx))
    return pats


def said(texts, cat):
    pats = phrases_of(cat)
    return [t for t in texts if any(p.search(t) for p in pats)]


# ============================================================================ 1. essais libres
def test_practice(wk):
    S = Session(wk, 0, minutes=60, fuel=60.0)
    S.lap_mult = {4: [1.012, 1.0, 0.985], 5: [1.0, 0.975, 1.0]}     # tour 4 : S1 plus rapide, S3 plus lent ; tour 5 : S2 lent
    S.run_to_lap(1)
    early = S.texts("lap")
    check("essais : tour de sortie du stand pas commente comme un chrono", not early, str(early))
    S.run_to_lap(2)
    t2 = S.texts("lap")
    check("essais : 1er tour lance -> chrono annonce", t2 and re.search(r"\d \d\d \d", t2[-1]), str(t2))
    S.run_to_lap(5)
    t5 = S.texts("lap")[-1]
    check("essais : tour avec un secteur lent -> Jona dit quel secteur (2) et combien",
          "secteur 2" in t5.lower() and re.search(r"(dixième|seconde)", t5), t5)
    S.run_to_lap(7)
    allt = S.texts("lap")
    check("essais : regularite commentee apres 5 tours propres", said(allt, "consistency_spread") or said(allt, "consistency_praise"),
          str(allt[-3:]))
    check("essais : conso mesuree annoncee une fois, avec l'autonomie d'un plein",
          len(said(allt, "practice_fuel")) == 1 and re.search(r"3,0 litres", " ".join(said(allt, "practice_fuel"))),
          str(said(allt, "practice_fuel")))
    S.run_to_lap(9)
    allt = S.texts("lap")
    check("essais : tour ideal (meilleurs secteurs) annonce quand il y a du temps a gagner", said(allt, "ideal_lap"), str(allt))
    st = wk.e.snapshot()
    sec = st.get("secteurs_pilote", {})
    check("essais : secteurs du pilote dans les donnees de l'IA (meilleurs, dernier tour, tour ideal)",
          isinstance(sec, dict) and len(sec.get("meilleurs_s", [])) == 3 and sec.get("tour_ideal"), str(sec)[:200])
    prep = st.get("preparation_course", {})
    check("essais : preparation de course (arrets selon la duree, 4 h comprise)",
          isinstance(prep, dict) and prep.get("arrets_carburant_selon_duree", {}).get("4 h") == 3, str(prep))
    persona = wk.e.persona(st)
    check("essais : consigne de session dans le prompt (essais libres)", "ESSAIS LIBRES" in persona)
    mem = json.load(open(J.TRACK_FILE, encoding="utf-8"))
    d = list(mem.values())[0] if mem else {}
    check("essais : conso et rythme gardes pour la course (fichier circuit)",
          abs(d.get("conso", 0) - 3.0) < 0.1 and 110000 < d.get("tour_ms", 0) < 120000, str(d))
    over = [m["text"] for m in S.msgs() if m["kind"] == "lap" and len(m["text"].split()) > 40]
    check("essais : messages de tour courts", not over, str(over))


# ============================================================================ 2. qualification
def test_quali(wk):
    S = Session(wk, 1, minutes=15, fuel=30.0)
    S.run_to_lap(1)
    t = S.texts("lap")
    check("qualif : fin du tour de sortie -> annonce du tour lance", said(t, "quali_push"), str(t))
    # trafic pendant le tour lance : Bell (idx 2) roule lentement 400 m devant
    S.run(20)
    me = S.prog[0]
    S.prog[2], S.slow_car = me + 400 / L, (2, S.t() + 40)
    S.run(15)
    other = S.texts("other")
    check("qualif : voiture lente devant pendant le tour lance -> alerte trafic avec la distance",
          said(other, "quali_traffic") and re.search(r"\d+ mètres", other[-1]), str(other))
    S.run_to_lap(2)
    t = S.texts("lap")[-1]
    check("qualif : tour lance -> chrono, position provisoire et ecart a la pole (Engel)",
          re.search(r"P\d", t) and "Engel" in t and re.search(r"(seconde|dixième)", t), t)
    S.hot = True
    S.run_to_lap(3)
    t = S.texts("lap")[-1]
    check("qualif : pneus trop chauds -> tour de refroidissement conseille", said([t], "quali_cooldown"), t)
    S.hot = False
    S.run(15 * 60, until=lambda: S.t() - S.t0 > 15 * 60 + 2)
    info = S.texts("info")
    check("qualif : temps restant annonce (10 puis 5 minutes)",
          any("10 minutes" in x for x in info) and any("5 minutes" in x for x in info), str(info))
    check("qualif : chrono a zero -> finir le tour lance", said(info, "quali_time_up"), str(info))
    S.run_to_lap(S.my_lap() + 1)
    t = S.texts("lap")
    check("qualif : fin de seance -> position et meilleur tour", said(t, "quali_end") and wk.e.phase == "fini", str(t[-2:]))
    check("qualif : consigne de session dans le prompt", "QUALIFICATION" in wk.e.persona(wk.e.snapshot()))


# ============================================================================ 3. course de 4 heures
def test_race_4h(wk):
    t_real = TJ.REAL_TIME()
    S = Session(wk, 2, minutes=240, fuel=100.0, tank=100.0, cons=3.0, wear=0.12, in_pit=False, dt=0.5)
    log_sizes = []
    finish_t = None
    stops_said = collections.Counter()

    def policy():
        k = len(wk.e.pits.results)
        if (f"box_now{k}" in wk.e.said_once or f"fuel_crit{k}" in wk.e.said_once) and not S.in_pit and not S.want_pit:
            S.want_pit = True
        return wk.e.phase == "fini"

    done = S.run(4 * 3600 + 900, until=policy)
    finish_t = S.t() - S.t0
    S.run(60)
    msgs, texts = S.msgs(), S.texts()
    info = [m["text"] for m in msgs if m["kind"].split(":")[0] == "info"]
    check("4 h : accueil avec le plan carburant des essais (3 arrets)",
          any(re.search(r"3 arrêts", x) for x in said(info, "prep_plan")), str(info[:3]))
    check("4 h : jamais en panne seche", S.min_fuel > 0, f"minimum {S.min_fuel:.1f} L")
    check("4 h : 3 arrets carburant", len(S.stops) == 3, json.dumps(S.stops, ensure_ascii=False))
    check("4 h : carburant demande jamais au-dela de la place dans le reservoir",
          all(st["add"] <= st["room"] + 1 for st in S.stops), json.dumps(S.stops, ensure_ascii=False))
    check("4 h : pleins aux premiers arrets, complement au dernier",
          [st["plein"] for st in S.stops] == [True, True, False], json.dumps(S.stops, ensure_ascii=False))
    pit = [m["text"] for m in msgs if m["kind"].split(":")[0] == "pit"]
    check("4 h : a chaque relais, appel « arret dans 2-3 tours » puis « box ce tour » avec le plan",
          len(said(pit, "box_soon")) == 3 and len(said(pit, "box_now")) == 3 and all("litres" in x for x in said(pit, "box_now")),
          str([x for x in pit][:8]))
    check("4 h : pas d'alerte « toujours au stand » pendant un ravitaillement normal", not said(pit, "stopped_pits"),
          str(said(pit, "stopped_pits")))
    check("4 h : pneus changes quand l'usure projetee passe sous le seuil",
          any(st["tyres"] for st in S.stops), json.dumps(S.stops, ensure_ascii=False))
    plan_ann = [m for m in msgs if "Plan" in m["text"] or "plan" in m["text"]]
    check("4 h : le plan d'arret n'est pas reannonce a chaque tour", len(plan_ann) <= 12, f"{len(plan_ann)} annonces")
    hourly = [m["text"] for m in msgs if m["kind"] == "info:hour"]
    timeleft = [x for x in said(texts, "time_left") if x not in hourly]
    check("4 h : temps restant (bilan de chaque heure, puis dernieres minutes) sans repetition",
          len(hourly) == 3 and "Il reste 2 h" in hourly[0] and "Il reste 1 h" in hourly[1]
          and any("5 minutes" in x for x in timeleft) and not any("heure" in x for x in timeleft) and len(timeleft) <= 6,
          str(hourly + timeleft))
    check("4 h : mi-course annoncee une fois", len(said(texts, "mid_race")) == 1, str(said(texts, "mid_race")))
    check("4 h : chrono a zero -> « dernier tour » une seule fois", len(said(info, "time_up_last")) == 1, str(info[-4:]))
    fin = [m["text"] for m in msgs if m["kind"].split(":")[0] == "info" and any(said([m["text"]], c) for c in
           ("finish_win", "finish_podium", "finish_top10", "finish_gain", "finish_loss", "finish_other", "win_last_lap",
            "win_close", "win_comeback", "win_long", "podium_close", "finish_lost_last", "finish_gained_last", "finish_damaged"))]
    check("4 h : arrivee detectee apres le chrono, une seule fois", len(fin) == 1 and finish_t >= 4 * 3600, f"{fin} a {finish_t:.0f} s")
    check("4 h : debrief apres l'arrivee", any(m["kind"] == "debrief" for m in msgs))
    per_hour = collections.Counter(int((m["t"] - S.t0) // 3600) for m in msgs)
    laps_h = collections.Counter(int((m["t"] - S.t0) // 3600) for m in msgs if m["kind"] == "lap")
    check("4 h : pas de bavardage (1re heure <= 50 messages avec depart et depassements, ensuite <= 35 par heure)",
          per_hour[0] <= 50 and max(n for h, n in per_hour.items() if h) <= 35,
          f"messages par heure {dict(per_hour)}, dont tours {dict(laps_h)}")
    same = collections.Counter(texts).most_common(3)
    check("4 h : pas la meme phrase en boucle", same[0][1] <= 12, str(same))
    e = wk.e
    sizes = {"lap_times": len(e.lap_times), "events": len(e.events), "clean": len(e.clean_laps), "fuel.laps": len(e.fuel.laps),
             "said": len(e.voice.said), "coord": len(e.coord.active), "cooldown": len(e.cooldown)}
    check("4 h : memoire bornee apres 4 h", sizes["lap_times"] <= 500 and sizes["events"] <= 40 and sizes["cooldown"] < 200, str(sizes))
    st_size = len(json.dumps(e.snapshot(), ensure_ascii=False, default=str))
    check("4 h : donnees envoyees a l'IA de taille raisonnable", st_size < 20000, f"{st_size} caracteres")
    check("4 h : consigne course longue dans le prompt", "COURSE LONGUE" in e.persona(e.snapshot()))
    log_kb = os.path.getsize(J.LOG_FILE) / 1024 if os.path.exists(J.LOG_FILE) else 0
    check("4 h : journal raisonnable", log_kb < 2048, f"{log_kb:.0f} Ko")
    print(f"      (simulation 4 h en {TJ.REAL_TIME() - t_real:.0f} s reelles ; arrets : {json.dumps(S.stops, ensure_ascii=False)})")
    print("      messages radio de la course :", len(msgs), "| par heure :", dict(per_hour))


# ============================================================================ 4. erreurs repetees : journal borne
def test_error_log(wk):
    e = wk.e
    calls = [0]

    def boom():
        calls[0] += 1
        if calls[0] > 400:
            raise SystemExit
        raise ValueError("panne simulee")
    e.tick, real_sleep = boom, J.time.sleep
    J.time.sleep = lambda s: wk.clock.__setitem__(0, wk.clock[0] + s)
    size0 = os.path.getsize(J.LOG_FILE) if os.path.exists(J.LOG_FILE) else 0
    try:
        e.run()
    except SystemExit:
        pass
    J.time.sleep = real_sleep
    grown = os.path.getsize(J.LOG_FILE) - size0
    check("journal : une erreur repetee 400 fois n'est ecrite qu'une fois par minute", grown < 8000, f"+{grown} octets")


if __name__ == "__main__":
    sys.stdout.reconfigure(errors="replace")
    wk = Weekend()
    for f in (test_practice, test_quali, test_race_4h, test_error_log):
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
