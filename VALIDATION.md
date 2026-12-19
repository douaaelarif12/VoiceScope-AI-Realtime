# Vérifications effectuées

## 13 décembre 2026 — branche `fix/audit-corrections`

Poste : Windows 11 Pro, Python 3.12, Node 24.17, CPU seulement, **Windows Application Control actif** (il bloque les DLL de PyAV et de TensorFlow).

### Calibration de l’identification vocale

Mesure sur LibriSpeech `dev-clean` : 40 locuteurs, fenêtres de 3 s, 3 locuteurs inscrits et 37 inconnus. Ces voix anglaises lues dans de bonnes conditions ne représentent pas une salle de classe réelle.

| Moteur | Seuil du benchmark (≤ 1 % d’erreur) | Noms corrects | Mauvaise personne | Inconnu nommé |
|---|---:|---:|---:|---:|
| ECAPA-TDNN | 0,48 | 96,0 % | 0,00 % | 0,06 % |
| Resemblyzer | 0,80 | 87,7 % | 0,00 % | 0,05 % |

La production retient un seuil ECAPA de **0,55**, une marge de **0,05** et un plancher local de **0,40** : aucune sous-fenêtre de 1,5 s ne doit descendre sous ce plancher pour la personne choisie, et toute sous-fenêtre qui désigne une autre personne refuse le nom. Le vrai `identify()` mesure **90,8 %** de voix inscrites bien nommées sur le protocole validé (120 extraits de 3 s, 40 tirages de 3 inscrits), **0,00 %** de mauvaise personne et **0,00 %** de voix inconnue nommée. Sur 200 fenêtres composées de deux voix (1,5+1,5 s ou 2+1 s), **2,0 %** ont encore reçu un nom (4/200). Une exécution complémentaire de `real2.py` sur 320 clips a obtenu 91,6 % de voix inscrites bien nommées.

Ces résultats concernent des voix anglaises lues dans de bonnes conditions. En classe réelle, la distance au microphone, le bruit, la réverbération et les voix simultanées produiront probablement davantage de résultats `Inconnue`. Le contrôle de sous-fenêtres ne sépare pas les sources et une erreur de nom reste possible : il ne s’agit pas d’une reconnaissance parfaite.

| Commande | Résultat exact |
|---|---|
| `python -m pytest -q` (et désormais `pytest -q`) | `74 passed, 1 warning` |
| `npm test` (Vitest) | `Tests 7 passed (7)` |
| `npm run build` | `✓ built` (bundle principal 192,60 ko, graphiques 376,91 ko) |
| `npm audit` après `npm ci` | `found 0 vulnerabilities` |
| `python scripts/smoke_models.py` (WAV synthétique livré) | Silero, ECAPA 192 dimensions, Whisper tiny/base/small et YAMNet : tous `ok` |
| `python scripts/smoke_e2e.py` (modèles réels) | `"status": "PASS"` : enrôlement HTTP 200, analyse HTTP 200, VAD `silero`, Whisper `faster-whisper`, classification `YAMNet (ONNX)`, `warnings: []`, exports JSON 1,90 Mo / CSV 3,2 ko / TXT 1,1 ko / PDF 170 ko |
| `python scripts/benchmark_pipeline.py` | Toutes les étapes `ok`, API analyse et direct HTTP 200, ECAPA chargé (192 dimensions), `warnings: []` |
| Serveur réel et interface Chrome | API connectée, les 6 modèles `ok`, écrans Settings et Voice Profiles vérifiés, aucune erreur ni alerte console |

Avant correction, sur le même poste : préchauffage bloquant d'environ 4 minutes, puis `DEMO BLOCKED OR DEGRADED` (Silero remplacé par WebRTC, YAMNet en échec car TensorFlow bloqué).

Analyse réelle de l'échantillon synthétique de démonstration (30 s, majoritairement en anglais), Whisper `base` :

- langue `auto` : langue détectée `en`, 10 phrases correctes (« We will listen to this short explanation and identify the speaker. », …), 18,3 s de traitement ;
- langue forcée `fr` : transcription française approximative d'un audio anglais, sans boucle. Avant correction, Whisper produisait des boucles (« de l'esprit de l'esprit de l'esprit… ») car le repli en température était désactivé ;
- YAMNet : un seul événement `Speech` fusionné (0–30 s) au lieu de 62 lignes.

**Ce que ces essais ne prouvent pas** : l'échantillon est synthétique et `smoke_e2e.py` enrôle puis analyse le même audio. Aucune précision d'identification, aucun WER français/arabe/darija ni F1 de sons de classe n'est mesuré. `lancer.bat` a été corrigé (recherche de `..\.venv`, build livré sans npm, fins de ligne CRLF) mais n'a pas été exécuté pendant ces vérifications. Le micro et la capture AudioWorklet n'ont pas été testés avec un vrai microphone.

### Identification en direct (14 décembre 2026)

Chaque bloc de 5 s est d'abord jugé seul. S'il ne permet pas de nommer la personne (souvent moins d'une seconde de parole), le serveur réessaie avec les 4 dernières secondes de parole des blocs précédents. Les mêmes règles s'appliquent : seuil, marge, et plancher sur chaque sous-fenêtre de 1,5 s. Un changement de voix dans ce contexte donne donc « Inconnue », jamais un autre nom.

Mesures obtenues en rejouant les fichiers dans `/api/transcription-live`, bloc par bloc :

| Test | Résultat |
|---|---|
| Une seule voix (Amina) qui parle par bouts de 0,9 s séparés de 1,3 s de silence, 52,7 s | 11 blocs sur 11 nommés Amina, dont 5 grâce au contexte |
| Conversation à 4 voix (`conversation_test.wav`, 65,7 s) | 7 blocs nommés, tous corrects ; voix inconnue toujours « Inconnue » ; blocs à deux voix refusés ; 0 erreur de nom |

### Transcription de la darija

Corpus : 60 clips tirés au hasard (graine 7) du split `test` de DVOICE v1.1 darija ([BrunoHays/DVOICEv1.1-Darija](https://huggingface.co/datasets/BrunoHays/DVOICEv1.1-Darija), révision `da9cb9f1`, CC-BY-4.0), 249,5 s, transcriptions en écriture arabe. Langue forcée `ar`, faster-whisper int8, beam 5, CPU. Normalisation avant calcul : diacritiques, formes d’alif, ى/ي, ة/ه et ponctuation unifiées. Script : `C:\vsr\darija-eval\scripts\evaluate.py` (hors dépôt).

| Modèle | WER | CER | Temps / durée audio |
|---|---|---|---|
| Whisper `small` standard + amorce darija (avant) | 97,5 % | 61,0 % | 1,25 |
| [ayb98top/my-moroccan-darija-whisper](https://huggingface.co/ayb98top/my-moroccan-darija-whisper) (retenu) | **39,4 %** | **22,8 %** | 1,22 |
| [ychafiqui/whisper-small-darija](https://huggingface.co/ychafiqui/whisper-small-darija) | 78,7 % | 47,4 % | 1,39 |

Limites : le modèle retenu a été affiné sur DVOICE (v2.0) ; un chevauchement avec ces clips de test n’est pas exclu, le chiffre peut donc être optimiste. Les clips DVOICE sont courts et lus, pas des échanges de classe bruités. Observé aussi : avec Whisper standard, l’amorce darija ressortait parfois telle quelle dans la transcription (« كما نطقت دون ترجمة… »), et le mode `darija` seul traduisait une phrase française en anglais. Le modèle retenu n’utilise pas d’amorce.

Essai mixte par l’API (`/api/analyse`, mode `darija_fr`, 3 clips DVOICE + une phrase française de synthèse Windows) : la phrase française est restituée exactement, en alphabet latin ; deux clips darija sur trois sont quasi exacts, le troisième (un mot isolé) est faux. Direct : 4 à 8 s de calcul par bloc de 5 s en darija (contre 1,5 s en français avec `tiny`), donc un léger retard possible pendant l’enregistrement. Aucune mesure sur de la darija réelle de classe ni sur des phrases mêlant les deux langues au milieu d’une même phrase.

## Historique : 6 décembre 2026 (version initiale)

Les fichiers cités ci-dessous (`output/…`, `tmp/…`) sont exclus du dépôt par `.gitignore` : ces preuves ne sont pas consultables depuis GitHub. Certaines affirmations décrivent l'ancien comportement : la phrase « reste indéterminée » correspond à l'ancien seuil caché `max(0.62, seuil − 0.10)` ; `smoke_e2e.py` utilise désormais l'échantillon de démonstration et non `jfk.flac`.

### Résultat vérifiable

- **48 tests Python réussis**, dernière exécution : 5,45 s, Python 3.12.10 sous Windows. Commande : `.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider --tb=short`.
- **Compilation Vite réussie** : bundle principal 185,82 ko et graphiques différés 376,91 ko (tailles avant gzip).
- **Audit npm : 0 vulnérabilité signalée** lors de l'installation verrouillée et de l'audit des dépendances de production.
- Lors du parcours navigateur du 17 octobre 2026 : interface réellement ouverte, import d'un fichier WAV public, conversion navigateur, appel API, mesures, timeline, statistiques et historique vérifiés. Console navigateur : aucune erreur ni alerte React relevée lors de ce parcours.
- Affichage inspecté sur desktop et à 390 × 844 pour la page Settings lors de la validation du 17 octobre 2026. La capture `output/interface-finale.jpg` montre l'application prête à recevoir les profils. `output/dashboard.jpg` montre l'analyse acoustique réelle du fichier public de parole/sifflement.
- PDF rendus avec Poppler puis inspectés visuellement lors de la validation du 17 octobre 2026 : graphiques, tableaux, pagination, français et court texte arabe de test. Rapport réel de validation disponible sous `output/pdf/validation-public-audio.pdf`.

### Tests automatisés

Les tests portent sur décodage WAV, stéréo/rééchantillonnage, fichiers vides/incompatibles/non finis/hors durée, sinus 1 kHz, FFT/STFT, centroïde, RMS/dBFS, silence, alertes consécutives, rejet d'inconnus et de profils ambigus, voix différentes simulées, fenêtres vocales suffisamment longues, imports atomiques, nombre de profils illimité, validation API, historique borné et restauré après rechargement, suppression persistante, erreurs de dépendances simulées, schémas OpenAPI, quatre exports, protection CSV, catégories YAMNet simulées et timestamps, calcul des métriques, migration des profils historiques, chiffrement DPAPI, limite des requêtes sans Content-Length et rejet d'un enrôlement non vocal.

Les tests utilisant des modèles simulés contrôlent la logique. Ils ne mesurent aucune précision IA.

### Modèles réellement exécutés

Fichiers publics du [tutoriel officiel YAMNet](https://www.tensorflow.org/hub/tutorials/yamnet) :

- `miaow_16k.wav` : Silero ne détecte aucune parole ; Whisper tiny renvoie un texte vide. YAMNet produit notamment `Cat`, `Animal`, `Caterwaul` et `Inconnu`.
- `speech_whistling2.wav` : Silero détecte de la parole ; Resemblyzer produit un vecteur de 256 dimensions ; Whisper tiny renvoie une transcription ; YAMNet produit `Speech`, `Whistle`, `Whistling` et ponctuellement `Bird`.

Le résultat `Bird` illustre une confusion réelle : ces essais ne prouvent pas la fiabilité sur des bruits de classe. Les scores ne sont pas calibrés. Les détails des essais sont conservés localement dans `tmp/model-smoke.json` et le script reproductible est `scripts/smoke_models.py`.

### Essai complet de l'API avec modèles réels

Entrée : [extrait public `jfk.flac` du dépôt Whisper](https://github.com/openai/whisper/blob/main/tests/jfk.flac), durée 11 s.

Le script `scripts/smoke_e2e.py` utilise un dossier de profils temporaire indépendant. Il ne crée aucun profil dans votre application courante.

1. Enrôlement sur les six premières secondes, avec 3,754 s de parole retenues par Silero : HTTP 200.
2. Sauvegarde chiffrée DPAPI et rechargement du profil : réussis.
3. Analyse complète avec Resemblyzer, Silero, Whisper tiny anglais et YAMNet : aucune capacité indisponible dans `warnings`.
4. 6,668 s estimées attribuées au profil de test ; 1,124 s restent inconnues. La phrase complète reste indéterminée puisqu'elle traverse ces attributions différentes.
5. Transcription obtenue : « And so my fellow Americans, ask not what your country can do for you, ask what you can do for your country. »
6. Classification : `Speech` et `Inconnu`.
7. Exports JSON, CSV, TXT et PDF : HTTP 200, contenus non vides ; PDF d'environ 156 ko.
8. Temps d'analyse observé sur ce seul passage : **37,12 s**, incluant les chargements de modèles dans ce processus. Ce n'est ni une moyenne de performance ni une garantie de latence.

**Cet essai n'est pas un benchmark** : l'enrôlement recouvre une partie de l'audio analysé. Aucun taux d'accuracy, WER ou F1 n'en est déduit. Les résultats détaillés sont dans `tmp/e2e-summary.json` et `tmp/e2e-result.json`.

## Ce qui reste à vérifier avec les participants

- Précision sur les trois locuteurs réels, inconnus distincts et conditions acoustiques de la salle.
- Qualité de transcription française et arabe : les options sont implémentées, mais les essais vocaux réels effectués ici sont en anglais, avec Whisper tiny. Les modèles base/small ne sont pas validés ici.
- Reconnaissance des applaudissements, rires, frottements et coups avec un corpus réel de classe. Ne pas interpréter automatiquement une catégorie sonore comme une chaise ou une table.
- Microphone physique et autorisations navigateur : la capture existante a été conservée et sécurisée, mais aucun enregistrement du microphone utilisateur n'a été effectué.
- Chevauchement de voix : absence de séparation de sources. Les sous-fenêtres détectent certaines instabilités, pas tous les mélanges.
- Seuils de similarité et d'alerte à régler sur des enregistrements de validation distincts.
- Les mesures restent numériques en dBFS ; aucun niveau dB SPL n'est testé ou annoncé.

Le protocole et le script de mesure sont décrits dans `README.md`. Les métriques absentes restent `null`.

### Incidents résolus (version initiale)

- Installation Windows de `webrtcvad` nécessitant C++ : remplacée par `webrtcvad-wheels`, installation Resemblyzer sans réinstaller ses anciennes dépendances.
- TensorFlow Hub et suppression de `pkg_resources` : borne `setuptools>=77,<81` ajoutée et testée.
- Dépendance pair `react-is` ajoutée pour Recharts ; Vite mis à jour après l'audit initial.
- Veto vocal excessif causé par des queues de fenêtres trop courtes : comparaison uniquement de fenêtres complètes d'au moins 1,5 s, avertissement explicite sur les segments plus courts.
- Restrictions du bac à sable sur les dossiers temporaires, sockets et DPAPI : vérifications finales réalisées sous le compte Windows via les outils autorisés.
- Un contrôle automatique d'approbation a temporairement échoué sur une limite d'utilisation ; l'étape a ensuite été autorisée et exécutée. Aucun blocage d'installation restant.
