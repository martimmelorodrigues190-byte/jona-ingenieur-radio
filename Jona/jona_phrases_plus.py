# -*- coding: utf-8 -*-
"""
Deuxieme partie du catalogue : etat de la voiture, pannes, carburant, stands, strategie,
transitions d'agents, conversation et debriefs. Organisation : META[cat] = (evenement, intention, gravite, contexte).
Variables : {elements} {coin} {pct} {raison} {s} {t} {psi} {eco} {marge} {f} {plan} {res} {l} {n} {q} {concl}
{info} {sujet} {cote}. Les valeurs viennent toujours de la telemetrie ou des calculs ; jamais inventees.
"""

META = {}
EMOTION = {}
C = {}


def add(cat, emotion, meta, phrases):
    C[cat], EMOTION[cat], META[cat] = phrases, emotion, meta


# ------------------------------------------------------------------ voiture : contacts et degats
add("contact_light", "neutre", ("contact", "informer", "faible", "course"), [
    "Petit contact, rien de mesuré sur la voiture.", "Léger frottement, aucune conséquence détectée.",
    "Touchette, la voiture est intacte d'après les données.", "Contact léger, on continue normalement.",
    "Un petit baiser de carrosserie, rien de grave.", "Frottement enregistré, pas de dégât notable.",
    "Ça s'est touché, mais la voiture n'a rien de mesurable.", "Petit choc sans conséquence, reste concentré.",
    "Contact mineur. Rien à signaler côté voiture.", "Léger accrochage, les capteurs ne voient rien de cassé.",
    "Ça a frotté, pas d'impact sur la voiture.", "Petite touche, tu peux oublier.",
])
add("damage_continue", "calme", ("degats", "informer", "moyenne", "course"), [
    "Dégâts sur {elements}, on peut continuer.", "Touché au niveau {elements}. La voiture reste pilotable.",
    "J'ai des dégâts {elements}. Tu perds un peu, mais on continue.", "{elements} abîmé. Adapte ton pilotage, on reste en piste.",
    "Dommages mesurés : {elements}. Pas besoin de rentrer pour l'instant.", "La voiture a pris sur {elements}. On garde le rythme possible.",
    "Je vois des dégâts {elements}. Rien qui t'oblige à t'arrêter.", "{elements} touché. On surveille, tu peux continuer.",
    "Petit coût en performance avec {elements}, mais ça tient.", "Dégâts {elements} enregistrés. On continue prudemment.",
    "Ça a laissé des traces sur {elements}. On reste dehors.", "Atteinte sur {elements}. Je te dis si ça empire.",
])
add("damage_aero_front", "neutre", ("degats", "expliquer", "moyenne", "course"), [
    "L'avant a pris, attends-toi à un peu de sous-virage en courbe rapide.",
    "Moins d'appui à l'avant probablement, freine un poil plus tôt en entrée.",
    "Avant endommagé : la voiture risque d'élargir dans les courbes rapides.",
    "Appui avant réduit, c'est probable. Sois doux en entrée de virage.",
    "Le nez est touché, la direction peut sembler plus floue à haute vitesse.",
    "Avec l'avant abîmé, privilégie des entrées plus calmes.",
    "Dégâts avant : moins de mordant en entrée, c'est normal.",
    "L'aéro avant a souffert, compense par un freinage plus progressif.",
])
add("damage_aero_rear", "neutre", ("degats", "expliquer", "moyenne", "course"), [
    "L'arrière a pris, la voiture peut être plus nerveuse en courbe rapide.",
    "Moins d'appui arrière probablement, dose l'accélérateur en sortie.",
    "Arrière touché : attention au survirage dans les grandes courbes.",
    "Dégâts arrière, sois progressif à la remise des gaz.",
    "L'aileron ou l'arrière est abîmé, ça peut décrocher plus vite.",
    "Appui arrière réduit, c'est probable. Pas de coups de gaz brusques.",
    "Arrière endommagé : stabilité moindre au freinage, anticipe.",
    "L'arrière souffre, garde de la marge en courbe rapide.",
])
add("damage_pit", "ferme", ("degats", "consigne", "haute", "course"), [
    "Je te conseille de rentrer au stand : {raison}.", "Il faut passer au stand, {raison}.",
    "Box ce tour si possible, {raison}.", "{raison} : rentre au stand dès que c'est sûr.",
    "Je recommande un arrêt, {raison}.", "On rentre, {raison}. Pas de risque inutile.",
    "Arrêt conseillé : {raison}.", "{raison}. Continuer comme ça te coûterait plus cher.",
    "Rentre au prochain passage, {raison}.", "Prépare-toi à rentrer, {raison}.",
    "{raison}, le stand est la meilleure option.", "Stand ce tour, {raison}. Je prépare le plan.",
])
add("damage_terminal", "calme", ("degats", "informer", "critique", "course"), [
    "Je crois que c'est fini, la voiture ne pourra probablement pas continuer.",
    "Les dégâts sont trop lourds, on va devoir s'arrêter.",
    "Ça ressemble à la fin de notre course, malheureusement.",
    "La voiture est très atteinte. Range-toi en sécurité.",
    "Je ne pense pas qu'on puisse repartir. Mets-toi à l'abri.",
    "Trop de casse d'après les données. Sécurité d'abord.",
    "On s'arrête là, je pense. Gare-toi hors trajectoire.",
    "La voiture est probablement hors course. Désolé.",
    "C'est très sérieux. Si elle ne répond plus, on abandonne.",
    "Dommages critiques. Dégage la piste dès que possible.",
])
add("susp_damage", "ferme", ("degats", "informer", "haute", "course"), [
    "Suspension {coin} touchée, la voiture va tirer.", "J'ai un dégât de suspension {coin}.",
    "La suspension {coin} a souffert, prudence en appui.", "Suspension {coin} abîmée, attention aux vibreurs.",
    "Dégât mesuré sur la suspension {coin}. Ménage ce côté.", "Suspension {coin} faussée : usure pneu et tenue en baisse.",
    "Ton {coin} a pris un coup, évite les bordures.", "Suspension {coin} endommagée, la direction peut être de travers.",
    "Je vois la suspension {coin} atteinte. On évalue.", "Attention, suspension {coin}. Ça peut se dégrader.",
])
add("puncture", "ferme", ("panne", "consigne", "critique", "course"), [
    "Crevaison {coin} ! Rentre au stand doucement.", "Pneu {coin} à plat, box, box !",
    "Crevaison {coin}, ralentis et rentre.", "Ton pneu {coin} est à plat, priorité au stand.",
    "Pneu {coin} crevé. Pas d'attaque, direction le stand.", "Crevaison mesurée {coin}. On rentre tout de suite.",
    "Plus de pression {coin} ! Doucement jusqu'aux stands.", "Pneu {coin} détruit, ménage la jante et rentre.",
    "Crevaison {coin}. Reste hors trajectoire et rentre.", "C'est une crevaison {coin}. Stand, maintenant.",
])
add("slow_puncture", "ferme", ("panne", "consigne", "haute", "course"), [
    "Le pneu {coin} perd de la pression, surveille.", "Pression qui baisse {coin}, possible crevaison lente.",
    "Pneu {coin} en train de se dégonfler. On prépare l'arrêt.", "Je vois le {coin} se dégonfler, évite les vibreurs.",
    "Perte de pression {coin}, pas d'attaque dans les gros appuis.", "Crevaison lente probable {coin}.",
    "Le {coin} se vide doucement. Box dans les prochains tours.", "Pression {coin} en baisse, ça peut lâcher.",
    "Attention {coin}, le gonflage chute.", "Possible crevaison lente {coin}, on reste vigilants.",
])
add("engine_warning", "ferme", ("panne", "consigne", "haute", "course"), [
    "Moteur à {pct} %, évite le surrégime.", "Le moteur souffre, {pct} %. Passe les rapports plus tôt.",
    "Vie moteur à {pct} %. On le ménage.", "Moteur fatigué, {pct} %. Pas de rupteur.",
    "Attention au moteur, {pct} %. Change plus tôt.", "Moteur {pct} %. Lève le pied en bout de ligne droite.",
    "Le moteur baisse, {pct} %. Préserve-le.", "{pct} % de vie moteur, on gère jusqu'au bout.",
    "Moteur entamé, {pct} %. Doux sur les rétrogradages.", "Le moteur est à {pct} %, aucun excès.",
])
add("engine_dead", "calme", ("panne", "informer", "critique", "course"), [
    "Le moteur est coupé. Mets-toi en sécurité.", "Plus de moteur d'après les données. Range-toi.",
    "Moteur hors service. On va devoir s'arrêter.", "Le moteur a lâché. Gare la voiture hors trajectoire.",
    "Casse moteur probable. Sécurité d'abord.", "Moteur à zéro. C'est fini, je crois.",
    "Le moteur ne répond plus. Dégage la piste.", "Je n'ai plus de régime moteur. Range-toi à l'abri.",
])
add("engine_stall", "calme", ("panne", "consigne", "moyenne", "course"), [
    "Moteur calé ? Relance-le.", "Le moteur s'est arrêté, redémarre.", "Plus de régime, démarreur.",
    "Moteur coupé, essaie de le relancer.", "Tu as calé, on relance calmement.", "Régime à zéro, redémarre le moteur.",
    "Le moteur ne tourne plus, démarreur et on repart.", "Calé. Pas de panique, relance.",
])
add("power_loss", "ferme", ("panne", "informer", "haute", "course"), [
    "Tu sembles perdre de la puissance, environ {pct} % de la normale.", "Accélérations en baisse, {pct} % de la normale, c'est une estimation.",
    "Je vois moins de puissance, autour de {pct} %. Hypothèse : moteur atteint.", "La voiture tire moins fort, {pct} % estimés.",
    "Perte de puissance probable, {pct} % par rapport à d'habitude.", "Moins de poussée en sortie, environ {pct} %.",
    "Le moteur semble à {pct} % de ses performances.", "Estimation : {pct} % de puissance disponible.",
])
add("steering_loss", "neutre", ("panne", "informer", "moyenne", "course"), [
    "La voiture tourne moins bien à {cote}, environ {pct} % de la normale.", "Réponse en virage {cote} réduite, {pct} % estimés.",
    "Moins de rotation à {cote}, {pct} % par rapport à d'habitude.", "À {cote}, la voiture répond à {pct} %. Estimation.",
    "Sous-virage plus marqué à {cote}, autour de {pct} %.", "Je vois une perte de mordant à {cote}, {pct} %.",
])
add("stopped_track", "calme", ("immobilisation", "question", "moyenne", "course"), [
    "Tu es arrêté sur la piste. Un problème ?", "Je te vois immobilisé. Tout va bien ?",
    "Tu ne bouges plus. Dis-moi ce qui se passe.", "Arrêt en piste, je n'ai pas vu de choc. Souci ?",
    "Tu es à l'arrêt. Volontaire ou problème ?", "Je n'ai pas de dégât mesuré, mais tu es arrêté. Ça va ?",
    "Immobile depuis quelques secondes. Besoin d'aide ?", "Tu t'es arrêté. Parle-moi.",
    "Aucun contact enregistré et pourtant tu es arrêté. Qu'est-ce qui se passe ?", "Tu es à l'arrêt, je surveille le trafic.",
])
add("stopped_pits", "neutre", ("stand", "informer", "moyenne", "course"), [
    "Tu es au stand depuis {s}.", "Toujours au stand, {s} déjà.", "{s} au stand, le chrono tourne.",
    "Arrêt en cours depuis {s}.", "Tu es immobilisé au stand, {s}.", "Au stand depuis {s}, prêt à repartir ?",
    "{s} d'arrêt. Dès que c'est fini, on repart.", "Le stand dure, {s}.",
])
add("brakes_hot", "ferme", ("freins", "consigne", "moyenne", "course"), [
    "Frein {coin} très chaud, {t}. Freine plus progressivement.", "Freins chauds, {coin} à {t}. Allonge un peu tes freinages.",
    "Le frein {coin} chauffe, {t}. Refroidis-le en ligne droite.", "Attention, {t} au frein {coin}.",
    "Frein {coin} à {t}, risque de fading.", "{t} au frein {coin}. Lève un peu plus tôt.",
    "Les freins souffrent, {coin} à {t}.", "Température frein {coin} élevée, {t}. Sois plus doux.",
])
add("brakes_cold", "neutre", ("freins", "consigne", "faible", "course"), [
    "Freins encore froids, attention au premier gros freinage.", "Les freins ne sont pas en température.",
    "Freins froids, appuie franchement pour les chauffer.", "Prudence, freins froids.",
    "Fais monter les freins en température.", "Freins pas encore à température, marge au freinage.",
])
add("tyre_temp_hot", "ferme", ("pneus", "consigne", "moyenne", "course"), [
    "Pneu {coin} à {t}, vise moins de 100. Moins de glisse en entrée.", "{coin} trop chaud, {t}. Calme les dérives.",
    "Le {coin} surchauffe, {t}. Sois plus doux au volant.", "Pneu {coin} à {t}, épargne-le deux virages.",
    "{t} sur le {coin}. Moins de patinage, s'il te plaît.", "Surchauffe {coin}, {t}. On gère.",
    "Le {coin} monte à {t}. Trajectoires plus rondes.", "Pneu {coin} brûlant, {t}. Préserve-le.",
])
add("tyre_pressure_low", "neutre", ("pneus", "informer", "moyenne", "course"), [
    "Pression {coin} basse, {psi}.", "Le {coin} est sous-gonflé, {psi}.", "{psi} sur le {coin}, c'est bas.",
    "Pression faible {coin}, {psi}. On surveille.", "Le {coin} manque de pression, {psi}.", "Pneu {coin} à {psi}, sous la normale.",
])
add("tyre_wear", "neutre", ("pneus", "informer", "moyenne", "course"), [
    "Pneus usés, {pct} %.", "L'usure monte, {pct} %.", "Gommes à {pct} %, attends-toi à moins de grip.",
    "Usure pneus {pct} %, gère les sorties.", "{pct} % d'usure, préserve-les.", "Tes pneus sont à {pct} %.",
    "Les pneus fatiguent, {pct} %.", "{pct} %, l'adhérence va baisser.",
])
# ------------------------------------------------------------------ carburant
add("fuel_save_target", "ferme", ("carburant", "consigne", "moyenne", "course"), [
    "Économise {eco} par tour, {raison}.", "Il faut gagner {eco} par tour : {raison}.",
    "Objectif : {eco} de moins par tour. {raison}.", "Lève avant les freinages, {eco} par tour à trouver. {raison}.",
    "{raison}. Vise {eco} d'économie par tour.", "Mode économie : {eco} par tour. {raison}.",
    "On doit économiser {eco} par tour, {raison}.", "Lift and coast, {eco} par tour. {raison}.",
    "Un rapport plus long et {eco} par tour en moins. {raison}.", "{eco} par tour à gratter. {raison}.",
    "Gère le carburant : {eco} par tour. {raison}.", "Économie demandée, {eco} par tour. {raison}.",
])
add("fuel_finish_ok", "neutre", ("carburant", "informer", "faible", "course"), [
    "Carburant OK jusqu'au bout, marge {marge}.", "On finit sans problème, {marge} de marge.",
    "Essence suffisante, il restera environ {marge}.", "Côté carburant, c'est bon, {marge} de marge.",
    "Tu peux attaquer, le carburant tient avec {marge}.", "Carburant validé jusqu'à l'arrivée, {marge}.",
    "Pas d'économie à faire, {marge} de marge.", "Le carburant suffit, environ {marge} de rab.",
    "On arrive au bout avec {marge}.", "Essence large, {marge}.",
])
add("fuel_pit_needed", "ferme", ("carburant", "consigne", "haute", "course"), [
    "On ne finira pas sans ravitailler : il faut {f}.", "Arrêt carburant nécessaire, environ {f} à ajouter.",
    "Il manque trop d'essence, prévois {f} au stand.", "Ravitaillement obligatoire, {f}.",
    "Pas assez pour finir. Je prévois {f}.", "Il nous faut {f} de plus, arrêt à prévoir.",
    "Carburant insuffisant, stand avec {f}.", "On doit rentrer pour {f}.",
])
add("fuel_refuel_seen", "neutre", ("carburant", "informer", "faible", "stand"), [
    "Ravitaillement constaté, {f} ajoutés.", "Plein fait, plus {f}.", "{f} ajoutés au stand, je recalcule.",
    "Bien, {f} de carburant en plus.", "Carburant ajouté, {f}. Nouvelle estimation en cours.",
    "J'ai vu {f} entrer dans le réservoir.",
])
add("fuel_unknown", "neutre", ("carburant", "informer", "faible", "course"), [
    "Pas encore assez de tours propres pour estimer la consommation.", "Consommation pas encore fiable, j'attends un tour propre.",
    "Je n'ai pas de tour représentatif pour le carburant.", "Estimation carburant impossible pour l'instant.",
    "Il me faut un ou deux tours de plus pour la conso.", "Pas de mesure fiable de consommation encore.",
])
# ------------------------------------------------------------------ stands
add("pit_plan", "neutre", ("stand", "informer", "moyenne", "course"), [
    "Je prépare l'arrêt : {plan}.", "Plan d'arrêt : {plan}.", "Pour le stand, je propose : {plan}.",
    "Au prochain arrêt : {plan}.", "Arrêt prévu : {plan}.", "Stratégie stand : {plan}.",
    "On part sur : {plan}.", "Mon plan pour le stand : {plan}.", "Je te prévois : {plan}.",
    "Arrêt à préparer : {plan}.", "Programme du stand : {plan}.", "Voilà l'arrêt que je vise : {plan}.",
])
add("pit_plan_changed", "neutre", ("stand", "informer", "moyenne", "course"), [
    "Changement de plan au stand : {plan}.", "Je modifie l'arrêt : {plan}.", "Nouveau plan d'arrêt : {plan}.",
    "Mise à jour du stand : {plan}.", "J'ajuste l'arrêt : {plan}.", "Plan révisé : {plan}.",
    "On change l'arrêt : {plan}.", "Arrêt recalculé : {plan}.", "Correction du plan : {plan}.",
    "Le stand évolue : {plan}.",
])
add("pit_manual_ack", "neutre", ("stand", "acquitter", "faible", "course"), [
    "Bien reçu, j'applique ton choix : {plan}.", "Ok, on part sur ton plan : {plan}.", "Copié, {plan}.",
    "C'est noté, {plan}. Je ne le touche plus.", "Reçu, ton arrêt : {plan}.", "Validé : {plan}.",
    "Compris, je garde {plan}.", "Ton plan est enregistré : {plan}.",
])
add("pit_cannot_apply", "neutre", ("stand", "limite", "moyenne", "course"), [
    "Je ne peux pas régler le menu des stands moi-même, fais-le dans AC.",
    "Le jeu ne me laisse pas régler l'arrêt : à toi de le faire dans le menu.",
    "Pas d'accès au menu des stands de mon côté, règle-le toi-même.",
    "Je n'ai pas la main sur le menu des stands. Je vérifierai après l'arrêt.",
    "Le menu des stands n'est pas pilotable d'ici. Règle-le, je contrôlerai le résultat.",
    "Je prépare le plan, mais c'est toi qui le saisis dans le menu.",
    "Aucune commande fiable pour le menu des stands : je te donne les réglages.",
    "Je ne peux pas valider l'arrêt dans le jeu. Saisis-le, je vérifie à la sortie.",
    "Le menu des stands reste manuel. Je surveille ce qui sera fait.",
    "Je n'ai aucun retour du menu des stands. Je confirmerai à la sortie.",
])
add("pit_verified", "joie", ("stand", "informer", "faible", "stand"), [
    "Arrêt vérifié : {res}.", "Tout est conforme : {res}.", "Stand propre, {res}.", "C'est bon, {res}.",
    "Contrôle fait : {res}.", "Arrêt réussi, {res}.", "Je confirme : {res}.", "Bien, {res}. On repart.",
    "Vérification ok, {res}.", "Le stand a fait le job : {res}.",
])
add("pit_mismatch", "ferme", ("stand", "alerter", "haute", "stand"), [
    "Attention, l'arrêt ne correspond pas : {res}.", "Écart au stand : {res}.", "Ce n'est pas ce qui était prévu : {res}.",
    "Petit souci au stand : {res}.", "Je constate un écart : {res}.", "L'arrêt diffère du plan : {res}.",
    "Pas conforme : {res}. Je recalcule.", "Je vois une différence : {res}.", "Le stand n'a pas fait tout : {res}.",
    "Résultat inattendu : {res}.",
])
add("pit_window_open", "ferme", ("stand", "informer", "moyenne", "course"), [
    "La fenêtre d'arrêt est ouverte.", "Fenêtre d'arrêt ouverte, on peut rentrer.", "On est dans la fenêtre des stands.",
    "Fenêtre ouverte pour l'arrêt obligatoire.", "Tu peux faire ton arrêt maintenant.", "Arrêt obligatoire possible dès ce tour.",
    "La fenêtre de stand vient d'ouvrir.", "On peut rentrer quand tu veux, la fenêtre est ouverte.",
])
add("mandatory_pending", "ferme", ("stand", "rappeler", "haute", "course"), [
    "N'oublie pas l'arrêt obligatoire.", "L'arrêt obligatoire n'est pas encore fait.", "Rappel : arrêt obligatoire à faire.",
    "Il te reste l'arrêt obligatoire.", "Arrêt obligatoire toujours en attente.", "Pense à l'arrêt obligatoire.",
    "On n'a pas encore fait l'arrêt imposé.", "Arrêt imposé à effectuer, ne l'oublie pas.",
])
# ------------------------------------------------------------------ adversaires et strategie
add("opp_pitted", "neutre", ("adversaire", "informer", "faible", "course"), [
    "{n} rentre au stand, il était P{q}.", "{n} est aux stands.", "On me signale {n} au stand, P{q}.",
    "{n} s'arrête, P{q}.", "Arrêt pour {n}.", "{n} passe par les stands.", "{n} plonge dans la voie des stands.",
    "{n} fait son arrêt, il était P{q}.", "Mouvement aux stands : {n}.", "{n} vient de rentrer.",
])
add("opp_projection", "neutre", ("adversaire", "analyser", "moyenne", "course"), [
    "Sur {n} : {concl}. C'est une projection.", "Projection pour {n} : {concl}.", "Hypothèse sur {n} : {concl}.",
    "Si {n} s'arrête : {concl}.", "Mon estimation sur {n} : {concl}.", "Pour {n}, {concl}, sous réserve.",
    "Calcul sur {n} : {concl}. Rien de garanti.", "Avec son arrêt, {n} : {concl}.", "{n} : {concl}, à confirmer.",
    "Lecture de la situation avec {n} : {concl}.",
])
add("preserve_car", "calme", ("strategie", "consigne", "moyenne", "course"), [
    "Préserve la voiture : {raison}.", "Pas besoin de forcer, {raison}.", "On gère, {raison}.",
    "Ne prends pas de risque, {raison}.", "Économise la voiture, {raison}.", "Calme le jeu, {raison}.",
    "Reste propre, {raison}.", "On ménage tout, {raison}.", "Inutile d'attaquer, {raison}.", "Sécurise, {raison}.",
])
add("attack_now", "ferme", ("strategie", "consigne", "moyenne", "course"), [
    "Attaque {n}, {raison}.", "C'est le moment pour {n}, {raison}.", "Mets la pression sur {n}, {raison}.",
    "Va chercher {n}, {raison}.", "Push sur {n}, {raison}.", "Fonce sur {n}, {raison}.",
    "Attaque maintenant, {n} est à portée : {raison}.", "Tu peux aller sur {n}, {raison}.",
    "Mode attaque sur {n}, {raison}.", "{n} est prenable, {raison}.",
])
add("hold_position", "calme", ("strategie", "consigne", "faible", "course"), [
    "Garde ta position, {raison}.", "Tiens ta place, {raison}.", "On consolide, {raison}.", "Reste où tu es, {raison}.",
    "Assure la position, {raison}.", "Pas de folie, garde ça : {raison}.", "Conserve, {raison}.",
    "On tient, {raison}.", "Position à défendre, {raison}.", "On sécurise la place, {raison}.",
])
# ------------------------------------------------------------------ transitions d'agents
add("signal_incident", "ferme", ("transition", "signaler", "moyenne", "course"), [
    "On me signale {info}.", "Info de la tour : {info}.", "J'ai une remontée : {info}.", "Attention, on me dit {info}.",
    "Signalement : {info}.", "On m'indique {info}.", "Message de la piste : {info}.", "Je reçois une info : {info}.",
    "Alerte transmise : {info}.", "Les données montrent {info}.", "Côté piste : {info}.", "Remontée des capteurs : {info}.",
])
add("signal_info", "neutre", ("transition", "informer", "faible", "course"), [
    "Petite info : {info}.", "Pour info, {info}.", "À noter : {info}.", "Point rapide : {info}.", "En passant, {info}.",
    "Info stratégie : {info}.", "Un mot : {info}.", "Je te glisse ça : {info}.", "Note de l'équipe : {info}.",
    "Rapidement : {info}.",
])
add("resume_intro", "neutre", ("transition", "reprendre", "faible", "conversation"), [
    "Je termine sur {sujet}, puis je réponds.", "Juste pour finir sur {sujet}, et je te réponds.",
    "Deux secondes pour clore {sujet}, ensuite ta question.", "Je boucle {sujet} et je suis à toi.",
    "Fin rapide sur {sujet}, puis ta question.", "Je finis mon point sur {sujet}.",
    "Pour terminer {sujet} :", "Je reprends {sujet} en une phrase.", "Avant ta question, je finis {sujet}.",
    "Un mot de plus sur {sujet}, puis je réponds.", "Je clôture {sujet}.", "Je te donne la fin sur {sujet}.",
])
# ------------------------------------------------------------------ conversation : plaintes, coaching
add("complaint_ack", "calme", ("plainte", "acquitter", "moyenne", "conversation"), [
    "Je regarde les données.", "Reçu, je vérifie ce que montrent les chiffres.", "Compris, je contrôle.",
    "Je jette un œil à la télémétrie.", "Ok, analyse en cours.", "Je regarde ce qui s'est passé.",
    "Bien reçu, je vérifie.", "Je consulte les données de la dernière seconde.", "Je check ça.",
    "Je relis la séquence.", "Laisse-moi voir les mesures.", "J'analyse, une seconde.",
])
add("complaint_no_data", "calme", ("plainte", "limite", "moyenne", "conversation"), [
    "Je n'ai pas de quoi confirmer avec la télémétrie.", "Les données ne permettent pas de trancher.",
    "Je ne peux ni confirmer ni infirmer, je n'ai pas ses pédales.", "Sans ses données de freinage, je ne peux pas l'affirmer.",
    "Je vois sa vitesse, pas ses intentions.", "Rien dans les données ne prouve ça, ni le contraire.",
    "Je n'ai que sa vitesse et sa position, impossible d'en dire plus.", "Pas assez d'infos pour juger.",
    "Je ne peux pas conclure sur sa responsabilité.", "Les chiffres ne suffisent pas pour dire qui a tort.",
])
add("encouragement", "complice", ("moral", "encourager", "faible", "course"), [
    "Tu tiens un bon rythme, continue.", "C'est solide, reste comme ça.", "Je suis content de ce que je vois.",
    "Tu progresses à chaque tour.", "Tu as le niveau pour ça.", "Garde cette concentration.",
    "Ça roule bien, ne change rien.", "Propre et régulier, c'est parfait.", "On est dans le match.",
    "Tu fais du bon boulot.", "J'aime ce que tu fais.", "Continue, tu es dans le bon tempo.",
    "Tu es dans le coup.", "Belle constance, bravo.",
])
add("error_coaching", "calme", ("erreur", "conseiller", "moyenne", "course"), [
    "Freinage un peu tardif, recale ton point.", "Tu es entré trop vite, reprends un repère plus tôt.",
    "Sortie large, patiente avant d'accélérer.", "Trop d'angle en entrée, ouvre plus tôt.",
    "Tu as bloqué au freinage, dose mieux.", "Remise des gaz un peu brusque.", "Trop de vibreur, ça te déstabilise.",
    "Tu forces trop, laisse rouler la voiture.", "Patience en sortie, la vitesse viendra.",
    "Recentre-toi sur tes repères.", "Un tour propre et tu retrouves le rythme.", "Moins d'agressivité, plus de précision.",
])
add("consistency_praise", "joie", ("rythme", "feliciter", "faible", "course"), [
    "Tes tours sont très réguliers.", "Belle régularité, quelques dixièmes d'écart seulement.",
    "Rythme métronome, c'est parfait.", "Constance impressionnante.", "Tu enchaînes des tours propres.",
    "Régularité au top.", "Tu es très constant, garde ça.", "Pas une erreur, rythme stable.",
    "C'est une série propre.", "Régulier comme une horloge.",
])
add("lapped_traffic", "neutre", ("trafic", "consigne", "faible", "course"), [
    "Retardataire devant, choisis ton moment.", "Voiture plus lente à doubler, patience.",
    "Un attardé devant, ne perds pas trop de temps.", "Trafic devant, passe proprement.",
    "Attention au retardataire, il peut ne pas te voir.", "Double le retardataire sans risque.",
    "Voiture lente devant, prévois ton dépassement.", "Retardataire, garde ta trajectoire si possible.",
])
add("quali_push", "ferme", ("qualification", "consigne", "moyenne", "qualification"), [
    "Pneus prêts, tour lancé maintenant.", "C'est le tour, tout dedans.", "Pousse, c'est le moment.",
    "Tour rapide, concentration.", "Les gommes sont à température, attaque.", "Allez, chrono !",
    "Tour qualif, propre et engagé.", "Maintenant, tout ce que tu as.",
])
add("quali_cooldown", "calme", ("qualification", "consigne", "faible", "qualification"), [
    "Tour de refroidissement, souffle.", "Calme ce tour, refroidis les pneus.", "Tour lent, prépare le suivant.",
    "Récupère, on relance au prochain.", "Laisse refroidir, puis on repart.", "Tour tranquille, recentre-toi.",
    "Pas d'attaque ce tour.", "Respire et prépare le prochain tour lancé.",
])
add("practice_feedback", "neutre", ("essais", "informer", "faible", "essais"), [
    "Bon tour d'apprentissage.", "Tu prends tes marques, c'est bien.", "Rythme en progression.",
    "Construis, pas de précipitation.", "Teste tes repères de freinage.", "On accumule de l'expérience.",
    "Tu comprends la piste, continue.", "Bien, on affine maintenant.",
])
add("weather_track_warmer", "neutre", ("meteo", "informer", "faible", "course"), [
    "La piste a pris {t}, attention aux pneus.", "Piste plus chaude de {t}, moins de grip possible.",
    "Température piste en hausse, {t}.", "Ça chauffe, la piste a gagné {t}.", "{t} de plus sur la piste.",
    "Piste plus chaude, {t}. Préserve les gommes.",
])
add("weather_track_cooler", "neutre", ("meteo", "informer", "faible", "course"), [
    "La piste refroidit, {t} de moins.", "Piste plus fraîche de {t}.", "Température piste en baisse, {t}.",
    "{t} de moins sur la piste, les pneus chaufferont moins.", "La piste se rafraîchit, {t}.",
    "Piste plus froide, {t}. Attention au grip en début de tour.",
])
add("weather_no_forecast", "neutre", ("meteo", "limite", "faible", "conversation"), [
    "Je n'ai aucune prévision météo dans le jeu.", "Pas de prévisions disponibles ici, seulement les températures.",
    "AC ne me donne pas la météo à venir.", "Pas de pluie simulée dans cette installation.",
    "Je n'ai que la température de l'air et de la piste.", "Aucune donnée de pluie, je ne peux pas prévoir.",
    "Prévision impossible, le jeu ne la fournit pas.", "Pas de radar météo de mon côté.",
])
# ------------------------------------------------------------------ qualification
add("quali_pole", "joie", ("qualification", "feliciter", "moyenne", "qualification"), [
    "Pole provisoire !", "Tu prends la pole provisoire !", "Meilleur temps de tout le monde, pole !",
    "C'est la pole pour l'instant !", "Personne n'a fait mieux, pole provisoire.", "Tu es en tête de la feuille des temps !",
    "Pole ! Maintenant on la garde.", "Le plus rapide de la séance, bravo.",
])
add("quali_gap_pole", "neutre", ("qualification", "informer", "faible", "qualification"), [
    "La pole est à {g}, c'est {n}.", "{g} de la pole de {n}.", "Il te manque {g} sur {n}.", "{n} est en pole, {g} devant.",
    "À {g} du meilleur temps, celui de {n}.", "La référence, c'est {n}, à {g}.", "Pole à {g}, {n}.",
    "{g} derrière {n} pour la pole.",
])
add("quali_traffic", "ferme", ("qualification", "alerter", "moyenne", "qualification"), [
    "Voiture lente devant à {d} mètres, prépare ton passage.", "Trafic à {d} mètres, il est en tour lent.",
    "Attention, quelqu'un roule doucement à {d} mètres.", "Voiture en tour de sortie devant, {d} mètres.",
    "Trafic devant, {d} mètres. Choisis ton endroit.", "Lent devant à {d} mètres, ne perds pas ton tour.",
    "Voiture au ralenti à {d} mètres, anticipe.",
])
add("quali_time_left", "ferme", ("qualification", "informer", "moyenne", "qualification"), [
    "Il reste {s} de qualif.", "{s} avant la fin de la qualif.", "Plus que {s} de séance.", "Encore {s}, organise ton dernier run.",
    "{s} au chrono de la qualif.", "Attention, il reste {s}.",
])
add("quali_time_up", "ferme", ("qualification", "informer", "haute", "qualification"), [
    "Chrono à zéro. Si ton tour est lancé, finis-le à fond.", "Fin du temps. Ton tour en cours peut encore compter, ne lâche rien.",
    "Le temps est écoulé. Tour lancé ? Alors tout dedans jusqu'à la ligne.", "Chrono terminé. Termine ce tour proprement, il peut compter.",
    "Drapeau à damier au prochain passage. Si tu es lancé, c'est ta dernière chance.",
])
add("quali_end", "complice", ("qualification", "conclure", "moyenne", "qualification"), [
    "Qualif terminée, P{p} avec {t}.", "Fin de la qualif : P{p}, {t}.", "On part P{p}. Meilleur tour {t}.",
    "P{p} sur la grille, {t}. Bon travail, on prépare la course.", "Qualif bouclée, P{p}. Ton meilleur : {t}.",
    "Séance finie, P{p} avec {t}. Maintenant, la course.",
])
# ------------------------------------------------------------------ secteurs, regularite, essais
add("sector_loss", "neutre", ("chrono", "informer", "faible", "essais"), [
    "Tu perds {g} dans le secteur {k}.", "Le temps part dans le secteur {k}, {g}.", "Secteur {k} : {g} de plus que ton meilleur.",
    "Perte de {g} dans le secteur {k}.", "C'est le secteur {k} qui coûte, {g}.", "Secteur {k} à refaire, {g} de perdu.",
    "Secteur {k}, {g} au-dessus de ta référence.", "Regarde le secteur {k}, tu y laisses {g}.",
])
add("ideal_lap", "neutre", ("chrono", "informer", "faible", "essais"), [
    "Avec tes meilleurs secteurs, tu tournes en {t}. Il y a {delta} à aller chercher.",
    "Ton tour idéal est en {t}, soit {delta} sous ton meilleur.", "En collant tes meilleurs secteurs : {t}. {delta} de marge.",
    "Le tour parfait d'après tes secteurs : {t}. Il reste {delta} sur la table.",
    "Tour théorique en {t}. Tu as {delta} en réserve.",
])
add("consistency_spread", "neutre", ("rythme", "informer", "faible", "essais"), [
    "Sur tes {k} derniers tours, {g} d'écart entre le meilleur et le pire.", "{g} d'écart sur {k} tours, cherche la régularité.",
    "Régularité : {g} entre ton meilleur et ton pire sur {k} tours.", "{k} tours, {g} de dispersion. On peut resserrer.",
    "Tes {k} derniers tours varient de {g}. Vise des tours identiques.",
])
add("practice_fuel", "neutre", ("carburant", "informer", "faible", "essais"), [
    "Conso mesurée : {f} au tour. Un plein tient environ {l}.", "Tu consommes {f} par tour, soit environ {l} avec un plein.",
    "Côté essence : {f} au tour. Autonomie d'un plein, environ {l}.", "Consommation relevée, {f} au tour. Un plein, c'est environ {l}.",
    "J'ai ta conso : {f} au tour. Ça fait environ {l} par plein.",
])
# ------------------------------------------------------------------ course longue : temps, relais, arrets
add("time_left", "neutre", ("course", "informer", "faible", "course"), [
    "Il reste {s}.", "Encore {s} de course.", "Temps restant : {s}.", "On a encore {s} devant nous.", "{s} à courir encore.",
    "Point chrono : il reste {s}.",
])
add("time_up_last", "ferme", ("course", "informer", "haute", "course"), [
    "Chrono à zéro, c'est le dernier tour !", "Le temps est écoulé : dernier tour, tout dedans !",
    "Fin du chrono. Ce tour est le dernier, ramène-la !", "Chrono terminé, dernier tour. Pas d'erreur maintenant.",
    "Zéro au chrono : dernier tour !",
])
add("time_up_extra", "ferme", ("course", "informer", "haute", "course"), [
    "Chrono à zéro. Tour supplémentaire au programme : encore ce tour, puis un dernier.",
    "Le temps est écoulé, mais il y a un tour en plus : encore deux passages sur la ligne.",
    "Fin du chrono, tour supplémentaire : on continue, dernier tour au prochain passage.",
])
add("fuel_stint_plan", "neutre", ("carburant", "informer", "moyenne", "course"), [
    "Carburant : {k} arrêts à prévoir. Le premier au plus tard dans {l}.",
    "Il faudra {k} arrêts carburant. Premier arrêt dans {l} au maximum.",
    "Stratégie essence : {k} arrêts. Tu peux tenir {l} avant le premier.",
    "On part sur {k} arrêts carburant. Le premier, au plus tard dans {l}.",
])
add("fuel_stint_left", "neutre", ("carburant", "informer", "moyenne", "course"), [
    "Encore {k} arrêts carburant. Le prochain au plus tard dans {l}.", "Il reste {k} arrêts. Prochain dans {l} au maximum.",
    "{k} arrêts encore. Tu tiens {l} avec ce plein.", "Plus que {k} arrêts. Le prochain, au plus tard dans {l}.",
])
add("fuel_stint_last", "neutre", ("carburant", "informer", "moyenne", "course"), [
    "Dernier arrêt carburant à venir, au plus tard dans {l}.", "Plus qu'un arrêt, dans {l} au maximum.",
    "Un seul arrêt encore, au plus tard dans {l}.", "Dernier ravitaillement à faire, dans {l} au plus tard.",
])
add("fuel_no_more_stop", "joie", ("carburant", "informer", "moyenne", "course"), [
    "Assez d'essence pour aller au bout, plus d'arrêt carburant.", "C'est bon, on finit avec ce plein.",
    "Plus besoin de ravitailler, tu vas jusqu'à l'arrivée.", "Carburant OK jusqu'au drapeau, plus d'arrêt essence.",
])
add("box_soon", "ferme", ("stand", "consigne", "moyenne", "course"), [
    "Arrêt dans {l} au plus tard. Au programme : {plan}.", "On rentre dans {l} maximum : {plan}.",
    "Prépare l'arrêt, {l} au plus tard. Plan : {plan}.", "Stand dans {l}. Je prévois {plan}.",
])
add("box_now", "ferme", ("stand", "consigne", "haute", "course"), [
    "Box, box ! Rentre à la fin de ce tour : {plan}.", "Box ce tour ! Au menu : {plan}.",
    "C'est maintenant : box à la fin du tour. {plan}.", "Rentre ce tour, {plan}.",
])
add("prep_plan", "neutre", ("carburant", "informer", "faible", "debut de session"), [
    "D'après les essais : environ {k} arrêts carburant, un plein tient {l}.",
    "Avec la conso des essais, on part sur {k} arrêts, environ {l} par plein.",
    "Mesures des essais : {k} arrêts carburant à prévoir, à peu près {l} par relais.",
])
# ------------------------------------------------------------------ debriefs
add("debrief_positive", "joie", ("debrief", "feliciter", "faible", "apres-course"), [
    "Belle course, propre et efficace.", "Gros travail aujourd'hui.", "Tu as tiré le maximum de la voiture.",
    "Course maîtrisée de bout en bout.", "Très bon rythme, peu d'erreurs.", "Tu peux être fier de cette course.",
    "Stratégie et pilotage au rendez-vous.", "C'est une course de référence.", "Rien à redire, bravo.",
    "Une course comme on les aime.",
])
add("debrief_negative", "calme", ("debrief", "analyser", "moyenne", "apres-course"), [
    "Course difficile, on retiendra les leçons.", "Pas notre jour, mais on comprend pourquoi.",
    "Trop d'erreurs aujourd'hui, on travaillera ça.", "Ça n'a pas tourné pour nous, on rebondit.",
    "Course compliquée, mais tu as fini.", "On a perdu gros sur les incidents.", "Journée frustrante, on repart au travail.",
    "Le rythme était là, pas la réussite.", "On analysera à froid.", "Course à oublier, pas le pilote.",
])
add("debrief_mixed", "neutre", ("debrief", "analyser", "moyenne", "apres-course"), [
    "Du bon et du moins bon.", "Le rythme était bon, la gestion moins.", "Bonne remontée, mais un départ à revoir.",
    "Positif dans l'ensemble, avec quelques erreurs.", "On a vu de belles choses, et des points à corriger.",
    "Course correcte, on peut viser mieux.", "Résultat honnête, marge de progression nette.",
    "Des tours très bons, d'autres moins.", "Un bilan mitigé, mais encourageant.", "On garde le positif, on corrige le reste.",
])


# ------------------------------------------------------------------ plan d'arrets annonce par le pilote
add("plan_box_soon", "ferme", ("stand", "consigne", "moyenne", "course"), [
    "Arrêt prévu dans {l}, au tour {n} : {plan}.", "Dans {l}, c'est ton arrêt du tour {n}. Au menu : {plan}.",
    "Ton arrêt du tour {n} arrive, dans {l}. Prépare : {plan}.", "Prépare le menu, arrêt au tour {n} : {plan}.",
])
add("plan_box_now", "ferme", ("stand", "consigne", "haute", "course"), [
    "Box ce tour, comme prévu : {plan}.", "C'est ton tour d'arrêt : box à la fin du tour. Au menu : {plan}.",
    "Box, box ! Arrêt prévu : {plan}.", "On rentre ce tour, comme prévu : {plan}.",
])


# ------------------------------------------------------------------ stratege de course longue
add("rival_pit_in", "neutre", ("adversaires", "informer", "moyenne", "course"), [
    "{n} rentre au stand.", "{n} est dans la voie des stands.", "Arrêt pour {n}.", "{n} plonge aux stands.",
])
add("rival_pit_proj", "neutre", ("adversaires", "informer", "moyenne", "course"), [
    "{n} rentre au stand : il devrait ressortir vers P{q}, environ {g} {cote} toi.",
    "Arrêt de {n}. Projection : P{q} à la sortie, {g} {cote} toi.",
    "{n} s'arrête. Il ressortira vers P{q}, à peu près {g} {cote} toi.",
    "{n} aux stands ; à la sortie, je le vois vers P{q}, {g} {cote} toi.",
])
add("rival_out", "neutre", ("adversaires", "informer", "moyenne", "course"), [
    "{n} ressort P{q}, {g} {cote} toi.", "{n} est reparti, P{q}, {g} {cote} toi.",
    "Sortie des stands pour {n} : P{q}, {g} {cote} toi.", "{n} repart P{q}, à {g} {cote} toi.",
])
add("cover_offer", "complice", ("strategie", "proposer", "moyenne", "course"), [
    "{n} vient de rentrer derrière toi. Je te propose de le couvrir : rentre à la fin de ce tour, ton arrêt était proche de toute façon. Dis « je rentre ce tour » et je t'appelle.",
    "Arrêt de {n}, juste derrière : on peut le couvrir en rentrant à la fin de ce tour. Dis « je rentre ce tour » si tu veux.",
    "{n} s'arrête, juste derrière toi. Je te propose de rentrer à la fin de ce tour pour le couvrir ; dis « je rentre ce tour » et c'est parti.",
])
add("overcut_offer", "complice", ("strategie", "proposer", "moyenne", "course"), [
    "{n}, devant, s'arrête. Si tes pneus tiennent, je te propose de rester dehors et d'attaquer : deux ou trois tours rapides peuvent te faire ressortir devant lui.",
    "Arrêt de {n} devant toi. Proposition : tu restes en piste et tu pousses, c'est l'overcut. Si tu préfères rentrer, dis « je rentre ce tour ».",
    "{n} rentre. C'est le moment de pousser : quelques tours rapides et tu peux lui passer devant à ton arrêt. À toi de voir.",
])
add("undercut_offer", "complice", ("strategie", "proposer", "moyenne", "course"), [
    "Tu es bloqué derrière {n} depuis {k}. Proposition : l'undercut. Tes pneus neufs valent environ {d} au tour ; dis « je rentre ce tour » si tu veux tenter.",
    "Ça fait {k} que tu es derrière {n}. Je te propose de rentrer avant lui : des pneus neufs, c'est environ {d} au tour. Dis « je rentre ce tour » pour le faire.",
    "Derrière {n} depuis {k} : on peut tenter l'undercut, environ {d} au tour à gagner avec des pneus neufs. Dis « je rentre ce tour » et je t'appelle.",
])
add("virtual_pos", "neutre", ("strategie", "informer", "moyenne", "course"), [
    "Tu ressors P{p}. Si les autres s'arrêtent autant que toi, tu es virtuellement P{v}.",
    "P{p} pour l'instant ; quand tout le monde sera passé au stand autant que toi, ça ferait P{v}.",
    "Ne regarde pas trop le P{p} : en comptant les arrêts qui restent aux autres, tu serais P{v}.",
])
add("pace_catch", "complice", ("ecarts", "informer", "moyenne", "course"), [
    "Tu reprends {d} au tour sur {n}, contact dans {k}.", "{n} tourne en {t}, tu vas plus vite de {d} : tu es sur lui dans {k}.",
    "Tu lui reprends {d} au tour, {n} est à portée dans {k}.", "{d} de mieux que {n} à chaque tour : contact dans {k}.",
])
add("pace_lose", "neutre", ("ecarts", "informer", "moyenne", "course"), [
    "{n} est plus rapide de {d} au tour : vise {t} pour le garder à portée.", "{n} roule en {t}, il te prend {d} au tour. Vise {t}.",
    "Devant, {n} va plus vite de {d} au tour. Pour rester à portée, il faut tourner en {t}.",
])
add("pace_threat", "ferme", ("ecarts", "informer", "moyenne", "course"), [
    "{n} te reprend {d} au tour, il sera sur toi dans {k}. Vise {t} pour le garder derrière.",
    "Attention, {n} revient de {d} au tour : contact dans {k}. Il tourne en {t}.",
    "Derrière, {n} est plus rapide de {d} ; il est sur toi dans {k}. Il faut du {t} pour le tenir.",
])
add("pace_gap_grow", "complice", ("ecarts", "informer", "faible", "course"), [
    "Tu creuses de {d} au tour sur {n}.", "Tu prends {d} au tour à {n}, continue.", "{n} perd {d} au tour sur toi, bien.",
])
add("backmarker", "neutre", ("trafic", "informer", "faible", "course"), [
    "Retardataire devant : {n}, tu le rattrapes dans {k}.", "Trafic dans {k} : {n}, un retardataire.",
    "Tu vas reprendre un tour à {n} dans {k}, passe-le proprement.",
])
add("lapping_soon", "neutre", ("trafic", "informer", "faible", "course"), [
    "Pour info, {n} va te prendre un tour dans {k} environ. Je te préviens quand il arrive.",
    "{n} te prendra un tour dans {k} à peu près ; je te dirai quand il sera là.",
    "Dans {k} environ, {n} arrive pour te prendre un tour. Je te redis ça à l'approche.",
])
add("lapping_me", "neutre", ("trafic", "consigne", "moyenne", "course"), [
    "{n} va te prendre un tour dans {k}. Laisse-le passer proprement.", "{n} arrive pour te prendre un tour, dans {k}. Pas de bagarre inutile.",
    "Dans {k}, {n} te prend un tour : ligne droite, tu le laisses filer.",
])
add("stint_intro", "neutre", ("stand", "informer", "faible", "course"), [
    "Bilan du relais {k} :", "Relais {k} :", "Résumé du relais {k} :", "Pour le relais {k} :",
])


# ------------------------------------------------------------------ comme quelqu'un a cote : suivis, petit point, boisson
add("fu_tyres_warm", "complice", ("pneus", "informer", "faible", "course"), [
    "Tes pneus sont à {t} maintenant, tu peux attaquer.", "Ça y est, {t} dans les pneus. Tu peux y aller.",
    "Les pneus sont montés à {t}, la gomme est prête.", "{t} dans les pneus : c'est bon, attaque.",
])
add("fu_tyres_cool", "neutre", ("pneus", "informer", "faible", "course"), [
    "Tes pneus sont redescendus à {t}.", "C'est mieux côté pneus : {t} maintenant.", "Les pneus ont refroidi, {t} au plus chaud.",
])
add("fu_brakes_cool", "neutre", ("freins", "informer", "faible", "course"), [
    "Tes freins sont redescendus à {t}.", "C'est mieux pour les freins : {t} maintenant.", "Freins revenus à {t}, ça va.",
])
add("fu_contact_same", "complice", ("voiture", "informer", "faible", "course"), [
    "Depuis le contact, ton rythme n'a pas bougé : {t}. Côté chrono, rien de cassé.",
    "Après le contact, tu tournes toujours en {t}. Le chrono dit que la voiture va bien.",
    "Bonne nouvelle : {t} depuis le contact, comme avant.",
])
add("fu_contact_diff", "neutre", ("voiture", "informer", "moyenne", "course"), [
    "Depuis le contact : {t} au tour, {d} {sens} qu'avant.", "Après le contact, tu tournes en {t}, soit {d} {sens} qu'avant.",
    "Le chrono depuis le contact : {t}, {d} {sens} qu'avant le choc.",
])
add("fu_push_gain", "complice", ("rythme", "informer", "faible", "course"), [
    "Tes tours d'attaque : {t1} et {t2}, {d} de mieux qu'avant. Ça paie.",
    "{t1} puis {t2} : tu as gagné {d} au tour en attaquant.", "L'attaque marche : {d} de mieux, {t1} et {t2}.",
])
add("fu_push_none", "neutre", ("rythme", "informer", "faible", "course"), [
    "En attaquant, tu tournes en {t}, {d} {sens} qu'avant. Pas de gain pour l'instant.",
    "Tes tours d'attaque ne sont pas plus rapides : {t}, {d} {sens} qu'avant.",
])
add("fu_manage", "neutre", ("rythme", "informer", "faible", "course"), [
    "En gestion, tu tournes en {t}, {d} {sens} qu'avant.", "Depuis que tu gères : {t} au tour, {d} {sens}.",
])
add("checkin", "complice", ("pilote", "demander", "faible", "course"), [
    "Petit point : comment tu te sens, et la voiture, ça va ?", "Tout va bien de ton côté ? La voiture te convient ?",
    "On est au milieu du relais. Comment ça se passe dans la voiture ?", "Je prends des nouvelles : ça va, toi ? Et la voiture ?",
    "Comment tu la sens, la voiture, sur ce relais ?",
])
add("drink", "complice", ("pilote", "consigne", "faible", "course"), [
    "Pense à boire un coup dans la prochaine ligne droite.", "Petit rappel : bois une gorgée quand tu peux.",
    "Hydratation : une gorgée dans la ligne droite.", "N'oublie pas de boire, la course est longue.",
])


# ------------------------------------------------------------------ moments forts : reactions humaines (tete, dernier tour, arrivee, abandon)
add("lead_taken", "joie", ("position", "feliciter", "forte", "course"), [
    "EN TÊTE ! Tu passes {n}, tu mènes la course !", "Tu prends la tête ! {n} est derrière, maintenant on construit l'écart.",
    "Leader ! Bien joué sur {n}. Respire, et garde ce rythme.", "Oui ! P1, devant {n} ! On ne relâche rien.",
])
add("lead_taken_nn", "joie", ("position", "feliciter", "forte", "course"), [
    "EN TÊTE ! Tu mènes la course !", "Tu prends la tête ! Maintenant on construit l'écart.",
    "Leader ! Respire, et garde ce rythme.", "P1 ! Tu es devant tout le monde. On ne relâche rien.",
])
add("lead_lost", "ferme", ("position", "encourager", "forte", "course"), [
    "Tu perds la tête, {n} est passé. Il est juste là, on reste dessus.", "P2, {n} prend la tête. Rien n'est fini, accroche-toi.",
    "La tête t'échappe, {n} est devant. Calme, il est à portée.",
])
add("last_lap_lead", "joie", ("tour", "encourager", "forte", "fin"), [
    "Dernier tour, tu es en tête avec {g} d'avance. Ramène-la à la maison !",
    "Dernier tour ! P1, {g} d'avance. Propre, pas de risque, et c'est gagné.",
    "Dernier tour en tête, {g} de marge. Un dernier tour propre, c'est tout ce qu'il faut.",
])
add("last_lap_lead_close", "ferme", ("tour", "consigne", "forte", "fin"), [
    "Dernier tour, en tête, mais {n} est à {g}. Ferme les portes, zéro erreur !",
    "Dernier tour ! {n} à {g} derrière toi : défends la victoire, trajectoires propres.",
    "Dernier tour, {n} te colle à {g}. Pas d'ouverture, tu tiens la victoire !",
])
add("last_lap_attack", "ferme", ("tour", "encourager", "forte", "fin"), [
    "Dernier tour ! {n} à {g} devant, c'est maintenant ou jamais !", "Dernier tour, {n} est à {g}. Tout ce que tu as, maintenant !",
    "Dernier tour ! {g} sur {n}. Va le chercher !",
])
add("last_lap_defend", "ferme", ("tour", "consigne", "forte", "fin"), [
    "Dernier tour, {n} à {g} derrière : défends ta place, pas d'erreur.", "Dernier tour ! {n} te colle à {g}, ferme l'intérieur.",
    "Dernier tour, {n} à {g}. Tiens ta ligne, c'est toi qui décides.",
])
add("win_last_lap", "joie", ("arrivee", "feliciter", "forte", "fin"), [
    "OUI ! OUI ! Dans le dernier tour ! VICTOIRE !", "Mais quel dernier tour ! Tu la gagnes ! VICTOIRE !",
    "Tu l'as arrachée dans le dernier tour ! VICTOIRE !",
])
add("win_close", "joie", ("arrivee", "feliciter", "forte", "fin"), [
    "VICTOIRE ! Pour {g} ! J'ai plus de cœur !", "OUI ! Tu gagnes, {g} devant ! Quel finish !",
    "VICTOIRE, et à {g} seulement ! Tu as tenu, bravo !",
])
add("win_comeback", "joie", ("arrivee", "feliciter", "forte", "fin"), [
    "VICTOIRE ! Parti P{sp}, tu la gagnes ! Incroyable !", "Tu es parti P{sp} et tu gagnes ! Quelle remontée, bravo !",
    "De P{sp} à la victoire ! Énorme, énorme !",
])
add("win_long", "joie", ("arrivee", "feliciter", "forte", "fin"), [
    "VICTOIRE ! {h} de course et tu la gagnes ! Énorme !", "Ça y est, {h} et c'est TA course ! VICTOIRE !",
    "{h} de course, et tu passes la ligne en vainqueur ! Bravo !",
])
add("podium_close", "decu", ("arrivee", "feliciter", "forte", "fin"), [
    "P2… pour {g}. Si près ! Mais quel podium, bravo.", "Deuxième, à {g} de la victoire. Rageant, mais quelle course.",
    "P2 à {g} du vainqueur. Ça pique, mais c'est un vrai podium.",
])
add("finish_lost_last", "decu", ("arrivee", "consoler", "moyenne", "fin"), [
    "Aïe… P{p}, perdu dans le dernier tour. Rageant, mais tu as fini.",
    "Damier, P{p}. Ce dernier tour fait mal, je sais. On en reparle à froid.",
    "P{p}. Le dernier tour nous coûte cher. Respire, tu as fait une vraie course.",
])
add("finish_gained_last", "joie", ("arrivee", "feliciter", "forte", "fin"), [
    "Et tu gagnes {kp} dans le dernier tour ! P{p}, bravo !", "Dans le dernier tour ! P{p} à l'arrivée, superbe fin de course.",
    "Tu as tout donné dans le dernier tour : P{p} ! Bravo !",
])
add("finish_damaged", "complice", ("arrivee", "feliciter", "moyenne", "fin"), [
    "Damier, P{p}. Avec une voiture abîmée, tu l'as ramenée. Respect.", "P{p}, et la voiture était touchée. Tu as fait le boulot.",
    "Tu l'as ramenée jusqu'au bout malgré les dégâts : P{p}. Chapeau.",
])
add("retire_accept", "calme", ("abandon", "consoler", "forte", "course"), [
    "Compris. Dommage, vraiment. Range-toi en sécurité, hors trajectoire.", "OK, on s'arrête là. Mets-toi à l'abri, hors trajectoire.",
    "Bien reçu. C'est dur, je sais. Gare la voiture en sécurité.",
])
add("retire_support", "calme", ("abandon", "consoler", "forte", "course"), [
    "Ce n'est pas la fin qu'on voulait, mais tu as tout donné. On regardera ensemble ce qui s'est passé.",
    "Souffle un coup. On en tirera quelque chose, promis.", "Je suis avec toi. On reviendra plus forts.",
])
add("stopped_ask", "calme", ("abandon", "demander", "forte", "course"), [
    "Ça va ? Tu es arrêté depuis 40 secondes. Tu peux repartir, ou on s'arrête là ?",
    "Tu ne bouges plus depuis un moment. Tout va bien ? La voiture repart ?",
])
add("stopped_ask_dead", "calme", ("abandon", "demander", "forte", "course"), [
    "Avec ces dégâts, je crois que c'est fini. Ça va, toi ? Dis-moi si tu peux repartir.",
    "La voiture a l'air très touchée. Tout va bien, toi ? Tu peux repartir, ou on arrête ?",
])
add("continue_back", "joie", ("abandon", "encourager", "moyenne", "course"), [
    "On repart ? Super, je suis avec toi !", "Tu continues ! Allez, je reprends le suivi.", "On ne lâche rien ! Je reprends tout.",
])
add("abandon_moving", "complice", ("abandon", "demander", "faible", "course"), [
    "Tu repars ? Dis « je continue » et je reprends le suivi de la course.",
    "On dirait que tu roules de nouveau à fond. Tu continues ? Dis-le-moi et je reprends tout.",
])
