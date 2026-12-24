// Run the offline flasher and bundled writeFlash with simulated hardware only.
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const http=require('node:http'),{spawn}=require('node:child_process');
const {setTimeout:wait}=require('node:timers/promises');
const dist=path.join(__dirname,'../dist');
const manifest=JSON.parse(fs.readFileSync(path.join(dist,'manifest.json')));
const html=fs.readFileSync(path.join(dist,'BettaScape-S3-33867-v'+manifest.version+'-WebFlasher.html'),'utf8')
  .replace('  ready = true;','  window.api = loaderApi; window.runFlash = startFlash; ready = true;');
const candidates=[process.env.CHROME,'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  'C:/Program Files/Google/Chrome/Application/chrome.exe'].filter(Boolean);
const browserPath=candidates.find(fs.existsSync);
if(!browserPath)throw Error('Chrome 或 Edge 未找到');
const server=http.createServer((req,res)=>{
  res.writeHead(200,{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store'});
  res.end(html);
});
let proc,ws;
async function main(){
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  const resultDir=path.join(__dirname,'results');
  fs.mkdirSync(resultDir,{recursive:true});
  const profile=fs.mkdtempSync(path.join(resultDir,'webflasher-'));
  proc=spawn(browserPath,['--headless=new','--disable-background-networking','--no-first-run','--no-default-browser-check',
    '--disable-sync','--disable-extensions','--user-data-dir='+profile,'--remote-debugging-port=0','about:blank'],
    {windowsHide:true,stdio:'ignore'});
  const portFile=path.join(profile,'DevToolsActivePort');
  for(let i=0;i<120&&!fs.existsSync(portFile);i++)await wait(100);
  assert(fs.existsSync(portFile),'浏览器未启动调试端口');
  const port=fs.readFileSync(portFile,'utf8').split('\n')[0].trim();
  const tabs=await (await fetch('http://127.0.0.1:'+port+'/json/list')).json();
  ws=new WebSocket(tabs.find(t=>t.type==='page').webSocketDebuggerUrl);
  await new Promise((resolve,reject)=>{ws.onopen=resolve;ws.onerror=reject});
  let seq=0;const callbacks=new Map(),errors=[];
  ws.onmessage=e=>{
    const msg=JSON.parse(e.data);
    if(msg.method==='Runtime.exceptionThrown')errors.push(msg.params.exceptionDetails.text);
    if(callbacks.has(msg.id)){callbacks.get(msg.id)(msg);callbacks.delete(msg.id)}
  };
  const cdp=(method,params={})=>new Promise((resolve,reject)=>{
    callbacks.set(++seq,m=>m.error?reject(Error(m.error.message)):resolve(m.result));
    ws.send(JSON.stringify({id:seq,method,params}));
  });
  const js=async expression=>{
    const result=await cdp('Runtime.evaluate',{expression,awaitPromise:true,returnByValue:true});
    if(result.exceptionDetails)throw Error(result.exceptionDetails.exception?.description||result.exceptionDetails.text);
    return result.result.value;
  };
  await cdp('Runtime.enable');await cdp('Page.enable');
  await cdp('Page.addScriptToEvaluateOnNewDocument',{source:'Object.defineProperty(navigator,"serial",{value:{requestPort:async()=>({})}})'});
  await cdp('Page.navigate',{url:'http://127.0.0.1:'+server.address().port+'/'});
  for(let i=0;i<120&&!await js('Boolean(window.api&&window.runFlash)');i++)await wait(100);
  assert(await js('Boolean(window.api&&window.runFlash)'),'离线烧录页未完成初始化');
  assert.match(await js('document.querySelector(".warning").textContent'),/清空整片.*NVS.*Wi-Fi.*存档/);
  const runs=await js(`(async()=>{
    let mode,calls;
    window.confirm=message=>{calls.push(message);return mode!=='cancel'};
    api.Transport=class{getInfo(){return 'mock'}async disconnect(){}};
    api.ESPLoader=class extends api.ESPLoader{
      async main(){this.IS_STUB=mode!=='noStub';return mode==='wrong'?'ESP32':'ESP32-S3'}
      async eraseFlash(){calls.push('erase');if(mode==='eraseFailure')throw Error('Simulated erase failure')}
      _updateImageFlashParams(data){return data}
      async flashDeflBegin(bytes,compressed,address){calls.push([address,bytes]);return Math.ceil(compressed/this.FLASH_WRITE_SIZE)}
      async flashDeflBlock(){}
      async readReg(){return 0}
      async flashBegin(){}
      async flashDeflFinish(){calls.push('finish')}
      async hardReset(){calls.push('reset')}
    };
    const rows={};
    for(mode of ['wrong','noStub','cancel','eraseFailure','retry']){calls=[];await runFlash();rows[mode]=calls}
    return rows;
  })()`);
  assert.deepEqual(runs.wrong,[]);
  assert.deepEqual(runs.noStub,[]);
  assert.equal(runs.cancel.length,1);
  assert.match(runs.cancel[0],/33867.*\n\n.*清空整片 Flash.*NVS.*Wi-Fi.*存档/);
  assert.deepEqual(runs.eraseFailure,[...runs.cancel,'erase']);
  const files=Object.values(manifest.images).map(m=>[m.offset,Math.ceil(m.bytes/4)*4]);
  assert.deepEqual(runs.retry,[...runs.cancel,'erase',...files,'finish','reset']);
  assert.deepEqual(errors,[]);
  console.log('PASS chip and stub checks, cancel, erase failure, retry, full erase before 5 writes, reset');
}
const timer=setTimeout(()=>{proc?.kill();process.exit(2)},60000);
main().catch(e=>{console.error(e);process.exitCode=1}).finally(()=>{
  clearTimeout(timer);server.closeAllConnections();server.close();ws?.close();
  if(proc&&proc.exitCode===null)proc.kill();
});



