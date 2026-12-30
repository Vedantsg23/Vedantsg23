#!/usr/bin/env python3
"""Grows garden.svg from public GitHub activity.

Every day with a contribution becomes a flower. More contributions make it
taller and wider. Runs daily in .github/workflows/garden.yml, which publishes
the picture on the "garden" branch. Needs only the Python standard library.

    GITHUB_TOKEN=... python scripts/garden.py <login> --out garden.svg
    python scripts/garden.py <login> --out garden.svg --data activity.json   # offline
"""
import argparse
import datetime as dt
import json
import math
import os
import pathlib
import random
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
GLYPHS = json.loads((ROOT / "scripts/glyphs.json").read_text(encoding="utf-8"))
PALETTE = ["#FF6FAE", "#FF4F6E", "#FFC857", "#FF9E4A", "#B48CFF", "#7CC8FF", "#8FF0C2", "#F5EFE2"]
CREAM, GOLD, SOFT = "#F5EFE2", "#F5C65B", "#B9B1A2"
W, H = 1160, 520

QUERY = """query($login:String!){user(login:$login){
  contributionsCollection{contributionCalendar{totalContributions weeks{contributionDays{date contributionCount}}}}
  repositories(first:100,ownerAffiliations:OWNER,isFork:false,privacy:PUBLIC){nodes{name primaryLanguage{name color}}}}}"""


def fetch(login):
    body = json.dumps({"query": QUERY, "variables": {"login": login}}).encode()
    req = urllib.request.Request("https://api.github.com/graphql", body, {
        "Authorization": "bearer " + os.environ["GITHUB_TOKEN"], "User-Agent": login})
    with urllib.request.urlopen(req, timeout=30) as res:
        data = json.load(res)
    if data.get("errors"):
        raise SystemExit(data["errors"])
    user = data["data"]["user"]
    days = [{"date": d["date"], "count": d["contributionCount"]}
            for w in user["contributionsCollection"]["contributionCalendar"]["weeks"] for d in w["contributionDays"]]
    langs = {}
    for repo in user["repositories"]["nodes"]:
        lang = repo["primaryLanguage"]
        if lang and repo["name"].lower() != login.lower():
            entry = langs.setdefault(lang["name"], {"name": lang["name"], "color": lang["color"], "repos": 0})
            entry["repos"] += 1
    return {"days": days, "languages": sorted(langs.values(), key=lambda l: (-l["repos"], l["name"]))}


# ---------- drawing helpers ----------
def n(v):
    return ("%.1f" % v).rstrip("0").rstrip(".") or "0"


def text_width(s, font, size):
    return sum(GLYPHS[font][c][0] for c in s) * size / 1000


def text(s, x, y, size, color, font="text", anchor="start"):
    """Text as outlines, so it looks the same on every device."""
    s = "".join(c for c in s if c in GLYPHS[font])
    width = text_width(s, font, size)
    x -= {"start": 0, "middle": width / 2, "end": width}[anchor]
    k, out, pen = size / 1000, [], 0
    for c in s:
        advance, d = GLYPHS[font][c]
        if d:
            out.append(f'<path transform="translate({pen} 0)" d="{d}"/>')
        pen += advance
    return f'<g transform="translate({n(x)} {n(y)}) scale({k:.4f})" fill="{color}">{"".join(out)}</g>'


# The field is seen from above and slightly to the left: recent weeks climb away to the right.
TURN, TILT, U = math.radians(-11.5), math.radians(46), 19.6
EX = (math.cos(TURN), math.sin(TURN) * math.sin(TILT))
EY = (-math.sin(TURN), math.cos(TURN) * math.sin(TILT))
OX, OY = 36, 360


def at(x, y, z=0.0):
    return OX + (x * EX[0] + y * EY[0]) * U, OY + (x * EX[1] + y * EY[1]) * U - z


def shape(points):
    return "M" + "L".join(f"{n(x)} {n(y)}" for x, y in points) + "Z"


def tile(x, y, pad=0.09):
    return shape([at(x + pad, y + pad), at(x + 1 - pad, y + pad), at(x + 1 - pad, y + 1 - pad), at(x + pad, y + 1 - pad)])


def flower(rng, size, height, color, petals, delay, date, count):
    """One flower, drawn from its own root at 0,0."""
    bend = rng.uniform(-0.1, 0.1) * height
    hx, hy = bend, -height
    petal = "".join(
        f'<ellipse cy="{n(-size * .57)}" rx="{n(size * .28)}" ry="{n(size * .46)}" transform="rotate({360 * i / petals:.0f})"/>'
        for i in range(petals))
    leaf = ""
    if height > 46:
        ly = -height * 0.42
        leaf = f'<path d="M{n(bend * .3)} {n(ly)}q{n(size * .5)} {n(-size * .5)} {n(size * .95)} {n(-size * .12)}q{n(-size * .5)} {n(size * .32)} {n(-size * .95)} {n(size * .12)}Z" fill="#3fae74"/>'
    label = f"{count} contribution{'s' if count != 1 else ''} on {date}"
    return (f'<g class="s" style="animation-delay:-{rng.uniform(0, 6):.1f}s"><title>{label}</title>'
            f'<path d="M0 0Q{n(-bend * .4)} {n(-height * .55)} {n(hx)} {n(hy)}" fill="none" stroke="#3a9e69" stroke-width="{n(max(1.4, size * .12))}" stroke-linecap="round"/>{leaf}'
            f'<g transform="translate({n(hx)} {n(hy)})"><circle r="{n(size * 2.7)}" fill="url(#h{PALETTE.index(color)})"/>'
            f'<g class="b" style="animation-delay:{delay:.2f}s"><g fill="{color}">{petal}</g>'
            f'<g fill="#fff" opacity=".28" transform="scale(.6)">{petal}</g><circle r="{n(size * .23)}" fill="#fff4dc"/></g></g></g>')


def draw(login, data):
    days = sorted(data["days"], key=lambda d: d["date"])
    first = dt.date.fromisoformat(days[0]["date"])
    start = first - dt.timedelta(days=(first.weekday() + 1) % 7)  # weeks begin on Sunday
    cells = []
    for d in days:
        date = dt.date.fromisoformat(d["date"])
        gap = (date - start).days
        cells.append((gap // 7, gap % 7, d["count"], date))
    weeks = max(c[0] for c in cells) + 1
    total = sum(c[2] for c in cells)
    active = [c for c in cells if c[2]]
    peak = max((c[2] for c in active), default=1)
    rng = random.Random(login)

    # soil and grass
    deep = 22
    corners = [at(-.5, -.5), at(weeks + .5, -.5), at(weeks + .5, 7.5), at(-.5, 7.5)]
    a, b, c, d = corners
    slab = (f'<path d="{shape([d, c, (c[0], c[1] + deep), (d[0], d[1] + deep)])}" fill="url(#soil)"/>'
            f'<path d="{shape([a, d, (d[0], d[1] + deep), (a[0], a[1] + deep)])}" fill="#1b1230"/>'
            f'<path d="{shape(corners)}" fill="#0b1210" stroke="url(#rim)" stroke-width="2" stroke-linejoin="round"/>')
    grass = "".join(tile(x, y) for x, y, count, _ in cells if not count)
    dim = "".join(tile(x, y) for x, y, count, _ in cells if not count and rng.random() < .3)

    # month names lying on the front edge
    months, seen, last = [], set(), -9
    m = f"matrix({EX[0]:.4f} {EX[1]:.4f} {EY[0]:.4f} {EY[1]:.4f} "
    for x, y, _, date in cells:
        key = (date.year, date.month)
        if key not in seen and date.day <= 7 and x - last >= 3 and x < weeks - 1:
            seen.add(key)
            last = x
            px, py = at(x + .1, 8.7)
            py += deep
            months.append(f'<g transform="{m}{n(px)} {n(py)})">{text(date.strftime("%b"), 0, 0, 20, SOFT)}</g>')

    # flowers, far to near
    plants, lit = [], []
    for x, y, count, date in sorted(active, key=lambda c: at(c[0] + .5, c[1] + .5)[1]):
        share = math.sqrt(count / peak)
        color = PALETTE[rng.randrange(len(PALETTE) - (count < 3))]
        size, height = 9 + 22 * share, 24 + 150 * share
        px, py = at(x + .5, y + .5)
        lit.append(f'<path d="{tile(x, y)}" fill="{color}" opacity="{.35 + .5 * share:.2f}"/>')
        plants.append(f'<g transform="translate({n(px)} {n(py)})">'
                      + flower(rng, size, height, color, rng.choice([5, 6, 8]), .15 + 1.9 * x / weeks, date.strftime("%d %b %Y"), count) + "</g>")

    # fireflies and stars
    sky = "".join(f'<circle cx="{n(rng.uniform(0, W))}" cy="{n(rng.uniform(0, 330))}" r="{n(rng.uniform(.5, 1.5))}" fill="#fff" opacity="{rng.uniform(.15, .7):.2f}"/>' for _ in range(90))
    flies = "".join(
        f'<circle class="f" cx="{n(rng.uniform(300, W - 20))}" cy="{n(rng.uniform(90, 420))}" r="{n(rng.uniform(1.6, 3))}" fill="{rng.choice(["#FFE7A8", "#FFC857", "#8FF0C2"])}" style="animation-delay:-{rng.uniform(0, 9):.1f}s"/>'
        for _ in range(16))

    # numbers
    best = max(active, key=lambda c: c[2], default=None)
    head = f"{total:,}"
    parts = [text(head, 44, 116, 104, CREAM, "big"),
             text("contributions in the last year", 48, 156, 25, CREAM, "bold")]
    if best:
        parts.append(text(f"{len(active)} days in bloom. Best day: {best[2]}, on {best[3].day} {best[3].strftime('%B')}", 48, 188, 20, SOFT))
    note = "Each flower is a day I contributed. The busier the day, the taller it grows."
    parts.append(text(note, W - 40, H - 26, 18, SOFT, anchor="end"))
    x = W - 40
    row = []
    for lang in reversed(data.get("languages", [])[:4]):
        label = f"{lang['name']} {lang['repos']}"
        x -= text_width(label, "text", 19)
        row.append(text(label, x, H - 58, 19, CREAM))
        x -= 15
        row.append(f'<circle cx="{n(x)}" cy="{H - 64.5}" r="6" fill="{lang["color"] or GOLD}"/>')
        x -= 24
    if row:
        row.append(text("Repos by main language", W - 40, H - 88, 17, SOFT, anchor="end"))

    halos = "".join(f'<radialGradient id="h{i}"><stop stop-color="{c}" stop-opacity=".62"/><stop offset=".35" stop-color="{c}" stop-opacity=".2"/><stop offset="1" stop-color="{c}" stop-opacity="0"/></radialGradient>' for i, c in enumerate(PALETTE))
    summary = f"{total} GitHub contributions by {login} in the last year, drawn as a garden of {len(active)} glowing flowers"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" role="img" aria-label="{summary}">
<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#120818"/><stop offset=".5" stop-color="#060509"/><stop offset="1" stop-color="#07101a"/></linearGradient>
<radialGradient id="m"><stop stop-color="#6a35e0" stop-opacity=".5"/><stop offset="1" stop-color="#6a35e0" stop-opacity="0"/></radialGradient><radialGradient id="o"><stop stop-color="#ff8a2a" stop-opacity=".28"/><stop offset="1" stop-color="#ff8a2a" stop-opacity="0"/></radialGradient>
<linearGradient id="soil" x1="0" y1="0" x2="1" y2="0"><stop stop-color="#33244f"/><stop offset="1" stop-color="#1a1230"/></linearGradient><linearGradient id="rim" x1="0" y1="1" x2="1" y2="0"><stop stop-color="#F5C65B"/><stop offset=".55" stop-color="#6d4bd0"/><stop offset="1" stop-color="#FF6FAE"/></linearGradient>
{halos}<clipPath id="r"><rect width="{W}" height="{H}" rx="26"/></clipPath></defs>
<style>.s{{animation:s 6s ease-in-out infinite}}@keyframes s{{0%,100%{{transform:rotate(-2.4deg)}}50%{{transform:rotate(2.4deg)}}}}.b{{animation:b 1.1s cubic-bezier(.2,1.5,.4,1) backwards}}@keyframes b{{from{{transform:scale(0) rotate(-120deg)}}}}.f{{animation:f 9s ease-in-out infinite}}@keyframes f{{0%,100%{{opacity:.1;transform:translate(0,0)}}25%{{opacity:.95;transform:translate(14px,-22px)}}50%{{opacity:.25;transform:translate(-8px,-38px)}}75%{{opacity:.9;transform:translate(-20px,-12px)}}}}@media (prefers-reduced-motion:reduce){{.s,.b,.f{{animation:none}}}}</style>
<g clip-path="url(#r)"><rect width="{W}" height="{H}" fill="url(#bg)"/><ellipse cx="900" cy="150" rx="600" ry="320" fill="url(#m)"/><ellipse cx="260" cy="470" rx="560" ry="230" fill="url(#o)"/>{sky}
{slab}<path d="{grass}" fill="#16241e"/><path d="{dim}" fill="#1c3027"/>{"".join(lit)}{"".join(months)}
{"".join(plants)}
{flies}{"".join(parts)}{"".join(row)}</g></svg>
'''


def main():
    args = argparse.ArgumentParser()
    args.add_argument("login")
    args.add_argument("--out", type=pathlib.Path, default=pathlib.Path("garden.svg"))
    args.add_argument("--data", type=pathlib.Path, help="read activity from a file instead of GitHub")
    args = args.parse_args()
    data = json.loads(args.data.read_text()) if args.data else fetch(args.login)
    if not data["days"]:
        raise SystemExit("no activity returned, keeping the old garden")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(draw(args.login, data), encoding="utf-8")
    print(f"grew {args.out}: {sum(d['count'] for d in data['days'])} contributions, {args.out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
