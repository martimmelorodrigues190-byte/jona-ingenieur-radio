# Ingénieur radio pour Assetto Corsa

## Démarrer
Double-clique sur **« Radio Course AC »** (Bureau). La fenêtre de l'ingénieur s'ouvre et lance Content Manager si l'option est cochée. **Fermer la fenêtre arrête l'ingénieur.**
L'app AC « SimulatorController » (`assettocorsa\apps\python`) doit rester activée : elle fournit toutes les voitures, et pour la tienne la vie du moteur, les suspensions et le gonflage des pneus.

## La fenêtre
- **Profil** : prénom de l'ingénieur et contexte personnel (sauvegardés dans `Jona\profil.json`, utilisés dans toutes les réponses).
- **Voix** :
  - Volume (effet immédiat) ; Amplification de 0 à +6 dB, avec limiteur, car au-delà ce ne serait que de la distorsion ;
  - Vitesse d'élocution (paramètre natif du moteur vocal, sans accélérer d'enregistrement ni changer la hauteur) ;
  - Muet, Tester la voix (même circuit qu'en course).
  - Le débit s'adapte au message : urgent plus vif, consigne soutenue, explication plus posée.
- **Plan d'arrêt** : ce que l'ingénieur prépare (carburant à ajouter, pneus, réparations), modifiable. « Appliquer mon plan » le fixe, et il ne le recalcule plus tant que tu ne cliques pas sur « Laisser l'ingénieur recalculer ». Le résultat vérifié du dernier arrêt s'affiche dessous.
- **Onglets** : Radio (délais mesurés, dont « bouton relâché → voix » pour tes questions), Analyses internes (conclusions des agents, décisions du coordinateur, carburant), Voiture et données (état, éléments touchés, conséquences, disponibilité de chaque donnée), Musique (Spotify).
- **Barre du bas** : état du micro et de Spotify, toujours visibles.

## Lui parler (bouton 4)
- Il se tait immédiatement, t'écoute (bip), puis répond. Une question urgente passe tout de suite.
- **Temps de réponse** : environ 2,4 s entre le relâchement du bouton et le début de sa voix (mesuré avec OpenAI : 2,1 à 2,9 s). L'ancienne méthode mettait environ 6 s. Comment c'est obtenu :
  - les connexions s'ouvrent pendant que tu parles ;
  - une transcription rapide permet de répondre tout de suite, et la transcription précise la vérifie en parallèle. Si elles ne disent pas la même chose, il reprend avant de parler. Les commandes (stand, volume, silence) utilisent toujours la précise ;
  - il commence à parler dès que sa première phrase est écrite ; la suite s'écrit et se synthétise pendant qu'il parle ;
  - il prend le modèle le plus rigoureux qui tient dans les 2 s visées, d'après les délais mesurés en direct ;
  - si un serveur traîne, la même demande repart sur une deuxième connexion et la plus rapide gagne.
- Sa première phrase donne l'essentiel. En urgence, il donne d'abord la consigne de sécurité.
- Plaintes (« il a pilé », « il m'a fermé la porte », « plus de puissance », « la voiture ne tourne plus ») : il répond avec les mesures des 8 dernières secondes et dit ce qu'elles ne permettent pas de conclure. Il ne valide pas ta version automatiquement.
- **Stands par la voix** : « prépare un arrêt », « mets 20 litres », « change les pneus », « pas de pneus », « répare la suspension », « répare tout sauf le moteur », « annule l'arrêt ».
- Volume de sa voix : « parle plus fort » / « baisse le volume ».
- **Silence, en trois niveaux** (les appels au box passent toujours) :
  - « parle moins » : plus de commentaires sur les écarts ni les positions ; la stratégie, les stands et la sécurité restent ;
  - « tais-toi », « silence » : l'essentiel seulement (stands, carburant, danger, drapeaux, dernier tour) ;
  - « silence total » : la sécurité et l'appel au box, rien d'autre ;
  - « tu peux reparler » : radio normale.
- **Ignorer un type d'alerte** : « ignore les positions », « ne prends pas en compte les écarts », « arrête de me parler des voitures lentes », « arrête de me demander comment je me sens », « plus de bilans ». Sujets possibles : positions, écarts, estimations de puissance et de direction, voitures lentes, températures des pneus, économies, temps restant, propositions de musique, propositions de stratégie, arrêts des adversaires, bilans, rappels pour boire, questions, suivis. Pour les remettre : « reparle-moi des positions ».
- **Ton plan d'arrêts** :
  - dis-le comme tu veux, même avec une question à la fin : « je m'arrêterai aux tours 25, 50 et 75, pneus médiums, plus 80 à 86 litres. Tu as ça en mémoire ? » ;
  - il le confirme et vérifie que ton carburant tient jusqu'à chaque arrêt. Sinon il le dit, et avance l'arrêt si besoin ;
  - il t'appelle 2 tours avant puis au tour de l'arrêt avec le menu, puis vérifie après chaque passage ;
  - « finalement plutôt au tour 27 » décale le prochain arrêt, « je rentre ce tour » arrête au tour en cours, « annule mon plan » l'efface.
- **Rappels** : « rappelle-moi au tour 40 de vérifier les pressions », « dans 10 tours », « dans 15 minutes ».
- **Abandonner** : « j'abandonne », « je dois abandonner », « c'est fini pour moi », « je rentre au garage ».
  - Comme un vrai ingénieur, il vérifie d'abord : ce que montre la voiture, ta place, ce qu'il reste. Si la voiture va bien, il te demande si tu es sûr (et si c'est toi qui ne te sens pas bien, il l'accepte sans discuter). Si elle est réparable, il te propose de rentrer réparer. Redis « j'abandonne » et c'est acté ;
  - voiture hors d'usage : il accepte tout de suite ;
  - « est-ce que je dois abandonner ? » : il te donne son évaluation, c'est toi qui décides ;
  - « finalement je continue » : il reprend tout le suivi.
- **Ce qu'il dit, il le fait** : il ne promet que ce qu'il applique vraiment (silence, sujets ignorés, plan, rappels). Si ta demande n'est pas une de ces consignes, il te dit la phrase qui l'enregistre.
- **Mémoire de la journée** : tout ce que tu lui dis est gardé sur le disque (`Jona\memoire_du_jour.json`), même si tu fermes ou relances Jona :
  - tes consignes (silence, alertes coupées), ton plan d'arrêts avec les arrêts déjà faits, tes rappels, tes phrases et ses 6 dernières réponses ;
  - à chaque question, l'IA reçoit en priorité ce que tu lui as demandé de retenir (« c'est un bug de la carte », « n'oublie pas… »), même s'il y a 4 h, puis le fil récent, puis tout ce que tu as affirmé (« je suis en médiums »). Chaque phrase est datée (session, tour, il y a combien de temps). La taille reste limitée pour ne pas ralentir ses réponses ;
  - après un redémarrage, il le dit en une phrase : « Je me souviens de ce que tu m'as dit aujourd'hui : silence, l'essentiel seulement ; alertes coupées : changements de position ; 1 rappel en attente. » ;
  - sur un autre circuit ou avec une autre voiture, ton plan d'arrêts et tes rappels d'avant sont effacés, tes autres consignes restent ;
  - remise à zéro automatique après 12 h sans utiliser Jona (une course de nuit reste entière), ou à la voix : « efface ta mémoire » ;
  - les mesures par circuit (conso, perte au stand, freinages, qualif, secteur faible, dernière course) sont gardées à part, sans limite de temps.
- **Phrase coupée** : si le bouton coupe ta phrase (« Monte le son de » … « la musique »), il attend la suite 8 s et recolle les deux morceaux.

## Musique (Spotify)
**Mise en place, une seule fois.** Spotify exige un compte **Premium** : depuis 2026, c'est obligatoire pour toute application personnelle.
1. Ouvre le tableau de bord Spotify (bouton « Ouvrir le tableau de bord » de l'onglet Musique), connecte-toi avec ton compte Spotify et accepte les conditions développeur.
2. Clique sur « Create app » :
   - nom : Jona ;
   - Redirect URI, à recopier exactement : `http://127.0.0.1:8898/callback` ;
   - coche « Web API », puis enregistre.
3. Copie le **Client ID**. Le « Client secret » est inutile : Jona n'en a pas besoin.
4. Dans l'onglet Musique, colle le Client ID, clique sur « Connecter Spotify », puis accepte dans la page Spotify qui s'ouvre.

Ensuite :
- **Jeton de connexion** : il est chiffré par Windows dans `Jona\spotify_jeton.bin` et ne fonctionne que dans ta session. Il n'est jamais affiché ni enregistré dans les journaux. « Déconnecter Spotify » le supprime.
- **Appareil** :
  - par défaut, c'est ton PC, pour écouter dans ton casque. L'application Spotify doit être ouverte sur le PC ;
  - tu peux choisir un autre appareil dans la liste « Appareil » ; ton choix est conservé après redémarrage.

**À la voix (bouton 4)**
- **Lancer** : « Mets de la musique » ou « Lance Spotify ». Il te propose tes playlists réelles par groupes de trois (« Tu veux Racing, Rock ou Chill ? »).
- **Choisir** :
  - réponds par le nom, même approximatif (« chill »), ou par sa place (« la deuxième ») ;
  - « les suivantes » ou « une autre » donne d'autres playlists, « annule » arrête le choix ;
  - « Mets ma playlist Racing » lance directement une playlist. Si la transcription perd ou déforme le « mets » (« Ma playlist Racing »), ça marche quand même quand le nom ressemble nettement à une de tes playlists.
  - « Mets la playlist », sans nom : il te demande laquelle.
  - Si plusieurs playlists correspondent, il demande une précision courte (« Rock Classics ou Rock FR ? », « la tienne ou celle de Spotify ? »).
  - Le choix reste ouvert pendant 2 minutes, même si tu poses une question de course entre-temps.
- **Titres likés** : « mes titres likés » ou « ma playlist de favoris » lance ta collection Titres likés (les 150 plus récents). Si une de tes playlists porte ce nom, c'est elle qui est lancée.
  - Il faut une autorisation de plus, une seule fois : clique de nouveau sur « Connecter Spotify » et accepte. Ta connexion actuelle continue de marcher en attendant ; sans cette autorisation, Jona te dit simplement de le faire.
- **Numéros** : « ma playlist numéro 19 » et « ma playlist n° 19 » trouvent la même playlist.
- **Pendant la lecture** :
  - « Pause musique » ;
  - reprise : « reprends la musique », « reprends ma musique », « reprends », « remets la lecture sur ma playlist actuelle » ;
  - « morceau suivant », « musique suivante », « suivant s'il te plaît », « passe au suivant », « morceau précédent » ;
  - « c'est quoi ce morceau ? ».
  - Redemander la playlist qui joue déjà ne la relance pas depuis le début : il dit qu'elle tourne déjà.
- **Volume de la musique** : c'est toi qui le décides, Jona ne le change jamais tout seul.
  - À la première musique lancée à la voix depuis l'ouverture de Jona, il te demande « Le son est à 30 %, tu le veux à combien ? ». Réponds de préférence par une petite phrase, « à 40 » ou « mets-la à 40 % » : un nombre dit seul (« trente ») est parfois mal entendu par la transcription. Tu peux aussi répondre « plus fort », « moins fort » ou « c'est bien comme ça ». S'il n'a pas compris, il redemande une fois. Un message de course dit à ce moment (« j'ai crevé ») va toujours à l'ingénieur. Il ne repose plus la question avant le prochain lancement de Jona.
  - Une valeur : « mets la musique à 40 », « musique à 75 % », « volume de la musique sur 30 », « mets la musique à fond ».
  - Plus ou moins : « monte la musique » ou « baisse la musique » (15 points), avec « un peu » (10 points) ou « beaucoup » (25 points). « Je n'entends rien de la musique, tu peux monter le son ? » la monte, « la musique est trop forte » la baisse.
  - Dans la même phrase qu'une playlist : « Mets ma playlist 19 mais plus de son », « mets de la musique à 40 », « lance ma playlist Coups de cœur, et tu mets le son fort » (25 points).
  - Pendant un choix de playlist, « augmente le volume de la musique » règle le volume. Ce n'est jamais pris pour une playlist nommée « Musique ».
  - Dans l'onglet Musique, le curseur « Volume musique » règle Spotify au moment où tu le lâches. Il suit aussi le volume réel.
- **Musique ou voix de Jona** :
  - « monte la musique » règle Spotify ;
  - « monte le son » ou « baisse le son » règle la musique quand elle joue, sinon la voix de Jona ;
  - « parle plus fort » ou « parle moins fort » règle toujours la voix de Jona. Sa réponse commence par « Ma voix : ».
- **Une seule commande par demande** : il agit sur la transcription précise, et une même demande reconnue deux fois n'est exécutée qu'une fois.
- **Confirmation** : il ne dit « C'est parti : Racing » qu'après avoir lu sur Spotify que la lecture a vraiment démarré sur le bon appareil. Sinon il dit ce qui bloque et ce qu'il faut faire, par exemple : « Ouvre l'application Spotify sur ton PC », « choisis un autre appareil », « compte Premium requis ».

**Propositions de musique**
- **Quand** : seulement à un moment calme :
  - au stand ou au garage, à l'arrêt depuis 20 s ;
  - jeu en pause depuis 8 s ;
  - après l'arrivée.
- **Jamais** en course (y compris pendant un arrêt au stand), pendant un incident ou une reprise, ni en bataille.
- **Refus** : un « non » arrête les propositions pendant 12 h.
- **Sans réponse** : pas de nouvelle proposition avant 45 min, et au plus deux par lancement de Jona.
- **Désactiver** : décoche « Propositions spontanées ».

**Priorité à la radio**
- **Quand Jona parle ou quand tu appuies sur le bouton** : par défaut, la musique ne bouge pas. Ton volume est gardé, même si tu l'as monté à la main.
  - L'ancienne baisse automatique est une option, décochée par défaut : « Baisser quand Jona parle », dans l'onglet Musique.
  - Si tu la coches, la musique descend au niveau réglé dans ton profil pendant la radio, puis remonte 1,2 s après.
- **Information critique** (incident, panne, danger, réponse urgente) : la musique se met en pause, sans que son volume change. Elle reprend 4 s après la fin de l'incident. Pour ne jamais couper la musique, décoche « Pause si info critique ».
- **Ta pause est respectée** : une pause que tu as demandée n'est jamais relancée automatiquement.
- **Aucun ralentissement** : Spotify fonctionne dans ses propres fils ; la télémétrie et la voix ne l'attendent jamais.

## Ce que fait l'ingénieur
- **Télémétrie prioritaire** :
  - toutes les données lisibles sont suivies, avec un statut mesuré, estimé ou indisponible ; une donnée absente n'est jamais prise pour zéro ;
  - un historique de 30 s sert à expliquer chaque événement.
- **Incidents** :
  - plusieurs signaux sont croisés (dégâts mesurés, suspensions, choc, lacet, angle de dérive, perte de vitesse) ;
  - un contact léger reste discret ;
  - au-delà, il réagit selon la gravité : peut continuer avec perte de performance, stand conseillé, ou voiture probablement hors course ;
  - il nomme les éléments touchés (zone de carrosserie, suspension par roue, moteur, crevaison) et leurs conséquences probables ;
  - un arrêt sans choc est traité comme une immobilisation, pas comme un accident ; un arrêt au stand n'est jamais pris pour un accident.
- **Pannes** : moteur usé ou hors service, moteur calé, crevaison et crevaison lente, perte de puissance et de rotation (estimées par comparaison avec ton comportement normal), freins et pneus trop chauds, pression basse.
- **Carburant** :
  - consommation calculée sur des tours représentatifs (départ, stand, ravitaillement et incident exclus) ;
  - besoin jusqu'à l'arrivée selon le format réel (tours ou temps, plus le tour supplémentaire), avec une marge adaptée à l'incertitude ;
  - en fin de course, il conseille d'économiser plutôt que de faire un arrêt inutile ;
  - les consignes sont chiffrées (« économise 0,2 litre par tour, sinon il manque 0,6 litre »).
- **Stands** : plan préparé avec ses raisons, puis vérification après l'arrêt (carburant réellement ajouté, pneus changés, réparations). Il apprend si ton menu ajoute du carburant ou fixe un total, et il signale les écarts et tes modifications.
- **Adversaires** :
  - positions, écarts, vitesses, position en piste, chronos et arrêts aux stands ;
  - perte de temps aux stands mesurée sur les arrêts observés ;
  - projections présentées comme des hypothèses avec un niveau de confiance, jamais des garanties.
- **Selon la session** (détectée toute seule) :
  - **Essais libres** :
    - le tour de sortie du stand n'est pas commenté ;
    - ensuite, ton chrono et le secteur où tu perds du temps (« tu perds 4 dixièmes dans le secteur 2 ») ;
    - ton tour idéal (tes meilleurs secteurs mis bout à bout) quand il reste du temps à aller chercher ;
    - ta régularité tous les 5 tours propres ;
    - une fois, ta conso mesurée et l'autonomie d'un plein.
    
    Tu peux demander « combien d'arrêts pour 4 heures ? » : il a l'estimation pour 1, 2, 3, 4 et 6 h.
  - **Qualification** :
    - à la fin du tour de sortie, il annonce le tour lancé ;
    - pendant le tour lancé, il signale une voiture lente devant avec la distance ;
    - après le tour : chrono, position provisoire, écart à la pole (avec le nom) ou « pole provisoire », sinon le secteur à refaire ;
    - tour de refroidissement si les pneus dépassent 100 °C ;
    - il annonce 10 puis 5 minutes restantes, puis « chrono à zéro, finis ton tour s'il est lancé » ;
    - à la fin : ta position et ton meilleur tour.
  - **Course longue** (au temps 40 min ou plus, ou 25 tours ou plus), décrite ci-dessous.
- **Course longue (endurance, ex. 4 h)** :
  - **Carburant en relais** :
    - nombre d'arrêts, sans jamais demander plus que la place dans le réservoir ;
    - le plein aux premiers arrêts, juste le complément nécessaire au dernier.
  - **Appel au box** : « arrêt dans 3 tours au plus tard » avec le plan, puis « box ce tour » au dernier tour possible. Il prévoit d'arriver au stand avec au moins 0,4 tour d'essence en réserve.
  - **Plan d'arrêt mis à jour en silence** : il ne le répète pas à chaque tour.
  - **Pneus** :
    - il mesure l'usure par tour et la perte de chrono depuis le début du relais ;
    - il conseille de les changer si l'usure passerait sous 94 % avant l'arrêt suivant, ou si tu perds 0,8 s au tour ;
    - le seuil se règle dans `profil.json` (`tyre_min_wear`), car l'échelle d'usure d'AC n'est pas documentée.
  - **Temps restant** : 3 h, mi-course, 1 h, 30, 15, 10 et 5 minutes, puis « chrono à zéro, dernier tour ».
  - **Arrivée et débrief** :
    - l'arrivée est détectée quand le leader a passé la ligne après le zéro ;
    - le débrief compte tes tours, arrêts et incidents.
  - **Moins de bavardage** : la position seule est rappelée un tour sur trois, et une même bagarre est commentée au plus toutes les 2 minutes par adversaire.
  - **Stratège** (tout est donné comme hypothèse, jamais comme certitude) :
    - quand un adversaire proche rentre au stand, il le dit avec sa position de sortie probable ;
    - s'il est juste derrière et que ton arrêt tombe dans 1 à 5 tours, il propose de le couvrir. S'il est juste devant, il propose de rester dehors (overcut). C'est une proposition : à toi de décider ;
    - bloqué à moins de 1,5 s du même pilote pendant 3 tours avec des pneus qui s'usent, il propose un undercut, seulement si ton carburant le permet ;
    - position virtuelle : quand les autres n'ont pas fait autant d'arrêts que toi, il dit où tu serais une fois tous les arrêts faits ;
    - rythme : « Untel te reprend 3 dixièmes au tour, il sera sur toi dans 6 tours, il faut tourner en 1'48.5 » ;
    - trafic : voiture à prendre un tour, leader qui arrive pour te prendre un tour (pas les voitures derrière toi au classement) ;
    - bilan de relais au stand, pendant l'arrêt : tours, rythme, places gagnées ou perdues.
  - **Comme quelqu'un à côté de toi** :
    - il apprend tes zones de freinage. Un message qui n'est pas urgent attend jusqu'à 4 à 6 s que tu sois sorti du freinage, puis passe. Les urgences et ses réponses passent tout de suite ;
    - il suit ce que tu lui dis : « mes pneus sont froids » (il vérifie qu'ils montent en température), « mes freins chauffent », « j'ai touché », « je vais attaquer » (il te dit après 2 tours si tu as gagné du temps), « je gère » ;
    - toutes les heures en course de 4 h, un point en deux phrases (position, places gagnées ou perdues, rythme moyen comparé à l'heure d'avant, temps restant, prochain arrêt) et un rappel de boire. Une fois par relais, il te demande comment tu te sens ;
    - rien de tout ça dans les 15 dernières minutes.
- **Moments forts, comme un humain** (en course) :
  - prise de la tête (« EN TÊTE ! Tu passes Engel ! ») et perte de la tête (encourageant, pas un simple « P2 ») ;
  - dernier tour selon la situation : en tête avec ton avance, la victoire à défendre, l'attaque sur celui de devant, la place à défendre. Rien d'autre ce tour-là ;
  - à l'arrivée, une réaction à chaud qui dépend de ce qui s'est passé : victoire arrachée dans le dernier tour, victoire serrée, remontée depuis loin, victoire après 4 heures, podium à quelques dixièmes, places perdues dans le dernier tour, voiture abîmée ramenée au bout ;
  - puis une phrase de faits mesurés (« Parti P9, 4 tours en tête et le meilleur tour de la course. »), et après une course ratée, ce qui était bien quand même (« Tu l'as amenée au bout après 4 heures, ce n'est pas rien. ») ;
  - quelques secondes plus tard, le debrief, sur le ton du résultat : fier et chaleureux après une victoire, déçu mais encourageant après une course ratée, en soutien après un abandon. Il ne cite que des faits réels ;
  - après l'arrivée, si tu lui en parles (« on a gagné ! »), il réagit avec toi, avec les vrais chiffres ;
  - arrêté 40 s après un incident : il te demande si ça va et si tu peux repartir. Il ne conclut à l'abandon qu'après 2 minutes sans réponse ;
  - après un abandon : plus de chronos, de positions ni d'appels au box. Si tu roules de nouveau à fond, il te demande si tu repars ;
  - si le jeu se ferme en pleine course, il le dit (« tu l'as quittée, ou le jeu s'est fermé ») et te dit où tu en étais.
- **Mémoire du week-end** : ta position et ton tour de qualif, ton secteur faible en essais et ta dernière course sont gardés par circuit et voiture. Il s'en sert au début de la session suivante (« En qualif tu étais 5e en 1'47.8 ») et pour répondre.
- **Voix de secours** : si la connexion à OpenAI tombe, il continue de parler avec la voix Windows hors ligne (« Microsoft Hortense »), avec l'effet radio. Il ne peut plus comprendre tes questions et te le dit, mais garde les appels au box, le carburant et les dangers. La voix habituelle revient d'elle-même dès que la connexion revient.
- **Des essais à la course** :
  - la conso et le rythme mesurés sont gardés par circuit et par voiture (`donnees_circuits.json`) ;
  - en course, avant même le premier tour mesuré, il annonce le nombre d'arrêts prévu d'après tes essais ;
  - dès 2 tours propres en course, ses propres mesures prennent le relais.
- **Agents internes** (voiture, stratégie, stands, adversaires, incidents, météo) : ils ne parlent jamais. Le coordinateur supprime les doublons, garde la conclusion la plus sûre en cas de contradiction et abandonne les analyses périmées. « On me signale… » n'est dit que pour une information réellement détectée.
- **1 365 formulations** dans 196 situations (événement, intention, gravité, contexte), avec une mémoire anti-répétition.

## Limites réelles de ton installation
- **Menu des stands** : AC sans Custom Shaders Patch n'offre aucune commande ni aucun état lisible pour ce menu. Ton API Python officielle (`acsys.py`) ne contient rien pour les stands. L'ingénieur ne peut donc pas régler l'arrêt lui-même : tu le saisis, il vérifie après.
- **Météo** : pas de pluie ni de prévision dans AC sans mod. Seulement les températures air et piste.
- **Adversaires** : ni pédales, ni dégâts, ni carburant.
- **Seuils de gravité des dégâts** : ce sont des estimations, car AC ne documente pas l'échelle de ses valeurs.
- **Temps par secteur** : seulement les tiens, mesurés par Jona au changement de secteur (précision d'environ 0,05 s). AC ne donne pas ceux des adversaires.
- **Stratège, zones de freinage, voix de secours, réactions à l'arrivée et à l'abandon** : vérifiés en simulation (la voix de secours avec la vraie voix Windows de ton PC), pas encore dans une vraie course de 4 h. Les propositions de stratégie supposent que la perte au stand des adversaires ressemble à la tienne.
- **Titres likés** : Jona les lance comme une liste des 150 plus récents, pas comme la collection elle-même. Ce n'est pas encore essayé sur ton compte : il faut d'abord la nouvelle autorisation.
- **Fin d'une course au temps** : Jona suppose qu'au chrono à zéro, le leader termine son tour en cours (plus un tour si le tour supplémentaire est activé). C'est vérifié en simulation, pas encore dans une vraie course de 4 h.
- **Usure des pneus** : l'échelle d'AC n'est pas documentée. Le seuil de 94 % est une estimation, et le conseil pneus le dit.
- **Moins de 2 s** : chaque étape (transcription, modèle, voix) est un appel à OpenAI qui prend 0,6 à 0,8 s au minimum. Les 2 s ne sont donc pas tenues à chaque fois.
- **Spotify** :
  - Premium est obligatoire ;
  - l'application Spotify doit être ouverte sur le PC. Jona ne l'ouvre pas lui-même, pour ne pas faire sortir AC du premier plan ;
  - la baisse du volume passe par Spotify, ce qui prend environ 0,2 à 0,4 s ;
  - Spotify ne dit plus si un compte est Gratuit ou Premium : c'est confirmé à la première lecture.

## Fichiers (`Jona\`)
- Code : `jona.py` (fenêtre), `jona_core.py` (moteur), `jona_telemetry.py` (données), `jona_agents.py` (analyses), `jona_phrases.py` et `jona_phrases_plus.py` (catalogue), `jona_spotify.py` (musique).
- Tests : `python tests_jona.py`, `python tests_scenarios.py` (ajoute `--reel` pour tester avec OpenAI), `python tests_musique.py` (Spotify simulé) , `python tests_weekend.py` (essais, qualif et course de 4 h simulés, environ 30 s) et `python tests_lots.py` (fiabilité, stratège, freinages, suivis, mémoire).
- Mesures gardées par circuit et voiture : `donnees_circuits.json`. Tu peux le supprimer pour repartir de zéro.
- Mémoire de la journée (consignes, plan, rappels, conversation) : `memoire_du_jour.json`. « Efface ta mémoire » le vide.
- Test réel de la musique sur ton compte : `python test_spotify_reel.py`. Il demande Spotify connecté et ouvert sur le PC. Il lance une de tes playlists et règle le volume à la voix (30 puis 40 %), puis remet ta lecture et ton volume de départ. **Ne le lance pas pendant que tu roules** : il prend la main sur ta musique, et la fenêtre de Jona, si elle est ouverte, baisse aussi le volume quand elle parle, ce qui fausse le test.
- Mesure réelle du temps de réponse : `python mesure_latence.py`. Elle pose 10 questions, son coupé, prend environ 5 minutes et consomme quelques centimes de crédit OpenAI.
- Journaux : `radio.log` (ce qui a été dit), `jona.log` (journal technique avec les délais mesurés : transcription, modèle choisi, première phrase, première voix).

## Micro, clé, sauvegardes
- Micro par défaut : « Microphone (G321 LIGHTSPEED) » (à vérifier après une session VR). Si la voix reste faible, vérifie aussi que le son de Windows n'est pas coupé.
- Clé OpenAI : `Saisir-Cle-OpenAI.ps1`.
- Sauvegardes : `Documents\SimulatorController-Sauvegardes` (`2026-12-09-jona-v9` = cette version : stratège, voix de secours, freinages, suivis, mémoire de la journée, réactions humaines (victoire, abandon), titres likés ; `2026-12-07-jona-v8` = essais, qualif et course longue ; `2026-12-07-jona-v7` = volume de la musique à toi, plus de baisse automatique ; `2026-12-03-jona-v6` = première version avec Spotify ; `jona-v5` = avant Spotify). Le jeton Spotify n'est jamais sauvegardé.
