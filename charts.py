"""Draw the README charts from the files a run leaves in results/.

python charts.py
"""

import csv
import json
from collections import Counter
from pathlib import Path

import matplotlib.pyplot as plt

RESULTS, OUT = Path("results"), Path("docs/charts")
BLUE, INK, SOFT = "#257de0", "#191919", "#666666"
plt.rcParams["font.family"] = "DejaVu Sans"


def bars(name: str, title: str, note: str, data: list[tuple[str, float]], label: str = "{:,.0f}") -> None:
    """One horizontal bar chart: longest bar on top, the value at the end of each bar."""
    data = sorted(data, key=lambda item: item[1])
    figure, axis = plt.subplots(figsize=(8, 0.95 + 0.34 * len(data)), dpi=200)
    names, values = [item[0] for item in data], [item[1] for item in data]
    axis.barh(names, values, height=0.6, color=BLUE)
    for row, value in enumerate(values):
        axis.annotate(label.format(value), (value, row), (6, 0), textcoords="offset points", va="center", color=INK)
    axis.set_xlim(0, max(values) * 1.12)
    axis.xaxis.set_visible(False)
    axis.spines[:].set_visible(False)
    axis.tick_params(axis="y", length=0, labelcolor=INK, labelsize=10.5)
    axis.set_ylim(-0.6, len(data) - 0.4)
    inch = 1 / figure.get_figheight()
    figure.text(0.015, 1 - 0.12 * inch, title, ha="left", va="top", fontsize=13, fontweight="bold", color=INK)
    figure.text(0.015, 1 - 0.42 * inch, note, ha="left", va="top", fontsize=9.5, color=SOFT)
    figure.tight_layout(rect=(0, 0, 1, 1 - 0.62 * inch))
    figure.savefig(OUT / f"{name}.png", facecolor="white")
    plt.close(figure)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with (RESULTS / "projects.csv").open(encoding="utf-8") as file:
        projects = list(csv.DictReader(file))
    calls = [json.loads(line) for line in (RESULTS / "calls.jsonl").read_text(encoding="utf-8").splitlines()]
    total = len(projects)

    bars(
        "search-apis",
        "Search API found in each project",
        f"{total} projects, one API counted for each",
        list(Counter(row["search_api"] for row in projects).items()),
    )
    bars(
        "languages",
        "Main language of each project",
        f"{total} projects, as reported by GitHub",
        list(Counter(row["language"] or "Not given" for row in projects).items()),
    )
    stars = [(row["repo"], int(row["stars"])) for row in projects]
    bars(
        "stars",
        "The 15 projects with the most stars",
        "GitHub stars on the day of the run",
        sorted(stars, key=lambda item: -item[1])[:15],
    )
    answered = Counter(
        f"{row['provider']} ({row['tool'].removeprefix('web_router_')})" for row in calls if row["provider"]
    )
    spent = sum(row["cost_usd"] or 0 for row in calls)
    bars(
        "providers",
        "Which provider answered each web call",
        f"{sum(answered.values())} answered calls through WebRouter, ${spent:.2f} in total",
        list(answered.items()),
    )


if __name__ == "__main__":
    main()
