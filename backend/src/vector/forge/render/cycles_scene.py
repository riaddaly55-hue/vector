"""Offline studio render with Blender Cycles (Directive #5 item D).

Runs ONLY inside the separate Blender Python (bpy 5.x, Python 3.13), started by
`vector.forge.render.blender` as ``python -I cycles_scene.py <job.json>``; it imports nothing from
vector. The job file names the GLB to load, the output paths and the settings; every number is
bounded again here.

Scene: the GLB parts get Principled BSDF materials from the shared preset table
(presets.json, the same values as the real-time viewer), a dark seamless cyclorama, a large
soft key light, a fill, two rim lights for edge highlights, a warm dim world, filmic-style
AgX view transform, optional depth of field, and CPU Cycles with the OpenImageDenoise denoiser.
A turntable renders N frames while the model turns once; frames are written as PNG and the
caller encodes them.
"""

from __future__ import annotations

import json
import math
import sys
import time
from pathlib import Path
from typing import Any

import bpy  # type: ignore[import-not-found]
from mathutils import Vector  # type: ignore[import-not-found]

HDRI = 0.15  # how much of the light comes from the picture of the studio


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(v)))


def _hex(c: str) -> tuple[float, float, float, float]:
    c = c.lstrip("#")
    srgb = [int(c[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in srgb]
    return (lin[0], lin[1], lin[2], 1.0)


def _material(name: str, p: dict[str, Any]) -> bpy.types.Material:
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = _hex(p["color"])
    bsdf.inputs["Metallic"].default_value = p.get("metalness", 0.0)
    bsdf.inputs["Roughness"].default_value = max(0.04, p.get("roughness", 0.5))
    if p.get("clearcoat"):
        bsdf.inputs["Coat Weight"].default_value = p["clearcoat"]
        bsdf.inputs["Coat Roughness"].default_value = p.get("clearcoatRoughness", 0.05)
    if p.get("sheen"):
        bsdf.inputs["Sheen Weight"].default_value = p["sheen"]
    if p.get("transmission"):
        bsdf.inputs["Transmission Weight"].default_value = p["transmission"]
        bsdf.inputs["IOR"].default_value = p.get("ior", 1.5)
    if p.get("emissive"):
        bsdf.inputs["Emission Color"].default_value = _hex(p["emissive"])
        bsdf.inputs["Emission Strength"].default_value = 2.5 * p.get("emissiveIntensity", 1.0)
    return m


def _area(
    name: str,
    loc: Vector,
    target: Vector,
    size: float,
    energy: float,
    color: tuple[float, float, float],
) -> None:
    light = bpy.data.lights.new(name, "AREA")
    light.shape = "RECTANGLE"
    light.size, light.size_y = size, size * 0.6
    light.energy = energy
    light.color = color
    obj = bpy.data.objects.new(name, light)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = loc
    obj.rotation_euler = (target - loc).to_track_quat("-Z", "Y").to_euler()


def main(job_path: str) -> None:
    job = json.loads(Path(job_path).read_text())
    presets = json.loads((Path(__file__).parent / "presets.json").read_text())
    width = int(_clamp(job.get("width", 1920), 160, 3840))
    height = int(_clamp(job.get("height", 1080), 120, 2160))
    samples = int(_clamp(job.get("samples", 96), 4, 1024))
    frames = int(_clamp(job.get("frames", 0), 0, 600))
    az = math.radians(_clamp(job.get("azimuth", 35), -360, 360))
    el = math.radians(_clamp(job.get("elevation", 18), -10, 85))
    dist_f = _clamp(job.get("distance", 1.0), 0.5, 4.0)
    dof = bool(job.get("dof", True))
    threads = int(_clamp(job.get("threads", 0), 0, 64))

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    bpy.ops.import_scene.gltf(filepath=job["glb"])
    meshes = [o for o in scene.objects if o.type == "MESH"]
    if not meshes:
        raise SystemExit("no meshes in the GLB")

    # glTF is Y-up in metres-as-units; our GLBs are millimetres, Z-up. The importer converts the
    # axes; scale the model to metres so lights and depth of field behave physically.
    root = bpy.data.objects.new("model", None)
    scene.collection.objects.link(root)
    for o in scene.objects:
        if o.parent is None and o is not root:
            o.parent = root
    # the importer turns glTF Y-up into Blender Z-up; our files are already Z-up, so undo that
    root.rotation_euler = (-math.pi / 2, 0, 0)
    root.scale = (0.001, 0.001, 0.001)
    bpy.context.view_layer.update()

    cache: dict[str, bpy.types.Material] = {}
    for o in meshes:
        key = str(o.get("material") or (o.data.get("material") if o.data else "") or "")
        if key not in presets:
            key = "aluminum_brushed"
        if key not in cache:
            cache[key] = _material(key, presets[key])
        o.data.materials.clear()
        o.data.materials.append(cache[key])
        for poly in o.data.polygons:
            poly.use_smooth = True  # the GLB carries per-face normals: crisp where it should be

    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    for o in meshes:
        for c in o.bound_box:
            w = o.matrix_world @ Vector(c)
            lo = Vector(map(min, lo, w))
            hi = Vector(map(max, hi, w))
    centre = (lo + hi) / 2
    radius = max((hi - lo).length / 2, 0.01)
    # sit the model on the floor at the origin
    root.location = Vector((-centre.x, -centre.y, -lo.z))
    bpy.context.view_layer.update()
    target = Vector((0, 0, (hi.z - lo.z) * 0.5))

    # seamless cyclorama: a floor that curves up into a back wall
    bpy.ops.mesh.primitive_plane_add(size=radius * 30, location=(0, 0, 0))
    floor = bpy.context.active_object
    floor.name = "cyclorama"
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.subdivide(number_cuts=24)
    bpy.ops.object.mode_set(mode="OBJECT")
    back = -radius * 6
    for v in floor.data.vertices:
        y = v.co.y
        if y < back:
            v.co.z = (back - y) ** 2 / (radius * 4)
    floor.data.polygons.foreach_set("use_smooth", [True] * len(floor.data.polygons))
    fm = bpy.data.materials.new("cyclorama")
    fm.use_nodes = True
    fb = fm.node_tree.nodes["Principled BSDF"]
    fb.inputs["Base Color"].default_value = (0.012, 0.010, 0.009, 1)
    fb.inputs["Roughness"].default_value = 0.42
    fb.inputs["Coat Weight"].default_value = 0.25
    floor.data.materials.append(fm)

    r = radius
    # weak enough that bare aluminium keeps its shading and amber stays amber
    _area("key", Vector((r * 2.2, -r * 2.4, r * 3.2)), target, r * 2.6, 225 * r * r, (1, 0.96, 0.9))
    _area(
        "fill", Vector((-r * 3.0, -r * 1.6, r * 1.4)), target, r * 3.0, 40 * r * r, (1, 0.93, 0.86)
    )
    _area(
        "rim_l", Vector((-r * 1.8, r * 2.6, r * 2.2)), target, r * 1.2, 175 * r * r, (1, 0.82, 0.6)
    )
    _area(
        "rim_r", Vector((r * 2.4, r * 2.2, r * 1.2)), target, r * 1.0, 125 * r * r, (1, 0.9, 0.78)
    )
    world = bpy.data.worlds.new("studio")
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.03, 0.025, 0.02, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.15
    # the light studio is there for reflections; the camera itself sees the dark room
    nodes, links = world.node_tree.nodes, world.node_tree.links
    picture = nodes.new("ShaderNodeTexEnvironment")
    picture.image = bpy.data.images.load(str(Path(__file__).parent / "studio.hdr"))
    lit, mix, path = (nodes.new(f"ShaderNode{n}") for n in ("Background", "MixShader", "LightPath"))
    lit.inputs["Strength"].default_value = HDRI
    links.new(picture.outputs["Color"], lit.inputs["Color"])
    links.new(path.outputs["Is Camera Ray"], mix.inputs[0])
    links.new(lit.outputs["Background"], mix.inputs[1])
    links.new(nodes["Background"].outputs["Background"], mix.inputs[2])
    links.new(mix.outputs["Shader"], nodes["World Output"].inputs["Surface"])
    scene.world = world

    cam_data = bpy.data.cameras.new("camera")
    cam_data.lens = 70
    cam = bpy.data.objects.new("camera", cam_data)
    scene.collection.objects.link(cam)
    # fit the bounding sphere to the vertical field of view; `distance` is a margin factor
    vfov = 2 * math.atan(cam_data.sensor_width / 2 / cam_data.lens * height / width)
    dist = r * dist_f / math.tan(vfov / 2)
    cam.location = target + Vector(
        (
            dist * math.cos(el) * math.sin(az),
            -dist * math.cos(el) * math.cos(az),
            dist * math.sin(el),
        )
    )
    cam.rotation_euler = (target - cam.location).to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam
    if dof:
        cam_data.dof.use_dof = True
        cam_data.dof.focus_distance = (target - cam.location).length
        cam_data.dof.aperture_fstop = _clamp(job.get("fstop", 5.6), 1.2, 32)

    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    # full HD has to fit the worker's memory limit: 0.3 GB less than the "high" filter
    scene.cycles.denoising_quality = "BALANCED"
    scene.cycles.max_bounces = 8
    scene.cycles.glossy_bounces = 4
    scene.cycles.transmission_bounces = 4
    if threads:
        scene.render.threads_mode = "FIXED"
        scene.render.threads = threads
    scene.render.resolution_x, scene.render.resolution_y = width, height
    scene.render.resolution_percentage = 100
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.render.image_settings.file_format = "PNG"
    scene.render.film_transparent = False

    if frames:
        # keep the BVH and shaders between frames: only the turntable transform changes
        scene.render.use_persistent_data = True
        scene.cycles.use_adaptive_sampling = True
        scene.frame_start, scene.frame_end = 1, frames
        turn = bpy.data.objects.new("turntable", None)
        scene.collection.objects.link(turn)
        root.parent = turn
        turn.rotation_euler = (0, 0, 0)
        turn.keyframe_insert("rotation_euler", frame=1)
        turn.rotation_euler = (0, 0, 2 * math.pi * frames / (frames + 1))
        turn.keyframe_insert("rotation_euler", frame=frames)
        for fc in (
            turn.animation_data.action.fcurves
            if hasattr(turn.animation_data.action, "fcurves")
            else []
        ):
            for kp in fc.keyframe_points:
                kp.interpolation = "LINEAR"
        scene.render.filepath = str(Path(job["out"]) / "frame_")
        bpy.ops.render.render(animation=True)
    else:
        # a slow computer gets the picture with fewer samples, not a timeout without one
        scene.cycles.time_limit = _clamp(job.get("sampling_s", 0), 0, 3600)
        scene.render.filepath = job["out"]
        t0 = time.perf_counter()
        bpy.ops.render.render(write_still=True)
        limit = scene.cycles.time_limit
        # Blender does not tell how many samples it took, only the time says it was cut short
        report = {"stopped_early": bool(limit and time.perf_counter() - t0 >= limit)}
        Path("render_report.json").write_text(json.dumps(report))


if __name__ == "__main__":
    main(sys.argv[-1])
