"""Fetch one month of public Zomato Play Store reviews and save them as a CSV.

Usage: python fetch_reviews.py [--month YYYY-MM] [--lang en]
The default month is the last complete month, in Indian time.
"""

import argparse
import csv
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from google_play_scraper import Sort, reviews

APP_ID = "com.application.zomato"
COUNTRY = "in"
IST = timezone(timedelta(hours=5, minutes=30))
PAGE_SIZE = 4500  # the most Google Play returns per request
ATTEMPTS = 3
# Reviewer names and photos are left out on purpose: they are personal data.
COLUMNS = [
    "review_id", "date", "rating", "review", "thumbs_up",
    "app_version", "developer_reply", "reply_date",
]


def month_bounds(month):
    if month:
        start = datetime.strptime(month, "%Y-%m").replace(tzinfo=IST)
    else:
        this_month = datetime.now(IST).replace(
            day=1, hour=0, minute=0, second=0, microsecond=0
        )
        start = (this_month - timedelta(days=1)).replace(day=1)
    end = (start + timedelta(days=32)).replace(day=1)
    return start, end


def fetch_page(lang, token):
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return reviews(
                APP_ID, lang=lang, country=COUNTRY, sort=Sort.NEWEST,
                count=PAGE_SIZE, continuation_token=token,
            )
        except Exception:
            if attempt == ATTEMPTS:
                raise
            time.sleep(5 * attempt)


def fetch_month(start, end, lang):
    """Page back from the newest review until we pass the start of the month."""
    found = {}
    token = None
    while True:
        page, token = fetch_page(lang, token)
        for r in page:
            if start <= r["at"].astimezone(IST) < end:
                found[r["reviewId"]] = r
        if page:
            oldest = page[-1]["at"].astimezone(IST)
            print(f"  read {len(page)} reviews, back to {oldest:%d/%m/%Y}")
            if oldest < start:
                break
        if not page or token.token is None:
            print("  WARNING: Google Play ran out before the start of the month, "
                  "so this file may be incomplete.")
            break
        time.sleep(1)
    return sorted(found.values(), key=lambda r: r["at"])


def safe_text(value):
    """Stop spreadsheets from running text such as '=...' as a formula."""
    value = value or ""
    return "'" + value if value.startswith(("=", "+", "-", "@")) else value


def local_time(value):
    return value.astimezone(IST).strftime("%Y-%m-%d %H:%M:%S") if value else ""


def write_csv(rows, path):
    path.parent.mkdir(exist_ok=True)
    # utf-8-sig lets Excel show emoji and Hindi text correctly.
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(COLUMNS)
        for r in rows:
            writer.writerow([
                r["reviewId"], local_time(r["at"]), r["score"],
                safe_text(r["content"]), r["thumbsUpCount"],
                r["reviewCreatedVersion"] or "",
                safe_text(r["replyContent"]), local_time(r["repliedAt"]),
            ])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--month", help="YYYY-MM; default is the last complete month")
    parser.add_argument("--lang", default="en", help="review language (default: en)")
    args = parser.parse_args()

    start, end = month_bounds(args.month)
    print(f"Fetching '{args.lang}' reviews for {start:%m/%Y}")
    rows = fetch_month(start, end, args.lang)
    if not rows:
        raise SystemExit("No reviews found, so no file was written.")
    path = Path(__file__).parent / "data" / f"zomato_reviews_{start:%Y-%m}_{args.lang}.csv"
    write_csv(rows, path)
    print(f"Saved {len(rows)} reviews to {path}")


if __name__ == "__main__":
    main()
