"""Build a simple fish-specific Blender rig and render the 168-pose sprite set.

Run with Blender, not the project's Python:
  blender --background --python scripts/blender_rig_fish.py -- --input fish.glb --output species-packs/my-fish
The imported mesh must be side-on, head toward +X, and top toward +Z. Use --flip-x when needed.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Vector


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="image-to-3D result in GLB/GLTF format")
    parser.add_argument("--output", type=Path, required=True, help="species package directory")
    parser.add_argument("--flip-x", action="store_true", help="rotate a left-facing source model to face +X")
    parser.add_argument("--skip-render", action="store_true", help="create rigged.glb and rig.json only")
    parser.add_argument("--test-fish", action="store_true", help="create a temporary procedural fish to test the rig pipeline")
    result = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    if not result.input and not result.test_fish:
        parser.error("--input is required unless --test-fish is set")
    return result


def create_test_fish():
    """Create simple geometry used only for a local pipeline smoke test."""
    materials = []
    for name, color in (("TestBody", (0.04, 0.38, 0.92, 1)), ("TestFin", (0.06, 0.86, 1.0, 1))):
        material = bpy.data.materials.new(name)
        material.diffuse_color = color
        material.use_nodes = True
        material.node_tree.nodes.get("Principled BSDF").inputs["Base Color"].default_value = color
        materials.append(material)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, location=(0.1, 0, 0))
    body = bpy.context.object
    body.name = "TestBody"
    body.scale = (1.45, 0.28, 0.42)
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    body.data.materials.append(materials[0])
    parts = [body]
    fin_vertices = [
        (-1.1, 0, 0), (-2.15, 0, 0.72), (-1.65, 0, 0.34), (-2.25, 0, 0),
        (-1.65, 0, -0.30), (-2.0, 0, -0.62), (-0.4, 0, 0.32), (-0.95, 0, 0.72),
        (0.35, 0, -0.28), (0.82, 0, -0.73), (1.0, 0, 0.02),
    ]
    faces = [(0, 1, 2), (0, 2, 3), (0, 3, 4), (0, 4, 5), (6, 7, 0), (6, 0, 10), (8, 9, 10)]
    mesh_data = bpy.data.meshes.new("TestFins")
    mesh_data.from_pydata(fin_vertices, [], faces)
    mesh_data.materials.append(materials[1])
    fins = bpy.data.objects.new("TestFins", mesh_data)
    bpy.context.collection.objects.link(fins)
    solidify = fins.modifiers.new("FinDepth", "SOLIDIFY")
    solidify.thickness = 0.015
    parts.append(fins)
    bpy.ops.object.select_all(action="DESELECT")
    for obj in parts:
        obj.select_set(True)
    bpy.context.view_layer.objects.active = body
    bpy.ops.object.join()
    result = bpy.context.view_layer.objects.active
    result.name = "FishMesh"
    return result


def import_model(path):
    suffix = path.suffix.lower()
    if suffix in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(path))
    elif suffix == ".obj":
        bpy.ops.wm.obj_import(filepath=str(path))
    elif suffix == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    else:
        raise ValueError("input model must be GLB, GLTF, OBJ, or FBX")
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    if not meshes:
        raise ValueError("the imported model contains no mesh objects")
    for obj in list(bpy.context.scene.objects):
        if obj.type != "MESH":
            bpy.data.objects.remove(obj, do_unlink=True)
    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes:
        bpy.ops.object.select_all(action="DESELECT")
        obj.select_set(True)
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    if args.flip_x:
        for obj in meshes:
            obj.rotation_euler[2] += math.pi
            bpy.context.view_layer.objects.active = obj
            bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)
    bpy.context.view_layer.objects.active = meshes[0]
    bpy.ops.object.join()
    fish = bpy.context.view_layer.objects.active
    fish.name = "FishMesh"
    fish.data.name = "FishMesh"
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return fish


def bounds(mesh):
    vertices = [vertex.co for vertex in mesh.data.vertices]
    minimum = Vector((min(v.x for v in vertices), min(v.y for v in vertices), min(v.z for v in vertices)))
    maximum = Vector((max(v.x for v in vertices), max(v.y for v in vertices), max(v.z for v in vertices)))
    return minimum, maximum


def create_rig(mesh, minimum, maximum):
    xmin, xmax = minimum.x, maximum.x
    ymin, ymax = minimum.y, maximum.y
    zmin, zmax = minimum.z, maximum.z
    span = xmax - xmin
    if span <= 0.001 or zmax - zmin <= 0.001:
        raise ValueError("model must have a visible horizontal body and vertical fin extent")
    midy, midz = (ymin + ymax) * 0.5, (zmin + zmax) * 0.5
    tail_root = xmin + span * 0.30
    body_mid = xmin + span * 0.55
    head_root = xmin + span * 0.79
    center = Vector(((xmin + xmax) * 0.5, midy, midz))
    arm_data = bpy.data.armatures.new("BettaFishRig")
    arm = bpy.data.objects.new("BettaFishRig", arm_data)
    bpy.context.collection.objects.link(arm)
    arm.location = center
    arm.show_in_front = True
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    world_bones = {
        "root": ((xmin + xmax) * 0.5, midy, midz, (xmin + xmax) * 0.5, midy, midz + 0.05),
        "spine.001": (tail_root, midy, midz, body_mid, midy, midz),
        "spine.002": (body_mid, midy, midz, head_root, midy, midz),
        "head": (head_root, midy, midz, xmax, midy, midz),
        "caudal": (tail_root, midy, midz, xmin, midy, midz),
        "dorsal": (body_mid, midy, midz, body_mid, midy, zmax),
        "anal": (body_mid, midy, midz, body_mid, midy, zmin),
        "pectoral.L": (body_mid, midy, midz, body_mid, ymin, midz),
        "pectoral.R": (body_mid, midy, midz, body_mid, ymax, midz),
        "pelvic": (head_root - span * 0.06, midy, midz, head_root - span * 0.10, midy, zmin),
    }
    definitions = {name: tuple(Vector(coords[i:i + 3]) - center for i in (0, 3)) for name, coords in world_bones.items()}
    for name, coords in definitions.items():
        bone = arm_data.edit_bones.new(name)
        bone.head = coords[0]
        bone.tail = coords[1]
        if name != "root" and name not in ("pectoral.L", "pectoral.R"):
            bone.parent = arm_data.edit_bones.get("root")
        bone.use_deform = name != "root"
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm
    try:
        bpy.ops.object.parent_set(type="ARMATURE_AUTO")
        if not mesh.vertex_groups:
            raise RuntimeError("automatic armature weighting created no vertex groups")
        method = "automatic heat weights"
    except Exception as error:
        if mesh.parent:
            mesh.parent = None
        for group in list(mesh.vertex_groups):
            mesh.vertex_groups.remove(group)
        fallback_weights(mesh, minimum.x, maximum.x, midy, midz)
        mesh.parent = arm
        modifier = mesh.modifiers.new("FishRig", "ARMATURE")
        modifier.object = arm
        method = "x-axis fallback weights"
        print("Automatic weights failed, using fallback:", str(error))
    return arm, method, definitions


def fallback_weights(mesh, xmin, xmax, _midy, _midz):
    groups = {name: mesh.vertex_groups.new(name=name) for name in (
        "spine.001", "spine.002", "head", "caudal", "dorsal", "anal", "pectoral.L", "pectoral.R", "pelvic")}
    span = max(0.001, xmax - xmin)
    for vertex in mesh.data.vertices:
        u = (vertex.co.x - xmin) / span
        if u < 0.30:
            groups["caudal"].add([vertex.index], max(0.05, 1.0 - u / 0.30), "REPLACE")
        elif u < 0.55:
            groups["spine.001"].add([vertex.index], 1.0 - (u - 0.30) / 0.25, "REPLACE")
            groups["spine.002"].add([vertex.index], (u - 0.30) / 0.25, "REPLACE")
        elif u < 0.79:
            groups["spine.002"].add([vertex.index], 1.0 - (u - 0.55) / 0.24, "REPLACE")
            groups["head"].add([vertex.index], (u - 0.55) / 0.24, "REPLACE")
        else:
            groups["head"].add([vertex.index], 1.0, "REPLACE")


def animate(arm):
    animation = arm.animation_data_create()
    action = bpy.data.actions.new("Fish-Swim-Cycle")
    animation.action = action
    angles = (0.0, 1.0, 0.0, -1.0, 0.0)
    frames = (1, 7, 13, 19, 25)
    pose = arm.pose.bones
    for bone in pose:
        bone.rotation_mode = "XYZ"
    for frame, wave in zip(frames, angles):
        pose["spine.002"].rotation_euler[2] = 0.12 * wave
        pose["caudal"].rotation_euler[2] = 0.48 * wave
        pose["dorsal"].rotation_euler[1] = 0.12 * wave
        pose["anal"].rotation_euler[1] = -0.10 * wave
        pose["pectoral.L"].rotation_euler[0] = 0.20 * wave
        pose["pectoral.R"].rotation_euler[0] = -0.20 * wave
        for name in ("spine.002", "caudal", "dorsal", "anal", "pectoral.L", "pectoral.R"):
            pose[name].keyframe_insert(data_path="rotation_euler", frame=frame, group=name)
    return action


def configure_camera(minimum, maximum, width=256, height=180):
    center = (minimum + maximum) * 0.5
    span_x = maximum.x - minimum.x
    span_z = maximum.z - minimum.z
    ortho = max(span_x * 1.28, span_z * 1.28 * width / height)
    camera_data = bpy.data.cameras.new("FishSideCamera")
    camera = bpy.data.objects.new("FishSideCamera", camera_data)
    bpy.context.collection.objects.link(camera)
    camera.location = (center.x, minimum.y - max(5.0, (maximum.y - minimum.y) * 4.0 + 1.0), center.z)
    camera.rotation_euler = (math.radians(90), 0, 0)
    camera_data.type = "ORTHO"
    camera_data.ortho_scale = ortho
    bpy.context.scene.camera = camera
    return center, ortho


def add_lights(center, minimum, maximum):
    for name, position, power, size in (
        ("Key", (center.x, minimum.y - 3, maximum.z + 2), 900, 5),
        ("Fill", (center.x - 1, minimum.y - 2, center.z), 420, 4),
        ("Rim", (center.x, maximum.y + 2, maximum.z), 650, 3),
    ):
        data = bpy.data.lights.new(name, "AREA")
        data.energy = power
        data.shape = "DISK"
        data.size = size
        obj = bpy.data.objects.new(name, data)
        bpy.context.collection.objects.link(obj)
        obj.location = position
        direction = Vector((center.x, center.y, center.z)) - obj.location
        obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def render_poses(mesh, arm, minimum, maximum, output):
    scene = bpy.context.scene
    center, ortho = configure_camera(minimum, maximum)
    add_lights(center, minimum, maximum)
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = 256
    scene.render.resolution_y = 180
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.render.film_transparent = True
    scene.render.filepath = str(output / "frames" / "000.png")
    if scene.world is None:
        scene.world = bpy.data.worlds.new("FishBlackWorld")
    scene.world.color = (0, 0, 0)
    frame_dir = output / "frames"
    frame_dir.mkdir(parents=True, exist_ok=True)
    mouths = []
    mouth_x, mouth_z = maximum.x - (maximum.x - minimum.x) * 0.025, center.z
    for frame in range(168):
        scene.frame_set(1 + frame % 24)
        arm.rotation_euler[2] = 0.0 if frame < 84 else math.pi
        scene.render.filepath = str(frame_dir / f"{frame:03d}.png")
        bpy.ops.render.render(write_still=True)
        direction = 1 if frame < 84 else -1
        px = round(128 + direction * (mouth_x - center.x) * 256 / ortho)
        py = round(90 - (mouth_z - center.z) * 256 / ortho)
        mouths.append([px, py])
    anchors = {"canvas": [256, 180], "origin": [128, 90], "mouths": mouths}
    (output / "anchors.json").write_text(json.dumps(anchors, indent=2) + "\n", "utf-8")


def main():
    global args
    args = arguments()
    source = args.input.resolve() if args.input else None
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    mesh = create_test_fish() if args.test_fish else import_model(source)
    if args.flip_x and args.test_fish:
        mesh.rotation_euler[2] += math.pi
        bpy.context.view_layer.objects.active = mesh
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=False)
    minimum, maximum = bounds(mesh)
    arm, weighting, bones = create_rig(mesh, minimum, maximum)
    animate(arm)
    bpy.context.scene.frame_start = 1
    bpy.context.scene.frame_end = 25
    blend_path = output / "rigged.blend"
    bpy.ops.wm.save_as_mainfile(filepath=str(blend_path))
    glb_path = output / "rigged.glb"
    bpy.ops.export_scene.gltf(filepath=str(glb_path), export_format="GLB", export_animations=True)
    rig_report = {
        "sourceModel": source.name if source else "procedural-test-fish",
        "rigging": "BettaScape fish armature v1",
        "weighting": weighting,
        "forwardAxis": "+X",
        "upAxis": "+Z",
        "bones": list(bones),
        "estimatedMouth": [maximum.x, (minimum.z + maximum.z) * 0.5],
        "renderFrames": 168,
    }
    (output / "rig.json").write_text(json.dumps(rig_report, indent=2) + "\n", "utf-8")
    if not args.skip_render:
        render_poses(mesh, arm, minimum, maximum, output)
    print("Created", blend_path)
    print("Created", glb_path)
    print("Weighting", weighting)
    if not args.skip_render:
        print("Created 168 transparent poses and anchors.json in", output)


if __name__ == "__main__":
    main()
