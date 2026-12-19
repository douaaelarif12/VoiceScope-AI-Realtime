import copy
import pytest
import server
from services.comparison import compare, session_names
from services.pdf_report import comparison_pdf, session_pdf
from test_api import analyze, client  # noqa: F401  (pytest fixture)


def person(nom, secondes, participation):
    return {"nom": nom, "secondes": secondes, "prises": 2, "participation": participation,
            "niveau_moyen_dbfs": -25., "pic_dbfs": -10., "part_bruit": participation}


def rich(base, key, date, people):
    """A saved silent analysis completed with speech, to test the figures."""
    r = copy.deepcopy(base)
    segments = [{"debut": i*1., "fin": i+.9, "texte": "سلام <b>&" if i else "Bonjour à tous", "dbfs": -25., "locuteur": p["nom"],
                 "raison": None, "scores": {p["nom"]: .8}} for i, p in enumerate(people)]
    r.update(id=key, date=date, duree=100., statistics=people, segments=segments, transcriptions=segments,
             alerts=[{"debut": 3., "fin": 7., "seuil_dbfs": -20.}],
             events=[{"debut": 0., "fin": 2., "categorie": "Laughter", "score": .7, "modele": "YAMNet"}])
    return r


@pytest.fixture
def pair(client):  # noqa: F811
    base = analyze(client).json()
    new = rich(base, "new", "2026-12-14T09:00:00+00:00", [person("Douaa", 20, 40.), person("Aya", 30, 60.)])
    old = rich(base, "old", "2026-12-07T09:00:00+00:00", [person("Douaa", 30, 75.), person("Inconnue", 10, 25.)])
    server.results.update({"new": new, "old": old})
    return new, old


def test_compare_orders_sessions_and_aligns_people(pair):
    data = compare(pair)
    assert [s["id"] for s in data["sessions"]] == ["old", "new"]
    assert [x["nom"] for x in data["personnes"]] == ["Douaa", "Aya", "Inconnue"]
    values = {x["nom"]: x["valeurs"] for x in data["personnes"]}
    assert [v["participation"] for v in values["Douaa"]] == [75., 40.]
    assert values["Aya"][0] is None and values["Inconnue"][1] is None
    assert data["sessions"][0]["parole_part"] == 40 and data["sessions"][0]["personnes"] == 1
    assert "Douaa : participation en baisse, de 75 % à 40 %." in data["constats"]
    assert "Aya : parle dans la dernière séance, pas dans la première." in data["constats"]


def test_comparison_endpoints(client, pair):  # noqa: F811
    assert client.get("/api/comparaison?ids=new&ids=old").json()["sessions"][0]["id"] == "old"
    pdf = client.get("/api/comparaison/pdf?ids=new&ids=old")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert client.get("/api/comparaison?ids=new").status_code == 422
    assert client.get("/api/comparaison?ids=new&ids=new").status_code == 422
    assert client.get("/api/comparaison?ids=new&ids=absent").status_code == 404
    assert client.get("/api/comparaison?"+"&".join(f"ids={i}" for i in range(11))).status_code == 422


def test_pdfs_accept_silent_and_crowded_sessions(client, pair):  # noqa: F811
    silent = next(iter(server.results.values()))
    assert session_pdf(pair[0]).startswith(b"%PDF")
    assert comparison_pdf([silent, silent | {"id": "x"}]).startswith(b"%PDF")
    crowd = [rich(silent, str(i), f"2026-12-{i+1:02d}T09:00:00+00:00",
                  [person(f"Personne au nom très long {k}", 5, 5.) for k in range(20)]) for i in range(10)]
    assert session_pdf(crowd[0]).startswith(b"%PDF")
    assert comparison_pdf(crowd).startswith(b"%PDF")


def test_session_names_show_the_analysis_date_only_when_needed(pair):
    new, old = copy.deepcopy(pair)
    assert all("analysée le" in n for n in session_names([new, old]).values())
    new["options"].update(matiere="Réseau", seance="Jeudi")
    old["options"].update(matiere="Base de données", seance="Mardi")
    assert session_names([new, old]) == {"new": "Réseau · Jeudi", "old": "Base de données · Mardi"}
    old["options"].update(matiere="Réseau", seance="Jeudi")
    names = session_names([new, old])
    assert names["new"].startswith("Réseau · Jeudi (analysée le 14/12/2026") and names["old"] != names["new"]
