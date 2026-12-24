"""Animate a side-facing +X GLB and render a BettaScape pose sequence."""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--input",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--optimized",action="store_true",help="Refine deformation, lighting and render sampling")
    p.add_argument("--preview-only",action="store_true",help="Render color-management comparisons only")
    a=p.parse_args(sys.argv[sys.argv.index("--")+1:])
    out=a.out.resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Output directory must be empty")
    out.mkdir(parents=True,exist_ok=True)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(a.input.resolve()))
    scene=bpy.context.scene
    meshes=[o for o in scene.objects if o.type=="MESH"]
    if not meshes:
        raise ValueError("No mesh in GLB")
    bpy.context.view_layer.update()
    for obj in meshes:
        matrix=obj.matrix_world.copy()
        obj.data=obj.data.copy()
        obj.data.transform(matrix)
        obj.parent=None
        obj.matrix_world=Matrix.Identity(4)
    for obj in list(scene.objects):
        if obj not in meshes:
            bpy.data.objects.remove(obj,do_unlink=True)
    bpy.ops.object.select_all(action="DESELECT")
    for obj in meshes: obj.select_set(True)
    bpy.context.view_layer.objects.active=meshes[0]
    if len(meshes)>1:
        bpy.ops.object.join()
    fish=bpy.context.view_layer.objects.active
    fish.name="SM_Fish"
    fish.rotation_mode="XYZ"
    if a.optimized:
        # Linear subdivision preserves the source silhouette and UVs while
        # providing enough vertices for a smoothly curving swim deformation.
        sub=fish.modifiers.new("Swim deformation resolution","SUBSURF")
        sub.subdivision_type="SIMPLE"
        sub.levels=2
        sub.uv_smooth="NONE"
        bpy.ops.object.modifier_apply(modifier=sub.name)
        for polygon in fish.data.polygons:
            polygon.use_smooth=True
    coords=np.array([v.co[:] for v in fish.data.vertices],dtype=np.float32)
    lo,hi=coords.min(axis=0),coords.max(axis=0)
    center=(lo+hi)*.5
    span=hi-lo
    if span[0]<=0 or span[2]<=0:
        raise ValueError("Expected a horizontal +X fish with Z up")
    scale=min(4.15/span[0],3.05/span[2])
    coords=(coords-center)*scale
    fish.data.vertices.foreach_set("co",coords.ravel())
    fish.data.update()
    if a.optimized:
        # The body and eyes are closed surfaces. Thin fins need both sides.
        # Weld positions for component analysis only, retaining UV seams.
        parents=list(range(len(coords)))
        def root(i):
            while parents[i]!=i:
                parents[i]=parents[parents[i]]
                i=parents[i]
            return i
        def join(i,j):
            i,j=root(i),root(j)
            if i!=j: parents[j]=i
        seen={}
        for i,point in enumerate(coords):
            key=tuple(np.round(point,6))
            if key in seen: join(i,seen[key])
            else: seen[key]=i
        for edge in fish.data.edges: join(*edge.vertices)
        groups={}
        for i in range(len(coords)): groups.setdefault(root(i),[]).append(i)
        body_root=max(groups,key=lambda k:len(groups[k]))
        closed={body_root}
        for key,ids in groups.items():
            if coords[ids,0].min()>1.5:
                closed.add(key)  # Eye surfaces near the nose.
        original=list(fish.data.materials)
        for material in original:
            copy=material.copy()
            copy.name=material.name+" closed surface"
            copy.use_backface_culling=True
            fish.data.materials.append(copy)
        for face in fish.data.polygons:
            if root(face.vertices[0]) in closed:
                face.material_index+=len(original)
    # Preserve the imported material, UVs and embedded textures.
    bpy.ops.file.pack_all()
    xmin,xmax=coords[:,0].min(),coords[:,0].max()
    weight=np.clip((xmax-coords[:,0])/(xmax-xmin),0,1)**1.8
    wave=coords[:,0]*3.0+coords[:,2]*.35
    fish.shape_key_add(name="Basis")
    for name,phase in (("Swim sin",np.sin(wave)),("Swim cos",np.cos(wave))):
        key=fish.shape_key_add(name=name)
        key.slider_min=-1
        shaped=coords.copy()
        shaped[:,1]+=(.23 if a.optimized else .27)*weight*phase
        shaped[:,2]+=(.050 if a.optimized else .025)*weight*phase
        key.data.foreach_set("co",shaped.ravel())
    nose=coords[coords[:,0]>xmax-(xmax-xmin)*.012]
    mouth=nose.mean(axis=0)
    mouth[0]=xmax
    def smooth(t): return t*t*(3-2*t)
    def yaw_at(i):
        if i<36: return 0
        if i<84: return math.pi*smooth((i-36)/47)
        if i<120: return math.pi
        return math.pi+math.pi*smooth((i-120)/47)
    anchors={"canvas":[256,192],"origin":[128,96],"mouths":[]}
    mw=float(np.clip((xmax-mouth[0])/(xmax-xmin),0,1)**1.8)
    mp=float(mouth[0]*3+mouth[2]*.35)
    for i in range(168):
        phase=i*2*math.pi/24
        yaw=yaw_at(i)+(.07 if a.optimized else .055)*math.sin(phase)
        fish.rotation_euler[2]=yaw
        fish.keyframe_insert(data_path="rotation_euler",frame=i+1)
        keys=fish.data.shape_keys.key_blocks
        for name,value in (("Swim sin",math.cos(phase)),("Swim cos",math.sin(phase))):
            keys[name].value=value
            keys[name].keyframe_insert(data_path="value",frame=i+1)
        my=float(mouth[1])+(.23 if a.optimized else .27)*mw*math.sin(mp+phase)
        mx=float(mouth[0])*math.cos(yaw)-my*math.sin(yaw)
        mz=float(mouth[2])+(.050 if a.optimized else .025)*mw*math.sin(mp+phase)
        anchors["mouths"].append([round(128+50*mx),round(96-50*mz)])
    cam=bpy.data.objects.new("Side camera",bpy.data.cameras.new("Side camera"))
    scene.collection.objects.link(cam)
    cam.location=(0,-9,0)
    cam.rotation_euler=(-cam.location).to_track_quat("-Z","Y").to_euler()
    cam.data.type="ORTHO"; cam.data.ortho_scale=256/50
    scene.camera=cam
    world=bpy.data.worlds.new("Fish world"); world.use_nodes=True
    bg=next(n for n in world.node_tree.nodes if n.type=="BACKGROUND")
    bg.inputs["Color"].default_value=(.025,.03,.04,1)
    bg.inputs["Strength"].default_value=1
    scene.world=world
    for name,loc,power,size in (("Key",(1,-5,5),900,4),("Fill",(-4,-3,1),500,4),
                                ("Rim",(1,4,4),750,3)):
        obj=bpy.data.objects.new(name,bpy.data.lights.new(name,"AREA"))
        scene.collection.objects.link(obj)
        obj.location=loc
        obj.rotation_euler=(-obj.location).to_track_quat("-Z","Y").to_euler()
        obj.data.energy=power*(.45 if a.optimized else 1); obj.data.size=size
    scene.render.engine="BLENDER_EEVEE"
    scene.view_settings.view_transform="AgX" if a.optimized else "Standard"
    if a.optimized:
        scene.view_settings.exposure=.35
    scene.render.resolution_x=512 if a.optimized else 256
    scene.render.resolution_y=384 if a.optimized else 192
    scene.render.resolution_percentage=100
    scene.render.filter_size=.5
    scene.render.film_transparent=True
    scene.render.image_settings.file_format="PNG"
    scene.render.image_settings.color_mode="RGBA"
    scene.frame_start=1; scene.frame_end=168
    scene.frame_set(1)
    if a.preview_only:
        scene.render.resolution_x=640; scene.render.resolution_y=480
        scene.render.film_transparent=False
        for transform in ("Standard","AgX"):
            scene.view_settings.view_transform=transform
            scene.render.filepath=str(out/(transform+".png"))
            bpy.ops.render.render(write_still=True)
        scene.frame_set(73)
        scene.render.filepath=str(out/"turn.png")
        bpy.ops.render.render(write_still=True)
        return
    bpy.ops.wm.save_as_mainfile(filepath=str(out/"fish.blend"))
    (out/"anchors.json").write_text(json.dumps(anchors),"utf-8")
    # Render a large side view for inspection before the device-sized frames.
    scene.render.resolution_x=1024; scene.render.resolution_y=768
    scene.render.filepath=str(out/"hero.png")
    bpy.ops.render.render(write_still=True)
    scene.render.resolution_x=512 if a.optimized else 256
    scene.render.resolution_y=384 if a.optimized else 192
    (out/"raw").mkdir()
    for i in range(168):
        scene.frame_set(i+1)
        scene.render.filepath=str(out/"raw"/f"{i:03d}.png")
        bpy.ops.render.render(write_still=True)

if __name__=="__main__":
    main()
