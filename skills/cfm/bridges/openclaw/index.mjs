// Explicit opt-in only. The trusted host supplies immutable config and a local session.
// No HTTP client, model credentials, prompt logging, shell or automatic installation.
import { execFile } from "node:child_process";
import { createHash } from "node:crypto";
import { dirname, isAbsolute, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here=dirname(fileURLToPath(import.meta.url));
const helper=resolve(here,"..","..","scripts","prompt.py");
const key=s=>createHash("sha256").update(s,"utf8").digest("hex");
const localChannel=s=>s==null||["cli","tui","webchat","desktop","local"].includes(s);
const nonempty=s=>typeof s==="string" && s.length>0 && s.length<=1024;
function canonical(s){
  const path=resolve(s);
  return process.platform==="win32"?path.toLowerCase():path;
}
function send(cfg,input) {
  const env={};
  for(const k of ["SystemRoot","WINDIR","LANG","LC_ALL","TMPDIR","TEMP","TMP"]) {
    if(process.env[k])env[k]=process.env[k];
  }
  return new Promise(done=>{
    const args=["-I","-B","-X","utf8",helper,"openclaw",cfg.binding];
    const child=execFile(cfg.python,args,{cwd:cfg.root,env,encoding:"utf8",
      shell:false,timeout:3500,maxBuffer:65536,windowsHide:true},(err,out)=>{
      if(err)return done(undefined);
      try {
        const text=JSON.parse(out)?.prependContext;
        done(typeof text==="string"&&text.length<=16384?{prependContext:text}:undefined);
      } catch {done(undefined);}
    });
    child.stdin?.on("error",()=>done(undefined));
    child.stdin?.end(JSON.stringify(input));
  }).catch(()=>undefined);
}

export default {
  id:"cfm-local",
  name:"Continue for Models",
  description:"Receive the opt-in CFM switch in a designated local OpenClaw session.",
  register(api){
    const c=api.pluginConfig;
    if(!c||![c.root,c.python,c.agentId,c.sessionKey,c.binding].every(nonempty)||
       !isAbsolute(c.root)||!isAbsolute(c.python)||!/^[0-9a-f]{64}$/.test(c.binding)||
       c.sessionKey!=="agent:"+c.agentId+":main")return;
    let latest;
    api.on("before_prompt_build",async(event,ctx)=>{
      if(!ctx||ctx.agentId!==c.agentId||ctx.sessionKey!==c.sessionKey||
         !nonempty(ctx.sessionId)||!nonempty(ctx.runId)||!nonempty(ctx.workspaceDir)||
         !isAbsolute(ctx.workspaceDir)||canonical(ctx.workspaceDir)!==canonical(c.root)||
         ctx.jobId||ctx.turnTainted===true||!localChannel(ctx.channel)||!localChannel(ctx.messageProvider)||
         !localChannel(ctx.channelId))return;
      // Forward only a canonical stop signal or an input marker, never the prompt/history.
      const stopped=typeof event?.currentUserMessage==="string" &&
        /^(?:停|停止|暂停|暂停任务|停止任务|关闭持续模式|暂停持续模式|结束任务|取消任务|stop|pause|cancel|stop persistent mode|pause persistent mode)[。.!！]*$/i.test(event.currentUserMessage.trim());
      const base={cwd:c.root,session_id:key(JSON.stringify([c.agentId,c.sessionKey,ctx.sessionId])),
                  turn_id:key(ctx.runId)};
      latest=base;
      const data=await send(c,{...base,hook_event_name:"UserPromptSubmit",prompt:stopped?"stop":"input"});
      if(latest!==base)return;
      ctx.hookInvocation?.assertActive?.();
      return data;
    });
    api.on("run_stopped",async event=>{
      if(!latest||!Array.isArray(event?.sessions)||!Array.isArray(event.runIds)||
         !event.sessions.some(s=>s?.sessionKey===c.sessionKey&&s.agentId===c.agentId)||
         !event.runIds.some(id=>nonempty(id)&&key(id)===latest.turn_id))return;
      const base=latest;
      latest=undefined;
      await send(c,{...base,hook_event_name:"Interrupt"});
    });
  }
};
