"""Bake and animate a single-view fish reconstruction in Blender."""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Vector


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--work", type=Path, required=True)
    args = p.parse_args(sys.argv[sys.argv.index("--")+1:])
    work = args.work.resolve()
    data = json.loads((work/"mesh.json").read_text("utf-8"))
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    mesh = bpy.data.meshes.new("Photo reconstruction")
    mesh.from_pydata(data["vertices"], [], data["faces"])
    mesh.update()
    fish = bpy.data.objects.new("Fish", mesh)
    bpy.context.collection.objects.link(fish)
    bpy.context.view_layer.objects.active = fish
    fish.select_set(True)
    for name, key in (("SourceUV","sourceUV"), ("BakeUV","bakeUV")):
        layer = mesh.uv_layers.new(name=name)
        layer.data.foreach_set("uv", np.asarray(data[key], dtype=np.float32).ravel())
    mesh.uv_layers.active_index = 1
    mesh.uv_layers[1].active_render = True
    for poly in mesh.polygons:
        poly.use_smooth = True
    mat = bpy.data.materials.new("Photo bake")
    mat.use_nodes = True
    mesh.materials.append(mat)
    nodes, links = mat.node_tree.nodes, mat.node_tree.links
    nodes.clear()
    source = bpy.data.images.load(str(work/"source.png"))
    uv = nodes.new("ShaderNodeUVMap")
    uv.uv_map = "SourceUV"
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = source
    tex.extension = "CLIP"
    links.new(uv.outputs["UV"], tex.inputs["Vector"])
    emit = nodes.new("ShaderNodeEmission")
    out = nodes.new("ShaderNodeOutputMaterial")
    links.new(emit.outputs[0], out.inputs["Surface"])
    target = nodes.new("ShaderNodeTexImage")
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 1
    scene.render.bake.margin = 2
    scene.render.bake.use_clear = True
    maps = []
    for channel in ("Color", "Alpha"):
        img = bpy.data.images.new("Bake "+channel, width=1024, height=1024, float_buffer=True)
        target.image = img
        nodes.active = target
        links.new(tex.outputs[channel], emit.inputs["Color"])
        bpy.ops.object.bake(type="EMIT")
        pixels = np.empty(1024*1024*4, dtype=np.float32)
        img.pixels.foreach_get(pixels)
        maps.append(pixels.reshape(-1,4))
    rgba = maps[0].copy()
    rgba[:,3] = np.clip(maps[1][:,0], 0, 1)
    baked = bpy.data.images.new("Fish baked color", width=1024, height=1024, alpha=True, float_buffer=True)
    baked.alpha_mode = "STRAIGHT"
    baked.pixels.foreach_set(rgba.ravel())
    scene.view_settings.view_transform = "Standard"
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    baked.save_render(str(work/"baked.png"), scene=scene)
    # Reload the actual PNG so the saved project and rendered frames agree.
    image = bpy.data.images.load(str(work/"baked.png"), check_existing=False)
    image.pack()
    nodes.clear()
    uv = nodes.new("ShaderNodeUVMap")
    uv.uv_map = "BakeUV"
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = image
    tex.extension = "CLIP"
    links.new(uv.outputs["UV"], tex.inputs["Vector"])
    emit = nodes.new("ShaderNodeEmission")
    links.new(tex.outputs["Color"], emit.inputs["Color"])
    transparent = nodes.new("ShaderNodeBsdfTransparent")
    mix = nodes.new("ShaderNodeMixShader")
    links.new(tex.outputs["Alpha"], mix.inputs[0])
    links.new(transparent.outputs[0], mix.inputs[1])
    links.new(emit.outputs[0], mix.inputs[2])
    out = nodes.new("ShaderNodeOutputMaterial")
    links.new(mix.outputs[0], out.inputs["Surface"])
    # Two shape keys describe a traveling lateral wave.
    coords = np.asarray(data["vertices"], dtype=np.float32)
    xmin, xmax = coords[:,0].min(), coords[:,0].max()
    weight = np.clip((xmax-coords[:,0])/(xmax-xmin), 0, 1)**1.6
    wave = (coords[:,0]-xmin)*3.1
    fish.shape_key_add(name="Basis")
    keys = []
    for name, phase in (("Wave sin", np.sin(wave)), ("Wave cos", np.cos(wave))):
        key = fish.shape_key_add(name=name)
        key.slider_min = -1
        shaped = coords.copy()
        shaped[:,1] += .24*weight*phase
        shaped[:,2] += .06*weight*phase
        key.data.foreach_set("co", shaped.ravel())
        keys.append(key)
    def smooth(t):
        return t*t*(3-2*t)
    def yaw_at(i):
        if i < 36:
            return 0
        if i < 84:
            return math.pi*smooth((i-36)/47)
        if i < 120:
            return math.pi
        return math.pi+math.pi*smooth((i-120)/47)
    anchors = {"canvas":[256,192], "origin":[128,96], "mouths":[]}
    mouth = Vector(data["mouth"])
    mw = float(np.clip((xmax-mouth.x)/(xmax-xmin), 0, 1)**1.6)
    mphase = (mouth.x-xmin)*3.1
    for i in range(168):
        phase = i*2*math.pi/24
        yaw = yaw_at(i) + .045*math.sin(phase)
        fish.rotation_euler[2] = yaw
        fish.keyframe_insert(data_path="rotation_euler", frame=i+1)
        for key, value in zip(keys, (math.cos(phase), math.sin(phase))):
            key.value = value
            key.keyframe_insert(data_path="value", frame=i+1)
        my = mouth.y+.24*mw*math.sin(mphase+phase)
        mx = mouth.x*math.cos(yaw)-my*math.sin(yaw)
        mz = mouth.z+.06*mw*math.sin(mphase+phase)
        anchors["mouths"].append([round(128+50*mx), round(96-50*mz)])
    camera = bpy.data.objects.new("Side camera", bpy.data.cameras.new("Side camera"))
    bpy.context.collection.objects.link(camera)
    camera.location = (0,-8,0)
    camera.rotation_euler = (-camera.location).to_track_quat("-Z","Y").to_euler()
    camera.data.type = "ORTHO"
    camera.data.ortho_scale = 256/50
    scene.camera = camera
    scene.render.engine = "BLENDER_EEVEE"
    scene.render.resolution_x = 256
    scene.render.resolution_y = 192
    scene.render.resolution_percentage = 100
    scene.render.filter_size = .5
    scene.render.film_transparent = True
    scene.frame_start, scene.frame_end = 1, 168
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(work/"fish.blend"))
    (work/"raw").mkdir()
    for i in range(168):
        scene.frame_set(i+1)
        scene.render.filepath = str(work/"raw"/f"{i:03d}.png")
        bpy.ops.render.render(write_still=True)
    (work/"anchors.json").write_text(json.dumps(anchors), "utf-8")


if __name__ == "__main__":
    main()
