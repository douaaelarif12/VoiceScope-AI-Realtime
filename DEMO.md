# VoiceScope class demo

## Before the session

1. Use the Windows laptop with the tested `.venv` and `frontend\node_modules`.
2. Double-click `lancer.bat`. It builds the frontend when npm and
   `frontend\node_modules` exist (otherwise it serves `frontend\dist`) and
   starts the local API.
3. Open `http://localhost:8000` right away: models warm up in the background
   (about 35 s on the test laptop once weights are cached; several minutes on
   the very first launch). Wait for `MODEL_STARTUP ... ready=True` in the
   launcher window or for the "Préchauffage" banner to disappear. A red
   model-status banner means the app is degraded; do not present speaker
   attribution as working while it is visible.
4. In Settings, confirm the model checks are green. Keep the launcher window
   open during the demo.

## Suggested order

1. In **Settings**, set the language to **English** or **Automatique**: the
   bundled sample is mostly English. Forcing French on it produces a poor
   transcript (that is a correct demonstration of Whisper's limits, not a bug).
   Then open **Audio Analysis** and click **Charger l’échantillon de démonstration**.
   The bundled WAV is synthetic: it demonstrates the analysis flow, not
   classroom detection quality or real speaker identification.
2. Click **Lancer l’analyse**. Show transcription, acoustic graphs, sound
   events, and the available report exports.
3. If profiles are part of the presentation, enroll only consenting
   participants (the consent checkbox is mandatory) using separate, quiet
   10–15 second recordings. A take needs 6 seconds of detected speech and the
   profile needs 12 seconds in total before it is used. Do not enroll
   the synthetic fallback sample as a real person.
4. Use **Voice Profiles** and **Analytics** to show the enrolled profiles and
   analysis outputs.
5. Demonstrate the live microphone last, after confirming the selected input
   device and level. Keep the room quiet and speakers near the microphone.

## If the microphone fails

Return to **Audio Analysis**, click **Charger l’échantillon de démonstration**,
then click **Lancer l’analyse**. Tell the audience it is a synthetic fallback
used to demonstrate the software path; do not describe it as a recording of
the class.

## If a model is unavailable

Read the visible model banner and launcher error. Retry **Actualiser** once. If
the status remains degraded, restart `lancer.bat` once and wait for startup
again. Do not claim a successful model result or use a partial result as
evidence of speaker accuracy. The prepared sample still requires the models
reported by the status check.

## Do not do live

- Do not use overlapping speech to demonstrate speaker identity.
- Avoid utterances shorter than 3 seconds for attribution; clips below
  1 second are always labelled **Inconnue**. These are engineering limits, not
  guarantees of accuracy above those durations.
- Similar voices, distant microphones, and classroom reverberation have not
  been evaluated with participant recordings.
- Do not interpret dBFS as calibrated room sound pressure (dB SPL).
- Do not treat the synthetic WAV or its enrollment as a valid accuracy test.
- Keep participant recordings and biometric profiles local; enroll only with
  explicit consent.

## Participant-data evaluation (not yet run)

No participant recordings are currently present in `data\demo`. Add separate
enrollment and held-out recordings in this layout:

```text
data/demo/
  Speaker A/
    enroll/
      enroll-01.wav
    heldout/
      heldout-01.wav
  Speaker B/
    enroll/
      enroll-01.wav
    heldout/
      heldout-01.wav
  unknown/
    heldout/
      unknown-01.wav
  mixed.wav
  room-noise.wav
```

Use at least two enrolled speakers, at least one held-out clip per speaker,
and clips from un-enrolled voices under `unknown\heldout` to select a threshold
with zero unknown false positives. Use 10–15 second enrollment takes containing
at least 6 seconds of detected speech; a usable profile needs 12 seconds total.
`mixed.wav` produces predictions only: accuracy requires ground-truth
speaker/time labels.
`room-noise.wav` should be
an actual room recording; the script mixes it at the requested SNR, which is
not a calibrated dB SPL measurement.

Run the local evaluation after adding the recordings:

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_demo_data.py --data data\demo --noise-file data\demo\room-noise.wav --noise-snr-db 10
```

With empty Settings fields, the current ECAPA calibration is **0.55** with a
margin of **0.05** (Resemblyzer optionnel : 0.80 / 0.05). The evaluator reads
the calibration of the active model, tunes a candidate on half of the held-out
clips and reports accuracy on the other half. Do not report it as the best
threshold for classroom participants until real held-out and unknown clips
have been evaluated.

## Rehearsal checks

```powershell
.\.venv\Scripts\python.exe scripts\smoke_models.py
.\.venv\Scripts\python.exe scripts\smoke_e2e.py
```

The end-to-end rehearsal uses the bundled synthetic WAV and real local models.
It validates startup, enrollment plumbing, analysis, persistence, and exports;
it does not replace the participant-data evaluation above.
