// Adapted from Betta Glow src/render.cjs (MIT upstream assets).
// Evaluate the original Deskworlds simulation along a closed 168-pose orbit.
import { createBetta } from './behaviour.js';
import { createRenderer } from './render.js';
import { createCapture } from './capture.js';

export function initialize(canvas, captureGeometry=false, bake=false, scale=1) {
  let seed = 33867;
  const random = () => {
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 4294967296;
  };
  const b = createBetta({random});
  const r = createRenderer(canvas, b, random);
  const capture = captureGeometry ? createCapture(b,bake,scale) : null;
  r.resize(256, 192, 256, 192, 200000);
  r.camera.position.set(0, 0, 4.75);
  r.camera.updateMatrixWorld();
  const pi = Math.PI, tau = 2*pi, smooth = x => x*x*(3-2*x);
  function motion(fish, i) {
    const side = Math.floor(i/84), local = i-side*84, turn = local >= 36;
    const u = turn ? (local-36)/48 : 0;
    const arc = smooth(Math.min(1,u*1.11));
    const phase = turn ? (48*u-12*smooth(u))/36 : local/36;
    const angle = phase*tau, wave = Math.sin(angle), bend = Math.sin(pi*arc);
    fish.pose({x:0,y:0,z:0,yaw:pi*(side+arc)+.12*wave,
      pitch:.07*wave+.17*bend*bend,roll:.14*wave-.13*bend*bend});
    fish.fish.yawRate = 1.12*bend;
    fish.fish.tailAmp = .54+.37*bend*bend;
    fish.fish.tailFreq = 5/6;
    fish.fish.tailPhase = angle+.37-tau*fish.fish.tailFreq/240;
    if (turn && u>.62) {
      const settle = smooth((u-.62)/.38);
      for (let j=0;j<fish.fish.kTurn.length;j++) fish.fish.kTurn[j] *= 1-.052*settle;
    }
    fish.step(1/240,r.camera.position);
    const v = fish.uniforms;
    v.uTime.value=1.8+.24*wave+.12*Math.sin(2*angle);
    v.uSwayT.value=1.4+.29*wave;
    v.uFlutter.value=.92+.1*Math.cos(angle);
    v.uSpread.value=1+.022*Math.sin(angle-.65);
    v.uPleat.value=1+.085*Math.cos(angle+.4);
    v.uWave.value=1+.07*wave;
    v.uBreath.value=.43*(1-Math.cos(2*angle));
    v.uOper.value=.4*(1-Math.cos(2*angle-1.3));
    v.uMouth.value=.18*v.uBreath.value;
    v.uOverlap.value=Math.cos(pi*(side+arc));
    fish.flap.phase.value=6*angle;
  }
  const sample = createBetta({random}), ticks = [], times = [];
  for (let k=0;k<=168*8;k++) {
    motion(sample,k/8);
    const pts=sample.uniforms.uSP.value.map(q=>q.clone().project(r.camera));
    ticks.push(pts.map(q=>[(q.x+.88*pts[0].x)*128,q.y*96]));
  }
  for (const start of [0,84]) {
    for (let i=0;i<36;i++) times.push((start+i)*8);
    const a=(start+36)*8, steps=48*8, cost=[0];
    for (let j=1;j<=steps;j++) {
      const prev=ticks[a+j-1];
      const speed=Math.max(...ticks[a+j].map(([x,y],k)=>Math.hypot(x-prev[k][0],y-prev[k][1])));
      const edge=Math.min(1,j/52,(steps-j)/52);
      cost.push(cost[j-1]+(1-edge)*.78+edge*(.32+speed));
    }
    let k=0;
    for (let j=0;j<48;j++) {
      const target=cost[steps]*j/48;
      while (k<steps && (cost[k]+cost[k+1])/2<target) k++;
      times.push(a+k);
    }
  }
  let next=0, previous=-1;
  return function frame(i, skip=false) {
    if (i<=previous || i<0 || i>=168) throw Error('Frames must be requested in increasing order');
    while (next<=times[i]) motion(b,next++/8);
    previous=i;
    if(skip)return true;
    r.render({cheap:true});
    const joints=b.uniforms.uSP.value.map(q=>q.clone().project(r.camera));
    const head=joints[0], tail=joints[joints.length-1];
    return {png:canvas.toDataURL('image/png').split(',')[1],
      head:[Math.round(head.x*128),Math.round(-head.y*96)],
      tail:[tail.x*128,-tail.y*96], tick:times[i]/8,
      geometry:capture ? capture() : undefined,
      spine:Object.fromEntries(['uSP','uST','uSU'].map(key=>
        [key,b.uniforms[key].value.map(v=>[v.x,v.y,v.z])]))};
  };
}
