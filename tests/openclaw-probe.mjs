// Node + real helper process. No gateway or package downloads.
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import { resolve } from "node:path";

const spec=JSON.parse(readFileSync(0,"utf8"));
const url=pathToFileURL(resolve(spec.load.paths[0],"index.mjs"));
const plugin=(await import(url.href)).default;
const cfg=spec.entries[plugin.id].config;
const hooks={};
plugin.register({pluginConfig:cfg,on:(name,fn)=>{hooks[name]=fn;}});
const mode=process.argv[2];
const ctx={agentId:cfg.agentId,sessionKey:cfg.sessionKey,sessionId:"sample",
           workspaceDir:process.cwd(),runId:"run1",messageProvider:"webchat"};
const event={currentUserMessage:"sample prompt is private"};
const before=hooks.before_prompt_build;
assert.equal(typeof before,"function");
if(mode==="filters"){
  for(const patch of [{agentId:"wrong"},{sessionKey:"group"},{runId:null},{jobId:"run"},
       {workspaceDir:"relative"},{workspaceDir:resolve(process.cwd(),"elsewhere")},
       {turnTainted:true},{messageProvider:"telegram"},{channelId:"discord"}]){
    assert.equal(await before(event,{...ctx,...patch}),undefined);
  }
}else if(mode==="discover"){
  assert.equal(await before(event,ctx),undefined);
}else{
  const result=await before(event,ctx);
  assert(result.prependContext.includes("Continue for Models"));
  assert(!result.prependContext.includes("sample prompt is private"));
  const sessions=[{agentId:cfg.agentId,sessionKey:cfg.sessionKey}];
  await hooks.run_stopped({sessions,runIds:[mode==="stop"?"run1":"wrong"]});
}
