# -*- coding: utf-8 -*-
"""Scenarios representatifs (sans AC) : python tests_scenarios.py [--reel]"""
import array, math, os, re, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tests_jona as TJ
import jona_core as J
import jona_agents as A
import jona_phrases as PH

check, results, REAL_TIME, TMP = TJ.check, TJ.results, TJ.REAL_TIME, TJ.TMP


class Sim2(TJ.Sim):
    """Course simulee avec donnees internes (suspensions, moteur, gonflage) et stands."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.susp, self.engine, self.infl = [0.0] * 4, 1000.0, [1.0] * 4
        self.in_pit, self.in_box, self.fuel, self.rpm, self.wear = False, False, 30.0, 6000, [99.0] * 4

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
        g.isInPitLane, g.isInPit = int(self.in_pit), int(self.in_box)
        p.speedKmh, p.fuel, p.airTemp, p.roadTemp, p.rpms, p.gear = my_kmh, self.fuel, 26, 29, self.rpm, 4
        p.accG[0], p.localAngularVel[1], p.carDamage[0] = accg, yaw, self.dmg
        p.localVelocity[2] = my_kmh / 3.6
        for i in range(4):
            p.tyreCoreTemperature[i], p.wheelsPressure[i], p.tyreWear[i] = 80, 27.5, self.wear[i]
        c.numVehicles, c.isInternalMemoryModuleLoaded = self.N, 1
        order = sorted(range(self.N), key=lambda i: -self.prog[i])
        for rank, i in enumerate(order):
            vv = c.vehicleInfo[i]
            vv.isConnected, vv.driverName, vv.carModel = 1, self.names[i].encode(), b"ks_mercedes_amg_gt3"
            vv.lapCount, vv.splinePosition, vv.speedMS = int(self.prog[i]), self.prog[i] % 1, self.speed[i]
            vv.carRealTimeLeaderboardPosition = rank
            vv.lastLapTimeMS, vv.bestLapMS = 131000 + i * 300, 130800 + i * 200
        me = c.vehicleInfo[0]
        for i in range(4):
            me.suspensionDamage[i], me.tyreInflation[i] = self.susp[i], self.infl[i]
        me.engineLifeLeft = self.engine
        self.e.update(self.clock[0], g, p, self.s, [(i, c.vehicleInfo[i]) for i in range(self.N)], None, me, True)

    def run_to_race(self, seconds=40):
        for _ in range(30):
            self.step(0.1, 0, 0)
        for _ in range(int(seconds * 10)):
            self.step(0.1, 180, 50)

    def msgs_after(self, t):
        return [m for m in self.v.msgs if m["t"] >= t]


def has_ca_va(text):
    return bool(re.search(r"(tout va bien|ça va \?|tu es entier|tu es ok|t'es ok)", text.lower()))


# ----------------------------------------------------------------------------- 1. contact minime
def scenario_contact_minime():
    sim = Sim2()
    sim.run_to_race()
    t = sim.t()
    sim.dmg += 0.8                       # frottement : +0,8 en carrosserie, aucune perte de vitesse
    for _ in range(60):
        sim.step(0.1, 180, 50)
    after = sim.msgs_after(t)
    check("contact minime : pas de phase incident", sim.e.phase == "course" and not [m for m in after if m["kind"] == "incident"],
          str([m["text"] for m in after]))
    check("contact minime : pas de 'Tout va bien ?' alarmiste", not any(has_ca_va(m["text"]) for m in after),
          str([m["text"] for m in after if m["kind"] == "incident_light"]))
    check("contact minime : classe 'contact leger sans consequence'", any("contact leger" in e for _, e in sim.e.events))


# ----------------------------------------------------------------------------- 2. accident important
def scenario_accident_important():
    sim = Sim2()
    sim.run_to_race()
    t = sim.t()
    sim.dmg += 70                        # avant tres touche
    sim.susp[0] = 0.15                   # suspension avant gauche
    sim.step(0.1, 60, 50, accg=5.0)
    for _ in range(50):
        sim.step(0.1, 2, 50)
    after = sim.msgs_after(t)
    inc = [m for m in after if m["kind"] == "incident"]
    rep = sim.e.car_rep
    check("accident : gravite 'retour aux stands conseille'", rep.get("niveau") == 3, rep.get("niveau_txt"))
    check("accident : elements identifies (carrosserie avant + suspension avant gauche)",
          any("avant" in e for e in rep.get("elements", [])) and any("suspension avant gauche" in e for e in rep.get("elements", [])),
          str(rep.get("elements")))
    check("accident : premiere annonce = stand conseille avec la raison", inc and inc[0]["pri"] == 0 and re.search(r"(stand|box|rentre)", inc[0]["text"].lower()),
          inc and inc[0]["text"])
    check("accident : consequence aero expliquee (sous-virage / appui)",
          any(m["kind"] == "car" and re.search(r"(appui|sous-virage|élargir|mordant|nez|aéro|avant)", m["text"]) for m in after),
          str([m["text"] for m in after if m["kind"] == "car"]))
    check("accident : plan d'arret prepare (reparations)", sim.e.pits.plan and sim.e.pits.plan.get("reparer_suspension")
          and sim.e.pits.plan.get("reparer_carrosserie"), str(sim.e.pits.plan))
    check("accident : annonces secondaires supprimees", not [m for m in after if m["kind"] in ("pos", "gap", "lap")])


# ----------------------------------------------------------------------------- 3. panne moteur
def scenario_panne_moteur():
    sim = Sim2()
    sim.run_to_race()
    t = sim.t()
    sim.engine = 15                     # 1,5 % de vie moteur
    for _ in range(20):
        sim.step(0.1, 120, 50)
    after = sim.msgs_after(t)
    check("panne moteur : niveau 'probablement incapable de poursuivre'", sim.e.car_rep.get("niveau") == 4,
          sim.e.car_rep.get("niveau_txt"))
    check("panne moteur : annonce moteur hors service", any(m["kind"] == "car" and "moteur" in m["text"].lower() for m in after),
          str([m["text"] for m in after]))
    sim2 = Sim2()
    sim2.run_to_race()
    t2 = sim2.t()
    sim2.engine = 600                   # 60 % : avertissement, pas d'abandon
    for _ in range(20):
        sim2.step(0.1, 180, 50)
    ins = [i for i in sim2.e.coord.active.values() if i.cat == "engine_warning"]
    check("moteur use : consigne de menager (60 %), sans alarme d'abandon",
          ins and ins[0].kw["pct"] == 60 and sim2.e.car_rep.get("niveau") == 2, ins and ins[0].conclusion)


# ----------------------------------------------------------------------------- 4. immobilise au stand
def scenario_stand_immobile():
    sim = Sim2()
    sim.run_to_race()
    t = sim.t()
    sim.in_pit = True
    for _ in range(30):
        sim.step(0.1, 60, 50)
    sim.in_box = True
    for _ in range(600):                # 60 s a l'arret dans le box
        sim.step(0.1, 0, 50)
    after = sim.msgs_after(t)
    check("stand : immobilisation au box non prise pour un accident",
          not [m for m in after if m["kind"] in ("incident", "traffic")] and sim.e.phase == "course", sim.e.phase)
    check("stand : annonce du temps passe au stand", any(m["kind"] == "pit" and "stand" in m["text"].lower() and "seconde" in m["text"]
                                                        for m in after), str([m["text"] for m in after]))


# ----------------------------------------------------------------------------- 5. plainte sur un adversaire
def scenario_plainte():
    sim = Sim2()
    sim.run_to_race(30)
    ai = TJ.FakeAI("Je vois Engel passer de 180 à 120 km/h en une seconde, mais sans ses pédales je ne peux pas dire qu'il a pilé.")
    sim.e.ai = ai
    sim.e.answer("Il a pilé devant moi !")
    sys_txt = " ".join(m["content"] for m in ai.prompts[-1] if m["role"] == "system")
    check("plainte : l'IA recoit l'analyse des 8 dernieres secondes", "analyse_recente" in sys_txt and "moi_8s" in sys_txt)
    check("plainte : limites explicites (pas de pedales/degats/carburant adverses)", "non exposes par le jeu" in sys_txt)
    check("plainte : consigne de ne pas confirmer automatiquement", "sans valider automatiquement" in sys_txt)


# ----------------------------------------------------------------------------- 6-7. carburant
def scenario_carburant():
    f = A.FuelAgent()
    for lap, used, flags in ((1, 3.4, {"depart"}), (2, 3.0, set()), (3, 2.9, set()), (4, -18.0, {"ravitaillement", "stand"}),
                             (5, 3.7, {"incident"}), (6, 3.1, set()), (7, 3.05, set())):
        f.laps.append({"lap": lap, "used": used, "flags": flags, "ms": 130000})
    rep = f.representative()
    check("carburant : tours de depart, ravitaillement et incident exclus", [l["lap"] for l in rep] == [2, 3, 6, 7],
          str([l["lap"] for l in rep]))
    est = f.estimate(20.0, 15, 7, 0.0, None, False, False, 130000)
    check("carburant : conso mediane representative (~3,0 L/tour)", abs(est["conso_l_tour"] - 3.03) < 0.05, str(est["conso_l_tour"]))
    check("carburant : 8 tours restants -> arret necessaire avec quantite", est["reco"] == "arret necessaire"
          and est["carburant_a_ajouter_l"] >= 5, f"{est.get('reco')} {est.get('carburant_a_ajouter_l')} L")
    near = f.estimate(3.3, 15, 13, 0.8, None, False, False, 130000)   # 1,2 tour restant, deficit leger
    check("arrivee proche : economie plutot qu'un arret inutile", near["reco"] == "economiser",
          f"{near.get('reco')} (besoin {near.get('besoin_l')} L, dispo 3,3 L)")
    ok = f.estimate(30.0, 15, 10, 0.0, None, False, False, 130000)
    check("carburant suffisant : continuer, sans ravitaillement", ok["reco"] == "continuer", f"marge {ok.get('ecart_l')} L")
    timed = f.estimate(10.0, None, 5, 0.5, 300000, True, True, 130000)
    check("course au temps : estimation avec tour supplementaire et incertitude", "tour supplementaire" in timed.get("base_calcul", "")
          and "incertitude" in timed.get("base_calcul", ""), timed.get("base_calcul"))
    f2 = A.FuelAgent()
    f2.tick(5.0, False, 3)
    f2.tick(25.0, True, 3)
    check("carburant : ravitaillement detecte (pas de conso negative)", "ravitaillement" in f2.cur_flags and f2.refuels)


# ----------------------------------------------------------------------------- 8. modification d'un arret
def scenario_arret():
    sim = Sim2()
    sim.run_to_race(10)
    J.time.time = REAL_TIME
    sim.e.ai = TJ.FakeAI("ok")
    sim.e.answer("Mets 20 litres et change les pneus")
    plan = sim.e.pits.plan
    check("arret : commande vocale -> plan manuel (20 L, pneus)", plan and plan["carburant_a_ajouter_l"] == 20 and plan["pneus"]
          and plan["manuel"], str(plan))
    said = sim.v.msgs[-1]["text"]
    check("arret : Jona acquitte et dit qu'il ne peut pas regler le menu lui-meme",
          "20 litres" in said and re.search(r"(menu|ne peux pas|pas d'accès|à toi|saisis)", said.lower()), said)
    sim.e.propose_pit("degats")
    check("arret : mon plan manuel n'est pas ecrase par un recalcul", sim.e.pits.plan["carburant_a_ajouter_l"] == 20)
    pp = sim.e.pits
    pp.on_entry(5.0, [80] * 4, [10, 0, 0, 0, 0], None, 900)
    pp.entry["t"] -= 30
    res = pp.on_exit(25.0, [99] * 4, [0] * 5, None, 900)
    check("arret : verification apres coup ; ajout manuel signale sans etre une erreur", res["verdict"] == "conforme" and res["en_plus"]
          and res["carburant_ajoute_l"] == 20 and res["pneus_changes"] and res["carrosserie_reparee"], str(res))
    pp.set({"carburant_a_ajouter_l": 20, "pneus": False, "reparer_carrosserie": False, "reparer_suspension": False,
            "reparer_moteur": False, "raisons": ["test"]}, manual=True)
    pp.on_entry(5.0, [90] * 4, [0] * 5, None, 900)
    pp.entry["t"] -= 30
    res2 = pp.on_exit(20.0, [90] * 4, [0] * 5, None, 900)
    check("arret : ecart detecte quand le menu fixe un total au lieu d'ajouter", res2["verdict"] == "ecarts"
          and pp.fuel_semantics == "total", "; ".join(res2["ecarts"]))


# ----------------------------------------------------------------------------- 9. contradictions entre agents
def scenario_contradiction():
    J.time.time = REAL_TIME
    voiced = []
    co = A.Coordinator(lambda i: voiced.append(i.conclusion))
    co.submit(A.Insight("strategie", "fuel_a", "carburant", "continuer", confidence=0.5, ttl=60))
    co.submit(A.Insight("voiture", "fuel_b", "carburant", "economiser 0,2 L/tour", confidence=0.8, ttl=60))
    check("contradiction : la conclusion la plus sure remplace l'autre", "fuel_a" not in co.active and "fuel_b" in co.active)
    co.submit(A.Insight("meteo", "fuel_c", "carburant", "arret", confidence=0.3, ttl=60))
    check("contradiction : une conclusion moins sure est ecartee", "fuel_c" not in co.active and voiced[-1] != "arret")
    n = len(voiced)
    co.submit(A.Insight("voiture", "fuel_b", "carburant", "economiser 0,2 L/tour", confidence=0.8, ttl=60))
    check("doublon : une analyse repetee n'est pas reannoncee", len(voiced) == n)
    old = A.Insight("strategie", "vieux", "pneus", "pneus froids", ttl=1)
    co.submit(old)
    co.active["vieux"].created -= 5
    co.expire(REAL_TIME())
    check("analyse perimee : abandonnee", "vieux" not in co.active)
    check("journal : decisions tracees", any("contradiction" in l for _, l in co.log))


# ----------------------------------------------------------------------------- 10. projection adversaire
def scenario_projection():
    o = A.OpponentAgent()
    o.pit_losses = [24.0, 25.5]
    p = o.projection("Maro Engel", 1.2, True, 0, 1, False, 130.0, 130.3)
    check("projection sans arret obligatoire connu : simple hypothese (certitude < 0,5, non annoncee)", p["certitude"] < 0.5,
          f"{p['conclusion']} (certitude {p['certitude']})")
    p2 = o.projection("Maro Engel", 1.2, True, 0, 1, True, 130.0, 130.3)
    check("projection avec arret obligatoire : plus sure, avec reserve explicite", p2["certitude"] >= 0.5 and "hypothese" in p2["reserve"],
          f"{p2['conclusion']} ; {p2['reserve']}")
    o2 = A.OpponentAgent()
    p3 = o2.projection("Engel", 1.2, True, 0, 1, True, 130, 130)
    check("projection : refusee si la perte aux stands n'a jamais ete mesuree", "impossible" in p3["conclusion"])


# ----------------------------------------------------------------------------- 11. voix : debit, amplification, meteo
def scenario_voix():
    J.time.time = REAL_TIME
    v, eng, player, ai = TJ.make_voice("ok")
    calls = []
    orig = ai.speech_pcm

    def rec(text, voice, emotion, speed=1.2, style="consigne"):
        calls.append((text, speed, style))
        return orig(text, voice, emotion, speed, style)
    ai.speech_pcm = rec
    v.profile.set("speech_speed", 1.3)
    v.say("Attention, voiture arrêtée devant !", 0, kind="danger")
    v.say("Tour en 2 10 5, P7.", 2, kind="lap")
    TJ.wait(lambda: {"Attention", "Tour en 2"} <= {c[0][:9] for c in calls}, 8)
    sp = {c[0][:9]: (c[1], c[2]) for c in calls}
    check("debit : urgent plus rapide que la consigne courante (parametre natif speed)",
          sp.get("Attention")[0] > sp.get("Tour en 2")[0] and sp["Attention"][1] == "urgent", str(sp))
    n_before = len(calls)
    v.profile.set("amp_db", 6)
    v.audio_file("Tour en 2 10 5, P7.", "neutre", "consigne")
    check("amplification : un nouveau reglage regenere la voix (pas de vieux cache)", len(calls) == n_before + 1)
    tone = array.array("h", (int(4000 * math.sin(2 * math.pi * 800 * i / J.RATE) * (0.6 + 0.4 * math.sin(i / 900)))
                             for i in range(J.RATE * 2))).tobytes()
    lv = []
    for amp in (0, 3, 6):
        out = J.radio_fx(tone, amp)
        voiced = [x for x in out if abs(x) > 0.01]
        lv.append((amp, 20 * math.log10(math.sqrt(sum(x * x for x in voiced) / len(voiced))), max(abs(x) for x in out)))
    check("amplification : plus fort a chaque cran, jamais au-dessus de 0,97", lv[0][1] < lv[1][1] < lv[2][1] and all(x[2] <= 0.975 for x in lv),
          " ; ".join(f"{a} dB -> {r:.1f} dBFS (crete {pk:.2f})" for a, r, pk in lv))
    eng.ai = TJ.FakeAI("Pas de prévision ici.")
    eng.answer("Il va pleuvoir ?")
    sys_txt = " ".join(m["content"] for m in eng.ai.prompts[-1] if m["role"] == "system")
    check("meteo : pas de prevision inventee (consigne + donnees 'non disponibles')", "aucune prevision" in sys_txt)


def scenario_catalogue():
    total = sum(len(v) for v in PH.C.values())
    distinct = len({re.sub(r"\W+", " ", p.lstrip("~").lower()).strip() for v in PH.C.values() for p in v})
    metas = all(c in PH.META and len(PH.META[c]) == 4 for c in PH.C)
    check("catalogue : au moins 1000 formulations distinctes, organisees (evenement, intention, gravite, contexte)",
          distinct >= 1000 and metas, f"{distinct} distinctes / {total}, {len(PH.C)} situations")


def scenario_reel():
    J.time.time = REAL_TIME
    sim = Sim2()
    sim.run_to_race(30)
    J.time.time = REAL_TIME
    ai = J.OpenAI(J.load_api_key())
    sim.e.ai = ai
    said = []
    sim.e.voice = type("V", (), {"said": [], "silenced": False, "say": lambda s, t, *a, **k: said.append(t),
                                 "answer_ready": lambda s: None, "purge": lambda s, *a, **k: None,
                                 "prewarm": lambda s, *a: None})()
    for q in ("Il a pilé devant moi !", "Il m'a fermé la porte.", "Je n'ai plus de puissance.", "Il va pleuvoir ?"):
        sim.e.answer(q)
        print(f"   {q} -> {said[-1]}")
    check("IA reelle : plainte sans confirmation automatique de la faute",
          not re.search(r"\b(il a pil[ée]|c'est sa faute|il t'a ferm[ée] la porte)\b", said[0].lower()), said[0])
    check("IA reelle : pas de prevision meteo inventee", re.search(r"(pas de|aucune|ne fournit|n'ai pas)", said[3].lower()), said[3])


if __name__ == "__main__":
    for fn in (scenario_contact_minime, scenario_accident_important, scenario_panne_moteur, scenario_stand_immobile, scenario_plainte,
               scenario_carburant, scenario_arret, scenario_contradiction, scenario_projection, scenario_voix, scenario_catalogue):
        try:
            fn()
        except Exception as ex:
            import traceback
            check(f"{fn.__name__} : exception", False, traceback.format_exc()[-400:])
        J.time.time = REAL_TIME
    if "--reel" in sys.argv:
        scenario_reel()
    J.time.time = REAL_TIME
    ok = sum(1 for _, c, _ in results if c)
    print(f"\n{ok}/{len(results)} verifications reussies")


