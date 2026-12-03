"""
ZenStax smart home, photoreal Reel (storyboard "smart home v1", 2026-12-03). Built from scratch; headless Blender 5.x:
    python smart_home.py <out_dir> <width> <samples> <first_frame> <last_frame>
A Dubai apartment at night with photo-scanned Poly Haven (CC0) furniture, plants, floor, walls, fabric and a real
night-city HDRI. 24 fps (film cadence). Shots 1-6 run 0-25.5 s; text, end card, grain and bloom are added in post.
Every beat lives in B and every camera pose in POSES, so retiming is one line.
"""
import math, os, sys, glob
import bpy
from mathutils import Vector, Euler

HERE = os.path.dirname(os.path.abspath(__file__))
PH = os.environ.get("PH_DIR", os.path.join(HERE, "polyhaven")); TEX = os.path.join(HERE, "tex")
FPS, END = 24, 25.5
B = dict(wake=(2.5, 3.0), press=5.7, cove=(7.7, 9.5), sconce=(8.9, 10.3), lamp=(9.9, 11.3), curtain=(13.3, 16.7),
         thermo=(17.0, 17.5), ac=(17.3, 18.2), dim=(24.9, 25.5))

def clamp(x, a=0.0, b=1.0): return max(a, min(b, x))
def prog(t, ab): return clamp((t - ab[0]) / (ab[1] - ab[0]))
def smooth(x): x = clamp(x); return x * x * x * (x * (6 * x - 15) + 10)
def ease_out(x): x = clamp(x); return 1 - (1 - x) ** 3
def lerp(a, b, k): return a + (b - a) * k

# ------------------------------------------------------------------ render setup
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene; C = sc.cycles
sc.render.engine = "CYCLES"; C.device = "CPU"
sc.render.fps = FPS; sc.frame_start = 0; sc.frame_end = int(END * FPS)
sc.render.use_motion_blur = True; sc.render.motion_blur_shutter = 0.5
sc.view_settings.view_transform = "AgX"
try: sc.view_settings.look = "AgX - Medium High Contrast"
except Exception: pass
C.use_denoising = True; C.use_adaptive_sampling = True; C.adaptive_threshold = 0.015
C.max_bounces = 10; C.diffuse_bounces = 5; C.glossy_bounces = 5; C.transmission_bounces = 8; C.transparent_max_bounces = 16
C.sample_clamp_indirect = 6.0; C.blur_glossy = 0.5; C.caustics_reflective = False; C.caustics_refractive = False
try: C.use_light_tree = True
except Exception: pass
sc.render.film_transparent = False

# ------------------------------------------------------------------ helpers
def link(o): sc.collection.objects.link(o); return o
def new_mat(name):
    m = bpy.data.materials.new(name); m.use_nodes = True; return m, m.node_tree.nodes, m.node_tree.links, m.node_tree.nodes["Principled BSDF"]
def pbr(name, folder, scale=1.0, tint=None, rough_mul=1.0):
    """A Poly Haven texture set as a real-world-scaled material (diff, nor_gl, rough)."""
    m, N, L, p = new_mat(name); tc = N.new("ShaderNodeTexCoord"); mp = N.new("ShaderNodeMapping"); mp.inputs["Scale"].default_value = (scale, scale, scale)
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
            mx = N.new("ShaderNodeMix"); mx.data_type = "RGBA"; mx.blend_type = "MIX"; mx.inputs[0].default_value = 0.55
            L.new(d.outputs["Color"], mx.inputs[6]); mx.inputs[7].default_value = tint; L.new(mx.outputs[2], p.inputs["Base Color"])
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
    m, N, L, p = new_mat(name); N.remove(p); e = N.new("ShaderNodeEmission"); e.name = "E"; e.inputs["Color"].default_value = (*color, 1); e.inputs["Strength"].default_value = strength
    L.new(e.outputs[0], N["Material Output"].inputs["Surface"]); return m, e
def box(name, size, loc, mat, bevel=0.0, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1, location=loc, rotation=rot); o = bpy.context.object; o.name = name; o.scale = size
    bpy.ops.object.transform_apply(scale=True)
    if bevel: md = o.modifiers.new("b", "BEVEL"); md.width = bevel; md.segments = 5; bpy.ops.object.shade_smooth()
    o.data.materials.append(mat); return o
def cyl(name, r, h, loc, mat, rot=(0, 0, 0), verts=64):
    bpy.ops.mesh.primitive_cylinder_add(vertices=verts, radius=r, depth=h, location=loc, rotation=rot); o = bpy.context.object; o.name = name
    o.data.materials.append(mat); bpy.ops.object.shade_smooth(); return o
def plane(name, w, h, loc, mat, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_plane_add(size=1, location=loc, rotation=rot); o = bpy.context.object; o.name = name; o.scale = (w, h, 1)
    bpy.ops.object.transform_apply(scale=True); o.data.materials.append(mat); return o
def import_model(name, loc, rot_z=0.0, keep=None, scale=1.0):
    """Import a Poly Haven glTF under one empty. keep = index of the variant to keep when a file holds several."""
    before = set(bpy.data.objects); bpy.ops.import_scene.gltf(filepath=os.path.join(PH, "models", name, name + ".gltf"))
    new = [o for o in bpy.data.objects if o not in before]
    roots = [o for o in new if o.parent is None]
    if keep is not None and len(roots) > 1:
        roots.sort(key=lambda o: o.matrix_world.translation.x)
        for i, r0 in enumerate(roots):
            if i != keep:
                for o in [r0] + list(r0.children_recursive): bpy.data.objects.remove(o, do_unlink=True)
        roots = [roots[keep]]
    g = bpy.data.objects.new(name + "_g", None); link(g)
    for r0 in roots:
        if keep is not None: r0.location.x = 0; r0.location.y = 0
        r0.parent = g
    g.location = loc; g.rotation_euler.z = rot_z; g.scale = (scale,) * 3
    return g

# ------------------------------------------------------------------ world: blue-hour sky and a 3D city 130 m below
world = bpy.data.worlds.new("night"); sc.world = world; world.use_nodes = True; W = world.node_tree.nodes; WL = world.node_tree.links
wtc = W.new("ShaderNodeTexCoord"); sep = W.new("ShaderNodeSeparateXYZ"); WL.new(wtc.outputs["Generated"], sep.inputs[0])
ramp = W.new("ShaderNodeValToRGB"); el = ramp.color_ramp.elements
el[0].position = 0.5; el[0].color = (0.09, 0.05, 0.05, 1); el[1].position = 0.75; el[1].color = (0.004, 0.008, 0.03, 1)
mid = el.new(0.54); mid.color = (0.05, 0.04, 0.08, 1)
WL.new(sep.outputs["Z"], ramp.inputs["Fac"]); WL.new(ramp.outputs["Color"], W["Background"].inputs["Color"])
W["Background"].inputs["Strength"].default_value = 1.0
import random
rnd = random.Random(11)
CITY_Z = -130.0
tow_m, N, L, p = new_mat("tower"); p.inputs["Base Color"].default_value = (0.012, 0.014, 0.02, 1); p.inputs["Roughness"].default_value = 0.25; p.inputs["Metallic"].default_value = 0.6
oc = N.new("ShaderNodeTexCoord"); oi = N.new("ShaderNodeObjectInfo")
br = N.new("ShaderNodeTexBrick"); br.inputs["Scale"].default_value = 1.0; br.inputs["Mortar Size"].default_value = 0.5; br.inputs["Brick Width"].default_value = 1.7; br.inputs["Row Height"].default_value = 3.5
br.offset = 0.0; br.squash = 1.0
N_ = N.new("ShaderNodeTexNoise"); N_.inputs["Scale"].default_value = 0.04
vmap = N.new("ShaderNodeMapping"); L.new(oc.outputs["Object"], vmap.inputs["Vector"])
sx_ = N.new("ShaderNodeSeparateXYZ"); L.new(vmap.outputs["Vector"], sx_.inputs[0]); ad = N.new("ShaderNodeMath"); ad.operation = "ADD"
L.new(sx_.outputs["X"], ad.inputs[0]); L.new(sx_.outputs["Y"], ad.inputs[1]); cx = N.new("ShaderNodeCombineXYZ")
L.new(ad.outputs[0], cx.inputs["X"]); L.new(sx_.outputs["Z"], cx.inputs["Y"]); L.new(cx.outputs[0], br.inputs["Vector"])  # across the facade, up the floors
L.new(vmap.outputs["Vector"], N_.inputs["Vector"])
br.inputs["Color1"].default_value = (0, 0, 0, 1); br.inputs["Color2"].default_value = (1, 1, 1, 1); br.inputs["Bias"].default_value = 0.0
bw = N.new("ShaderNodeRGBToBW"); L.new(br.outputs["Color"], bw.inputs[0])
nmix = N.new("ShaderNodeMath"); nmix.operation = "ADD"; L.new(bw.outputs[0], nmix.inputs[0]); nm2 = N.new("ShaderNodeMath"); nm2.operation = "MULTIPLY"; nm2.inputs[1].default_value = 0.25
L.new(N_.outputs["Fac"], nm2.inputs[0]); L.new(nm2.outputs[0], nmix.inputs[1])
lit = N.new("ShaderNodeMath"); lit.operation = "GREATER_THAN"; lit.inputs[1].default_value = 0.9; L.new(nmix.outputs[0], lit.inputs[0])
win = N.new("ShaderNodeMath"); win.operation = "MULTIPLY"; L.new(br.outputs["Fac"], win.inputs[0]); L.new(lit.outputs[0], win.inputs[1])
inv = N.new("ShaderNodeMath"); inv.operation = "SUBTRACT"; inv.inputs[0].default_value = 1.0; L.new(br.outputs["Fac"], inv.inputs[1])
mask = N.new("ShaderNodeMath"); mask.operation = "MULTIPLY"; L.new(inv.outputs[0], mask.inputs[0]); L.new(lit.outputs[0], mask.inputs[1])
hue = N.new("ShaderNodeValToRGB"); he = hue.color_ramp.elements; he[0].color = (1.0, 0.72, 0.42, 1); he[1].color = (0.75, 0.88, 1.0, 1); L.new(oi.outputs["Random"], hue.inputs["Fac"])
L.new(hue.outputs["Color"], p.inputs["Emission Color"])
vary = N.new("ShaderNodeMath"); vary.operation = "MULTIPLY_ADD"; L.new(bw.outputs[0], vary.inputs[0]); vary.inputs[1].default_value = 1.6; vary.inputs[2].default_value = 0.25
es0 = N.new("ShaderNodeMath"); es0.operation = "MULTIPLY"; L.new(mask.outputs[0], es0.inputs[0]); L.new(vary.outputs[0], es0.inputs[1])
es = N.new("ShaderNodeMath"); es.operation = "MULTIPLY"; es.inputs[1].default_value = 1.6; L.new(es0.outputs[0], es.inputs[0]); L.new(es.outputs[0], p.inputs["Emission Strength"])
def add_haze(N, L, p, col=(0.16, 0.11, 0.12), k=1300.0, gain=0.7):
    """Atmospheric perspective: distant surfaces fade into a warm city haze."""
    cdn = N.new("ShaderNodeCameraData"); dv = N.new("ShaderNodeMath"); dv.operation = "DIVIDE"; dv.inputs[1].default_value = -k
    L.new(cdn.outputs["View Distance"], dv.inputs[0]); ex = N.new("ShaderNodeMath"); ex.operation = "EXPONENT"; L.new(dv.outputs[0], ex.inputs[0])
    om = N.new("ShaderNodeMath"); om.operation = "SUBTRACT"; om.inputs[0].default_value = 1.0; L.new(ex.outputs[0], om.inputs[1])
    he = N.new("ShaderNodeEmission"); he.inputs["Color"].default_value = (*col, 1); g = N.new("ShaderNodeMath"); g.operation = "MULTIPLY"; g.inputs[1].default_value = gain
    L.new(om.outputs[0], g.inputs[0]); L.new(g.outputs[0], he.inputs["Strength"])
    fade = N.new("ShaderNodeMixShader"); L.new(om.outputs[0], fade.inputs[0]); L.new(p.outputs[0], fade.inputs[1]); L.new(he.outputs[0], fade.inputs[2])
    L.new(fade.outputs[0], N["Material Output"].inputs["Surface"])
add_haze(N, L, p)
accent_m, accent_e = emitter("tower_accent", (0.4, 0.85, 1.0), 25.0)
for i in range(260):
    ang = math.radians(rnd.uniform(-75, 75)); r = rnd.uniform(480, 2600)
    if abs(ang) < math.radians(22) and r < 650: r += 500  # keep a clear corridor straight out of the window
    x, y = math.sin(ang) * r, 3.0 + math.cos(ang) * r
    h = rnd.choice([rnd.uniform(30, 120)] * 6 + [rnd.uniform(120, 260)] * 3 + [rnd.uniform(260, 380)])
    w, d = rnd.uniform(18, 55), rnd.uniform(18, 55)
    o = box(f"tw{i}", (w, d, h), (x, y, CITY_Z + h / 2), tow_m)
    if rnd.random() < 0.12: box(f"twa{i}", (0.8, 0.8, h * 0.9), (x + w / 2, y - d / 2, CITY_Z + h * 0.45), accent_m)
gnd_m, N, L, p = new_mat("streets"); p.inputs["Base Color"].default_value = (0.01, 0.01, 0.012, 1)
vc = N.new("ShaderNodeTexCoord"); vo = N.new("ShaderNodeTexVoronoi"); vo.inputs["Scale"].default_value = 0.012; vo.feature = "DISTANCE_TO_EDGE"
L.new(vc.outputs["Object"], vo.inputs["Vector"]); st = N.new("ShaderNodeMath"); st.operation = "LESS_THAN"; st.inputs[1].default_value = 0.0018; L.new(vo.outputs["Distance"], st.inputs[0])
p.inputs["Emission Color"].default_value = (1.0, 0.6, 0.3, 1); sm = N.new("ShaderNodeMath"); sm.operation = "MULTIPLY"; sm.inputs[1].default_value = 4.0
L.new(st.outputs[0], sm.inputs[0]); L.new(sm.outputs[0], p.inputs["Emission Strength"]); sm.inputs[1].default_value = 2.0
add_haze(N, L, p, k=900.0, gain=0.5)
plane("streets", 4000, 4000, (0, 1500, CITY_Z), gnd_m)

# ------------------------------------------------------------------ the room (6.4 x 5.8 m, 2.9 m ceiling)
RX, RY0, RY1, RH = 3.2, -2.8, 3.0, 2.9
floor_m = pbr("oak_floor", "laminate_floor_02", scale=0.45, rough_mul=0.85)
wall_m = pbr("plaster", "beige_wall_001", scale=0.5, tint=(0.86, 0.84, 0.8, 1))
ceil_m = simple("ceiling", (0.82, 0.8, 0.77), 0.9)
plane("floor", 2 * RX, RY1 - RY0, (0, (RY0 + RY1) / 2, 0), floor_m)
plane("ceiling", 2 * RX, RY1 - RY0, (0, (RY0 + RY1) / 2, RH), ceil_m, rot=(math.pi, 0, 0))
plane("wall_l", RY1 - RY0, RH, (-RX, (RY0 + RY1) / 2, RH / 2), wall_m, rot=(math.pi / 2, 0, math.pi / 2))
plane("wall_r", RY1 - RY0, RH, (RX, (RY0 + RY1) / 2, RH / 2), wall_m, rot=(math.pi / 2, 0, -math.pi / 2))
plane("wall_back", 2 * RX, RH, (0, RY0, RH / 2), wall_m, rot=(math.pi / 2, 0, 0))
# window wall: a strip of plaster above and at the sides, floor-to-ceiling glass between dark mullions
plane("wall_win_top", 2 * RX, 0.28, (0, RY1, RH - 0.14), wall_m, rot=(math.pi / 2, 0, math.pi))
for sx in (-1, 1): plane(f"wall_win_side{sx}", 0.55, RH, (sx * (RX - 0.275), RY1, RH / 2), wall_m, rot=(math.pi / 2, 0, math.pi))
skirt_m = simple("skirting", (0.85, 0.83, 0.8), 0.4)
for nm, s, lc in (("sk_l", (0.012, RY1 - RY0, 0.09), (-RX + 0.006, (RY0 + RY1) / 2, 0.045)), ("sk_r", (0.012, RY1 - RY0, 0.09), (RX - 0.006, (RY0 + RY1) / 2, 0.045))):
    box(nm, s, lc, skirt_m)
mull_m = simple("mullion", (0.03, 0.03, 0.035), 0.35, 0.8)
GX0, GX1, GZ1 = -(RX - 0.55), RX - 0.55, RH - 0.28
for x in [GX0 + i * (GX1 - GX0) / 4 for i in range(5)]: box(f"mull{x:.2f}", (0.05, 0.08, GZ1), (x, RY1, GZ1 / 2), mull_m)
box("mull_top", (GX1 - GX0, 0.08, 0.05), (0, RY1, GZ1), mull_m); box("mull_bot", (GX1 - GX0, 0.08, 0.05), (0, RY1, 0.025), mull_m)
# glass: reflective for the camera, see-through for shadow rays so the city light really enters the room
gm, N, L, p = new_mat("window_glass"); p.inputs["Roughness"].default_value = 0.0; p.inputs["Transmission Weight"].default_value = 1.0; p.inputs["IOR"].default_value = 1.45
lp = N.new("ShaderNodeLightPath"); tr = N.new("ShaderNodeBsdfTransparent"); mx = N.new("ShaderNodeMixShader")
L.new(lp.outputs["Is Shadow Ray"], mx.inputs[0]); L.new(p.outputs[0], mx.inputs[1]); L.new(tr.outputs[0], mx.inputs[2]); L.new(mx.outputs[0], N["Material Output"].inputs["Surface"])
plane("glass", GX1 - GX0, GZ1, (0, RY1 + 0.01, GZ1 / 2), gm, rot=(math.pi / 2, 0, 0))
# ceiling bulkhead with a hidden LED cove: the strip lights the ceiling, never seen directly
bulk_m = simple("bulkhead", (0.84, 0.82, 0.79), 0.85)
cove_m, cove_e = emitter("cove_led", (1.0, 0.72, 0.45))
for side in ("l", "r", "b"):
    if side == "b": box("bulk_b", (2 * RX, 0.45, 0.22), (0, RY0 + 0.225, RH - 0.11), bulk_m); lip = ((2 * RX - 0.9, 0.02, 0.02), (0, RY0 + 0.47, RH - 0.215))
    else:
        sx = -1 if side == "l" else 1
        box(f"bulk_{side}", (0.45, RY1 - RY0, 0.22), (sx * (RX - 0.225), (RY0 + RY1) / 2, RH - 0.11), bulk_m); lip = ((0.02, RY1 - RY0 - 0.6, 0.02), (sx * (RX - 0.47), (RY0 + RY1) / 2, RH - 0.215))
    strip = box(f"cove_{side}", lip[0], lip[1], cove_m)
    strip.visible_camera = False  # the glow on the ceiling is what we see
# downlights in the bulkhead (small, warm, part of the scene)
dl_m, dl_e = emitter("downlight", (1.0, 0.78, 0.55))
downs = []
for y in (-1.8, -0.6, 0.6, 1.8):
    for sx in (-1, 1):
        cyl(f"dl{sx}{y}", 0.035, 0.005, (sx * (RX - 0.225), y, RH - 0.222), dl_m)
        l = bpy.data.lights.new(f"dlL{sx}{y}", "SPOT"); l.spot_size = math.radians(70); l.spot_blend = 0.6; l.color = (1.0, 0.8, 0.6); l.shadow_soft_size = 0.03
        o = link(bpy.data.objects.new(f"dlO{sx}{y}", l)); o.location = (sx * (RX - 0.225), y, RH - 0.24); downs.append(l)

# ------------------------------------------------------------------ furniture (photo-scanned)
rug_m = pbr("rug", "curly_teddy_natural", scale=1.6, tint=(0.95, 0.92, 0.86, 1))
box("rug", (2.0, 2.9, 0.012), (-0.95, 0.75, 0.006), rug_m, bevel=0.004)
import_model("sofa_03", (-2.55, 0.75, 0), rot_z=-math.pi / 2)
import_model("throw_pillows_01", (-2.55, 0.35, 0.42), rot_z=-math.pi / 2)
import_model("modern_coffee_table_01", (-0.95, 0.75, 0))
import_model("mid_century_lounge_chair", (0.55, 1.75, 0), rot_z=math.radians(125))
import_model("side_table_01", (-2.65, 2.45, 0))
import_model("ceramic_vase_02", (-2.65, 2.45, 0.55))
import_model("potted_plant_01", (-2.55, -1.45, 0))
import_model("potted_plant_02", (2.55, 2.45, 0), rot_z=0.8)
import_model("pachira_aquatica_01", (1.55, 2.6, 0), keep=0, rot_z=0.3)

# ------------------------------------------------------------------ the home's own lights
# wall sconces on the sofa wall: up/down light scallops on the plaster
brass = simple("brass", (0.72, 0.52, 0.28), 0.3, 1.0)
sc_m, sc_e = emitter("sconce_glow", (1.0, 0.75, 0.5))
sconces = []
for y in (-0.55, 2.05):
    cyl(f"sconce{y}", 0.045, 0.22, (-RX + 0.07, y, 1.85), brass)
    cyl(f"sconce_top{y}", 0.04, 0.004, (-RX + 0.07, y, 1.962), sc_m); cyl(f"sconce_bot{y}", 0.04, 0.004, (-RX + 0.07, y, 1.738), sc_m)
    for d in (1, -1):
        l = bpy.data.lights.new(f"scL{y}{d}", "SPOT"); l.spot_size = math.radians(55); l.spot_blend = 0.4; l.color = (1.0, 0.76, 0.52); l.shadow_soft_size = 0.02
        o = link(bpy.data.objects.new(f"scO{y}{d}", l)); o.location = (-RX + 0.07, y, 1.85 + d * 0.13); o.rotation_euler = (0 if d > 0 else math.pi, 0, 0); sconces.append(l)
# floor lamp beside the lounge chair: linen drum shade, warm bulb
lamp_x, lamp_y = 1.25, 2.15
black_metal = simple("black_metal", (0.02, 0.02, 0.02), 0.4, 0.9)
cyl("lamp_base", 0.16, 0.02, (lamp_x, lamp_y, 0.01), black_metal); cyl("lamp_pole", 0.012, 1.45, (lamp_x, lamp_y, 0.735), black_metal)
shade_m, N, L, p = new_mat("linen_shade"); p.inputs["Base Color"].default_value = (0.92, 0.88, 0.8, 1); p.inputs["Roughness"].default_value = 0.8
tl = N.new("ShaderNodeBsdfTranslucent"); tl.inputs["Color"].default_value = (1.0, 0.82, 0.6, 1); ms = N.new("ShaderNodeMixShader"); ms.inputs[0].default_value = 0.55
L.new(p.outputs[0], ms.inputs[1]); L.new(tl.outputs[0], ms.inputs[2]); L.new(ms.outputs[0], N["Material Output"].inputs["Surface"])
bpy.ops.mesh.primitive_cylinder_add(vertices=96, radius=0.23, depth=0.32, location=(lamp_x, lamp_y, 1.5), end_fill_type="NOTHING"); shade = bpy.context.object
shade.data.materials.append(shade_m); md = shade.modifiers.new("s", "SOLIDIFY"); md.thickness = 0.004; bpy.ops.object.shade_smooth()
bulb_m, bulb_e = emitter("bulb", (1.0, 0.75, 0.48)); cyl("bulb", 0.03, 0.06, (lamp_x, lamp_y, 1.48), bulb_m)
lampL = bpy.data.lights.new("lampL", "POINT"); lampL.color = (1.0, 0.76, 0.5); lampL.shadow_soft_size = 0.06
link(bpy.data.objects.new("lampO", lampL)).location = (lamp_x, lamp_y, 1.48)
cove_fill = bpy.data.lights.new("cove_fill", "AREA"); cove_fill.shape = "RECTANGLE"; cove_fill.size = 5.0; cove_fill.size_y = 4.6; cove_fill.color = (1.0, 0.74, 0.5)
cf = link(bpy.data.objects.new("cove_fillO", cove_fill)); cf.location = (0, 0.1, RH - 0.02); cf.visible_camera = False  # stands in for the cove's bounce off the ceiling

# ------------------------------------------------------------------ AC and the wall panel (right wall)
plastic = simple("ac_plastic", (0.9, 0.9, 0.9), 0.35, Coat_Weight=0.3)
acx, acy, acz = RX - 0.12, 0.6, 2.28
box("ac_body", (0.23, 0.98, 0.31), (acx, acy, acz), plastic, bevel=0.03)
flap = box("ac_flap", (0.012, 0.9, 0.075), (0, 0, 0), plastic, bevel=0.004)
flap_piv = link(bpy.data.objects.new("flap_pivot", None)); flap_piv.location = (acx - 0.11, acy, acz - 0.13); flap.parent = flap_piv; flap.location = (0, 0, -0.035)
led_m, led_e = emitter("ac_led", (0.3, 0.85, 1.0)); box("ac_led", (0.002, 0.06, 0.018), (acx - 0.117, acy + 0.33, acz - 0.04), led_m)
grille = simple("ac_grille", (0.55, 0.56, 0.58), 0.5)
for k in range(9): box(f"ac_slat{k}", (0.004, 0.86, 0.004), (acx - 0.116, acy, acz + 0.11 - k * 0.012), grille)
box("ac_shadowline", (0.003, 0.96, 0.006), (acx - 0.117, acy, acz - 0.095), grille)
panel_body = simple("panel_body", (0.06, 0.06, 0.065), 0.3, 0.2, Coat_Weight=1.0)
tx, ty, tz = RX - 0.006, -1.45, 1.35
box("thermo_body", (0.012, 0.09, 0.132), (tx, ty, tz), panel_body, bevel=0.004)
th_m, N, L, p = new_mat("thermo_screen"); p.inputs["Base Color"].default_value = (0, 0, 0, 1); p.inputs["Roughness"].default_value = 0.05; p.inputs["Coat Weight"].default_value = 1.0
tt = N.new("ShaderNodeTexImage"); tt.image = bpy.data.images.load(os.path.join(TEX, "thermo.png")); L.new(tt.outputs["Color"], p.inputs["Emission Color"])
p.inputs["Emission Strength"].default_value = 0.0
plane("thermo_screen", 0.078, 0.117, (tx - 0.0065, ty, tz), th_m, rot=(math.pi / 2, 0, -math.pi / 2))

# ------------------------------------------------------------------ sheer curtains on a ceiling track (shape keys: open -> closed)
crepe = pbr("crepe", "crepe_georgette", scale=3.0, tint=(0.93, 0.9, 0.84, 1))
cn = crepe.node_tree.nodes; cp = cn["Principled BSDF"]; cp.inputs["Alpha"].default_value = 0.62
for nd in cn:
    if nd.type == "MIX": nd.inputs[0].default_value = 0.92  # keep the weave, lose the scan's mint colour
ctl = cn.new("ShaderNodeBsdfTranslucent"); ctl.inputs["Color"].default_value = (0.98, 0.94, 0.88, 1); cmx = cn.new("ShaderNodeMixShader"); cmx.inputs[0].default_value = 0.45
crepe.node_tree.links.new(cp.outputs[0], cmx.inputs[1]); crepe.node_tree.links.new(ctl.outputs[0], cmx.inputs[2]); crepe.node_tree.links.new(cmx.outputs[0], cn["Material Output"].inputs["Surface"])
def curtain(name, x_fixed, x_far):
    """One panel: cols across, rows down; vertex x = fixed edge .. travelling edge, pleats deepen as it bunches."""
    import bmesh
    me = bpy.data.meshes.new(name); bm = bmesh.new(); cols, rows, Hc = 160, 24, GZ1 - 0.02; yb = RY1 - 0.17
    vs = [[bm.verts.new((0, 0, 0)) for _ in range(cols + 1)] for _ in range(rows + 1)]
    for r in range(rows):
        for c in range(cols): bm.faces.new((vs[r][c], vs[r][c + 1], vs[r + 1][c + 1], vs[r + 1][c]))
    bm.to_mesh(me); bm.free(); o = link(bpy.data.objects.new(name, me)); me.materials.append(crepe)
    for f in me.polygons: f.use_smooth = True
    def state(width_frac):
        co = []
        span = (x_far - x_fixed) * width_frac; amp = lerp(0.075, 0.03, width_frac); waves = 26
        for r in range(rows + 1):
            z = Hc - Hc * r / rows + 0.01; sway = 0.004 * (r / rows) ** 2
            for c in range(cols + 1):
                u = c / cols; x = x_fixed + span * u; y = yb + amp * math.sin(u * waves * 2 * math.pi) + sway * math.sin(u * 7)
                co.append((x, y, z))
        return co
    o.shape_key_add(name="open"); k1 = o.shape_key_add(name="closed")
    for v, c in zip(o.data.shape_keys.key_blocks["open"].data, state(0.17)): v.co = c
    for v, c in zip(k1.data, state(1.0)): v.co = c
    for v, c in zip(o.data.vertices, state(0.17)): v.co = c
    return o, k1
cl, kl = curtain("curtain_l", GX0 - 0.1, 0.02)
cr, kr = curtain("curtain_r", GX1 + 0.1, -0.02)
box("curtain_track", (GX1 - GX0 + 0.4, 0.04, 0.025), (0, RY1 - 0.17, GZ1 + 0.01), black_metal)

# ------------------------------------------------------------------ the phone on the coffee table
PW, PH_, PD = 0.0745, 0.1605, 0.0082
phone = link(bpy.data.objects.new("phone", None)); phone.location = (-0.82, 0.42, 0.392 + PD / 2); phone.rotation_euler.z = math.radians(32)
alu = simple("graphite", (0.12, 0.12, 0.13), 0.22, 1.0)
blk = simple("black_glass", (0, 0, 0), 0.02, Coat_Weight=1.0, Coat_Roughness=0.02)
b = box("p_body", (PW, PH_, PD), (0, 0, 0), alu, bevel=0.0038); b.parent = phone
f = box("p_front", (PW - 0.0008, PH_ - 0.0008, 0.0008), (0, 0, PD / 2 - 0.0002), blk, bevel=0.0036); f.parent = phone
scr_m, N, L, p = new_mat("p_screen"); p.inputs["Base Color"].default_value = (0, 0, 0, 1); p.inputs["Roughness"].default_value = 0.03; p.inputs["Coat Weight"].default_value = 1.0
a0 = N.new("ShaderNodeTexImage"); a0.image = bpy.data.images.load(os.path.join(TEX, "app0.png")); a1 = N.new("ShaderNodeTexImage"); a1.image = bpy.data.images.load(os.path.join(TEX, "app1.png"))
mx = N.new("ShaderNodeMix"); mx.data_type = "RGBA"; mx.name = "press"; L.new(a0.outputs["Color"], mx.inputs[6]); L.new(a1.outputs["Color"], mx.inputs[7]); L.new(mx.outputs[2], p.inputs["Emission Color"])
mk = N.new("ShaderNodeTexImage"); mk.image = bpy.data.images.load(os.path.join(TEX, "mask.png")); L.new(mk.outputs["Color"], p.inputs["Alpha"])
p.inputs["Emission Strength"].default_value = 0.0
s = plane("p_screen", PW - 0.0045, PH_ - 0.0045, (0, 0, PD / 2 + 0.00025), scr_m); s.parent = phone

# ------------------------------------------------------------------ camera
cam_d = bpy.data.cameras.new("cam"); cam_d.sensor_fit = "VERTICAL"; cam_d.sensor_height = 24; cam_d.dof.use_dof = True; cam_d.dof.aperture_blades = 9
cam = link(bpy.data.objects.new("cam", cam_d)); sc.camera = cam
PHONE = Vector((-0.82, 0.42, 0.40))
# (time, position, target, f-stop, lens mm)
POSES = [
    (0.0, (2.45, -2.45, 1.62), (-0.7, 1.6, 1.0), 2.8, 30),
    (3.0, (1.25, -1.15, 1.32), tuple(PHONE), 2.8, 34),
    (4.7, (-0.62, 0.12, 0.74), tuple(PHONE), 2.2, 62),
    (6.8, (-0.66, 0.17, 0.68), tuple(PHONE), 2.2, 62),
    (8.4, (0.35, -0.95, 1.2), (-2.2, 0.9, 2.35), 4.0, 30),
    (12.9, (1.05, -1.3, 1.42), (-1.6, 1.9, 1.55), 4.0, 30),
    (13.6, (0.65, 0.05, 1.42), (0.1, 3.0, 1.45), 4.0, 32),
    (16.8, (0.75, 0.35, 1.55), (0.25, 3.0, 1.62), 4.0, 32),
    (17.7, (0.55, -0.25, 1.62), (RX, acy, acz - 0.3), 4.0, 30),
    (18.9, (0.68, -0.38, 1.6), (RX, acy, acz - 0.35), 4.0, 30),
    (19.8, (1.95, -0.85, 1.5), (RX, ty, tz), 2.8, 58),
    (21.1, (2.1, -1.05, 1.45), (RX, ty, tz), 2.8, 58),
    (25.5, (2.55, -2.5, 1.72), (-0.9, 1.3, 0.85), 4.0, 26),
]
def cam_pose(t):
    for i in range(len(POSES) - 1):
        t0, p0, q0, f0, l0 = POSES[i]; t1, p1, q1, f1, l1 = POSES[i + 1]
        if t <= t1 or i == len(POSES) - 2:
            k = smooth((t - t0) / (t1 - t0))
            return Vector(p0).lerp(Vector(p1), k), Vector(q0).lerp(Vector(q1), k), lerp(f0, f1, k), lerp(l0, l1, k)
def handheld(t):
    """Slow, layered drift: a person holding a gimbal, not a robot."""
    n = lambda a, b, c: math.sin(t * a + b) * 0.6 + math.sin(t * a * 2.3 + c) * 0.4
    return Vector((0.006 * n(0.9, 0.3, 1.7), 0.005 * n(0.7, 2.1, 0.4), 0.004 * n(1.1, 1.0, 2.6))), (0.0012 * n(0.8, 0.5, 1.3), 0.0, 0.0016 * n(0.6, 1.9, 0.2))

# ------------------------------------------------------------------ per-frame state
def key(obj, path, fr): obj.keyframe_insert(path, frame=fr)
def apply(t):
    fr = t * FPS
    # phone wakes, then the scene button is pressed
    pn = scr_m.node_tree.nodes; pp = pn["Principled BSDF"]
    pp.inputs["Emission Strength"].default_value = 1.6 * smooth(prog(t, B["wake"])) * (1 - 0.6 * smooth(prog(t, (11.0, 12.5)))); pp.inputs["Emission Strength"].keyframe_insert("default_value", frame=fr)
    pn["press"].inputs[0].default_value = smooth(prog(t, (B["press"], B["press"] + 0.25))); pn["press"].inputs[0].keyframe_insert("default_value", frame=fr)
    # lights fade up in a wave (dimmed curves, never snapped on); everything dims at the end
    dim = 1 - smooth(prog(t, B["dim"])) * 0.85
    c = smooth(prog(t, B["cove"])) ** 1.6 * dim
    cove_e.inputs["Strength"].default_value = 60 * c; cove_e.inputs["Strength"].keyframe_insert("default_value", frame=fr)
    cove_fill.energy = 220 * c; cove_fill.keyframe_insert("energy", frame=fr)
    d = smooth(prog(t, (B["cove"][0] + 0.6, B["cove"][1] + 0.6))) ** 1.6 * dim
    dl_e.inputs["Strength"].default_value = 25 * d; dl_e.inputs["Strength"].keyframe_insert("default_value", frame=fr)
    for l in downs: l.energy = 32 * d; l.keyframe_insert("energy", frame=fr)
    s_ = smooth(prog(t, B["sconce"])) ** 1.6 * dim
    sc_e.inputs["Strength"].default_value = 30 * s_; sc_e.inputs["Strength"].keyframe_insert("default_value", frame=fr)
    for l in sconces: l.energy = 28 * s_; l.keyframe_insert("energy", frame=fr)
    lp_ = smooth(prog(t, B["lamp"])) ** 1.6 * dim
    bulb_e.inputs["Strength"].default_value = 40 * lp_; bulb_e.inputs["Strength"].keyframe_insert("default_value", frame=fr)
    lampL.energy = 45 * lp_; lampL.keyframe_insert("energy", frame=fr)
    # curtains glide closed
    k = smooth(prog(t, B["curtain"]))
    for kb in (kl, kr): kb.value = k; kb.keyframe_insert("value", frame=fr)
    # wall panel lights up, AC flap opens, its LED comes on
    tn = th_m.node_tree.nodes["Principled BSDF"]; tn.inputs["Emission Strength"].default_value = 1.2 * smooth(prog(t, B["thermo"])) * dim
    tn.inputs["Emission Strength"].keyframe_insert("default_value", frame=fr)
    flap_piv.rotation_euler = (0, 0, 0); flap_piv.rotation_euler.y = -math.radians(55) * ease_out(prog(t, B["ac"])); key(flap_piv, "rotation_euler", fr)
    led_e.inputs["Strength"].default_value = 6 * smooth(prog(t, (B["ac"][0], B["ac"][0] + 0.2))); led_e.inputs["Strength"].keyframe_insert("default_value", frame=fr)
    # camera
    pos, tgt, fs, lens = cam_pose(t); dp, dr = handheld(t)
    cam.location = pos + dp; e = (tgt - pos).to_track_quat("-Z", "Y").to_euler(); e.x += dr[0]; e.z += dr[2]; cam.rotation_euler = e
    key(cam, "location", fr); key(cam, "rotation_euler", fr)
    cam_d.lens = lens; cam_d.dof.focus_distance = (tgt - pos).length; cam_d.dof.aperture_fstop = fs
    cam_d.keyframe_insert("lens", frame=fr); cam_d.dof.keyframe_insert("focus_distance", frame=fr); cam_d.dof.keyframe_insert("aperture_fstop", frame=fr)

def setup(width, samples, f0, f1):
    for f in range(max(0, f0 - 2), min(sc.frame_end, f1 + 2) + 1): apply(f / FPS)
    sc.render.resolution_x = width; sc.render.resolution_y = int(round(width * 16 / 9 / 2) * 2); C.samples = samples
    sc.render.image_settings.file_format = "PNG"; sc.render.image_settings.color_depth = "16"

def main():
    out, width, samples, f0, f1 = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
    setup(width, samples, f0, f1); os.makedirs(out, exist_ok=True)
    for f in range(f0, f1 + 1):
        path = os.path.join(out, f"{f:05d}.png")
        if os.path.exists(path): continue
        sc.frame_set(f); sc.render.filepath = path; bpy.ops.render.render(write_still=True); print(f"frame {f}", flush=True)

if __name__ == "__main__" and len(sys.argv) > 5:
    main()
