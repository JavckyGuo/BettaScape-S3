"""Inspect an input GLB and render three views without modifying the source."""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
from mathutils import Vector


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args(sys.argv[sys.argv.index("--")+1:])
    out=a.out.resolve()
    out.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(a.input.resolve()))
    meshes=[o for o in bpy.context.scene.objects if o.type=="MESH"]
    if not meshes:
        raise ValueError("No mesh objects in GLB")
    points=[o.matrix_world @ Vector(c) for o in meshes for c in o.bound_box]
    lo=Vector(tuple(min(v[i] for v in points) for i in range(3)))
    hi=Vector(tuple(max(v[i] for v in points) for i in range(3)))
    center=(lo+hi)*.5
    extent=max(hi-lo)
    report={"boundsMin":list(lo),"boundsMax":list(hi),"dimensions":list(hi-lo),
            "meshes":[{"name":o.name,"vertices":len(o.data.vertices),
                       "polygons":len(o.data.polygons),
                       "materials":[m.name for m in o.data.materials if m]} for o in meshes],
            "images":[{"name":i.name,"packed":bool(i.packed_file),"size":list(i.size)}
                      for i in bpy.data.images],
            "actions":[x.name for x in bpy.data.actions],
            "armatures":[o.name for o in bpy.context.scene.objects if o.type=="ARMATURE"]}
    (out/"inspection.json").write_text(json.dumps(report,indent=2),"utf-8")
    scene=bpy.context.scene
    cam=bpy.data.objects.new("Inspection camera",bpy.data.cameras.new("Inspection camera"))
    scene.collection.objects.link(cam)
    cam.data.type="ORTHO"; cam.data.ortho_scale=extent*1.22
    scene.camera=cam
    scene.render.engine="BLENDER_EEVEE"
    scene.render.resolution_x=640; scene.render.resolution_y=480
    scene.render.resolution_percentage=100
    scene.render.film_transparent=False
    scene.view_settings.view_transform="Standard"
    world=bpy.data.worlds.new("Inspection world"); world.use_nodes=True
    world.node_tree.nodes.get("Background").inputs["Color"].default_value=(.025,.03,.04,1)
    world.node_tree.nodes.get("Background").inputs["Strength"].default_value=1
    scene.world=world
    for offset,power in (((1,-2,2),700),((-2,1,1),450),((1,2,1),350)):
        light=bpy.data.objects.new("Area",bpy.data.lights.new("Area","AREA"))
        scene.collection.objects.link(light)
        light.location=center+Vector(offset)*extent
        light.rotation_euler=(center-light.location).to_track_quat("-Z","Y").to_euler()
        light.data.energy=power*extent**2
        light.data.size=extent
    for label,direction in (("front_y",(0,-1,0)),("side_x",(1,0,0)),("top_z",(0,0,1))):
        cam.location=center+Vector(direction)*extent*3
        cam.rotation_euler=(center-cam.location).to_track_quat("-Z","Y").to_euler()
        scene.render.filepath=str(out/(label+".png"))
        bpy.ops.render.render(write_still=True)

if __name__=="__main__":
    main()
