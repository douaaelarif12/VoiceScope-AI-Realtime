"""Exports use the server's immutable analysis snapshot."""
import csv
import io
import json
from pathlib import Path


# French display names; a class without translation keeps its AudioSet name.
SOUND_NAMES = json.loads((Path(__file__).resolve().parent/"assets"/"sons_fr.json").read_text(encoding="utf-8"))


def csv_safe(value):
    text = str(value if value is not None else "")
    return "'"+text if text.lstrip().startswith(("=","+","-","@")) else text


META_FIELDS = (("professeur","Professeur"),("classe","Classe"),("matiere","Matière"),
               ("salle","Salle"),("seance","Séance"))


def metadata_lines(result):
    options = result.get("options") or {}
    return [f"{label} : {options[key]}" for key, label in META_FIELDS if options.get(key)]


def export(result, format):
    if format == "json":
        return json.dumps(result,ensure_ascii=False,allow_nan=False,indent=2).encode(), "application/json"
    if format == "txt":
        lines = ["VoiceScope AI - Transcription", result["date"], *metadata_lines(result), *result["warnings"], ""]
        lines += [f'{s["locuteur"]} [{s["debut"]:.2f} - {s["fin"]:.2f} s]'+
                  (f' ({s["raison"]})' if s["raison"] else '')+f'\n{s["texte"]}\n' for s in result["transcriptions"]]
        return "\n".join(lines).encode("utf-8"), "text/plain; charset=utf-8"
    if format == "csv":
        stream = io.StringIO(newline="")
        writer = csv.writer(stream,delimiter=";")
        writer.writerow(["type","debut_s","fin_s","locuteur_ou_categorie","texte","dbfs","scores","observation"])
        for kind, rows in (("parole",result["segments"]),("transcription",result["transcriptions"]),("son",result["events"]),("alerte",result["alerts"])):
            for s in rows:
                writer.writerow([kind,s["debut"],s["fin"],csv_safe(s.get("locuteur") or SOUND_NAMES.get(s.get("categorie"),s.get("categorie",""))),
                                 csv_safe(s.get("texte","")),s.get("dbfs",s.get("seuil_dbfs","")),
                                 csv_safe(json.dumps(s.get("scores",s.get("score","")),ensure_ascii=False)),csv_safe(s.get("raison",""))])
        return ("\ufeff"+stream.getvalue()).encode("utf-8"), "text/csv; charset=utf-8"
    if format != "pdf":
        raise ValueError("Format inconnu")
    from services.pdf_report import session_pdf  # PDF libraries are optional.
    return session_pdf(result), "application/pdf"
