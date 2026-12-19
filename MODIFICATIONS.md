# Fichiers et fonctionnalités livrés

Le projet a été extrait de l'archive fournie dans `VoiceScope-main`. L'archive originale n'a pas été modifiée. FastAPI, React/Vite, les routes historiques de profils et l'enregistrement navigateur ont été conservés et réorganisés. ECAPA-TDNN est désormais le moteur vocal par défaut ; Resemblyzer reste optionnel.

## Fichiers existants modifiés

| Fichier | Modification |
|---|---|
| `server.py` | Services séparés, validation, réponses typées d'analyse, profils, historique persistant, exports, limites d'upload et protection locale |
| `requirements.txt` | Dépendances du socle acoustique/API/PDF |
| `lancer.bat` | Environnement virtuel prioritaire et écoute loopback explicite |
| `.gitignore` | Exclusion des profils, environnements, caches, dépendances et sorties de tests |
| `LISEZMOI.md` | Orientation vers le guide complet et le bilan de validation |
| `frontend/package.json`, `frontend/package-lock.json` | Lucide, Recharts, react-is, Vite actualisé et Prettier |
| `frontend/index.html` | Titre VoiceScope AI |
| `frontend/vite.config.js` | Configuration existante conservée, formatage |
| `frontend/src/App.jsx` | Sept sections, gestion des profils, analyse, statistiques, alertes, exports, paramètres persistants, états d'interface |
| `frontend/src/api.js` | Services API, historique et téléchargement des quatre formats |
| `frontend/src/AudioInput.jsx` | Capture existante, arrêt automatique, libération des ressources, nettoyage au changement de page |
| `frontend/src/audio.js` | Conversion existante, limites de taille et durée avant rééchantillonnage |
| `frontend/src/styles.css` | Identité dark, sidebar, responsive, clavier, graphiques et conversations |
| `frontend/src/charts.jsx` | Composants historiques conservés, formatage ; remplacés visuellement par `visuals.jsx` |
| `frontend/dist/` | Interface compilée actualisée |

## Nouveaux fichiers

- `schemas.py` : contrats Pydantic et contraintes des options.
- `services/__init__.py`, `acoustics.py`, `speakers.py`, `transcription.py`, `vad.py`, `sound_classifier.py`, `pipeline.py`, `reports.py`, `privacy.py`, `body_limit.py` : traitements séparés, sécurité et exports.
- `frontend/src/visuals.jsx` : graphiques Recharts, spectrogramme canvas explorables à la souris et au clavier.
- `requirements-ai.txt`, `requirements-yamnet.txt`, `requirements-dev.txt`, `constraints-tested.txt`, `.env.example` : installation et configuration documentées.
- `tests/test_audio.py`, `test_api.py`, `test_models_contracts.py`, `test_privacy.py` : 37 cas automatisés à l'origine (67 après les corrections du 13 décembre 2026).
- `scripts/evaluate.py`, `smoke_models.py`, `smoke_e2e.py` : évaluation sur corpus et vérifications réelles reproductibles.
- `README.md`, `VALIDATION.md`, `MODIFICATIONS.md` : installation, fonctionnement, protocole, preuves et limitations.
- `.gitignore` à la racine de l'espace de travail : exclusion de l'environnement virtuel utilisé ici.

Les dossiers `tmp/` et `output/` contiennent uniquement les fichiers de validation et les artefacts locaux ; ils ne sont pas injectés dans l'application. Aucun profil de test n'est conservé dans `data`.

## Corrections du 13 décembre 2026 (branche `fix/audit-corrections`)

| Problème relevé | Correction | Fichiers |
|---|---|---|
| Seuil réglable sans effet sous 0,72 (`max(0.62, seuil − 0.10)` caché) ; seuils différents en direct et en analyse | Règle unique : seuil appliqué tel quel, marge qui peut refuser l'attribution (« scores trop proches ») | `services/speakers.py`, `services/pipeline.py`, `server.py`, `scripts/evaluate_demo_data.py` |
| Reliquats de fenêtre < 0,5 s comptés « Inconnu » | Découpage des régions VAD en fenêtres égales | `services/pipeline.py::speaker_windows` |
| Parole trop courte signalée comme panne du modèle | Exception dédiée `InsufficientSpeech`, sans avertissement | `services/speakers.py`, `services/pipeline.py` |
| Faster-whisper et Silero indisponibles quand Windows bloque PyAV | Module de remplacement de PyAV (inutile pour de l'audio déjà décodé) | `services/compat.py`, `services/vad.py`, `services/transcription.py` |
| YAMNet indisponible quand Windows bloque TensorFlow ; tensorflow-hub déprécié | YAMNet via ONNX Runtime, modèle à révision figée vérifié par SHA-256, libellés AudioSet livrés | `services/sound_classifier.py`, `services/assets/`, `requirements-yamnet.txt` |
| YAMNet top-1 : sons masqués par la parole ; 625 événements pour 5 min | Jusqu'à 3 catégories par trame, fusion des trames consécutives | `services/sound_classifier.py` |
| Boucles de Whisper (« de l'esprit de l'esprit… ») | Repli en température (0,0 → 1,0), `no_repeat_ngram_size`, réduction des répétitions marquée `[…]` | `services/transcription.py` |
| `word_timestamps=True` inutilisé | Désactivé | `services/transcription.py` |
| `/api/etat` exécutait 6 inférences à chaque appel ; démarrage bloqué plusieurs minutes | Statut en cache, préchauffage en arrière-plan, `?verifier=true` explicite | `server.py`, `frontend/src/App.jsx`, `frontend/src/api.js` |
| Direct et enrôlement concurrents de l'analyse | Un seul traitement lourd à la fois (409) | `server.py` |
| Bombe de décompression (FLAC 8 canaux 192 kHz) | Plafond d'échantillons décodés | `services/acoustics.py` |
| Démarrage impossible si historique/profils illisibles (DPAPI) | Fichier mis de côté, avertissement affiché | `server.py` |
| Analyse perdue si l'historique ne peut être écrit | Résultat renvoyé avec avertissement | `server.py` |
| Logs `MODEL_STARTUP` jamais affichés (logger sans handler) | Handler dédié | `server.py` |
| Consentement seulement recommandé | Case obligatoire, vérifiée par l'API | `server.py`, `frontend/src/App.jsx` |
| Suppression de profil sensible à la casse ; « Inconnu » utilisable comme nom | Comparaison sans casse, nom réservé | `services/speakers.py` |
| Métadonnées de séance collectées mais jamais affichées | Affichées dans l'interface, le TXT et le PDF | `services/reports.py`, `frontend/src/App.jsx` |
| Textes faux (« historique en mémoire », « phrase indéterminée », « Inconnue ») | Textes alignés sur le code, « Tout effacer » | `frontend/src/App.jsx`, `server.py` |
| Classement « qui produit le plus de bruit » | Reformulé en indicateur technique d'énergie vocale | `frontend/src/App.jsx`, `services/pipeline.py` |
| `ScriptProcessorNode` déprécié ; mots coupés entre blocs directs | AudioWorklet (ScriptProcessor en secours) ; coupe au moment le plus calme | `frontend/src/AudioInput.jsx`, `frontend/src/audio.js` |
| Seuil réglé et mesuré sur les mêmes clips | Moitié réglage / moitié test | `scripts/evaluate_demo_data.py` |
| `pytest` seul échouait ; pas de tests frontend ni de CI | `pytest.ini`, Vitest, GitHub Actions | `pytest.ini`, `frontend/src/audio.test.js`, `.github/workflows/ci.yml` |
| `lancer.bat` ne cherchait pas `..\.venv` et exigeait npm | Recherche `.venv` puis `..\.venv`, build livré si npm absent | `lancer.bat` |
| Code mort | `charts.jsx`, `ProfileStore.centroids`, paramètre `moderate` d'`alerts`, `jsdom` supprimés | divers |
| Pillow importé sans être déclaré | Ajouté à `requirements.txt` | `requirements.txt`, `constraints-tested.txt` |

## Reconnaissance vocale prudente — 13 décembre 2026

| Objectif | Implémentation | Fichiers |
|---|---|---|
| Réduire les mauvais noms sans rejeter excessivement les voix inscrites | ECAPA-TDNN par défaut, seuil 0,55, marge 0,05 et plancher local 0,40 ; Resemblyzer : 0,80 / 0,05 / 0,75. Une sous-fenêtre qui désigne une autre personne refuse toujours le nom | `services/speakers.py`, tests |
| Refuser les prises d’enrôlement peu fiables | 6 s de parole minimum par prise, cohérence minimale 0,68, rejet d’une autre voix ou d’un profil trop proche | `services/speakers.py`, `server.py` |
| N’utiliser que les profils suffisamment fournis | Profil prêt après 4 empreintes, soit 12 s ; profils d’un autre moteur exclus | `services/speakers.py`, frontend |
| Préserver une option de comparaison | `VOICESCOPE_SPEAKER_MODEL=resemblyzer`, calibration 0,80 / 0,05 et cohérence 0,80 | `services/speakers.py`, `.env.example` |
| Aligner les outils de vérification | Seuil et moteur actifs lus dynamiquement ; libellé `Inconnue` uniformisé ; scripts obsolètes corrigés | `scripts/evaluate_demo_data.py`, `smoke_models.py`, `smoke_e2e.py`, `benchmark_pipeline.py` |

Les empreintes ECAPA (192 dimensions) sont incompatibles avec les anciennes empreintes Resemblyzer (256 dimensions). Les anciens profils doivent donc être supprimés puis réenregistrés ; aucune conversion trompeuse n’est tentée.

La règle de production a été mesurée avec le vrai `identify()` : **90,8 %** des voix inscrites correctement nommées, **0,00 %** de mauvaise personne et **0,00 %** de voix inconnue nommée sur le protocole validé. Sur 200 fenêtres à deux voix, **2,0 %** ont reçu un nom (4/200). Ces chiffres viennent de voix anglaises lues dans de bonnes conditions ; une classe réelle donnera probablement plus de résultats `Inconnue` et une erreur de nom reste possible.
