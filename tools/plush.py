"""Model and pose the Kite companions in Blender 5.2. Run in background with --factory-startup."""

import os
import sys
from math import copysign, cos, exp, pi, radians, sin
from pathlib import Path

import bpy
from mathutils import Vector

args = sys.argv[sys.argv.index("--") + 1 :]
folder = Path(args[0]).resolve()
folder.mkdir(exist_ok=True, parents=True)
quality = int(args[1])
names = args[2].split(",")
poses = args[3].split(",")
samples = int(args[4])
palette = {
    "Kite": ("2299ff", "e6f0ff", "ffbd13", "ff9da4"),
    "Mochi": ("fb9dc5", "fffcf5", "b483f3", "ff868f"),
    "Maple": ("fa7930", "fff3de", "2cb9b7", "b73f3e"),
    "Bean": ("53d7a6", "f2fff2", "ffe277", "e8f77a"),
    "Pip": ("8787f6", "f6f8ff", "ffac31", "ffc63f"),
    "Biscuit": ("ffc471", "fff3d8", "ec6153", "934735"),
}
S = bpy.context.scene
S.render.engine = "CYCLES"
S.cycles.samples = samples
S.cycles.use_adaptive_sampling = True
S.cycles.use_denoising = True
S.cycles.max_bounces = 3
S.cycles.diffuse_bounces = 2
S.cycles.glossy_bounces = 2
S.cycles.transparent_max_bounces = 4
try:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "OPTIX"
    prefs.refresh_devices()
    for dev in prefs.devices:
        dev.use = dev.type == "OPTIX"
    if any(d.use for d in prefs.devices):
        S.cycles.device = "GPU"
except Exception as e:
    print("GPU unavailable", e)
S.render.resolution_x = S.render.resolution_y = quality
S.render.resolution_percentage = 100
S.render.use_persistent_data = True
S.render.film_transparent = True
S.render.image_settings.file_format = "PNG"
S.render.image_settings.color_mode = "RGBA"
S.render.image_settings.compression = 25
S.view_settings.view_transform = "Khronos PBR Neutral"
S.world.use_nodes = True
env = S.world.node_tree.nodes.get("Background")
env.inputs[0].default_value = (0.78, 0.86, 1.0, 1)
env.inputs[1].default_value = 0.325


def srgb(rgb):
    return tuple(((int(rgb[i : i + 2], 16) / 255 + 0.055) / 1.055) ** 2.4 for i in (0, 2, 4))


def mix(a, b, t):
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def smooth(x):
    q = max(0, min(1, x))
    return q * q * (3 - 2 * q)


def material(name, color, fuzz=False, shine=False, lit=0, attribute=False):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    tree = mat.node_tree
    shader = tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = (*srgb(color), 1)
    if attribute:
        attr = tree.nodes.new("ShaderNodeVertexColor")
        attr.layer_name = "coat"
        tree.links.new(attr.outputs["Color"], shader.inputs["Base Color"])
    shader.inputs["Roughness"].default_value = 0.23 if shine else 0.69
    shader.inputs["Specular IOR Level"].default_value = 0.20 if shine else 0.18
    if fuzz:
        shader.inputs["Sheen Weight"].default_value = 0.19
        shader.inputs["Sheen Roughness"].default_value = 0.48
        shader.inputs["Sheen Tint"].default_value = (*mix(srgb(color), (1, 1, 1), 0.37), 1)
        tex = tree.nodes.new("ShaderNodeTexNoise")
        tex.inputs["Scale"].default_value = 176.0
        tex.inputs["Detail"].default_value = 2
        tex.inputs["Roughness"].default_value = 0.66
        bump = tree.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.34
        bump.inputs["Distance"].default_value = 0.009
        tree.links.new(tex.outputs["Fac"], bump.inputs["Height"])
        tree.links.new(bump.outputs["Normal"], shader.inputs["Normal"])
        # Blend the fine directionless pile into the base color as well as its normals.
        mixnode = tree.nodes.new("ShaderNodeMixRGB")
        mixnode.blend_type = "MULTIPLY"
        mixnode.inputs[0].default_value = 0.16
        if attribute:
            tree.links.new(attr.outputs["Color"], mixnode.inputs[1])
        else:
            mixnode.inputs[1].default_value = (*srgb(color), 1.0)
        contrast = tree.nodes.new("ShaderNodeMapRange")
        contrast.inputs[1].default_value = 0.34
        contrast.inputs[2].default_value = 0.66
        contrast.inputs[3].default_value = 0.42
        contrast.inputs[4].default_value = 1.48
        tree.links.new(tex.outputs[0], contrast.inputs[0])
        tree.links.new(contrast.outputs[0], mixnode.inputs[2])
        tree.links.new(mixnode.outputs[0], shader.inputs["Base Color"])
    if lit:
        shader.inputs["Emission Color"].default_value = (*srgb(color), 1.0)
        shader.inputs["Emission Strength"].default_value = lit
    return mat


def empty(name, parent=None, xyz=(0, 0, 0)):
    obj = bpy.data.objects.new(name, None)
    S.collection.objects.link(obj)
    obj.parent = parent
    obj.location = xyz
    return obj


def mesh(name, parent, xyz, mat, vtx, faces, colors=None):
    m = bpy.data.meshes.new(name)
    m.from_pydata(vtx, [], faces)
    m.update()
    m.materials.append(mat)
    if colors:
        cv = m.color_attributes.new(name="coat", type="FLOAT_COLOR", domain="POINT")
        cv.data.foreach_set("color", colors)
    for p in m.polygons:
        p.use_smooth = True
    obj = bpy.data.objects.new(name, m)
    S.collection.objects.link(obj)
    obj.parent = parent
    obj.location = xyz
    return obj


def sp(a, power):
    return copysign(abs(a) ** power, a)


def ball(parent, name, xyz, size, mat, power=1.0, deform=None, paint=None, rot=0, steps=40):
    vtx = []
    faces = []
    colors = []
    n = 2 * steps
    for j in range(steps + 1):
        lat = pi * (j / steps - 0.5)
        z = sp(sin(lat), power)
        r = sp(cos(lat), power)
        for i in range(n):
            lon = 2 * pi * i / n
            x = r * sp(sin(lon), power)
            y = -r * sp(cos(lon), power)
            if paint:
                colors.extend((*paint(x, y, z), 1.0))
            if deform:
                x, y, z1 = deform(x, y, z)
            else:
                z1 = z
            vtx.append((x * size[0], y * size[1], z1 * size[2]))
            if j > 0:
                q = j * n + i
                b = j * n + (i + 1) % n
                faces.append((q - n, b - n, b, q))
    obj = mesh(name, parent, xyz, mat, vtx, faces, colors)
    obj.rotation_euler.y = radians(rot)
    return obj


def cord(parent, name, coords, r, mat):
    line = bpy.data.curves.new(name, "CURVE")
    line.dimensions = "3D"
    line.resolution_u = 12
    line.bevel_depth = r
    line.bevel_resolution = 5
    spline = line.splines.new("BEZIER")
    spline.bezier_points.add(len(coords) - 1)
    for pt, co in zip(spline.bezier_points, coords):
        pt.co = co
        pt.handle_left_type = "AUTO"
        pt.handle_right_type = "AUTO"
    obj = bpy.data.objects.new(name, line)
    obj.parent = parent
    S.collection.objects.link(obj)
    line.materials.append(mat)
    return obj


def light(xyz, power, siz, color):
    bpy.ops.object.light_add(type="AREA", location=xyz)
    obj = bpy.context.object
    obj.data.energy = power
    obj.data.shape = "DISK"
    obj.data.size = siz
    obj.data.color = color
    obj.rotation_euler = (Vector((0, 0, 1.6)) - obj.location).to_track_quat("-Z", "Y").to_euler()


def start(name):
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    for data in (bpy.data.meshes, bpy.data.curves, bpy.data.materials):
        for item in list(data):
            if not item.users:
                data.remove(item)
    bpy.ops.object.camera_add(location=(0, -10, 1.82), rotation=(pi / 2, 0, 0))
    cam = bpy.context.object
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = 4.47 if name == "Mochi" else 4.41
    S.camera = cam
    light((-3, -4, 6.8), 358, 3.8, (1, 0.91, 0.84))
    light((4, -4, 3.8), 91, 3.6, (0.84, 0.91, 1))
    light((0.4, -4, -1), 62, 3.0, (1, 0.76, 0.83))
    light((1, 2, 5.8), 470, 2.8, (0.70, 0.90, 1))
    light((-3, 2, 2.2), 179, 3.0, (0.7, 0.85, 1))


def build(name):
    start(name)
    c, white, ac, ear = palette[name]
    fur = material("Plush", c, True)
    base = material("Airbrushed fleece", c, True, attribute=True)

    accent = material("Accent", ac, True)
    inner = material("Inner", ear, True)
    dark = material("Ink", "101937", False, True)
    gloss = material("Catchlight", "ffffff", lit=0.55)
    mouth = material("Smile", "71172c")
    lip = material("Tongue", "ff576d")
    button = material("Nose", "452339")
    soft = material("Paw pad", "fff0ed", True)
    cheek = srgb("ff9890")
    f = srgb(c)
    w = srgb(white)
    rig = empty("Rig", xyz=(0, 0, 1.62))
    body = empty("Belly", rig)
    head = empty("Head", rig, (0, -0.02, 0.62))
    cat = name == "Kite"

    def face(x, y, z):
        u = abs(x)
        top = 0.67 - 0.275 * exp(-u * u / 0.038) - 0.17 * u * u
        if name == "Maple":
            top = 0.10 + 0.38 * u
        if name == "Biscuit":
            top = 0.30 - 0.31 * exp(-u * u / 0.08)
        if name == "Bean":
            top = 0.29 + 0.13 * u
        if name == "Pip":
            top = 0.61 - 0.39 * exp(-u * u / 0.045)
        edge = ((u / 0.808) ** 2 + ((z + 0.12) / 0.837) ** 2) ** 0.5
        region = smooth((top - z) * 38 + 0.45) * smooth((1 - edge) * 35 + 0.4) * smooth(-y * 3)
        color = mix(f, w, region)
        blush = exp(-(((u - 0.54) / 0.146) ** 2) - ((z + 0.31) / 0.113) ** 2) * smooth(-y * 3)
        return mix(color, cheek, blush * 0.93)

    def belly(x, y, z):
        width = 0.66
        edge = (abs(x / width) ** 2.2 + abs((z + 0.16) / 0.67) ** 2.25) ** (1 / 2.2)
        if cat:
            edge += 0.20 * exp(-((x / 0.145) ** 2)) * max(z, 0) * 4 + 0.23 * abs(x) * max(0, -z) * 2.0
        return mix(f, w, smooth((1 - edge) * 28 + 0.5) * smooth(-y * 3))

    ball(body, "Body", (0, 0, -0.47), (0.901, 0.676, 0.742), base, 0.92, paint=belly, steps=125)
    ball(head, "Head", (0, 0, 0), (1.254, 0.89, 0.89), base, 0.88, paint=face, steps=155)
    ears = []
    eyes = []
    paws = []
    feet = []
    for d in [-1, 1]:
        if cat:

            def wing(x, y, z):
                u = (x + 1) * 0.5
                return (x * d, y * (1 - 0.46 * u), z * (1.24 - 0.91 * u) - 0.25 * u)

            def wingcolor(x, y, z):
                return mix(
                    f,
                    mix(w, f, 0.21),
                    smooth((0.06 - z - 0.1 * x) * 16)
                    * smooth((0.82 - abs(x)) * 22)
                    * smooth((z + 0.77) * 15)
                    * smooth(-y * 3),
                )

            ball(
                head,
                "Cloud wing",
                (d * 1.13, 0.28, -0.19),
                (0.86, 0.41, 0.654),
                base,
                0.805,
                deform=lambda x, y, z: wing(x * d, y, z),
                paint=lambda x, y, z: wingcolor(x * d, y, z),
                steps=74,
            )
        anchor = empty("Ear joint", head, (0.66 * d, 0, 0.5))
        ears.append((d, anchor))
        if name in ("Kite", "Maple"):

            def ear_paint(x, y, z):
                e = abs(x / 0.63) ** 2 + abs((z - 0.09) / 0.63) ** 2
                return mix(f, srgb(ear), smooth((1.0 - e) * 7) * smooth(-y * 4))

            def tip(x, y, z):
                return (x * (1 - 0.41 * z), y * (1 - 0.15 * z), z)

            ball(
                anchor,
                "Ear",
                (0, 0.035, 0.16),
                (0.382, 0.277, 0.49 if cat else 0.59),
                base,
                0.8,
                tip,
                ear_paint,
                steps=72,
            )
        if name == "Mochi":
            ball(anchor, "Bunny ear", (-d * 0.055, 0.11, 0.36), (0.288, 0.255, 0.73), fur)
            ball(anchor, "Bunny lining", (-d * 0.055, -0.109, 0.41), (0.176, 0.064, 0.548), inner)
        if name == "Biscuit":
            ball(
                anchor,
                "Floppy ear",
                (d * 0.36, -0.21, -0.32),
                (0.39, 0.4, 0.709),
                inner,
                0.91,
                rot=-21 * d,
            )
        if name == "Bean":
            ball(anchor, "Frog bump", (0, -0.01, 0.13), (0.414, 0.346, 0.398), fur)
        foot = empty("Foot", rig, (0.465 * d, 0, -1.061))
        feet.append((d, foot))
        ball(
            foot,
            "Toe",
            (0, -0.04, -0.10),
            (0.211, 0.236, 0.204),
            accent if name == "Pip" else fur,
            rot=-17 * d,
        )
        pivot = empty("Arm joint", rig, (0.52 * d, -0.18, -0.38 if d > 0 else -0.20))
        paws.append((d, pivot))

        def flipper(x, y, z):
            return (x * (1 - 0.16 * z) - 0.104 * d * z * z, y * (1 - 0.12 * z) + 0.51 * z, z)

        ball(pivot, "Arm", (0, -0.185, -0.349), (0.267, 0.26, 0.51), fur, 0.98, deform=flipper, steps=60)
        if d > 0 and name != "Pip":
            ball(pivot, "Pad", (-0.015, -0.521, -0.562), (0.089, 0.027, 0.076), soft)
            for i in (-1, 0, 1):
                ball(
                    pivot,
                    "Toe bean",
                    (i * 0.112 + 0.024, -0.49, -0.697 + 0.024 * i * i),
                    (0.043, 0.025, 0.046),
                    soft,
                )
        eye = empty("Eye joint", head, (d * 0.496, -0.824, -0.078))
        eye.rotation_euler.z = d * 0.17
        eyes.append((d, eye))
        ball(eye, "Eye", (0, 0, 0), (0.173, 0.080, 0.219), dark, steps=48)
        ball(eye, "Light", (0.04, -0.086, 0.092), (0.049, 0.014, 0.047), gloss, steps=20)
        ball(eye, "Spark", (0.096, -0.075, -0.007), (0.019, 0.011, 0.02), gloss, steps=18)
    if name == "Bean":
        cord(head, "Stem", [(0, 0.12, 0.82), (0.04, 0.12, 1.09), (0.22, 0.12, 1.22)], 0.048, fur)
        ball(head, "Bud", (0.287, 0.11, 1.24), (0.257, 0.158, 0.15), inner, rot=-25)
        ball(head, "Bud", (-0.118, 0.11, 1.1), (0.21, 0.13, 0.137), inner, rot=25)
    if name == "Pip":
        for i in (0, 1):
            ball(head, "Tuft", (-0.07 + i * 0.2, 0.08, 0.87), (0.17, 0.16, 0.25 - 0.06 * i), fur, rot=-37)
    if name in ("Maple", "Biscuit"):
        ball(head, "Nose", (0, -0.894, -0.152), (0.086, 0.048, 0.058), button, steps=24)
    smile = empty("Mouth", head, (0, -0.874, -0.22 if cat or name in ("Bean", "Mochi") else -0.265))

    def curve(x, y, z):
        return (x, y + (1 - z * z) * 0.15 + x * x * 0.7, z * (1 - 0.45 * x * x) + 1.18 * x * x)

    ball(smile, "Smile", (0, -0.032, -0.1), (0.192, 0.035, 0.119), mouth, 0.93, curve, steps=48)
    ball(smile, "Pink tongue", (0, -0.062, -0.154), (0.109, 0.015, 0.049), lip, steps=36)
    if name == "Pip":
        ball(smile, "Beak", (0, 0.018, -0.06), (0.21, 0.065, 0.16), accent)
    tail = empty("Tail", rig, (0.61, 0.12, -0.83))
    if name in ("Kite", "Mochi", "Pip"):
        cord(
            tail,
            "Kite string",
            [(0, 0, 0), (0.47, 0, -0.19), (0.91, 0, -0.12), (1.09, 0, 0.34)],
            0.067,
            fur,
        )
        bow = empty("Bow", tail, (1.09, 0, 0.34))
        for d in (-1, 1):
            ball(
                bow,
                "Loop",
                (d * 0.165, 0, 0.02),
                (0.162, 0.10, 0.14),
                accent,
                0.73,
                lambda x, y, z: (x, y, z * (1 + 0.35 * x * d)),
                rot=-12 * d,
            )
            ball(
                bow, "Ribbon", (d * 0.133, 0.04, -0.152), (0.071, 0.043, 0.177), accent, 0.53, rot=-d * 31
            )
        ball(bow, "Knot", (0, -0.063, 0), (0.074, 0.083, 0.092), accent, 0.76)
    elif name in ("Maple", "Biscuit"):
        ball(
            tail,
            "Brush",
            (0.50, 0.21, 0.15),
            (0.32, 0.341, 0.728),
            base,
            0.9,
            paint=lambda x, y, z: mix(f, w, smooth((z - 0.45) * 25)),
            rot=48,
        )
    return rig, head, ears, eyes, paws, feet, smile, tail


def pose(name, parts, key):
    rig, head, ears, eyes, paws, feet, smile, tail = parts
    action, _, num = key.partition("-")
    cycle = 2 * pi * int(num or 0) / 12
    idle = action == "idle"
    sleep = action == "pause"
    think = action == "think"
    hear = action == "listen"
    speak = action == "speak"
    rig.rotation_euler.y = radians(-4 + sin(cycle) * 2.0)
    head.rotation_euler.y = radians(-6 + 2 * cos(cycle) + (8 if sleep else -4 if hear else 0))
    head.rotation_euler.x = radians(7 if sleep else -2 * cos(cycle))
    tail.rotation_euler.y = radians(7 * sin(cycle) - 3)
    for d, ear in ears:
        ear.rotation_euler.y = radians(
            d * ((15 if name == "Mochi" else 7) + (7 if hear else 0) + 4 * sin(cycle))
        )
    for d, eye in eyes:
        eye.scale.z = 0.08 if sleep or (idle and num == "8") else 1.0
        eye.location.z = -0.075 + (0.039 if think else 0)
        for child in eye.children:
            child.hide_render = eye.scale.z < 0.1 and child.name.startswith(("Light", "Spark"))
    for d, paw in paws:
        angle = 18 if sleep else (138 if d > 0 else 54)
        if hear and d > 0:
            angle = 149
        if think:
            angle = 17 if d < 0 else 158
        paw.rotation_euler.y = radians(-d * (angle + sin(cycle) * (11 if d > 0 else 6)))
        paw.rotation_euler.x = radians((-5 if d > 0 else -7))
        paw.location.y = -0.409 if d > 0 else -0.318
    for d, foot in feet:
        foot.rotation_euler.x = radians(d * 15 * sin(cycle))
    smile.scale.z = (
        0.13 if sleep or think else (0.39 if hear else 0.74 + 0.42 * cos(cycle) if speak else 0.97)
    )
    smile.scale.x = 0.62 if think else 1.0
    rig.location.z = 1.61 + sin(cycle) * 0.045


for name in names:
    parts = build(name)
    for key in poses:
        pose(name, parts, key)
        S.render.filepath = str(folder / f"{name}-{key}.png")
        bpy.ops.render.render(write_still=True)
    if os.environ.get("KITE_BLEND"):
        bpy.ops.wm.save_as_mainfile(filepath=str(folder / f"{name}.blend"))
