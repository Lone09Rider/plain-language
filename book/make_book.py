"""Makes Plain-Textbook.pdf from book.txt, running every example on the way.

    python book/make_book.py          (needs: pip install reportlab)

In book.txt:  "= Chapter", "## Section", "@ goal", "> tip", "- point", "1. step",
"| table | rows |", "? exercise" followed by its answer, and code between ``` lines.
After ```plain you may add:  answers=a|b  error  web  seed=3  file=packages/x.plain
"""
import builtins
import contextlib
import io
import os
import random
import re
import sys
import tempfile
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

import plain  # noqa: E402
from plain_packages.base import PlainError  # noqa: E402
from reportlab.lib import colors  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.lib.styles import ParagraphStyle  # noqa: E402
from reportlab.lib.units import mm  # noqa: E402
from reportlab.pdfbase import pdfmetrics  # noqa: E402
from reportlab.pdfbase.ttfonts import TTFont  # noqa: E402
from reportlab.platypus import (BaseDocTemplate, CondPageBreak, Frame, KeepTogether,  # noqa: E402
                                PageBreak, PageTemplate, Paragraph, Spacer, Table,
                                TableStyle, XPreformatted)
from reportlab.platypus.tableofcontents import TableOfContents  # noqa: E402

OUT = os.path.join(HERE, "Plain-Textbook.pdf")
for name, file in [("Body", "georgia.ttf"), ("Body-B", "georgiab.ttf"),
                   ("Body-I", "georgiai.ttf"), ("Head", "segoeuib.ttf"),
                   ("Sans", "segoeui.ttf"), ("Code", "consola.ttf")]:
    pdfmetrics.registerFont(TTFont(name, os.path.join(r"C:\Windows\Fonts", file)))
pdfmetrics.registerFontFamily("Body", normal="Body", bold="Body-B", italic="Body-I",
                              boldItalic="Body-B")

INK, ACCENT = colors.HexColor("#1f2328"), colors.HexColor("#2456c9")
CODE_BG, OUT_BG = colors.HexColor("#f2f4f8"), colors.HexColor("#eef7ee")
BAD_BG, TIP_BG = colors.HexColor("#fdf0ee"), colors.HexColor("#fff7e0")
LINE = colors.HexColor("#d5d9e0")


def style(name, **options):
    base = dict(fontName="Body", fontSize=10.5, leading=15.5, textColor=INK, spaceAfter=7)
    base.update(options)
    return ParagraphStyle(name, **base)


TEXT = style("text")
CHAPTER = style("chapter", fontName="Head", fontSize=23, leading=29, textColor=ACCENT,
                spaceAfter=8)
SECTION = style("section", fontName="Head", fontSize=13.5, leading=18, spaceBefore=9,
                spaceAfter=6, keepWithNext=1)
GOAL = style("goal", fontName="Body-I", textColor=colors.HexColor("#555c66"), spaceAfter=12)
LABEL = style("label", fontName="Head", fontSize=8, leading=10, spaceAfter=2,
              textColor=colors.HexColor("#6a717c"))
CODE = style("code", fontName="Code", fontSize=9.3, leading=12.6, backColor=CODE_BG,
             borderPadding=(6, 8, 6, 8), leftIndent=8, rightIndent=8, spaceBefore=4,
             spaceAfter=11)
TIP = style("tip", backColor=TIP_BG, borderPadding=(7, 9, 7, 9), leftIndent=9,
            rightIndent=9, spaceBefore=6, spaceAfter=13)
BULLET = style("bullet", leftIndent=18, bulletIndent=5, spaceAfter=3)
CELL = style("cell", fontSize=9.3, leading=13, spaceAfter=0)


def inline(text):
    """**bold** and `code` inside a sentence."""
    parts = re.split(r"(`[^`]*`)", text)
    for i, part in enumerate(parts):
        if part.startswith("`"):
            parts[i] = f'<font name="Code" color="#173a8a">{escape(part[1:-1])}</font>'
        else:
            parts[i] = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", escape(part))
    return "".join(parts)


def run_example(source, folder, answers, seed):
    """Run the program the way a reader would, and return what appears on the screen."""
    random.seed(seed)
    screen, waiting = io.StringIO(), list(answers)

    def typed(question):
        if not waiting:
            raise EOFError
        answer = waiting.pop(0)
        print(question + answer)
        return answer

    real_input, builtins.input = builtins.input, typed
    failed = False
    try:
        with contextlib.redirect_stdout(screen):
            try:
                program = plain.run(source, folder)
            except PlainError as error:
                failed = True
                where = f" on line {error.line}" if error.line else ""
                print(f"Problem{where}: {error.message}")
    finally:
        builtins.input = real_input
    if not failed and program.site:
        page = program.site.draw()
        assert 'class="problem"' not in page, source
    if waiting and not failed:
        raise SystemExit(f"Answers left over in:\n{source}")
    return screen.getvalue().rstrip("\n"), failed


def code_block(label, text, background=CODE_BG):
    for line in text.split("\n"):
        width = pdfmetrics.stringWidth(line, "Code", CODE.fontSize)
        if label not in ("WHAT IT SHOWS", "PROBLEM SHOWN") and width > 160 * mm:
            raise SystemExit(f"Line too wide for the page: {line}")
    block = XPreformatted(escape(text), ParagraphStyle("c", parent=CODE, backColor=background))
    if label == "WHAT IT SHOWS" or label == "PROBLEM SHOWN":
        block = XPreformatted(escape("\n".join(wrap(text))), block.style)
    parts = [Paragraph(label, LABEL), Spacer(1, 4), block]
    return [KeepTogether(parts)] if text.count("\n") < 30 else parts


def wrap(text, most=82):
    for line in text.split("\n"):
        while len(line) > most:
            cut = line.rfind(" ", 0, most)
            cut = cut if cut > 0 else most
            yield line[:cut]
            line = "    " + line[cut:].lstrip()
        yield line


def table(rows):
    columns = len(rows[0])
    data = [[Paragraph(f"<b>{inline(c)}</b>" if r == 0 else inline(c), CELL) for c in row]
            for r, row in enumerate(rows)]
    total = 170 * mm
    widths = {2: [0.42, 0.58], 3: [0.22, 0.28, 0.50]}[columns]
    made = Table(data, colWidths=[w * total for w in widths], repeatRows=1)
    made.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.5, LINE), ("BACKGROUND", (0, 0), (-1, 0), CODE_BG),
        ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4)]))
    return [made, Spacer(1, 10)]


class Book(BaseDocTemplate):
    def __init__(self):
        super().__init__(OUT, pagesize=A4, leftMargin=20 * mm, rightMargin=20 * mm,
                         topMargin=20 * mm, bottomMargin=20 * mm,
                         title="Plain: A Textbook", author="Plain project")
        frame = Frame(self.leftMargin, self.bottomMargin, self.width, self.height,
                      leftPadding=0, rightPadding=0, topPadding=0, bottomPadding=0)
        self.addPageTemplates(PageTemplate("page", [frame], onPage=self.decorate))

    def decorate(self, canvas, doc):
        if doc.page == 1:
            canvas.setFillColor(ACCENT)
            canvas.rect(0, A4[1] - 110 * mm, A4[0], 110 * mm, fill=1, stroke=0)
            return
        canvas.setFont("Sans", 8.5)
        canvas.setFillColor(colors.HexColor("#6a717c"))
        canvas.drawString(20 * mm, A4[1] - 12 * mm, "Plain: A Textbook")
        canvas.drawRightString(A4[0] - 20 * mm, 11 * mm, str(doc.page))

    def afterFlowable(self, flowable):
        if getattr(flowable, "style", None) is CHAPTER:
            title = flowable.getPlainText()
            key = f"p{self.page}-{abs(hash(title))}"
            self.canv.bookmarkPage(key)
            self.canv.addOutlineEntry(title, key, 0)
            self.notify("TOCEntry", (0, title, self.page, key))


def cover():
    white = dict(textColor=colors.white, fontName="Head")
    return [
        Spacer(1, 14 * mm),
        Paragraph("Plain", style("t", fontSize=58, leading=66, **white)),
        Paragraph("Programming in simple English", style("s", fontSize=19, leading=26,
                                                         **white)),
        Paragraph("A textbook from the first line to complete programs",
                  style("u", fontSize=12, leading=18, textColor=colors.white,
                        fontName="Sans")),
        Spacer(1, 75 * mm),
        Paragraph("Values, decisions, loops, actions, lists, tables, files, error handling, "
                  "objects, web pages, packages and projects, with exercises and answers.",
                  style("w", fontSize=12.5, leading=19)),
        PageBreak(),
    ]


def build():
    with open(os.path.join(HERE, "book.txt"), encoding="utf-8") as file:
        lines = file.read().split("\n")

    contents = TableOfContents()
    contents.levelStyles = [style("toc", fontSize=10.5, leading=17, spaceAfter=0)]
    story = cover() + [Paragraph("Contents", style("ct", fontName="Head", fontSize=20,
                                                   leading=26, textColor=ACCENT)), contents]
    answers, examples, rows = [], 0, []
    folder = tempfile.mkdtemp()
    chapter, exercise, number, pending = "", None, 0, None
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if rows and not line.startswith("|"):
            (answers if pending else story).extend(table(rows))
            rows = []
        if line.startswith("= "):
            chapter, exercise = line[2:], None
            folder = tempfile.mkdtemp()  # each chapter starts with a clean folder
            if chapter.startswith("Appendix A") and answers:
                story += [PageBreak(), Paragraph("Answers to the exercises", CHAPTER)]
                story += answers
            story += [PageBreak(), Paragraph(escape(chapter), CHAPTER)]
        elif line.startswith("## "):
            exercise = None
            if line == "## Exercise":
                line = "## Exercises"
            story += [CondPageBreak(35 * mm), Paragraph(inline(line[3:]), SECTION)]
        elif line.startswith("@ "):
            story.append(Paragraph("You will learn to: " + inline(line[2].lower() + line[3:]),
                                   GOAL))
        elif line.startswith("> "):
            story.append(Paragraph(inline(line[2:]), TIP))
        elif line.startswith("- "):
            story.append(Paragraph(inline(line[2:]), BULLET, bulletText="•"))
        elif re.match(r"\d+\. ", line):
            mark, _, rest = line.partition(" ")
            story.append(Paragraph(inline(rest), BULLET, bulletText=mark))
        elif line.startswith("|"):
            cells = [c.strip() for c in line.strip("|").split("|")]
            rows.append(cells)
        elif line.startswith("? "):
            number += 1
            exercise = f"Exercise {number}"
            story.append(Paragraph(f"<b>{exercise}.</b> {inline(line[2:])}", TEXT))
            answers.append(CondPageBreak(30 * mm))
            answers.append(Paragraph(
                f"{exercise} ({escape(chapter.split('.')[0])})", SECTION))
        elif line.startswith("```"):
            options = line[3:].split()
            body = []
            while not lines[i].startswith("```"):
                body.append(lines[i])
                i += 1
            i += 1
            source = "\n".join(body)
            target = answers if exercise else story
            if options[0] == "shell":
                target += code_block("TYPE THIS IN THE TERMINAL", source)
                continue
            values = dict(o.split("=", 1) for o in options[1:] if "=" in o)
            flags = {o for o in options[1:] if "=" not in o}
            label = "CODE"
            if "file" in values:
                path = os.path.join(folder, values["file"])
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as out:
                    out.write(source + "\n")
                target += code_block(values["file"].upper(), source)
                continue
            examples += 1
            given = values.get("answers", "").split("|") if "answers" in values else []
            shown, failed = run_example(source, folder, given, int(values.get("seed", 1)))
            if failed != ("error" in flags):
                raise SystemExit(f"{chapter}: unexpected result\n{source}\n{shown}")
            target += code_block(label, source)
            if failed:
                target += code_block("PROBLEM SHOWN", shown, BAD_BG)
            elif "web" not in flags:
                target += code_block("WHAT IT SHOWS", shown, OUT_BG)
        elif line.strip():
            story.append(Paragraph(inline(line), TEXT))
    if rows:
        story.extend(table(rows))

    Book().multiBuild(story)
    print(f"{examples} examples ran. Exercises: {number}. Made {OUT}")


if __name__ == "__main__":
    build()
