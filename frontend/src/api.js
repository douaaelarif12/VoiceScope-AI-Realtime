async function lire(r) {
  if (!r.ok) {
    let msg = `Erreur HTTP ${r.status}`;
    try {
      msg = (await r.json()).detail || msg;
    } catch {}
    throw new Error(typeof msg === "string" ? msg : "Requête invalide");
  }
  return r.json();
}
const upload = (url, fields) => {
  const body = new FormData();
  // null/undefined = let the server use its calibrated default.
  Object.entries(fields).forEach(([key, value]) => {
    if (value !== null && value !== undefined) body.append(key, value);
  });
  return fetch(url, { method: "POST", body }).then(lire);
};
export const api = {
  etat: (verifier = false) =>
    fetch(verifier ? "/api/etat?verifier=true" : "/api/etat").then(lire),
  personnes: () => fetch("/api/personnes").then(lire),
  ajouter: (nom, audio, consentement) =>
    upload("/api/personnes", { nom, audio, consentement: String(!!consentement) }),
  supprimer: (nom) =>
    fetch(`/api/personnes/${encodeURIComponent(nom)}`, {
      method: "DELETE",
    }).then(lire),
  importer: (fichier) => upload("/api/voix/import", { fichier }),
  analyser: (audio, options) => upload("/api/analyse", { audio, ...options }),
  transcrireDirect: (audio, options, offset) =>
    upload("/api/transcription-live", {
      audio,
      // Keep live CPU latency bounded; the final analysis still uses the
      // higher-quality model selected in Settings.
      modele: "tiny",
      langue: options.langue,
      offset,
      seuil: options.seuil,
      ecart: options.ecart,
    }),
  sessions: () => fetch("/api/sessions").then(lire),
  session: (id) => fetch(`/api/sessions/${id}`).then(lire),
  deleteAllSessions: () =>
    fetch("/api/sessions", { method: "DELETE" }).then(lire),
  deleteSession: (id) =>
    fetch(`/api/sessions/${id}`, { method: "DELETE" }).then(lire),
  updateContext: (id, context) =>
    fetch(`/api/sessions/${id}/contexte`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(context),
    }).then(lire),
  download: async (id, format) => {
    const r = await fetch(`/api/sessions/${id}/export/${format}`);
    if (!r.ok) return lire(r);
    const url = URL.createObjectURL(await r.blob()),
      a = document.createElement("a");
    a.href = url;
    a.download = `voicescope-${id}.${format}`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  },
};
