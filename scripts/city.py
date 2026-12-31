#!/usr/bin/env python3
"""Builds a small model city out of a year of public GitHub activity.

Every day is a plot of land, seven to a week. A day with contributions gets a
tower, and the more contributions, the taller the tower. The towers rise in the
order the days happened. Runs daily in .github/workflows/city.yml, which
publishes the pictures on the "city" branch.

    pip install bpy pillow numpy
    GITHUB_TOKEN=... python scripts/city.py <login> --out city
    python scripts/city.py <login> --out city --data activity.json   # offline
"""
import argparse
import datetime as dt
import json
import math
import os
import pathlib
import tempfile
import urllib.request

import bpy
import numpy as np
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector
from PIL import Image, ImageDraw, ImageFilter

FONTS = pathlib.Path(__file__).resolve().parent / "fonts"
SIZES = {"wide": (1160, 430), "phone": (640, 560)}
LOOK = {
    "day": dict(ground="#E9E4DB", plot="#F8F5EF", ink="#17171B", soft="#6D6961", towers=["#C3CBFB", "#8E9CF7", "#5469F4", "#2C46F2"]),
    "night": dict(ground="#12131B", plot="#4A4F6B", ink="#EFEBE3", soft="#9A9DB4", towers=["#7487FF", "#667BFF", "#5A70FF", "#4C64FF"]),
}
QUERY = """query($login:String!){user(login:$login){contributionsCollection{contributionCalendar{
  weeks{contributionDays{date contributionCount}}}}}}"""


# ---------- the data ----------
def fetch(login):
    body = json.dumps({"query": QUERY, "variables": {"login": login}}).encode()
    req = urllib.request.Request("https://api.github.com/graphql", body, {
        "Authorization": "bearer " + os.environ["GITHUB_TOKEN"], "User-Agent": login})
    with urllib.request.urlopen(req, timeout=30) as res:
        data = json.load(res)
    if data.get("errors"):
        raise SystemExit(data["errors"])
    weeks = data["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
    return [{"date": d["date"], "count": d["contributionCount"]} for w in weeks for d in w["contributionDays"]]


def height(count):
    return 0.55 + 0.68 * math.sqrt(count)


# ---------- small helpers ----------
def lin(h):
    c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return tuple(x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in c) + (1,)


def material(name, color, rough=.6, coat=0.0, spec=.4, glow=0.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = lin(color)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Coat Weight"].default_value = coat
    b.inputs["Specular IOR Level"].default_value = spec
    if glow:
        b.inputs["Emission Color"].default_value = lin(color)
        b.inputs["Emission Strength"].default_value = glow
    return m


def windows(name, color, lit):
    """A tower at night: dark glass, with rows of windows of which some are lit."""
    m = material(name, "#141A3F", .25, .4, .5)
    nt, b = m.node_tree, m.node_tree.nodes["Principled BSDF"]
    link = nt.links.new

    def math_(op, a, c=None):
        q = nt.nodes.new("ShaderNodeMath")
        q.operation = op
        for i, val in enumerate((a, c)):
            if val is not None:
                link(val, q.inputs[i]) if hasattr(val, "links") else setattr(q.inputs[i], "default_value", val)
        return q.outputs[0]

    def split(vec):
        q = nt.nodes.new("ShaderNodeSeparateXYZ")
        link(vec, q.inputs[0])
        return q.outputs

    tc = nt.nodes.new("ShaderNodeTexCoord")
    (x, y, z), (nx, ny, nz) = split(tc.outputs["Object"]), split(tc.outputs["Normal"])
    nx, ny, side = math_("ABSOLUTE", nx), math_("ABSOLUTE", ny), math_("LESS_THAN", math_("ABSOLUTE", nz), .5)
    across = math_("ADD", math_("MULTIPLY", x, ny), math_("MULTIPLY", y, nx))
    u, v = math_("ADD", math_("DIVIDE", across, .27), 10.5), math_("DIVIDE", z, .29)
    fu, fv = math_("FRACT", u), math_("FRACT", v)
    pane = side
    for test in (math_("GREATER_THAN", fu, .16), math_("LESS_THAN", fu, .84), math_("GREATER_THAN", fv, .26), math_("LESS_THAN", fv, .80)):
        pane = math_("MULTIPLY", pane, test)
    who = nt.nodes.new("ShaderNodeObjectInfo").outputs["Random"]
    key = nt.nodes.new("ShaderNodeCombineXYZ")
    link(math_("ADD", math_("FLOOR", u), math_("MULTIPLY", math_("ROUND", nx), 31)), key.inputs[0])
    link(math_("FLOOR", v), key.inputs[1])
    link(math_("MULTIPLY", who, 97), key.inputs[2])
    rnd = nt.nodes.new("ShaderNodeTexWhiteNoise")
    link(key.outputs[0], rnd.inputs[0])
    on = math_("MULTIPLY", pane, math_("LESS_THAN", rnd.outputs["Value"], lit))
    warm = nt.nodes.new("ShaderNodeMix")
    warm.data_type = "RGBA"
    link(math_("MULTIPLY", side, math_("LESS_THAN", split(rnd.outputs["Color"])[1], .34)), warm.inputs["Factor"])
    warm.inputs[6].default_value, warm.inputs[7].default_value = lin(color), lin("#FFD59A")
    link(warm.outputs[2], b.inputs["Emission Color"])
    roof = math_("MULTIPLY", math_("SUBTRACT", 1, side), .42)
    link(math_("ADD", math_("ADD", math_("MULTIPLY", on, 3.2), roof), .07), b.inputs["Emission Strength"])
    return m


def add(data, mat=None):
    o = bpy.data.objects.new("o", data)
    bpy.context.scene.collection.objects.link(o)
    if mat:
        o.data.materials.append(mat)
    return o


def box(w, h, bevel=.05):
    """A block standing on z = 0, with softened edges on top and down the sides."""
    a, b = w / 2, w / 2 - bevel
    ring = lambda s, z: [(-s, -s, z), (s, -s, z), (s, s, z), (-s, s, z)]
    v = ring(a, 0) + ring(a, h - bevel) + ring(b, h)
    f = [(i + k, (i + 1) % 4 + k, (i + 1) % 4 + k + 4, i + k + 4) for k in (0, 4) for i in range(4)] + [(8, 9, 10, 11)]
    return v, f


def words(s, x, y, size, mat, font="GeistMono-500.ttf", anchor="LEFT", thick=.004, z=.004):
    c = bpy.data.curves.new("t", "FONT")
    c.body, c.size, c.align_x, c.align_y, c.extrude = s, size, anchor, "BOTTOM_BASELINE", thick
    c.font = bpy.data.fonts.load(str(FONTS / font), check_existing=True)
    o = add(c, mat)
    o.location = (x, y, z + thick)
    bpy.context.view_layer.update()
    return o


# ---------- the scene ----------
def build(days, mode, layout, samples):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    look, night, phone = LOOK[mode], mode == "night", layout == "phone"
    sc, cy = bpy.context.scene, bpy.context.scene.cycles
    sc.render.engine = "CYCLES"
    sc.render.resolution_x, sc.render.resolution_y = SIZES[layout]
    sc.render.resolution_percentage = 100
    sc.render.use_persistent_data = True
    sc.view_settings.view_transform = "Raw"
    sc.render.image_settings.file_format = "OPEN_EXR"
    sc.render.image_settings.color_mode = "RGB"
    cy.samples, cy.use_adaptive_sampling, cy.use_denoising, cy.denoiser = samples, False, True, "OPENIMAGEDENOISE"
    cy.max_bounces, cy.diffuse_bounces, cy.glossy_bounces, cy.sample_clamp_indirect, cy.filter_width = 4, 3, 2, 4, 1.3
    cy.caustics_reflective = False

    # where each day stands: one long strip, or the year folded in two for phones
    first = dt.date.fromisoformat(days[0]["date"])
    first -= dt.timedelta(days=(first.weekday() + 1) % 7)
    plots = []
    for d in days:
        n = (dt.date.fromisoformat(d["date"]) - first).days
        plots.append([n // 7, n % 7, d["count"], d["date"]])
    weeks = plots[-1][0] + 1
    half = math.ceil(weeks / 2) if phone else weeks
    gap = 13.6
    spot = lambda w, k: ((w % half) - (half - 1) / 2, -(w // half) * gap - k)

    ground = bpy.data.meshes.new("g")
    ground.from_pydata([(-200, -200, 0), (200, -200, 0), (200, 200, 0), (-200, 200, 0)], [], [(0, 1, 2, 3)])
    add(ground, material("ground", look["ground"], .38 if night else .85, spec=.45 if night else .2))
    v, f = [], []
    bv, bf = box(.86, .10, .03)
    for w, k, c, _ in plots:
        x, y = spot(w, k)
        f += [tuple(i + len(v) for i in q) for q in bf]
        v += [(p[0] + x, p[1] + y, p[2]) for p in bv]
    me = bpy.data.meshes.new("plots")
    me.from_pydata(v, [], f)
    add(me, material("plot", look["plot"], .6, spec=.3))

    tones = [windows(f"tower{i}", c, .62 + .08 * i) if night else material(f"tower{i}", c, .30, .5, .5) for i, c in enumerate(look["towers"])]
    towers = []
    for w, k, c, _ in plots:
        if c:
            h = height(c)
            tv, tf = box(.84, h)
            me = bpy.data.meshes.new("tower")
            me.from_pydata(tv, [], tf)
            o = add(me, tones[0 if c < 3 else 1 if c < 8 else 2 if c < 18 else 3])
            x, y = spot(w, k)
            o.location = (x, y, 0)
            towers.append((o, x, y, h, w + k / 7))

    # the months along the front edge, and the year in numbers
    ink, soft = material("ink", look["ink"], .6, glow=.55 if night else 0), material("soft", look["soft"], .6, glow=.45 if night else 0)
    blue = material("blue", "#93A1FF" if night else "#2C46F2", .5, glow=.8 if night else 0)
    seen = set()
    for w, k, _, date in plots:
        if date[5:7] not in seen and k == 0 and int(date[8:]) <= 7 and w % half < half - 1:
            seen.add(date[5:7])
            x, y = spot(w, 6)
            words(dt.date.fromisoformat(date).strftime("%b"), x - .43, y - 1.85, 1.12 if phone else 1.08, soft)
    total, active, best = sum(d["count"] for d in days), sum(1 for d in days if d["count"]), max(d["count"] for d in days)
    y0 = spot(weeks - 1, 6)[1] - (5.1 if phone else 4.9)
    x0, x1 = -(half - 1) / 2 - .43, (half - 1) / 2 + .43
    size = 2.15 if phone else 2.35
    a = words(f"{total:,}", x0, y0, size, blue, "Bricolage-700.ttf", thick=.05)
    words("contributions" if phone else "contributions in a year", x0 + a.dimensions.x + size * .24, y0, size, ink, "Bricolage-700.ttf", thick=.05)
    if phone:
        words(f"{active} active days", x1, y0 + 1.25, 1.05, soft, anchor="RIGHT")
        words(f"best day {best}", x1, y0 - .1, 1.05, soft, anchor="RIGHT")
    else:
        words(f"{active} active days, best day {best}", x1, y0 + .1, 1.08, soft, anchor="RIGHT")

    # light: low sun by day, glowing towers and a cool moon by night
    world = bpy.data.worlds.new("w")
    sc.world = world
    world.use_nodes = True
    sky = world.node_tree.nodes["Background"]
    sky.inputs[0].default_value = lin("#8D9BFF" if night else "#DCE5F5")
    sky.inputs[1].default_value = .30 if night else .62
    sun = bpy.data.lights.new("sun", "SUN")
    sun.energy, sun.angle, sun.color = (1.25, .10, lin("#C9D2FF")[:3]) if night else (2.9, math.radians(1.4), lin("#FFEBCF")[:3])
    add(sun).rotation_euler = Vector((-.95, .60, .82)).normalized().to_track_quat("Z", "Y").to_euler()

    cam = bpy.data.cameras.new("c")
    co = add(cam)
    sc.camera = co
    cam.sensor_fit, cam.clip_end = "HORIZONTAL", 1000
    turn, tilt = (math.radians(-13), math.radians(47)) if phone else (math.radians(-10), math.radians(35))
    aim, away, cam.angle = Vector((0, -5, 0)), 120, math.radians(26)
    co.location = aim + Vector((math.sin(turn) * math.cos(tilt), -math.cos(turn) * math.cos(tilt), math.sin(tilt))) * away
    co.rotation_euler = (aim - co.location).to_track_quat("-Z", "Y").to_euler()
    # frame the finished city, whatever this year's numbers are
    keep = [Vector((x, y, z)) for _, x, y, h, _ in towers for z in (0, h)]
    keep += [Vector((x, y, 0)) for x in (x0, x1) for y in (.5, y0 - .5)]
    shape = sc.render.resolution_y / sc.render.resolution_x
    for _ in range(8):
        bpy.context.view_layer.update()
        seen = [world_to_camera_view(sc, co, p) for p in keep]
        (l, r), (d, t) = ((min(v), max(v)) for v in ([p.x for p in seen], [p.y for p in seen]))
        zoom = max((r - l) / (.915 if phone else .935), (t - d) / (.86 if phone else .84))
        cam.shift_x = (cam.shift_x + (l + r) / 2 - .5) / zoom
        cam.shift_y = (cam.shift_y + ((d + t) / 2 - .5) * shape) / zoom
        cam.angle = 2 * math.atan(math.tan(cam.angle / 2) * zoom)
    return towers, weeks


# ---------- light into pictures ----------
def picture(exr, mode):
    im = bpy.data.images.load(exr)
    w, h = im.size
    a = np.empty(w * h * 4, np.float32)
    im.pixels.foreach_get(a)
    bpy.data.images.remove(im)
    a = a.reshape(h, w, 4)[::-1, :, :3]
    if mode == "night":  # a soft bloom around the lit towers
        glow = Image.fromarray((np.clip(a - .55, 0, 1) * 255).astype(np.uint8))
        for r, k in ((4, .30), (14, .30), (40, .28)):
            a = a + np.asarray(glow.filter(ImageFilter.GaussianBlur(r)), np.float32) / 255 * k
    k = .80
    a = np.where(a > k, k + (1 - k) * (1 - np.exp(-(a - k) / (1 - k))), a)
    a = np.where(a <= .0031308, a * 12.92, 1.055 * np.power(np.clip(a, 1e-6, None), 1 / 2.4) - .055)
    return Image.fromarray((a * 255 + .5).clip(0, 255).astype(np.uint8))


def rounded(im, r=26, k=4):
    m = Image.new("L", (im.width * k, im.height * k), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, m.width - 1, m.height - 1), r * k, fill=255)
    im = im.convert("RGBA")
    im.putalpha(m.resize(im.size, Image.LANCZOS))
    return im


def film(days, mode, layout, out, samples, frames, only=None):
    towers, weeks = build(days, mode, layout, samples)
    tmp, shots = tempfile.mkdtemp(), []
    for i in only or range(frames):
        now = weeks * 1.12 * i / (frames - 1)  # which week it is in this frame
        for o, x, y, h, w in towers:
            u = min(1, max(0, (now - w) / (weeks * .10)))
            o.location = (x, y, -(h + .05) * (1 - u) ** 3)
        bpy.context.scene.render.filepath = f"{tmp}/{i:03d}.exr"
        bpy.ops.render.render(write_still=True)
        shots.append(rounded(picture(f"{tmp}/{i:03d}.exr", mode)))
    name = f"{mode}-{layout}"
    shots[-1].save(out / f"{name}-still.webp", quality=88, method=6)
    if not only:
        back = shots[-2:0:-3]  # and quickly back down, so the loop has no jump
        shots[0].save(out / f"{name}.webp", save_all=True, append_images=shots[1:] + back, loop=0, quality=80, method=4,
                      duration=[500] + [90] * (len(shots) - 2) + [5200] + [60] * len(back), kmin=0, kmax=1)
    for p in sorted(out.glob(f"{name}*.webp")):
        print(p.name, p.stat().st_size // 1024, "KB", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("login")
    ap.add_argument("--out", type=pathlib.Path, default=pathlib.Path("city"))
    ap.add_argument("--data", type=pathlib.Path, help="saved activity, instead of asking GitHub")
    ap.add_argument("--samples", type=int, default=22)
    ap.add_argument("--frames", type=int, default=24)
    ap.add_argument("--still", action="store_true", help="only the finished city")
    ap.add_argument("--only", help="one version, such as night-wide")
    o = ap.parse_args()
    data = json.loads(o.data.read_text())["days"] if o.data else fetch(o.login)
    o.out.mkdir(parents=True, exist_ok=True)
    for mode in LOOK:
        for layout in SIZES:
            if o.only in (None, f"{mode}-{layout}"):
                film(data, mode, layout, o.out, o.samples, o.frames, [o.frames - 1] if o.still else None)
