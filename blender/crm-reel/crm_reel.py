"""
ZenStax CRM photoreal Reel (storyboard v1, approved 2026-12-03). Headless Blender (bpy 5.x):
    python crm_reel.py <out_dir> <width> <samples> <first_frame> <last_frame> [step]
Renders PNG frames 1080x1920-shaped at 30 fps. Shots 1-6 (0-25.5s) are 3D; the end card and all text are added in post.
Every beat time lives in B below, so re-timing is a one-line change. One continuous camera; one soft key light
(window light), shallow depth of field on an 85mm lens, real motion blur.
"""
import math, os, sys
import bpy
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__)); TEX = os.path.join(HERE, "tex")
FPS, END = 30, 25.5
B = dict(buzz=[0.5, 1.5, 2.5], flip=(3.0, 4.2), scroll=(4.3, 6.0), lift=(6.0, 7.6), cols=(7.6, 9.6), slot=(9.6, 10.9),
         to_prop=(12.6, 13.6), to_won=(14.0, 15.0), won_glow=15.0, fold=(16.4, 17.8), stand=(16.4, 18.0), offer=(21.0, 21.6),
         flare=(24.6, 25.5))

def clamp(x, a=0.0, b=1.0): return max(a, min(b, x))
def prog(t, ab): a, b = ab; return clamp((t - a) / (b - a))
def smooth(x): x = clamp(x); return x * x * x * (x * (6 * x - 15) + 10)
def out_expo(x): x = clamp(x); return 1 - 2 ** (-10 * x) if x < 1 else 1.0
def lerp(a, b, k): return a + (b - a) * k
def lv(a, b, k): return Vector(a).lerp(Vector(b), k)

# ---------------------------------------------------------------- scene setup
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
sc.render.engine = "CYCLES"; sc.cycles.device = "CPU"
sc.render.fps = FPS; sc.frame_start = 0; sc.frame_end = int(END * FPS)
sc.render.use_motion_blur = True; sc.render.motion_blur_shutter = 0.5
sc.view_settings.view_transform = "AgX"
try: sc.view_settings.look = "AgX - Medium High Contrast"
except Exception: pass
sc.cycles.use_denoising = True
sc.cycles.max_bounces = 8; sc.cycles.transmission_bounces = 8; sc.cycles.glossy_bounces = 4
sc.cycles.caustics_reflective = False; sc.cycles.caustics_refractive = False
world = bpy.data.worlds.new("w"); sc.world = world; world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (0.004, 0.005, 0.008, 1); world.node_tree.nodes["Background"].inputs[1].default_value = 1

def img(name, alpha=True):
    im = bpy.data.images.load(os.path.join(TEX, name + ".png")); im.alpha_mode = "STRAIGHT" if alpha else "NONE"; return im

def mat_principled(name, **kw):
    m = bpy.data.materials.new(name); m.use_nodes = True; p = m.node_tree.nodes["Principled BSDF"]
    for k, v in kw.items():
        p.inputs[k].default_value = v
    return m, p

def emissive_ui(name, image, strength=1.4, extra_mask=None):
    """A UI texture that glows like a lit screen (emission) under a glossy coat, with its alpha as a cut-out."""
    m = bpy.data.materials.new(name); m.use_nodes = True; nt = m.node_tree; N = nt.nodes; L = nt.links
    p = N["Principled BSDF"]; t = N.new("ShaderNodeTexImage"); t.image = image; t.interpolation = "Cubic"
    p.inputs["Base Color"].default_value = (0, 0, 0, 1); p.inputs["Roughness"].default_value = 0.08
    L.new(t.outputs["Color"], p.inputs["Emission Color"]); p.inputs["Emission Strength"].default_value = strength
    a = t.outputs["Alpha"]
    if extra_mask is not None:
        mk = N.new("ShaderNodeTexImage"); mk.image = extra_mask; mul = N.new("ShaderNodeMath"); mul.operation = "MULTIPLY"
        L.new(a, mul.inputs[0]); L.new(mk.outputs["Color"], mul.inputs[1]); a = mul.outputs[0]
    fade = N.new("ShaderNodeMath"); fade.operation = "MULTIPLY"; fade.inputs[1].default_value = 1.0; fade.name = "fade"
    L.new(a, fade.inputs[0]); L.new(fade.outputs[0], p.inputs["Alpha"])
    return m, t, fade

def plane(name, w, h, mat, loc=(0, 0, 0), rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_plane_add(size=1, location=loc, rotation=rot); o = bpy.context.object; o.name = name
    o.scale = (w, h, 1); bpy.ops.object.transform_apply(scale=True); o.data.materials.append(mat); return o

def rbox(name, dims, bevel, mat, segs=8):
    bpy.ops.mesh.primitive_cube_add(size=1); o = bpy.context.object; o.name = name; o.scale = dims
    bpy.ops.object.transform_apply(scale=True); md = o.modifiers.new("b", "BEVEL"); md.width = bevel; md.segments = segs
    md.limit_method = "NONE"; o.data.materials.append(mat); bpy.ops.object.shade_smooth(); return o

# ---------------------------------------------------------------- desk (walnut, procedural) and room
desk_m = bpy.data.materials.new("walnut"); desk_m.use_nodes = True; nt = desk_m.node_tree; N = nt.nodes; L = nt.links
p = N["Principled BSDF"]; tc = N.new("ShaderNodeTexCoord"); mp = N.new("ShaderNodeMapping"); mp.inputs["Scale"].default_value = (1.0, 9.0, 1.0)
nz = N.new("ShaderNodeTexNoise"); nz.inputs["Scale"].default_value = 3.0; nz.inputs["Detail"].default_value = 8; nz.inputs["Distortion"].default_value = 2.5
wv = N.new("ShaderNodeTexWave"); wv.wave_type = "BANDS"; wv.inputs["Scale"].default_value = 6; wv.inputs["Distortion"].default_value = 9; wv.inputs["Detail"].default_value = 6
cr = N.new("ShaderNodeValToRGB"); cr.color_ramp.elements[0].color = (0.035, 0.018, 0.009, 1); cr.color_ramp.elements[1].color = (0.13, 0.07, 0.035, 1)
L.new(tc.outputs["Object"], mp.inputs["Vector"]); L.new(mp.outputs["Vector"], nz.inputs["Vector"]); L.new(nz.outputs["Color"], wv.inputs["Vector"])
L.new(wv.outputs["Fac"], cr.inputs["Fac"]); L.new(cr.outputs["Color"], p.inputs["Base Color"])
bm = N.new("ShaderNodeBump"); bm.inputs["Strength"].default_value = 0.08; bm.inputs["Distance"].default_value = 0.002; L.new(wv.outputs["Fac"], bm.inputs["Height"]); L.new(bm.outputs["Normal"], p.inputs["Normal"])
rr = N.new("ShaderNodeMapRange"); rr.inputs["To Min"].default_value = 0.28; rr.inputs["To Max"].default_value = 0.42; L.new(wv.outputs["Fac"], rr.inputs["Value"]); L.new(rr.outputs["Result"], p.inputs["Roughness"])
p.inputs["Coat Weight"].default_value = 0.35; p.inputs["Coat Roughness"].default_value = 0.12
desk = plane("desk", 3.0, 2.4, desk_m, loc=(0, 0.4, 0))
wall_m, _ = mat_principled("wall", **{"Base Color": (0.012, 0.012, 0.015, 1), "Roughness": 0.9})
plane("wall", 6, 3, wall_m, loc=(0, 2.6, 1.5), rot=(math.pi / 2, 0, 0))
city_m, city_t, _ = emissive_ui("city", img("city", alpha=False), strength=2.2)
plane("window", 4.4, 2.475, city_m, loc=(0.2, 2.55, 1.15), rot=(math.pi / 2, 0, 0))

# ---------------------------------------------------------------- phone
W, Hh, D = 0.0715, 0.147, 0.0078
phone = bpy.data.objects.new("phone", None); sc.collection.objects.link(phone)
frame_m, _ = mat_principled("titanium", **{"Base Color": (0.16, 0.16, 0.17, 1), "Metallic": 1.0, "Roughness": 0.28})
glass_m, _ = mat_principled("black_glass", **{"Base Color": (0.0, 0.0, 0.0, 1), "Roughness": 0.03, "Coat Weight": 1.0, "Coat Roughness": 0.02})
body = rbox("body", (W, Hh, D), 0.0036, frame_m); body.parent = phone
front = rbox("front", (W - 0.0008, Hh - 0.0008, 0.0008), 0.0035, glass_m, 6); front.location.z = D / 2 - 0.0002; front.parent = phone
back = rbox("back", (W - 0.0008, Hh - 0.0008, 0.0008), 0.0035, glass_m, 6); back.location.z = -D / 2 + 0.0002; back.parent = phone
cam_bump = rbox("bump", (0.032, 0.032, 0.0018), 0.006, glass_m, 6); cam_bump.location = (-0.016, 0.052, -D / 2 - 0.0008); cam_bump.parent = phone
mask = img("mask")
# screen: three textures mixed by keyframed factors (inbox scroll -> deals -> offer)
scr_m = bpy.data.materials.new("screen"); scr_m.use_nodes = True; nt = scr_m.node_tree; N = nt.nodes; L = nt.links
p = N["Principled BSDF"]; p.inputs["Base Color"].default_value = (0, 0, 0, 1); p.inputs["Roughness"].default_value = 0.04; p.inputs["Coat Weight"].default_value = 1.0
p.inputs["Coat Roughness"].default_value = 0.02; p.inputs["Emission Strength"].default_value = 1.35
uv = N.new("ShaderNodeTexCoord"); scroll = N.new("ShaderNodeMapping"); scroll.name = "scroll"
s_ratio = 2340 / 3660; scroll.inputs["Scale"].default_value = (1, s_ratio, 1)
L.new(uv.outputs["UV"], scroll.inputs["Vector"])
t_in = N.new("ShaderNodeTexImage"); t_in.image = img("inbox", alpha=False); t_in.extension = "CLIP"; L.new(scroll.outputs["Vector"], t_in.inputs["Vector"])
t_crm = N.new("ShaderNodeTexImage"); t_crm.image = img("crm"); t_off = N.new("ShaderNodeTexImage"); t_off.image = img("offer")
m1 = N.new("ShaderNodeMix"); m1.data_type = "RGBA"; m1.name = "m1"; m2 = N.new("ShaderNodeMix"); m2.data_type = "RGBA"; m2.name = "m2"
L.new(t_in.outputs["Color"], m1.inputs[6]); L.new(t_crm.outputs["Color"], m1.inputs[7]); L.new(m1.outputs[2], m2.inputs[6]); L.new(t_off.outputs["Color"], m2.inputs[7])
bright = N.new("ShaderNodeMix"); bright.data_type = "RGBA"; bright.name = "flare"; bright.inputs[7].default_value = (1.0, 1.0, 1.0, 1)
L.new(m2.outputs[2], bright.inputs[6]); L.new(bright.outputs[2], p.inputs["Emission Color"])
t_mask = N.new("ShaderNodeTexImage"); t_mask.image = mask; L.new(t_mask.outputs["Color"], p.inputs["Alpha"])
screen = plane("screen", W - 0.0042, Hh - 0.0042, scr_m); screen.location.z = D / 2 + 0.00025; screen.parent = phone
# notification glow that leaks out from under the face-down phone
leak = bpy.data.lights.new("leak", "POINT"); leak.shadow_soft_size = 0.008; leak.color = (0.55, 0.85, 1.0)
leaks = []
for dy in (-0.045, 0.0, 0.045):
    lo = bpy.data.objects.new("leak", leak); sc.collection.objects.link(lo); lo.visible_camera = False; lo.visible_glossy = False; leaks.append((lo, dy))
leak_o = leaks[0][0]
# the visible part of the buzz: a soft cyan pool on the wood around the face-down phone (screen light escaping)
pool_m = bpy.data.materials.new("pool"); pool_m.use_nodes = True; nt = pool_m.node_tree; N = nt.nodes; L = nt.links; N.remove(N["Principled BSDF"])
tc = N.new("ShaderNodeTexCoord"); mp = N.new("ShaderNodeMapping"); mp.inputs["Location"].default_value = (0.5, 0.5, 0); mp.inputs["Scale"].default_value = (1, 1, 1)
gr = N.new("ShaderNodeTexGradient"); gr.gradient_type = "QUADRATIC_SPHERE"
sub = N.new("ShaderNodeVectorMath"); sub.operation = "SUBTRACT"; sub.inputs[1].default_value = (0.5, 0.5, 0)
mul = N.new("ShaderNodeVectorMath"); mul.operation = "MULTIPLY"; mul.inputs[1].default_value = (2.0, 2.0, 1)
L.new(tc.outputs["UV"], sub.inputs[0]); L.new(sub.outputs[0], mul.inputs[0]); L.new(mul.outputs[0], gr.inputs["Vector"])
pw = N.new("ShaderNodeMath"); pw.operation = "POWER"; pw.inputs[1].default_value = 2.2; L.new(gr.outputs["Fac"], pw.inputs[0])
em = N.new("ShaderNodeEmission"); em.inputs["Color"].default_value = (0.45, 0.8, 1.0, 1); em.name = "pool_em"; em.inputs["Strength"].default_value = 0
tr = N.new("ShaderNodeBsdfTransparent"); mx = N.new("ShaderNodeMixShader"); L.new(pw.outputs[0], mx.inputs[0]); L.new(tr.outputs[0], mx.inputs[1]); L.new(em.outputs[0], mx.inputs[2])
L.new(mx.outputs[0], N["Material Output"].inputs["Surface"])
pool = plane("pool", W * 3.4, Hh * 2.0, pool_m, loc=(0, 0, 0.0003))

# ---------------------------------------------------------------- stand and cup (shot 5)
stand_m, _ = mat_principled("stand", **{"Base Color": (0.05, 0.05, 0.055, 1), "Metallic": 1.0, "Roughness": 0.35})
stand = bpy.data.objects.new("stand", None); sc.collection.objects.link(stand)
sb = rbox("stand_base", (0.085, 0.07, 0.006), 0.003, stand_m); sb.location = (0, 0.0, 0.003); sb.parent = stand
sp = rbox("stand_plate", (0.07, 0.095, 0.004), 0.002, stand_m); sp.location = (0, 0.012, 0.05); sp.rotation_euler.x = math.radians(68); sp.parent = stand
sl = rbox("stand_lip", (0.07, 0.008, 0.012), 0.002, stand_m); sl.location = (0, -0.006, 0.012); sl.parent = stand
stand.location = (0.0, 0.16, 0.0)
cup_m, _ = mat_principled("ceramic", **{"Base Color": (0.86, 0.84, 0.8, 1), "Roughness": 0.18, "Coat Weight": 0.6})
bpy.ops.mesh.primitive_cylinder_add(vertices=96, radius=0.04, depth=0.085, location=(-0.17, 0.26, 0.0425)); cup = bpy.context.object; cup.data.materials.append(cup_m)
md = cup.modifiers.new("b", "BEVEL"); md.width = 0.006; md.segments = 6; bpy.ops.object.shade_smooth()
coffee_m, _ = mat_principled("coffee", **{"Base Color": (0.04, 0.02, 0.01, 1), "Roughness": 0.05})
bpy.ops.mesh.primitive_cylinder_add(vertices=96, radius=0.036, depth=0.002, location=(-0.17, 0.26, 0.078)); bpy.context.object.data.materials.append(coffee_m)

# ---------------------------------------------------------------- glass UI tiles
def glass_tile(name, w, h, tex):
    g = bpy.data.objects.new(name, None); sc.collection.objects.link(g)
    gm, gp = mat_principled(name + "_glass", **{"Base Color": (0.85, 0.92, 1.0, 1), "Roughness": 0.1, "Transmission Weight": 1.0, "IOR": 1.45})
    slab = rbox(name + "_slab", (w * 1.04, h * 1.04, 0.004), 0.0025, gm, 6); slab.rotation_euler.x = math.pi / 2; slab.parent = g
    um, ut, fade = emissive_ui(name + "_ui", img(tex), strength=1.15)
    ui = plane(name + "_face", w, h, um, loc=(0, -0.0024, 0), rot=(math.pi / 2, 0, 0)); ui.parent = g
    return g, fade, gm
COLW, COLH = 0.12, 0.123
COLX = [-0.135, 0.0, 0.135]; COLZ = 0.16; COLY = 0.05
cols = [glass_tile(n, COLW, COLH, n) for n in ("lead", "proposal", "won")]
DW, DH = 0.105, 0.0607
deal, deal_fade, _ = glass_tile("deal", DW, DH, "deal")
dealw, dealw_fade, _ = glass_tile("dealwon", DW, DH, "dealwon"); dealw.parent = deal; dealw.location = (0, -0.0004, 0)
won_glow = bpy.data.lights.new("won_glow", "POINT"); won_glow.color = (0.2, 1.0, 0.6); won_glow.shadow_soft_size = 0.05
won_glow_o = bpy.data.objects.new("won_glow", won_glow); sc.collection.objects.link(won_glow_o); won_glow_o.visible_camera = False; won_glow_o.location = (COLX[2], COLY + 0.05, COLZ)

# ---------------------------------------------------------------- the one key light (soft window light from camera-left)
key = bpy.data.lights.new("key", "AREA"); key.shape = "RECTANGLE"; key.size = 1.2; key.size_y = 0.8; key.energy = 95
key.color = (1.0, 0.86, 0.72)
key_o = bpy.data.objects.new("key", key); sc.collection.objects.link(key_o); key_o.location = (-0.9, -0.45, 0.85)
key_o.rotation_euler = (Vector((0, 0.05, 0.05)) - key_o.location).to_track_quat("-Z", "Y").to_euler()

# ---------------------------------------------------------------- camera
cam_d = bpy.data.cameras.new("cam"); cam_d.lens = 85; cam_d.sensor_fit = "VERTICAL"; cam_d.sensor_height = 24
cam_d.dof.use_dof = True; cam_d.dof.aperture_blades = 9
cam = bpy.data.objects.new("cam", cam_d); sc.collection.objects.link(cam); sc.camera = cam
# poses: (time, position, target, f-stop). Fast-then-slow between poses, with a slow constant drift so nothing is static.
POSES = [
    (0.0, (0.13, -0.50, 0.21), (0.0, 0.0, 0.004), 5.6),
    (3.0, (0.085, -0.40, 0.175), (0.0, 0.0, 0.004), 5.6),
    (4.4, (0.0, -0.045, 0.305), (0.0, 0.0, 0.0), 5.6),
    (6.0, (0.0, -0.05, 0.285), (0.0, 0.0, 0.0), 5.6),
    (7.7, (0.12, -0.72, 0.30), (0.0, 0.0, 0.16), 2.8),
    (10.9, (0.34, -2.6, 0.44), (0.0, COLY, 0.16), 5.6),
    (12.6, (0.20, -0.80, 0.27), (COLX[0], COLY, 0.17), 2.8),
    (15.6, (0.32, -0.92, 0.25), (COLX[2], COLY, 0.165), 2.8),
    (17.2, (0.48, -1.85, 0.55), (0.0, 0.12, 0.10), 4.0),
    (20.6, (0.46, -1.75, 0.48), (0.0, 0.2, 0.09), 4.0),
    (24.6, (0.06, -0.30, 0.13), (0.0, 0.135, 0.06), 2.8),
    (25.5, (0.05, -0.26, 0.12), (0.0, 0.135, 0.06), 2.8),
]
def cam_pose(t):
    for i in range(len(POSES) - 1):
        t0, p0, q0, f0 = POSES[i]; t1, p1, q1, f1 = POSES[i + 1]
        if t <= t1 or i == len(POSES) - 2:
            k = smooth((t - t0) / (t1 - t0)) if t1 > t0 else 1.0
            pos = lv(p0, p1, k); tgt = lv(q0, q1, k); fs = lerp(f0, f1, k)
            pos += Vector((0.004 * math.sin(t * 0.7), 0.0, 0.003 * math.sin(t * 0.9 + 1)))  # handheld-slow drift
            return pos, tgt, fs

# ---------------------------------------------------------------- per-frame state
def phone_state(t):
    loc = Vector((0, 0, D / 2 + 0.0015)); rot = Vector((0, math.pi, 0))  # face down
    f = smooth(prog(t, B["flip"]))
    if f > 0:
        loc.z += 0.06 * math.sin(math.pi * f); rot.y = math.pi * (1 - f)
    for b in B["buzz"]:
        d = t - b
        if 0 <= d < 0.35:
            amp = 0.0007 * (1 - d / 0.35); loc.x += amp * math.sin(d * 2 * math.pi * 55); loc.y += amp * math.cos(d * 2 * math.pi * 47)
    s = smooth(prog(t, B["stand"]))
    if s > 0:  # lift onto the stand, leaning back at 68 degrees
        onstand = Vector((0.0, 0.168, 0.076))
        loc = lv(loc, onstand, s) + Vector((0, 0, 0.05 * math.sin(math.pi * s)))
        rot.x = math.radians(68) * s
    return loc, rot

def apply(t):
    fr = t * FPS
    loc, rot = phone_state(t); phone.location = loc; phone.rotation_euler = rot
    phone.keyframe_insert("location", frame=fr); phone.keyframe_insert("rotation_euler", frame=fr)
    # leak light pulses on each buzz while face down
    e = 0.0
    for b in B["buzz"]:
        d = t - b
        if -0.05 <= d < 0.9: e = max(e, math.exp(-max(d, 0) * 3.5))
    e *= 1 - smooth(prog(t, (B["flip"][0], B["flip"][0] + 0.4)))
    leak.energy = 4.0 * e + 0.15 * (t < B["flip"][1]); leak.keyframe_insert("energy", frame=fr)
    pool_m.node_tree.nodes["pool_em"].inputs["Strength"].default_value = 10.0 * e; pool_m.node_tree.nodes["pool_em"].inputs["Strength"].keyframe_insert("default_value", frame=fr)
    pool.location = (loc.x, loc.y, 0.0003); pool.keyframe_insert("location", frame=fr)
    for lo, dy in leaks: lo.location = (loc.x, loc.y + dy, 0.0009); lo.keyframe_insert("location", frame=fr)
    # screen content
    nt = scr_m.node_tree.nodes
    sk = out_expo(prog(t, B["scroll"]))
    nt["scroll"].inputs["Location"].default_value = (0, (1 - s_ratio) * (1 - 0.92 * sk), 0)
    nt["scroll"].inputs["Location"].keyframe_insert("default_value", frame=fr)
    nt["m1"].inputs[0].default_value = smooth(prog(t, (B["fold"][0] + 0.3, B["fold"][1]))); nt["m1"].inputs[0].keyframe_insert("default_value", frame=fr)
    nt["m2"].inputs[0].default_value = smooth(prog(t, B["offer"])); nt["m2"].inputs[0].keyframe_insert("default_value", frame=fr)
    nt["flare"].inputs[0].default_value = smooth(prog(t, B["flare"])) ** 2; nt["flare"].inputs[0].keyframe_insert("default_value", frame=fr)
    p = scr_m.node_tree.nodes["Principled BSDF"]; p.inputs["Emission Strength"].default_value = 1.35 + 18 * smooth(prog(t, B["flare"])) ** 2
    p.inputs["Emission Strength"].keyframe_insert("default_value", frame=fr)
    # columns: slide in from depth at one shared speed, then fold down into the phone
    fold = smooth(prog(t, B["fold"]))
    for i, (g, fade, gm) in enumerate(cols):
        k = out_expo(prog(t, (B["cols"][0] + i * 0.18, B["cols"][1] + i * 0.18)))
        start = Vector((COLX[i], COLY + 1.6, COLZ + 0.05)); end = Vector((COLX[i], COLY, COLZ))
        pos = lv(start, end, k); scl = 1.0
        if fold > 0:
            pos = lv(pos, loc + Vector((0, 0.005, 0.02)), fold); scl = lerp(1.0, 0.12, fold)
        vis = 1.0 if (k > 0.001 and fold < 0.98) else 0.0
        g.location = pos; g.scale = (scl * vis + 1e-4,) * 3; g.keyframe_insert("location", frame=fr); g.keyframe_insert("scale", frame=fr)
    # the enquiry tile: lifts off the screen, slots into Lead, moves to Proposal, then Won
    lift = smooth(prog(t, B["lift"]))
    on_screen = loc + Vector((0, 0.035, 0.006)); hover = Vector((0.0, -0.06, 0.15))
    slot_lead = Vector((COLX[0], COLY - 0.012, 0.188)); slot_prop = Vector((COLX[1], COLY - 0.012, 0.125)); slot_won = Vector((COLX[2], COLY - 0.012, 0.156))
    pos = lv(on_screen, hover, lift); rx = lerp(-math.pi / 2, 0.0, lift); scl = lerp(0.62, 1.0, lift)
    s1 = smooth(prog(t, B["slot"])); pos = lv(pos, slot_lead, s1)
    a1 = smooth(prog(t, B["to_prop"])); a2 = smooth(prog(t, B["to_won"]))
    if a1 > 0: pos = lv(slot_lead, slot_prop, a1) + Vector((0, -0.03 * math.sin(math.pi * a1), 0))
    if a2 > 0: pos = lv(slot_prop, slot_won, a2) + Vector((0, -0.03 * math.sin(math.pi * a2), 0))
    if fold > 0: pos = lv(pos, loc + Vector((0, 0.005, 0.02)), fold); scl *= lerp(1.0, 0.12, fold)
    vis = 1.0 if (t >= B["lift"][0] - 0.02 and fold < 0.98) else 0.0
    deal.location = pos; deal.rotation_euler = (rx, 0, 0); deal.scale = (scl * vis + 1e-4,) * 3
    deal.keyframe_insert("location", frame=fr); deal.keyframe_insert("rotation_euler", frame=fr); deal.keyframe_insert("scale", frame=fr)
    wv = smooth(prog(t, (B["won_glow"] - 0.2, B["won_glow"] + 0.2)))
    dealw.scale = (max(wv, 1e-4),) * 3; dealw.keyframe_insert("scale", frame=fr)
    won_glow.energy = 1.6 * wv * (1 - fold); won_glow.keyframe_insert("energy", frame=fr)
    # camera
    pos, tgt, fs = cam_pose(t)
    cam.location = pos; cam.rotation_euler = (tgt - pos).to_track_quat("-Z", "Y").to_euler()
    cam.keyframe_insert("location", frame=fr); cam.keyframe_insert("rotation_euler", frame=fr)
    cam_d.dof.focus_distance = (tgt - pos).length; cam_d.dof.aperture_fstop = fs
    cam_d.dof.keyframe_insert("focus_distance", frame=fr); cam_d.dof.keyframe_insert("aperture_fstop", frame=fr)

def main():
    out, width, samples, f0, f1 = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), int(sys.argv[5])
    step = int(sys.argv[6]) if len(sys.argv) > 6 else 1
    for f in range(max(0, f0 - 2), min(sc.frame_end, f1 + 2) + 1):  # keys around the range so motion blur sees the motion
        apply(f / FPS)
    sc.render.resolution_x = width; sc.render.resolution_y = int(round(width * 16 / 9 / 2) * 2); sc.render.resolution_percentage = 100
    sc.cycles.samples = samples; sc.render.image_settings.file_format = "PNG"
    os.makedirs(out, exist_ok=True)
    for f in range(f0, f1 + 1, step):
        path = os.path.join(out, f"{f:05d}.png")
        if os.path.exists(path): continue  # a stopped render picks up where it left off
        sc.frame_set(f); sc.render.filepath = path; bpy.ops.render.render(write_still=True)
        print(f"frame {f}", flush=True)

if __name__ == "__main__":
    main()
