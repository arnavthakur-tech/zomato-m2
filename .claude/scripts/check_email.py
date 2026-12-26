"""Checks an email before zomato-pm saves it as a Gmail draft.

    check_email.py check emails/<name>    check email.json, write evidence.md
    check_email.py hook                   PreToolUse hook: reads the tool call on stdin and
                                          blocks a draft that doesn't match a passing email.json

The hook runs every check again itself, so a draft can't be saved on an old or edited result.
It never sends anything and makes no network requests.
"""
import argparse
import html
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EMAILS = ROOT / "emails"
REPORTS = ROOT / "report"

MAX_WORDS, AIM_WORDS, MAX_SUBJECT = 120, 80, 70
TAGS = {"p", "br", "a", "ul", "ol", "li", "strong", "b", "em", "i", "div", "span"}
# From the "Keep out" list in the email-draft skill's voice guide.
STIFF = ["leverage", "delve", "utilise", "utilize", "furthermore", "moreover", "facilitate", "streamline",
         "robust", "seamless", "crucial", "pivotal", "endeavour", "in order to", "it is worth noting",
         "please note that", "i would like us to"]
MONTHS = "January February March April May June July August September October November December".split()
WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
FRACTIONS = {"half": 50, "a third": 100 / 3, "one third": 100 / 3, "two thirds": 200 / 3,
             "a quarter": 25, "one quarter": 25, "three quarters": 75}

N = r"(?:\d[\d,]*(?:\.\d+)?|" + "|".join(WORDS) + ")"
NUMBER = re.compile(
    rf"(?P<ratio>\b{N}\s+(?:in|out of)\s+(?:every\s+)?{N}\b)"
    rf"|(?P<fraction>\b(?:{'|'.join(sorted(FRACTIONS, key=len, reverse=True)).replace(' ', '[ -]')})\b)"
    r"|(?P<digits>(?<![\w.,-])\d[\d,]*(?:\.\d+)?(?P<pct>\s?%|\s+per\s?cent\b)?)", re.I)


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.text, self.links, self.tags, self._link = [], [], set(), None

    def handle_starttag(self, tag, attrs):
        self.tags.add(tag)
        if tag in ("p", "br", "li", "div"):
            self.text.append("\n")
        if tag == "a":
            self._link = [dict(attrs).get("href") or "", ""]

    def handle_endtag(self, tag):
        if tag == "a" and self._link:
            self.links.append(tuple(self._link))
            self._link = None

    def handle_data(self, data):
        self.text.append(data)
        if self._link:
            self._link[1] += data


def read_page(body):
    page = Page()
    page.feed(body)
    page.close()
    lines = [" ".join(line.split()) for line in "".join(page.text).split("\n")]
    return "\n".join(line for line in lines if line), page


def same(a, b):
    """Compare two email bodies, ignoring spacing between tags."""
    def tidy(s):
        return re.sub(r"\s+", " ", re.sub(r"\s*(<[^>]+>)\s*", r"\1", html.unescape(s or ""))).strip()
    return tidy(a) == tidy(b)


def to_number(s):
    s = s.lower().replace(",", "")
    return WORDS[s] if s in WORDS else float(s)


def number_value(match):
    """Return (value, decimals shown, is a share)."""
    if match["ratio"]:
        a, b = re.split(r"\s+(?:in|out of)\s+(?:every\s+)?", match["ratio"], flags=re.I)
        return 100 * to_number(a) / to_number(b), 0, True
    if match["fraction"]:
        return FRACTIONS[re.sub(r"[ -]", " ", match["fraction"].lower())], 0, True
    digits = re.match(r"[\d,.]+", match["digits"])[0].replace(",", "")
    return float(digits), len(digits.partition(".")[2]), bool(match["pct"])


def look_up(source):
    """'2026-08/themes/Customer support/share_pct' -> value from that report's files."""
    period, _, path = source.partition("/")
    parts = path.split("/")
    if not re.fullmatch(r"[\w-]+", period):
        raise ValueError("start the source with a report folder name, such as 2026-08")
    name = "story.json" if parts[0] == "story" else "figures.json"
    file = REPORTS / period / name
    if not file.exists():
        raise ValueError(f"there is no {file.relative_to(ROOT).as_posix()}")
    value = json.loads(file.read_text(encoding="utf-8"))
    value = value if parts[0] == "story" else value["data"]
    for part in parts[1:] if parts[0] == "story" else parts:
        if isinstance(value, list):
            rows = [row for row in value if isinstance(row, dict) and part in row.values()]
            if not rows and len(value) == 1 and part in value[0]:  # summary has one row
                value = value[0][part]
                continue
            if len(rows) != 1:
                raise ValueError(f'"{part}" matches {len(rows)} rows')
            value = rows[0]
        elif isinstance(value, dict) and part in value:
            value = value[part]
        else:
            raise ValueError(f'"{part}" is not in the report')
    if isinstance(value, (dict, list)):
        raise ValueError("the source must name one figure or one piece of text")
    return value


def compare(quote, match, source_value, field):
    """Return a problem, or None if the wording fits the figure."""
    value, decimals, share = number_value(match)
    if share != field.endswith("_pct"):
        return "one is a percentage and the other isn't"
    before = quote[:match.start()].lower()
    hedge = re.search(r"(more than|over|above|less than|fewer than|under|below|about|around|roughly|nearly|almost)"
                      r"(?:\s+a)?\s*$", before)
    word = hedge[1] if hedge else ""
    if word in ("more than", "over", "above"):
        ok = source_value > value and (source_value - value <= 10 if share else source_value <= value * 1.1)
    elif word in ("less than", "fewer than", "under", "below", "nearly", "almost"):
        ok = source_value < value and (value - source_value <= 10 if share else source_value >= value * 0.9)
    elif word:
        ok = abs(source_value - value) <= (2 if share else value * 0.05)
    else:
        ok = abs(source_value - value) <= 0.5 * 10 ** -decimals + 1e-9
    return None if ok else f"the report says {source_value:,}{'%' if share else ''}"


def skip_spans(text, periods):
    """Parts of the text whose digits aren't claims: dates, months, ticket codes."""
    spans = [m.span() for m in re.finditer(r"\b\d{2}/\d{2}/\d{4}\b|\b[A-Z][A-Z0-9]+-\d+\b", text)]
    spans += [m.span() for m in re.finditer(rf"\b(?:{'|'.join(MONTHS)})(?:\s+(?:to|and)\s+(?:{'|'.join(MONTHS)}))?\s+\d{{4}}\b", text)]
    return spans


def check(folder):
    """Return (problems, warnings, evidence rows, email)."""
    problems, warnings, rows = [], [], []
    email = json.loads((folder / "email.json").read_text(encoding="utf-8"))
    subject, body = email.get("subject", ""), email.get("html", "")
    kept = email.get("kept_from_user", [])
    text, page = read_page(body)
    own = text  # the agent's own words, without phrases the user wrote in Gmail
    for phrase in kept:
        if phrase not in text and phrase not in subject:
            problems.append(f'kept_from_user has words that aren\'t in the email: "{phrase}"')
        own = own.replace(phrase, " ")

    # Subject, recipients and length
    if not subject and not email.get("reply"):
        problems.append("The subject is empty.")
    if len(subject) > MAX_SUBJECT and subject not in kept:
        problems.append(f"The subject has {len(subject)} characters. The most is {MAX_SUBJECT}.")
    if not email.get("updates_draft") and any(email.get(k) for k in ("to", "cc", "bcc")):
        problems.append("To, Cc and Bcc must be empty in a new draft.")
    words = len(text.split())
    if not words:
        problems.append("The email has no text.")
    elif words > MAX_WORDS and not email.get("longer_reason"):
        problems.append(f"The email has {words} words. The most is {MAX_WORDS}, unless longer_reason says why.")
    elif words > AIM_WORDS:
        warnings.append(f"The email has {words} words. The aim is 50 to {AIM_WORDS}.")

    # Wording
    everything = f"{subject}\n{own}" if subject not in kept else own
    for phrase in STIFF:
        if re.search(rf"\b{re.escape(phrase)}", everything, re.I):
            problems.append(f'Stiff wording: "{phrase}".')
    if re.search(r"[\u2013\u2014;]|\s--?\s", everything):
        problems.append("Remove long dashes and semicolons.")
    if re.search(r"\[[^\]]*\]|\{\{|\bTODO\b|\bTBC\b|\bXX+\b|lorem ipsum", everything, re.I):
        problems.append("There is a placeholder that hasn't been filled in.")
    if re.search(r"[\w.+-]+@[\w-]+\.\w+", everything) or re.search(r"(?<![\d,.])(?:\+?91[\s-]?)?[6-9]\d{4}[\s-]?\d{5}(?!\d)", everything):
        problems.append("There is an email address or phone number in the text.")

    # Links and formatting
    if page.tags - TAGS:
        problems.append(f"Unexpected formatting: {', '.join(sorted(page.tags - TAGS))}.")
    for url, label in page.links:
        if not re.match(r"https://[\w.-]+\.\w+(/|$)", url):
            problems.append(f'The link "{label}" doesn\'t go to a full https address.')
        if not label.strip() or re.match(r"https?://|www\.", label.strip()):
            problems.append(f"Use words for the link text, not the address: {url}")
    if re.search(r"https?://|www\.", everything):
        problems.append("There is a bare web address in the text. Link words instead.")

    # Figures
    periods, covered = set(), []
    for claim in email.get("claims", []):
        quote, source = claim.get("quote", ""), claim.get("source", "")
        where = "subject" if quote and quote in subject else "email" if quote and quote in text else None
        if not where:
            problems.append(f'This claim isn\'t in the email word for word: "{quote}"')
            continue
        if source.startswith("user:") and source[5:].strip():
            rows.append((quote, source, "from the user, not checked"))
            warnings.append(f'Only the user can confirm: "{quote}"')
            covered.append(quote)
            continue
        try:
            value = look_up(source)
        except (ValueError, KeyError) as error:
            problems.append(f'Source for "{quote}": {error}.')
            continue
        periods.add(source.split("/")[0])
        numbers = [m for m in NUMBER.finditer(quote)
                   if not any(a <= m.start() < b for a, b in skip_spans(quote, periods))]
        if isinstance(value, str):
            missing = [m[0] for m in numbers
                       if not re.search(rf"(?<![\d.,]){re.escape(m[0])}(?![\d%]|[.,]\d)", value, re.I)]
            if missing:
                problems.append(f'"{quote}": {", ".join(missing)} isn\'t in that part of the report.')
                continue
            rows.append((quote, source, value))
        elif len(numbers) != 1:
            problems.append(f'"{quote}" must have exactly one number, because its source is one figure.')
            continue
        else:
            wrong = compare(quote, numbers[0], value, source.rsplit("/", 1)[-1])
            if wrong:
                problems.append(f'"{quote}" doesn\'t match its source: {wrong}.')
                continue
            rows.append((quote, source, f"{value:,}"))
        covered.append(quote)

    for part in (subject, text):
        spans = skip_spans(part, periods)
        for quote in covered:
            spans += [m.span() for m in re.finditer(re.escape(quote), part)]
        for m in NUMBER.finditer(part):
            if not any(a <= m.start() and m.end() <= b for a, b in spans):
                problems.append(f'No source for "{m[0].strip()}" in "{part[max(0, m.start() - 25):m.end() + 25].strip()}".')

    # An email about a report must say which period it covers
    for period in sorted(periods | ({email["report"]} if email.get("report") else set())):
        file = REPORTS / period / "figures.json"
        if not file.exists():
            problems.append(f"There is no report called {period}.")
        elif json.loads(file.read_text(encoding="utf-8"))["label"] not in f"{subject}\n{text}":
            problems.append(f'Say which period it covers: "{json.loads(file.read_text(encoding="utf-8"))["label"]}".')
    if email.get("report") and not email.get("claims"):
        problems.append("The email is about a report but has no claims to check.")
    return problems, warnings, rows, email


def write_evidence(folder, problems, warnings, rows, email):
    def cell(s):
        return str(s).replace("|", "\\|").replace("\n", " ")
    lines = [f"# Evidence: {email.get('subject') or folder.name}", "",
             f"**Result:** {'FAIL' if problems else 'PASS'}", ""]
    lines += [f"- Problem: {p}" for p in problems] + [f"- Note: {w}" for w in warnings]
    lines += ["", "| In the email | Source | What the source says |", "|---|---|---|"]
    lines += [f"| {cell(a)} | {cell(b)} | {cell(c)} |" for a, b, c in rows]
    (folder / "evidence.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def drafts_in(call):
    """Return the draft requests in a tool call, or raise ValueError if it can't be checked."""
    name, data = call.get("tool_name", ""), call.get("tool_input") or {}
    action = name.split("__")[-1]
    if re.fullmatch(r"(create|update)_draft", action):
        return [data]
    if action == "COMPOSIO_MULTI_EXECUTE_TOOL":
        found = []
        for tool in data.get("tools") or []:
            slug = str(tool.get("tool_slug", "")).upper()
            if "DRAFT" in slug and not re.search(r"_(GET|LIST|FETCH|SEARCH|DELETE)_", slug):
                found.append(tool.get("arguments") or {})
            elif re.search(r"PROXY|REMOTE", slug) and re.search(r"draft", json.dumps(tool), re.I):
                raise ValueError("Save drafts with the Gmail create or update draft tool, not another route.")
        return found
    if re.search(r"COMPOSIO_(PROXY_EXECUTE|REMOTE_BASH_TOOL|REMOTE_WORKBENCH)$", action) and re.search(r"draft", json.dumps(data), re.I):
        raise ValueError("Save drafts with the Gmail create or update draft tool, not another route.")
    return []


def people(value):
    if isinstance(value, str):
        value = value.split(",")
    return {str(v).strip().lower() for v in value or [] if str(v).strip()}


def draft_problem(draft):
    """Return why this draft can't be saved, or None."""
    body = draft.get("htmlBody") or draft.get("html_body") or draft.get("body") or ""
    to = people(draft.get("to")) | people(draft.get("recipient_email")) | people(draft.get("extra_recipients"))
    failed = None
    for folder in sorted(p.parent for p in EMAILS.glob("*/email.json")):
        try:
            email = json.loads((folder / "email.json").read_text(encoding="utf-8"))
        except ValueError:
            continue
        if not same(email.get("html"), body) or (draft.get("subject") or "") != email.get("subject", ""):
            continue
        problems, warnings, rows, email = check(folder)
        write_evidence(folder, problems, warnings, rows, email)
        if to != people(email.get("to")) or any(people(draft.get(k)) != people(email.get(k)) for k in ("cc", "bcc")):
            problems.append("The recipients differ from email.json.")
        draft_id = draft.get("draft_id") or draft.get("draftId") or ""
        if draft_id != (email.get("updates_draft") or ""):
            problems.append("updates_draft in email.json must match the draft being changed, and be empty for a new one.")
        if not problems:
            return None
        failed = f"{folder.name}: " + " ".join(problems)
    return failed or "No emails/<name>/email.json has exactly this subject and text."


def hook():
    try:
        call = json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
        problem = next((p for p in map(draft_problem, drafts_in(call)) if p), None)
    except Exception as error:  # a check that can't run must not let the draft through
        problem = str(error) or type(error).__name__
    if problem:
        sys.stderr.write(f"Draft not saved: {problem} Fix email.json, run check_email.py check on it, then save exactly that "
                         "text. Don't look for another way to save it.")
        return 2
    return 0


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check").add_argument("folder", type=Path)
    commands.add_parser("hook")
    args = parser.parse_args()
    if args.command == "hook":
        return hook()

    folder = args.folder.resolve()
    if folder.parent != EMAILS or not (folder / "email.json").exists():
        parser.error("give a folder inside emails/ that has an email.json")
    problems, warnings, rows, email = check(folder)
    write_evidence(folder, problems, warnings, rows, email)
    print("FAIL" if problems else "PASS")
    for line in [f"  Problem: {p}" for p in problems] + [f"  Note: {w}" for w in warnings]:
        print(line)
    print(f"Evidence: {(folder / 'evidence.md').relative_to(ROOT).as_posix()} ({len(rows)} claims traced)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
