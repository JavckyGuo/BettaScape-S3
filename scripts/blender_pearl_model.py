"""Build the supplied reference fish as a lofted body and a folded fin surface.

Run with Blender in background mode. Input is prepared by prepare_pearl_reference.py.
"""
import argparse
import json
import math
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Vector


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--work",type=Path,required=True)
    args=parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    work=args.work.resolve()
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene=bpy.context.scene
    geo=bpy.data.collections.new("COL_Fish_Geo")
    scene.collection.children.link(geo)
    rig=bpy.data.objects.new("Fish swim",None)
    geo.objects.link(rig)
    stations=np.array(json.loads((work/"stations.json").read_text("utf-8")))

    def world(u,v,y=0):
        return ((u-.5)*4, y, (.5-v)*4)
    def create(name,verts,faces,src,atlas,material):
        mesh=bpy.data.meshes.new(name)
        mesh.from_pydata(verts,[],faces)
        mesh.update()
        obj=bpy.data.objects.new(name,mesh)
        geo.objects.link(obj)
        obj.parent=rig
        mesh.materials.append(material)
        for poly in mesh.polygons:
            poly.use_smooth=True
        for label,values in (("SourceUV",src),("BakeUV",atlas)):
            layer=mesh.uv_layers.new(name=label)
            layer.data.foreach_set("uv",np.asarray(values,dtype=np.float32).ravel())
        mesh.uv_layers.active_index=1
        mesh.uv_layers[1].active_render=True
        return obj

    def source_material(name,filename,opaque):
        mat=bpy.data.materials.new(name)
        mat.use_nodes=True
        ns,ls=mat.node_tree.nodes,mat.node_tree.links
        ns.clear()
        uv=ns.new("ShaderNodeUVMap"); uv.uv_map="SourceUV"
        tex=ns.new("ShaderNodeTexImage")
        tex.image=bpy.data.images.load(str(work/filename))
        tex.extension="CLIP"
        ls.new(uv.outputs["UV"],tex.inputs["Vector"])
        emit=ns.new("ShaderNodeEmission")
        out=ns.new("ShaderNodeOutputMaterial")
        ls.new(emit.outputs[0],out.inputs["Surface"])
        target=ns.new("ShaderNodeTexImage")
        return mat,tex,emit,target,opaque
    body_mat=source_material("Body projection","body.png",True)
    fin_mat=source_material("Fin projection","fins.png",False)

    # Elliptical cross sections form a closed, tapered body.
    verts=[]; uv=[]
    rings,segments=100,48
    for i in range(rings):
        t=i/(rings-1)
        u=stations[0,0]+t*(stations[-1,0]-stations[0,0])
        top=np.interp(u,stations[:,0],stations[:,1])
        bottom=np.interp(u,stations[:,0],stations[:,2])
        mid=(top+bottom)*.5
        radius=(bottom-top)*.5
        depth=.25*max(.015,math.sin(math.pi*t))**.65
        for j in range(segments):
            angle=2*math.pi*j/segments
            v=mid-radius*math.cos(angle)
            verts.append(world(u,v,depth*math.sin(angle)))
            uv.append((u,1-v))
    faces=[]; src=[]; dst=[]
    for i in range(rings-1):
        for j in range(segments):
            k=(j+1)%segments
            ids=[i*segments+j,(i+1)*segments+j,(i+1)*segments+k,i*segments+k]
            faces.append(ids)
            src.extend(uv[v] for v in ids)
            dst.extend([(.015+.47*i/(rings-1),.025+.45*j/segments),
                        (.015+.47*(i+1)/(rings-1),.025+.45*j/segments),
                        (.015+.47*(i+1)/(rings-1),.025+.45*(j+1)/segments),
                        (.015+.47*i/(rings-1),.025+.45*(j+1)/segments)])
    # Close the small nose and tail ends.
    for i,order in ((0,list(reversed(range(segments)))),(rings-1,list(range(segments)))):
        ids=[i*segments+j for j in order]
        faces.append(ids); src.extend(uv[v] for v in ids)
        cx=.025 if i==0 else .475
        dst.extend((cx+.006*math.cos(2*math.pi*j/segments),
                    .5+.006*math.sin(2*math.pi*j/segments)) for j in order)
    body=create("SM_Fish_body",verts,faces,src,dst,body_mat[0])
    # Near the snout a side photograph stretches across the front of the
    # loft. Blend it into a smooth pearl color before baking that region.
    blend=body.data.color_attributes.new(name="NoseBlend",type="FLOAT_COLOR",domain="POINT")
    values=[]
    for x,y,z in verts:
        u=x/4+.5
        t=max(0,min(1,(u-.939)/.029))
        t=t*t*(3-2*t)
        values.extend((t,t,t,1))
    blend.data.foreach_set("color",np.asarray(values,dtype=np.float32))
    ns,ls=body_mat[0].node_tree.nodes,body_mat[0].node_tree.links
    attr=ns.new("ShaderNodeVertexColor"); attr.layer_name="NoseBlend"
    nose=ns.new("ShaderNodeMixRGB"); nose.name="Nose color"
    ls.new(attr.outputs["Color"],nose.inputs[0])
    ls.new(body_mat[1].outputs["Color"],nose.inputs[1])
    nose.inputs[2].default_value=(.72,.57,.40,1)

    # A corrugated fin membrane follows the traced outline and the fin rays.
    # Transparent pixels are removed by the baked alpha channel.
    verts=[]; uv=[]; faces=[]; src=[]; dst=[]
    n=241
    fin_image=fin_mat[1].image
    fw,fh=fin_image.size
    raw=np.empty(fw*fh*4,dtype=np.float32)
    fin_image.pixels.foreach_get(raw)
    alpha=raw.reshape(fh,fw,4)[:,:,3]
    for j in range(n):
        v=j/(n-1)
        for i in range(n):
            u=i/(n-1)
            du,dv=u-.50,v-.435
            r=math.hypot(du,dv)
            angle=math.atan2(dv,du)
            fold=.22*r*math.sin(42*angle+5*r)
            curve=.07*r*math.sin(9*angle)
            verts.append(world(u,v,fold+curve))
            uv.append((u,1-v))
    for j in range(n-1):
        for i in range(n-1):
            # Keep only cells intersecting the fin mask. Blender image rows
            # begin at the bottom, while the mesh rows begin at the top.
            x0,x1=int(i*fw/(n-1)),int((i+1)*fw/(n-1))+1
            y0,y1=int((n-2-j)*fh/(n-1)),int((n-1-j)*fh/(n-1))+1
            if alpha[y0:y1,x0:x1].max()<.01:
                continue
            ids=[j*n+i,(j+1)*n+i,(j+1)*n+i+1,j*n+i+1]
            faces.append(ids)
            src.extend(uv[k] for k in ids)
            dst.extend((.515+.47*uv[k][0],.02+.96*uv[k][1]) for k in ids)
    used=sorted({v for face in faces for v in face})
    remap={old:new for new,old in enumerate(used)}
    verts=[verts[v] for v in used]
    faces=[[remap[v] for v in face] for face in faces]
    del raw,alpha
    fins=create("SM_Fish_fins",verts,faces,src,dst,fin_mat[0])
    objects=[body,fins]
    # Domed eyes remain round in the turn instead of projecting a pupil
    # across the curvature of the head.
    def solid(name,color):
        m=bpy.data.materials.new(name); m.use_nodes=True
        ns,ls=m.node_tree.nodes,m.node_tree.links
        ns.clear()
        e=ns.new("ShaderNodeEmission"); e.inputs["Color"].default_value=(*color,1)
        o=ns.new("ShaderNodeOutputMaterial"); ls.new(e.outputs[0],o.inputs["Surface"])
        return m
    eye_mat=bpy.data.materials.new("Photographic eye")
    eye_mat.use_nodes=True
    ns,ls=eye_mat.node_tree.nodes,eye_mat.node_tree.links
    ns.clear()
    eye_tex=ns.new("ShaderNodeTexImage")
    eye_tex.image=bpy.data.images.load(str(work/"reference.png"),check_existing=False)
    eye_tex.image.pack()
    eye_emit=ns.new("ShaderNodeEmission")
    ls.new(eye_tex.outputs["Color"],eye_emit.inputs["Color"])
    eye_out=ns.new("ShaderNodeOutputMaterial")
    ls.new(eye_emit.outputs[0],eye_out.inputs["Surface"])
    def dome(name,center,scale,normal,material):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=32,ring_count=16,location=(0,0,0))
        obj=bpy.context.object
        for col in list(obj.users_collection):
            col.objects.unlink(obj)
        geo.objects.link(obj)
        obj.name=name; obj.parent=rig
        obj.location=center
        obj.rotation_mode="QUATERNION"
        obj.rotation_quaternion=Vector(normal).normalized().to_track_quat("Z","Y")
        obj.scale=scale
        obj.data.materials.append(material)
        for f in obj.data.polygons: f.use_smooth=True
        return obj
    for side in (-1,1):
        u,v=.918,.354
        t=(u-stations[0,0])/(stations[-1,0]-stations[0,0])
        top=np.interp(u,stations[:,0],stations[:,1])
        bottom=np.interp(u,stations[:,0],stations[:,2])
        d=.25*math.sin(math.pi*t)**.65
        d*=math.sqrt(max(0,1-((v-(top+bottom)/2)/((bottom-top)/2))**2))
        normal=Vector((.24,side,.12)).normalized()
        center=Vector(world(u,v,side*d))
        eye=dome("SM_Eye",center+normal*.008,(.080,.080,.025),normal,eye_mat)
        # Planar UVs on the dome retain the photographed iris and highlights.
        flip=1 if (eye.rotation_quaternion @ Vector((1,0,0))).x>0 else -1
        layer=eye.data.uv_layers.active
        for loop in eye.data.loops:
            co=eye.data.vertices[loop.vertex_index].co
            layer.data[loop.index].uv=(u+flip*co.x*.020,1-v+co.y*.020)
    mats=[body_mat,fin_mat]
    scene.render.engine="CYCLES"
    scene.cycles.samples=1
    scene.render.bake.margin=2
    scene.render.bake.use_clear=True
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objects:
        obj.select_set(True)
    bpy.context.view_layer.objects.active=body
    maps=[]
    for channel in ("Color","Alpha"):
        image=bpy.data.images.new("Bake "+channel,2048,2048,float_buffer=True)
        for mat,tex,emit,target,opaque in mats:
            ns,ls=mat.node_tree.nodes,mat.node_tree.links
            target.image=image
            ns.active=target
            if channel=="Color":
                color=ns.get("Nose color")
                ls.new(color.outputs[0] if color else tex.outputs["Color"],emit.inputs["Color"])
            elif opaque:
                for link in list(emit.inputs["Color"].links):
                    ls.remove(link)
                emit.inputs["Color"].default_value=(1,1,1,1)
            else:
                ls.new(tex.outputs["Alpha"],emit.inputs["Color"])
        bpy.ops.object.bake(type="EMIT")
        pixels=np.empty(2048*2048*4,dtype=np.float32)
        image.pixels.foreach_get(pixels)
        maps.append(pixels.reshape(-1,4))
    rgba=maps[0].copy()
    rgba[:,3]=np.clip(maps[1][:,0],0,1)
    baked=bpy.data.images.new("Baked fish",2048,2048,alpha=True,float_buffer=True)
    baked.alpha_mode="STRAIGHT"
    baked.pixels.foreach_set(rgba.ravel())
    scene.view_settings.view_transform="Standard"
    scene.render.image_settings.file_format="PNG"
    scene.render.image_settings.color_mode="RGBA"
    baked.save_render(str(work/"baked.png"),scene=scene)
    del maps,rgba,pixels
    image=bpy.data.images.load(str(work/"baked.png"),check_existing=False)
    image.pack()
    mat=bpy.data.materials.new("Baked reference")
    mat.use_nodes=True
    ns,ls=mat.node_tree.nodes,mat.node_tree.links
    ns.clear()
    uvnode=ns.new("ShaderNodeUVMap"); uvnode.uv_map="BakeUV"
    tex=ns.new("ShaderNodeTexImage"); tex.image=image
    ls.new(uvnode.outputs["UV"],tex.inputs["Vector"])
    emit=ns.new("ShaderNodeEmission"); ls.new(tex.outputs["Color"],emit.inputs["Color"])
    transparent=ns.new("ShaderNodeBsdfTransparent")
    mix=ns.new("ShaderNodeMixShader")
    ls.new(tex.outputs["Alpha"],mix.inputs[0])
    ls.new(transparent.outputs[0],mix.inputs[1])
    ls.new(emit.outputs[0],mix.inputs[2])
    out=ns.new("ShaderNodeOutputMaterial")
    ls.new(mix.outputs[0],out.inputs["Surface"])
    for obj in objects:
        obj.data.materials.clear()
        obj.data.materials.append(mat)
        coords=np.array([v.co[:] for v in obj.data.vertices],dtype=np.float32)
        weight=np.clip((1.85-coords[:,0])/3.7,0,1)**1.6
        wave=coords[:,0]*3.2+coords[:,2]*.7
        obj.shape_key_add(name="Basis")
        for name,phase in (("Wave sin",np.sin(wave)),("Wave cos",np.cos(wave))):
            key=obj.shape_key_add(name=name)
            key.slider_min=-1
            shaped=coords.copy()
            shaped[:,1]+=.32*weight*phase
            shaped[:,2]+=.035*weight*phase
            key.data.foreach_set("co",shaped.ravel())
    def smooth(t):
        return t*t*(3-2*t)
    def yaw_at(i):
        if i<36: return 0
        if i<84: return math.pi*smooth((i-36)/47)
        if i<120: return math.pi
        return math.pi+math.pi*smooth((i-120)/47)
    anchors={"canvas":[256,192],"origin":[128,96],"mouths":[]}
    mouth=Vector(world(.976,.364))
    for i in range(168):
        phase=i*2*math.pi/24
        yaw=yaw_at(i)+.055*math.sin(phase)
        rig.rotation_euler[2]=yaw
        rig.keyframe_insert(data_path="rotation_euler",frame=i+1)
        for obj in objects:
            keys=obj.data.shape_keys.key_blocks
            for name,value in (("Wave sin",math.cos(phase)),("Wave cos",math.sin(phase))):
                keys[name].value=value
                keys[name].keyframe_insert(data_path="value",frame=i+1)
        mx=mouth.x*math.cos(yaw)
        anchors["mouths"].append([round(128+50*mx),round(96-50*mouth.z)])
    cam=bpy.data.objects.new("Side camera",bpy.data.cameras.new("Side camera"))
    scene.collection.objects.link(cam)
    cam.location=(0,-9,0)
    cam.rotation_euler=(-cam.location).to_track_quat("-Z","Y").to_euler()
    cam.data.type="ORTHO"; cam.data.ortho_scale=256/50
    scene.camera=cam
    scene.render.engine="BLENDER_EEVEE"
    scene.render.resolution_x=256; scene.render.resolution_y=192
    scene.render.resolution_percentage=100
    scene.render.filter_size=.5
    scene.render.film_transparent=True
    scene.frame_start=1; scene.frame_end=168
    scene.frame_set(1)
    bpy.ops.wm.save_as_mainfile(filepath=str(work/"fish.blend"))
    # Larger side view for visual inspection.
    scene.render.resolution_x=1200; scene.render.resolution_y=1200
    cam.data.ortho_scale=4.15
    scene.render.filepath=str(work/"hero.png")
    bpy.ops.render.render(write_still=True)
    scene.render.resolution_x=256; scene.render.resolution_y=192
    cam.data.ortho_scale=256/50
    (work/"raw").mkdir(exist_ok=True)
    for i in range(168):
        scene.frame_set(i+1)
        scene.render.filepath=str(work/"raw"/f"{i:03d}.png")
        bpy.ops.render.render(write_still=True)
    (work/"anchors.json").write_text(json.dumps(anchors),"utf-8")

if __name__=="__main__":
    main()
