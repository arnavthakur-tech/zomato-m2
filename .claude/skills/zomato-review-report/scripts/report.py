"""Build the Zomato review report page for any period.

Run from anywhere with the project's own Python:
  report.py figures (--last-months N | --last-days N | --start YYYY-MM-DD --end YYYY-MM-DD) [--refresh]
  report.py samples PERIOD [--per-theme 8]
  report.py page PERIOD

PERIOD is the name that "figures" prints. Fetching, theme rules and counting come from the
project's fetch_reviews.py, themes.py and report_data.py, so figures match earlier reports.
"""

import argparse
import csv
import html
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
ROOT = SKILL.parents[2]
sys.path.insert(0, str(ROOT))

from fetch_reviews import IST, fetch_month, write_csv  # noqa: E402
from report_data import build, pct  # noqa: E402

LANGS = ("en", "hi")  # Hindi is only counted, for the limits note
WEEKLY_AFTER_DAYS = 92
TEXT_FIELDS = (
    "title", "intro", "reasons_heading", "support_heading", "support_text",
    "trend_heading", "trend_text", "hours_heading", "hours_text",
    "ratings_heading", "ratings_text", "comparison_note",
)


def month_start(day, back=0):
    index = day.year * 12 + day.month - 1 - back
    return day.replace(year=index // 12, month=index % 12 + 1, day=1)


def period_from(args):
    """Return the first day and the day after the last one, in Indian time."""
    today = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)
    if args.last_months:
        return month_start(today, args.last_months), month_start(today)
    if args.last_days:
        return today - timedelta(days=args.last_days), today
    if not (args.start and args.end):
        raise SystemExit("Give --last-months, --last-days, or both --start and --end.")
    start, last = (datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=IST)
                   for d in (args.start, args.end))
    if last < start:
        raise SystemExit("The end date is before the start date.")
    if last >= today:
        raise SystemExit("The end date must be yesterday or earlier: today is not complete.")
    return start, last + timedelta(days=1)


def names(start, end):
    """Return the period's folder name and its label on the page."""
    last = end - timedelta(days=1)
    if start.day == 1 and end.day == 1:
        if month_start(last) == start:
            return f"{start:%Y-%m}", f"{start:%B %Y}"
        first = f"{start:%B}" if start.year == last.year else f"{start:%B %Y}"
        return f"{start:%Y-%m}_to_{last:%Y-%m}", f"{first} to {last:%B %Y}"
    return f"{start:%Y-%m-%d}_to_{last:%Y-%m-%d}", f"{start:%d/%m/%Y} to {last:%d/%m/%Y}"


def csv_path(period, lang):
    return ROOT / "data" / f"zomato_reviews_{period}_{lang}.csv"


def read_rows(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def by_week(daily):
    groups = [daily[i:i + 7] for i in range(0, len(daily), 7)]
    if len(groups) > 1 and len(groups[-1]) < 4:
        # One to three leftover days would swing too much on their own.
        leftover = groups.pop()
        groups[-1] = groups[-1] + leftover
    weeks = []
    for days in groups:
        total, bad = (sum(d[key] for d in days) for key in ("reviews", "negative"))
        weeks.append({"date": days[0]["date"], "reviews": total, "negative": bad,
                      "negative_pct": pct(bad, total)})
    return weeks


def figures(args):
    start, end = period_from(args)
    period, label = names(start, end)
    counts = {}
    for lang in LANGS:
        path = csv_path(period, lang)
        if args.refresh or not path.exists():
            print(f"Fetching '{lang}' reviews for {label}", flush=True)
            found = fetch_month(start, end, lang)
            if not found and lang == "en":
                raise SystemExit("No reviews found, so nothing was written.")
            write_csv(found, path)
        else:
            print(f"Using the saved file {path.name} (add --refresh to fetch again)")
        counts[lang] = len(read_rows(path))

    rows = read_rows(csv_path(period, "en"))
    days = (end - start).days
    have = {r["date"][:10] for r in rows}
    missing = [d for d in (start + timedelta(days=i) for i in range(days))
               if f"{d:%Y-%m-%d}" not in have]

    data = build(rows)
    unit = "week" if days > WEEKLY_AFTER_DAYS else "day"
    if unit == "week":
        data["daily"] = by_week(data["daily"])
    result = {
        "period": period, "label": label, "unit": unit, "hindi_reviews": counts["hi"],
        "dates": f"{start:%d/%m/%Y} to {end - timedelta(days=1):%d/%m/%Y}",
        "missing_days": [f"{d:%d/%m/%Y}" for d in missing], "data": data,
    }
    out = ROOT / "report" / period
    out.mkdir(parents=True, exist_ok=True)
    (out / "figures.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\nPERIOD {period}  ({result['dates']}, {days} days)")
    for name, table in data.items():
        print(f"\n{name}")
        for row in table:
            print("  " + json.dumps(row, ensure_ascii=False))
    print(f"\nHindi reviews not included: {counts['hi']}")
    if missing:
        print(f"WARNING: {len(missing)} of {days} days have no reviews "
              f"({missing[0]:%d/%m/%Y} to {missing[-1]:%d/%m/%Y}). The data is probably incomplete.")


def samples(args):
    """Print negative reviews to read, most-liked first, then longest."""
    from themes import THEMES, themes_for
    rows = [r for r in read_rows(csv_path(args.period, "en")) if int(r["rating"]) <= 2]
    rows.sort(key=lambda r: (-int(r["thumbs_up"]), -len(r["review"])))
    shown = set()  # a review can match several themes; print it once
    for theme in THEMES:
        group = [r for r in rows if theme in themes_for(r["review"])]
        print(f"\n=== {theme} ({len(group)} reviews)")
        for r in [r for r in group if r["review_id"] not in shown][:args.per_theme]:
            shown.add(r["review_id"])
            text = " ".join(r["review"].split())
            print(f"[{r['review_id'][:8]}] {r['rating']} star, {r['date'][:10]}: {text}")


def check_story(story, rows, windows):
    problems = [f'"{key}" is missing or empty' for key in TEXT_FIELDS
                if not str(story.get(key, "")).strip()]
    for key in ("examples", "actions"):
        if not story.get(key):
            problems.append(f'"{key}" is missing or empty')
    for item in story.get("examples", []):
        code = item.get("review_id", "")
        if len(code) != 8 or sum(r["review_id"].startswith(code) for r in rows) != 1:
            problems.append(f'example code "{code}" does not match exactly one review')
    for name in story.get("hot_hours", []):
        if name not in windows:
            problems.append(f'hot_hours: "{name}" is not one of {windows}')
    written = json.dumps(story, ensure_ascii=False)
    if re.search(r"[\w.+-]+@[\w-]+\.\w+|(?<!\d)(?:\+?91[ -]?)?[6-9]\d{4}[ -]?\d{5}(?!\d)", written):
        problems.append("the text seems to contain an email address or phone number")
    if problems:
        raise SystemExit("story.json needs fixing:\n- " + "\n- ".join(problems))


def page(args):
    out = ROOT / "report" / args.period
    info = json.loads((out / "figures.json").read_text(encoding="utf-8"))
    story = json.loads((out / "story.json").read_text(encoding="utf-8"))
    rows = read_rows(csv_path(args.period, "en"))
    data = info["data"]
    if len(rows) != data["summary"][0]["reviews"]:
        raise SystemExit("The review file changed after the figures were made. Run figures again.")
    check_story(story, rows, [h["window"] for h in data["hours"]])

    esc = html.escape
    values = {key: esc(story[key]) for key in TEXT_FIELDS}
    values.update(
        label=esc(info["label"]), dates=esc(info["dates"]), unit=info["unit"],
        hindi=f"{info['hindi_reviews']:,}",
        examples="\n      ".join(
            f"<div><h3>{esc(e['heading'])}</h3><p>{esc(e['text'])}</p>"
            f"<code>{esc(e['review_id'])}</code></div>" for e in story["examples"]),
        actions="\n      ".join(
            f"<li><h3>{esc(a['heading'])}</h3><p>{esc(a['text'])}</p></li>"
            for a in story["actions"]),
        data=json.dumps(data, ensure_ascii=False).replace("</", "<\\/"),
        hot_hours=json.dumps(story.get("hot_hours", []), ensure_ascii=False).replace("</", "<\\/"),
    )
    template = (SKILL / "assets" / "template.html").read_text(encoding="utf-8")
    text = re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], template)
    target = out / "index.html"
    target.write_text(text, encoding="utf-8")
    print(f"Saved {target}")
    if info["missing_days"]:
        print(f"REMINDER: {len(info['missing_days'])} days have no reviews; the page must say so.")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)

    p = commands.add_parser("figures", help="fetch the reviews and calculate the figures")
    choice = p.add_mutually_exclusive_group()
    choice.add_argument("--last-months", type=int, help="complete calendar months")
    choice.add_argument("--last-days", type=int, help="complete days, ending yesterday")
    choice.add_argument("--start", help="first day, YYYY-MM-DD")
    p.add_argument("--end", help="last day, YYYY-MM-DD, included")
    p.add_argument("--refresh", action="store_true", help="fetch again even if a file is saved")
    p.set_defaults(run=figures)

    p = commands.add_parser("samples", help="print negative reviews to read for each theme")
    p.add_argument("period")
    p.add_argument("--per-theme", type=int, default=8)
    p.set_defaults(run=samples)

    p = commands.add_parser("page", help="build index.html from figures.json and story.json")
    p.add_argument("period")
    p.set_defaults(run=page)

    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
