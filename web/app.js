const $=id=>document.getElementById(id), paths={
  sun:'M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M5 19l1.5-1.5m11-11L19 5M16.5 12a4.5 4.5 0 1 1-9 0 4.5 4.5 0 1 1 9 0',
  moon:'M20 15a9 9 0 1 1-11-11 8 8 0 0 0 11 11Z',
  search:'M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 1 1 13 0ZM15.5 15.5 21 21',
  storage:'M4 6a8 3 0 1 0 16 0 8 3 0 1 0-16 0Zm0 0v12c0 4 16 4 16 0V6M4 12c0 4 16 4 16 0',
  cooling:'M3 7h14l-3-3m7 13H7l3 3M4 7a3 3 0 0 0 0 6h16a2 2 0 1 1 0 4',
  research:'M9 3H4v18h16V3h-7M8 3h8v4H8ZM8 12h8M8 16h5',
  terminal:'M4 6l6 6-6 6m8 0h8',
  nav:'M4 3h16a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM9 3v18',
  side:'M4 3h16a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1zM15 3v18',
  plus:'M12 5v14M5 12h14',close:'M5 5l14 14M5 19L19 5',down:'M6 9l6 6 6-6',right:'M9 6l6 6-6 6',folder:'M3 5h7l2 2h8q1 0 1 1v10q0 2-2 2H5q-2 0-2-2zM3 10h18',
  chat:'M5 4h14q2 0 2 2v10q0 2-2 2H9l-5 3v-3q-1 0-1-2V6q0-2 2-2z',edit:'M4 16L16 4q1-1 2 0l2 2q1 1 0 2L8 20l-5 1zM14 6l4 4',
  tick:'M5 12l4 4 10-10',check:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6',skip:'M5 12h14',warn:'M12 5v9M12 18v.2',info:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 11v5M12 8v.1',
  send:'M12 20V4M5 11l7-7 7 7',back:'M3 5v6h6M4 10a8 8 0 1 1 1 7',flask:'M9 3h6M10 3v6L4 19q-1 2 2 2h12q3 0 2-2L14 9V3M7 14h10',
  list:'M8 6h13M8 12h13M8 18h13M3 6h.1M3 12h.1M3 18h.1',arrow:'M4 12h16M14 6l6 6-6 6',group:'M15 21v-2a6 5 0 0 0-12 0v2M13 8a4 4 0 1 1-8 0 4 4 0 1 1 8 0M17 5q5 4 0 7M18 15q4 1 4 6'
}
const logo=`<svg class="pmMark" viewBox="0 0 32 32" aria-hidden="true"><path fill="currentColor" d="M2 3h17a10 10 0 0 1 0 20h-5l-2 6H4l6-18h8l-2 5h3a3 3 0 1 0 0-6H2z"/></svg>`
try{if(localStorage.getItem('pm-theme')==='light')document.documentElement.dataset.theme='light'}catch{}
function ic(name){return `<svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[name]}"/></svg>`}
function esc(str){return String(str).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c])}
const btn=(id,title,icon='',cls='btn')=>`<button type="button" class="${cls}" data-act="${id}">${icon?ic(icon):''}${title}</button>`, ico=(id,title,icon)=>`<button class="ico" type="button" title="${title}" aria-label="${title}" data-act="${id}">${ic(icon)}</button>`
const types={storage:'储热站',cooling:'冷却回路',carbon:'泡沫碳储热板'}
const status={feasible:'条件满足',insufficient:'待补证据',infeasible:'当前不可行'}
const modes={
 storage:{none:'从供需推导容量与功率',tested:'同工况整周期数据',nameplate:'仅有标称参数'},
 cooling:{missing:'仅核对首块或从回路要求出发',tested:'候选均有同工况数据',layers:'首块已测，余下仅有各层参数'},
 carbon:{bare:'仅裸泡沫数据',filled:'填充态主轴热导率',micro:'确认对韧带物性敏感，且无法直接补测'}
}
let items=[],item=null,agent={detail:'检查中'},busy='',category='导热',toastTimer
const api=async(path,body)=>{
 const r=await fetch('/api/'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{})
 const data=await r.json()
 if(!r.ok) throw Error(data.error||'本机服务未响应')
 return data
}
const options=(vs,v)=>Object.entries(vs).map(([k,name])=>`<option value="${k}" ${k===v?'selected':''}>${esc(name)}</option>`).join('')
const pill=(name,color='')=>`<span class="pill ${color}">${esc(name)}</span>`
const kv=(k,v)=>`<div class="kv"><span>${esc(k)}</span><b>${esc(v)}</b></div>`
function notice(s){
 if($('modal').open&&$('err')){$('err').textContent=s;return}
 $('toast').textContent=s;$('toast').hidden=false
 clearTimeout(toastTimer);toastTimer=setTimeout(()=>$('toast').hidden=true,4600)
}
function studyLink(id){
 const url=new URL(location.href)
 if(id)url.searchParams.set('study',id)
 else url.searchParams.delete('study')
 if(url.href!==location.href)history.replaceState(null,'',url)
}
$('modal').addEventListener('close',()=>{
 if(!$('modal').open){
  studyLink(null)
  if(item)projectUI.recent(item).catch(e=>notice(e.message))
 }
})
function modal(title,html,studyId=null){
 studyLink(studyId)
 $('modal').innerHTML=`<div class="between"><h2>${esc(title)}</h2>${ico('close','关闭','close')}</div>${html}<div class="msg" role="alert" id="err"></div>`
 if(!$('modal').open)$('modal').showModal()
}
function dismiss(){$('app').classList.remove('showSide','showNav')}
function themeButton(){
 const light=document.documentElement.dataset.theme==='light'
 return ico('theme',light?'切换到深色':'切换到浅色',light?'moon':'sun')
}
const projectIcon=k=>['cooling','storage'].includes(k)?k:'research'
function searchProjects(){
 if(!item||$('modal').open)return
 dismiss()
 modal('切换研究',`<section id="finder">
   <label>${ic('search')}<input id="findQuery" placeholder="输入研究名称…" aria-label="搜索研究" autocomplete="off"></label>
   <div class="scroll" id="found"></div></section>`)
 const input=$('findQuery')
 input.oninput=()=>{
   const query=input.value.trim().toLocaleLowerCase()
   const matches=items.filter(p=>p.name.toLocaleLowerCase().includes(query))
   $('found').innerHTML=matches.map(p=>btn('open/'+p.id,esc(p.name),projectIcon(p.kind),'findItem')).join('')||'<p class="sub">没有匹配的研究</p>'
 }
 input.oninput()
 input.focus()
 $('finder').onkeydown=e=>{
   if(e.isComposing)return
   const buttons=[...$('found').querySelectorAll('button')]
   if(e.key==='Enter'&&e.target===input){e.preventDefault();buttons[0]?.click()}
   if(e.key==='ArrowDown'||e.key==='ArrowUp'){
     e.preventDefault()
     const i=buttons.indexOf(e.target)+(e.key==='ArrowDown'?1:-1)
     const next=buttons[i]||input
     next.focus()
   }
 }
}
function navigation(){
 $('left').innerHTML=`<div class="bar">${logo}PM-Agent <small class="pmVersion">3.1</small><i class="spacer"></i><span id="themeSwitch">${themeButton()}</span></div>
 <div class="lab-nav">${btn('new','新建研究','plus','new')}
 ${btn('search','搜索研究<kbd aria-hidden="true">Ctrl K</kbd>','search','')}
 ${btn('lab/library','算例库','list','')}</div>
 <div class="projects scroll"><div class="row sectionLabel">最近研究<small>${items.length}</small></div>
 ${items.map(p=>`<button title="${esc(p.name)}" data-act="open/${p.id}" class="thread ${p.id===item.id?'active':''}" ${p.id===item.id?'aria-current="page"':''}>${ic(projectIcon(p.kind))}<span class="clip">${esc(p.name)}</span></button>`).join('')}</div>
 <div class="bottom">${btn('lab/open','工具与扩展','folder','')}${btn('about','工作台说明','info','')}</div>
 <div class="group"><span class="avatar">${ic('terminal')}</span><div>本机工作区<div class="sub"><i class="dot ${agent.available?'':'off'}"></i>Codex ${esc(agent.detail)}</div></div></div>`
}
function tableHtml(t){
 if(!t.rows.length)return '<p class="panelText" style="padding:10px 16px">没有登记整件候选。可在编辑工况中加入测试数据。</p>'
 return `<div class="scrollTable"><table><thead><tr>${t.headers.map(h=>`<th>${esc(h)}</th>`).join('')}</tr></thead><tbody>${t.rows.map(r=>`<tr>${r.map(v=>`<td>${esc(v)}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`
}
function figure(s,d){
 const title=s.kind==='storage'?'供需曲线':s.kind==='cooling'?'冷板候选复核':'安装朝向对照'
 const legend=s.kind==='storage'?'<div class="legend"><i></i>可供热功率<i class="dash"></i>负荷需求</div>':btn('edit','调整工况','edit','link')
 let v=tableHtml(d.table)
 if(s.kind==='storage'){
  v=`<div class="chartScroll">${plot(s.periods)}</div><div class="caption"><span id="chartInfo">共 ${s.periods.length} 个时段　·　总效率 ${+(s.efficiency*100).toFixed(3)}%</span>${btn('edit','调整工况','edit','link')}</div>`
 }else if(s.kind==='cooling'){
  const total=Math.max(1,s.pump,s.other,...d.table.rows.map(r=>r[4]))
  const budget=+(s.pump-s.other).toPrecision(6)
  const band=(name,drop,over)=>`<div class="pressureBand">
    <div class="between"><span>${esc(name)}</span><b>${esc(drop<0?-drop:drop)} kPa</b></div>
    <div class="line" aria-hidden="true"><span style="width:${s.other*100/total}%"></span><i style="width:${Math.max(0,drop)*100/total}%" class="${over?'over':''}"></i><em style="left:${s.pump*100/total}%"></em></div></div>`
  v+=`<div class="bars"><div class="between"><b>回路压降分配</b><span>泵压上限 ${s.pump} kPa</span></div>
    ${d.table.rows.length?d.table.rows.map(r=>band(r[0],r[3],r[4]>s.pump)).join(''):band(budget<0?'管路已超出泵压预算':'冷板可用压降',budget,budget<0)}
    <div class="pressureLegend"><small>管路 ${s.other} kPa</small>${budget>=0||d.table.rows.length?`<small>${d.table.rows.length?'冷板压降':'冷板预算'}</small>`:''}${d.table.rows.some(r=>r[4]>s.pump)?'<small class="over">回路超限</small>':''}<small>流量 ${s.flow} L/min</small></div></div>`
 }else{
  v+=`<div class="caption">局部热源 ${s.load} W　·　面积 ${s.hot_area} cm²　·　温限 ${s.limit} °C</div>`
 }
 return `<div class="frame"><div class="between"><h3>${title}</h3>${legend}</div>${v}</div>`
}
function panel(t='facts'){
 const d=item.result
 const record=r=>`<div class="item"><div class="between"><b>版本 ${r.revision}</b>${btn('version/'+r.revision,r.revision===item.revision?'正在查看':'查看','','link')}</div><small>${esc(r.created.replace('T',' '))}</small><p>${esc(r.summary)}</p><small>${esc(r.review||'尚未记录复核意见')}</small></div>`
 $('right').innerHTML=`<div class="bar">${btn('facts','研究依据','','tab '+(t==='facts'?'sel':''))}${btn('history','复核记录','','tab '+(t==='history'?'sel':''))}<span class="spacer"></span>${ico('dismiss','收起','close')}</div>
 <div class="scroll">${t==='facts'?item.spec.kind==='research'?projectUI.facts(item):`<div class="part"><div class="between"><h3>部件要求</h3>${btn('edit','编辑','edit','link')}</div>${d.requirements.map(v=>kv(v.name,v.value)).join('')}</div>
 <div class="part"><div class="between"><h3>现有证据</h3>${btn('evidence','更改','','link')}</div><div class="panelText">${esc(modes[item.spec.kind][item.spec.evidence])}</div><p class="evidence">${esc(item.source||'尚未填写来源')}</p></div>
 <div class="part"><h3>决策路径</h3><div class="steps">${d.steps.map(v=>`<div class="step ${v.state}"><span class="status">${ic(v.state==='ok'?'tick':v.state)}</span><b>${esc(v.name)}</b><p>${esc(v.detail)}</p></div>`).join('')}</div>${item.spec.kind==='cooling'?btn('materials/open','查阅渗透率资料','list','link'):''}</div>`:
 `<div class="part"><h3>当前版本与历史记录</h3><p class="evidence">工况更新会保留旧版记录，复核意见仅适用于登记时的版本。</p>
 ${btn('lab/history','查看本版实验记录','flask','link')}
 ${item.revision===item.latest?record({...item,summary:d.summary}):btn('open/'+item.id,'返回最新版本','back','link')}
 ${item.history.map(record).join('')}</div>`}</div>`
}
let chartObserver
function chartReadout(){
 chartObserver?.disconnect()
 const caption=$('chartInfo')
 if(!caption)return
 const initial=caption.textContent
 const chart=$('view').querySelector('.chartScroll')
 const periods=item.spec.periods
 const read=e=>{if(e.target.matches('.plotHit'))caption.textContent=e.target.getAttribute('aria-label')}
 const clear=()=>{caption.textContent=initial}
 chart.addEventListener('focusin',read)
 chart.addEventListener('focusout',clear)
 chart.onpointerover=read
 chart.onpointerleave=clear
 let current=670
 function fit(width){
   const next=Math.max(340,Math.min(670,Math.round(width)))
   if(next!==current){
     chart.innerHTML=plot(periods,next)
     current=next
     caption.textContent=initial
   }
 }
 chartObserver=new ResizeObserver(([e])=>fit(e.contentRect.width))
 chartObserver.observe(chart)
}
function systemHeading(s,d,scenario){
 const t=d.storage_targets
 const inferred=s.kind==='storage'&&t&&d.status==='insufficient'&&s.evidence==='none'&&(s.capacity==null||s.limit==null)
 const values=inferred?[
   ['所需可用容量',t.capacity_kwh,'kWh'],['计划充热峰值',t.charge_kw,'kW'],['所需放热峰值',t.discharge_kw,'kW']
 ]:[]
 return `<div class="by">${ic(projectIcon(s.kind))}${esc(types[s.kind])}${pill(status[d.status],d.status==='feasible'?'':'warn')}${item.source.includes('演示数据')?pill('示例','neutral'):''}</div>
 <h1>${esc(d.title)}</h1>
 ${inferred?`<div class="targetStrip">${values.map(([name,value,unit])=>`<div><span>${name}</span><strong title="${esc(value)} ${unit}">${Number(value.toPrecision(5))} <small>${unit}</small></strong></div>`).join('')}</div>`:`<p class="verdict">${esc(d.summary)}</p>`}
 <p class="copy">${esc(scenario)}${inferred?'当前为供需初选，待核对整件性能。':''}</p>`
}
function render(){
 const d=item.result,s=item.spec
 const old=item.latest!==item.revision
 const scenario={storage:`${s.periods?.length} 个时段的供需数据，初始为空，优先直供。`,cooling:`${s.load} kW 热负荷，入口 ${s.inlet} °C，泵压上限 ${s.pump} kPa。`,carbon:`热源 ${s.load} W，热点限温 ${s.limit} °C。比较材料朝向。`}[s.kind]
 navigation()
 $('header').innerHTML=ico('nav','项目列表','nav')+`<strong class="clip">${esc(item.name)}</strong><small>v${item.revision}</small><span class="spacer"></span>${btn('research/open','研究计划','list','link planLink')}${btn('lab/history','实验记录','flask','link pmLog')}${ico('side','研究依据','side')}`
 $('view').innerHTML=`${old?`<p class="note">正在查看历史版本。${btn('open/'+item.id,'返回最新版','back','link')}</p>`:''}
 ${s.kind==='research'?projectUI.main(item):`${systemHeading(s,d,scenario)}
 ${figure(s,d)}
 <details class="systemNotes"><summary>系统构成与核算方法</summary><div class="comps">${d.components.map(esc).join('　·　')}</div><p class="copy">${esc(d.strategy)}</p></details>
 <div class="result ${d.status!=='feasible'?'warn':''}" style="margin-top:8px">${ic(d.status==='feasible'?'check':'info')}<div>${esc(d.next)}</div></div>
 ${!old?projectUI.downstream(item):''}`}
 <div id="pmBack"></div>
 ${item.review?`<div class="note"><b>复核意见　</b>${esc(item.review)}</div>`:''}
 <div class="actions">${btn('edit',old?'复制为新研究':'编辑条件','edit','btn')}${s.kind==='research'?'':btn('detail','核算明细','list')}${!old?btn('review','记录意见','tick'):''}${btn('export','导出','','link')}</div>
 <section id="replies">${item.messages.map(m=>`<div class="chatItem"><div class="ask">${esc(m.question)}</div><div class="by">${logo}Codex<small>工程建议</small></div><p>${esc(m.answer)}</p></div>`).join('')}</section>`
 chartReadout()
 panel()
 projectUI.recent(item).catch(e=>notice(e.message))
 $('dock').innerHTML=old?'':`<form id="askForm" class="composer">
 <textarea id="question" aria-label="向 Codex 提问" maxlength="8000" placeholder="向 Codex 询问方案、假设或下一步研究…" required></textarea>
 <div class="row"><button type="button" data-act="prompt" class="chip">建议问题</button><span class="sub">${busy?'Codex 正在分析…':'发送时将问题、设计表及来源交给 Codex'}</span><div class="spacer"></div><button class="ico send primary" ${busy?'disabled':''} title="发送给 Codex" aria-label="发送给 Codex">${ic('send')}</button></div></form>`
 if(!old){
  $('askForm').onsubmit=send
  $('question').onkeydown=e=>{if(e.key==='Enter'&&!e.isComposing&&!e.shiftKey){e.preventDefault();$('askForm').requestSubmit()}}
 }
}
async function openItem(id,revision){
 dismiss()
 const query='project?id='+encodeURIComponent(id)+(revision?'&revision='+revision:'')
 item=await api(query)
 render();$('feed').scrollTop=0
}
async function refresh(saved){
 items=await api('list');item=saved||await api('project?id='+items[0].id)
 render();$('feed').scrollTop=0
}
async function send(e){
 e.preventDefault()
 if(busy)return
 const question=$('question').value.trim()
 if(!question)return
 const {id,revision}=item
 busy=id;const form=$('askForm')
 form.querySelector('.sub').textContent='Codex 正在分析…'
 form.querySelector('.send').disabled=true
 try{
   const data=await api('ask',{id,revision,question})
   if(item.id===id&&item.revision===revision){
    item=data;busy='';render();$('feed').scrollTop=$('feed').scrollHeight
   }else notice('咨询结果已保存到原版本。')
 }catch(err){notice(err.message)}
 finally{
  busy=''
  if($('askForm')){
   $('askForm').querySelector('.send').disabled=false
   $('askForm').querySelector('.sub').textContent='发送时将问题、设计表及来源交给 Codex'
  }
 }
}
const defaults={
 storage:{kind:'storage',efficiency:.8,evidence:'none',periods:[{hours:3,supply:120,demand:80},{hours:2,supply:40,demand:80}]},
 cooling:{kind:'cooling',load:2,flow:10,inlet:25,max_temp:65,pump:50,other:32,evidence:'missing',candidates:[]},
 carbon:{kind:'carbon',load:100,hot_area:25,limit:65,evidence:'bare'}
}
function editor(fresh=false,kind='storage'){
 const copy=!fresh&&item.latest!==item.revision, s=fresh?defaults[kind]:item.spec, k=s.kind
 const field=(key,label,v=s[key])=>`<label>${label}<input type="number" name="${key}" step="any" value="${esc(v??'')}"></label>`
 const cols=k==='storage'?['hours','supply','demand']:['name','resistance','drop']
 const rows=(s.periods||s.candidates||[]).map(r=>cols.map(c=>r[c]).join(', ')).join('\n')
 const label=k==='storage'?'按时间顺序，每行填时长 h、供热 kW、需求 kW':'按优先级，每行填冷板名称、热阻 K/W、压降 kPa'
 const details={
  storage:`<div class="grid">${field('efficiency','总效率 %',+(s.efficiency*100).toFixed(8))}<div class="grid" id="optional" style="grid-column:span 2">${field('capacity','负荷侧可用容量 kWh')}${field('limit','充放热功率上限 kW')}</div></div>`,
  cooling:`<div class="grid">${field('load','热负荷 kW')}${field('inlet','入口温度 °C')}${field('max_temp','热点温限 °C')}${field('flow','目标流量 L/min')}${field('pump','目标流量下泵压 kPa')}${field('other','其余压降 kPa')}</div><small>调整流量后请同步更新压降和热阻。只有已有整件数据的候选参与选型。没有候选时可清空下表，直接推导部件要求。</small>`,
  carbon:`<div class="grid">${field('load','热功率 W')}${field('hot_area','热源面积 cm²')}${field('limit','热点温限 °C')}</div><div class="grid" id="optional">${['x','y','z'].map(a=>field('k'+a,'K'+a+a+' · W/(m·K)')).join('')}</div>`
 }[k]
 modal(fresh?'新建设计任务':copy?'从历史版本创建任务':'编辑工况',`<form id="editForm"><div class="grid">
 ${fresh?`<label>系统类型<select id="kind">${options({storage:types.storage,cooling:types.cooling},k)}</select></label>`:''}
 <label>任务名称<input name="name" required maxlength="80" value="${esc(fresh?'':item.name+(copy?' · 副本':''))}" placeholder="输入项目与设计目标"></label></div>
 <label>现有证据<select name="evidence" id="ev">${options(modes[k],s.evidence)}</select></label>
 ${details}
 ${k==='carbon'?'':`<label>${label}<textarea rows="4" name="rows" class="code" id="rows" spellcheck="false">${esc(rows)}</textarea></label>
 <div class="between"><small>逗号或制表符分隔，可粘贴表格，最多 168 行</small><input id="csv" type="file" accept=".csv,.tsv,.txt" hidden>${btn('csv','导入 CSV','plus','link')}</div>`}
 <label>来源、适用工况与假设<input maxlength="500" name="source" placeholder="记录试验编号、工况和参数出处" value="${esc(fresh?'':item.source)}"></label>
 <small>${fresh?'预填数值仅供试用，请用实际数据替换。':'保存会生成新版本，保留之前的意见和对话。'}</small>
 <div class="actions">${btn('close','取消')}<button class="btn primary" type="submit">保存并计算</button></div></form>`)
 function fields(){if($('optional'))$('optional').hidden=k==='storage'?$('ev').value==='none':$('ev').value!=='filled'}
 fields();$('ev').onchange=fields
 if(fresh)$('kind').onchange=e=>editor(true,e.target.value)
 if($('csv'))$('csv').onchange=async e=>{
  const file=e.target.files[0];if(!file)return
  if(file.size>80000)return notice('数据表过大，请截取至 168 行以内。')
  try{const raw=await file.text();parseRows(raw,k);$('rows').value=raw;$('err').textContent=''}catch(err){notice(err.message)}
 }
 $('editForm').onsubmit=async e=>{
  e.preventDefault()
  try{
   const raw=Object.fromEntries(new FormData(e.target));raw.kind=k
   const data={name:raw.name,source:raw.source,spec:designInput(raw)}
   if(!fresh&&!copy){data.id=item.id;data.revision=item.revision}
   const saved=await api('save',data)
   $('modal').close();dismiss();await refresh(saved)
   notice(`已保存版本 ${saved.revision}`)
  }catch(err){notice(err.message)}
 }
}
let toolData=null
function showCategory(){
 const d=toolData.checks.find(c=>c.category===category)
 const tools=toolData.items.filter(v=>v.category===category)
 const labels={verified:'小算例已检',source:'源码已定位',archive:'历史归档'}
 $('catalog').innerHTML=`<div class="actions">${toolData.checks.map(c=>btn('cat/'+c.category,c.category,'','btn '+(c.category===category?'primary':''))).join('')}</div>
 <div class="checkrow"><div class="between"><b>${esc(category)} · 本机基准</b>${d.installed?btn('lab/check:'+d.id,'小算例设置','flask','btn'):pill('脚本不可用','warn')}</div>
 <p class="panelText">${esc(d.last?.detail||'本机还没有运行记录。')}</p>
 ${d.last?`<small>${d.last.warnings?.length?'存在物理告警':d.last.ok?'核查完成':'未通过'}　${esc(d.last.updated.replace('T',' '))}</small>`:''}</div>
 <small>小算例用于核查计算工具。完整材料与部件仍需按目标工况验证。</small>
 ${tools.map(v=>`<article class="item"><div class="between"><h3>${esc(v.name)}</h3>${pill(v.present?labels[v.status]:'本机路径缺失',!v.present?'warn':v.status==='verified'?'':'neutral')}</div>
 <p>${esc(v.summary)}</p><p>${esc(v.evidence)}</p><code>${esc(v.path)}</code>
 ${v.related.length?`<details><summary>关联文件与目录 · ${v.related.length}</summary>${v.related.map(path=>`<code>${esc(path)}</code>`).join('')}</details>`:''}</article>`).join('')}`
}
async function catalog(){
 toolData=await api('tools')
 modal('本机工具库',`<div id="catalog" class="catalog"></div>`)
 showCategory()
}
function showPanel(t){
 dismiss();panel(t);$('app').classList.remove('rightOff')
 if(innerWidth<=815)$('app').classList.add('showSide')
}
async function act(action){
 const [a,k]=action.split('/')
 const app=$('app')
 switch(a){
 case 'theme':{
   const root=document.documentElement
   root.dataset.theme=root.dataset.theme==='light'?'dark':'light'
   try{localStorage.setItem('pm-theme',root.dataset.theme)}catch{}
   $('themeSwitch').innerHTML=themeButton()
   $('themeSwitch').querySelector('button').focus()
   break
 }
 case 'search':searchProjects();break
 case 'nav':app.classList.toggle(innerWidth<=1080?'showNav':'leftOff');break
 case 'side':app.classList.toggle(innerWidth<=815?'showSide':'rightOff');break
 case 'dismiss':dismiss();break
 case 'close':$('modal').close();break
 case 'open':if($('finder')&&$('modal').open)$('modal').close();await openItem(k);break
 case 'version':await openItem(item.id,k);break
 case 'new':dismiss();await entry.open();break
 case 'project':dismiss();await projectUI.action(k);break
 case 'edit':case 'evidence':
   if(item.spec.kind==='research'){await entry.open(item.spec.topic,true);break}
   editor();if(a==='evidence')$('ev').focus();break
 case 'csv':$('csv').click();break
 case 'history':case 'facts':showPanel(a);break
 case 'lab':dismiss();await lab.action(k);break
 case 'research':dismiss();await research.action(k);break
 case 'materials':dismiss();await materials.action(k);break
 case 'tools':dismiss();await catalog();break
 case 'task':{
  const task=researchTask(item.spec,item.result)
  modal('研究任务 · v'+item.revision,`<div class="item"><h2>${esc(task.goal)}</h2><p>${esc(task.inputs)}</p></div>
   <div class="item">${item.result.requirements.map(v=>kv(v.name,v.value)).join('')}</div>
   <p>${esc(task.comparison)}</p>
   ${task.plugin?btn('lab/check:'+task.plugin.id,task.plugin.name,'flask','btn primary'):''}
   ${task.tools.length?`<p class="sub">可查阅的工具类别，尚未提交计算</p><div class="row">${task.tools.map(k=>btn('related/'+k,k,'flask','link')).join('')}</div>`:pill('本轮无需新增仿真')}
   <div class="actions">${btn('research/open','研究计划','list','btn primary')}${btn('export','导出设计与任务','list')}</div>`)
  break
 }
 case 'related':category=k;await catalog();break
 case 'cat':category=k;showCategory();break
 case 'prompt':$('question').value='按当前目标，哪些问题已经能下结论？还缺哪项最可能改变选型的证据？请给出最省计算量的方案。';$('question').focus();break
 case 'detail':modal('核算明细',`<div class="item">${item.result.requirements.map(v=>kv(v.name,v.value)).join('')}</div>${tableHtml(item.result.table)}${item.result.checks.map(c=>`<p class="panelText">${esc(c)}</p>`).join('')}<hr style="border:0;border-top:1px solid var(--line)"><small>${esc(item.source||'未标注来源')}</small>`);break
 case 'review':modal('记录复核意见',`<p>当前任务 · 第 ${item.revision} 版</p><textarea maxlength="1000" rows="4" id="note" placeholder="记录研究者、采用条件、待核对项和理由">${esc(item.review)}</textarea><div class="actions">${btn('close','取消')}${btn('reviewSave','保存意见','tick','btn primary')}</div>`);break
 case 'reviewSave':item=await api('review',{id:item.id,revision:item.revision,note:$('note').value});$('modal').close();render();showPanel('history');break
 case 'export':{
  const {id,revision,name,source,spec,result,review,created}=item
  const task=spec.kind==='research'?result:researchTask(spec,result)
  const url=URL.createObjectURL(new Blob([JSON.stringify({id,revision,name,source,spec,result,task,review,created},null,2)],{type:'application/json'}))
  const a=document.createElement('a');a.href=url;a.download=`PM-${name.replace(/[^\w\u4e00-\u9fa5-]/g,'_')}-v${revision}.json`;a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);break
 }
 case 'about':modal('PM-Agent 3.1 · 本机研究工作台',`<p>从系统、部件、介观或微观任一层独立开题，也可继承上游研究条件。算例用于学习和模型验证，具体的故障复现收在工具与扩展中。记录保存在本机 SQLite 数据库。</p>
   <p>研究计划在本机执行。可单步或自动推进泡沫铜板型复核，试算新层厚前须确认。点击“发送摘要给 Codex”才会将候选动作和数值摘要发给模型，建议需手动采纳。</p>
   <p>在咨询框点击发送或按 Enter 会将问题、当前设计表、来源和核算结果发给本机登录的 Codex。每个设计版本有独立会话，咨询无法执行本机求解。</p>
   <p>科研插件按系统、部件、介观和微观分层。初筛、基准、对照与诊断都按设计版本单独留档。插件结果不会替换设计数据。仅启用已审查的本机扩展。导出设计包含当前设计与复核意见，不含咨询对话。研究计划可单独导出。</p><p class="sub">Codex ${esc(agent.version||'')} · ${esc(agent.detail)}</p>`);break
 }
}
document.addEventListener('click',e=>{const b=e.target.closest('[data-act]');if(b)act(b.dataset.act).catch(err=>notice(err.message))})
$('shade').onclick=dismiss
document.addEventListener('keydown',e=>{
 if(e.key==='Escape'&&!$('modal').open)dismiss()
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'&&!$('modal').open){e.preventDefault();searchProjects()}
})
async function start(){
 const params=new URLSearchParams(location.search)
 const run=params.get('run')
 const study=params.get('study')
 if(/^[0-9a-f]{32}$/.test(study)){
   try{
     const s=await api('study?study='+study)
     await refresh(await api(`project?id=${s.project}&revision=${s.revision}`))
     research.show(s)
   }catch(e){studyLink(null);await refresh();notice(e.message)}
 }else if(/^[0-9a-f]{32}$/.test(run)){
   try{
     const r=await api('record?run='+run)
     await refresh(await api(`project?id=${r.project}&revision=${r.revision}`))
     await lab.openRecord(r)
   }catch(e){await refresh();notice(e.message)}
   history.replaceState(null,'',location.pathname)
 }else{
   await refresh()
   if(params.get('new')==='1'){
     history.replaceState(null,'',location.pathname)
     await entry.open()
   }
 }
 agent=await api('codex')
 navigation()
}
start().catch(e=>notice(e.message))
