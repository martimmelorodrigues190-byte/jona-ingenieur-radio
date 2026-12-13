# -*- coding: utf-8 -*-
"""
Agents d'analyse internes : ils ne parlent jamais au pilote. Ils transmettent des conclusions
(Insight) au coordinateur, qui supprime les doublons, resout les contradictions, oublie les
analyses perimees et choisit ce que Jona transmet.

Les seuils de gravite des degats sont des ESTIMATIONS : AC ne documente pas l'echelle de ses
valeurs de degats. Toute conclusion porte un niveau de certitude.
"""
import collections, math, statistics, time

WHEELS = ["avant gauche", "avant droite", "arriere gauche", "arriere droite"]
WHEELS_FR = ["avant gauche", "avant droite", "arrière gauche", "arrière droite"]
ZONES = ["avant", "arrière", "gauche", "droite", "centre"]  # ordre de carDamage dans AC


def fr(x, d=1):
    return (f"{x:.{d}f}").replace(".", ",")


# ============================================================================ coordination
class Insight:
    def __init__(self, source, key, topic, conclusion, priority=2, confidence=0.6, ttl=60.0, cat=None, kw=None,
                 voice=True, signal=False, detail=None):
        self.source, self.key, self.topic, self.conclusion = source, key, topic, conclusion
        self.priority, self.confidence, self.ttl = priority, confidence, ttl
        self.cat, self.kw, self.voice, self.signal, self.detail = cat, kw or {}, voice, signal, detail
        self.created = time.time()

    def as_dict(self, now):
        return {"source": self.source, "sujet": self.topic, "conclusion": self.conclusion, "certitude": round(self.confidence, 2),
                "age_s": int(now - self.created), "detail": self.detail}


class Coordinator:
    def __init__(self, sink=None):
        self.sink, self.active, self.log = sink, {}, collections.deque(maxlen=80)

    def expire(self, now):
        for k in [k for k, i in self.active.items() if now - i.created > i.ttl]:
            self.log.append((now, f"analyse perimee abandonnee : {self.active[k].source}/{k}"))
            del self.active[k]

    def submit(self, ins):
        now = time.time()
        ins.created = now
        self.expire(now)
        old = self.active.get(ins.key)
        if old and old.conclusion == ins.conclusion:
            old.created, old.confidence = now, max(old.confidence, ins.confidence)
            return False  # doublon : actualise, pas de nouvelle annonce
        for k, o in list(self.active.items()):
            if k != ins.key and o.topic == ins.topic and o.conclusion != ins.conclusion:
                if (o.confidence, o.created) > (ins.confidence, ins.created - 0.001):
                    self.log.append((now, f"contradiction : '{ins.conclusion}' ({ins.source}, {ins.confidence:.2f}) ecartee "
                                          f"au profit de '{o.conclusion}' ({o.source}, {o.confidence:.2f})"))
                    return False
                self.log.append((now, f"contradiction : '{o.conclusion}' ({o.source}) remplacee par '{ins.conclusion}' "
                                      f"({ins.source}, plus recente ou plus sure)"))
                del self.active[k]
        self.active[ins.key] = ins
        self.log.append((now, f"retenu : {ins.source}/{ins.key} -> {ins.conclusion}"))
        if ins.voice and self.sink:
            self.sink(ins)
        return True

    def summary(self, now):
        self.expire(now)
        return [i.as_dict(now) for i in sorted(self.active.values(), key=lambda i: i.priority)]


# ============================================================================ voiture
class CarAgent:
    """Etat de la voiture : degats par zone et par roue, moteur, gonflage, freins, pneus, comportement."""

    def __init__(self):
        self.power_base = {}      # bande de vitesse -> acceleration longitudinale a fond (avant incident)
        self.turn_base = {}       # cote -> reponse en lacet par unite de braquage et de vitesse
        self.frozen = False       # bases figees apres un degat
        self.last_level = 0

    # -------------------------------------------------- apprentissage du comportement normal
    def learn(self, s):
        if self.frozen or s.in_pit:
            return
        if s.gas > 0.95 and s.brake < 0.05 and s.gear >= 2 and 60 < s.speed < 240:
            band = int(s.speed // 20)
            b = self.power_base.get(band)
            self.power_base[band] = s.az if b is None else b * 0.97 + s.az * 0.03
        if abs(s.steer) > 0.08 and s.speed > 60 and abs(s.ax) < 2.5:
            side = "gauche" if s.steer < 0 else "droite"
            r = abs(s.yaw) / (abs(s.steer) * s.speed / 3.6)
            b = self.turn_base.get(side)
            self.turn_base[side] = r if b is None else b * 0.97 + r * 0.03

    def behaviour(self, hist, now):
        """Compare le comportement recent (15 s) a la reference : estimations, jamais des certitudes."""
        out = {"puissance_relative_pct": "non mesuree (pas assez de donnees a pleine charge)",
               "reponse_direction_gauche_pct": "non mesuree", "reponse_direction_droite_pct": "non mesuree"}
        rec = hist.window(now, 15)
        pw = [(s.az, self.power_base.get(int(s.speed // 20))) for s in rec
              if s.gas > 0.95 and s.brake < 0.05 and s.gear >= 2 and 60 < s.speed < 240]
        pw = [(a, b) for a, b in pw if b and b > 0.05]
        if len(pw) >= 15:
            ratio = statistics.median(a / b for a, b in pw)
            out["puissance_relative_pct"] = round(ratio * 100)
        for side in ("gauche", "droite"):
            tr = [abs(s.yaw) / (abs(s.steer) * s.speed / 3.6) for s in rec
                  if abs(s.steer) > 0.08 and s.speed > 60 and (s.steer < 0) == (side == "gauche")]
            b = self.turn_base.get(side)
            if len(tr) >= 15 and b:
                out[f"reponse_direction_{side}_pct"] = round(statistics.median(tr) / b * 100)
        return out

    # -------------------------------------------------- evaluation des degats
    def assess(self, p, base, susp, engine, infl, mech_damage_rate, hist=None, now=None):
        rep = {"elements": [], "consequences": [], "certitude": "mesure"}
        body0 = base.get("dmg") or [0] * 5
        body = [max(0.0, p.carDamage[i] - body0[i]) for i in range(5)]
        rep["carrosserie"] = {ZONES[i]: round(body[i], 1) for i in range(5) if body[i] > 0.2}
        level = 0
        worst = max(body) if body else 0
        if worst > 0.2:
            level = 1
            zones = [ZONES[i] for i in range(5) if body[i] > 2]
            if zones:
                rep["elements"].append("carrosserie " + ", ".join(zones))
        if body[0] > 15:
            level = max(level, 2)
            rep["consequences"].append("appui avant probablement reduit : sous-virage possible en courbe rapide")
        if body[1] > 15:
            level = max(level, 2)
            rep["consequences"].append("appui arriere probablement reduit : arriere plus nerveux en courbe rapide")
        if body[0] > 60 or body[1] > 60:
            level = max(level, 3)
        # suspensions (source : app interne ou extension v1.7)
        if susp is not None:
            s0 = base.get("susp") or [0] * 4
            ds = [max(0.0, susp[i] - s0[i]) for i in range(4)]
            rep["suspensions"] = {WHEELS[i]: round(ds[i], 3) for i in range(4) if ds[i] > 0.005}
            bad = [i for i in range(4) if ds[i] > 0.02]
            if bad:
                level = max(level, 2)
                rep["elements"] += [f"suspension {WHEELS[i]}" for i in bad]
                rep["consequences"].append("geometrie faussee : la voiture peut tirer d'un cote, tourner moins bien et user le pneu")
            if any(ds[i] > 0.1 for i in range(4)):
                level = max(level, 3)
            if sum(1 for d in ds if d > 0.4) >= 2:
                level = 4
        else:
            rep["suspensions"] = "indisponible"
        # moteur
        if engine is not None and base.get("engine"):
            pct = max(0.0, engine / base["engine"] * 100)
            rep["moteur_pct"] = round(pct)
            if pct < 70:
                level = max(level, 2)
                rep["elements"].append("moteur")
                rep["consequences"].append("moteur use : evite le surregime")
            if pct < 35:
                level = max(level, 3)
            if pct < 3:
                level = 4
                rep["consequences"].append("moteur hors d'usage")
        else:
            rep["moteur_pct"] = "indisponible"
        # gonflage
        if infl is not None and base.get("infl"):
            i0 = base["infl"]
            ratios = [infl[i] / i0[i] if i0[i] > 0.01 else 1.0 for i in range(4)]
            rep["gonflage_pct"] = {WHEELS[i]: round(ratios[i] * 100) for i in range(4)}
            flat = [i for i in range(4) if ratios[i] < 0.5]
            slow = [i for i in range(4) if 0.5 <= ratios[i] < 0.85]
            if slow:
                level = max(level, 3)
                rep["elements"] += [f"pneu {WHEELS[i]} qui se degonfle" for i in slow]
            if flat:
                level = max(level, 3)
                rep["elements"] += [f"crevaison {WHEELS[i]}" for i in flat]
                rep["consequences"].append("perte d'adherence importante : rentrer au stand au plus vite")
            if len(flat) >= 2:
                level = 4
        else:
            rep["gonflage_pct"] = "indisponible"
        if mech_damage_rate is not None and mech_damage_rate <= 0.0:
            rep["note"] = "degats mecaniques desactives dans cette session"
        if hist is not None and now is not None:
            rep["comportement_estime"] = self.behaviour(hist, now)
            pr = rep["comportement_estime"].get("puissance_relative_pct")
            if isinstance(pr, (int, float)) and pr < 85:
                level = max(level, 2)
                rep["consequences"].append(f"puissance estimee a {pr} % de la normale")
        rep["niveau"] = level
        rep["niveau_txt"] = ["rien de mesure", "contact leger sans consequence detectable",
                             "degats : on peut continuer avec une perte de performance",
                             "retour aux stands conseille", "voiture probablement incapable de poursuivre"][level]
        return rep


# ============================================================================ carburant
class FuelAgent:
    def __init__(self):
        self.laps = []                 # {"lap", "used", "flags", "ms"}
        self.start_fuel = None
        self.cur_flags = set()
        self.last_fuel = None
        self.refuels = []

    def flag(self, f):
        self.cur_flags.add(f)

    def tick(self, fuel, in_pit, lap):
        if self.last_fuel is not None and fuel > self.last_fuel + 0.3:
            self.refuels.append((time.time(), lap, fuel - self.last_fuel))
            self.cur_flags.add("ravitaillement")
        if in_pit:
            self.cur_flags.add("stand")
        if self.start_fuel is None:
            self.start_fuel = fuel
        self.last_fuel = fuel

    def lap_done(self, lap, fuel_now, lap_ms, first_race_lap):
        if self.start_fuel is not None:
            used = self.start_fuel - fuel_now
            flags = set(self.cur_flags)
            if first_race_lap:
                flags.add("depart")
            if used < 0:
                flags.add("ravitaillement")
            self.laps.append({"lap": lap, "used": used, "flags": flags, "ms": lap_ms})
        self.start_fuel, self.cur_flags = fuel_now, set()

    def representative(self):
        return [l for l in self.laps if not l["flags"] and 0.05 < l["used"] < 40][-5:]

    def estimate(self, fuel, laps_total, completed, spl, time_left_ms, timed, extra_lap, median_lap_ms, tank=None, prior=None):
        """prior : conso et tour median mesures a une session precedente sur le meme circuit avec la meme voiture
        (essais, qualif) ; sert seulement tant qu'aucun tour representatif n'est mesure ici."""
        rep = self.representative()
        out = {"carburant_l": round(fuel, 1), "tours_representatifs": len(rep),
               "tours_ecartes": [{"tour": l["lap"], "raison": ", ".join(sorted(l["flags"]))} for l in self.laps if l["flags"]][-5:]}
        vals = [l["used"] for l in self.laps if 0.05 < l["used"] < 40]
        if rep:
            cons = statistics.median(l["used"] for l in rep)
            spread = statistics.pstdev([l["used"] for l in rep]) if len(rep) > 1 else cons * 0.08
            out["conso_l_tour"] = round(cons, 2)
            out["conso_statut"] = "mesure" if len(rep) >= 2 else "estime (un seul tour representatif)"
        elif prior and prior.get("conso"):
            cons, spread = prior["conso"], prior["conso"] * 0.08
            out["conso_l_tour"] = round(cons, 2)
            out["conso_statut"] = f"estime d'apres {prior.get('source', 'une session precedente')}"
            out["source_prior"] = True
            median_lap_ms = median_lap_ms or prior.get("tour_ms")
        elif vals:
            cons, spread = statistics.mean(vals), max(vals) * 0.15
            out["conso_l_tour"] = round(cons, 2)
            out["conso_statut"] = "estime (tours non representatifs)"
        else:
            out["conso_statut"] = "indisponible" if self.laps else "indisponible (aucun tour complet)"
            return out
        # distance restante
        if laps_total:
            remaining = max(0.0, laps_total - completed - spl)
            out["distance_restante_tours"] = round(remaining, 2)
            out["base_calcul"] = "tours restants"
            unc = 0.0
        elif timed and time_left_ms is not None and median_lap_ms:
            laps_by_time = time_left_ms / median_lap_ms
            remaining = math.ceil(spl + laps_by_time) - spl + (1 if extra_lap else 0)
            out["distance_restante_tours"] = round(remaining, 2)
            out["base_calcul"] = "temps restant / tour median" + (" + tour supplementaire" if extra_lap else "") + \
                                 " (incertitude +-1 tour selon le passage du leader)"
            unc = 0.5
        else:
            out["base_calcul"] = "inconnue"
            return out
        need = remaining * cons
        margin = max(0.3, 0.2 * cons, 1.5 * spread) + unc * cons
        out.update({"besoin_l": round(need, 1), "marge_l": round(margin, 1), "ecart_l": round(fuel - need, 1)})
        if fuel - need >= margin:
            out["statut"], out["reco"] = "ok", "continuer"
        elif fuel >= need:
            out["statut"] = "juste"
            target = fuel / remaining if remaining > 0 else cons
            out["objectif_l_tour"] = round(min(target, cons), 2)
            out["economie_l_tour"] = round(max(0.0, cons - (fuel - margin) / remaining), 2) if remaining > 0 else 0
            out["reco"] = "economiser legerement" if out["economie_l_tour"] > 0.01 else "continuer en surveillant"
        else:
            deficit = need - fuel
            per_lap = deficit / remaining if remaining > 0 else deficit
            out["statut"] = "insuffisant"
            out["deficit_l"] = round(deficit, 1)
            if per_lap <= 0.08 * cons or (remaining <= 1.2 and deficit < 0.6 * cons):
                out["reco"] = "economiser"
                out["economie_l_tour"] = round(per_lap + margin / max(remaining, 1), 2)
                out["objectif_l_tour"] = round(cons - out["economie_l_tour"], 2)
            else:
                out["reco"] = "arret necessaire"
                out["carburant_a_ajouter_l"] = math.ceil(deficit + margin)
        if tank and tank > 1 and cons > 0.05:
            self._stints(out, fuel, cons, spread, need, margin, completed, spl, tank)
        return out

    @staticmethod
    def _stints(out, fuel, cons, spread, need, margin, completed, spl, tank):
        """Course longue : nombre d'arrets carburant, dernier tour pour rentrer, quantite a ajouter au prochain arret
        (jamais plus que la place dans le reservoir)."""
        reserve = max(1.0, 0.4 * cons, 2 * spread)          # ce qu'il doit rester en entrant au stand
        after_cur = fuel - (1 - spl) * cons - reserve
        box_in = (1 + max(0, math.floor(after_cur / cons))) if after_cur >= 0 else 0   # 1 = rentrer a la fin de ce tour
        out.update({"capacite_reservoir_l": round(tank, 1), "tours_par_plein": round((tank - reserve) / cons, 1),
                    "autonomie_tours": round(fuel / cons, 1)})
        if out.get("reco") != "arret necessaire":
            out["arrets_carburant"] = 0
            return
        missing = need + margin - fuel
        k = max(1, math.ceil(missing / max(1.0, tank - reserve)))
        fuel_at_stop = max(0.0, fuel - (box_in - spl) * cons) if box_in else 0.0
        room = max(0.0, tank - fuel_at_stop)
        out.update({"arrets_carburant": k, "tours_avant_arret": box_in,
                    "dernier_tour_pour_rentrer": completed + max(1, box_in),
                    "explication_tours_avant_arret": "1 = rentrer a la fin du tour en cours ; 0 = pas assez pour finir ce tour"})
        if k == 1:
            out["type_arret"] = "complement pour finir"
            out["carburant_a_ajouter_l"] = max(1, math.ceil(min(room, missing)))
        else:
            out["type_arret"] = f"plein ({k} arrets restants)"
            out["carburant_a_ajouter_l"] = max(1, math.floor(room))


# ============================================================================ stands
class PitPlanner:
    def __init__(self):
        self.plan, self.entry, self.results = None, None, []
        self.fuel_semantics = None      # "ajout" ou "total", appris apres un arret

    def propose(self, fuel_est, car_rep, tyre_wear_pct, reasons_extra=(), tyre_advice=None):
        reasons, plan = [], {"carburant_a_ajouter_l": 0, "pneus": False, "reparer_carrosserie": False,
                             "reparer_suspension": False, "reparer_moteur": False}
        if fuel_est.get("reco") == "arret necessaire":
            plan["carburant_a_ajouter_l"] = fuel_est["carburant_a_ajouter_l"]
            if (fuel_est.get("arrets_carburant") or 0) > 1:
                plan["plein"] = True
                reasons.append(f"plein : encore {fuel_est['arrets_carburant']} arrets carburant d'ici l'arrivee")
            else:
                reasons.append(f"il manque {fr(fuel_est['deficit_l'])} L pour finir")
        if tyre_advice and tyre_advice.get("conseil_pneus") == "changer":
            plan["pneus"] = True
            reasons += tyre_advice.get("raisons") or ["pneus en fin de vie"]
        if car_rep:
            if car_rep.get("gonflage_pct") not in (None, "indisponible") and any(v < 85 for v in car_rep["gonflage_pct"].values()):
                plan["pneus"] = True
                reasons.append("pneu qui se degonfle")
            if isinstance(car_rep.get("suspensions"), dict) and any(v > 0.02 for v in car_rep["suspensions"].values()):
                plan["reparer_suspension"] = True
                reasons.append("suspension touchee")
            if any(v > 15 for v in (car_rep.get("carrosserie") or {}).values()):
                plan["reparer_carrosserie"] = True
                reasons.append("carrosserie abimee (aero)")
            if isinstance(car_rep.get("moteur_pct"), (int, float)) and car_rep["moteur_pct"] < 50:
                plan["reparer_moteur"] = True
                reasons.append(f"moteur a {car_rep['moteur_pct']} %")
        if tyre_wear_pct is not None and tyre_wear_pct < 90:
            plan["pneus"] = True
            reasons.append(f"pneus uses ({tyre_wear_pct} %)")
        reasons += list(reasons_extra)
        if not reasons:
            return None
        plan["raisons"] = reasons
        return plan

    def set(self, plan, manual):
        plan = dict(plan)
        plan["manuel"] = manual
        plan["cree"] = time.time()

        def core(p):
            return {k: v for k, v in p.items() if k not in ("cree", "manuel", "raisons", "carburant_a_ajouter_l")}
        # quelques litres de difference d'un tour a l'autre ne font pas un nouveau plan (pas de nouvelle annonce)
        changed = self.plan is None or core(plan) != core(self.plan) or \
            abs(plan.get("carburant_a_ajouter_l", 0) - self.plan.get("carburant_a_ajouter_l", 0)) > 2
        self.plan = plan
        return changed

    def on_entry(self, fuel, wear, dmg, susp, engine):
        # le plan est fige a l'entree des stands : c'est ce que le pilote a saisi dans le menu avant de rentrer
        self.entry = {"t": time.time(), "fuel": fuel, "wear": list(wear), "dmg": list(dmg),
                      "susp": list(susp) if susp else None, "engine": engine, "plan": dict(self.plan) if self.plan else None}

    def on_exit(self, fuel, wear, dmg, susp, engine):
        e, self.entry = self.entry, None
        if not e:
            return None
        res = {"duree_s": round(time.time() - e["t"], 1), "carburant_ajoute_l": round(fuel - e["fuel"], 1),
               "pneus_changes": sum(wear) > sum(e["wear"]) + 1.0,
               "carrosserie_reparee": sum(dmg) < sum(e["dmg"]) - 0.5,
               "suspension_reparee": bool(susp and e["susp"] and sum(susp) < sum(e["susp"]) - 0.005),
               "moteur_repare": bool(engine is not None and e["engine"] is not None and engine > e["engine"] + 1)}
        if res["duree_s"] < 3:
            return None
        verdict, ecarts, en_plus = "conforme", [], []
        p = e.get("plan") or self.plan
        if p:
            want = p.get("carburant_a_ajouter_l", 0)
            got = res["carburant_ajoute_l"]
            rng = p.get("carburant_plage")
            if rng and rng[0] - 1.5 <= got <= rng[1] + 1.5:
                self.fuel_semantics = self.fuel_semantics or "ajout"
            elif rng and rng[0] - 1.5 <= fuel <= rng[1] + 1.5 and got < rng[0] - 1.5:
                self.fuel_semantics = "total"
                ecarts.append(f"le menu a fixe le TOTAL a {fr(fuel)} L au lieu d'ajouter {rng[0]} a {rng[1]} L")
            elif rng:
                ecarts.append(f"carburant : +{fr(got)} L au lieu de +{rng[0]} a {rng[1]} L prevus")
            elif want > 0:
                if abs(got - want) <= max(1.0, 0.1 * want):
                    self.fuel_semantics = "ajout"
                elif abs(fuel - want) <= max(1.0, 0.1 * want):
                    self.fuel_semantics = "total"
                    ecarts.append(f"le menu a fixe le TOTAL a {fr(fuel)} L au lieu d'ajouter {want} L")
                else:
                    ecarts.append(f"carburant : +{fr(got)} L au lieu de +{want} L prevus")
            for k, lab in (("pneus", "pneus"), ("reparer_carrosserie", "carrosserie"), ("reparer_suspension", "suspension"),
                           ("reparer_moteur", "moteur")):
                done = res["pneus_changes" if k == "pneus" else {"reparer_carrosserie": "carrosserie_reparee",
                                                                  "reparer_suspension": "suspension_reparee",
                                                                  "reparer_moteur": "moteur_repare"}.get(k)]
                if p.get(k) and not done:
                    ecarts.append(f"{lab} prevu mais non constate")
                if done and not p.get(k):
                    en_plus.append(f"{lab} en plus du plan (modification manuelle)")
            verdict = "conforme" if not ecarts else "ecarts"
            self.plan = None
        res["verdict"], res["ecarts"], res["en_plus"] = verdict, ecarts, en_plus
        self.results.append(res)
        return res


# ============================================================================ pneus : relais
class TyreAgent:
    """Relais pneus : usure mesuree par tour (valeur brute du jeu, la plus basse des quatre) et perte de chrono depuis
    le debut du relais. Sert a decider, a chaque arret d'une course longue, s'il faut changer les pneus."""

    def __init__(self):
        self.stint, self.start_wear, self.laps = 0, None, []

    @staticmethod
    def _wear(wear):
        w = [v for v in (wear or []) if v and v > 1]
        return min(w) if len(w) == 4 else None

    def new_stint(self, wear=None):
        self.stint += 1
        self.start_wear, self.laps = self._wear(wear), []

    def lap_done(self, lap, wear, lap_ms, clean):
        w = self._wear(wear)
        if self.start_wear is None:
            self.start_wear = w
        self.laps.append({"lap": lap, "wear": w, "ms": lap_ms, "clean": bool(clean and lap_ms and lap_ms > 0)})
        del self.laps[:-200]

    def report(self, next_laps=None, min_wear=94.0):
        out = {"relais_pneus": self.stint, "tours_sur_ces_pneus": len(self.laps)}
        ws = [l["wear"] for l in self.laps if l["wear"] is not None]
        rate = None
        if ws:
            out["usure_actuelle_pct"] = round(ws[-1], 1)
            if self.start_wear is not None and len(ws) >= 3:
                rate = max(0.0, (self.start_wear - ws[-1]) / len(ws))
        clean = [l["ms"] for l in self.laps if l["clean"]]
        deg = None
        if len(clean) >= 6:
            first = sorted(clean[:max(3, len(clean) // 2)])[:3]
            deg = (statistics.median(clean[-3:]) - statistics.median(first)) / 1000.0
        why = []
        if rate is not None and next_laps:
            proj = ws[-1] - rate * next_laps
            out["usure_projetee_fin_relais_suivant_pct"] = round(proj, 1)
            if proj < min_wear:
                why.append(f"usure projetee a {fr(proj)} % a la fin du prochain relais (seuil {fr(min_wear)} %)")
        if ws and ws[-1] < 90:
            why.append(f"pneus uses ({fr(ws[-1])} %)")
        if deg is not None and deg >= 0.8:
            why.append(f"chrono en baisse de {fr(deg)} s depuis le debut du relais")
        advice = "changer" if why else ("garder" if rate is not None and (deg is not None or len(ws) >= 5) else "inconnu")
        out.update({"usure_par_tour_pts": round(rate, 3) if rate is not None else "pas encore mesuree",
                    "perte_chrono_relais_s": round(deg, 2) if deg is not None else "pas encore mesuree",
                    "conseil_pneus": advice, "raisons": why,
                    "note": "usure = valeur brute du jeu (100 = neuf) ; perte de chrono non corrigee du carburant"})
        return out


# ============================================================================ adversaires
class OpponentAgent:
    def __init__(self):
        self.lap_ms = collections.defaultdict(list)
        self.last_lap = {}
        self.pit_losses = []

    def tick(self, idx, v, median_lap_ms_cb):
        if self.last_lap.get(idx) is not None and v.lapCount != self.last_lap[idx] and 0 < v.lastLapTimeMS < 3600000:
            self.lap_ms[idx].append(v.lastLapTimeMS)
        self.last_lap[idx] = v.lapCount

    def record_pit_loss(self, duration_s, spl_in, spl_out, median_lap_ms):
        if not median_lap_ms:
            return
        frac = (spl_out - spl_in) % 1.0
        loss = duration_s - frac * median_lap_ms / 1000.0
        if 5 < loss < 120:
            self.pit_losses.append(loss)

    def pit_loss(self):
        if not self.pit_losses:
            return None, "inconnue (aucun arret observe)"
        return statistics.median(self.pit_losses), f"mesuree sur {len(self.pit_losses)} arret(s)"

    def pace(self, idx, n=3):
        laps = [l for l in self.lap_ms.get(idx, []) if l > 0][-n:]
        return statistics.median(laps) / 1000 if laps else None

    def projection(self, name, gap_s, ahead, his_stops, my_stops, mandatory, my_pace, his_pace):
        """Ou serait-on apres SON arret ? Hypothese argumentee, jamais une garantie."""
        loss, src = self.pit_loss()
        if his_stops >= my_stops or gap_s is None:
            return None
        if loss is None:
            return {"pilote": name, "conclusion": "projection impossible : perte de temps aux stands inconnue", "certitude": 0.2}
        after = (gap_s - loss) if ahead else (gap_s + loss)
        pace_note = None
        if my_pace and his_pace:
            pace_note = round(his_pace - my_pace, 2)
        conf = 0.75 if mandatory else 0.45
        if len(self.pit_losses) < 2:
            conf -= 0.15
        if ahead:
            concl = (f"apres son arret tu serais devant d'environ {fr(-after)} s" if after < 0
                     else f"apres son arret il resterait devant d'environ {fr(after)} s")
        else:
            concl = (f"apres son arret il serait derriere a environ {fr(after)} s")
        return {"pilote": name, "ecart_actuel_s": round(gap_s, 1), "perte_stand_s": round(loss, 1), "source_perte": src,
                "ecart_projete_s": round(after, 1), "arret_obligatoire_connu": bool(mandatory),
                "difference_rythme_s_tour": pace_note, "conclusion": concl, "certitude": round(conf, 2),
                "reserve": "hypothese : depend du moment de son arret et des rythmes ; rien n'est garanti"}


# ============================================================================ meteo
class WeatherAgent:
    def __init__(self):
        self.road = collections.deque(maxlen=1200)

    def tick(self, now, road, air):
        if road and (not self.road or now - self.road[-1][0] > 1):
            self.road.append((now, road, air))

    def state(self, now):
        out = {"previsions": "non disponibles : Assetto Corsa sans mod meteo ne fournit ni pluie ni prevision",
               "pluie": "non simulee dans cette installation"}
        if self.road:
            out["temperature_piste_c"] = round(self.road[-1][1])
            out["temperature_air_c"] = round(self.road[-1][2])
            old = [r for (t, r, a) in self.road if 500 <= now - t <= 700]
            if old:
                out["evolution_piste_10min_c"] = round(self.road[-1][1] - old[0], 1)
        return out


# ============================================================================ analyse d'une remarque
def analyse_recente(now, hist, opp_hist, rows, my_spl, track_len, car_report, unavailable):
    """Faits mesures et estimations des 8 dernieres secondes, pour repondre a une remarque du pilote."""
    out = {"limites": ["pedales, degats et carburant des adversaires non exposes par le jeu"] + unavailable}
    w = hist.window(now, 8)
    if w:
        out["moi_8s"] = {"vitesse_debut_kmh": round(w[0].speed), "vitesse_fin_kmh": round(w[-1].speed),
                         "vitesse_min_kmh": round(min(s.speed for s in w)), "frein_max_pct": round(max(s.brake for s in w) * 100),
                         "accelerateur_moyen_pct": round(statistics.mean(s.gas for s in w) * 100),
                         "decel_max_g": round(min(s.az for s in w), 2), "lacet_max_rad_s": round(max(abs(s.yaw) for s in w), 2),
                         "roues_hors_piste_max": max(s.tyres_out for s in w),
                         "variation_carrosserie": round(sum(w[-1].dmg) - sum(w[0].dmg), 1)}
        hard = [s for s in w if s.brake > 0.5]
        if hard:
            out["moi_8s"]["mon_freinage_fort_il_y_a_s"] = round(now - hard[0].t, 1)
    near = []
    for r in rows:
        idx = r.get("_idx")
        if idx is None:
            continue
        ow = opp_hist.window(idx, now, 6)
        if len(ow) < 3:
            continue
        d_long = ((ow[-1][2] - my_spl + 0.5) % 1.0 - 0.5) * track_len
        if abs(d_long) > 150:
            continue
        decel = 0.0
        for a, b in zip(ow, ow[1:]):
            dt = b[0] - a[0]
            if dt > 0:
                decel = min(decel, (b[1] - a[1]) / 3.6 / dt / 9.81)
        info = {"nom": r.get("nom"), "position": r.get("P"), "distance_longitudinale_m": round(d_long),
                "vitesse_kmh": round(ow[-1][1]), "decel_max_6s_g": round(decel, 2)}
        ref = opp_hist.ref_speed(idx, ow[-1][2])
        if ref:
            info["vitesse_habituelle_ici_kmh"] = round(ref)
            info["ecart_vs_habitude_kmh"] = round(ow[-1][1] - ref)
        if w and len(w) > 2:
            def lateral(sample, o):
                dx, dz = o[3] - sample.x, o[4] - sample.z
                dist = math.hypot(dx, dz)
                lon = ((o[2] - sample.spl + 0.5) % 1.0 - 0.5) * track_len
                return math.sqrt(max(0.0, dist * dist - lon * lon))
            first = min(ow, key=lambda o: abs(o[0] - (now - 3)))
            last = ow[-1]
            sf = min(w, key=lambda s: abs(s.t - first[0]))
            sl = w[-1]
            info["ecart_lateral_m_il_y_a_3s"] = round(lateral(sf, first), 1)
            info["ecart_lateral_m_maintenant"] = round(lateral(sl, last), 1)
            info["note_lateral"] = "estime a partir des coordonnees ; precision de l'ordre du metre"
        near.append(info)
    out["voitures_proches"] = near or "aucune voiture a moins de 150 m"
    if car_report:
        out["etat_voiture"] = {k: car_report.get(k) for k in ("niveau_txt", "elements", "consequences", "comportement_estime",
                                                              "carrosserie", "suspensions", "moteur_pct", "gonflage_pct")}
    return out
