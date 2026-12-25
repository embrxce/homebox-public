"""Части тела для планеты, вылепленные в Blender: челюсть, шип, лист, парус, усик, глаз. Пишет models.js.

  pip install bpy numpy && python3 models.py        нужен один раз на машине разработчика, на homebox Blender не ставится

Оси: x наружу от тела, y вверх, z вбок, основание в нуле, длина около единицы. У каждой вершины есть затенение (ambient occlusion),
посчитанное лучами. У каждой модели два размера: для ближних и для дальних.
"""
import base64, json, math
from pathlib import Path

import bpy
import bmesh  # только после bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree


def clean():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def mesh(verts, faces, name="m"):
    m = bpy.data.meshes.new(name)
    m.from_pydata(verts, [], faces)
    o = bpy.data.objects.new(name, m)
    bpy.context.collection.objects.link(o)
    return o


def tube(path, radius, sides=12, flat=1.0):
    """Трубка вдоль линии: path(t) -> точка, radius(t) -> толщина. flat сплющивает поперёк z."""
    n, verts, faces = 28, [], []
    for i in range(n + 1):
        t = i / n
        p, d = Vector(path(t)), (Vector(path(min(1, t + .01))) - Vector(path(max(0, t - .01)))).normalized()
        side = Vector((0, 0, 1))
        side = (side - d * side.dot(d)).normalized()
        up = d.cross(side)
        for j in range(sides):
            a = math.tau * j / sides
            verts.append(p + (up * math.cos(a) + side * math.sin(a) * flat) * radius(t))
    for i in range(n):
        for j in range(sides):
            a, b = i * sides + j, i * sides + (j + 1) % sides
            faces.append((a, b, b + sides, a + sides))
    faces += [tuple(range(sides))[::-1], tuple(n * sides + j for j in range(sides))]
    return mesh(verts, faces)


def apply(o, kind, **kw):
    m = o.modifiers.new(kind, kind)
    for k, v in kw.items():
        setattr(m, k, v)
    bpy.context.view_layer.objects.active = o
    o.select_set(True)
    bpy.ops.object.modifier_apply(modifier=m.name)
    return o


def weld(parts, voxel):
    """Склеить куски в одно тело: воксели, потом сглаживание. Так зубы вырастают из челюсти, а не воткнуты в неё."""
    bpy.ops.object.select_all(action="DESELECT")
    for o in parts:
        o.select_set(True)
    bpy.context.view_layer.objects.active = parts[0]
    bpy.ops.object.join()
    o = bpy.context.view_layer.objects.active
    apply(o, "REMESH", mode="VOXEL", voxel_size=voxel)
    return apply(o, "SMOOTH", factor=.5, iterations=3)


def jaw():
    path = lambda t: (1.22 * t, .16 * math.sin(3.1 * t) - .05 * t, .55 * math.sin(2.7 * t) - .30 * t)
    body = tube(path, lambda t: .17 * (1 - t) ** .75 * (1 + .25 * math.exp(-((t - .12) / .1) ** 2)) + .012, flat=.72)
    teeth = []
    for k in range(5):
        t = .34 + k * .12
        p, d = Vector(path(t)), (Vector(path(t + .02)) - Vector(path(t))).normalized()
        inward = Vector((d.z, 0, -d.x)).normalized()
        size = .19 - k * .024
        teeth.append(tube(lambda q, p=p, i=inward, d=d, s=size: p + i * q * s + d * q * q * s * .5, lambda q, s=size: s * .34 * (1 - q) + .006, 8))
    return weld([body] + teeth, .017)


def spike():
    return tube(lambda t: (t, .10 * t * t, 0), lambda t: .15 * (1 - t) ** 1.25 + .05 * math.exp(-t * 16) + .004)


def leaf():
    n, m, verts, faces = 30, 14, [], []
    for i in range(n + 1):
        t = i / n
        wide = .34 * math.sin(math.pi * t ** .72) ** .9 * (1 + .07 * math.sin(t * 40)) + .022
        for j in range(m + 1):
            s = j / m * 2 - 1
            vein = .022 * max(0, math.cos((t * 9 - abs(s) * 1.6) * math.pi)) ** 6 * (1 - abs(s))
            y = .62 * math.sin(2.1 * t) + .13 * abs(s) ** 1.4 * math.sin(math.pi * t) - .05 * math.exp(-(s * 7) ** 2) + vein + .025 * math.sin(t * 26) * abs(s) ** 3
            verts.append((t * 1.12, y, s * wide))
    for i in range(n):
        for j in range(m):
            a = i * (m + 1) + j
            faces.append((a, a + 1, a + m + 2, a + m + 1))
    return apply(mesh(verts, faces), "SOLIDIFY", thickness=.022, offset=0)


def sail():
    """Плавник: перепонка на шести лучах, край провисает между ними."""
    n, m, verts, faces = 40, 16, [], []
    for i in range(n + 1):
        u = i / n
        ray = abs(math.cos(u * 5 * math.pi)) ** 5
        a, high = math.radians(150 - 105 * u), (.62 + .5 * math.sin(math.pi * (u * .8 + .1))) * (.86 + .14 * ray)
        for j in range(m + 1):
            r = j / m
            verts.append((.22 * (1 - u) + math.cos(a) * high * r * -.62, math.sin(a) * high * r * 1.25, .035 * math.sin(u * 5 * math.pi) * r + .012 * math.sin(r * 9)))
    for i in range(n):
        for j in range(m):
            a = i * (m + 1) + j
            faces.append((a, a + 1, a + m + 2, a + m + 1))
    web = apply(mesh(verts, faces), "SOLIDIFY", thickness=.028, offset=0)
    rays = []
    for k in range(6):
        i = round(k / 5 * n)
        tip = Vector(verts[i * (m + 1) + m])
        root = Vector(verts[i * (m + 1)])
        rays.append(tube(lambda t, a=root, b=tip: a.lerp(b * 1.05, t), lambda t: .036 * (1 - .75 * t), 8))
    return weld([web] + rays, .02)


def feeler():
    return tube(lambda t: (.62 * t * t, 1.45 * t, 0), lambda t: .032 * (1 - .35 * t) + .125 * math.exp(-((t - .93) / .055) ** 2) + .05 * math.exp(-t * 14))


def eye():
    """Глаз под веком. Зрачок рисует шейдер: он лежит вокруг оси x."""
    bpy.ops.mesh.primitive_uv_sphere_add(segments=20, ring_count=14, radius=.5, rotation=(0, math.pi / 2, 0))
    ball = bpy.context.object
    bpy.ops.object.transform_apply(rotation=True)
    return ball


def low(o, faces):
    c = o.copy()
    c.data = o.data.copy()
    bpy.context.collection.objects.link(c)
    bpy.ops.object.select_all(action="DESELECT")
    b = bmesh.new()
    b.from_mesh(c.data)
    bmesh.ops.recalc_face_normals(b, faces=b.faces)
    b.to_mesh(c.data)
    b.free()
    apply(c, "TRIANGULATE")
    if len(c.data.polygons) > faces:
        apply(c, "DECIMATE", ratio=faces / len(c.data.polygons))
        apply(c, "TRIANGULATE")
    return c


def shade(o, source):
    """Вершины, нормали и затенение: 96 лучей из каждой вершины по полусфере подробной модели."""
    rng = np.random.default_rng(1)
    dirs = rng.normal(size=(96, 3))
    dirs /= np.linalg.norm(dirs, axis=1)[:, None]
    tree = BVHTree.FromObject(source, bpy.context.evaluated_depsgraph_get())
    out = []
    for v in o.data.vertices:
        n = v.normal
        seen = total = 0
        for d in dirs:
            k = d[0] * n.x + d[1] * n.y + d[2] * n.z
            if k <= .05:
                continue
            total += k
            if tree.ray_cast(v.co + n * .012, Vector(d), .6)[0] is None:
                seen += k
        out.append((*v.co, *n, seen / total if total else 1))
    return np.array(out), [tuple(p.vertices) for p in o.data.polygons]


BUDGET = {"jaw": (420, 60), "spike": (56, 12), "leaf": (420, 40), "sail": (420, 40), "feeler": (240, 30), "eye": (180, 28)}


def main():
    pack = {}
    for name, sizes in BUDGET.items():
        pack[name] = []
        for faces in sizes:
            clean()
            source = globals()[name]()
            bpy.context.view_layer.update()
            v, f = shade(low(source, faces), source)
            ints = np.concatenate([np.round(v[:, :3] * 8000), np.round(v[:, 3:] * 8000)], 1).astype("<i2")
            pack[name].append([base64.b64encode(ints.tobytes()).decode(), base64.b64encode(np.array(f, "<u2").tobytes()).decode()])
            print(name, len(v), "вершин", len(f), "треугольников")
    text = "// Сделано в Blender скриптом models.py, руками не править. Модель: [вершины, треугольники], подробная и простая.\nexport const MODELS = " + json.dumps(pack) + "\n"
    Path(__file__).with_name("models.js").write_text(text)
    print(len(text) // 1024, "КБ")


if __name__ == "__main__":
    main()
