"""Keeps the Miro architecture board in step with zomato-pm's files.

    architecture.py check              list what changed since the board was last updated
    architecture.py plan               print the code that updates Miro (run it in Composio's remote workbench)
    architecture.py synced '<json>'    record the ids that code printed, once Miro is updated
    architecture.py unchanged "why"    record file changes that don't alter the architecture
    architecture.py hook               Stop hook: asks Claude to update the board before it finishes

docs/architecture.json is the source. The board's id and state stay in a file that git ignores,
so a copy of this project without that file is never asked to update the board.
"""
import argparse
import hashlib
import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs" / "architecture.json"
STATE = ROOT / ".claude" / "agent-memory-local" / "architecture-state.json"
HOME = Path.home() / ".claude"
WATCHED = [
    (ROOT, "CLAUDE.md"), (ROOT, "*.py"), (ROOT, ".claude/agents/*.md"), (ROOT, ".claude/scripts/*.py"),
    (ROOT, ".claude/skills/**/*"), (ROOT, ".claude/settings.json"),
    (HOME, "skills/email-draft/**/*"), (HOME, "hooks/block-email-send.cjs"),
]
COL, WIDTH, ROW, HEIGHT = 385, 335, 270, 250
STYLES = {"box": ["#ffffff", "#c9c9c9", "#1c1c1c", "normal"], "you": ["#fbe9ea", "#b3202c", "#1c1c1c", "normal"],
          "gate": ["#1c1c1c", "#1c1c1c", "#ffffff", "normal"], "gap": ["#ffffff", "#8a8a8a", "#1c1c1c", "dashed"],
          "head": ["#b3202c", "#b3202c", "#ffffff", "normal"], "plain": ["#ffffff", "#ffffff", "#1c1c1c", "normal"]}

# Runs in Composio's workbench, which supplies run_composio_tool.
CELL = '''
import json, io, contextlib
def call(slug, args):
    with contextlib.redirect_stdout(io.StringIO()):
        res, err = run_composio_tool(slug, {"board_id": P["board"], **args}, account=P["account"])
    if err: raise RuntimeError(f"{slug}: {err}")
    d = res
    while isinstance(d, dict) and "data" in d and "id" not in d: d = d["data"]
    return d
def shape(b):
    fill, border, color, line = P["styles"][b["kind"]]
    return {"type": "shape", "data": {"shape": "round_rectangle", "content": b["html"]},
            "style": {"fillColor": fill, "borderColor": border, "color": color, "borderStyle": line, "borderWidth": 2, "fontSize": b["size"],
                      "fontFamily": "open_sans", "textAlign": "left", "textAlignVertical": "top", "fillOpacity": 1.0},
            "geometry": {"width": b["w"], "height": b["h"]}, "position": {"x": b["x"], "y": b["y"], "origin": "center"}}
ids, error = dict(P["ids"]), None
try:
    if P["frame"]:
        f = P["frame"]
        ids["frame"] = call("MIRO_CREATE_ITEMS_IN_BULK", {"items": [{"type": "frame", "data": {"title": f["title"], "format": "custom"},
            "style": {"fillColor": "#ffffff"}, "geometry": {"width": f["w"], "height": f["h"]}, "position": {"x": f["x"], "y": f["y"], "origin": "center"}}]})[0]["id"]
    for i in range(0, len(P["create"]), 20):
        part = P["create"][i:i + 20]
        for b, item in zip(part, call("MIRO_CREATE_ITEMS_IN_BULK", {"items": [shape(b) for b in part]})): ids[b["key"]] = item["id"]
    for b in P["update"]:
        s = shape(b)
        style = {k: str(s["style"][k]) for k in ("fillColor", "borderColor", "color", "borderStyle")}
        call("MIRO_UPDATE_SHAPE_ITEM", {"item_id": ids[b["key"]], "data": {"content": b["html"]}, "style": style})
    for k in P["delete"]:
        call("MIRO_DELETE_ITEM", {"item_id": ids[k]}); ids.pop(k)
    for a, b, start, end in P["arrows"]:
        ids[f"{a}>{b}"] = call("MIRO_CREATE_CONNECTOR", {"shape": "elbowed", "startItem": {"id": ids[a], "snapTo": start}, "endItem": {"id": ids[b], "snapTo": end},
            "style": {"strokeColor": "#555555", "strokeWidth": 3, "endStrokeCap": "stealth", "startStrokeCap": "none"}})["id"]
except Exception as e: error = str(e)[:500]
print("ERROR " + error if error else "OK", json.dumps(ids, separators=(",", ":")))
'''


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def files_now():
    found = {}
    for base, pattern in WATCHED:
        for path in base.glob(pattern):
            if path.is_file() and "__pycache__" not in path.parts:
                name = ("~/.claude/" if base == HOME else "") + path.relative_to(base).as_posix()
                found[name] = digest(path.read_text(encoding="utf-8", errors="replace"))
    return found


def layout():
    """Return every box on the board, with its position inside the frame, and the frame's size."""
    data = json.loads(SOURCE.read_text(encoding="utf-8"))
    boxes = []

    def add(key, x, y, w, h, kind, title, body="", file="", size=16):
        text = f"<p><strong>{html.escape(title, quote=False)}</strong></p>"
        text += f"<p>{html.escape(body, quote=False)}</p>" if body else ""
        text += f"<p><em>{html.escape(file, quote=False)}</em></p>" if file else ""
        boxes.append({"key": key, "x": x + w / 2, "y": y + h / 2, "w": w, "h": h, "kind": kind, "html": text, "size": size})

    full = 5 * COL + WIDTH
    add("title", 60, 40, full, 100, "plain", data["title"], data["subtitle"], size=26)
    for i, name in enumerate(data["columns"]):
        add(f"head{i}", 60 + i * COL, 160, WIDTH, 48, "head", name)
    for b in data["boxes"]:
        add(b["key"], 60 + b["col"] * COL, 225 + b["row"] * ROW, WIDTH, HEIGHT, b["kind"], b["title"], b["body"], b.get("file", ""))
    low = 225 + (max(b["row"] for b in data["boxes"]) + 1) * ROW + 20
    add("head_files", 60, low, 3 * COL + WIDTH, 48, "head", "Where everything lives")
    add("head_gaps", 60 + 4 * COL, low, COL + WIDTH, 48, "head", "Gaps to know about")
    for b in data["lower"]:
        add(b["key"], 60 + b["col"] * COL, low + 65, WIDTH, 190, b["kind"], b["title"], b["body"])
    add("changes", 60, low + 275, full, 170, "box", "Latest changes")
    boxes[-1]["html"] += "".join(f"<p>{html.escape(c, quote=False)}</p>" for c in data["changes"][:4])
    keys = [b["key"] for b in boxes]
    if len(keys) != len(set(keys)):
        raise SystemExit("Two boxes in architecture.json have the same key.")
    place = {b["key"]: b for b in data["boxes"]}
    arrows = []
    for a, b in data["arrows"]:
        if a not in place or b not in place:
            raise SystemExit(f"The arrow {a} to {b} names a box that doesn't exist.")
        if place[a]["col"] == place[b]["col"]:
            sides = ["bottom", "top"] if place[a]["row"] < place[b]["row"] else ["top", "bottom"]
        else:
            sides = ["right", "left"] if place[a]["col"] < place[b]["col"] else ["left", "right"]
        arrows.append([a, b, *sides])
    return data, boxes, arrows, (full + 120, low + 485)


def board_now():
    _, boxes, arrows, _ = layout()
    now = {b["key"]: digest(b["kind"] + b["html"]) for b in boxes}
    now.update({f"{a}>{b}": "arrow" for a, b, *_ in arrows})
    return now


def load():
    return json.loads(STATE.read_text(encoding="utf-8"))


def save(state):
    STATE.write_text(json.dumps(state, indent=1), encoding="utf-8")


def differences(state):
    def compare(old, new):
        return sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))
    return compare(state.get("files", {}), files_now()), compare(state.get("drawn", {}), board_now())


def plan(state):
    data, boxes, arrows, (w, h) = layout()
    ids, drawn, now = state.get("ids", {}), state.get("drawn", {}), board_now()
    left, top = state["origin"]
    for b in boxes:
        b["x"], b["y"] = b["x"] + left, b["y"] + top
    payload = {
        "board": state["board"], "account": state["account"], "ids": ids, "styles": STYLES,
        "frame": None if "frame" in ids else {"title": data["title"], "x": left + w / 2, "y": top + h / 2, "w": w, "h": h},
        "create": [b for b in boxes if b["key"] not in ids],
        "update": [b for b in boxes if b["key"] in ids and drawn.get(b["key"]) != now[b["key"]]],
        "delete": sorted((k for k in ids if k != "frame" and ">" not in k and k not in now)),
        "arrows": [a for a in arrows if f"{a[0]}>{a[1]}" not in ids],
    }
    needed = {b["key"] for b in payload["update"]} | set(payload["delete"]) | {k for a in payload["arrows"] for k in a[:2]}
    payload["ids"] = {k: ids[k] for k in ids if k in needed}
    gone = [k for k in ids if ">" in k and k not in now and not set(k.split(">")) & set(payload["delete"])]
    print(f"P = json.loads({json.dumps(payload, separators=(',', ':'))!r})".join(["import json\n", CELL]))
    if gone:
        print(f"Also delete these arrows with MIRO_DELETE_CONNECTOR: {', '.join(f'{k} = {ids[k]}' for k in gone)}", file=sys.stderr)


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "plan", "hook"):
        commands.add_parser(name)
    commands.add_parser("synced").add_argument("ids")
    commands.add_parser("unchanged").add_argument("why")
    args = parser.parse_args()

    if args.command == "hook":
        call = json.loads(sys.stdin.buffer.read().decode("utf-8-sig") or "{}")
        if not STATE.exists() or call.get("stop_hook_active"):  # ask once, never loop
            return 0
    elif not STATE.exists():
        raise SystemExit("This copy of the project isn't linked to a Miro board.")
    state = load()

    if args.command == "plan":
        plan(state)
        return 0
    if args.command == "synced":
        given, now = json.loads(args.ids), board_now()
        ids = {**state.get("ids", {}), **given}
        missing = [k for k in differences(state)[1] if k in now and k not in given]
        if missing:
            raise SystemExit(f"Not recorded. These aren't on the board yet: {', '.join(missing)}")
        save({**state, "ids": {k: v for k, v in ids.items() if k in now or k == "frame"}, "drawn": now, "files": files_now()})
        print("Recorded. The board matches the files.")
        return 0
    files, boxes = differences(state)
    if args.command == "unchanged":
        if boxes:
            raise SystemExit(f"architecture.json has changes that aren't on the board: {', '.join(boxes)}")
        save({**state, "files": files_now(), "note": args.why})
        print(f"Recorded without a board change: {args.why}")
        return 0
    if not files and not boxes:
        if args.command == "check":
            print("The board matches the files.")
        return 0
    lines = ["The Miro architecture board is out of date."]
    lines += [f"Changed files: {', '.join(files)}"] if files else []
    lines += [f"Boxes not yet updated in Miro: {', '.join(boxes)}"] if boxes else []
    lines.append("Follow \"Keeping the architecture board current\" in CLAUDE.md, then tell the user what changed on the board.")
    print("\n".join(lines), file=sys.stderr if args.command == "hook" else sys.stdout)
    return 2 if args.command == "hook" else 1


if __name__ == "__main__":
    sys.exit(main())
