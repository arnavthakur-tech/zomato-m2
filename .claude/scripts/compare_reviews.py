"""Fetch, count and lay out the Swiggy and Zomato review comparison for any period.

  compare_reviews.py period (--last-months N | --last-days N | --start YYYY-MM-DD --end YYYY-MM-DD)
  compare_reviews.py fetch PERIOD swiggy|zomato [--refresh]
  compare_reviews.py count PERIOD
  compare_reviews.py samples PERIOD THEME [--n 25]
  compare_reviews.py page PERIOD

PERIOD is the name that "period" prints. The swiggy-zomato-comparison skill runs these commands.
Everything is saved in data/compare/PERIOD/, which git ignores: this repository is public.
Fetching, periods and theme rules come from the project's own files, which this script never changes.
"""
import argparse
import csv
import html
import importlib.util
import json
import math
import random
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import fetch_reviews  # noqa: E402
import themes  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "report", ROOT / ".claude" / "skills" / "zomato-review-report" / "scripts" / "report.py")
report = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(report)

APPS = {"swiggy": "in.swiggy.android", "zomato": "com.application.zomato"}
NAMES = {"swiggy": "Swiggy", "zomato": "Zomato"}
# The only change to the monthly rules: the support rule names Zomato, so here it accepts both names.
SUPPORT = themes.THEMES["Customer support"]
if SUPPORT.count("|zomato)") != 1:
    raise SystemExit("The support rule in themes.py has changed. Check how to make it fair to Swiggy.")
RULES = {k: re.compile(v, re.I | re.S) for k, v in
         {**themes.THEMES, "Customer support": SUPPORT.replace("|zomato)", "|zomato|swiggy)")}.items()}
GROCERY = re.compile(r"insta ?mart|insta ?mat|grocer|blink ?it|vegetables?\b|\bmilk\b", re.I)
# Rough praise rules, counted in 4 and 5 star reviews only.
PRAISE = {k: re.compile(v, re.I) for k, v in {
    "Fast or on-time delivery": r"\b(fast|quick|speedy|on ?time|timely|prompt)",
    "Offers and prices": r"offer|discount|coupon|cheap|affordable|reasonable|\bprices?\b",
    "Customer support": r"support|customer (care|service)|refund",
    "Food quality": r"(food|taste|quality).{0,20}(good|great|nice|best|tasty|excellent|fresh)|tasty|delicious",
    "Easy to use": r"easy|user.?friendly|convenien|smooth|simple",
}.items()}
TESTS = 25  # about how many differences each run looks at, so chance gaps aren't called clear


def folder(period):
    path = ROOT / "data" / "compare" / period
    if not re.fullmatch(r"[\w-]+", period) or not (path / "period.json").exists():
        raise SystemExit(f'No period called "{period}". Run the "period" command first.')
    return path


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(json.dumps(value, indent=1, ensure_ascii=False), encoding="utf-8")


def period(args):
    start, end = report.period_from(args)
    name, label = report.names(start, end)
    path = ROOT / "data" / "compare" / name
    path.mkdir(parents=True, exist_ok=True)
    info = {"period": name, "label": label, "start": f"{start:%Y-%m-%d}",
            "end": f"{end - timedelta(days=1):%Y-%m-%d}", "days": (end - start).days,
            "dates": f"{start:%d/%m/%Y} to {end - timedelta(days=1):%d/%m/%Y}"}
    write_json(path / "period.json", info)
    print(json.dumps(info, ensure_ascii=False))


def fetch(args):
    out, app = folder(args.period), args.app
    info = read_json(out / "period.json")
    if (out / f"{app}_en.csv").exists() and (out / f"{app}_fetched.txt").exists() and not args.refresh:
        print(f"Using the saved {app} reviews (add --refresh to fetch both apps again)")
    else:
        start = datetime.strptime(info["start"], "%Y-%m-%d").replace(tzinfo=fetch_reviews.IST)
        end = start + timedelta(days=info["days"])
        fetch_reviews.APP_ID = APPS[app]
        rows = fetch_reviews.fetch_month(start, end, "en")
        if not rows:
            raise SystemExit(f"No {app} reviews found, so nothing was written.")
        fetch_reviews.write_csv(rows, out / f"{app}_en.csv")
        try:  # Hindi reviews are only counted, so a failure here must not lose the English ones
            fetch_reviews.write_csv(fetch_reviews.fetch_month(start, end, "hi"), out / f"{app}_hi.csv")
        except Exception as error:
            (out / f"{app}_hi.csv").unlink(missing_ok=True)
            print(f"WARNING: the Hindi count failed and will be shown as unknown: {error}")
        (out / f"{app}_fetched.txt").write_text(datetime.now(fetch_reviews.IST).isoformat(), encoding="utf-8")
    rows = report.read_rows(out / f"{app}_en.csv")
    days = {r["date"][:10] for r in rows}
    print(f"{app}: {len(rows)} English reviews; {len(days)} of {info['days']} days have reviews")
    if len(days) < info["days"]:
        print("WARNING: some days have no reviews, so the data may be incomplete.")


def load(out, app):
    rows = report.read_rows(out / f"{app}_en.csv")
    for r in rows:
        r["stars"] = int(r["rating"])
        r["themes"] = [k for k, v in RULES.items() if v.search(r["review"])]
    return rows


def part(k, n, per):
    return {"count": k, "of": n, "rate": round(per * k / n, 2) if n else None}


def compare(ks, ns, kz, nz, per=100):
    """Rates, Zomato minus Swiggy, and a 95% interval for the difference."""
    result = {"swiggy": part(ks, ns, per), "zomato": part(kz, nz, per), "per": per}
    if not ns or not nz:
        return {**result, "zomato_minus_swiggy": None, "ci95": None}
    s, z = ks / ns, kz / nz
    se = math.sqrt(s * (1 - s) / ns + z * (1 - z) / nz)
    return {**result, "zomato_minus_swiggy": round(per * (z - s), 2),
            "ci95": [round(per * (z - s - 1.96 * se), 2), round(per * (z - s + 1.96 * se), 2)]}


def tables(S, Z):
    def neg(R): return [r for r in R if r["stars"] <= 2]
    def pos(R): return [r for r in R if r["stars"] >= 4]
    def replied(R): return sum(bool(r["developer_reply"]) for r in R)
    def share(R_s, R_z, test, per=100):
        return compare(sum(map(test, R_s)), len(R_s), sum(map(test, R_z)), len(R_z), per)

    nS, nZ, pS, pZ = neg(S), neg(Z), pos(S), pos(Z)
    out = {
        "reviews": {"swiggy": len(S), "zomato": len(Z)},
        "average_rating": {a: round(sum(r["stars"] for r in R) / len(R), 2) if R else None
                           for a, R in (("swiggy", S), ("zomato", Z))},
        "stars_pct": {str(k): share(S, Z, lambda r, k=k: r["stars"] == k) for k in (5, 4, 3, 2, 1)},
        "positive_pct": compare(len(pS), len(S), len(pZ), len(Z)),
        "negative_pct": compare(len(nS), len(S), len(nZ), len(Z)),
        "negative_replied_pct": compare(replied(nS), len(nS), replied(nZ), len(nZ)),
        "negative_with_a_theme_pct": share(nS, nZ, lambda r: bool(r["themes"])),
        "complaints": {}, "praise": {},
    }
    for t in RULES:
        a, b = ([r for r in R if t in r["themes"]] for R in (nS, nZ))
        out["complaints"][t] = {
            "per_1000_reviews": compare(len(a), len(S), len(b), len(Z), 1000),
            "pct_of_negative": compare(len(a), len(nS), len(b), len(nZ)),
            "replied_pct": compare(replied(a), len(a), replied(b), len(b)) if a and b else None,
        }
    for t, rule in PRAISE.items():
        out["praise"][t] = share(pS, pZ, lambda r, rule=rule: bool(rule.search(r["review"])))
    return out


def parts_of(info):
    """Split the period into blocks of whole weeks, at most 8; leftover days join the last block."""
    start = datetime.strptime(info["start"], "%Y-%m-%d")
    size = 7 * max(1, math.ceil(info["days"] // 7 / 8))
    count = max(1, info["days"] // size)
    for i in range(count):
        first = start + timedelta(days=i * size)
        last = start + timedelta(days=info["days"] - 1 if i == count - 1 else (i + 1) * size - 1)
        yield first, last


def count(args):
    out = folder(args.period)
    info = read_json(out / "period.json")
    S, Z = load(out, "swiggy"), load(out, "zomato")
    def food(R): return [r for r in R if not GROCERY.search(r["review"])]
    # Very short reviews say little; leaving them out tests whether they drive a gap.
    def longer(R): return [r for r in R if len(r["review"].split()) >= 5]
    weeks = {}
    for first, last in parts_of(info):
        lo, hi = f"{first:%Y-%m-%d}", f"{last:%Y-%m-%d}"
        t = tables(*([r for r in R if lo <= r["date"][:10] <= hi] for R in (S, Z)))
        weeks[f"{first:%d/%m/%Y} to {last:%d/%m/%Y}"] = {
            "negative_pct": t["negative_pct"], "negative_replied_pct": t["negative_replied_pct"],
            "complaints_per_1000": {k: v["per_1000_reviews"] for k, v in t["complaints"].items()}}
    hindi = {a: len(report.read_rows(p)) if (p := out / f"{a}_hi.csv").exists() else None for a in APPS}
    fetched = {a: (out / f"{a}_fetched.txt").read_text(encoding="utf-8") for a in APPS}
    result = {
        "period": info["dates"], "language": "English", "fetched": fetched, "hindi_not_included": hindi,
        "days_with_reviews": {a: len({r["date"][:10] for r in R}) for a, R in (("swiggy", S), ("zomato", Z))},
        "grocery_mentions": {"swiggy": len(S) - len(food(S)), "zomato": len(Z) - len(food(Z))},
        "grocery_mentions_negative": {a: sum(r["stars"] <= 2 and bool(GROCERY.search(r["review"])) for r in R)
                                      for a, R in (("swiggy", S), ("zomato", Z))},
        "all": tables(S, Z), "without_grocery": tables(food(S), food(Z)),
        "five_words_or_more": tables(longer(S), longer(Z)), "weeks": weeks,
    }
    write_json(out / "figures.json", result)
    t = result["all"]

    def show(name, c):
        print(f"  {name:<34} Swiggy {c['swiggy']['rate']}  Zomato {c['zomato']['rate']}  gap {c['zomato_minus_swiggy']} {c['ci95']}")
    print(f"{info['label']}: reviews {t['reviews']}, average {t['average_rating']}")
    show("negative %", t["negative_pct"])
    show("negatives with a reply %", t["negative_replied_pct"])
    for name, c in t["complaints"].items():
        show(name + " /1000", c["per_1000_reviews"])
    if fetched["swiggy"][:10] != fetched["zomato"][:10]:
        print("WARNING: the apps were fetched on different days, so reply rates may not be fair. Use --refresh for both.")
    if min(t["reviews"].values()) < 1000:
        print("WARNING: under 1,000 reviews for an app. Expect few or no reliable gaps.")


def samples(args):
    out = folder(args.period)
    for app in APPS:
        rows = [r for r in load(out, app) if r["stars"] <= 2 and args.theme in r["themes"]]
        print(f"\n=== {app}: {args.theme} ({len(rows)} negative reviews, random sample)")
        for r in random.Random(11).sample(rows, min(args.n, len(rows))):
            print(f"[{r['review_id'][:8]}] {r['stars']} star: {' '.join(r['review'].split())[:500]}")


def numbers(text):
    """Every number written in the text, except dates, years and star ratings."""
    text = re.sub(r"\b\d{2}/\d{2}/\d{4}\b|\b20\d\d\b|\b[1-5](?: ?(?:or|and|to|-) ?[1-5])?[ -]?stars?\b", " ", text)
    return [n.replace(",", "") for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]


def supported(number, known):
    places = len(number.partition(".")[2])
    return any(abs(float(number) - k) <= 0.5 * 10 ** -places + 1e-9 for k in known)


def check_story(story, accepted, rows):
    """List what is wrong with the draft: unapproved findings, unsupported numbers, private details."""
    problems = [f'"{k}" is missing or empty' for k in ("title", "summary", "actions", "limits") if not story.get(k)]
    known = {i: [float(n) for n in numbers(json.dumps(f, ensure_ascii=False))] for i, f in accepted.items()}
    everything = [n for values in known.values() for n in values]
    items = [(s, x) for s in ("gaps", "zomato_leads", "own_problems") for x in story.get(s, [])]
    for section, item in items:
        where, ids = f'{section}: "{item.get("heading", "")}"', item.get("finding_ids", [])
        if not ids or any(i not in accepted for i in ids):
            problems.append(f"{where} doesn't rest on findings that passed ({ids})")
            continue
        text = " ".join(str(item.get(k, "")) for k in ("heading", "text", "caveat", "measure", "swiggy", "zomato"))
        for n in numbers(text):
            if not supported(n, [k for i in ids for k in known[i]]):
                problems.append(f"{where}: {n} isn't in {', '.join(ids)}")
        for code in item.get("review_ids", []):
            if len(code) != 8 or sum(r["review_id"].startswith(code) for r in rows) != 1:
                problems.append(f'{where}: "{code}" does not match exactly one review')
    rest = [story.get("title", ""), story.get("summary", ""), *story.get("limits", []),
            *(f"{a.get('heading', '')} {a.get('text', '')}" for a in story.get("actions", []))]
    problems += [f'"{n}" in the title, summary, actions or limits isn\'t in any finding that passed'
                 for text in rest for n in numbers(text) if not supported(n, everything)]
    if re.search(r"[\w.+-]+@[\w-]+\.\w+|(?<!\d)(?:\+?91[ -]?)?[6-9]\d{4}[ -]?\d{5}(?!\d)", json.dumps(story, ensure_ascii=False)):
        problems.append("the text seems to contain an email address or phone number")
    return problems


def verdict(c, lower_is_better=True):
    """Which app does better, or too close to call once the number of comparisons is allowed for."""
    s, z, n = c["swiggy"], c["zomato"], c["swiggy"]["of"] + c["zomato"]["of"]
    pooled = (s["count"] + z["count"]) / n if n else 0
    if not s["of"] or not z["of"] or pooled in (0, 1):
        return "Too close to call"
    diff = z["count"] / z["of"] - s["count"] / s["of"]
    score = diff / math.sqrt(pooled * (1 - pooled) * (1 / s["of"] + 1 / z["of"]))
    if math.erfc(abs(score) / math.sqrt(2)) * TESTS >= 0.05:
        return "Too close to call"
    return "Zomato" if (diff < 0) == lower_is_better else "Swiggy"


STYLE = """
:root{color-scheme:light dark;--bg:light-dark(#fff,#111);--fg:light-dark(#141413,#f2f2f0);--muted:light-dark(#626262,#a8a8a4);--line:light-dark(#ddd,#333);--red:#cb202d}
body{margin:0;padding:clamp(16px,2.5vw,32px);background:var(--bg);color:var(--fg);font:16px/1.5 system-ui,sans-serif}
main{max-width:1000px;margin:0 auto}header{background:var(--red);color:#fff;border-radius:8px;padding:clamp(20px,4vw,40px)}
h1{font-size:clamp(28px,4vw,40px);line-height:1.1;margin:10px 0 14px;max-width:24ch}h2{font-size:24px;line-height:1.2;margin:0 0 10px}
h3{font-size:17px;margin:0 0 4px}p{margin:0 0 10px;max-width:70ch}section{padding:30px 0;border-bottom:1px solid var(--line)}
article{padding:18px 0;border-top:1px solid var(--line)}article:first-of-type{border-top:0}
.pair{display:flex;gap:36px;margin:8px 0 10px}.pair b{display:block;font-size:30px;line-height:1.2}.note,.pair span,code{font-size:14px;color:var(--muted)}
.table{overflow-x:auto}table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}th,td{text-align:left;padding:8px 12px 8px 0;border-bottom:1px solid var(--line)}
th{font-size:14px;color:var(--muted);font-weight:500}.n{text-align:right}li{margin:6px 0;max-width:75ch}
"""


def page(args):
    out = folder(args.period)
    info, figures, story = (read_json(out / f"{n}.json") for n in ("period", "figures", "story"))
    files = sorted(out.glob("challenge_*.json"))
    if not files:
        raise SystemExit("There are no challenge_*.json files, so no finding has been checked.")
    findings = {f["id"]: f for path in files for f in read_json(path)}
    accepted = {i: f for i, f in findings.items() if f["verdict"] in ("PASS", "FIX")}
    rows = {a: report.read_rows(out / f"{a}_en.csv") for a in APPS}
    if any(len(rows[a]) != figures["all"]["reviews"][a] for a in APPS):
        raise SystemExit("The review files changed after the figures were made. Run count again.")
    problems = check_story(story, accepted, rows["swiggy"] + rows["zomato"])
    if problems:
        raise SystemExit("story.json needs fixing:\n- " + "\n- ".join(problems))

    def esc(value): return html.escape(str(value))

    def rate(c, app):  # from the counts: rounding a rate that is already rounded can be wrong
        return f"{c['per'] * c[app]['count'] / c[app]['of']:.1f}" if c[app]["of"] else "–"

    def article(x):
        pair = (f'<div class="pair"><div><b>{esc(x["swiggy"])}</b><span>Swiggy</span></div><div><b>{esc(x["zomato"])}</b>'
                f'<span>Zomato</span></div></div><p class="note">{esc(x["measure"])}</p>') if x.get("swiggy") else ""
        caveat = f'<p class="note">Keep in mind: {esc(x["caveat"])}</p>' if x.get("caveat") else ""
        codes = f'<p class="note">Example reviews: <code>{esc(", ".join(x["review_ids"]))}</code></p>' if x.get("review_ids") else ""
        return f"<article><h3>{esc(x['heading'])}</h3>{pair}<p>{esc(x['text'])}</p>{caveat}{codes}</article>"

    def section(title, items, empty=""):
        body = "".join(map(article, items)) or (f"<p>{empty}</p>" if empty else "")
        return f"<section><h2>{title}</h2>{body}</section>" if body else ""

    t = figures["all"]
    lines = [("Negative reviews (1 or 2 stars), % of reviews", t["negative_pct"], True),
             ("Negative reviews with a public reply, %", t["negative_replied_pct"], False)]
    lines += [(f"{k}, complaints per 1,000 reviews", v["per_1000_reviews"], True) for k, v in t["complaints"].items()]
    table = "".join(f'<tr><td>{esc(name)}</td><td class="n">{rate(c, "swiggy")}</td><td class="n">{rate(c, "zomato")}</td>'
                    f"<td>{verdict(c, low)}</td></tr>" for name, c, low in lines)
    average = t["average_rating"]
    dropped = [f for f in findings.values() if f["verdict"] == "DROP"]
    hindi = ", ".join(f"{NAMES[a]} {'unknown' if n is None else n}" for a, n in figures["hindi_not_included"].items())
    missing = [f"{NAMES[a]} has no reviews on {info['days'] - n} of {info['days']} days, so its data may be incomplete."
               for a, n in figures.get("days_with_reviews", {}).items() if n < info["days"]]
    limits = [*story["limits"], *missing,
              "Themes come from fixed word rules, so some reviews are missed or sorted wrongly. One review can match several.",
              f"Only English reviews are counted. Hindi reviews left out: {hindi}.",
              "Swiggy's app includes Instamart groceries, while Blinkit is separate from Zomato. "
              f"Reviews that mention groceries: Swiggy {figures['grocery_mentions']['swiggy']}, Zomato {figures['grocery_mentions']['zomato']}."]
    text = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Swiggy and Zomato review comparison, {esc(info['label'])}</title><style>{STYLE}</style></head><body><main>
<header><p>DRAFT for approval. Swiggy and Zomato on Google Play, {esc(info['dates'])}</p><h1>{esc(story['title'])}</h1><p>{esc(story['summary'])}</p></header>
{section("Where Swiggy does well and Zomato does not", story.get("gaps", []), "No gap passed the checks for this period.")}
<section><h2>The full comparison</h2><p>{t['reviews']['swiggy']:,} Swiggy and {t['reviews']['zomato']:,} Zomato reviews. Average stars: Swiggy {average['swiggy']}, Zomato {average['zomato']}.</p>
<div class="table"><table><thead><tr><th>Measure</th><th class="n">Swiggy</th><th class="n">Zomato</th><th>Doing better</th></tr></thead><tbody>{table}</tbody></table></div></section>
{section("Where Zomato is ahead", story.get("zomato_leads", []))}
{section("Zomato problems that are not a gap with Swiggy", story.get("own_problems", []))}
<section><h2>Suggestions to discuss</h2>{"".join(f"<article><h3>{esc(a['heading'])}</h3><p>{esc(a['text'])}</p></article>" for a in story["actions"])}</section>
<section><h2>Limits</h2><ul>{"".join(f"<li>{esc(x)}</li>" for x in limits)}</ul>
<p class="note">{len(findings)} findings and rules were tested: {len(accepted)} passed, some after correction, and {len(dropped)} were dropped.</p></section>
</main></body></html>
"""
    (out / "draft.html").write_text(text, encoding="utf-8")
    print(f"Saved {(out / 'draft.html').relative_to(ROOT).as_posix()}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("period")
    choice = p.add_mutually_exclusive_group()
    choice.add_argument("--last-months", type=int)
    choice.add_argument("--last-days", type=int)
    choice.add_argument("--start")
    p.add_argument("--end")
    p.set_defaults(run=period)
    p = commands.add_parser("fetch")
    p.add_argument("period")
    p.add_argument("app", choices=APPS)
    p.add_argument("--refresh", action="store_true")
    p.set_defaults(run=fetch)
    for name, run in (("count", count), ("page", page)):
        p = commands.add_parser(name)
        p.add_argument("period")
        p.set_defaults(run=run)
    p = commands.add_parser("samples")
    p.add_argument("period")
    p.add_argument("theme", choices=list(RULES))
    p.add_argument("--n", type=int, default=25)
    p.set_defaults(run=samples)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
