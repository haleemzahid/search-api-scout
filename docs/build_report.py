"""Build docs/report.pdf from the results, TOP10.md and NOTES.md. Needs Google Chrome or Edge.

python docs/build_report.py
"""

import csv
import html
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BROWSERS = [
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "google-chrome",
    "chromium",
]
STYLE = """
@page { size: A4; margin: 17mm 16mm }
body { font: 10pt/1.5 "Segoe UI", Arial, sans-serif; color: #191919; margin: 0 }
h1 { font-size: 21pt; margin: 0 0 4pt } h2 { font-size: 14pt; margin: 20pt 0 6pt; break-after: avoid }
h3 { font-size: 11pt; margin: 12pt 0 3pt; break-after: avoid } p, ul { margin: 0 0 7pt } ul { padding-left: 15pt }
a { color: #1a5fb0; text-decoration: none } code { font: 8.7pt Consolas, monospace; background: #f1f3f5; padding: 0 2pt }
pre { font: 8pt/1.4 Consolas, monospace; background: #f1f3f5; padding: 7pt; white-space: pre-wrap; break-inside: avoid }
table { border-collapse: collapse; width: 100%; font-size: 8.8pt; margin: 4pt 0 9pt } tr { break-inside: avoid }
th, td { text-align: left; vertical-align: top; padding: 4pt 6pt 4pt 0; border-bottom: .5pt solid #d8dce0 }
img { width: 68%; display: block; margin: 6pt 0 10pt; break-inside: avoid } .break { break-before: page }
"""


def inline(text: str) -> str:
    text = html.escape(text, quote=False)
    text = re.sub(r"`([^`]+)`", r"<code>\1</code>", text)
    text = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", text)
    return re.sub(
        r"\[([^\]]+)\]\((https?[^)]+)\)", r'<a href="\2">\1</a>', re.sub(r"\[([^\]]+)\]\((?!http)[^)]+\)", r"\1", text)
    )


def markdown(text: str) -> str:
    """The small part of Markdown these files use: headings, lists, tables, code blocks and paragraphs."""
    out = []
    for block in re.split(r"\n\n+(?=(?:[^`]*```[^`]*```)*(?![^`]*```))", text.strip()):
        lines = block.splitlines()
        if block.startswith("```"):
            out.append(f"<pre>{html.escape(chr(10).join(lines[1:-1]))}</pre>")
        elif block.startswith("#"):
            level = min(len(block) - len(block.lstrip("#")), 3)
            out.append(f"<h{level}>{inline(lines[0].lstrip('# '))}</h{level}>")
        elif block.startswith("|"):
            rows = [[cell.strip() for cell in line.strip("|").split(" | ")] for line in lines if "---" not in line]
            head = "".join(f"<th>{inline(cell)}</th>" for cell in rows[0])
            body = "".join("<tr>" + "".join(f"<td>{inline(cell)}</td>" for cell in row) + "</tr>" for row in rows[1:])
            out.append(f"<table><tr>{head}</tr>{body}</table>")
        elif block.startswith("- "):
            items = re.split(r"\n(?=- )", block)
            out.append("<ul>" + "".join(f"<li>{inline(' '.join(i[2:].split()))}</li>" for i in items) + "</ul>")
        else:
            out.append(f"<p>{inline(' '.join(lines))}</p>")
    return "\n".join(out)


def main() -> None:
    with (ROOT / "results/projects.csv").open(encoding="utf-8") as file:
        projects = list(csv.DictReader(file))
    listing = "".join(
        f'<tr><td><a href="{row["url"]}">{row["repo"]}</a></td><td>{int(row["stars"]):,}</td><td>{row["language"]}</td>'
        f'<td><a href="{row["evidence_url"]}">{row["search_api"]}</a></td></tr>'
        for row in projects
    )
    top = (ROOT / "TOP10.md").read_text(encoding="utf-8").replace("# Top 10", "## Top 10", 1)
    notes = (ROOT / "NOTES.md").read_text(encoding="utf-8").replace("\n## ", "\n### ").replace("# Notes", "## Notes", 1)
    charts = (ROOT / "docs/charts").as_uri()
    page = f"""<!doctype html><html lang="en"><meta charset="utf-8"><title>search-api-scout report</title>
<style>{STYLE}</style>
<h1>Which search APIs do open-source agents use?</h1>
<p>Report for search-api-scout, December 22, 2026.
Code and data: <a href="https://github.com/haleemzahid/search-api-scout">github.com/haleemzahid/search-api-scout</a></p>
<h2>Summary</h2>
<ul><li>The agent found <b>{len(projects)} open-source agent projects</b> that call a web search or scraping API directly.</li>
<li>Each project has a link to the line of code that makes the call. All links were checked a second time.</li>
<li>Tavily was found most often, then Exa and Serper. Many projects support several APIs. Each one is counted once.</li>
<li>The run took 14 minutes and made 552 web calls through WebRouter. They cost $0.24 of a $1.00 cap.</li>
<li>WebRouter was quick to start with. The main problems were the budget in threads, a budget error that stops the agent
loop, and source code that comes back damaged.</li></ul>
<img src="{charts}/search-apis.png"><img src="{charts}/languages.png">
<h2>How the agent works</h2>
<ul><li><b>Search.</b> The model searches the web for each API and names repositories it saw in the results.</li>
<li><b>Read.</b> It opens the source files of each repository and points at the call.</li>
<li><b>Check.</b> The script looks for the vendor's endpoint or SDK call in that file. No match, no row.</li>
<li><b>Review.</b> Archived repositories, tutorial collections and one duplicate were removed.</li></ul>
<img src="{charts}/providers.png">
<div class="break"></div>{markdown(top)}
<div class="break"></div>{markdown(notes)}
<div class="break"></div><h2>All {len(projects)} projects</h2>
<p>The API name links to the line of code.</p>
<table><tr><th>Project</th><th>Stars</th><th>Language</th><th>Search API</th></tr>{listing}</table></html>"""

    browser = next((path for path in BROWSERS if shutil.which(path)), None)
    if browser is None:
        raise SystemExit("Chrome or Edge was not found")
    pdf = ROOT / "docs/report.pdf"
    pdf.unlink(missing_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        source = Path(folder) / "report.html"
        source.write_text(page, encoding="utf-8")
        subprocess.run(
            [
                browser,
                "--headless",
                "--disable-gpu",
                f"--user-data-dir={folder}/profile",
                "--no-pdf-header-footer",
                f"--print-to-pdf={pdf}",
                source.as_uri(),
            ],
            check=True,
            capture_output=True,
            timeout=120,
        )
    if not pdf.exists():
        raise SystemExit("The browser did not write the PDF")
    print(pdf, pdf.stat().st_size)


if __name__ == "__main__":
    main()
