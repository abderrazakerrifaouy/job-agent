import io
from importlib.resources import files
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import HRFlowable, KeepTogether, Paragraph, SimpleDocTemplate, Spacer

INK = colors.HexColor("#172C42")
TEAL = colors.HexColor("#1B655D")
SUBTLE = colors.HexColor("#43566A")
LINE = colors.HexColor("#CDDDD8")
WIDTH, HEIGHT = A4
MARGIN = 48
FONTS = files("reportlab").joinpath("fonts")
pdfmetrics.registerFont(TTFont("CVSans", str(FONTS.joinpath("Vera.ttf"))))
pdfmetrics.registerFont(TTFont("CVSans-Bold", str(FONTS.joinpath("VeraBd.ttf"))))

STYLES = {
    "name": ParagraphStyle("name", fontName="CVSans-Bold", fontSize=25, leading=29, textColor=INK, spaceAfter=4),
    "headline": ParagraphStyle("headline", fontName="CVSans-Bold", fontSize=13.5, leading=16.5, textColor=TEAL, spaceAfter=8),
    "contact": ParagraphStyle("contact", fontName="CVSans", fontSize=9, leading=12, textColor=SUBTLE),
    "section": ParagraphStyle("section", fontName="CVSans-Bold", fontSize=10, leading=13, textColor=TEAL,
                              spaceBefore=12, spaceAfter=4, keepWithNext=True),
    "entry": ParagraphStyle("entry", fontName="CVSans-Bold", fontSize=10, leading=13, textColor=INK, spaceAfter=2),
    "body": ParagraphStyle("body", fontName="CVSans", fontSize=10, leading=13.5, textColor=INK, spaceAfter=3),
    "bullet": ParagraphStyle("bullet", fontName="CVSans", fontSize=9.75, leading=13, textColor=INK,
                             leftIndent=11, bulletIndent=1, spaceAfter=2),
}


def paragraph(text, style="body", **kwargs):
    return Paragraph(escape(str(text)).replace("\n", "<br/>"), STYLES[style], **kwargs)


def header(name, headline, contact):
    return [paragraph(name, "name"), paragraph(headline, "headline"), paragraph(contact, "contact"),
            Spacer(1, 10), HRFlowable(width="100%", thickness=0.75, color=LINE, spaceAfter=1)]


def section(label, content):
    return [paragraph(label.upper(), "section"), *content] if content else []


def _pdf(title, blocks):
    out = io.BytesIO()

    def page(canvas, doc):
        canvas.setFillColor(TEAL)
        canvas.rect(MARGIN, HEIGHT - 34, 46, 3, fill=1, stroke=0)
        if doc.page > 1:
            canvas.setFont("Helvetica", 8)
            canvas.setFillColor(SUBTLE)
            canvas.drawRightString(WIDTH - MARGIN, 25, str(doc.page))

    doc = SimpleDocTemplate(out, pagesize=A4, leftMargin=MARGIN - 6, rightMargin=MARGIN - 6,
                            topMargin=45, bottomMargin=36, title=title, pageCompression=1)
    doc.build(blocks, onFirstPage=page, onLaterPages=page)
    return out.getvalue()


def cv(profile, content, contact):
    blocks = header(profile["name"], content["headline"], contact)
    blocks += section("Profil", [paragraph(content["summary"])])
    if content["skills"]:
        blocks += section("Compétences techniques", [paragraph(" · ".join(content["skills"]))])
    experiences = []
    for item in profile.get("experiences", [])[:3]:
        experiences.append(KeepTogether([
            paragraph(f"{item['role']} — {item['company']}", "entry"),
            paragraph(item.get("period", ""), "contact"), paragraph(item.get("details", "")),
        ]))
    blocks += section("Expérience", experiences)
    projects = []
    for item, bullets in content["projects"]:
        stack = " · ".join(item.get("stack", []))
        projects.append(KeepTogether([
            paragraph(item["name"], "entry"),
            paragraph(" · ".join(value for value in (str(item.get("year", "")), stack) if value), "contact"),
            *[paragraph(bullet, "bullet", bulletText="•") for bullet in bullets], Spacer(1, 3),
        ]))
    blocks += section("Projets sélectionnés", projects)
    for label, key in (("Formation", "education"), ("Certifications", "certifications")):
        entries = [KeepTogether([paragraph(item["title"], "entry"),
                                 paragraph(f"{item['org']} · {item['period']}", "contact")])
                   for item in profile.get(key, [])[:3]]
        blocks += section(label, entries)
    if profile.get("languages"):
        blocks += section("Langues", [paragraph("  ·  ".join(
            f"{entry['name']} ({entry['level']})" for entry in profile["languages"]
        ))])
    return _pdf(f"CV — {profile['name']}", blocks)


def letter(profile, subject, contact, paragraphs):
    blocks = header(profile["name"], "Lettre de motivation", contact)
    blocks += [Spacer(1, 16), paragraph(subject, "entry"), Spacer(1, 14), paragraph("Bonjour,")]
    for line in paragraphs:
        blocks.extend((paragraph(line), Spacer(1, 8)))
    blocks.extend((paragraph("Cordialement,"), paragraph(profile["name"], "entry")))
    return _pdf(subject, blocks)
