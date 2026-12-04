"""
Room kit for the daily 3D autopilot: a photoreal smart-home apartment, different every day.
    python kit_room.py <plan.json> <out_dir> <width> <samples> <first_frame> <last_frame>
    python kit_room.py <plan.json> --check            (camera clearance check; exit 2 if a shot is blocked)
The plan (written by plan3d.py) fixes everything random: room size, mirror, assets, materials, time of day, city,
light colour, beat order and timing, camera variants and the phone UI. Same plan = same film, frame for frame.
Assets are Poly Haven (CC0), downloaded on the runner into $PH_DIR.
"""
import glob, json, math, os, random, sys
import bpy
from mathutils import Vector

PLAN = json.load(open(sys.argv[1])); P = PLAN["room"]
PH = os.environ.get("PH_DIR", "polyhaven"); TEX = os.environ.get("TEX_DIR", os.path.join(os.path.dirname(os.path.abspath(sys.argv[1])), "tex"))
FPS = PLAN.get("fps", 24); BEATS = PLAN["beats"]
END = next((b["t0"] + 0.4 for b in BEATS if b["kind"] == "end"), BEATS[-1]["t1"])  # the end card is 2D: render only until it covers the frame
rnd = random.Random(PLAN["seed"])
MX = -1.0 if P["mirror"] else 1.0           # mirrored layout: every x is flipped

def clamp(x, a=0.0, b=1.0): return max(a, min(b, x))
def prog(t, a, b): return clamp((t - a) / (b - a)) if b > a else float(t >= b)
def smooth(x): x = clamp(x); return x * x * x * (x * (6 * x - 15) + 10)
def ease_out(x): x = clamp(x); return 1 - (1 - x) ** 3
def lerp(a, b, k): return a + (b - a) * k
def X(x): return MX * x
def beat(kind): return next((b for b in BEATS if b["kind"] == kind), None)

# ------------------------------------------------------------------ render setup
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene; C = sc.cycles
sc.render.engine = "CYCLES"; C.device = "CPU"; sc.render.fps = FPS; sc.frame_start = 0; sc.frame_end = int(END * FPS)
sc.render.use_motion_blur = True; sc.render.motion_blur_shutter = 0.5
sc.view_settings.view_transform = "AgX"
try: sc.view_settings.look = "AgX - Medium High Contrast"
except Exception: pass
C.use_denoising = True; C.use_adaptive_sampling = True; C.adaptive_threshold = 0.015
C.max_bounces = 10; C.diffuse_bounces = 5; C.glossy_bounces = 5; C.transmission_bounces = 8; C.transparent_max_bounces = 16
C.sample_clamp_indirect = 6.0; C.blur_glossy = 0.5; C.caustics_reflective = False; C.caustics_refractive = False
try: C.use_light_tree = True
except Exception: pass

# ------------------------------------------------------------------ helpers
def link(o): sc.collection.objects.link(o); return o
def new_mat(name):
    m = bpy.data.materials.new(name); m.use_nodes = True; return m, m.node_tree.nodes, m.node_tree.links, m.node_tree.nodes["Principled BSDF"]
def pbr(name, folder, scale=1.0, tint=None, tint_mix=0.55, rough_mul=1.0):
    m, N, L, p = new_mat(name); tc = N.new("ShaderNodeTexCoord"); mp = N.new("ShaderNodeMapping"); mp.inputs["Scale"].default_value = (scale,) * 3
    L.new(tc.outputs["Object"], mp.inputs["Vector"])
    def tex(kind, color=True):
        f = glob.glob(os.path.join(PH, "models", folder, "textures", f"*_{kind}_*.jpg"))
        if not f: return None
        t = N.new("ShaderNodeTexImage"); t.image = bpy.data.images.load(f[0]); t.projection = "BOX"; t.projection_blend = 0.3
        if not color: t.image.colorspace_settings.name = "Non-Color"
        L.new(mp.outputs["Vector"], t.inputs["Vector"]); return t
    d = tex("diff")
    if d:
        if tint:
            mx = N.new("ShaderNodeMix"); mx.data_type = "RGBA"; mx.inputs[0].default_value = tint_mix
            L.new(d.outputs["Color"], mx.inputs[6]); mx.inputs[7].default_value = (*tint, 1); L.new(mx.outputs[2], p.inputs["Base Color"])
        else: L.new(d.outputs["Color"], p.inputs["Base Color"])
    r = tex("rough", False)
    if r:
        mm = N.new("ShaderNodeMath"); mm.operation = "MULTIPLY"; mm.inputs[1].default_value = rough_mul; L.new(r.outputs["Color"], mm.inputs[0]); L.new(mm.outputs[0], p.inputs["Roughness"])
    n = tex("nor_gl", False)
    if n:
        nm = N.new("ShaderNodeNormalMap"); L.new(n.outputs["Color"], nm.inputs["Color"]); L.new(nm.outputs["Normal"], p.inputs["Normal"])
    return m
def simple(name, color, rough=0.5, metal=0.0, **kw):
    m, N, L, p = new_mat(name); p.inputs["Base Color"].default_value = (*color, 1); p.inputs["Roughness"].default_value = rough; p.inputs["Metallic"].default_value = metal
    for k, v in kw.items(): p.inputs[k.replace("_", " ")].default_value = v
    return m
def emitter(name, color, strength=0.0):
    m, N, L, p = new_mat(name); N.remove(p); e = N.new("ShaderNodeEmission"); e.inputs["Color"].default_value = (*color, 1); e.inputs["Strength"].default_value = strength
    L.new(e.outputs[0], N["Material Output"].inputs["Surface"]); return m, e
def box(name, size, loc, mat, bevel=0.0, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc, rotation=rot); o = bpy.context.object; o.name = name; o.scale = size
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if bevel: md = o.modifiers.new("b", "BEVEL"); md.width = bevel; md.segments = 5; bpy.ops.object.shade_smooth()
    o.data.materials.append(mat); return o
def cyl(name, r, h, loc, mat, rot=(0, 0, 0), verts=64):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=h, location=loc, rotation=rot); o = bpy.context.object; o.name = name
    o.data.materials.append(mat); bpy.ops.object.shade_smooth(); return o
def plane(name, w, h, loc, mat, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_plane_add(size=1, location=loc, rotation=rot); o = bpy.context.object; o.name = name; o.scale = (w, h, 1)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True); o.data.materials.append(mat); return o
def import_model(name, loc, rot_z=0.0, keep=None, fit=None):
    """Import a Poly Haven glTF under one empty, standing on z=loc.z. keep = which variant of a multi-variant file.
    fit = (max_x, max_y, max_z) metres: scale down (never up) to fit a slot."""
    path = os.path.join(PH, "models", name, name + ".gltf")
    if not os.path.exists(path): print("missing asset", name); return None
    before = set(bpy.data.objects); bpy.ops.import_scene.gltf(filepath=path)
    new = [o for o in bpy.data.objects if o not in before]; roots = [o for o in new if o.parent is None]
    if keep is not None and len(roots) > 1:
        roots.sort(key=lambda o: o.matrix_world.translation.x)
        for i, r0 in enumerate(roots):
            if i != keep:
                for o in [r0] + list(r0.children_recursive): bpy.data.objects.remove(o, do_unlink=True)
        roots = [roots[keep]]
    g = link(bpy.data.objects.new(name + "_g", None))
    for r0 in roots:
        if keep is not None: r0.location.x = 0; r0.location.y = 0
        r0.parent = g
    bpy.context.view_layer.update()
    pts = [o.matrix_world @ Vector(c) for o in g.children_recursive if o.type == "MESH" for c in o.bound_box]
    if pts:
        mn = Vector([min(p[i] for p in pts) for i in range(3)]); mx = Vector([max(p[i] for p in pts) for i in range(3)]); size = mx - mn
        s = 1.0
        if fit: s = min([1.0] + [fit[i] / size[i] for i in range(3) if size[i] > 1e-6])
        for r0 in roots: r0.location -= Vector(((mn.x + mx.x) / 2, (mn.y + mx.y) / 2, mn.z))  # centre on the slot, stand on the floor
        g.scale = (s,) * 3
    g.location = loc; g.rotation_euler.z = rot_z
    return g

# ------------------------------------------------------------------ sky and a 3D city far below
TOD = P["time"]  # dusk | blue_hour | night
SKY = {"dusk": [(0.5, (0.17, 0.08, 0.06)), (0.54, (0.09, 0.06, 0.1)), (0.75, (0.012, 0.02, 0.06))],
       "blue_hour": [(0.5, (0.09, 0.05, 0.05)), (0.54, (0.05, 0.04, 0.08)), (0.75, (0.004, 0.008, 0.03))],
       "night": [(0.5, (0.04, 0.025, 0.025)), (0.54, (0.015, 0.012, 0.025)), (0.75, (0.001, 0.002, 0.008))]}[TOD]
world = bpy.data.worlds.new("sky"); sc.world = world; world.use_nodes = True; W = world.node_tree.nodes; WL = world.node_tree.links
wtc = W.new("ShaderNodeTexCoord"); sep = W.new("ShaderNodeSeparateXYZ"); WL.new(wtc.outputs["Generated"], sep.inputs[0])
ramp = W.new("ShaderNodeValToRGB"); el = ramp.color_ramp.elements
el[0].position, el[0].color = SKY[0][0], (*SKY[0][1], 1); el[1].position, el[1].color = SKY[2][0], (*SKY[2][1], 1); m_ = el.new(SKY[1][0]); m_.color = (*SKY[1][1], 1)
WL.new(sep.outputs["Z"], ramp.inputs["Fac"]); WL.new(ramp.outputs["Color"], W["Background"].inputs["Color"]); W["Background"].inputs["Strength"].default_value = 1.5

RX, RY0, RY1, RH = P["w"] / 2, -P["d"] / 2 - 0.3, P["d"] / 2 - 0.3 + 0.6, P["h"]
crnd = random.Random(P["city_seed"]); CITY_Z = -P["floor_height"]
tow_m, N, L, p = new_mat("tower"); p.inputs["Base Color"].default_value = (0.012, 0.014, 0.02, 1); p.inputs["Roughness"].default_value = 0.25; p.inputs["Metallic"].default_value = 0.6
oc = N.new("ShaderNodeTexCoord"); oi = N.new("ShaderNodeObjectInfo"); vmap = N.new("ShaderNodeMapping"); L.new(oc.outputs["Object"], vmap.inputs["Vector"])
sx_ = N.new("ShaderNodeSeparateXYZ"); L.new(vmap.outputs["Vector"], sx_.inputs[0]); ad = N.new("ShaderNodeMath"); ad.operation = "ADD"
L.new(sx_.outputs["X"], ad.inputs[0]); L.new(sx_.outputs["Y"], ad.inputs[1]); cx = N.new("ShaderNodeCombineXYZ"); L.new(ad.outputs[0], cx.inputs["X"]); L.new(sx_.outputs["Z"], cx.inputs["Y"])
br = N.new("ShaderNodeTexBrick"); br.inputs["Scale"].default_value = 1.0; br.inputs["Mortar Size"].default_value = 0.5; br.inputs["Brick Width"].default_value = 1.7; br.inputs["Row Height"].default_value = 3.5
br.offset = 0.0; br.squash = 1.0; br.inputs["Color1"].default_value = (0, 0, 0, 1); br.inputs["Color2"].default_value = (1, 1, 1, 1); br.inputs["Bias"].default_value = 0.0
L.new(cx.outputs[0], br.inputs["Vector"]); bw = N.new("ShaderNodeRGBToBW"); L.new(br.outputs["Color"], bw.inputs[0])
nz = N.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 0.04; L.new(vmap.outputs["Vector"], nz.inputs["Vector"])
nm2 = N.new("ShaderNodeMath"); nm2.operation = "MULTIPLY"; nm2.inputs[1].default_value = 0.25; L.new(nz.outputs["Fac"], nm2.inputs[0])
nmix = N.new("ShaderNodeMath"); nmix.operation = "ADD"; L.new(bw.outputs[0], nmix.inputs[0]); L.new(nm2.outputs[0], nmix.inputs[1])
lit = N.new("ShaderNodeMath"); lit.operation = "GREATER_THAN"; lit.inputs[1].default_value = P["city_lit"]; L.new(nmix.outputs[0], lit.inputs[0])
inv = N.new("ShaderNodeMath"); inv.operation = "SUBTRACT"; inv.inputs[0].default_value = 1.0; L.new(br.outputs["Fac"], inv.inputs[1])
mask = N.new("ShaderNodeMath"); mask.operation = "MULTIPLY"; L.new(inv.outputs[0], mask.inputs[0]); L.new(lit.outputs[0], mask.inputs[1])
hue = N.new("ShaderNodeValToRGB"); he = hue.color_ramp.elements; he[0].color = (1.0, 0.72, 0.42, 1); he[1].color = (0.75, 0.88, 1.0, 1); L.new(oi.outputs["Random"], hue.inputs["Fac"]); L.new(hue.outputs["Color"], p.inputs["Emission Color"])
vary = N.new("ShaderNodeMath"); vary.operation = "MULTIPLY_ADD"; L.new(bw.outputs[0], vary.inputs[0]); vary.inputs[1].default_value = 1.6; vary.inputs[2].default_value = 0.25
es0 = N.new("ShaderNodeMath"); es0.operation = "MULTIPLY"; L.new(mask.outputs[0], es0.inputs[0]); L.new(vary.outputs[0], es0.inputs[1])
es = N.new("ShaderNodeMath"); es.operation = "MULTIPLY"; es.inputs[1].default_value = 1.6; L.new(es0.outputs[0], es.inputs[0]); L.new(es.outputs[0], p.inputs["Emission Strength"])
def add_haze(N, L, p, col, k, gain):
    cdn = N.new("ShaderNodeCameraData"); dv = N.new("ShaderNodeMath"); dv.operation = "DIVIDE"; dv.inputs[1].default_value = -k
    L.new(cdn.outputs["View Distance"], dv.inputs[0]); ex = N.new("ShaderNodeMath"); ex.operation = "EXPONENT"; L.new(dv.outputs[0], ex.inputs[0])
    om = N.new("ShaderNodeMath"); om.operation = "SUBTRACT"; om.inputs[0].default_value = 1.0; L.new(ex.outputs[0], om.inputs[1])
    he = N.new("ShaderNodeEmission"); he.inputs["Color"].default_value = (*col, 1); g = N.new("ShaderNodeMath"); g.operation = "MULTIPLY"; g.inputs[1].default_value = gain
    L.new(om.outputs[0], g.inputs[0]); L.new(g.outputs[0], he.inputs["Strength"])
    fade = N.new("ShaderNodeMixShader"); L.new(om.outputs[0], fade.inputs[0]); L.new(p.outputs[0], fade.inputs[1]); L.new(he.outputs[0], fade.inputs[2]); L.new(fade.outputs[0], N["Material Output"].inputs["Surface"])
HAZE = {"dusk": (0.3, 0.16, 0.12), "blue_hour": (0.16, 0.11, 0.12), "night": (0.08, 0.06, 0.07)}[TOD]
add_haze(N, L, p, HAZE, 1300.0, 0.7)
accent_m, _ = emitter("tower_accent", tuple(P["city_accent"]), 25.0)
for i in range(P["city_towers"]):
    ang = math.radians(crnd.uniform(-78, 78)); r = crnd.uniform(480, 2600)
    if abs(ang) < math.radians(22) and r < 650: r += 500
    x, y = math.sin(ang) * r, RY1 + math.cos(ang) * r
    h = crnd.choice([crnd.uniform(30, 120)] * 6 + [crnd.uniform(120, 260)] * 3 + [crnd.uniform(260, 400)])
    w, d = crnd.uniform(18, 55), crnd.uniform(18, 55)
    box(f"tw{i}", (w, d, h), (x, y, CITY_Z + h / 2), tow_m)
    if crnd.random() < 0.12: box(f"twa{i}", (0.8, 0.8, h * 0.9), (x + w / 2, y - d / 2, CITY_Z + h * 0.45), accent_m)
gnd_m, N, L, p = new_mat("streets"); p.inputs["Base Color"].default_value = (0.01, 0.01, 0.012, 1)
vc = N.new("ShaderNodeTexCoord"); vo = N.new("ShaderNodeTexVoronoi"); vo.inputs["Scale"].default_value = 0.012; vo.feature = "DISTANCE_TO_EDGE"
L.new(vc.outputs["Object"], vo.inputs["Vector"]); st = N.new("ShaderNodeMath"); st.operation = "LESS_THAN"; st.inputs[1].default_value = 0.0018; L.new(vo.outputs["Distance"], st.inputs[0])
p.inputs["Emission Color"].default_value = (1.0, 0.6, 0.3, 1); sm = N.new("ShaderNodeMath"); sm.operation = "MULTIPLY"; sm.inputs[1].default_value = 2.0
L.new(st.outputs[0], sm.inputs[0]); L.new(sm.outputs[0], p.inputs["Emission Strength"]); add_haze(N, L, p, HAZE, 900.0, 0.5)
plane("streets", 4000, 4000, (0, 1500, CITY_Z), gnd_m)

# ------------------------------------------------------------------ the room
A = P["assets"]
floor_m = pbr("floor", A["floor"], scale=P["floor_scale"], rough_mul=0.85)
wall_m = pbr("wall", A["wall"], scale=0.5, tint=tuple(P["wall_tint"]))
ceil_m = simple("ceiling", (0.82, 0.8, 0.77), 0.9)
plane("floor", 2 * RX, RY1 - RY0, (0, (RY0 + RY1) / 2, 0), floor_m)
plane("ceiling", 2 * RX, RY1 - RY0, (0, (RY0 + RY1) / 2, RH), ceil_m, rot=(math.pi, 0, 0))
plane("wall_l", RY1 - RY0, RH, (-RX, (RY0 + RY1) / 2, RH / 2), wall_m, rot=(math.pi / 2, 0, math.pi / 2))
plane("wall_r", RY1 - RY0, RH, (RX, (RY0 + RY1) / 2, RH / 2), wall_m, rot=(math.pi / 2, 0, -math.pi / 2))
plane("wall_back", 2 * RX, RH, (0, RY0, RH / 2), wall_m, rot=(math.pi / 2, 0, 0))
plane("wall_win_top", 2 * RX, 0.28, (0, RY1, RH - 0.14), wall_m, rot=(math.pi / 2, 0, math.pi))
for sx in (-1, 1): plane(f"wall_win_side{sx}", 0.55, RH, (sx * (RX - 0.275), RY1, RH / 2), wall_m, rot=(math.pi / 2, 0, math.pi))
mull_m = simple("mullion", (0.03, 0.03, 0.035), 0.35, 0.8)
GX0, GX1, GZ1 = -(RX - 0.55), RX - 0.55, RH - 0.28
for i in range(5): x = GX0 + i * (GX1 - GX0) / 4; box(f"mull{i}", (0.05, 0.08, GZ1), (x, RY1, GZ1 / 2), mull_m)
box("mull_top", (GX1 - GX0, 0.08, 0.05), (0, RY1, GZ1), mull_m); box("mull_bot", (GX1 - GX0, 0.08, 0.05), (0, RY1, 0.025), mull_m)
gm, N, L, p = new_mat("window_glass"); p.inputs["Roughness"].default_value = 0.0; p.inputs["Transmission Weight"].default_value = 1.0; p.inputs["IOR"].default_value = 1.45
lp = N.new("ShaderNodeLightPath"); trn = N.new("ShaderNodeBsdfTransparent"); mxs = N.new("ShaderNodeMixShader")
L.new(lp.outputs["Is Shadow Ray"], mxs.inputs[0]); L.new(p.outputs[0], mxs.inputs[1]); L.new(trn.outputs[0], mxs.inputs[2]); L.new(mxs.outputs[0], N["Material Output"].inputs["Surface"])
plane("glass", GX1 - GX0, GZ1, (0, RY1 + 0.01, GZ1 / 2), gm, rot=(math.pi / 2, 0, 0))
# bulkhead and hidden LED cove
WARM = tuple(P["light_color"]); bulk_m = simple("bulkhead", (0.84, 0.82, 0.79), 0.85); cove_m, cove_e = emitter("cove_led", WARM)
box("bulk_b", (2 * RX, 0.45, 0.22), (0, RY0 + 0.225, RH - 0.11), bulk_m)
s0 = box("cove_b", (2 * RX - 0.9, 0.02, 0.02), (0, RY0 + 0.47, RH - 0.215), cove_m); s0.visible_camera = False
for sx in (-1, 1):
    box(f"bulk_{sx}", (0.45, RY1 - RY0, 0.22), (sx * (RX - 0.225), (RY0 + RY1) / 2, RH - 0.11), bulk_m)
    s1 = box(f"cove_{sx}", (0.02, RY1 - RY0 - 0.6, 0.02), (sx * (RX - 0.47), (RY0 + RY1) / 2, RH - 0.215), cove_m); s1.visible_camera = False
dl_m, dl_e = emitter("downlight", WARM); downs = []
for y in [RY0 + 0.9 + i * (RY1 - RY0 - 1.6) / 3 for i in range(4)]:
    for sx in (-1, 1):
        cyl(f"dl{sx}{y:.2f}", 0.035, 0.005, (sx * (RX - 0.225), y, RH - 0.222), dl_m)
        l = bpy.data.lights.new("dl", "SPOT"); l.spot_size = math.radians(70); l.spot_blend = 0.6; l.color = WARM; l.shadow_soft_size = 0.03
        o = link(bpy.data.objects.new("dlO", l)); o.location = (sx * (RX - 0.225), y, RH - 0.24); downs.append(l)
cove_fill = bpy.data.lights.new("cove_fill", "AREA"); cove_fill.shape = "RECTANGLE"; cove_fill.size = 2 * RX - 1.2; cove_fill.size_y = RY1 - RY0 - 1.2; cove_fill.color = WARM
cf = link(bpy.data.objects.new("cove_fillO", cove_fill)); cf.location = (0, (RY0 + RY1) / 2, RH - 0.02); cf.visible_camera = False

# ------------------------------------------------------------------ furniture (sofa wall = -x side before mirroring)
SOFA_X = -RX + 0.65; CY = (RY0 + RY1) / 2 + 0.3
rug_m = pbr("rug", A["rug"], scale=1.6, tint=tuple(P["rug_tint"]), tint_mix=0.45)
box("rug", (2.0, 2.8, 0.012), (X(-RX + 2.15), CY, 0.006), rug_m, bevel=0.004)
import_model(A["sofa"], (X(SOFA_X), CY, 0), rot_z=-MX * math.pi / 2, fit=(2.9, 1.1, 1.0))
TABLE = Vector((X(-RX + 2.2), CY, 0))
tbl = import_model(A["coffee_table"], TABLE, fit=(1.25, 0.8, 0.5))
import_model(A["chair"], (X(-RX + 3.6), CY + 1.0, 0), rot_z=MX * math.radians(115), fit=(0.95, 0.95, 1.1))
import_model(A["side_table"], (X(SOFA_X), CY + 1.75, 0), fit=(0.6, 0.6, 0.65))
if A.get("decor"): import_model(A["decor"][0], (X(SOFA_X), CY + 1.75, 0.6), fit=(0.3, 0.3, 0.45))
plants = A["plants"]
import_model(plants[0], (X(-RX + 0.45), RY0 + 1.0, 0), keep=0, fit=(0.9, 0.9, 1.5))
import_model(plants[1 % len(plants)], (X(RX - 0.55), RY1 - 0.65, 0), keep=0, rot_z=0.8, fit=(0.9, 0.9, 1.6))
if len(plants) > 2: import_model(plants[2], (X(RX - 1.7), RY1 - 0.55, 0), keep=0, rot_z=0.3, fit=(0.8, 0.8, 1.3))
bpy.context.view_layer.update()
TABLE_TOP = max([0.38] + [(o.matrix_world @ Vector(c)).z for o in (tbl.children_recursive if tbl else []) if o.type == "MESH" for c in o.bound_box])

# ------------------------------------------------------------------ the home's own lights
brass = simple("brass", (0.72, 0.52, 0.28), 0.3, 1.0); sc_m, sc_e = emitter("sconce_glow", WARM); sconces = []
for y in (CY - 1.3, CY + 1.3):
    cyl(f"sconce{y:.2f}", 0.045, 0.22, (X(-RX + 0.07), y, 1.85), brass)
    cyl(f"st{y:.2f}", 0.04, 0.004, (X(-RX + 0.07), y, 1.962), sc_m); cyl(f"sb{y:.2f}", 0.04, 0.004, (X(-RX + 0.07), y, 1.738), sc_m)
    for d in (1, -1):
        l = bpy.data.lights.new("sc", "SPOT"); l.spot_size = math.radians(55); l.spot_blend = 0.4; l.color = WARM; l.shadow_soft_size = 0.02
        o = link(bpy.data.objects.new("scO", l)); o.location = (X(-RX + 0.07), y, 1.85 + d * 0.13); o.rotation_euler = (0 if d > 0 else math.pi, 0, 0); sconces.append(l)
LAMP = Vector((X(-RX + 4.25), CY + 1.55, 0)); black_metal = simple("black_metal", (0.02, 0.02, 0.02), 0.4, 0.9)
cyl("lamp_base", 0.16, 0.02, (LAMP.x, LAMP.y, 0.01), black_metal); cyl("lamp_pole", 0.012, 1.45, (LAMP.x, LAMP.y, 0.735), black_metal)
shade_m, N, L, p = new_mat("shade"); p.inputs["Base Color"].default_value = (0.92, 0.88, 0.8, 1); p.inputs["Roughness"].default_value = 0.8
tl = N.new("ShaderNodeBsdfTranslucent"); tl.inputs["Color"].default_value = (1.0, 0.82, 0.6, 1); ms = N.new("ShaderNodeMixShader"); ms.inputs[0].default_value = 0.55
L.new(p.outputs[0], ms.inputs[1]); L.new(tl.outputs[0], ms.inputs[2]); L.new(ms.outputs[0], N["Material Output"].inputs["Surface"])
bpy.ops.mesh.primitive_cylinder_add(vertices=96, radius=0.23, depth=0.32, location=(LAMP.x, LAMP.y, 1.5), end_fill_type="NOTHING"); shade = bpy.context.object
shade.data.materials.append(shade_m); md = shade.modifiers.new("s", "SOLIDIFY"); md.thickness = 0.004; bpy.ops.object.shade_smooth()
bulb_m, bulb_e = emitter("bulb", WARM); cyl("bulb", 0.03, 0.06, (LAMP.x, LAMP.y, 1.48), bulb_m)
lampL = bpy.data.lights.new("lampL", "POINT"); lampL.color = WARM; lampL.shadow_soft_size = 0.06; link(bpy.data.objects.new("lampO", lampL)).location = (LAMP.x, LAMP.y, 1.48)

# ------------------------------------------------------------------ AC and wall panel (the wall opposite the sofa)
plastic = simple("ac_plastic", (0.9, 0.9, 0.9), 0.35, Coat_Weight=0.3)
ACP = Vector((X(RX - 0.12), CY - 0.3, RH - 0.62))
box("ac_body", (0.23, 0.98, 0.31), ACP, plastic, bevel=0.03)
flap = box("ac_flap", (0.012, 0.9, 0.075), (0, 0, 0), plastic, bevel=0.004)
flap_piv = link(bpy.data.objects.new("flap_pivot", None)); flap_piv.location = ACP + Vector((-MX * 0.11, 0, -0.13)); flap.parent = flap_piv; flap.location = (0, 0, -0.035)
led_m, led_e = emitter("ac_led", (0.3, 0.85, 1.0)); box("ac_led", (0.002, 0.06, 0.018), ACP + Vector((-MX * 0.117, 0.33, -0.04)), led_m)
grille = simple("ac_grille", (0.55, 0.56, 0.58), 0.5)
for k in range(9): box(f"slat{k}", (0.004, 0.86, 0.004), ACP + Vector((-MX * 0.116, 0, 0.11 - k * 0.012)), grille)
THP = Vector((X(RX - 0.006), RY0 + 1.35, 1.35)); panel_body = simple("panel_body", (0.06, 0.06, 0.065), 0.3, 0.2, Coat_Weight=1.0)
box("thermo_body", (0.012, 0.09, 0.132), THP, panel_body, bevel=0.004)
th_m, N, L, p = new_mat("thermo_screen"); p.inputs["Base Color"].default_value = (0, 0, 0, 1); p.inputs["Roughness"].default_value = 0.05; p.inputs["Coat Weight"].default_value = 1.0
tt = N.new("ShaderNodeTexImage"); tt.image = bpy.data.images.load(os.path.join(TEX, "thermo.png")); L.new(tt.outputs["Color"], p.inputs["Emission Color"]); p.inputs["Emission Strength"].default_value = 0.0
plane("thermo_screen", 0.078, 0.117, THP + Vector((-MX * 0.0065, 0, 0)), th_m, rot=(math.pi / 2, 0, -MX * math.pi / 2))

# ------------------------------------------------------------------ sheer curtains (shape keys: open -> closed)
crepe = pbr("curtain", A["curtain"], scale=3.0, tint=tuple(P["curtain_tint"]), tint_mix=0.92)
cn = crepe.node_tree.nodes; cp = cn["Principled BSDF"]; cp.inputs["Alpha"].default_value = 0.62
ctl = cn.new("ShaderNodeBsdfTranslucent"); ctl.inputs["Color"].default_value = (*P["curtain_tint"], 1); cmx = cn.new("ShaderNodeMixShader"); cmx.inputs[0].default_value = 0.45
crepe.node_tree.links.new(cp.outputs[0], cmx.inputs[1]); crepe.node_tree.links.new(ctl.outputs[0], cmx.inputs[2]); crepe.node_tree.links.new(cmx.outputs[0], cn["Material Output"].inputs["Surface"])
def curtain(name, x_fixed, x_far, start_frac):
    import bmesh
    me = bpy.data.meshes.new(name); bm = bmesh.new(); cols, rows, Hc = 160, 24, GZ1 - 0.02; yb = RY1 - 0.17
    vs = [[bm.verts.new((0, 0, 0)) for _ in range(cols + 1)] for _ in range(rows + 1)]
    for r in range(rows):
        for c in range(cols): bm.faces.new((vs[r][c], vs[r][c + 1], vs[r + 1][c + 1], vs[r + 1][c]))
    bm.to_mesh(me); bm.free(); o = link(bpy.data.objects.new(name, me)); me.materials.append(crepe)
    for f in me.polygons: f.use_smooth = True
    def state(frac):
        span = (x_far - x_fixed) * frac; amp = lerp(0.075, 0.03, frac); out = []
        for r in range(rows + 1):
            z = Hc - Hc * r / rows + 0.01; sway = 0.004 * (r / rows) ** 2
            for c in range(cols + 1):
                u = c / cols; out.append((x_fixed + span * u, yb + amp * math.sin(u * 26 * 2 * math.pi) + sway * math.sin(u * 7), z))
        return out
    o.shape_key_add(name="open"); k1 = o.shape_key_add(name="closed")
    for v, c in zip(o.data.shape_keys.key_blocks["open"].data, state(start_frac)): v.co = c
    for v, c in zip(k1.data, state(1.0)): v.co = c
    for v, c in zip(o.data.vertices, state(start_frac)): v.co = c
    return k1
kl = curtain("curtain_l", GX0 - 0.1, 0.02, 0.17); kr = curtain("curtain_r", GX1 + 0.1, -0.02, 0.17)
box("curtain_track", (GX1 - GX0 + 0.4, 0.04, 0.025), (0, RY1 - 0.17, GZ1 + 0.01), black_metal)

# ------------------------------------------------------------------ the phone on the coffee table
PW, PHh, PD = 0.0745, 0.1605, 0.0082
PHONE = Vector((TABLE.x + MX * 0.12, TABLE.y - 0.25, TABLE_TOP + PD / 2 + 0.001))
phone = link(bpy.data.objects.new("phone", None)); phone.location = PHONE
alu = simple("frame_metal", tuple(P["phone_color"]), 0.22, 1.0); blk = simple("black_glass", (0, 0, 0), 0.02, Coat_Weight=1.0, Coat_Roughness=0.02)
b_ = box("p_body", (PW, PHh, PD), (0, 0, 0), alu, bevel=0.0038); b_.parent = phone
f_ = box("p_front", (PW - 0.0008, PHh - 0.0008, 0.0008), (0, 0, PD / 2 - 0.0002), blk, bevel=0.0036); f_.parent = phone
scr_m, N, L, p = new_mat("p_screen"); p.inputs["Base Color"].default_value = (0, 0, 0, 1); p.inputs["Roughness"].default_value = 0.03; p.inputs["Coat Weight"].default_value = 1.0
a0 = N.new("ShaderNodeTexImage"); a0.image = bpy.data.images.load(os.path.join(TEX, "app0.png")); a1 = N.new("ShaderNodeTexImage"); a1.image = bpy.data.images.load(os.path.join(TEX, "app1.png"))
mxp = N.new("ShaderNodeMix"); mxp.data_type = "RGBA"; mxp.name = "press"; L.new(a0.outputs["Color"], mxp.inputs[6]); L.new(a1.outputs["Color"], mxp.inputs[7]); L.new(mxp.outputs[2], p.inputs["Emission Color"])
mk = N.new("ShaderNodeTexImage"); mk.image = bpy.data.images.load(os.path.join(TEX, "mask.png")); L.new(mk.outputs["Color"], p.inputs["Alpha"]); p.inputs["Emission Strength"].default_value = 0.0
s_ = plane("p_screen", PW - 0.0045, PHh - 0.0045, (0, 0, PD / 2 + 0.00025), scr_m); s_.parent = phone

# ------------------------------------------------------------------ camera: per-beat shot templates (variant picked by the plan)
cam_d = bpy.data.cameras.new("cam"); cam_d.sensor_fit = "VERTICAL"; cam_d.sensor_height = 24; cam_d.dof.use_dof = True; cam_d.dof.aperture_blades = 9
cam = link(bpy.data.objects.new("cam", cam_d)); sc.camera = cam
WIN = Vector((0, RY1, 1.45)); DOOR = Vector((X(RX - 0.75), RY0 + 0.6, 1.62)); ROOM = Vector((X(-RX + 2.0), CY + 0.6, 0.95))
# phone yaw: its top points away from wherever the tap shot looks from
def v3(x, y, z): return Vector((x, y, z))
def shots(kind, var):
    """(start pose, end pose) for a beat. A pose = (position, target, f-stop, lens)."""
    ph = PHONE + Vector((0, 0, 0.005))
    if kind == "hook":
        # every hook looks toward the window: the city is the only light in the room
        HW = v3(X(-RX + 1.8), RY1 - 0.6, 1.15)
        return [((DOOR, HW, 2.8, 30), (DOOR.lerp(HW, 0.22), HW, 2.8, 32)),
                ((v3(X(RX - 1.6), RY0 + 0.9, 1.35), v3(X(0.4), RY1, 1.3), 2.8, 28), (v3(X(RX - 1.9), RY0 + 1.5, 1.3), v3(X(0.2), RY1, 1.25), 2.8, 30)),
                ((v3(X(-RX + 1.0), RY0 + 0.7, 1.1), WIN, 2.8, 28), (v3(X(-RX + 1.4), RY0 + 1.2, 1.15), WIN, 2.8, 30))][var % 3]
    if kind == "tap":
        off = [v3(MX * 0.2, -0.32, 0.36), v3(-MX * 0.22, -0.3, 0.33), v3(0.0, -0.36, 0.3)][var % 3]
        return ((ph + off * 1.15, ph, 2.4, 60), (ph + off * 0.78, ph, 2.2, 68))
    if kind == "lights":
        return [((v3(X(-RX + 3.3), RY0 + 1.3, 1.25), v3(X(-RX + 0.3), CY, 2.3), 4.0, 30), (v3(X(-RX + 3.8), RY0 + 1.6, 1.4), v3(X(-RX + 0.6), CY + 1.0, 1.6), 4.0, 30)),
                ((v3(X(RX - 1.0), CY - 1.6, 1.5), v3(X(-RX), CY + 0.4, 1.9), 4.0, 28), (v3(X(RX - 1.4), CY - 1.0, 1.55), v3(X(-RX), CY + 1.2, 1.5), 4.0, 28))][var % 2]
    if kind == "curtains":
        return [((v3(X(0.6), RY1 - 3.0, 1.42), v3(X(0.1), RY1, 1.45), 4.0, 32), (v3(X(0.75), RY1 - 2.7, 1.55), v3(X(0.25), RY1, 1.62), 4.0, 32)),
                ((v3(X(-1.0), RY1 - 2.4, 1.2), v3(X(0.8), RY1, 1.7), 4.0, 30), (v3(X(-0.8), RY1 - 2.2, 1.3), v3(X(1.0), RY1, 1.6), 4.0, 30))][var % 2]
    if kind == "climate":
        a_from = v3(X(RX - 2.65), ACP.y - 0.85, 1.62)
        return ((a_from, ACP + v3(0, 0, -0.3), 4.0, 30), (v3(X(RX - 1.35), THP.y + 0.55, 1.5), THP, 2.8, 58))
    if kind == "offer":
        return [((v3(X(RX - 1.3), RY0 + 1.4, 1.5), ROOM, 4.0, 30), (DOOR + v3(0, -0.1, 0.1), ROOM + v3(0, 0, -0.1), 4.0, 26)),
                ((v3(X(0.2), CY - 0.6, 1.25), WIN + v3(0, 0, -0.3), 4.0, 30), (v3(X(RX - 0.8), RY0 + 0.8, 1.7), ROOM, 4.0, 26))][var % 2]
    raise KeyError(kind)
KEYS = []
for b in BEATS:
    if b["kind"] == "end": continue
    a, z = shots(b["kind"], b.get("cam", 0)); KEYS.append((b["t0"], a)); KEYS.append((b["t1"] - 0.6 if b["kind"] != "offer" else b["t1"], z))
def cam_pose(t):
    for i in range(len(KEYS) - 1):
        t0, (p0, q0, f0, l0) = KEYS[i]; t1, (p1, q1, f1, l1) = KEYS[i + 1]
        if t <= t1 or i == len(KEYS) - 2:
            k = smooth((t - t0) / (t1 - t0)) if t1 > t0 else 1.0
            return p0.lerp(p1, k), q0.lerp(q1, k), lerp(f0, f1, k), lerp(l0, l1, k)
def handheld(t):
    n = lambda a, b, c: math.sin(t * a + b) * 0.6 + math.sin(t * a * 2.3 + c) * 0.4
    return Vector((0.006 * n(0.9, 0.3, 1.7), 0.005 * n(0.7, 2.1, 0.4), 0.004 * n(1.1, 1.0, 2.6))), (0.0012 * n(0.8, 0.5, 1.3), 0.0016 * n(0.6, 1.9, 0.2))
tap = beat("tap")
look_from = shots("tap", tap.get("cam", 0))[1][0] if tap else PHONE + Vector((0, -0.4, 0.3))
d_ = PHONE - look_from; phone.rotation_euler.z = math.atan2(-d_.x, d_.y)

# ------------------------------------------------------------------ per-frame state
def bt(kind, a=0.0, b=None):
    """Times inside a beat: (t0 + a, t0 + b) or (t0 + a, t1)."""
    x = beat(kind)
    if not x: return (1e9, 1e9 + 1)
    return (x["t0"] + a, x["t0"] + b if b is not None else x["t1"])
def key(o, path, fr): o.keyframe_insert(path, frame=fr)
def kv(sock, v, fr): sock.default_value = v; sock.keyframe_insert("default_value", frame=fr)
def apply(t):
    fr = t * FPS
    off = beat("offer"); dim = 1 - smooth(prog(t, off["t1"] - 0.6, off["t1"])) * 0.85
    pp = scr_m.node_tree.nodes["Principled BSDF"]; tb = beat("tap")
    kv(pp.inputs["Emission Strength"], 1.6 * smooth(prog(t, tb["t0"] - 0.9, tb["t0"] - 0.4)) * (1 - 0.6 * smooth(prog(t, tb["t1"] + 2.0, tb["t1"] + 3.5))), fr)
    kv(scr_m.node_tree.nodes["press"].inputs[0], smooth(prog(t, tb["t0"] + tb["press"], tb["t0"] + tb["press"] + 0.25)), fr)
    lb = beat("lights"); lt = (lb["t0"] + 0.2, lb["t0"] + 1.9)
    c = smooth(prog(t, *lt)) ** 1.6 * dim; kv(cove_e.inputs["Strength"], 60 * c, fr); cove_fill.energy = 220 * c; key(cove_fill, "energy", fr)
    d = smooth(prog(t, lt[0] + 0.6, lt[1] + 0.6)) ** 1.6 * dim; kv(dl_e.inputs["Strength"], 25 * d, fr)
    for l in downs: l.energy = 32 * d; key(l, "energy", fr)
    s = smooth(prog(t, lt[0] + 1.2, lt[1] + 1.2)) ** 1.6 * dim; kv(sc_e.inputs["Strength"], 30 * s, fr)
    for l in sconces: l.energy = 28 * s; key(l, "energy", fr)
    q = smooth(prog(t, lt[0] + 2.1, lt[1] + 2.1)) ** 1.6 * dim; kv(bulb_e.inputs["Strength"], 40 * q, fr); lampL.energy = 45 * q; key(lampL, "energy", fr)
    k = smooth(prog(t, *bt("curtains", 0.2, 3.3)))
    for kb in (kl, kr): kb.value = k; key(kb, "value", fr)
    ca, cb = bt("climate", 0.0, 0.5); tn = th_m.node_tree.nodes["Principled BSDF"]; kv(tn.inputs["Emission Strength"], 1.2 * smooth(prog(t, ca - 0.3, ca + 0.2)) * dim, fr)
    flap_piv.rotation_euler = (0, MX * -math.radians(55) * ease_out(prog(t, ca + 0.2, ca + 1.1)), 0); key(flap_piv, "rotation_euler", fr)
    kv(led_e.inputs["Strength"], 6 * smooth(prog(t, ca + 0.1, ca + 0.3)), fr)
    pos, tgt, fs, lens = cam_pose(t); dp, dr = handheld(t)
    cam.location = pos + dp; e = (tgt - pos).to_track_quat("-Z", "Y").to_euler(); e.x += dr[0]; e.z += dr[1]; cam.rotation_euler = e
    key(cam, "location", fr); key(cam, "rotation_euler", fr)
    cam_d.lens = lens; cam_d.dof.focus_distance = (tgt - pos).length; cam_d.dof.aperture_fstop = fs
    cam_d.keyframe_insert("lens", frame=fr); cam_d.dof.keyframe_insert("focus_distance", frame=fr); cam_d.dof.keyframe_insert("aperture_fstop", frame=fr)

def check():
    """Every 0.25 s: the camera must be inside the room, and nothing may sit within 0.35 m in front of the lens."""
    dg = bpy.context.evaluated_depsgraph_get(); bad = []
    t = 0.0
    while t < END - 0.05:
        pos, tgt, fs, lens = cam_pose(t)
        inside = -RX + 0.1 < pos.x < RX - 0.1 and RY0 + 0.1 < pos.y < RY1 - 0.25 and 0.15 < pos.z < RH - 0.25
        d = (tgt - pos).normalized(); hit, loc, *_ = sc.ray_cast(dg, pos, d, distance=0.35)
        near = (tgt - pos).length > 0.45 and hit
        if not inside or near: bad.append(round(t, 2))
        t += 0.25
    return bad

def setup(width, samples, f0, f1):
    for f in range(max(0, f0 - 2), min(sc.frame_end, f1 + 2) + 1): apply(f / FPS)
    sc.render.resolution_x = width; sc.render.resolution_y = int(round(width * 16 / 9 / 2) * 2); C.samples = samples
    sc.render.image_settings.file_format = "PNG"; sc.render.image_settings.color_depth = "16"

if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[2] == "--check":
        bad = check(); print(json.dumps({"blocked": bad})); sys.exit(2 if bad else 0)
    if len(sys.argv) > 2 and sys.argv[2] == "--stills":
        out = sys.argv[3]; os.makedirs(out, exist_ok=True); setup(int(os.environ.get("W", "360")), int(os.environ.get("S", "20")), 0, sc.frame_end)
        for b in BEATS:
            if b["kind"] == "end": continue
            for frac in (0.3, 0.85):
                t = b["t0"] + (b["t1"] - b["t0"]) * frac; sc.frame_set(int(t * FPS)); sc.render.filepath = os.path.join(out, f"{t:05.2f}_{b['kind']}.png"); bpy.ops.render.render(write_still=True)
        sys.exit(0)
    out, width, samples, f0, f1 = sys.argv[2], int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5]), int(sys.argv[6])
    setup(width, samples, f0, f1); os.makedirs(out, exist_ok=True)
    for f in range(f0, f1 + 1):
        path = os.path.join(out, f"{f:05d}.png")
        if os.path.exists(path): continue
        sc.frame_set(f); sc.render.filepath = path; bpy.ops.render.render(write_still=True); print(f"frame {f}", flush=True)
