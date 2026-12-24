"""Render captured Deskworlds shader geometry in Blender.

Requires a reference directory generated with render_deskworlds_reference.cjs
--geometry or --bake. Blender renders the captured animated surfaces.
"""
import argparse
import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Vector

sys.path.insert(0,str(Path(__file__).resolve().parent))
from blender_deskworlds_candidate import material, profile, transfer_spine


def read_image(path):
    image=bpy.data.images.load(str(path.resolve()),check_existing=False)
    w,h=image.size
    if (w,h)!=(256,192):
        raise ValueError("Reference images must be 256x192")
    raw=np.empty(w*h*4,dtype=np.float32)
    image.pixels.foreach_get(raw)
    bpy.data.images.remove(image)
    rgb=raw.reshape(h,w,4)[::-1,:,:3]
    return np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4)


def sample_colors(points, image):
    focal=96/math.tan(math.radians(15))
    depth=4.75-points[:,2]
    px=128+focal*points[:,0]/depth
    py=96-focal*points[:,1]/depth
    x,y=np.rint(px).astype(int),np.rint(py).astype(int)
    colors=np.zeros((len(points),3),dtype=np.float32)
    best=np.full(len(points),np.inf)
    # At the silhouette, use the nearest visible pixel within three pixels.
    for dy in range(-3,4):
        for dx in range(-3,4):
            xx,yy=x+dx,y+dy
            valid=(xx>=0)&(xx<256)&(yy>=0)&(yy<192)
            sample=image[np.clip(yy,0,191),np.clip(xx,0,255)]
            dist=(xx-px)**2+(yy-py)**2
            take=valid&(sample.max(axis=1)>.006)&(dist<best)
            colors[take]=sample[take]
            best[take]=dist[take]
    return colors


def world_xyz(points):
    return np.column_stack((points[:,0],-points[:,2],points[:,1])).astype(np.float32)


def make_material(name, opacity, light_mix):
    mat=material(name,.32,.25,True)
    nodes,links=mat.node_tree.nodes,mat.node_tree.links
    color=next(n for n in nodes if n.bl_idname=="ShaderNodeVertexColor")
    emission=nodes.new("ShaderNodeEmission")
    links.new(color.outputs["Color"],emission.inputs["Color"])
    lit=nodes.new("ShaderNodeMixShader")
    lit.inputs[0].default_value=light_mix
    links.new(emission.outputs[0],lit.inputs[1])
    links.new(nodes.get("Principled BSDF").outputs[0],lit.inputs[2])
    output=lit.outputs[0]
    if opacity<1:
        transparent=nodes.new("ShaderNodeBsdfTransparent")
        mix=nodes.new("ShaderNodeMixShader")
        mix.inputs[0].default_value=opacity
        links.new(transparent.outputs[0],mix.inputs[1])
        links.new(output,mix.inputs[2])
        output=mix.outputs[0]
    links.new(output,nodes.get("Material Output").inputs["Surface"])
    return mat


def create_part(part, first, opposite, images, mat):
    nu,nv=part["nu"],part["nv"]
    count=(nu+1)*(nv+1)
    faces=[(i*(nv+1)+j,i*(nv+1)+j+1,(i+1)*(nv+1)+j+1,(i+1)*(nv+1)+j)
           for i in range(nu) for j in range(nv)]
    mesh=bpy.data.meshes.new(part["name"])
    mesh.from_pydata(world_xyz(first).tolist(),[],faces)
    mesh.update()
    obj=bpy.data.objects.new(part["name"],mesh)
    bpy.context.collection.objects.link(obj)
    mesh.materials.append(mat)
    for face in mesh.polygons:
        face.use_smooth=True
    grid=first.reshape(nu+1,nv+1,3)
    du,dv=np.gradient(grid,axis=(0,1))
    normals=np.cross(dv,du).reshape(count,3)
    facing=normals[:,2]>=0
    colors_a=sample_colors(first,images[0])
    colors_b=sample_colors(opposite,images[1])
    colors=np.where(facing[:,None],colors_a,colors_b)
    # A thin sheet has two visible faces. Use the front projection where a
    # back-facing sample falls outside the reference silhouette.
    missing=colors.max(axis=1)<.006
    colors[missing]=np.where(facing[missing,None],colors_b[missing],colors_a[missing])
    rgba=np.column_stack((colors,np.ones(count,dtype=np.float32))).astype(np.float32)
    attr=mesh.color_attributes.new(name="FishColor",type="FLOAT_COLOR",domain="POINT")
    attr.data.foreach_set("color",rgba.ravel())
    return obj


def create_atlas_part(part, first, rect, atlas_size, padding, mat):
    nu,nv=part["nu"],part["nv"]
    faces=[(i*(nv+1)+j,i*(nv+1)+j+1,(i+1)*(nv+1)+j+1,(i+1)*(nv+1)+j)
           for i in range(nu) for j in range(nv)]
    mesh=bpy.data.meshes.new(part["name"])
    mesh.from_pydata(world_xyz(first).tolist(),[],faces)
    mesh.update()
    obj=bpy.data.objects.new(part["name"],mesh)
    bpy.context.collection.objects.link(obj)
    mesh.materials.append(mat)
    for face in mesh.polygons:
        face.use_smooth=True
    x,y,w,h=rect
    aw,ah=atlas_size
    uv=np.array([((x+padding+(w-2*padding)*i/nu)/aw,(y+padding+(h-2*padding)*j/nv)/ah)
                 for i in range(nu+1) for j in range(nv+1)],dtype=np.float32)
    indices=np.empty(len(mesh.loops),dtype=np.int32)
    mesh.loops.foreach_get("vertex_index",indices)
    layer=mesh.uv_layers.new(name="ShaderAtlas")
    layer.data.foreach_set("uv",uv[indices].ravel())
    return obj


def atlas_material():
    mat=bpy.data.materials.new("Deskworlds shader bake")
    mat.use_nodes=True
    nodes,links=mat.node_tree.nodes,mat.node_tree.links
    nodes.clear()
    tex=nodes.new("ShaderNodeTexImage")
    tex.interpolation="Linear"
    tex.extension="CLIP"
    emission=nodes.new("ShaderNodeEmission")
    links.new(tex.outputs["Color"],emission.inputs["Color"])
    transparent=nodes.new("ShaderNodeBsdfTransparent")
    mix=nodes.new("ShaderNodeMixShader")
    links.new(tex.outputs["Alpha"],mix.inputs[0])
    links.new(transparent.outputs[0],mix.inputs[1])
    links.new(emission.outputs[0],mix.inputs[2])
    out=nodes.new("ShaderNodeOutputMaterial")
    links.new(mix.outputs[0],out.inputs["Surface"])
    return mat,tex


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--source",type=Path,required=True)
    p.add_argument("--atlas-directory",type=Path,help="Override the source atlas directory for render experiments")
    p.add_argument("--filter-size",type=float,default=0.5,help="Render pixel filter width")
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--frames",default="all")
    p.add_argument("--light-mix",type=float,default=.08)
    args=p.parse_args(sys.argv[sys.argv.index("--")+1:])
    out=args.out.resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Output directory must be empty")
    (out/"frames").mkdir(parents=True,exist_ok=True)
    meta=json.loads((args.source/"geometry.json").read_text("utf-8"))
    if meta["format"]!="float32-le-world-xyz" or meta["frames"]!=168:
        raise ValueError("A full 168-frame geometry capture is required")
    parts=meta["parts"]
    counts=[(part["nu"]+1)*(part["nv"]+1) for part in parts]
    stride=sum(counts)*3
    data=np.memmap(args.source/"geometry.bin",dtype="<f4",mode="r")
    if data.size!=168*stride or stride*4!=meta["frameBytes"]:
        raise ValueError("Invalid geometry data length")
    frames=data.reshape(168,stride)
    def part_points(frame,index):
        start=sum(counts[:index])*3
        return frames[frame,start:start+counts[index]*3].reshape(-1,3)
    ids=list(range(168)) if args.frames=="all" else [int(x) for x in args.frames.split(",")]
    if any(i<0 or i>=168 for i in ids) or len(set(ids))!=len(ids):
        raise ValueError("Invalid frame IDs")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene=bpy.context.scene
    atlas=meta.get("atlas")
    atlas_tex=None
    if atlas:
        mat,atlas_tex=atlas_material()
        objects=[create_atlas_part(part,part_points(0,i),atlas["rects"][i],
                                   (atlas["width"],atlas["height"]),atlas.get("padding",2),mat)
                 for i,part in enumerate(parts)]
    else:
        images=[read_image(args.source/"frames"/f"{i:03d}.png") for i in (0,84)]
        opaque=make_material("Reference color",1,args.light_mix)
        pectoral=make_material("Pectoral membrane",.24,args.light_mix)
        objects=[create_part(part,part_points(0,i),part_points(84,i),images,
                             pectoral if part["name"].startswith("pectoral") else opaque)
                 for i,part in enumerate(parts)]
    eye_mat=material("Eyes",.15,.3)
    eye_mat.node_tree.nodes.get("Principled BSDF").inputs["Base Color"].default_value=(.009,.012,.018,1)
    eyes=[]
    hu,_hl,width,yc=profile(.13)
    for side in (-1,1):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=24,ring_count=16,radius=.045)
        obj=bpy.context.object
        obj.data.materials.append(eye_mat)
        for face in obj.data.polygons:
            face.use_smooth=True
        local=np.array([[.37,-side*(.94*width-.045*.63),yc+hu*.36]])
        eyes.append((obj,local))
    camera=bpy.data.objects.new("Camera",bpy.data.cameras.new("Camera"))
    bpy.context.collection.objects.link(camera)
    camera.location=(0,-4.75,0)
    camera.rotation_euler=(-camera.location).to_track_quat("-Z","Y").to_euler()
    camera.data.sensor_fit="VERTICAL"
    camera.data.sensor_height=32
    camera.data.lens=32/(2*math.tan(math.radians(15)))
    scene.camera=camera
    for name,pos,power in [("Key",(1,-3,3),420),("Fill",(-2,-2,.5),180),("Rim",(-1,2,2),350)]:
        light=bpy.data.objects.new(name,bpy.data.lights.new(name,"AREA"))
        bpy.context.collection.objects.link(light)
        light.location=pos
        light.rotation_euler=(-light.location).to_track_quat("-Z","Y").to_euler()
        light.data.energy=power
        light.data.size=3
        if hasattr(light.data,"use_shadow"):
            light.data.use_shadow=False
    scene.world=bpy.data.worlds.new("Black")
    scene.world.use_nodes=True
    scene.world.node_tree.nodes["Background"].inputs["Strength"].default_value=0
    scene.render.engine="BLENDER_EEVEE"
    scene.render.resolution_x,scene.render.resolution_y=256,192
    scene.render.resolution_percentage=100
    scene.render.filter_size=args.filter_size
    scene.render.image_settings.file_format="PNG"
    scene.render.image_settings.color_mode="RGB"
    scene.view_settings.view_transform="Standard"
    scene.view_settings.exposure=0
    ref=json.loads((args.source/"anchors.json").read_text("utf-8"))
    spine=json.loads((args.source/"spine.json").read_text("utf-8"))
    anchors={"canvas":[256,192],"origin":[128,96],"mouths":[],"tails":[],"ticks":[],"frameIds":ids}
    atlas_image=None
    for frame in ids:
        if atlas_tex:
            if atlas_image:
                atlas_tex.image=None
                bpy.data.images.remove(atlas_image)
            atlas_dir=args.atlas_directory or args.source/"atlas"
            atlas_image=bpy.data.images.load(str((atlas_dir/f"{frame:03d}.png").resolve()),
                                             check_existing=False)
            atlas_image.colorspace_settings.name="sRGB"
            atlas_image.alpha_mode="STRAIGHT"
            atlas_tex.image=atlas_image
        for i,obj in enumerate(objects):
            coords=world_xyz(part_points(frame,i))
            obj.data.vertices.foreach_set("co",coords.ravel())
            obj.data.update()
        for obj,local in eyes:
            obj.location=Vector(transfer_spine(local,spine[frame])[0])
        anchors["mouths"].append(ref["mouths"][frame])
        anchors["tails"].append(ref["tails"][frame])
        anchors["ticks"].append(ref["ticks"][frame])
        scene.render.filepath=str(out/"frames"/f"{frame:03d}.png")
        bpy.ops.render.render(write_still=True)
        print("Rendered shader geometry",frame,flush=True)
    (out/"anchors.json").write_text(json.dumps(anchors,indent=2)+"\n","utf-8")


if __name__=="__main__":
    main()
