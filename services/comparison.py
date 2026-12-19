"""Compare saved sessions. The page and the PDF both use this single computation."""
from datetime import datetime

UNKNOWN = {"Inconnue", "Inconnu"}


def local_date(result):
    """Session date in the time zone of this computer."""
    return datetime.fromisoformat(result["date"]).astimezone()


def session_title(result):
    """Short name built from the class details, or a generic one."""
    options = result.get("options") or {}
    parts = [options[key] for key in ("matiere", "classe") if options.get(key)]
    return " · ".join(parts) or "Séance sans matière"


def has_name(result):
    options = result.get("options") or {}
    return bool(options.get("matiere") or options.get("classe"))


def session_names(results):
    """Display name by session id. The analysis date is added only when it is
    needed to tell sessions apart: next to a class day ("Mardi") it would be
    read as the date of the class."""
    results = list(results)
    names = {r["id"]: " · ".join(x for x in (session_title(r), (r.get("options") or {}).get("seance")) if x) for r in results}
    count = list(names.values())
    return {r["id"]: names[r["id"]] if has_name(r) and count.count(names[r["id"]]) == 1
            else f'{names[r["id"]]} (analysée le {local_date(r).strftime("%d/%m/%Y %H:%M")})' for r in results}


def summarize(result):
    """Key figures of one session."""
    statistics = result["statistics"]
    speech = sum(s["secondes"] for s in statistics)
    named = sorted((s for s in statistics if s["nom"] not in UNKNOWN), key=lambda s: -s["secondes"])
    options = result.get("options") or {}
    return {
        "id": result["id"],
        "titre": session_title(result),
        "date": result["date"],
        "date_locale": local_date(result).strftime("%d/%m/%Y %H:%M"),
        "professeur": options.get("professeur"),
        "seance": options.get("seance"),
        "duree": result["duree"],
        "parole_secondes": speech,
        "parole_part": 100*speech/result["duree"] if result["duree"] else 0,
        "personnes": len(named),
        "plus_active": named[0]["nom"] if named else None,
        "inconnue_part": sum(s["participation"] for s in statistics if s["nom"] in UNKNOWN),
        "niveau_dbfs": result["acoustics"]["dbfs"],
        "depassements": len(result["alerts"]),
    }


def compare(results):
    """Figures side by side, oldest session first."""
    ordered = sorted(results, key=local_date)
    names = session_names(ordered)
    sessions = [summarize(r) | {"nom": names[r["id"]]} for r in ordered]
    cells = []
    for r in ordered:
        cells.append({s["nom"]: s for s in r["statistics"]})
    voices = {name for row in cells for name in row}
    total = {name: sum(row[name]["secondes"] for row in cells if name in row) for name in voices}
    people = []
    for name in sorted(voices, key=lambda n: (n in UNKNOWN, -total[n], n)):
        people.append({"nom": name, "valeurs": [
            {"secondes": row[name]["secondes"], "participation": row[name]["participation"], "prises": row[name]["prises"]}
            if name in row else None for row in cells]})
    return {"sessions": sessions, "personnes": people, "constats": findings(sessions, people)}


def findings(sessions, people):
    """Plain facts between the first and the last session; no interpretation."""
    first, last = sessions[0], sessions[-1]
    lines = []
    for person in people:
        a, b = person["valeurs"][0], person["valeurs"][-1]
        if person["nom"] in UNKNOWN:
            continue
        if a and b:
            change = b["participation"]-a["participation"]
            word = "stable" if abs(change) < 1 else "en hausse" if change > 0 else "en baisse"
            lines.append(f'{person["nom"]} : participation {word}, de {a["participation"]:.0f} % à {b["participation"]:.0f} %.')
        elif b:
            lines.append(f'{person["nom"]} : parle dans la dernière séance, pas dans la première.')
        elif a:
            lines.append(f'{person["nom"]} : parle dans la première séance, pas dans la dernière.')
    lines.append(f'Temps de parole total : {first["parole_part"]:.0f} % de la première séance, {last["parole_part"]:.0f} % de la dernière.')
    lines.append(f'Voix « Inconnue » : {first["inconnue_part"]:.0f} % de la parole dans la première séance, {last["inconnue_part"]:.0f} % dans la dernière.')
    return lines
