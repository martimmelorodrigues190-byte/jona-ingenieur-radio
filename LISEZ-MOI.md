Jona — Ingénieur de course IA pour Assetto Corsa
Jona est un ingénieur de course intelligent pour Assetto Corsa, écrit presque entièrement en Python : environ 12 850 lignes de code réparties sur 14 fichiers, tests compris.

Il lit la télémétrie du jeu en temps réel, analyse la course et la stratégie, et communique avec le pilote à la voix grâce à OpenAI. Le tout sans rien installer : Jona n'utilise que la bibliothèque standard de Python.

Ce que fait Jona
Moteur de course et stratégie : suivi de la course, agents d'analyse et conseils stratégiques en temps réel.
Lecture de la télémétrie d'Assetto Corsa : les données du jeu arrivent dans des structures au format du langage C, lues depuis Python avec le module ctypes, sans écrire de code C.
Assistant vocal via OpenAI : écoute du pilote, réponses et voix de l'ingénieur de course.
Intégration Spotify : contrôle de la musique pendant les sessions.
Interface graphique : fenêtre réalisée avec tkinter, la bibliothèque d'interface fournie avec Python.
Tests : suite de tests incluse dans le dépôt.
Technologies
Langage / outil	Rôle
Python (bibliothèque standard uniquement)	Tout le logiciel : moteur de course, stratégie, agents d'analyse, télémétrie, lien OpenAI et Spotify, interface tkinter, tests
PowerShell	Trois scripts Windows : Saisir-Cle-OpenAI.ps1 (enregistrer la clé OpenAI), Restaurer.ps1 (revenir à une sauvegarde), Tutoyer-Phrases.ps1
Batch Windows	Lancer-Radio-et-Content-Manager.cmd : démarre Jona puis Content Manager
Markdown	Documentation : LISEZ-MOI.md et ce README
Installation et lancement
Aucune dépendance à installer : un Python récent suffit.

Clonez le dépôt.
Enregistrez votre clé OpenAI avec le script Saisir-Cle-OpenAI.ps1.
Lancez Lancer-Radio-et-Content-Manager.cmd : Jona démarre, puis Content Manager.
Entrez en piste sur Assetto Corsa, votre ingénieur de course est à l'écoute.
Pour revenir à une sauvegarde, utilisez Restaurer.ps1.

À propos du projet
Jona est parti d'une base découverte sur YouTube, entièrement reprise, améliorée et développée : moteur de course, agents d'analyse, intégrations vocales et musicales, interface et tests ont été construits et enrichis au fil du développement.

Projet personnel de Martim Melo Rodrigues, étudiant en BUT informatique.
