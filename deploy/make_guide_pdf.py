"""Makes app/web/assets/AI-Call-Agent-Setup-Guide.pdf from the words in app/lab_guide.py (the same words as the /lab/setup page).

Run after changing the guide:   python deploy/make_guide_pdf.py        (needs: pip install fpdf2)
"""

import sys
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import lab_guide as G  # noqa: E402

RED, GREY, TEXT, SOFT, AMBER, AMBER_SOFT = (238, 33, 33), (84, 89, 95), (47, 50, 55), (245, 245, 246), (168, 100, 0), (253, 241, 220)
LOGO = ROOT / "app" / "web" / "assets" / "fc-logo.png"
OUT = ROOT / "app" / "web" / "assets" / "AI-Call-Agent-Setup-Guide.pdf"
NEXT = {"new_x": XPos.LMARGIN, "new_y": YPos.NEXT}


class Guide(FPDF):
    def header(self) -> None:
        self.image(str(LOGO), x=15, y=9, h=13)
        self.set_xy(60, 11)
        self.set_font("Helvetica", "B", 13)
        self.set_text_color(*GREY)
        self.cell(0, 9, "AI Call Agent Setup Guide", align="R")
        self.set_draw_color(*RED)
        self.set_line_width(0.8)
        self.line(15, 25, 195, 25)
        self.set_y(31)

    def footer(self) -> None:
        self.set_y(-13)
        self.set_font("Helvetica", "", 8.5)
        self.set_text_color(*GREY)
        self.cell(0, 6, f"Finance Car Vehicle Trading. AI Call Agent Test Lab. Checked on {G.CHECKED}. Page {self.page_no()}", align="C")

    def head(self, text: str, size: int = 15) -> None:
        self.set_font("Helvetica", "B", size)
        self.set_text_color(*TEXT)
        self.multi_cell(0, 7.5, text, **NEXT)
        self.ln(1)

    def para(self, text: str, bold_lead: str = "") -> None:
        self.set_text_color(*TEXT)
        self.set_font("Helvetica", "", 10.5)
        self.multi_cell(0, 5.6, (f"**{bold_lead}** " if bold_lead else "") + text, markdown=True, **NEXT)
        self.ln(1.2)

    def steps(self, items: list[str]) -> None:
        self.set_font("Helvetica", "", 10.5)
        self.set_text_color(*TEXT)
        for i, item in enumerate(items, 1):
            self.set_x(19)
            self.set_font("Helvetica", "B", 10.5)
            self.cell(7, 5.6, f"{i}.")
            self.set_font("Helvetica", "", 10.5)
            self.multi_cell(0, 5.6, item, **NEXT)
            self.ln(0.8)
        self.ln(1)

    def note(self, text: str) -> None:
        self.set_fill_color(*AMBER_SOFT)
        self.set_text_color(*AMBER)
        self.set_font("Helvetica", "B", 10)
        self.multi_cell(0, 6, text, fill=True, padding=2, **NEXT)
        self.ln(2)

    def code(self, text: str) -> None:
        self.set_fill_color(*SOFT)
        self.set_text_color(*TEXT)
        self.set_font("Courier", "B", 10.5)
        self.multi_cell(0, 6, text, fill=True, padding=2, **NEXT)
        self.ln(2)


def build() -> Path:
    pdf = Guide(format="A4")
    pdf.set_margins(15, 31, 15)
    pdf.set_auto_page_break(True, margin=18)
    pdf.set_title("AI Call Agent Setup Guide")
    pdf.set_author("Finance Car Vehicle Trading")

    pdf.add_page()
    pdf.head("How to switch on each voice provider", 17)
    pdf.para("The test lab lets you talk to the same Finance Car sales agent on several voice AI providers, one at a time, and compare them. "
             "Each provider needs its own account and its own key. This guide shows how to get each key.")
    pdf.head("Before you start", 13)
    pdf.steps(["Make one account with each provider you want to test, and create one key there.",
               "Paste each key on its own line in the .env file on the demo server, then restart the demo.",
               "In the test lab press Check key. Green means the provider is ready to test."])
    pdf.note(G.SAFETY)
    pdf.head("The order to test", 13)
    for i, p in enumerate(G.GUIDE, 1):
        pdf.para(f"{i}. {p['name']}" + (" (optional)" if p["optional"] else "") + f": {p['what']}")
    pdf.para(f"Links, menu names and prices were checked against each provider's own pages on {G.CHECKED}. "
             'Providers change their menus. If a name is different, look for "API Keys" in the settings.')

    for i, p in enumerate(G.GUIDE, 1):
        pdf.add_page()
        pdf.set_fill_color(*RED)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Helvetica", "B", 15)
        pdf.cell(0, 11, f"  {i}. {p['name']}" + ("  (optional)" if p["optional"] else ""), fill=True, **NEXT)
        pdf.ln(4)
        pdf.para(p["what"], "What it is:")
        pdf.para(p["why"], "Why we test it:")
        pdf.set_font("Helvetica", "B", 10.5)
        pdf.set_text_color(*TEXT)
        pdf.cell(18, 5.6, "Sign up:")
        pdf.set_text_color(*RED)
        pdf.set_font("Helvetica", "U", 10.5)
        pdf.cell(0, 5.6, p["signup"], link=p["signup"], **NEXT)
        pdf.ln(3)
        pdf.head("Create the key", 12)
        pdf.steps(p["steps"])
        pdf.para(p["money"], "Card or credit:")
        pdf.para("the line below, in the .env file on the demo server." + (f" {p['env_note']}" if p.get("env_note") else ""), "Where to paste it:")
        pdf.code("\n".join(f"{e}=" for e in p["env"]))
        pdf.note(G.SAFETY)

    pdf.add_page()
    pdf.head("Where to paste the keys", 15)
    pdf.steps(["On the demo server, open the file /var/www/financecar-demo/.env",
               "Find the line of the provider, for example ULTRAVOX_API_KEY=  Paste the key right after the = sign, with no spaces and no quotes.",
               "Save the file, then restart the demo with the command below.",
               f"Open the test lab ({G.SITE}/lab) and press Check all keys."])
    pdf.code("systemctl restart financecar-demo")
    pdf.head("What Check key tells you", 13)
    pdf.para("the provider is ready. Start a test call.", "Key works:")
    pdf.para("create a new key at the provider and paste it again.", "Key wrong or expired:")
    pdf.para("add credit at the provider, then check again.", "No credit on the account:")
    pdf.para("Checking a key is free. It does not start a call and does not spend credit.")

    pdf.ln(2)
    pdf.head("Test checklist", 15)
    pdf.para(f"Tick each line for each provider. The same checklist is on {G.SITE}/lab/setup and fills itself in as you test.")
    lines = ["Key works (green)", "English call completed", "Arabic call completed", "Interrupting works (it stops and listens)",
             'Rated "sounds human" from 1 to 5', "Cost per minute noted"]
    names = [p["name"].replace(" Voice Agent", "").replace(" Agents", "").replace(" Realtime", "") for p in G.GUIDE]
    first, w = 66, (180 - 66) / len(names)
    pdf.set_font("Helvetica", "B", 8.5)
    pdf.set_fill_color(*SOFT)
    pdf.set_text_color(*GREY)
    pdf.cell(first, 8, "", border=1, fill=True)
    for n in names:
        pdf.cell(w, 8, n, border=1, align="C", fill=True)
    pdf.ln()
    pdf.set_text_color(*TEXT)
    for line in lines:
        pdf.set_font("Helvetica", "", 9)
        pdf.cell(first, 9, line, border=1)
        for _ in names:
            pdf.cell(w, 9, "", border=1)
        pdf.ln()
    pdf.ln(4)
    pdf.para("After the tests, the comparison table in the test lab shows the best provider for quality and the best for price.")
    pdf.output(str(OUT))
    return OUT


if __name__ == "__main__":
    print(build())
