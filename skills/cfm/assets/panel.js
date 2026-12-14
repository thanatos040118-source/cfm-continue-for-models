"use strict";
const $=id=>document.getElementById(id);
const list=s=>Array.from(document.querySelectorAll(s));
const names={codex:"Codex",claude:"Claude Code",antigravity:"Antigravity",dsh:"DSH",workbuddy:"WorkBuddy",hermes:"Hermes",openclaw:"OpenClaw"};
const paths={codex:".codex/hooks.json",claude:".claude/settings.local.json",antigravity:".agents/hooks.json",
  dsh:".verify-and-continue/dsh-hooks.json",hermes:".verify-and-continue/hermes-hooks.yaml",
  workbuddy:".verify-and-continue/workbuddy-hooks.json",
  openclaw:".verify-and-continue/openclaw-entry.json"};
const guides={
  dsh:"把下方项目加入 DSH 已启用的插件列表。需支持 @deepseek-ai/dsh-hooks-codex，请从当前项目根目录启动。",
  workbuddy:"仅在 WorkBuddy 支持命令钩子时手动合并到受信任的插件 hooks/hooks.json。保留已有项，重开项目。只有请求标识匹配才会尝试续跑。不支持时用 Skill 和仅本地检查器。",
  hermes:"仅用于本机交互会话。审阅并合并到当前 Hermes 配置的 hooks 段。保留已有条目，重开客户端并逐条核准。",
  openclaw:"仅用于可信的单用户本机主会话。插件需要会话访问和添加上下文的权限。核对插件代码和路径后手动合并配置，保留已有的限制。"
};
const presets={persistent:"持续模式",economy:"节省模式",custom:"自定义"};
const keyName="cfm-local";
const token=location.hash.slice(1)||sessionStorage.getItem(keyName);
if(token)sessionStorage.setItem(keyName,token);
history.replaceState(null,"",location.pathname);
let s=null,shownAt=0,closed=false,busy=false,offline=false,polling=false,version=0;
let draft="persistent",selection="",dirty=false,commit=null;
const modal=$("dialog");
const live=()=>!!(s?.uid&&!s.terminal);
const editing=()=>!$("advanced").hidden;
const peers=()=>s?.peers||[];
const available=owner=>!owner||peers().some(p=>p.owner===owner);
const attached=()=>Object.values(s?.connections||{}).includes("configured");
const chosen=()=>live()?s.owner:(s?.defaults?.owner||"");
const persisted=()=>live()?{profile:s.profile,attempts:s.limit,minutes:s.minutes,owner:s.owner}:
  (s?.defaults||{profile:"persistent",attempts:null,minutes:null,owner:"",rev:0});
const identity=()=>JSON.stringify([s?.key,s?.uid,s?.terminal,persisted()]);
const elapsed=()=>Math.max(0,Math.floor((performance.now()-shownAt)/1000));
function theme(t) {
  document.documentElement.dataset.theme=t;
  $("sunmoon").setAttribute("href",t==="dark"?"#i-sun":"#i-moon");
}
theme(matchMedia("(prefers-color-scheme:dark)").matches?"dark":"light");
$("theme").onclick=()=>theme(document.documentElement.dataset.theme==="dark"?"light":"dark");
function message(text="") {
  $("error").hidden=!text;
  $("error").textContent=text;
}
function pretty(n) {
  n=Math.max(0,Math.ceil(n));
  const parts=[Math.floor(n/60)%60,n%60];
  if(n>=3600)parts.unshift(Math.floor(n/3600));
  return parts.map(x=>String(x).padStart(2,"0")).join(":");
}
function changed() {
  dirty=true;
  message();
  controls();
}
function reset() {
  const v=persisted();
  draft=v.profile;
  selection=v.owner||"";
  $("count").value=v.profile==="custom"?v.attempts:3;
  $("minutes").value=v.profile==="custom"?v.minutes:15;
  dirty=false;
}
function targetOptions() {
  const opts=[["","仅本地检查器"]];
  for(const p of peers()){
    const t=new Date(p.seen*1000).toLocaleTimeString("zh-CN",{hour12:false,hour:"2-digit",minute:"2-digit",second:"2-digit"});
    opts.push([p.owner,names[p.host]+" · "+t+" · "+p.owner.slice(0,5)]);
  }
  if(selection&&!available(selection))opts.push([selection,"上次对话 · 暂无连接"]);
  const sig=JSON.stringify(opts);
  if(sig!==$("owner").dataset.value){
    $("owner").replaceChildren(...opts.map(([id,label])=>new Option(label,id)));
    $("owner").dataset.value=sig;
  }
  $("owner").value=selection;
}
function payload() {
  const options={profile:draft,owner:selection};
  if(draft==="custom")Object.assign(options,{attempts:Number($("count").value),minutes:Number($("minutes").value)});
  return options;
}
function controls(){
  const waiting=busy||closed||offline;
  const lock=waiting||s?.phase==="running"&&live()||!s?.project;
  const custom=draft==="custom",v=payload();
  const valid=!custom||(Number.isInteger(v.attempts)&&v.attempts>=1&&v.attempts<=999&&
    Number.isInteger(v.minutes)&&v.minutes>=1&&v.minutes<=1440);
  $("settings").disabled=closed||busy;
  $("toggle").disabled=waiting||!s||(dirty&&s.mode!=="on");
  $("project").disabled=$("connection").disabled=waiting;
  $("owner").disabled=lock||(live()&&(!!s.owner||s.mode==="on"||s.phase!=="ready"||s.attempts>0));
  $("save").textContent=dirty?(live()?"应用到当前任务":"保存设置"):"完成";
  $("save").disabled=waiting||(dirty&&(!valid||lock||!available(selection)));
  $("scope").textContent=live()?"仅当前任务":"此项目的新任务";
  $("explain").textContent=({persistent:"不限验收次数。24 小时窗口，工作时每 12 小时刷新。",
    economy:"最多验收 2 次，总时长 5 分钟。关闭期间继续计时。",
    custom:valid?"从首次开启开始计时，首次验收计入总次数。":"请输入 1 至 999 次、1 至 1440 分钟的整数。"})[draft];
  $("numbers").hidden=!custom;
  for(const b of list("[data-profile]")){
    b.setAttribute("aria-pressed",String(b.dataset.profile===draft));
    b.disabled=lock;
  }
  for(const input of [$("count"),$("minutes")])input.disabled=lock;
  for(const b of list("[data-adjust]")){
    const field=b.parentNode.querySelector("input");
    b.disabled=lock||(Number(b.dataset.adjust)<0?Number(field.value)<=1:Number(field.value)>=Number(field.max));
  }
  $("help").textContent=!s?.project?"选择项目，或将项目文件夹拖到启动器。":
    !available(selection)?"请检查连接，在原项目打开目标对话。":
    !selection&&live()&&s.mode==="on"?"当前开关只控制本地验收。可将接入说明和任务一起发送给 Agent。":
    !selection&&attached()?"在目标对话发送普通消息，按最近活动时间选择对话。":
    !selection?"连接客户端后可选择目标对话。":
    s.workbuddy_delivery==="context_only"?"WorkBuddy 未提供本轮标识。已返回设置，本轮不请求续跑。":
    s.workbuddy_delivery==="requested"?"已向 WorkBuddy 请求续跑。请在对话里确认是否继续。":
    s.workbuddy_delivery==="identified"?"已收到 WorkBuddy 本轮标识。实际续跑取决于客户端。":
    live()?"当前任务仅关联此对话。":"将记住此对话。下次开启前请确认目标。";
  for(const id of ["copy","exit","cancel","wake","recover"])$(id).disabled=waiting;
}
function clock(){
  if(!s?.project||closed||offline)return;
  if(live()){
    const left=s.seconds_left-elapsed();
    $("time").textContent=s.rolling?(left>0?"当前窗口 "+pretty(left):"待下次工作刷新"):
      "剩余 "+pretty(left);
    if(s.mode==="on"&&s.phase==="resting"){
      const delay=s.wake_at-s.deadline+s.seconds_left-elapsed();
      $("phase").textContent=delay>0?"等待中 · "+pretty(delay):"已到唤醒时间";
    }
  }
}
function render(){
  if(!s||closed)return;
  const on=s.mode==="on",p=peers().find(x=>x.owner===chosen());
  const label=p?names[p.host]+" · "+p.owner.slice(0,5):chosen()?"对话未连接":s.project?"仅本地":"";
  $("folder").textContent=s.name||"选择项目";
  $("folder").title=s.project||"";
  $("host").textContent=label;
  $("host").title=label;
  $("projectName").textContent=s.name||"选择项目";
  $("project").title=s.project||"";
  $("sheet").classList.toggle("is-on",on&&!offline);
  $("toggle").setAttribute("aria-checked",String(on));
  let phase="已关闭";
  if(offline)phase="状态未知 · 连接中断";
  else if(!s.project)phase="点击 ∞ 选择项目";
  else if(s.terminal)phase=({passed:"上次验收通过 · 已关闭",reported:"已交付 · 待人工确认",cancelled:"任务已结束",expired:"时间已到 · 已关闭",changed_during_test:"验收时文件已变更",stale:"请重新验收"})[s.status]||"已结束";
  else if(s.uid&&!on)phase=s.phase==="running"?"已关闭 · 检查仍在收尾":
    s.remaining===0?"验收次数已用完":s.hold==="repeated_failure"?"已暂停 · 连续验收失败":
    s.hold==="unverified"?"已暂停 · 需核对进展":s.hold==="needs_input"?"已暂停 · 需要补充信息":s.hold==="interrupt"?"已中断 · 保留进度":"已关闭 · 保留进度";
  else if(on){
    phase=({running:s.worker_alive===false?"检查器已退出 · 请先关闭":"正在验收",failed:"等待修复",check_error:"检查未执行",interrupted:"上次检查已中断",progress:"已记录阶段进展"})[s.phase]||
      (!s.owner?"已开启 · 仅本地":!p?"请检查连接":s.received?"已开启 · 已返回设置":"已开启 · 等待对话");
  }
  if(s.project&&!offline&&persisted().profile!=="persistent"&&!s.terminal)phase+=" · "+presets[persisted().profile];
  $("phase").textContent=phase;
  $("runtime").hidden=!live();
  $("recover").hidden=!(live()&&s.phase==="running"&&!on);
  $("wake").hidden=!(live()&&s.phase==="resting"&&on);
  $("copy").hidden=!(on&&!s.owner);
  $("connectionName").textContent=attached()?"管理连接":"接入 Agent";
  if(live()){
    $("used").textContent="已验收 "+s.attempts+(s.limit===null?"":" / "+s.limit)+" 次";
    $("detail").textContent=s.phase==="running"&&s.worker_alive===false?
      (on?"先关闭开关，再核对原进程与外部结果。":"核对原进程与外部结果后，确认检查已停止。"):
      !on&&s.hold==="repeated_failure"?"已连续失败 6 次。核对失败原因后再开启，暂停仍计时。":
      !on&&s.hold==="unverified"?"连续 3 次续跑未通过阶段验收。核对进展后再开启，暂停仍计时。":
      s.phase==="resting"&&on?"等待不请求模型。唤醒后由正在等待的宿主接续。":
      s.phase==="running"&&!on?"已阻止后续检查，运行中的外部进程请单独停止。":
      s.remaining===0?"请调高总次数再开启，或结束当前任务。":
      !on?"暂停期间继续计时，到期后须新建任务。":
      s.phase==="interrupted"?"请先确认原操作已停止，再重新验收。":
      s.rolling?"已刷新 "+s.renewals+" 次 · 已记录 "+s.progress+" 项进展":"已用次数和经过时间不会重置。";
  }
  targetOptions();controls();clock();
}
function accept(value,force=false){
  const before=identity(),wasDirty=dirty;
  s=value;shownAt=performance.now();offline=false;
  if(force||identity()!==before){
    reset();
    if(!force&&wasDirty)message("任务或设置已更新，请重新核对后保存。");
  }
  render();
}
async function request(data){
  if(!token)throw Error("请使用启动器打开面板。");
  const response=await fetch("/state",{method:"POST",cache:"no-store",
    headers:{"Content-Type":"application/json","X-VAC":token},body:JSON.stringify(data)});
  const result=await response.json();
  if(!response.ok)throw Error(result.error||"连接已失效，请重新打开面板。");
  return result;
}
function disconnected(e){
  offline=true;
  message(e instanceof TypeError?"连接已中断。请重新打开面板核对状态。":e.message);
  render();
}
async function sync(){
  if(busy||closed||polling||modal.open)return;
  const previous=version;
  polling=true;
  try{
    const data=await request({action:"status"});
    if(previous===version&&!busy){
      if(offline)message();
      accept(data);
    }
  }catch(error){if(previous===version)disconnected(error);}
  finally{polling=false;}
}
async function act(action,extra={}){
  if(busy||closed)return false;
  busy=true;version++;message();render();
  try{
    const reply=await request({action,key:s?.key,uid:s?.uid,seq:s?.seq,...extra});
    if(action==="quit"){
      closed=true;
      sessionStorage.removeItem(keyName);
      $("advanced").hidden=$("toggle").hidden=$("settings").hidden=true;
      $("sheet").classList.remove("is-on");
      $("phase").textContent="面板已退出，可关闭此页面";
      return true;
    }
    if(action==="handoff"||action==="setup")return reply.text;
    accept(reply,!["connect","disconnect"].includes(action));
    return true;
  }catch(error){
    message(error.message);
    try{accept(await request({action:"status"}),true);}catch(e){disconnected(e);}
    return false;
  }finally{busy=false;render();}
}
function advanced(open){
  $("advanced").hidden=!open;
  $("settings").setAttribute("aria-expanded",String(open));
  if(!open)reset();
  render();
}
function box(title,detail,view="confirm",yes="",fn=null){
  $("dialogTitle").textContent=title;
  $("question").textContent=detail;
  $("hosts").hidden=view!=="hosts";
  $("transfer").hidden=view!=="transfer";
  $("confirmation").hidden=view!=="confirm";
  $("yes").textContent=yes;
  commit=fn;
  if(!modal.open)modal.showModal();
  $("dismiss").focus();
}
$("dismiss").onclick=$("back").onclick=()=>modal.close();
$("yes").onclick=async()=>{const fn=commit;modal.close();if(fn)await fn();};
$("settings").onclick=()=>{
  if(dirty)box("放弃未保存的调整？","已生效的设置将保持不变。","confirm","放弃调整",()=>advanced(false));
  else{message();advanced(!editing());}
};
$("project").onclick=()=>{
  const choose=()=>act("choose");
  if(live()||dirty)box("切换项目？","原项目的开关和计时保持不变。未保存的调整会丢失。","confirm","选择项目",choose);
  else choose();
};
$("toggle").onclick=async()=>{
  if(!s.project){
    if(!await act("choose")||!s.project)return;
    if(s.uid||chosen()||attached())return;
  }
  if(s.mode==="on"){await act("off");return;}
  if(!available(chosen())||(live()&&s.remaining===0)){
    advanced(true);
    message(!available(chosen())?"请先核对目标对话。":"验收次数已用完，请先调整上限或结束任务。");return;
  }
  const go=async()=>{
    const ok=live()?await act("on",{owner:s.owner}):
      await act("start",{...s.defaults});
    if(ok)advanced(false);
  };
  if(!chosen()&&attached()&&!live()){
    box("还没有选择对话","可在高级设置选择目标对话。仅本地开启不会向任何对话发送设置。","confirm","仅本地开启",go);
  }else await go();
};
for(const button of list("[data-profile]"))button.onclick=()=>{
  draft=button.dataset.profile;changed();
};
$("owner").onchange=()=>{selection=$("owner").value;changed();};
for(const field of [$("count"),$("minutes")])field.oninput=changed;
for(const button of list("[data-adjust]"))button.onclick=()=>{
  const field=button.parentNode.querySelector("input");
  field.value=Math.max(1,Math.min(Number(field.max),Number(field.value)+Number(button.dataset.adjust)));
  changed();
};
$("save").onclick=async()=>{
  if(!dirty){advanced(false);return;}
  const opt=payload();
  const ok=live()?await act("set",opt):await act("remember",{...opt,rev:s.defaults.rev});
  if(ok)advanced(false);
};
$("cancel").onclick=()=>box("结束当前任务？","结束后不能恢复。外部进程仍需单独停止。","confirm","结束任务",()=>act("cancel"));
$("recover").onclick=()=>{
  const before={key:s.key,uid:s.uid,seq:s.seq};
  box("确认原检查已停止？","请先核对原进程已退出，外部操作的结果已查明。确认后保留已用次数，开关保持关闭。","confirm","确认已停止",
      ()=>act("recover",{...before,confirmedStopped:true}));
};
$("wake").onclick=()=>act("wake",{ticket:s.ticket});
$("exit").onclick=()=>{
  if(live())box("退出面板？","退出不改变当前开关。如需暂停，请先关闭持续模式。","confirm","退出",()=>act("quit"));
  else act("quit");
};
function connections(){
  box("接入 Agent",s.project,"hosts");
  for(const b of list("[data-host]")){
    const state=s.connections[b.dataset.host];
    b.disabled=["occupied","unsupported"].includes(state);
    const secondary=!!guides[b.dataset.host];
    b.textContent=({configured:secondary?"归档":"断开",outdated:"归档旧连接",occupied:"已有其他配置",
      unsupported:"路径不支持",available:secondary?"生成配置":"连接"})[state];
  }
  for(const b of list("[data-setup]")){
    b.hidden=s.connections[b.dataset.setup]!=="configured";
  }
}
$("connection").onclick=async()=>{
  if(!s.project)await act("choose");
  if(s.project)connections();
};
for(const button of list("[data-setup]"))button.onclick=async()=>{
  const host=button.dataset.setup;
  const text=await act("setup",{host});
  if(!text){modal.close();return;}
  box(names[host]+" 接入说明",guides[host],"transfer");
  $("transfer").value=text;
  $("transfer").focus();
  $("transfer").select();
};
for(const button of list("[data-host]"))button.onclick=()=>{
  const host=button.dataset.host;
  const install=s.connections[host]==="available";
  const manual=guides[host];
  const question=manual?(install?"将在项目中生成 "+paths[host]+"。文件含本机路径，请勿提交到 Git。"+manual+" 向选定的对话返回设置可能增加用量。":
    "将归档 "+paths[host]+"。还需在客户端移除自己添加的对应配置。归档不会结束现有任务。"):install?"将在此项目新建 "+paths[host]+"。文件含本机路径，请勿提交到 Git。客户端可调用本地 Python，登记会话标识摘要和时间，向所选对话提供设置。若有新的失败或未完成进展，允许请求继续工作，可能增加用量。仅连接信任的项目。":
    "将归档本工具创建的 "+paths[host]+"。断开不会停止当前任务。请在客户端重开项目。";
  const verb=manual?(install?"生成配置":"归档"):(install?"连接":"断开");
  box(verb+" · "+names[host]+"？",question,"confirm","确认"+verb,async()=>{
    if(await act(install?"connect":"disconnect",{host,confirmed:true}))connections();
  });
};
$("copy").onclick=async()=>{
  const t=await act("handoff");
  if(!t)return;
  const text="请仅为本次任务使用我已开启的 CFM 设置。\n"+t;
  try{await navigator.clipboard.writeText(text);message("已复制，发送前请核对其中的本机路径。");}
  catch{
    box("复制接入说明","请核对其中的本机路径，再复制到同一工作区的目标对话。","transfer");
    $("transfer").value=text;$("transfer").select();
  }
};
sync();
setInterval(sync,2200);
setInterval(clock,1000);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)sync();});
