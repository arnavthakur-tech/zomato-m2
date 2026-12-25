"""Turn one month's review CSV into the figures used in the leadership report.

Usage: python report_data.py [data/zomato_reviews_2026-11_en.csv]
Writes small JSON files (totals only, no review text) to report/<month>/.
"""

import csv
import json
import sys
from collections import Counter
from pathlib import Path

from themes import themes_for

HERE = Path(__file__).parent
WINDOWS = [
    (6, "6 to 9 am"), (9, "9 am to noon"), (12, "Noon to 3 pm"), (15, "3 to 6 pm"),
    (18, "6 to 9 pm"), (21, "9 pm to midnight"), (0, "Midnight to 3 am"), (3, "3 to 6 am"),
]


def pct(part, whole):
    return round(100 * part / whole, 1) if whole else 0


def replied(rows):
    return sum(bool(r["developer_reply"]) for r in rows)


def build(rows):
    for r in rows:
        r["stars"] = int(r["rating"])
        r["themes"] = themes_for(r["review"])
    negative = [r for r in rows if r["stars"] <= 2]
    specific = [r for r in negative if r["themes"]]
    support = [r for r in negative if "Customer support" in r["themes"]]
    support_plus = [r for r in support if len(r["themes"]) > 1]
    positive = [r for r in rows if r["stars"] >= 4]

    summary = [{
        "reviews": len(rows),
        "average": round(sum(r["stars"] for r in rows) / len(rows), 2),
        "positive_pct": pct(len(positive), len(rows)),
        "negative": len(negative),
        "negative_pct": pct(len(negative), len(rows)),
        "negative_replied_pct": pct(replied(negative), len(negative)),
        "specific": len(specific),
        "specific_pct": pct(len(specific), len(negative)),
        "support": len(support),
        "support_plus": len(support_plus),
        "support_plus_pct": pct(len(support_plus), len(support)),
    }]

    ratings = []
    for stars in (5, 4, 3, 2, 1):
        group = [r for r in rows if r["stars"] == stars]
        ratings.append({
            "rating": f"{stars} star", "reviews": len(group),
            "share_pct": pct(len(group), len(rows)),
            "replies": replied(group), "replied_pct": pct(replied(group), len(group)),
        })

    themes = []
    for name, count in Counter(t for r in specific for t in r["themes"]).most_common():
        group = [r for r in specific if name in r["themes"]]
        themes.append({
            "theme": name, "reviews": count,
            "share_pct": pct(count, len(specific)),
            "replied_pct": pct(replied(group), count),
        })

    overlap = [
        {"theme": name, "reviews": count, "share_pct": pct(count, len(support))}
        for name, count in Counter(
            t for r in support for t in r["themes"] if t != "Customer support"
        ).most_common(5)
    ]

    daily = []
    for day in sorted({r["date"][:10] for r in rows}):
        group = [r for r in rows if r["date"][:10] == day]
        bad = sum(r["stars"] <= 2 for r in group)
        daily.append({"date": day, "reviews": len(group), "negative": bad,
                      "negative_pct": pct(bad, len(group))})

    hours = []
    for start, label in WINDOWS:
        group = [r for r in rows if int(r["date"][11:13]) // 3 * 3 == start]
        bad = sum(r["stars"] <= 2 for r in group)
        hours.append({"window": label, "reviews": len(group), "negative": bad,
                      "negative_pct": pct(bad, len(group))})

    return {"summary": summary, "ratings": ratings, "themes": themes,
            "overlap": overlap, "daily": daily, "hours": hours}


def main():
    source = Path(sys.argv[1] if len(sys.argv) > 1
                  else HERE / "data" / "zomato_reviews_2026-11_en.csv")
    with source.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    month = rows[0]["date"][:7]
    out = HERE / "report" / month
    out.mkdir(parents=True, exist_ok=True)
    meta = [
        {"label": "Input", "value": f"{source.name}, {len(rows)} reviews"},
        *({"label": name, "type": "code", "lang": "python",
           "value": (HERE / name).read_text(encoding="utf-8")}
          for name in ("report_data.py", "themes.py")),
    ]
    for name, table in build(rows).items():
        text = json.dumps({"rows": table, "meta": meta}, ensure_ascii=False, indent=1)
        (out / f"{name}.json").write_text(text, encoding="utf-8")
        print(name, json.dumps(table, ensure_ascii=False))


if __name__ == "__main__":
    main()
