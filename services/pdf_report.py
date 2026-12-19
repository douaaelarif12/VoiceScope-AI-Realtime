"""PDF layout: the summary comes first, the technical details go to an annex."""
import io
import os
from pathlib import Path
from xml.sax.saxutils import escape
import numpy as np
from PIL import Image as PILImage
from reportlab.graphics.shapes import Drawing, Line, PolyLine, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
from .comparison import UNKNOWN, compare, has_name, summarize
from .reports import SOUND_NAMES

MARGIN = 42
WIDTH = A4[0]-2*MARGIN
INK, MUTED, LINE, PAPER = (colors.HexColor(c) for c in ("#1C1917", "#57534E", "#D6D3CD", "#F6F4EF"))
ACCENT, NAVY, STONE = (colors.HexColor(c) for c in ("#C2410C", "#1E3A8A", "#A8A29E"))
SERIES = [colors.HexColor(c) for c in ("#1E3A8A", "#C2410C", "#0F766E", "#8FB0EE", "#B45309", "#7C3AED", "#BE185D", "#4D7C0F", "#0E7490", "#57534E")]
LANGUAGES = {"fr": "Français", "ar": "Arabe", "en": "Anglais", "es": "Espagnol", "darija": "Darija", "darija_fr": "Darija + français"}
FONT, BOLD = "VoiceScope", "VoiceScopeBold"


def _fonts():
    candidates = [os.getenv("VOICESCOPE_PDF_FONT", ""), "C:/Windows/Fonts/arial.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"]
    font = next((p for p in candidates if p and Path(p).is_file()), None)
    if not font:
        raise ImportError("Police Unicode manquante : définir VOICESCOPE_PDF_FONT.")
    bold = {"arial.ttf": "arialbd.ttf", "DejaVuSans.ttf": "DejaVuSans-Bold.ttf"}.get(Path(font).name)
    bold = Path(font).with_name(bold) if bold else None
    # Registration is idempotent. No personal content is written to temporary files.
    pdfmetrics.registerFont(TTFont(FONT, font))
    pdfmetrics.registerFont(TTFont(BOLD, str(bold) if bold and bold.is_file() else font))


def _style(name, **kw):
    return ParagraphStyle(name, **{"fontName": FONT, "fontSize": 9, "leading": 13, "textColor": INK, **kw})


BODY = _style("body")
SMALL = _style("small", fontSize=7.5, leading=10.5, textColor=MUTED)
HEAD = _style("head", fontName=BOLD, fontSize=8, leading=11, textColor=colors.white)
STRONG = _style("strong", fontName=BOLD)
H1 = _style("h1", fontName=BOLD, fontSize=14, leading=18, spaceBefore=16, spaceAfter=7, keepWithNext=True)
H2 = _style("h2", fontName=BOLD, fontSize=10, leading=14, spaceBefore=9, spaceAfter=4, keepWithNext=True)
BIG = _style("big", fontName=BOLD, fontSize=14, leading=18)


def shape(value):
    """Arabic letters must be joined and reordered before drawing."""
    value = str(value)
    if any("\u0600" <= c <= "\u06ff" for c in value):
        import arabic_reshaper
        from bidi.algorithm import get_display
        value = get_display(arabic_reshaper.reshape(value))
    return value


def p(value, style=BODY):
    return Paragraph(escape(shape(value)).replace("\n", "<br/>"), style)


def num(value, digits=1):
    return f"{value:.{digits}f}".replace(".", ",")


def clock(seconds):
    return f"{int(seconds//60):02d}:{int(seconds % 60):02d}"


def length(seconds):
    total = round(seconds)
    return f"{total//60} min {total%60:02d} s" if total >= 60 else f"{total} s"


def grid(rows, widths, extra=()):
    """Data table with a dark header row repeated on every page."""
    table = Table(rows, colWidths=widths, repeatRows=1, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), INK), ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PAPER]),
        ("LINEBELOW", (0, 0), (-1, -1), .3, LINE),
        ("LEFTPADDING", (0, 0), (-1, -1), 6), ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 4), ("BOTTOMPADDING", (0, 0), (-1, -1), 4), *extra]))
    return table


def cards(items, columns=3):
    """Key figures: small label above a large value."""
    cells = [[p(label, SMALL), p(value, BIG)] for label, value in items]
    cells += [""]*(-len(cells) % columns)
    table = Table([cells[i:i+columns] for i in range(0, len(cells), columns)], colWidths=[WIDTH/columns]*columns, hAlign="LEFT")
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), PAPER), ("INNERGRID", (0, 0), (-1, -1), 4, colors.white),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 7), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    return table


def details(pairs):
    """Class details on two columns; empty fields are left out."""
    cells = [p(f"{label} : {value}") for label, value in pairs if value]
    cells += [""]*(len(cells) % 2)
    table = Table([cells[i:i+2] for i in range(0, len(cells), 2)], colWidths=[WIDTH/2]*2, hAlign="LEFT")
    table.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 2),
                               ("BOTTOMPADDING", (0, 0), (-1, -1), 2), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return table


def curve(data, x, y, xlabel, color=NAVY, digits=0, height=130):
    drawing = Drawing(WIDTH, height)
    left, bottom, right, top = 40, 26, WIDTH-8, height-8
    drawing.add(Rect(0, 0, WIDTH, height, fillColor=PAPER, strokeColor=None))
    if not data:
        return drawing
    lo, hi = min(float(v[y]) for v in data), max(float(v[y]) for v in data)
    x0, x1 = min(v[x] for v in data), max(v[x] for v in data)
    for k in range(5):
        level, at = lo+(hi-lo)*k/4, bottom+(top-bottom)*k/4
        drawing.add(Line(left, at, right, at, strokeColor=LINE, strokeWidth=.4))
        drawing.add(String(left-5, at-2.5, num(level, digits), fontName=FONT, fontSize=7, fillColor=MUTED, textAnchor="end"))
        drawing.add(String(left+(right-left)*k/4, bottom-11, num(x0+(x1-x0)*k/4, 0), fontName=FONT, fontSize=7,
                           fillColor=MUTED, textAnchor="start" if k == 0 else "end" if k == 4 else "middle"))
    drawing.add(String((left+right)/2, 4, xlabel, fontName=FONT, fontSize=7, fillColor=MUTED, textAnchor="middle"))
    points = []
    for v in data:
        points += [left+(v[x]-x0)/max(x1-x0, 1e-9)*(right-left), bottom+(float(v[y])-lo)/max(hi-lo, 1e-9)*(top-bottom)]
    if len(points) >= 4:
        drawing.add(PolyLine(points, strokeColor=color, strokeWidth=.9))
    return drawing


def short(name, size=18):
    return shape(name if len(name) <= size else name[:size-1]+"…")


def partition(result):
    """Who speaks when: one line per voice."""
    rows = [s["nom"] for s in sorted(result["statistics"], key=lambda s: (s["nom"] in UNKNOWN, -s["secondes"]))]
    height, left, right = 22*len(rows)+22, 100, WIDTH-8
    drawing = Drawing(WIDTH, height)
    drawing.add(Rect(0, 0, WIDTH, height, fillColor=PAPER, strokeColor=None))
    duration = max(result["duree"], 1e-9)
    for i, name in enumerate(rows):
        y = height-22*(i+1)
        drawing.add(String(8, y+5, short(name), fontName=BOLD, fontSize=8, fillColor=INK))
        drawing.add(Line(left, y+8, right, y+8, strokeColor=LINE, strokeWidth=.5))
        color = STONE if name in UNKNOWN else SERIES[i % len(SERIES)]
        for s in result["segments"]:
            if s["locuteur"] == name:
                drawing.add(Rect(left+s["debut"]/duration*(right-left), y+2, max((s["fin"]-s["debut"])/duration*(right-left), 1), 12,
                                 fillColor=color, strokeColor=None))
    for k in range(5):
        drawing.add(String(left+(right-left)*k/4, 6, clock(duration*k/4), fontName=FONT, fontSize=7, fillColor=MUTED,
                           textAnchor="start" if k == 0 else "end" if k == 4 else "middle"))
    return drawing


def spectrogram(acoustics):
    heat = np.asarray(acoustics["spectrogram"]["db"])
    level = np.clip((heat[::-1]+100)/100, 0, 1)
    rgb = np.stack([20+95*level, 20+195*level, 45+190*level], axis=-1).astype(np.uint8)
    buffer = io.BytesIO()
    PILImage.fromarray(rgb).save(buffer, format="PNG")
    buffer.seek(0)
    return Image(buffer, width=WIDTH, height=150)


def build(story, title, subtitle):
    """Common page frame: title band on page one, numbered footer everywhere."""
    output = io.BytesIO()

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setStrokeColor(LINE)
        canvas.line(MARGIN, 36, A4[0]-MARGIN, 36)
        canvas.setFont(FONT, 7.5)
        canvas.setFillColor(MUTED)
        canvas.drawString(MARGIN, 24, f"VoiceScope AI · {title} · données traitées sur ce poste")
        canvas.drawRightString(A4[0]-MARGIN, 24, f"Page {doc.page}")
        canvas.restoreState()

    def first(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(INK)
        canvas.rect(0, A4[1]-82, A4[0], 82, stroke=0, fill=1)
        canvas.setFillColor(ACCENT)
        canvas.rect(0, A4[1]-86, A4[0], 4, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont(BOLD, 20)
        canvas.drawString(MARGIN, A4[1]-44, title)
        canvas.setFont(FONT, 10)
        canvas.drawString(MARGIN, A4[1]-64, shape(subtitle if len(subtitle) <= 95 else subtitle[:94]+"…"))
        canvas.restoreState()
        footer(canvas, doc)

    # The page frame adds 6 points of padding on each side.
    SimpleDocTemplate(output, pagesize=A4, rightMargin=MARGIN-6, leftMargin=MARGIN-6, topMargin=40, bottomMargin=50,
                      title=f"VoiceScope AI - {title}", lang="fr").build([Spacer(1, 58), *story], onFirstPage=first, onLaterPages=footer)
    return output.getvalue()


def head(*labels):
    return [p(label, HEAD) for label in labels]


def session_pdf(result):
    _fonts()
    info, options, a = summarize(result), result["options"], result["acoustics"]
    ranked = sorted(result["statistics"], key=lambda s: -s["secondes"])
    story = [details([("Professeur", options.get("professeur")), ("Matière", options.get("matiere")),
                      ("Classe", options.get("classe")), ("Salle", options.get("salle")),
                      ("Séance", options.get("seance")), ("Date de l'analyse", None if has_name(result) else info["date_locale"]),
                      ("Langue", LANGUAGES.get(result["langue"], result["langue"]))])]

    story += [p("1. Résumé", H1), cards([
        ("Durée analysée", length(result["duree"])),
        ("Temps de parole", f'{length(info["parole_secondes"])} ({num(info["parole_part"], 0)} %)'),
        ("Personnes reconnues", info["personnes"]),
        ("A le plus parlé", info["plus_active"] or "—"),
        ("Niveau moyen", f'{num(a["dbfs"])} dBFS'),
        ("Dépassements sonores", info["depassements"])])]

    story.append(p("2. Participation", H1))
    if ranked:
        rows = [head("Rang", "Personne", "Temps de parole", "Participation", "Prises de parole")]
        rows += [[p(i), p(s["nom"], STRONG), p(f'{num(s["secondes"])} s'), p(f'{num(s["participation"])} %'), p(s["prises"])]
                 for i, s in enumerate(ranked, 1)]
        story += [grid(rows, [40, 171, 100, 100, 100]),
                  KeepTogether([p("Qui parle, et quand", H2), partition(result)])]
        if info["inconnue_part"]:
            story += [Spacer(1, 4), p("« Inconnue » : voix non inscrite, ou reconnaissance trop incertaine pour donner un nom.", SMALL)]
    else:
        story.append(p("Aucune parole détectée."))

    story.append(p("3. Transcription", H1))
    if result["transcriptions"]:
        rows = [head("Début", "Personne", "Texte")]
        for s in result["transcriptions"]:
            # Scores and per-phrase reasons are in the annex table.
            rows.append([p(clock(s["debut"])), p(s["locuteur"], STRONG), p(s["texte"])])
        story.append(grid(rows, [45, 96, 370]))
    else:
        story.append(p("Aucune transcription disponible."))

    story += [p("4. Ambiance sonore", H1),
              KeepTogether([p("Niveau sonore (dBFS) au cours du temps", H2), curve(result["niveaux"], "t", "dbfs", "Temps (secondes)")]),
              p("Sons détectés", H2)]
    if result["events"]:
        sounds = {}
        for e in result["events"]:
            item = sounds.setdefault(SOUND_NAMES.get(e["categorie"], e["categorie"]), [0, 0, 0])
            item[0] += e["fin"]-e["debut"]
            item[1] += 1
            item[2] = max(item[2], e["score"])
        rows = [head("Son", "Durée totale", "Passages", "Score maximal")]
        rows += [[p(n, STRONG), p(f"{num(v[0])} s"), p(v[1]), p(num(v[2], 2))] for n, v in sorted(sounds.items(), key=lambda i: -i[1][0])]
        story.append(grid(rows, [211, 100, 100, 100]))
    else:
        story.append(p("Aucune classification disponible."))
    story.append(p("Dépassements du seuil sonore", H2))
    if result["alerts"]:
        story += [p(f'De {clock(e["debut"])} à {clock(e["fin"])}') for e in result["alerts"]]
    else:
        story.append(p("Aucun dépassement durable."))
    story.append(p(f'Seuil rouge : {num(options["high_dbfs"], 0)} dBFS pendant {num(options["alert_seconds"])} s ; seuil orange : {num(options["moderate_dbfs"], 0)} dBFS.', SMALL))

    def hertz(value):
        return f"{num(value, 0)} Hz" if value is not None else "non définie (silence)"
    story += [PageBreak(), p("5. Annexe technique", H1),
              p(f'Fréquence dominante : {hertz(a["dominant_hz"])} · Centroïde : {hertz(a["centroid_hz"])} · RMS : {num(a["rms"], 4)}'),
              KeepTogether([p("Forme d'onde (enveloppe supérieure)", H2), curve(a["waveform"], "t", "max", "Temps (secondes)", digits=2, height=105)]),
              KeepTogether([p("Répartition des fréquences (dB/Hz)", H2), curve(a["spectrum"], "hz", "power_db", "Fréquence (Hz)", height=115)]),
              KeepTogether([p("Spectrogramme", H2), spectrogram(a),
                            p(f'De 0 Hz (bas) à 8 kHz (haut), de 0 à {num(result["duree"], 0)} s. Sombre : faible ; clair : fort.', SMALL)])]
    if result["segments"]:
        names = [v["nom"] for v in result["profiles"]]
        rows = [head("Intervalle", "Attribué à", "Scores de similarité", "Observation")]
        for s in result["segments"]:
            scores = sorted((s["scores"] or {}).items(), key=lambda i: -i[1])
            text = " · ".join(f"{n} {num(v, 2)}" for n, v in scores[:3]) or "—"
            rows.append([p(f'{clock(s["debut"])} – {clock(s["fin"])}', SMALL), p(s["locuteur"], SMALL), p(text, SMALL), p(s["raison"] or "", SMALL)])
        story += [p("Reconnaissance des voix", H2), grid(rows, [75, 85, 161, 190])]
        if len(names) > 3:
            story.append(p("Les trois meilleurs scores sont affichés.", SMALL))
    threshold = f' · Seuil : {num(options["seuil"], 2)}' if options.get("seuil") is not None else ""
    story += [p("Modèles utilisés", H2),
              p(f'Détection de la parole : {result["vad"]} · Transcription : {"Whisper "+options["modele"] if result["stt"] else "désactivée"} · '
                f'Analyse faite le {info["date_locale"]} · Voix : {options.get("modele_vocal") or "—"}{threshold} · Sons : {result["classifier"]} · Temps de calcul : {num(result["processing_seconds"], 0)} s', SMALL)]
    story.append(KeepTogether([p("6. À lire avec prudence", H1),
                               *[p(f"• {w}", SMALL) for w in result["warnings"]+result["limitations"]]]))
    subtitle = " · ".join(x for x in (info["titre"] if options.get("matiere") or options.get("classe") else None,
                                      options.get("professeur") and f'Professeur {options["professeur"]}', None if has_name(result) else info["date_locale"]) if x)
    return build(story, "Rapport de séance", subtitle)


def grouped_bars(data):
    """Participation (%) of each person, one colour per session."""
    sessions, people = data["sessions"], data["personnes"]
    bar, gap = max(7, 13-len(sessions)), 10
    height = len(people)*(bar*len(sessions)+gap)+14
    left, right = 110, WIDTH-45
    drawing = Drawing(WIDTH, height)
    drawing.add(Rect(0, 0, WIDTH, height, fillColor=PAPER, strokeColor=None))
    y = height-10
    for person in people:
        middle = y-bar*len(sessions)/2
        drawing.add(String(8, middle-3, short(person["nom"]), fontName=BOLD, fontSize=8, fillColor=INK))
        for i, value in enumerate(person["valeurs"]):
            y -= bar
            share = value["participation"] if value else 0
            drawing.add(Rect(left, y+1, max(share/100*(right-left), .6), bar-2, fillColor=SERIES[i % len(SERIES)], strokeColor=None))
            drawing.add(String(left+share/100*(right-left)+4, y+bar/2-2.5, f"S{i+1} · {num(share, 0)} %" if value else f"S{i+1} · absente de la séance",
                               fontName=FONT, fontSize=6.5, fillColor=MUTED))
        y -= gap
    return drawing


def comparison_pdf(results):
    _fonts()
    data = compare(results)
    sessions = data["sessions"]
    rows = [head("", "Séance", "Durée", "Parole", "Personnes", "Niveau", "Dépass.")]
    rows += [[p(f"S{i}", STRONG), p(" · ".join(x for x in (s["nom"], s["professeur"] and f'Pr {s["professeur"]}') if x)), p(length(s["duree"])),
              p(f'{num(s["parole_part"], 0)} %'), p(s["personnes"]), p(f'{num(s["niveau_dbfs"])} dBFS'), p(s["depassements"])]
             for i, s in enumerate(sessions, 1)]
    story = [p("1. Séances comparées", H1), grid(rows, [26, 203, 72, 42, 56, 64, 48]),
             p("2. Ce qui change", H1), *[p(f"• {line}") for line in data["constats"]],
             p("3. Participation par personne", H1)]
    if data["personnes"]:
        chunk = 6  # Wider tables would not fit on an A4 page.
        for start in range(0, len(sessions), chunk):
            part = range(start, min(start+chunk, len(sessions)))
            rows = [head("Personne", *[f"S{i+1}" for i in part])]
            for person in data["personnes"]:
                values = [person["valeurs"][i] for i in part]
                rows.append([p(person["nom"], STRONG)]+[p(f'{num(v["participation"], 0)} % ({length(v["secondes"])})' if v else "—") for v in values])
            story += [grid(rows, [115]+[(WIDTH-115)/len(part)]*len(part)), Spacer(1, 8)]
        story.append(p("Pourcentage du temps de parole de la séance, puis durée.", SMALL))
        tallest = 18
        for start in range(0, len(data["personnes"]), max(1, tallest//len(sessions))):
            people = data["personnes"][start:start+max(1, tallest//len(sessions))]
            story.append(KeepTogether([p("Part de parole par séance" if start == 0 else "Part de parole par séance (suite)", H2), grouped_bars({"sessions": sessions, "personnes": people})]))
    else:
        story.append(p("Aucune parole détectée dans ces séances."))
    story += [p("4. À lire avec prudence", H1),
              p("• Les niveaux sonores ne se comparent que si le micro, son réglage et sa position sont les mêmes.", SMALL),
              p("• Une même personne est suivie par son nom de profil. Une part élevée d'« Inconnue » rend la comparaison moins sûre.", SMALL),
              p("• Un temps de parole plus long n'est pas un jugement sur la qualité de la participation.", SMALL)]
    return build(story, "Comparaison de séances", f'{len(sessions)} séances côte à côte')
