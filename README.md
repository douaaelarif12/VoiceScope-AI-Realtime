# VoiceScope AI

Plateforme locale d’analyse d’enregistrements de classe, construite à partir du projet FastAPI + React/Vite fourni. Aucun résultat de démonstration n’est injecté dans l’application. Les mesures, graphiques et exports proviennent du même résultat serveur.

## Démonstration

[![Voir la vidéo de démonstration](docs/demo/apercu-video.png)](docs/demo/demo-voicescope.mp4)

**[Voir la vidéo (3 min 15, commentée en français)](docs/demo/demo-voicescope.mp4)**. Les voix de la séance sont des voix de synthèse, le micro est simulé et l’attente de l’analyse est accélérée.

| Accueil | Comparaison des séances |
|---|---|
| ![Page d’accueil](docs/demo/accueil.png) | ![Choix des séances à comparer](docs/demo/comparaison.png) |
| **Choix de la langue** | **Choix du modèle de transcription** |
| ![Liste des langues](docs/demo/parametres-langues.png) | ![Liste des modèles Whisper](docs/demo/parametres-modele.png) |

![Tous les paramètres d’analyse](docs/demo/parametres.png)

## Installation Windows

Utiliser **Python 3.12 64 bits** (3.11 possible, non vérifié ici) et Node.js **22.12+**. Python 3.14 n’est pas la cible de cette configuration ML. PowerShell, depuis `VoiceScope-main` :

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -c constraints-tested.txt -r requirements-ai.txt
.\.venv\Scripts\python.exe -m pip install -c constraints-tested.txt resemblyzer==0.1.4 --no-deps
.\.venv\Scripts\python.exe -m pip install -c constraints-tested.txt -r requirements-yamnet.txt
cd frontend
npm ci
npm run build
cd ..
.\.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8000
```

Ouvrir http://localhost:8000 : l’interface répond immédiatement et les modèles se préchauffent en arrière-plan (bandeau « Préchauffage »). `lancer.bat` utilise `.venv` du projet, sinon `..\.venv`, exige Python 3.12, reconstruit l’interface si npm et `frontend\node_modules` sont présents et sinon sert le build livré `frontend\dist`.

ECAPA-TDNN (SpeechBrain) est le moteur vocal par défaut. Resemblyzer reste optionnel pour comparaison ou compatibilité : sa dépendance historique `webrtcvad` tente de compiler du C++ sous Windows, d’où l’installation séparée avec `webrtcvad-wheels` et `--no-deps`. Ne pas exécuter simplement `pip install resemblyzer` sur une machine sans compilateur.

Pour un fonctionnement acoustique sans modèles IA : `pip install -c constraints-tested.txt -r requirements.txt`. Désactiver transcription et classification dans Settings ; l’absence de VAD ou de modèle vocal sera indiquée sans inventer de résultat. La présence d’un module dans Settings signifie « installé », pas « poids chargés ».

Les poids Whisper, ECAPA (révision Hugging Face figée) et YAMNet ONNX (16 Mo, révision figée, empreinte SHA-256 vérifiée, cache `%LOCALAPPDATA%\VoiceScope\models`) sont téléchargés à la première utilisation. `VOICESCOPE_ECAPA` et `YAMNET_ONNX` permettent de fournir des poids locaux. Préparer une analyse en ligne avant la soutenance ; le cache permet ensuite le fonctionnement hors ligne. Les téléchargements nécessitent du réseau et plusieurs Go libres pour les dépendances. CPU natif Windows, aucun GPU requis.

**Windows Application Control / Smart App Control** : sur le poste de test, la DLL de PyAV (importée par faster-whisper) et celles de TensorFlow sont bloquées. VoiceScope installe alors un module de remplacement pour PyAV, inutile ici puisque l’audio est déjà décodé, ce qui garde faster-whisper et Silero opérationnels ; YAMNet s’exécute avec ONNX Runtime, sans TensorFlow. Si CTranslate2 était lui aussi bloqué, VoiceScope basculerait sur OpenAI Whisper (PyTorch) et WebRTC VAD, plus lents. La protection Windows n’a pas besoin d’être désactivée.

**Darija (optionnel, recommandé au Maroc)** : un Whisper `small` affiné sur la darija marocaine ([ayb98top/my-moroccan-darija-whisper](https://huggingface.co/ayb98top/my-moroccan-darija-whisper), Apache-2.0, révision figée) remplace Whisper standard dans les modes `darija` et `darija_fr`. Installation unique (environ 1 Go téléchargé, 240 Mo conservés, conversion CTranslate2 int8 dans `%LOCALAPPDATA%\VoiceScope\models\whisper-darija-205bf3442e86`) :

```powershell
pip install "transformers>=4.45,<5"
python scripts\download_darija_model.py
```

`transformers` ne sert qu’à la conversion. `VOICESCOPE_DARIJA_MODEL` permet d’indiquer un dossier déjà converti. Sans ce modèle, les modes darija utilisent Whisper standard (nettement moins bon, voir VALIDATION.md) et l’écran d’analyse l’indique. En mode `darija_fr`, chaque passage de parole est d’abord identifié par le modèle Whisper choisi : français, anglais et espagnol restent sur ce modèle ; tout le reste part au modèle darija.

`constraints-tested.txt` enregistre les versions effectivement utilisées lors des vérifications. Pour les reproduire, ajouter `-c constraints-tested.txt` aux commandes `pip install -r ...`. TensorFlow et tensorflow-hub ne sont plus nécessaires.

### Développement

Terminal backend :

```powershell
.\.venv\Scripts\python.exe -m uvicorn server:app --host 127.0.0.1 --port 8000 --reload
```

Second terminal, dans `frontend` :

```powershell
npm run dev
```

Vite écoute sur http://localhost:5173 et transmet `/api` à FastAPI. Pour utiliser l’interface servie directement par Python, refaire `npm run build` après chaque modification React.

## Parcours de démonstration

1. **Profils vocaux** : cocher le consentement explicite de la personne (obligatoire, vérifié par l’API), puis enregistrer des prises distinctes et calmes de 10–15 secondes. Chaque ajout doit contenir au moins 6 secondes de parole détectée ; un profil devient utilisable après 12 secondes (4 empreintes de 3 secondes). Les prises incohérentes, multivoix ou trop proches d’un autre profil sont refusées. Nombre de profils illimité ; 30 empreintes par profil. Même nom = nouvel échantillon ; noms comparés sans tenir compte de la casse ; « Inconnue » est réservé. Les anciens profils Resemblyzer doivent être supprimés puis réenregistrés pour ECAPA.
2. **Paramètres** : langue `fr`, `darija_fr` (darija et français mélangés), `darija`, `ar`, `en`, `es` ou `auto` (aussi choisie sur l’écran d’analyse), Whisper `tiny`, `base` ou `small`, seuil de similarité et marge. Laisser les champs vocaux vides applique la calibration du moteur actif (ECAPA : 0,55 / 0,05 ; Resemblyzer : 0,80 / 0,05). « Revérifier les modèles » relance un test d’inférence par modèle. Le mode `darija` utilise la reconnaissance arabe de Whisper avec un texte d’amorce (`initial_prompt`) en darija. Ce texte oriente le vocabulaire mais n’est pas une consigne que Whisper exécute : la conservation des mots dialectaux n’est pas garantie et n’a pas été mesurée. Le mode `darija_fr` laisse Whisper détecter la langue de chaque passage de parole (`multilingual`), avec une amorce mêlant darija et français : un passage en français reste en alphabet latin, un passage en darija part en écriture arabe. Utiliser Whisper `small` pour la darija ; aucune mesure de précision n’a été faite sur de la darija réelle. Ces paramètres persistants dans le navigateur ne changent pas rétroactivement les analyses.
3. **Analyse audio** : importer ou enregistrer (maximum 5 minutes et 32 Mio). Le navigateur convertit les formats qu’il sait décoder en WAV mono 16 kHz. L’API décode les formats pris en charge par libsndfile et refuse les fichiers invalides.
4. Pendant l’enregistrement, une onde colorée est dessinée à partir du signal réel du microphone ; après l’arrêt, l’onde de tout l’enregistrement sert aussi à se déplacer dans l’écoute. L’indicateur « Voix détectée » estime localement l’activité vocale, le niveau dBFS et la fréquence dominante entre 70 Hz et 4 kHz. La page Analyse audio écrit le texte pendant que la personne parle : un brouillon (Whisper `tiny`) est actualisé environ chaque seconde, puis la phrase est confirmée après une courte pause avec Whisper `base` et la comparaison stricte aux profils vocaux. Mesuré sur le PC de développement (8 cœurs, phrases de 4 s) : environ 0,9 s de calcul par brouillon et 2,1 s par phrase confirmée ; si l’ordinateur est en retard de plus de 2,5 s, les phrases sont confirmées avec le modèle rapide `tiny` pour rattraper la parole. Le nom est affiché selon la même règle que l’analyse finale ; sinon le locuteur est indiqué « Inconnue ». Un bloc envoyé pendant une analyse est refusé (409). Cette transcription apparaît dans la même page. Elle ne remplace pas l’analyse finale : le modèle choisi dans Paramètres, le VAD complet, YAMNet et les statistiques sont utilisés après l’enregistrement.
5. **Accueil** : mesures, graphiques, sélection temporelle et feu tricolore. Un dépassement durable est compté lorsque plusieurs fenêtres de 250 ms dépassent consécutivement le seuil rouge pendant la durée configurée.
6. **Transcription / Statistiques** : phrases horodatées, attribution, similarités, temps de parole, prises, événements sonores et historique.
7. **Rapports** : télécharger TXT, CSV, JSON ou PDF ; les informations de séance (professeur, classe, matière, salle) choisies dans **Emploi du temps** figurent dans l’interface, le TXT et le PDF. L’historique conserve les dix dernières analyses sur disque et les restaure au redémarrage ; suppression unitaire ou « Tout effacer », persistantes.
8. **Comparaison** : cocher de 2 à 10 séances de l’historique pour voir l’évolution de la participation par personne, puis télécharger la comparaison en PDF.

## Architecture et compatibilité

- `server.py` : routes, validation, préchauffage des modèles dans un thread, statut mis en cache, un seul traitement lourd à la fois (`409` sinon), historique persistant borné ; un fichier de profils ou d’historique illisible est mis de côté (`*.illisible-*.json`) au lieu de bloquer le démarrage.
- `schemas.py` : modèles Pydantic, paramètres et réponse d’analyse détaillée ; documentation interactive `/docs` et OpenAPI `/openapi.json`.
- `services/acoustics.py` : décodage borné, conversion mono, rééchantillonnage polyphase, FFT, centroïde, RMS, dBFS, Welch, STFT, waveform, alertes.
- `services/speakers.py` : ECAPA-TDNN par défaut (Resemblyzer optionnel), plusieurs empreintes par profil, calibration par moteur, contrôles de cohérence et des sous-fenêtres, persistance atomique.
- `services/transcription.py` : faster-whisper CPU int8 avec VAD et horodatages ; un seul modèle Whisper en cache.
- `services/vad.py` : Silero ONNX livré avec faster-whisper, WebRTC VAD en secours (signalé dans `warnings`).
- `services/compat.py` : module de remplacement de PyAV lorsque Windows bloque sa DLL.
- `services/sound_classifier.py` : YAMNet via ONNX Runtime, libellés AudioSet réels (`services/assets`), jusqu’à 3 catégories par trame au-dessus du seuil, trames consécutives fusionnées, `Inconnu` sinon.
- `services/pipeline.py` : orchestration, statistiques à partir d’intervalles VAD disjoints, attribution prudente des phrases.
- `services/reports.py` : exports et PDF Unicode avec graphiques, limites et avertissements.
- `frontend/src/App.jsx` : sept sections ; `AudioInput.jsx` capture le microphone en PCM via AudioWorklet (ScriptProcessor en secours) avant de créer un WAV mono 16 kHz, sans dépendre du codec MediaRecorder ; `audio.js` convertit aussi les fichiers importés ; `visuals.jsx` apporte Recharts et spectrogramme interactif ; `api.js` centralise les appels.
- `scripts/evaluate.py` : évaluation sur corpus annoté ; `scripts/evaluate_demo_data.py` : seuil réglé sur une moitié des clips et mesuré sur l’autre ; `scripts/smoke_models.py` : essais des modèles sur fichiers réels dans `tmp/audio` ; `scripts/smoke_e2e.py` : parcours complet avec modèles réels ; `scripts/benchmark_pipeline.py` : temps par étape.

Les champs `duree`, `langue`, `stt`, `avertissement`, `segments`, `niveaux` restent présents. `segments` décrit maintenant la timeline vocale VAD ; les phrases sont dans `transcriptions`. Les clients qui lisaient les phrases dans `segments[].texte` doivent migrer.

### API

| Route | Usage |
|---|---|
| GET `/api/etat` | Statut des modèles mis en cache (`?verifier=true` relance un test d’inférence) |
| GET/POST `/api/personnes` | Profils ; ajout multipart `nom`, `audio`, `consentement=true` |
| DELETE `/api/personnes/{nom}` | Suppression d’un profil |
| GET `/api/voix/export` | Sauvegarde des empreintes JSON |
| POST `/api/voix/import` | Fusion validée, multipart `fichier` |
| POST `/api/analyse` | Audio + options multipart, résultat structuré |
| POST `/api/transcription-live` | Segment audio court, transcription locale quasi temps réel |
| GET / DELETE `/api/sessions` | Dix dernières analyses / tout effacer |
| GET/DELETE `/api/sessions/{id}` | Lecture / suppression |
| GET `/api/sessions/{id}/export/{format}` | `txt`, `csv`, `json`, `pdf` |

Les réponses 400/413 signalent un audio invalide/trop gros ; 422 des paramètres incorrects ; 409 un traitement lourd (analyse, enrôlement, bloc direct, préchauffage ou vérification des modèles) déjà en cours ; 503 un modèle d’enrôlement ou l’export PDF indisponible. L’analyse peut retourner 200 avec `warnings` lorsque seules certaines capacités IA échouent : les mesures acoustiques restent disponibles.

## Interprétation scientifique

- **dBFS** = `20 log10(RMS)`, avec plancher d’affichage à -120. Un sinus d’amplitude 0,5 vaut environ -9,03 dBFS. Ce n’est pas le dB SPL et aucune exposition acoustique réelle n’est déduite.
- FFT Hann sur l’ensemble du signal, maximum spectral et centroïde pondéré en amplitude. Fréquence dominante et centroïde valent `null` sur le silence. Les fréquences sont celles du signal ramené à 16 kHz, donc limitées à 8 kHz.
- Distribution affichée : densité spectrale de puissance Welch, en dB/Hz. STFT Hann de 512 échantillons, pas 256. Affichage borné à 240 colonnes en conservant les pics de chaque groupe ; enveloppe waveform limitée à 800 points.
- La similarité cosinus n’est **pas une probabilité**. Le score vaut `0,7 × meilleure empreinte + 0,3 × centroïde` du profil ; chaque capture fournit une empreinte par fenêtre complète de trois secondes. **Règle unique** (analyse, direct, évaluation) : le meilleur profil est nommé seulement si son score atteint le seuil choisi **et** dépasse le deuxième d’au moins la marge ; sinon `Inconnue`, avec la raison. Sans valeur manuelle, la calibration prudente est 0,55 / 0,05 pour ECAPA et 0,80 / 0,05 pour Resemblyzer. Il n’existe pas de tolérance cachée.
- Chaque région VAD est découpée en fenêtres égales proches de la durée choisie. Moins d’une seconde de parole donne toujours `Inconnue`. Les extraits vocaux ne sont jamais étendus dans les phrases voisines. Quand des sous-fenêtres complètes de 1,5 seconde existent, une autre personne détectée fait refuser le nom ; sinon chaque sous-fenêtre doit conserver une similarité minimale avec la personne choisie (plancher ECAPA 0,40, Resemblyzer 0,75). Les phrases qui traversent plusieurs segments reçoivent la même règle appliquée au score moyen pondéré par la durée ; si plusieurs voix nommées se recouvrent, la raison l’indique. Ce choix réduit les faux noms, sans garantir l’identité.
- Sur LibriSpeech `dev-clean` (voix anglaises lues dans de bonnes conditions), le vrai `identify()` ECAPA a correctement nommé **90,8 %** des voix inscrites, sans mauvaise personne ni voix inconnue nommée observée dans ce protocole. Sur 200 fenêtres artificiellement composées de deux voix, **2,0 %** ont encore reçu un nom (4/200). En classe réelle, le bruit, la distance et la réverbération donneront probablement davantage de résultats `Inconnue`, et une erreur de nom reste possible.
- Pas de séparation de sources ni de détecteur spécialisé de chevauchement : un mélange peut recevoir le nom du profil le plus proche sans qu’il s’agisse forcément de l’unique personne qui parle. L’application ne garantit donc pas une diarisation parfaite en conversations simultanées.
- Temps de parole = estimation VAD ; les prises successives du même locuteur sans pause supérieure à 300 ms sont regroupées. Participation calculée parmi les régions vocales, y compris inconnues/indéterminées, sans compter deux fois les phrases.
- YAMNet : catégories du CSV embarqué dans le modèle, sans traduction inventée ni attribution causale à un meuble. `Knock`/`Thump`/`Scrape` ne prouvent pas un coup sur table ou une chaise. Scores non calibrés. Par intervalle de 0,48 s, jusqu’à trois catégories au-dessus du seuil sont conservées (un bruit sous la parole n’est plus masqué par `Speech`), `Inconnu` si aucune ; les intervalles consécutifs d’une même catégorie sont fusionnés (score maximal conservé), donc des événements de catégories différentes peuvent se recouvrir. Le modèle observe environ 0,96 s par fenêtre espacée de 0,48 s. La dernière décision est prolongée jusqu’à la fin du fichier.
- Whisper peut produire des erreurs/hallucinations et sa qualité varie selon la langue et l’acoustique. Silero et l’exclusion des silences réduisent ces risques sans les supprimer.

## Confidentialité et limites de déploiement

Application **locale mono-utilisateur**, à démarrer uniquement sur `127.0.0.1`, un seul worker. Aucun service cloud ne reçoit les enregistrements. Les modèles peuvent télécharger leurs poids officiels. Pas d’authentification pour un usage réseau : ne pas exposer le port à Internet ni utiliser `0.0.0.0` sans ajouter authentification, HTTPS et protection des uploads au niveau du proxy.

Les fichiers audio ne sont pas archivés. FastAPI peut utiliser ses fichiers temporaires de téléversement, fermés à la fin de la requête. Les profils et les dix dernières analyses sont enregistrés atomiquement dans le dossier `data`. Sous Windows, ils sont chiffrés au repos avec **DPAPI, lié au compte Windows courant** ; un autre compte ne pourra pas les déchiffrer. Sous POSIX, le JSON reste non chiffré avec permissions privées. Conserver le dossier dans un emplacement privé, jamais partagé. Le consentement explicite est exigé à chaque enrôlement ; les empreintes vocales sont des données biométriques (RGPD art. 9, loi marocaine 09-08 / CNDP). Supprimer les profils et analyses après le projet (« Supprimer », « Tout effacer »). Les informations d’emploi du temps restent dans le `localStorage` du navigateur, non chiffré. L'export JSON de profils est non chiffré et contient les empreintes. Les rapports d'analyse persistés et les exports peuvent contenir les paroles : les conserver avec les mêmes précautions.

Noms d’hôtes et origines sont restreints à localhost par défaut ; `VOICESCOPE_ALLOWED_HOSTS` et `VOICESCOPE_ALLOWED_ORIGINS` permettent une liste exacte pour un tunnel temporaire. Ne configurez que le nom et l’origine du tunnel de confiance, car l’API ne gère pas l’authentification. Tailles, durées, taille décodée (5 min en 48 kHz stéréo au plus, contre les « bombes » de décompression FLAC), valeurs finies, modèles et imports sont validés. CSV protège les champs texte contre les formules. Les modifications de profils sont verrouillées et sauvegardées atomiquement. Une seule analyse est exécutée à la fois ; les inférences vocales et Whisper sont verrouillées.

`.env.example` documente les variables facultatives, **sans chargement automatique de `.env`**. Dans PowerShell, utiliser par exemple `$env:VOICESCOPE_DATA = "C:\MonDossierPrive\VoiceScope"`. `VOICESCOPE_PDF_FONT` peut pointer vers une police Unicode TTF (Arial détectée sous Windows ; DejaVu Sans sous Linux). L’arabe PDF utilise arabic-reshaper + python-bidi ; la mise en page de longs paragraphes arabes mérite une relecture humaine.

## Tests et évaluation

```powershell
.\.venv\Scripts\python.exe -m pip install -c constraints-tested.txt -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest -q
cd frontend
npm ci
npm test
npm run build
npm audit
```

Les tests Python (`pytest.ini` rend `pytest` utilisable directement) et frontend (Vitest sur `audio.js`) sont exécutés par la CI GitHub Actions avec le build. La couverture inclut notamment la règle de seuil et de marge, la parole courte, les mélanges simulés, la cohérence d’enrôlement, les profils incomplets ou incompatibles, l’API, les exports et la sécurité des entrées. Les mocks ne démontrent pas la précision réelle des modèles. Voir `VALIDATION.md` pour les nombres et vérifications effectivement obtenus.

Pour mesurer la précision, préparer un corpus **indépendant des enregistrements d’enrôlement**, avec trois locuteurs connus et plusieurs inconnus, silences/bruits/chevauchements, langues et conditions de salle. Au moins plusieurs dizaines de clips par classe pour un premier bilan ; conserver un jeu distinct pour régler les seuils.

Créer un manifeste JSON (les chemins audio sont relatifs au manifeste) :

```json
[
  {"audio":"alice_test.wav", "speaker":"Alice", "text":"Bonjour à tous", "sound":"Speech"},
  {"audio":"applause.wav", "sound":"Clapping"}
]
```

Ces lignes sont un **exemple de format**, pas des mesures ni des fichiers livrés. Le nom de catégorie doit correspondre à la table réelle du modèle. Le script évalue les clips monolocuteurs et à catégorie dominante unique :

```powershell
.\.venv\Scripts\python.exe scripts/evaluate.py corpus/manifest.json --profiles data/voices.json --model base --language fr --output evaluation.json
```

Mesures : accuracy par clip, WER micro (casse normalisée, ponctuation conservée), macro-F1 et F1 par classe, temps moyen incluant le premier chargement. Les échecs sont consignés et les métriques sans données valent `null`, jamais un score fictif. Ne pas utiliser ce protocole monolabel pour prétendre mesurer la diarisation ou la détection temporelle multi-événements : annoter les intervalles et ajouter un protocole adapté dans ce cas.

## Sources des modèles

- SpeechBrain ECAPA-TDNN : https://huggingface.co/speechbrain/spkrec-ecapa-voxceleb
- Resemblyzer (moteur optionnel) : https://github.com/resemble-ai/Resemblyzer
- faster-whisper / Silero intégré : https://github.com/SYSTRAN/faster-whisper
- YAMNet : https://www.tensorflow.org/hub/tutorials/yamnet
- Whisper darija : https://huggingface.co/ayb98top/my-moroccan-darija-whisper ; corpus d’évaluation DVOICE : https://huggingface.co/datasets/BrunoHays/DVOICEv1.1-Darija (CC-BY-4.0)
- Fenêtres YAMNet : https://www.tensorflow.org/tutorials/audio/transfer_learning_audio

Aucune accuracy, WER ou F1 sur les trois participants n’est annoncée sans corpus annoté. Docker n’est pas ajouté : le lancement Windows local est la cible de cette livraison.
