// Render the pinned Deskworlds fish in headless Chrome via its DevTools API.
// Requires Node >= 22 and Chrome. No npm install or network access is needed.
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const zlib = require('node:zlib');
const {spawn} = require('node:child_process');
const root = path.resolve(__dirname, '..');
const args = process.argv.slice(2);
function option(name, fallback) {
  const i = args.indexOf(name);
  if (i < 0) return fallback;
  if (!args[i+1] || args[i+1].startsWith('--')) throw Error('Missing value for '+name);
  return args[i+1];
}
const out = path.resolve(option('--out', path.join(root,'verification','deskworlds-reference')));
const limit = Number(option('--limit','168'));
const start = Number(option('--start','0'));
const bake = args.includes('--bake');
const geometry = args.includes('--geometry') || bake;
const atlasScale=Number(option('--atlas-scale','1'));
if(![1,2,4].includes(atlasScale))throw Error('--atlas-scale must be 1, 2 or 4');
const chrome = option('--chrome', [
  process.env['PROGRAMFILES(X86)'] && path.join(process.env['PROGRAMFILES(X86)'],'Microsoft','Edge','Application','msedge.exe'),
  process.env.PROGRAMFILES && path.join(process.env.PROGRAMFILES,'Google','Chrome','Application','chrome.exe'),
  '/usr/bin/google-chrome', '/usr/bin/chromium'
].find(p => p && fs.existsSync(p)));
if (!chrome || !fs.existsSync(chrome)) throw Error('Chrome not found. Pass --chrome <executable>.');
if (!Number.isInteger(start) || !Number.isInteger(limit) || start<0 || start>=limit || limit>168)
  throw Error('Require 0 <= --start < --limit <= 168');
if (fs.existsSync(out) && fs.readdirSync(out).length) throw Error('Output directory must be empty: '+out);
fs.mkdirSync(path.join(out,'frames'),{recursive:true});
const reference = path.join(root,'reference','deskworlds');
const grade = 'col = sqrt(lin); float blue=smoothstep(.035,.42,col.b-col.r); col=clamp(mix(vec3(dot(col,vec3(.27,.58,.15))),col,1.16)*mix(vec3(1.06,1.,1.02),vec3(.7,1.34,1.42),blue),0.,1.);';
const server = http.createServer((req,res) => {
  const name = (req.url || '').split('?')[0];
  if (name === '/') {
    res.setHeader('Content-Type','text/html');
    return res.end(`<!doctype html><script type="importmap">{"imports":{"three":"/three.module.js"}}</script>
<canvas></canvas><script type="module">
import {initialize} from '/motion.js';
try {window.renderFrame=initialize(document.querySelector('canvas'),${geometry},${bake},${atlasScale});}
catch(error){window.rendererError=String(error.stack||error);}
</script>`);
  }
  if (!/^\/[a-z.]+\.js$/.test(name)) {res.writeHead(404);return res.end();}
  try {
    let data = fs.readFileSync(path.join(reference,name.slice(1)),'utf8');
    // Match the Betta Glow reef rendering settings.
    data=data.replace('col = sqrt(lin);',grade)
      .replace('moteScene.add(motes);','').replace('GRAIN: 0.03','GRAIN: 0.0')
      .replace('0.72, 0.06, 0.035','0.89, 0.041, 0.024')
      .replace('0.04, 0.20, 0.58','0.033, 0.206, 0.64')
      .replace('const EXPOSURE = 0.55','const EXPOSURE = 0.70');
    res.setHeader('Content-Type','text/javascript');res.end(data);
  } catch {res.writeHead(404);res.end();}
});
const sleep = ms => new Promise(resolve=>setTimeout(resolve,ms));
// Encode the bottom-up RGBA framebuffer as a straight-alpha PNG.
function atlasPng(bottomUp,width,height) {
  const stride=width*4;
  const pixels=Buffer.from(bottomUp,'base64');
  if(pixels.length!==stride*height)throw Error('Invalid atlas size');
  const rows=Buffer.alloc((stride+1)*height);
  for(let y=0;y<height;y++)
    pixels.copy(rows,y*(stride+1)+1,(height-1-y)*stride,(height-y)*stride);
  const table=new Uint32Array(256);
  for(let n=0;n<256;n++){let c=n;for(let k=0;k<8;k++)c=c&1?0xedb88320^(c>>>1):c>>>1;table[n]=c>>>0;}
  function chunk(type,data) {
    const tag=Buffer.from(type),body=Buffer.concat([tag,data]);
    let crc=0xffffffff;
    for(const b of body)crc=table[(crc^b)&255]^(crc>>>8);
    const out=Buffer.alloc(body.length+8);out.writeUInt32BE(data.length,0);
    body.copy(out,4);out.writeUInt32BE((crc^0xffffffff)>>>0,out.length-4);return out;
  }
  const header=Buffer.alloc(13);
  header.writeUInt32BE(width,0);header.writeUInt32BE(height,4);header[8]=8;header[9]=6;
  return Buffer.concat([Buffer.from([137,80,78,71,13,10,26,10]),chunk('IHDR',header),
    chunk('IDAT',zlib.deflateSync(rows,{level:3})),chunk('IEND',Buffer.alloc(0))]);
}
async function waitFor(fn, label) {
  for (let i=0;i<200;i++) {
    try {const value=await fn();if(value)return value;} catch {}
    await sleep(150);
  }
  throw Error('Timed out waiting for '+label);
}
async function connect(url) {
  const ws=new WebSocket(url);
  await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject;});
  let id=0;const pending=new Map();
  ws.onmessage=event=>{
    const msg=JSON.parse(event.data);
    if(msg.id && pending.has(msg.id)) {
      const {resolve,reject,timer}=pending.get(msg.id);clearTimeout(timer);pending.delete(msg.id);
      if(msg.error)reject(Error(JSON.stringify(msg.error)));else resolve(msg.result);
    }
  };
  function send(method,params={}) {
    return new Promise((resolve,reject)=>{
      const n=++id;
      const timer=setTimeout(()=>{pending.delete(n);reject(Error('CDP timeout: '+method));},180000);
      pending.set(n,{resolve,reject,timer});ws.send(JSON.stringify({id:n,method,params}));
    });
  }
  return {send,close:()=>ws.close()};
}
async function main() {
  const profile=fs.mkdtempSync(path.join(out,'.chrome-'));
  let child,cdp;
  try {
    await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
    child=spawn(chrome,['--headless=new','--no-first-run','--no-default-browser-check',
      '--disable-breakpad','--disable-crash-reporter',
      '--disable-background-networking','--enable-webgl','--enable-unsafe-swiftshader',
      '--use-gl=angle','--use-angle=swiftshader','--remote-debugging-port=0',
      '--user-data-dir='+profile,'about:blank'],{windowsHide:true,stdio:['ignore','ignore','pipe']});
    let spawnError, diagnostics='';
    child.on('error',err=>{spawnError=err;});
    child.stderr.on('data',chunk=>{diagnostics=(diagnostics+chunk).slice(-6000);});
    const port=await waitFor(()=>{
      const file=path.join(profile,'DevToolsActivePort');
      return fs.existsSync(file) && Number(fs.readFileSync(file,'utf8').split('\n')[0]);
    },'Chrome DevTools').catch(error=>{
      throw Error(error.message+'; exit='+child.exitCode+'; '+(spawnError || diagnostics));
    });
    const pages=await (await fetch('http://127.0.0.1:'+port+'/json/list')).json();
    cdp=await connect(pages.find(p=>p.type==='page').webSocketDebuggerUrl);
    await cdp.send('Page.enable');
    await cdp.send('Page.navigate',{url:'http://127.0.0.1:'+server.address().port+'/'});
    async function evaluate(expression) {
      const r=await cdp.send('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});
      if(r.exceptionDetails)throw Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
      return r.result.value;
    }
    await waitFor(()=>evaluate("typeof window.renderFrame === 'function' || !!window.rendererError"),'renderer initialization');
    const initializationError=await evaluate('window.rendererError');
    if(initializationError)throw Error(initializationError);
    const anchors={canvas:[256,192],origin:[128,96],mouths:[],tails:[],ticks:[]}, spine=[];
    let geometryFile, geometryParts, geometryStride;
    if(geometry)geometryFile=fs.openSync(path.join(out,'geometry.bin'),'wx');
    if(bake)fs.mkdirSync(path.join(out,'atlas'));
    let atlasLayout;
    try {
    if(start)await evaluate(`(()=>{for(let i=0;i<${start};i++)window.renderFrame(i,true);return true})()`);
    for(let i=start;i<limit;i++) {
      const frame=await evaluate('window.renderFrame('+i+')');
      if(!frame || !frame.png)throw Error('Missing frame '+i);
      fs.writeFileSync(path.join(out,'frames',String(i).padStart(3,'0')+'.png'),Buffer.from(frame.png,'base64'));
      anchors.mouths.push([128+frame.head[0],96+frame.head[1]]);
      anchors.tails.push(frame.tail);anchors.ticks.push(frame.tick);
      spine.push(frame.spine);
      if(geometry) {
        const bytes=Buffer.from(frame.geometry.data,'base64');
        if(!geometryParts){geometryParts=frame.geometry.parts;geometryStride=bytes.length;}
        if(bytes.length!==geometryStride)throw Error('Inconsistent geometry frame size');
        fs.writeSync(geometryFile,bytes);
        if(bake) {
          atlasLayout=frame.geometry.layout;
          fs.writeFileSync(path.join(out,'atlas',String(i).padStart(3,'0')+'.png'),
            atlasPng(frame.geometry.atlas,atlasLayout.width,atlasLayout.height));
        }
      }
      if(i%12===0 || i===limit-1)console.log('Rendered',i+1,'/',limit);
    }
    } finally {if(geometryFile!==undefined)fs.closeSync(geometryFile);}
    fs.writeFileSync(path.join(out,'anchors.json'),JSON.stringify(anchors,null,2)+'\n');
    fs.writeFileSync(path.join(out,'spine.json'),JSON.stringify(spine)+'\n');
    if(geometry)fs.writeFileSync(path.join(out,'geometry.json'),JSON.stringify({
      format:'float32-le-world-xyz',startFrame:start,frames:limit-start,frameBytes:geometryStride,parts:geometryParts,
      ...(bake?{atlas:atlasLayout}:{})
    },null,2)+'\n');
    console.log('Output:',out);
  } finally {
    cdp?.close();child?.kill();server.close();
    // Chrome may still hold profile files briefly on Windows.
    await sleep(800);
    try {
      if (fs.realpathSync(path.dirname(profile))===fs.realpathSync(out) &&
          path.basename(profile).startsWith('.chrome-'))
        fs.rmSync(profile,{recursive:true,force:true,maxRetries:5,retryDelay:250});
    } catch {}
  }
}
main().catch(err=>{console.error(err);process.exitCode=1;});
