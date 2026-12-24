// Capture the upstream vertex shaders' evaluated world positions for Blender.
import {BODY_VERT, FIN_VERT, BODY_FRAG, FIN_FRAG} from './shaders.js';

const PARTS = [
  {name:'body',nu:144,nv:80},
  {name:'caudal',fin:0,nu:42,nv:144},
  {name:'dorsal',fin:1,nu:30,nv:80},
  {name:'anal',fin:2,nu:30,nv:96},
  {name:'pelvicL',fin:4,side:1,nu:28,nv:12},
  {name:'pelvicR',fin:4,side:-1,nu:28,nv:12},
  {name:'pectoralL',fin:3,side:1,nu:18,nv:24},
  {name:'pectoralR',fin:3,side:-1,nu:18,nv:24},
];
const RECTS=[[0,0,256,128],[256,0,256,128],[0,128,128,128],[128,128,128,128],
  [256,128,64,64],[320,128,64,64],[384,128,64,64],[448,128,64,64]];

export function createCapture(fish, bake=false, scale=1) {
  const canvas=document.createElement('canvas');
  const width=512*scale,height=256*scale,rects=RECTS.map(r=>r.map(x=>x*scale));
  canvas.width=width;canvas.height=height;
  const gl=canvas.getContext('webgl2',{alpha:true,premultipliedAlpha:false,preserveDrawingBuffer:true});
  if (!gl) throw Error('WebGL2 is required for geometry capture');
  function shader(type,source) {
    const s=gl.createShader(type);
    gl.shaderSource(s,source);gl.compileShader(s);
    if (!gl.getShaderParameter(s,gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(s));
    return s;
  }
  const fragment=shader(gl.FRAGMENT_SHADER,`#version 300 es
    precision highp float;
    out vec4 color;
    void main(){color=vec4(0.0);}`);
  const programs=new Map();
  function program(fin) {
    const key=fin===undefined?'body':String(fin);
    if (programs.has(key)) return programs.get(key);
    let source=(fin===undefined?BODY_VERT:FIN_VERT)
      .replace(/\battribute\b/g,'in').replace(/\bvarying\b/g,'out');
    if(fin!==undefined && !bake) {
      source=source.replace('in vec2 aP;', 'in vec2 aRaw; vec2 aP;')
        .replace('void main(){','void originalMain(){');
      const edge=[.86,.86,.87,.95,.93][fin];
      const rays=[46,26,32,11,9][fin];
      const seed=[1.3,4.1,7.7,3.3,2.2][fin];
      const margin=fin<3 ? `
        float gA=a*${rays}.0*0.9+1.2*vnoise(vec2(a*${rays}.0*0.2, ${seed}+2.0));
        float gB=a*${rays}.0*0.3+0.8*vnoise(vec2(a*6.0, ${seed}+4.0));
        float xa=2.0*fract(gA)-1.0, xb=2.0*fract(gB)-1.0;
        float lobes=(0.008+0.016*hash11(floor(gA)+${seed}))*(sqrt(max(0.0,1.0-xa*xa))-1.0)
                  +(0.016+0.026*hash11(floor(gB)*1.7+${seed}))*(sqrt(max(0.0,1.0-xb*xb))-1.0);
        float cid=floor(gB+0.5);
        float tear=step(0.86,hash11(cid*3.1+${seed}))*(0.015+0.04*hash11(cid*1.7+${seed}))*smoothstep(0.12,0.0,abs(gB-cid));
        float edge=${edge}+0.06*(vnoise(vec2(a*${rays}.0*0.1,3.1+${seed}))-0.5)
          +0.02*(vnoise(vec2(a*${rays}.0*0.4,7.3+${seed}))-0.5)+lobes-tear;
        float nickC=a*${rays}.0*1.5+0.5*vnoise(vec2(a*9.0,${seed}+6.0));
        edge-=step(0.86,hash11(floor(nickC)*2.17+${seed}*4.3))*(0.012+0.028*hash11(floor(nickC)+${seed}))*smoothstep(0.3,0.0,abs(fract(nickC)-0.5));
      ` : fin===3 ? `
        float edge=${edge}+0.05*(vnoise(vec2(a*6.0,${seed}))-0.5)
          +0.05*(vnoise(vec2(a*23.0,${seed}+2.0))-0.5)+0.02*sin(a*47.0+${seed});
      ` : 'float edge=0.96;';
      source+=`\nvoid main(){float a=aRaw.y; ${margin}
        aP=vec2(aRaw.x*edge,a);originalMain();}\n`;
    }
    const prefix='#version 300 es\nprecision highp float;\nprecision highp int;\n'
      +(fin===undefined?'':'#define FIN '+fin+'\n')
      +'uniform mat4 projectionMatrix; uniform mat4 viewMatrix;\n';
    const vert=shader(gl.VERTEX_SHADER,prefix+source);
    const p=gl.createProgram();
    gl.attachShader(p,vert);gl.attachShader(p,fragment);
    gl.transformFeedbackVaryings(p,['vW'],gl.INTERLEAVED_ATTRIBS);
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p,gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(p));
    gl.deleteShader(vert);
    const uniforms=[];
    for(let i=0;i<gl.getProgramParameter(p,gl.ACTIVE_UNIFORMS);i++) {
      const info=gl.getActiveUniform(p,i);
      uniforms.push({name:info.name.replace(/\[0\]$/,''),type:info.type,
        location:gl.getUniformLocation(p,info.name)});
    }
    const result={p,uniforms,ap:gl.getAttribLocation(p,fin===undefined||bake?'aP':'aRaw')};
    programs.set(key,result);return result;
  }
  const identity=new Float32Array(16);
  for(let i=0;i<4;i++)identity[i*5]=1;
  const parts=PARTS.map(part=>{
    const points=new Float32Array((part.nu+1)*(part.nv+1)*2);
    let k=0;
    for(let i=0;i<=part.nu;i++) for(let j=0;j<=part.nv;j++) {
      points[k++]=i/part.nu;points[k++]=j/part.nv;
    }
    const input=gl.createBuffer(),output=gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER,input);gl.bufferData(gl.ARRAY_BUFFER,points,gl.STATIC_DRAW);
    gl.bindBuffer(gl.TRANSFORM_FEEDBACK_BUFFER,output);
    gl.bufferData(gl.TRANSFORM_FEEDBACK_BUFFER,points.length/2*12,gl.STREAM_READ);
    const indices=new Uint32Array(part.nu*part.nv*6);
    k=0;
    for(let i=0;i<part.nu;i++) for(let j=0;j<part.nv;j++) {
      const a=i*(part.nv+1)+j,b=a+part.nv+1;
      indices.set([a,a+1,b,b,a+1,b+1],k);k+=6;
    }
    const elements=gl.createBuffer();
    gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,elements);
    gl.bufferData(gl.ELEMENT_ARRAY_BUFFER,indices,gl.STATIC_DRAW);
    return {...part,input,output,elements,indexCount:indices.length,count:points.length/2,program:program(part.fin)};
  });
  const feedback=gl.createTransformFeedback(),vao=gl.createVertexArray();
  gl.bindVertexArray(vao);
  const result=new Float32Array(parts.reduce((n,p)=>n+p.count*3,0));
  function bakeProgram(fin) {
    const prefix='#version 300 es\nprecision highp float;\nprecision highp int;\n'
      +(fin===undefined?'':'#define FIN '+fin+'\n');
    const vertex=(fin===undefined?BODY_VERT:FIN_VERT)
      .replace(/\battribute\b/g,'in').replace(/\bvarying\b/g,'out')
      .replace('gl_Position = projectionMatrix*viewMatrix*vec4(W, 1.0);',
               'gl_Position = vec4(aP*2.0-1.0,0.0,1.0);');
    let frag=(fin===undefined?BODY_FRAG:FIN_FRAG)
      .replace(/\bvarying\b/g,'in').replace(/texture2D\(/g,'texture(');
    if(fin!==undefined) {
      frag=frag.split('\n').filter(line=>!line.includes('ivec2 px =') &&
        !line.includes('texelFetch(uOpaqueDepth') && !line.includes('texelFetch(uPrevDepth')).join('\n');
      const end=frag.indexOf('if (aEff < 0.004) discard;');
      if(end<0)throw Error('Cannot locate fin shader output');
      frag=frag.slice(0,end)+'gl_FragColor=vec4(display(lit),aEff);\n}';
    }
    const display='return pow(mix(aces(c), hp, 0.75), vec3(1.0/2.2));';
    if(!frag.includes(display))throw Error('Cannot locate shader display transform');
    frag=frag.replace(display,`vec3 outCol=pow(mix(aces(c),hp,0.75),vec3(1.0/2.2));
      float blue=smoothstep(.035,.42,outCol.b-outCol.r);
      return clamp(mix(vec3(dot(outCol,vec3(.27,.58,.15))),outCol,1.16)
        *mix(vec3(1.06,1.,1.02),vec3(.7,1.34,1.42),blue),0.,1.); `);
    const vs=shader(gl.VERTEX_SHADER,prefix+'uniform mat4 projectionMatrix; uniform mat4 viewMatrix;\n'+vertex);
    const fs=shader(gl.FRAGMENT_SHADER,prefix+'uniform vec3 cameraPosition;\nout vec4 fragColor;\n#define gl_FragColor fragColor\n'+frag);
    const p=gl.createProgram();gl.attachShader(p,vs);gl.attachShader(p,fs);gl.linkProgram(p);
    if(!gl.getProgramParameter(p,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(p));
    gl.deleteShader(vs);gl.deleteShader(fs);
    const uniforms=[];
    for(let i=0;i<gl.getProgramParameter(p,gl.ACTIVE_UNIFORMS);i++) {
      const info=gl.getActiveUniform(p,i);
      uniforms.push({name:info.name.replace(/\[0\]$/,''),type:info.type,
        location:gl.getUniformLocation(p,info.name)});
    }
    return {p,uniforms,ap:gl.getAttribLocation(p,'aP')};
  }
  const bakePrograms=bake?new Map():null;
  if(bake)for(const part of parts) {
    const key=part.fin??-1;
    if(!bakePrograms.has(key))bakePrograms.set(key,bakeProgram(part.fin));
  }
  function setUniforms(info,part) {
    gl.useProgram(info.p);
    const fin=part.fin;
    const cfg=fin===undefined?{}:{
      uRays:[46,26,32,11,9][fin],
      uRedBias:[.02,-.10,.14,-.5,.5][fin],
      uOpacity:[1,1,1,.07,.75][fin],uEdge:[.86,.86,.87,.95,.93][fin],
      uSeed:fin===3?(part.side===1?3.3:6.6):fin===4?(part.side===1?2.2:5.9):[1.3,4.1,7.7][fin],
      uTrans:[.9,.9,.9,1.6,1][fin],uLead:fin===4?1:0,uSideFade:fin<=2?1:0,
      uPathMax:fin===3?1.3:4,uGlow:fin===3?.16:0,
      uRed:fin===3?{x:.55,y:.62,z:.75}:{x:.89,y:.041,z:.024},
      uBlue:fin===3?{x:.50,y:.60,z:.78}:{x:.033,y:.206,z:.64},
      uPale:{x:.40,y:.52,z:.66}
    };
    for(const {name,type,location} of info.uniforms) {
      let value=cfg[name]??fish.uniforms[name]?.value;
      if(name==='uSide')value=part.side??1;
      if(name==='uFlap')value=fish.flap.phase.value;
      if(name==='uFlapAmp')value=fish.flap.amp.value;
      if(name==='uExposure')value=.70;
      if(name==='uPeel')value=0;
      if(name==='cameraPosition')value={x:0,y:0,z:4.75};
      if(type===gl.FLOAT_MAT4)gl.uniformMatrix4fv(location,false,identity);
      else if(type===gl.FLOAT && value!==undefined)gl.uniform1f(location,value);
      else if(type===gl.FLOAT_VEC3 && value) {
        const vectors=Array.isArray(value)?value:[value];
        gl.uniform3fv(location,new Float32Array(vectors.flatMap(v=>[v.x,v.y,v.z])));
      } else throw Error('Unhandled capture uniform '+name+' type '+type);
    }
  }
  function bakeAtlas() {
    gl.disable(gl.RASTERIZER_DISCARD);gl.disable(gl.DEPTH_TEST);
    gl.disable(gl.CULL_FACE);gl.disable(gl.BLEND);gl.disable(gl.DITHER);
    gl.viewport(0,0,width,height);gl.clearColor(0,0,0,0);gl.clear(gl.COLOR_BUFFER_BIT);
    for(let i=0;i<parts.length;i++) {
      const part=parts[i], [x,y,w,h]=rects[i];
      const info=bakePrograms.get(part.fin??-1);
      gl.viewport(x+2*scale,y+2*scale,w-4*scale,h-4*scale);
      setUniforms(info,part);
      gl.bindBuffer(gl.ARRAY_BUFFER,part.input);
      gl.enableVertexAttribArray(info.ap);gl.vertexAttribPointer(info.ap,2,gl.FLOAT,false,0,0);
      gl.bindBuffer(gl.ELEMENT_ARRAY_BUFFER,part.elements);
      gl.drawElements(gl.TRIANGLES,part.indexCount,gl.UNSIGNED_INT,0);
      gl.disableVertexAttribArray(info.ap);
    }
    const pixels=new Uint8Array(width*height*4);
    gl.readPixels(0,0,width,height,gl.RGBA,gl.UNSIGNED_BYTE,pixels);
    let binary='';
    for(let i=0;i<pixels.length;i+=32768)binary+=String.fromCharCode(...pixels.subarray(i,i+32768));
    return btoa(binary);
  }
  function capture() {
    let offset=0;
    gl.enable(gl.RASTERIZER_DISCARD);
    for(const part of parts) {
      const {p,uniforms,ap}=part.program;
      setUniforms(part.program,part);
      gl.bindBuffer(gl.ARRAY_BUFFER,part.input);
      gl.enableVertexAttribArray(ap);gl.vertexAttribPointer(ap,2,gl.FLOAT,false,0,0);
      gl.bindTransformFeedback(gl.TRANSFORM_FEEDBACK,feedback);
      gl.bindBufferBase(gl.TRANSFORM_FEEDBACK_BUFFER,0,part.output);
      gl.beginTransformFeedback(gl.POINTS);gl.drawArrays(gl.POINTS,0,part.count);gl.endTransformFeedback();
      gl.bindBufferBase(gl.TRANSFORM_FEEDBACK_BUFFER,0,null);
      gl.bindBuffer(gl.TRANSFORM_FEEDBACK_BUFFER,part.output);
      gl.getBufferSubData(gl.TRANSFORM_FEEDBACK_BUFFER,0,result,offset,part.count*3);
      gl.disableVertexAttribArray(ap);
      offset+=part.count*3;
    }
    gl.disable(gl.RASTERIZER_DISCARD);
    const error=gl.getError();
    if(error!==gl.NO_ERROR)throw Error('Geometry capture GL error '+error);
    const bytes=new Uint8Array(result.buffer);
    let binary='';
    for(let i=0;i<bytes.length;i+=32768)
      binary+=String.fromCharCode(...bytes.subarray(i,i+32768));
    return {data:btoa(binary),parts:PARTS,atlas:bake?bakeAtlas():undefined,
      layout:{width,height,padding:2*scale,rects}};
  }
  return capture;
}
