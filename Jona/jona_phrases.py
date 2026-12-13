# -*- coding: utf-8 -*-
"""
Catalogue radio de l'ingenieur. Chaque situation a une emotion (pour l'intonation de la voix)
et une liste de formulations. Variables possibles (fournies par le moteur, jamais inventees) :
  {p} position   {n} nom du pilote   {k} nombre   {kp} "2 places"   {g} ecart dit ("6 dixiemes")
  {d} distance en metres   {s} "3 secondes"   {t} chrono dit ("2 10 5")   {delta} ecart de chrono dit
  {f} "3,2 litres"   {l} "3 tours"   {q} position d'un adversaire   {e} prenom de l'ingenieur
Une phrase qui commence par "~" est taquine : elle est evitee quand le pilote est frustre
ou enchaine les erreurs.
"""

EMOTION = {
    "greet_race": "complice", "greet_race_time": "complice", "greet_practice": "complice", "greet_quali": "complice",
    "start": "joie", "cold_tyres": "neutre", "first_lap": "neutre",
    "gain1": "joie", "gainN": "joie", "attempt_failed": "decu", "loss1": "decu", "lossN": "decu",
    "threat": "ferme", "threat_close": "ferme", "chase": "complice", "chase_close": "ferme", "escape": "neutre",
    "lap_time": "neutre", "pb": "joie", "exceptional": "joie", "fastest_overall": "joie", "slow_lap": "neutre",
    "pace_up": "joie", "pace_down": "neutre", "pos_same": "neutre", "pos_up": "joie", "pos_down": "neutre",
    "ahead_frag": "neutre", "behind_frag": "neutre", "laps_left": "neutre", "last_lap": "ferme", "mid_race": "neutre",
    "progress": "joie", "quali_lap": "neutre", "lap_invalid": "neutre", "tyres_hot": "neutre",
    "fuel_ok": "neutre", "fuel_tight": "ferme", "fuel_critical": "ferme", "pit_in": "neutre", "pit_out": "ferme",
    "yellow": "ferme", "blue": "ferme", "slow_ahead": "ferme", "other_crash": "surprise", "pileup": "ferme",
    "retire_other": "neutre", "crash_confirmed": "surprise", "crash_probable": "surprise", "spin": "surprise",
    "stop": "calme", "off": "neutre", "drop": "surprise", "traffic": "ferme", "clear": "calme", "recover_ok": "joie",
    "recover_loss": "calme", "recover_damage": "calme", "repeat_error": "calme", "finish_win": "joie",
    "finish_podium": "joie", "finish_top10": "joie", "finish_gain": "joie", "finish_loss": "decu", "finish_other": "neutre",
    "retire_self": "calme", "push": "ferme", "manage": "calme", "volume": "neutre", "mute": "neutre",
    "test_voice": "complice", "not_received": "neutre",
}

C = {
    # ------------------------------------------------------------------ accueil
    "greet_race": [
        "Radio check. P{p} sur la grille, {l} à faire. On y va.",
        "Salut champion. Départ P{p}, {l}. Concentration.",
        "P{p} au départ, {l}. Sprint court, pas de temps à perdre.",
        "Tu me reçois ? P{p}, {l}. On attaque proprement.",
        "On est prêts. P{p} sur la grille, {l} au programme.",
        "Ici ton ingé. P{p}, {l}. Premier virage propre et on construit.",
        "~P{p} sur la grille. Il y a du monde à doubler, ça tombe bien.",
        "{l}, départ P{p}. Les pneus d'abord, l'attaque ensuite.",
        "Bien installé ? P{p}, {l}. Je suis avec toi.",
        "Tout est vert de notre côté. P{p}, {l}.",
        "P{p} pour le départ, {l}. On vise mieux, calmement.",
        "Radio ok. {l}, tu pars P{p}. Respire, ça va bien se passer.",
    ],
    "greet_race_time": [
        "Radio check. P{p} sur la grille, {l} de course. On y va.",
        "Départ P{p}, {l} au chrono. Concentration.",
        "P{p} au départ, {l}. Gère le premier tour.",
        "Tu me reçois ? P{p}, {l}. Proprement.",
    ],
    "greet_practice": [
        "Radio check, essais libres. Prends tes repères.",
        "Séance d'essais. Fais monter les pneus, puis on pousse.",
        "Essais libres. Construis ton rythme tranquillement.",
        "On roule. Premiers tours pour sentir la voiture.",
        "Essais, on cherche le rythme, pas le chrono.",
        "Tu me reçois ? Essais libres, la piste est à toi.",
        "C'est parti pour les essais. Tours propres d'abord.",
        "Séance tranquille. Je te donne tes chronos au fil des tours.",
    ],
    "greet_quali": [
        "Qualif. Pneus en température, puis un tour propre.",
        "Radio check, qualifications. Un tour, tout dedans.",
        "Qualif. Prépare bien ton tour de lancement.",
        "On y est, qualif. Propre et précis.",
        "Qualifications. Pas de prise de risque inutile, juste du rythme.",
        "Tu me reçois ? Qualif, la grille se joue maintenant.",
        "Qualif. Respire, construis le tour secteur par secteur.",
        "C'est l'heure de la qualif. Je surveille les limites de piste.",
    ],
    # ------------------------------------------------------------------ depart / premier tour
    "start": [
        "C'est parti, on lâche rien !", "Feu vert, allez allez !", "Go go go !", "Lâche les chevaux !",
        "Bon départ, garde ta ligne !", "Allez, c'est parti, prudence au premier virage.",
        "Vas-y ! Tiens ta trajectoire.", "Départ ! Les yeux devant.", "On y va, propre au premier freinage.",
        "Go ! Pas de folie au premier virage.",
    ],
    "cold_tyres": [
        "Pneus encore froids, vas-y doucement dans les premiers virages.",
        "Attention, gommes froides. Fais-les monter.",
        "Les pneus ne sont pas en température, prudence.",
        "Pneus froids, freine un peu plus tôt pour l'instant.",
        "Grip limité au début, laisse chauffer.",
        "Gommes froides, pas de gros coups de volant.",
    ],
    # ------------------------------------------------------------------ positions
    "gain1": [
        "Joli dépassement ! P{p}, garde ta position.", "Propre ! P{p}, {n} est derrière.", "Et hop, P{p} ! Continue.",
        "Bien joué, P{p}. Ne lâche rien.", "Oui, ça passe ! P{p}.", "P{p} ! Referme bien la porte.",
        "Bien vu sur {n}. P{p}.", "Ça, c'est propre. P{p}, prochaine cible.", "Un de plus ! P{p}.",
        "Bonne manœuvre. P{p}, protège maintenant.", "Excellent ! P{p}, {n} va réagir, reste carré.",
        "~{n} n'a rien vu venir. P{p} !", "Magnifique ! P{p}.", "Et voilà, P{p}. Continue de pousser.",
        "Bien joué sur {n}, P{p}. Garde ton rythme.", "C'est fait, P{p}. Tête devant maintenant.",
        "Oui ! P{p}. Ne lui laisse pas l'aspiration.", "P{p}, bien négocié. On continue.",
        "~Merci {n}, au revoir. P{p}.", "Beau travail, P{p}. Respire et enchaîne.",
    ],
    "gainN": [
        "Énorme, {kp} d'un coup ! P{p}.", "Tu les enchaînes ! P{p}.", "Quel départ, plus {k} ! P{p}.",
        "{kp} de gagnées, P{p}. Continue comme ça.", "Ça remonte fort, P{p} !", "Plus {k}, P{p}. Superbe.",
        "Bien joué, {kp} dans la poche. P{p}.", "Ouh, plus {k} ! P{p}, garde la tête froide.",
        "P{p}, tu as gagné {kp}. Propre.", "~Tu fais le ménage ! P{p}.",
    ],
    "attempt_failed": [
        "Ah, dommage… {n} t'a repris la place. P{p}.", "Il a croisé, P{p}. Retente, mais mieux préparé.",
        "Raté de peu, P{p}. Prépare ta sortie de virage.", "{n} a répondu, P{p}. Patience, il va craquer.",
        "Pas cette fois. P{p}, reste dans ses roues.", "Il te repasse, P{p}. Construis le prochain coup.",
        "~Il ne voulait pas se laisser faire. P{p}, on y retourne.", "Dommage, P{p}. Tu as le rythme, recommence.",
    ],
    "loss1": [
        "{n} t'a pris une place, P{p}. Rattaque, mais proprement.", "~Aïe, P{p}. Tu t'es endormi ? On se réveille !",
        "P{p}, {n} est passé. Garde-le en ligne de mire.", "Il t'a eu, P{p}. Respire et relance.",
        "~Tu lui as ouvert la porte… P{p}. On se reprend !", "P{p}. Pas de panique, tu vas le récupérer.",
        "Ah, dommage… P{p}. Reste collé à {n}.", "{n} devant maintenant, P{p}. Il n'est pas loin.",
        "Perdu une place, P{p}. On ne lâche rien.", "P{p}. Analyse où il t'a pris et reviens.",
        "Il est passé, P{p}. Reste calme, profite de son aspiration.", "~Bon, {n} était pressé. P{p}, à toi de répondre.",
        "P{p}. Pas grave, la course n'est pas finie.", "{n} t'a doublé. P{p}, on se concentre sur la sortie.",
        "Une place de perdue, P{p}. Rythme, rythme.", "P{p}. Garde ton calme, il va falloir le travailler.",
    ],
    "lossN": [
        "Ouch, {kp} perdues. P{p}, on se remobilise.", "P{p}, ça pique… Allez, on remonte.",
        "{kp} envolées, P{p}. On serre les dents.", "Moins {k}, P{p}. Reset, et on repart.",
        "P{p}. Dur, mais il reste du temps.", "Tu as perdu {kp}, P{p}. Tête froide, rythme propre.",
        "Ah… P{p}. On reconstruit tour par tour.", "P{p}, moins {k}. Pas de précipitation.",
    ],
    "threat": [
        "{n} revient, {g} derrière. Ferme la porte.", "Attention, {n} dans tes rétros, {g}.",
        "{n} pousse fort, {g}. Défends.", "{n} à {g}, il te veut. Ne lui laisse rien.",
        "Pression derrière, {n} à {g}. Freinages propres.", "{n} remonte, {g}. Protège l'intérieur.",
        "{g} pour {n}. Reste sur ta ligne.", "Il arrive, {n} à {g}. Pas d'erreur maintenant.",
        "{n} grignote, {g}. Soigne tes sorties de virage.", "Défense ! {n} à {g}.",
        "{n} est plus rapide en ce moment, {g}. Couvre l'intérieur au freinage.", "{g} derrière, c'est {n}. Concentration.",
    ],
    "threat_close": [
        "{n} est dans ta boîte de vitesses ! Couvre.", "Il est collé, {n}. Ferme l'intérieur.",
        "{n} juste derrière, attention au freinage.", "Défends ! {n} est là.",
        "{n} est dans ton aileron. Pas de cadeau.", "Ça chauffe derrière, {n}. Trajectoire défensive.",
        "Attention, {n} tente un truc. Reste ferme.", "{n} à touche-touche. Garde ta ligne.",
    ],
    "chase": [
        "{n} à {g} devant, va le chercher !", "Tu reviens sur {n}, {g}. Il est dans ta poche.",
        "{n} à {g}. Prépare ton coup.", "Plus que {g} sur {n}. Attaque !",
        "{g} sur {n}, tu es plus rapide. Continue.", "Tu fonds sur {n}, {g}.",
        "{n} en ligne de mire, {g}.", "{g} devant, c'est {n}. Il souffre.",
        "Tu lui reprends du temps, {n} à {g}.", "Encore un effort, {n} à {g}.",
        "{n} à {g}. Aspiration au prochain droit.", "C'est ton tour, {n} à {g}. Va le chercher.",
    ],
    "chase_close": [
        "{n} est juste là. Prépare l'intérieur.", "Tu es dans ses roues, {n}. Tente au freinage.",
        "Collé à {n}. Sors fort et attaque.", "{n} à portée. Le dépassement est pour bientôt.",
        "Tu y es, {n} est à toi.", "Mets-lui la pression, {n} va faillir.",
        "Dans l'aspiration de {n}. C'est le moment.", "{n} juste devant. Patience, puis frappe.",
    ],
    "escape": [
        "{n} s'échappe, {g} devant. Accroche-toi.", "{n} creuse, {g}. Reste dans le rythme.",
        "{n} prend le large, {g}. Concentre-toi sur tes tours.", "{g} pour {n}, il est plus rapide pour l'instant.",
        "{n} s'en va, {g}. Pas de surpilotage.", "Ça s'étire avec {n}, {g}. Garde un rythme propre.",
        "{n} à {g}, il pousse. On se concentre sur derrière.", "{n} s'éloigne, {g}. Tours propres, ça reviendra.",
    ],
    # ------------------------------------------------------------------ chronos et rythme
    "lap_time": ["{t}.", "Tour en {t}.", "Chrono : {t}.", "{t} ce tour.", "Tu signes {t}.", "{t}, c'est noté."],
    "pb": [
        "Meilleur tour, {t} !", "Ouh, {t}, ton meilleur !", "Record perso, {t}. Superbe.", "{t}, meilleur tour !",
        "Bien joué, {t}, ton plus rapide.", "Nouveau meilleur, {t}.", "Ça pousse ! {t}, ton meilleur.",
        "{t}, tu progresses. Meilleur tour.", "Oui ! {t}, meilleur chrono.", "Plus rapide que jamais, {t}.",
        "Excellent, {t}. Garde cette référence.", "{t}, c'est ton tour de référence.",
    ],
    "exceptional": [
        "Énorme tour, {t}, {delta} plus vite !", "Ouh ! {t}, tu gagnes {delta}. Quel tour !",
        "{t}, {delta} de mieux. Magnifique.", "Tour exceptionnel, {t}. Plus {delta} !",
        "Là, tu as tout mis. {t}, {delta} de gagné.", "{t} ! {delta} d'un coup, superbe.",
        "Incroyable tour, {t}. Continue sur cette base.", "{t}, {delta} plus rapide. C'est du très haut niveau.",
    ],
    "fastest_overall": [
        "Meilleur tour en piste, {t} ! Personne ne fait mieux.", "{t}, tu es le plus rapide en piste !",
        "Plus rapide de tout le plateau, {t}.", "Record de la course, {t}. Bravo.",
        "{t}, meilleur tour de la course !", "Personne ne tourne comme toi, {t}.",
    ],
    "slow_lap": [
        "Tour plus lent de {delta}, reste propre.", "{delta} perdu ce tour. Ça arrive, on se recale.",
        "Petit tour, moins {delta}. Retrouve ta référence.", "{delta} de moins bien. Concentre-toi sur les sorties.",
        "Tour compliqué, {delta}. On reprend le rythme.", "Moins {delta}. Rien de grave, relance.",
        "~{delta} de perdu, tu faisais du tourisme ?", "{delta} perdu. Respire et on y retourne.",
    ],
    "pace_up": [
        "Tu accélères, {delta} gagné sur le tour précédent.", "Le rythme monte, plus {delta}.",
        "Mieux, {delta} plus rapide.", "Bonne progression, {delta} de gagné.", "{delta} de mieux, continue.",
        "C'est plus fort, {delta}.",
    ],
    "pace_down": [
        "Rythme en baisse, {delta}.", "Tu perds {delta} sur le tour précédent.", "{delta} de moins, reste concentré.",
        "Un peu moins vite, {delta}. Trajectoires propres.", "Moins {delta}. Pneus ou trafic ? Reste calme.",
        "{delta} plus lent. On se recentre.",
    ],
    "pos_same": ["P{p}.", "Toujours P{p}.", "P{p}, stable.", "Tu tiens P{p}.", "On reste P{p}.", "P{p}, rien ne bouge.",
                 "Position P{p}.", "Tu es toujours P{p}.", "P{p}, on garde.", "Statu quo, P{p}.", "P{p} confirmé.",
                 "Rien de neuf, P{p}."],
    "pos_up": ["P{p} maintenant.", "Tu es remonté P{p}.", "P{p}, ça progresse.", "Nouvelle position, P{p}."],
    "pos_down": ["P{p}.", "Tu es P{p}.", "P{p} pour l'instant.", "P{p}, on va récupérer ça."],
    "ahead_frag": ["{n} à {g}.", "{n} devant à {g}.", "Devant, {n}, {g}.", "{g} sur {n}.", "Cible : {n}, {g}."],
    "behind_frag": ["{n} à {g} derrière.", "Derrière, {n}, {g}.", "{n} suit à {g}.", "{g} d'avance sur {n}."],
    "laps_left": ["Encore {l}.", "Plus que {l}.", "{l} à faire.", "Il reste {l}.", "{l} restants."],
    "last_lap": [
        "Dernier tour ! Tout donner.", "Dernier tour, on finit fort !", "Dernier tour, concentration maximale !",
        "C'est le dernier, mets tout !", "Dernier tour. Propre et rapide.", "Last lap ! Tout dedans.",
        "Dernier tour, pas d'erreur maintenant.", "Allez, dernier tour, ramène-la !",
        "Dernier tour. Tu vas chercher quoi ?", "Dernier tour, tout pour toi.",
        "Ultime tour. Les freinages, rien d'autre.", "Dernier tour ! Je veux voir ce que tu as.",
    ],
    "mid_race": [
        "Mi-course, P{p}. Le rythme est bon.", "On est à mi-course, P{p}. Continue.",
        "Mi-parcours, P{p}. Reste concentré.", "Moitié de course, P{p}. Le plus dur reste à faire.",
        "Mi-course, P{p}. Gère tes pneus.", "On est à la moitié, P{p}. Tu peux encore gagner des places.",
    ],
    "progress": [
        "Plus {k} depuis le départ, P{p}. Belle remontée.", "Tu as gagné {kp} depuis le départ. P{p}.",
        "Superbe remontée, P{p}, plus {k}.", "P{p}, plus {k} sur la course. Continue.",
        "Belle progression, P{p}.", "Tu remontes, P{p}, plus {k} au total.",
        "~P{p}, plus {k}. Tu vas finir par me faire sourire.", "Plus {k}, P{p}. C'est une vraie course.",
    ],
    "quali_lap": [
        "{t}, P{p} provisoire.", "Tour en {t}, tu es P{p}.", "{t}, ça te place P{p}.", "P{p} avec {t}.",
        "{t}. P{p} pour l'instant.", "Chrono {t}, P{p}.", "{t}, P{p}. On peut aller plus vite.",
        "{t} et P{p}. Bien.",
    ],
    "lap_invalid": [
        "Tour invalidé, limites de piste.", "Attention, tour annulé.", "Ce tour ne compte pas, limites de piste.",
        "Tour invalidé. Reste dans les lignes.", "Chrono annulé, quatre roues dehors.",
        "Tour non valide, attention aux vibreurs.", "~Tour invalidé. La piste, c'est entre les lignes blanches.",
        "Annulé, limites de piste. Prochain tour propre.",
    ],
    "tyres_hot": [
        "Pneus chauds, calme un peu sur les glisses.", "Les gommes surchauffent, roule plus propre.",
        "Températures pneus élevées, évite de les faire glisser.", "Pneus très chauds, préserve-les un tour.",
        "Tes pneus souffrent, sois plus doux en entrée de virage.", "Surchauffe pneus, moins de patinage en sortie.",
        "Attention à la température des pneus.", "Gommes chaudes, gère les sorties de virage.",
    ],
    # ------------------------------------------------------------------ carburant et stands
    "fuel_ok": [
        "Carburant OK jusqu'à l'arrivée.", "Côté essence, pas de souci.", "Carburant bon, tu peux attaquer.",
        "Essence suffisante, concentre-toi sur la course.", "Le carburant tient, aucun problème.",
        "Niveau carburant OK.",
    ],
    "fuel_tight": [
        "Carburant juste, {f}. Économise un peu.", "Attention, {f}, ça va être serré.",
        "{f} restants, lève le pied en bout de ligne droite.", "Essence limite, {f}. Gère.",
        "{f}, il faut économiser dès maintenant.", "Carburant tendu, {f}. Lève un peu avant les freinages.",
        "On est juste, {f}. Rapport plus long si possible.", "{f}. Économie de carburant, s'il te plaît.",
    ],
    "fuel_critical": [
        "Carburant critique, {f} ! Économise fort.", "Alerte essence, {f}. Lève le pied.",
        "{f} seulement, tu ne finiras pas à ce rythme.", "Critique, {f}. Économie maximale.",
        "Attention, panne sèche possible, {f}.", "{f}, il faut absolument économiser.",
        "Plus que {f}, lift and coast partout.", "Essence très basse, {f}. Gère chaque mètre.",
    ],
    "pit_in": [
        "Entrée des stands, limiteur.", "Box, box. Attention à la vitesse dans la voie.",
        "Tu rentres, limiteur enclenché ?", "Voie des stands, doucement.", "Entrée stand, respecte la limite.",
        "Bien reçu, tu rentres. Limiteur.", "Stands. Calme et précis.", "Dans la voie des stands, attention.",
    ],
    "pit_out": [
        "Sortie des stands, attention au trafic.", "Tu ressors, pneus froids, prudence.",
        "Sortie stand, regarde la ligne blanche.", "Retour en piste, attention aux voitures qui arrivent.",
        "Tu es dehors. Pneus froids, deux virages prudents.", "Sortie des stands, on repart.",
        "En piste. Fais monter les pneus.", "Sortie, attention à la trajectoire des autres.",
    ],
    # ------------------------------------------------------------------ trafic, drapeaux, autres
    "yellow": [
        "Drapeau jaune, prudence.", "Jaune ! Lève le pied.", "Drapeau jaune, pas de dépassement.",
        "Attention, jaune.", "Jaune dans le secteur, prudence.", "Drapeau jaune, ralentis.",
        "Jaune, garde de la marge.", "Prudence, drapeau jaune.",
    ],
    "blue": [
        "Drapeau bleu, laisse passer.", "Bleu ! Facilite le passage.", "Drapeau bleu, garde ta ligne.",
        "Voiture plus rapide derrière, drapeau bleu.", "Bleu, laisse-le passer proprement.",
        "Drapeau bleu, ne perds pas de temps.", "Bleu, prévisible et sur ta ligne.", "Attention, bleu.",
    ],
    "slow_ahead": [
        "Attention, voiture arrêtée devant, {d} mètres !", "Danger devant, {d} mètres, voiture lente !",
        "Ralentis ! Voiture lente à {d} mètres.", "Attention, quelqu'un est arrêté, {d} mètres !",
        "Voiture au ralenti devant, {d} mètres. Prudence !", "Danger, {d} mètres, voiture lente.",
        "Lève ! Voiture arrêtée à {d} mètres.", "Attention, {d} mètres, voiture en difficulté.",
        "Obstacle à {d} mètres, garde de la marge.", "Prudence, voiture lente dans {d} mètres.",
    ],
    "other_crash": [
        "{n} en difficulté, P{q}. Prudence.", "Ouh, {n} s'est arrêté, P{q}.", "{n} est en panne ou au tas, P{q}.",
        "Incident pour {n}, P{q}.", "{n} est arrêté en piste, P{q}.", "Souci pour {n}, P{q}. Reste vigilant.",
        "{n} s'arrête, il était P{q}.", "Gros problème pour {n}, P{q}.", "{n} immobilisé, P{q}.",
        "Ça bouge devant, {n} est arrêté.",
    ],
    "pileup": [
        "Plusieurs voitures à l'arrêt, prudence maximale !", "Carambolage, plusieurs voitures arrêtées !",
        "Attention, gros incident avec plusieurs voitures.", "Plusieurs voitures immobilisées, lève le pied !",
        "Prudence, il y a du monde à l'arrêt.", "Incident multiple en piste, garde de la marge.",
    ],
    "retire_other": [
        "{n} semble abandonner.", "C'est fini pour {n}, on dirait.", "{n} ne repart pas.",
        "{n} est immobilisé depuis longtemps.", "{n} abandonne, apparemment.", "{n} est toujours arrêté.",
        "Plus de nouvelles de {n}, il est arrêté.", "{n} n'a pas l'air de repartir.",
    ],
    # ------------------------------------------------------------------ incidents du pilote
    "crash_confirmed": [
        "Ouh ! Contact. Tu es entier ?", "Aïe ! Choc, dégâts sur la voiture. Ça va ?",
        "Contact confirmé, des dégâts. Tout va bien ?", "Ouch ! Tu as touché. Respire.",
        "Aïe aïe ! Choc. Dis-moi si ça va.", "Contact ! Des dégâts. Reste calme.",
        "Ouh, ça a cogné. Tu es ok ?", "Choc ! On évalue après, d'abord respire.",
        "~Tu t'es mis au tas ? Tout va bien ?", "Aïe ! Dégâts sur la voiture. On gère.",
        "Contact, ça a laissé des traces. Ça va ?", "Ouh là ! Choc. Calme, on repart.",
    ],
    "crash_probable": [
        "Ouh ! Gros ralentissement, tout va bien ?", "Aïe, ça a secoué. Ça va ?",
        "Problème ? Tu as perdu beaucoup de vitesse.", "Ça va ? Gros freinage ou contact ?",
        "Ouh ! Tu es ok ?", "Souci ? Tu ralentis fort.", "Qu'est-ce qui se passe ? Tout va bien ?",
        "Aïe ! Dis-moi si ça va.", "Ça a bougé, tu es entier ?", "Gros coup de frein ou contact ? Ça va ?",
    ],
    "spin": [
        "Tête-à-queue ! Respire, on repart.", "Ouh, ça a tourné ! Calme, repars proprement.",
        "Petite toupie… Ça va ?", "Tête-à-queue. Embrayage, et on repart doucement.",
        "Ça a tourné. Pas de panique.", "Ouh ! Tête-à-queue. Respire.", "~Joli tour sur toi-même. Ça va ?",
        "Tu as tourné. Calme, regarde le trafic.", "Tête-à-queue ! Ne repars pas à l'aveugle.",
        "Ça a décroché. On se reprend.", "Spin. Tranquille, on relance.", "Ouh ! Perte d'arrière. Ça va ?",
    ],
    "stop": [
        "Tu es arrêté ? Ça va ? Reprends calmement.", "Souci ? Respire et repars tranquille.",
        "Tu es immobilisé. Dis-moi si ça va.", "À l'arrêt ? Prends ton temps pour repartir.",
        "Tu t'es arrêté. Calme, d'abord le trafic.", "Ça va ? Tu ne bouges plus.",
        "Arrêt en piste. On repart quand c'est sûr.", "Tu es arrêté. Respire, je regarde derrière.",
        "Immobile ? Tout va bien ?", "Pas de souci, on repart proprement.",
    ],
    "off": [
        "Petite excursion, attention aux limites.", "Hors piste ! Reviens proprement.",
        "Tu as mis les roues dehors, prudence.", "Sortie large, attention en revenant.",
        "Excursion. Reviens sur la piste sans précipitation.", "Hors piste. Attention au trafic en revenant.",
        "~Un petit tour dans l'herbe ? Reviens.", "Roues dehors. Reprends ta trajectoire.",
        "Attention aux limites de piste.", "Large ! Reste dans les lignes.",
    ],
    "drop": [
        "Ouh ! Tu as perdu {kp}, P{p}. Ça va ?", "Problème ? Moins {k}, P{p}.", "Qu'est-ce qui se passe ? P{p}, moins {k}.",
        "Ça va ? Tu chutes à P{p}.", "Souci ? Tu as perdu {kp}.", "Aïe, P{p}, moins {k}. Tout va bien ?",
        "Tu recules à P{p}. Dis-moi ce qui se passe.", "Moins {k} d'un coup, P{p}. Ça va ?",
    ],
    "traffic": [
        "Attends ! {n} arrive dans {s}.", "Reste hors trajectoire, {n} dans {s}.", "Pas encore ! {n} dans {s}.",
        "Attention, {n} arrive, {s}.", "Attends {n}, {s}.", "{n} dans {s}, ne bouge pas.",
        "Laisse passer {n}, {s}.", "Trafic ! {n} dans {s}.", "Ne repars pas, {n} arrive, {s}.",
        "Patiente, {n} dans {s}.",
    ],
    "clear": [
        "C'est dégagé, repars.", "Voie libre, go.", "Personne derrière, tu peux repartir.",
        "Libre derrière, vas-y.", "C'est clair, repars.", "Dégagé, en douceur.", "Go, personne ne vient.",
        "Feu vert de mon côté, repars.", "Rien derrière, tu peux y aller.", "C'est bon, repars proprement.",
    ],
    "recover_ok": [
        "Belle récupération ! Toujours P{p}.", "Ouf, rien de perdu, P{p}.", "Bien rattrapé, P{p}. On continue.",
        "Bonne réaction, P{p}.", "Sauvé ! P{p}, on repart.", "Belle récupération. P{p}, rien de cassé côté position.",
        "Tu as bien géré, P{p}.", "Ouf ! P{p}, on reprend le rythme.", "Rattrapé, P{p}. Respire et relance.",
        "P{p}, tout est sous contrôle.",
    ],
    "recover_loss": [
        "Tu repars P{p}. On reconstruit.", "P{p}. La course est longue, on remonte.", "On repart P{p}, tête froide.",
        "P{p}, moins {k}. On efface et on relance.", "Repartis P{p}. Calme, le rythme reviendra.",
        "P{p} maintenant. On va rechercher ces places.", "Tu as perdu {kp}, P{p}. Pas de précipitation.",
        "P{p}. Respire, et un tour propre pour commencer.", "On est P{p}. Reconstruis ta confiance.",
        "P{p}. C'est dur, mais tu as le rythme pour remonter.", "Repars P{p}. Un virage à la fois.",
        "P{p}, moins {k}. On retourne au travail.",
    ],
    "recover_damage": [
        "La voiture a des dégâts, ménage-la.", "Dégâts sur la voiture, attention au comportement.",
        "Voiture touchée, adapte tes freinages.", "Des dégâts, la voiture peut tirer d'un côté.",
        "Dégâts confirmés, sois prudent.", "Voiture abîmée, on gère jusqu'au bout.",
    ],
    "repeat_error": [
        "Deuxième alerte. Calme, on ralentit un peu le rythme.", "Encore un souci. Respire, on reconstruit.",
        "Ça fait deux. On revient à des tours propres.", "Stop aux risques, on assure.",
        "Calme-toi. Tours propres, le rythme reviendra.", "On se pose. Moins d'attaque, plus de précision.",
        "Encore une fois… On fait le reset, tranquille.", "Pas de frustration. Un tour propre, juste un.",
    ],
    # ------------------------------------------------------------------ arrivee
    "finish_win": [
        "Victoire ! Énorme, bravo !", "Oui ! Tu gagnes ! Magnifique.", "P1 ! Quelle course, bravo !",
        "Victoire ! Tu as été parfait.", "Tu l'as fait ! P1 !", "C'est gagné ! Bravo champion.",
        "Premier ! Superbe course.", "Victoire, tu peux être fier.",
    ],
    "finish_podium": [
        "Podium ! P{p}, bravo.", "P{p}, sur le podium ! Superbe.", "Podium, P{p}. Belle course.",
        "Bravo, P{p} et le podium.", "P{p} ! Tu montes sur la boîte.", "Podium mérité, P{p}.",
        "P{p}, quel résultat !", "Sur le podium, P{p}. Bien joué.",
    ],
    "finish_top10": [
        "Drapeau à damier, P{p}. Bonne course.", "P{p} à l'arrivée. Solide.", "Terminé, P{p}. Bien joué.",
        "Arrivée P{p}. Il y a de bonnes choses.", "P{p}, c'est propre.", "Fin de course, P{p}. Bon travail.",
        "P{p} au drapeau. On débriefe ça.", "Damier, P{p}. Correct.",
    ],
    "finish_gain": [
        "Damier ! P{p}, plus {k}. Belle remontée.", "P{p} à l'arrivée, {kp} de gagnées. Bravo.",
        "Arrivée P{p}, plus {k}. Super course.", "P{p}, tu as gagné {kp}. Bien joué.",
        "Remontée réussie, P{p}.", "Plus {k} et P{p}. Excellent.", "Superbe course, P{p}, plus {k}.",
        "P{p}, {kp} gagnées. On prend.",
    ],
    "finish_loss": [
        "Damier, P{p}. Course difficile.", "P{p} à l'arrivée. On analysera.", "Terminé P{p}, moins {k}. On apprend.",
        "P{p}. Pas la course qu'on voulait, mais tu as fini.", "Arrivée P{p}. On repartira plus fort.",
        "P{p}, moins {k}. Courage, la prochaine sera meilleure.", "Drapeau, P{p}. On garde le positif.",
        "P{p}. Difficile, mais tu as terminé.",
    ],
    "finish_other": [
        "Drapeau à damier, P{p}.", "C'est fini, P{p}.", "Arrivée, P{p}.", "Damier. P{p}.", "Fin de course, P{p}.",
        "P{p} au drapeau.",
    ],
    "retire_self": [
        "Dommage… On rentre, ce n'est que partie remise.", "Ah… Abandon. On analysera ça ensemble.",
        "C'est fini pour aujourd'hui. Tu as tout donné.", "Dommage. On reviendra plus fort.",
        "Abandon. Ne t'en veux pas, ça arrive.", "Ah, c'est dur… On en tire les leçons.",
        "On s'arrête là. Respire, on débriefe après.", "Course terminée pour nous. La prochaine sera la bonne.",
    ],
    # ------------------------------------------------------------------ strategie (sprint)
    "push": [
        "Mode attaque, tout le reste est sous contrôle.", "Push now, c'est le moment.", "Tu peux attaquer, tout est OK.",
        "Feu vert pour pousser.", "On y va, attaque.", "C'est le moment de mettre la pression.",
    ],
    "manage": [
        "Écarts confortables, gère.", "Personne ne te menace, roule propre.", "Tranquille, on gère l'écart.",
        "Rythme régulier, c'est parfait.", "Tu es seul, concentre-toi sur la précision.", "On assure, pas de risque.",
    ],
    # ------------------------------------------------------------------ radio / systeme
    "volume": ["C'est mieux comme ça ?", "Volume réglé.", "Ça te va ?", "Ok, réglé.", "Tu m'entends mieux ?"],
    "mute": ["Ok, silence radio.", "Reçu, je me tais.", "Silence radio. Je reste là si besoin."],
    "test_voice": ["Radio check, ici {e}. Tu me reçois cinq sur cinq ?", "Test radio, {e} à l'écoute. Tu m'entends bien ?",
                   "Ici {e}, test voix. Un, deux, un, deux."],
    "not_received": ["Je ne t'ai pas reçu, répète ?", "Radio coupée, tu peux répéter ?", "Pas compris, répète ?",
                     "Message pas reçu, encore une fois ?"],
}

# Expressions de style pour inspirer les reponses libres de l'IA (jamais lues telles quelles).
STYLE = {
    "acquittements": ["Reçu.", "Copié.", "Bien reçu.", "Compris.", "Ok, noté.", "C'est noté."],
    "transitions": ["Je termine sur {sujet}, puis je réponds.", "Pour revenir à {sujet} :", "Côté écarts :",
                    "Autre chose :", "Sur ta question :", "Point rapide :", "Et pour ta question :"],
    "soutien_frustration": ["Respire, on reset.", "Oublie ce tour, le prochain compte.", "Calme, tu vaux mieux que ça.",
                            "On ne lâche rien, un virage à la fois.", "C'est frustrant, mais tu as le rythme."],
    "emblematiques": ["Push now.", "Mode attaque.", "Lift and coast.", "Tête froide.", "On garde ça.",
                      "Tu es le plus rapide en piste.", "Last lap, tout dedans."],
    "spontanees": ["Ouh !", "Bien joué !", "Ah, dommage…", "Belle récupération !", "Oui, ça passe !", "Aïe !",
                   "Allez !", "Magnifique !"],
}


# ------------------------------------------------------------------ fusion avec la seconde partie + metadonnees
import jona_phrases_plus as _P

C.update(_P.C)
EMOTION.update(_P.EMOTION)

_GROUPS = [
    (("greet", "start", "cold_tyres"), ("depart", "informer", "faible", "debut de session")),
    (("gain", "attempt", "loss", "progress", "pos_"), ("position", "reagir", "moyenne", "course")),
    (("threat", "chase", "escape", "ahead", "behind"), ("ecart", "consigne", "moyenne", "course")),
    (("lap_", "pb", "exceptional", "fastest", "slow_lap", "pace", "laps_left", "last_lap", "mid_race", "quali", "lap_invalid"),
     ("chrono", "informer", "faible", "course")),
    (("tyres_hot", "fuel", "pit_"), ("voiture", "consigne", "moyenne", "course")),
    (("yellow", "blue", "slow_ahead", "other_crash", "pileup", "retire_other"), ("trafic", "alerter", "haute", "course")),
    (("crash", "spin", "stop", "off", "drop", "traffic", "clear", "recover", "repeat_error"), ("incident", "reagir", "haute", "course")),
    (("finish", "retire_self"), ("arrivee", "conclure", "moyenne", "fin de course")),
    (("push", "manage"), ("strategie", "consigne", "faible", "course")),
]


def _meta(cat):
    for prefixes, meta in _GROUPS:
        if cat.startswith(prefixes):
            return meta
    return ("systeme", "informer", "faible", "radio")


META = {cat: _meta(cat) for cat in C}
META.update(_P.META)
