# Roast Command: low-poly beef bottom round roast for the 3D viewer (look "bottom_round" in web/js/looks.js).
# Blender coords: X = length (-X = the thick end), Y = across (-Y = the side with the seam), Z = up (fat cap up).
# Same conventions as build_top_loin.py; see "Bottom round" in ROAST_MODEL.md.
#
# Builds in a temporary scene and writes bottom_round.glb and bottom_round_cross_section.json next to this file.
import bpy, bmesh, json, math, os

OUT = os.path.dirname(os.path.abspath(__file__))
SCENE = "RoastCommand_BottomRound"
LENGTH = 7.5 * 0.0254          # a 3.5 lb roast, about 7.5 x 4.5 x 3.3 in
GIRTH = 14.0 * 0.0254          # around the section at the cut (x = 0)
# The section at the cut, in inches before the girth is made exact: counter-clockwise from the +Y side. A block that is
# wider at the foot, with a flat sloping top. The corners are rounded below.
SECTION = [(2.35, -0.55), (2.05, 0.75), (1.55, 1.42), (-0.75, 1.95), (-1.55, 1.75), (-1.95, 0.55), (-2.45, -0.85),
           (-2.15, -1.55), (1.85, -1.55), (2.35, -1.25)]
M = 20                         # points on the top half of a ring, and on the bottom half (~9 mm edges)
ROWS = 8                       # rows of faces on a cut end
END_R = 0.020                  # rounding of the two cut ends
SLANT = 0.20                   # the cut ends lean: the foot sticks out further than the top
FAT_T = 0.008                  # fat cap at its thickest
FAT_K = range(4, 15)           # ring points under the fat cap: the flat top, and a little over the -Y edge
FAT_INSET = 0.0008             # the cap reaches this far into the meat, so that no gap shows
SEAM_K, SEAM = 17, 0.0035      # the seam between two muscles: ring point and depth


def perimeter(p):
    return sum(math.dist(p[i], p[(i + 1) % len(p)]) for i in range(len(p)))


def resample(curve, n):
    """n + 1 points evenly spaced along an open curve."""
    at = [0.0]
    for a, b in zip(curve, curve[1:]):
        at.append(at[-1] + math.dist(a, b))
    out, j = [], 0
    for i in range(n + 1):
        s = at[-1] * i / n
        while j < len(at) - 2 and at[j + 1] < s:
            j += 1
        f = (s - at[j]) / (at[j + 1] - at[j])
        out.append(tuple(p + f * (q - p) for p, q in zip(curve[j], curve[j + 1])))
    return out


def offset(ring, d):
    """Each ring point moved inward by d[k]."""
    out = []
    for k, p in enumerate(ring):
        a, b = ring[k - 1], ring[(k + 1) % len(ring)]
        n = math.dist(a, b)
        out.append((p[0] - (b[1] - a[1]) / n * d[k], p[1] + (b[0] - a[0]) / n * d[k]))
    return out


def rounded(poly, times=4):
    """Chaikin corner cutting of a closed outline."""
    for _ in range(times):
        poly = [tuple(p + f * (q - p) for p, q in zip(a, b)) for a, b in zip(poly, poly[1:] + poly[:1]) for f in (0.2, 0.8)]
    return poly


DENSE = rounded(SECTION)
I0, I1 = (max(range(len(DENSE)), key=lambda i: side * DENSE[i][0]) for side in (1, -1))     # the widest points, +Y and -Y
DENSE = DENSE[I0:] + DENSE[:I0]
I1 = (I1 - I0) % len(DENSE)
FOOT = min(p[1] for p in DENSE)


def size(x):
    """Width and height at x, as a share of the section at the cut: thick toward -X, a lower wedge toward +X."""
    f = x / (LENGTH / 2)
    return (1 - 0.13 * f * f - 0.02 * f + 0.010 * math.sin(75 * x), 1 - 0.14 * f - 0.17 * f * f + 0.012 * math.sin(60 * x))


def outline(x, cut=0.0):
    """Outer outline (y, z) at x, pulled in by `cut`: counter-clockwise, top from +Y to -Y, then the bottom back."""
    w, h = size(x)
    pts = [(y * w * 0.0254, (FOOT + (z - FOOT) * h) * 0.0254) for y, z in DENSE]
    ring = resample(pts[:I1 + 1], M)[:-1] + resample(pts[I1:] + pts[:1], M)[:-1]
    # soft lumps: a flat side has no edges for the viewer to draw. One wave along x and one around the ring keep the
    # quads flat, so that their diagonals are not drawn.
    lump = [0.0011 * math.sin(85 * x + 0.5) + 0.0011 * math.sin(2.1 * k + 1.0) for k in range(2 * M)]
    lump = [v * (1.0 if k <= M else 0.4) + (SEAM if k == SEAM_K else 0.0) + cut for k, v in enumerate(lump)]
    return offset(ring, lump)


S = GIRTH / perimeter(outline(0.0))                               # exact girth at the cut
ZMID = sum(f(p[1] for p in outline(0.0)) for f in (min, max)) / 2 * S


def outer_ring(x, cut=0.0):
    return [(y * S, z * S - ZMID) for y, z in outline(x, cut)]


def fat_thick(k):
    if k not in FAT_K:
        return 0.0
    f = (k - FAT_K[0]) / (len(FAT_K) - 1)
    return max(0.0020, FAT_T * math.sin(math.pi * f) ** 0.35 * (0.8 + 0.3 * f))


def meat_ring(ring, more=0.0):
    return offset(ring, [fat_thick(k) + more if fat_thick(k) else 0.0 for k in range(len(ring))])


# stations along X: even through the middle with one exactly at 0, then the rounded ends
INNER = LENGTH / 2 - END_R
STATIONS = [(INNER * i / 8, 0.0) for i in range(-8, 9)]
for d in (0.0120, 0.0055, 0.0015, 0.0):                                   # distance from the end face
    c = END_R - math.sqrt(END_R ** 2 - (END_R - d) ** 2)
    STATIONS = [(-LENGTH / 2 + d, c)] + STATIONS + [(LENGTH / 2 - d, c)]
RINGS = [(x, outer_ring(x, c)) for x, c in STATIONS]


def lean(x, y, z):
    """Slant the cut ends; the plane x = 0 stays where it is."""
    return x - SLANT * z * (2 * x / LENGTH) ** 3, y, z


def tube(bm, rings):
    vs = [[bm.verts.new(p) for p in r] for r in rings]
    n = len(vs[0])
    for a, b in zip(vs, vs[1:]):
        for k in range(n):
            bm.faces.new((a[k], a[(k + 1) % n], b[(k + 1) % n], b[k]))
    return vs


def build_meat(bm):
    vs = tube(bm, [[lean(x, *p) for p in meat_ring(r)] for x, r in RINGS])
    for ring, side in ((vs[0], -1), (vs[-1], 1)):                 # the cut ends, as a grid that bulges a little
        rows = ROWS
        cols = [[ring[0]]]
        for k in range(1, M):
            top, bot = ring[k], ring[2 * M - k]
            col = [top]
            for j in range(1, rows):
                f = j / rows
                p = top.co.lerp(bot.co, f)
                e = math.sin(math.pi * f) * math.sin(math.pi * k / M) ** 0.5
                p.x += side * e * (0.0045 + 0.0012 * math.sin(110 * p.y + 160 * p.z))
                col.append(bm.verts.new(p))
            cols.append(col + [bot])
        cols.append([ring[M]])
        for a, b in zip(cols, cols[1:]):
            for j in range(rows):
                if len(a) == 1 or len(b) == 1:
                    tip, col = (a[0], b) if len(a) == 1 else (b[0], a)
                    bm.faces.new((tip, col[j], col[j + 1]))
                else:
                    bm.faces.new((a[j], a[j + 1], b[j + 1], b[j]))


def build_fat(bm):
    rings = []
    for x, r in RINGS:
        under = meat_ring(r, FAT_INSET)
        rings.append([lean(x, *r[k]) for k in FAT_K] + [lean(x, *under[k]) for k in reversed(FAT_K)])
    vs = tube(bm, rings)
    n = len(vs[0])
    for ring in (vs[0], vs[-1]):
        for k in range(len(FAT_K) - 1):
            bm.faces.new((ring[k], ring[k + 1], ring[n - 2 - k], ring[n - 1 - k]))


old = bpy.data.scenes.get(SCENE)
if old:
    for o in list(old.objects):
        bpy.data.objects.remove(o)
    bpy.data.scenes.remove(old)
scn = bpy.data.scenes.new(SCENE)
vl = scn.view_layers[0]
mat = bpy.data.materials.get("BottomRound") or bpy.data.materials.new("BottomRound")
root = bpy.data.objects.new("Roast", None)                        # the viewer looks for these node names
scn.collection.objects.link(root)
REPORT = {}


def add(name, build):
    bm = bmesh.new()
    build(bm)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    if bm.calc_volume(signed=True) < 0:                           # the slanted ends can make Blender pick the inside
        bmesh.ops.reverse_faces(bm, faces=bm.faces)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    REPORT[name] = {"tris": len(bm.faces), "nonmanifold": sum(not e.is_manifold for e in bm.edges),
                    "volume_l": round(bm.calc_volume(signed=True) * 1000, 3)}
    me = bpy.data.meshes.new("BottomRound_" + name)
    bm.to_mesh(me)
    bm.free()
    me.materials.append(mat)
    o = bpy.data.objects.new(name, me)
    o.parent = root
    scn.collection.objects.link(o)
    return o


OBJECTS = [add("Roast_Meat", build_meat), add("Roast_FatCap", build_fat)]
VOLUME = sum(REPORT[o.name]["volume_l"] for o in OBJECTS)
assert all(REPORT[o.name]["nonmanifold"] == 0 for o in OBJECTS)
assert 1.2 < VOLUME < 1.8, f"wrong volume for 3.5 lb: {VOLUME:.2f} L"


# ---------------- section data ----------------
def depth(y, z, poly):
    best = 9.0
    for a, b in zip(poly, poly[1:] + poly[:1]):
        vy, vz = b[0] - a[0], b[1] - a[1]
        t = max(0.0, min(1.0, ((y - a[0]) * vy + (z - a[1]) * vz) / (vy * vy + vz * vz)))
        best = min(best, math.hypot(y - a[0] - t * vy, z - a[1] - t * vz))
    return best


OUTER = outer_ring(0.0)
TIP = max(((y / 1000, z / 1000) for y in range(-15, 1) for z in range(-15, 16)), key=lambda p: depth(*p, OUTER))
DMAX = depth(*TIP, OUTER)
verts = [v.co for o in OBJECTS for v in o.data.vertices]
REPORT["bbox_in"] = [round((max(v[i] for v in verts) - min(v[i] for v in verts)) / 0.0254, 2) for i in range(3)]
REPORT["tip"], REPORT["scale"] = TIP, round(S, 3)
r2 = lambda pts: [[round(a, 5), round(b, 5)] for a, b in pts]
data = {
    "units": "meters",
    "point_format": "[u, v]: u = Blender +Y = three.js -Z; v = Blender +Z = three.js +Y",
    "to_threejs": "(0, v, -u)",
    "reference": {"length_m": LENGTH, "girth_m": round(perimeter(OUTER), 5),
                  "pan_level_v": round(min(v.z for v in verts), 5), "twine_x": []},
    "thermal_center": {"u": round(TIP[0], 5), "v": round(TIP[1], 5), "max_depth_m": round(DMAX, 5)},
    # the probes go in from opposite sides, and both tips are on the cut face. Points are (y, z[, x]) in three.js.
    "view": {"body_length_m": round(-2 * min(v.x for v in verts), 4),
             "probe1_entry": [0.012, 0.100], "probe1_anchor": 1,
             "probe2_tip": [round(TIP[1], 5), round(-TIP[0] - 0.032, 5)],
             "probe2_entry": [0.008, -0.100], "probe2_anchor": 0},
    "polygons": {"outer": r2(OUTER), "meat": r2(meat_ring(OUTER))},
    "notes": "Section at x = 0. 'meat' is the outline under the fat cap, which covers the top.",
}
with open(os.path.join(OUT, "bottom_round_cross_section.json"), "w", newline="\n") as f:
    json.dump(data, f, indent=1)

win = bpy.context.window_manager.windows[0]
prev = win.scene
win.scene = scn
try:
    with bpy.context.temp_override(window=win, scene=scn, view_layer=vl):
        bpy.ops.export_scene.gltf(filepath=os.path.join(OUT, "bottom_round.glb"), export_format="GLB", use_active_scene=True,
                                  export_yup=True, export_apply=True, export_cameras=False, export_lights=False)
finally:
    win.scene = prev
print(json.dumps(REPORT))

for o in list(scn.objects):
    bpy.data.objects.remove(o)
bpy.data.scenes.remove(scn)
for coll in (bpy.data.meshes, bpy.data.materials):
    for d in list(coll):
        if d.users == 0 and d.name.startswith("BottomRound"):
            coll.remove(d)
