const research=(()=>{
 const labels={draft:'待提出假设',ready:'可继续',approval:'待确认',conditional:'待整件验证',review:'需复核',met:'目标满足',solver:'待授权',running:'计算中',tested:'对照完成',
   blocked:'存在缺口',waiting:'待补证据',budget:'预算用尽',paused:'已暂停',stopped:'已停止',
   proposed:'拟定方案',estimated:'仅估算',screened:'模型初筛通过',archived:'已归档'}
 const keyNames={baseline:'原分层板',challenge:'下限对照',adjust:'调整层厚'}
 const b=(key,title,primary=false)=>btn('research/'+key,title,'',primary?'btn primary':'btn')
 const link=(key,title)=>btn('research/'+key,title,'','link')
 const percent=x=>Number.isFinite(x)?Number((x*100).toFixed(3))+'%':'—'
 const num=x=>Number.isFinite(x)?Number(x.toPrecision(5)):'—'
 const tone=key=>['blocked','waiting','approval','budget','review','solver'].includes(key)?'warn':'neutral'
 const timelineFig=(s)=>s.replay||s.retime||s.nominal
 const inputTitle='A 层占比'
 let study=null,lock=null
 function context(){return `<div class="rsContext">${esc(item.name)}　·　v${item.revision}${item.latest!==item.revision?'　历史版本':''}${item.lifecycle==='deleted'?'　回收站 · 只读':''}</div>`}
 function paint(body,studyId){
   modal('研究计划',`<section id="researchPane">${context()}${body}</section>`,studyId)
   $('modal').scrollTop=0
 }
 function targets(data){
   return `<div class="rsGoals">${data.slice(0,4).map(t=>`<div><span>${esc(t.name)}</span><b>${esc(t.value)}</b></div>`).join('')}</div>`
 }
 function menu(sources,seed,capabilities){
   if(item.spec.kind==='research'){
     const decision=item.result
     if(decision.benchmark)return `<p>${esc(decision.next)}</p>
       <div class="actions">${b('triage','登记基准方案',true)}
       <small>仅保存本次参数和验证步骤，不会启动求解。</small></div>`
     const chosen=capabilities?.some(m=>m.eligible&&m.selected)
     return `${chosen?'':`<p>${esc(decision.plan?.next||decision.next)}</p>`}
       ${projectUI.capabilities(capabilities)}
       <div class="actions">${b('triage','登记研究计划',true)}
       <small>沿用本版条件，先查证据。${chosen?'运行扩展':'新求解'}另行确认。</small></div>`
   }
   const storage=item.spec.kind==='storage'&&item.result.status==='insufficient'
   if(item.spec.kind==='cooling'&&item.result.status==='insufficient'&&item.spec.pump>item.spec.other&&item.spec.max_temp>item.spec.inlet){
     return `<p>${esc(item.result.next)}</p><div class="actions">${b('triage','仅核对系统',true)}${b('hydraulic','核对双层冷板泵压')}</div>`
   }
   const record=sources.find(r=>r.run===seed)||sources[0]
   if(storage&&!record)return `<p>如需比较泡沫铜储热板，可在本项目中登记板型参数和来源。</p>
     <div class="actions">${btn('lab/check:copper-pcm','泡沫铜板型初筛','flask')}</div>`
   const option=r=>`<option value="${esc(r.run)}" ${r.run===record.run?'selected':''}>${esc(r.started.replace('T',' '))} · A 层 ${percent(r.fraction)} · 可用比例 ${percent(r.utilization)}</option>`
   return `<form id="rsForm">
     ${storage?`<label>同版初筛依据<select name="seed">${sources.map(option).join('')}</select></label>
       <small id="rsSource"></small>
       <div class="rsPair">
        <label>PCM 可用比例下限（%）<input name="lower" type="number" step="any" min="0" max="100" placeholder="留空只核对名义条件"></label>
        <label>本地预算（步）<input name="budget" type="number" min="1" max="8" value="5" required></label>
       </div><div class="rsNote">下限为敏感性分析假设。每次复算、复用审查或时序核对计 1 步。改动层厚前需确认。</div>`:
       `<p>根据当前系统约束与证据判断是否还需开展研究。已有合适整件时直接结束，不调用求解器。</p>`}
     <div class="actions"><small>仅在本机规划</small><span class="spacer"></span>
       <button class="btn primary" type="submit">建立研究计划</button></div></form>`
 }
 async function open(seed){
   const version=item, data=await api(`studies?id=${item.id}&revision=${item.revision}`)
   if(item!==version)return
   const {history,sources}=data
   const rows=history.map(r=>`<button type="button" data-act="research/view:${esc(r.study)}" class="rsHistory">
     <div><b>${esc(r.summary)}</b><small>${esc(r.updated.replace('T',' '))}　·　已执行 ${r.used} 步</small></div>
     ${pill(labels[r.status],tone(r.status))}</button>`)
   paint(`${targets(item.result.requirements)}
    ${projectUI.returns(data.feedback)}
    ${history.length?`<h3>本版研究记录</h3><div class="rsList">${rows.join('')}</div>`:''}
    ${item.lifecycle==='deleted'?'<p>从回收站恢复后可继续研究。</p>':item.latest===item.revision?`<h3>开启新一轮</h3>${projectUI.downstream(item)}${menu(sources,seed,data.capabilities)}
       ${data.extensions?.length?`<h3>可用的本地扩展</h3><p>输入值和单位已匹配。请先核对适用条件，计算结果单独记录。</p>
          ${projectUI.methods({methods:data.extensions})}`:''}`:'<p>历史版本仅供查阅。</p>'}`)
   const form=$('rsForm')
   if(!form)return
   const fields=form.elements
   if(fields.seed){
     const select=()=>{
       const r=sources.find(r=>r.run===fields.seed.value)
       $('rsSource').textContent=r.source
       const u=r.utilization
       fields.lower.value=r.source.includes('演示')&&u>.01?String(Number((100*u-1).toFixed(6))):''
     }
     fields.seed.onchange=select;select()
   }
   form.onsubmit=e=>{
     e.preventDefault()
     const settings={id:item.id,revision:item.revision}
     if(fields.seed){
       settings.seed=fields.seed.value;settings.budget=Number(fields.budget.value)
       settings.lower=fields.lower.value===''?null:Number(fields.lower.value)/100
     }
     send('study',settings)
   }
 }
 function facts(s){
   const lines=Object.entries(s.facts)
   if(!lines.length)return ''
   const row=(label,m,pass)=>`<div class="rsMetric"><b>${esc(label)}</b><span>${percent(m.fraction)}</span>
     <span>${percent(m.utilization)}</span><strong>${num(m.capacity_kwh)}</strong><span>${num(m.power_kw)}</span>
     <span class="${pass?'pass':'fail'}">${pass?'通过':'不足'}</span></div>`
   const latest=lines.at(-1)[1]
   const selected=Object.values(latest.cases||{}).find(x=>x.name===s.selected&&x.name.startsWith('均匀'))
   const extra=selected?row(selected.name,{...selected,utilization:latest.utilization},selected.candidate):''
   return `<div class="rsPanel">
    <div class="between"><h3>板型复核</h3><small>稳态初筛 · 假设值</small></div>
    <div class="rsScroll"><div class="rsMetric rsLabel"><span>工况</span><span>A 层</span><span>可用比例</span><span>kWh</span><span>kW</span><span>判定</span></div>
    ${lines.map(([key,m])=>row(keyNames[key],m,m.candidate)).join('')}${extra}</div>
    <div class="rsNote">原分层板的可用比例至少需 <b>${percent(s.facts.baseline.min_utilization)}</b> 才能达到容量目标。${s.lower!=null?'下限 '+percent(s.lower)+' 为试算假设。':''}</div>
   </div>`
 }
 function plot(r){
   const rows=r.rows, n=rows.length, step=378/n, bar=step*.64
   const max=Math.max(1,...rows.map(row=>row[5]))
   return `<svg viewBox="0 0 392 92" role="img" aria-label="各时段末可用库存，单位千瓦时">
      <path d="M6 68H386M6 40H386" stroke="var(--line)" stroke-dasharray="3 3" fill="none"/>
      ${rows.map((r,i)=>{
        const h=r[5]/max*45,x=7+(i+.5)*step
        return `<g><title>第 ${i+1} 段 · ${num(r[5])} kWh</title>
         <rect x="${x-bar/2}" y="${68-h}" width="${bar}" height="${Math.max(h,.8)}" rx="1.7" fill="var(--blue)"/>
         ${n<=10?`<text x="${x}" y="${60-h}">${num(r[5])}</text><text class="rsTick" x="${x}" y="85">第 ${i+1} 段</text>`:''}</g>`
      }).join('')}</svg>`
 }
 function replayReport(s){
   const r=timelineFig(s)
   if(!r)return ''
   const title=s.replay?'回代原供需':s.retime?'重排充热窗口':'名义工况复核'
   const detail=(name,data)=>`<details><summary>${name} · 逐段能量收支</summary>${tableHtml(data)}</details>`
   return `<section class="rsPlot"><div class="between"><h3>${title} · ${esc(r.name||s.selected||'分层板')}</h3>
    <b>缺热 ${num(r.missing_kwh)} kWh</b></div><small>各时段末可用库存（kWh）</small>${plot(r)}
    <div class="rsNote">${esc(r.caution)}</div>
    ${detail('查看',r)}
    ${s.nominal&&s.nominal!==r?detail('原方案',s.nominal):''}
    ${(s.attempts||[]).filter(a=>!a.feasible).map(a=>detail(esc(a.name)+' 重排',a)).join('')}</section>`
 }
 function events(s){
   const source=e=>e.reused&&/^[0-9a-f]{32}$/.test(e.run)
     ?`<a href="/?run=${e.run}" target="_blank" rel="noopener">复用记录 ↗</a>`
     :link('record:'+esc(e.run),'实验记录 ↗')
   const steps=s.events.map(e=>`<li class="${e.ok===false?'rsFailed':''}">
    <div class="between"><b>${esc(e.label)}</b>${e.run?source(e):'<small>'+esc(e.time.slice(11))+'</small>'}</div>
    <div>${esc(e.observation)}</div>
    <details><summary>查看依据</summary>
     <p>${esc(e.reason)}</p>${e.review?`<p>${esc(e.review)}</p>`:''}
     ${e.alternatives?.length?`<small>当时可选　${e.alternatives.map(o=>esc(o.label)).join(' / ')}</small>`:''}
     ${e.choice?`<p>建议　${esc(e.alternatives.find(o=>o.id===e.choice)?.label||'')}</p>`:''}
     ${e.run?`<small>实验编号　${esc(e.run)}</small>`:''}
    </details></li>`)
   return `<h3>决策记录</h3><ol class="rsEvents">${steps.join('')}</ol>
     <details class="rsInputs"><summary>输入、来源与适用范围</summary><p>${esc(s.goal)}</p>
     <p>设计依据　${esc(s.design_source||'未登记')}</p>
     ${s.inputs?`<p>板型依据　${esc(s.inputs.source)}</p>`:''}
     <pre>${esc(JSON.stringify({spec:s.spec,inputs:s.inputs||s.route?.inputs,lower:s.lower,fingerprint:s.fingerprint||s.route?.fingerprint,hydraulics:s.hydraulics,thermal:s.thermal,parent:s.parent},null,2))}</pre></details>`
 }
 function approval(s){
   const bounds=s.facts.challenge?.fraction_range||s.facts.baseline?.fraction_range
   // Round into the feasible range so that typed endpoints are accepted.
   const low=Math.ceil(bounds[0]*1e6)/1e4, high=Math.floor(bounds[1]*1e6)/1e4
   const range=low<=high?`A 层可选 ${low}% 至 ${high}%。`:'可行区间极窄，请保留默认值以避免舍入误差。'
   return `<section class="rsApproval"><h3>确认变更条件</h3>
     <div class="rsNote">${range}建议值位于区间内，不代表最优解。保持总厚度，铜用量可能改变。</div>
     <div class="between"><label>${inputTitle}（%）<input type="number" step="any" id="rsFraction" value="${Number((100*s.proposed).toPrecision(12))}"></label>
     ${b('approve','确认并试算',true)}</div></section>`
 }
 function experimentControls(s){
   const selected=s.campaign.selected
   const others=s.options.filter(a=>a.id!==selected&&a.id!=='pause')
   const pair=s.campaign.pair_offer
   const tip=s.advice,rec=tip&&s.options.find(a=>a.id===tip.choice)
   const advice=rec?`<section class="rsAdvice"><b>Codex 建议 · ${esc(rec.label)}</b><p>${esc(tip.reason)}</p><p>${esc(tip.hypothesis)}</p>
        ${rec.id===selected?'当前已选择该组。':rec.id==='pause'?link('pause','暂停研究'):link('switch:'+rec.id,'改选此组')}</section>`:
     `<details class="rsAdvice"><summary>让 Codex 比较对照方案</summary><p>仅发送候选动作、条件和数值摘要，建议不会启动计算。</p>${b('advise','发送摘要给 Codex')}</details>`
   return `<section class="xpAct">
      ${pair?`<div class="iqMatch"><h3>两组壁面总热导相同</h3>
        <p>固定铜和 PCM 用量，比较等体积改形与增强壁面换热。两组均为 ${num(pair.ua_w_k)} W/K。配对后即使首组达标也会提议复核第二组，每组分别确认。</p>
        ${b('pair','登记两组配对比较')}</div>`:''}
      ${s.campaign.pair?'<p class="rsNote">已登记配对比较，当前只确认这一组。</p>':''}
      ${s.status==='solver'?b('launch','确认运行 '+esc(s.route.label),true):b('step','复核已有对照',true)}
      ${others.length?`<details><summary>选择其他对照</summary>${others.map(a=>link('switch:'+a.id,esc(a.label))).join('')}</details>`:''}
      ${s.inquiry?'':advice}<div class="rsMinor">${link('pause','暂停研究')+link('stop','结束本轮')}</div></section>`
 }
 const studyId=id=>typeof id==='string'&&/^[0-9a-f]{32}$/.test(id)
 const canCompare=s=>s.investigation==='flow'&&s.refinement&&!s.readonly&&!s.comparison_link&&studyId(s.compare_peer)
 const canAsk=s=>!s.readonly&&['ready','budget','waiting'].includes(s.status)&&s.comparison?.context&&!s.rivals?.length
 const thermalPair=s=>!s.readonly&&s.investigation==='comparison'&&s.status==='waiting'&&
      s.comparison?.voxel&&s.comparison?.selected!=='review'&&Array.isArray(s.rivals)&&
      s.rivals.length===2&&s.rivals.every(i=>i.test==='thermal')&&!s.thermal_link
 function comparisonControls(s){
   const c=s.comparison
   if(!c)return ''
   const sources=(Array.isArray(c.arms)?c.arms:[]).slice(0,2).map((a,i)=>
      studyId(a?.study)?link('view:'+a.study,'返回 '+(i?'B':'A')+' 组研究'):'').join('')
   const followup=studyId(s.thermal_link)?b('view:'+s.thermal_link,'查看热学对照',true):
     thermalPair(s)?`<p>将两条热学草案和参考时间常数交给 Codex 匹配预测、选择脉宽。可先查看设计，再确认本地求解。</p>
        ${b('hotspot','设计热学对照',true)}`:''
   const nav=`${followup}<div class="rsMinor">${sources}</div>`
   if(s.readonly||!['ready','budget','waiting'].includes(s.status))
      return (s.readonly?'<p class="rsCall">本轮只供查阅。</p>':'')+nav
   const mechanism=c.focus==='mechanism'
   const change=mechanism?link('switch:selection','切换到选型'):link('switch:mechanism','切换到机制')
   const t=Array.isArray(c.tests)&&c.tests.find(t=>t?.state==='recommended')
   const next=s.status==='ready'?b('step','运行八组几何对照',true):
     s.status==='budget'?b('extend','增加一步预算',true):'<small>自动推进已停止，以下方案仅供审阅。</small>'
   return `<section class="cpActions">
     <div class="between"><b>研究重点 · ${mechanism?'解释机制':'冷板选型'}</b>${change}</div>
     ${t?`<p><b>优先 · ${esc(t.label)}</b>　${esc(t.reason)}</p><small>成本　${esc(t.cost)}</small>`:''}
     <div class="rsMinor">${next}${link('stop','结束本轮')}</div>
     ${canAsk(s)?`<details class="cpAsk"><summary>请 Codex 提出其他解释</summary>
       <p>仅发送下方脱敏数值与分类信息。补充解释只供审阅，不会改变计划或启动求解。</p>
       <pre>${esc(JSON.stringify(c.context,null,2))}</pre>${b('generate','发送摘要给 Codex')}
     </details>`:''}
     ${nav}</section>`
 }
 const canCalibrate=s=>s.investigation==='thermal_trial'&&!s.readonly&&s.status==='tested'&&
      s.trial?.result?.audit?.ok===true&&!s.coupled_link
 const canSplit=s=>s.investigation==='conjugate'&&!s.readonly&&s.status==='tested'&&
      s.coupled?.result?.audit?.ok===true&&!s.ltne_link
 function controls(s){
   if(['thermal_trial','conjugate','ltne'].includes(s.investigation)){
     const validation=s.investigation==='conjugate'
     const split=s.investigation==='ltne'
     const child=validation&&studyId(s.ltne_link)?b('view:'+s.ltne_link,'查看双温复核',true):
        canSplit(s)?b('ltne','设计双温复核',true):
        !validation&&studyId(s.coupled_link)?b('view:'+s.coupled_link,'查看流热复核',true):
        canCalibrate(s)?b('conjugate','设计流热复核',true):''
     const action=s.readonly?'':s.status==='solver'?b('launch',split?'运行双温复核':validation?'启动 COMSOL 流热复核':'运行四组热学对照',true)+link('stop','结束本轮'):
       s.status==='running'?link('collect','检查进度'):''
     return `<div class="rsMinor">${link('view:'+s.parent,split?'返回流热复核':validation?'返回热学对照':'返回竞争假设')}${action}${child}</div>`
   }
   if(s.investigation==='comparison')return comparisonControls(s)
   if(s.readonly)return '<p class="rsCall">本轮只供查阅。</p>'
   if(s.investigation){
     const last=s.campaign?.trials?.at(-1)
     if(s.inquiry&&s.status==='draft')return inquiryUI.draft(s)
     if(s.status==='tested'&&last&&(last.supported!=null||s.campaign.comparison?.winner)){
       const child=s.followups?.[0]
       const c=s.campaign
       const probe=c.pair?c.trials.find(t=>t.factor===c.pair[c.comparison.winner]).conservative_kwh<c.required_kwh:
         last.supported&&last.missing_kwh>1e-8
       return `<div class="rsNext"><h3>下一步研究</h3>
        ${child?`<p>${esc(child.summary)} ${link('view:'+child.study,'查看后续研究')}</p>`:''}
        <p>从${s.campaign.pair?'配对中库存较高的一组':'本次板型'}出发，用已审查记录和预估结果设计新对照。</p>
        <div class="row">${s.audit?.ok?b('inquire','提出新假设',true):''}
        ${probe&&!c.supply_probe?b('probe','推演热源条件'):''}</div></div>`
     }
     if(s.investigation==='heat'&&s.audit?.ok&&['blocked','conditional'].includes(s.status))
        return `<div class="rsNext"><h3>下一步研究</h3><p>可按预设条件比较板型，或从研究问题出发设计新对照。</p><div class="row">${b('explore','设计对照实验',true)}${b('inquire','提出新假设')}</div></div>`
     if(s.investigation==='flow'&&!s.refinement&&s.status==='review'&&s.diagnosis?.action==='refine'){
       const child=s.followups?.[0]
       return `<div class="rsNext">${child?`<p>${esc(child.summary||'')}</p>${b('view:'+child.study,'查看加密研究',true)}`:''}
         ${!child||child.status==='stopped'?b('meshPlan','制定 64³ 加密计划',true):''}
         ${s.kind==='research'?btn('edit','重新核对条件','','link'):link('refine','重新核对条件')}</div>`
     }
     if(s.status==='running')return `<div class="rsNext" role="status">正在等待本机结果，完成后自动审查。${link('collect','检查进度')}</div>`
     if(s.status==='paused')return b('resume','恢复研究')+link('stop','结束本轮')
     if(['ready','solver'].includes(s.status)){
       if(s.campaign)return experimentControls(s)
       const start=s.status==='solver'
       if(s.investigation==='extension'){
         const run=start?b('launch','确认运行扩展',true):studyId(s.route?.reuse)?b('step','执行复核',true):''
         return `<div class="rsMinor">${link('pause','暂停研究')+link('stop','结束本轮')+run}</div>`
       }
       const chain=s.chain&&s.route.tool==='copper-flow'&&s.budget-s.used>=2
       return `<div class="rsNext"><h3>${esc(s.route.label)}</h3><p>${start?'会占用本机求解资源，计算副本单独留档。':s.route.reuse?'重新核对原记录，不启动求解器。':'调用本机压降插件，独立复算后给出余量。'}</p>
          ${chain?'<p>通过数值审查且缺失层流向一致时，自动复算假设压降，占用第 2 步。</p>':''}
          ${b(start?'launch':'step',start?'确认运行 '+(s.refinement?'64³ 加密':s.route.tool==='copper-flow'?'LBM':'COMSOL'):'执行复核',true)}
         </div><div class="rsMinor">${link('pause','暂停研究')+link('stop','结束本轮')}</div>`
     }
     if(s.kind==='research')return ''
     if(s.investigation==='flow'){
       const compare=s.refinement&&studyId(s.comparison_link)?b('view:'+s.comparison_link,'查看竞争假设',true):
         canCompare(s)?b('compare','比较两种杆径',true):''
       return `<div class="actions">${compare}${b('refine','重新核对条件')}${btn('materials/open','渗透率证据库','','link')}</div>`
     }
     return ''
   }
   if(s.kind==='storage'&&s.status==='conditional'&&s.replay?.feasible)
      return `<div class="rsNext"><h3>充热时间够吗？</h3><p>缺少整件记录时，可对首个充热时段检查换热上限，再决定是否运行 COMSOL。</p>${b('thermal','复核充热窗口',true)}</div>`
   const active=['approval','ready','budget','paused'].includes(s.status)
   if(!active)return ''
   let main=''
   if(s.status==='approval')main=approval(s)
   if(s.status==='ready')main=`<div class="rsNext"><small>下一步</small><h3>${esc(s.options[0].label)}</h3>
     <p>${esc(s.options[0].reason)}</p><div class="row">${b('step','只执行一步') }${b('auto','自动推进',true)}</div>
     <small>遇到需确认的变更、审查异常或预算上限时停止。</small>
     ${s.options.slice(1).filter(o=>o.id!=='pause').map(o=>`<p>${link('choose:'+o.id,esc(o.label))}</p>`).join('')}</div>`
   if(s.status==='budget'&&s.budget<8)main=b('extend','将预算增至 '+Math.min(8,s.budget+2)+' 步',true)
   if(s.status==='paused')main=b('resume','恢复研究',true)
   const advice=s.advice, opt=advice&&s.options.find(o=>o.id===advice.choice)
   const advisor=!['ready','approval'].includes(s.status)?'':opt?
    `<section class="rsAdvice"><b>Codex 建议 · ${esc(opt.label)}</b><p>${esc(advice.reason)}</p><p>${esc(advice.hypothesis)}</p>
    ${opt.id==='adjust'?'<small>请在上方确认层厚后试算。</small>':b(opt.id==='pause'?'pause':'choose:'+opt.id,'采纳并执行此步')}</section>`:
    `<details class="rsAdvice"><summary>让 Codex 参与规划</summary><p>只发送可选动作与数值摘要。不含项目名称、材料来源、文件路径或历史对话。建议需手动采纳。</p>
      ${b('advise','发送摘要给 Codex')}</details>`
   return `<div class="rsControls">${main}${advisor}
     <div class="rsMinor">${['ready','approval'].includes(s.status)?link('pause','暂停研究'):''}${link('stop','结束本轮')}</div></div>`
 }
 function show(s){
   if(!item||s.project!==item.id||s.revision!==item.revision)return
   study=s
   if(item.lifecycle==='deleted')s={...s,readonly:true}
   const comparison=s.investigation==='comparison'
   const hot=s.investigation==='thermal_trial'
   const validation=s.investigation==='conjugate'
   const split=s.investigation==='ltne'
   const stats=comparison||hot||validation||split?'':s.targets.capacity_kwh!=null?targets(s.system.requirements.slice(0,3)):targets(s.system.requirements)
   const headline=split&&s.ltne?.result?.audit?.ok?s.ltne.result.decision.split('。')[0]:s.summary
   const extension=s.investigation==='extension'
   const explained=extension&&[s.route?.reason,s.audit?.reason,s.feedback?.next].includes(s.hint)
   const txt=explained||(s.status==='ready'&&s.hint===s.options?.[0]?.reason)||(comparison&&s.status==='waiting')||(hot&&s.trial?.result)||(validation&&s.coupled?.result)||(split&&s.ltne?.result)?'':esc(s.hint)
   const diagnostic=s.investigation==='flow'&&(s.diagnosis||s.refinement)
   const panel=s.kind==='research'?projectUI.study(s)+controls(s)+(extension?'':refinementUI.report(s)+memoryUI.report(s))+
     (s.parent?link('view:'+s.parent,'返回初始研究'):''):
     split?controls(s)+ltneUI.report(s):validation?controls(s)+conjugateUI.report(s):hot?controls(s)+thermalTrialUI.report(s):comparison?controls(s)+comparisonUI.report(s):`${facts(s)}${refinementUI.report(s)}${diagnostic?controls(s):''}${memoryUI.report(s)}
      ${s.campaign?(s.status==='tested'?explorationUI.report(s)+controls(s):controls(s)+explorationUI.report(s)):investigation.report(s)+(diagnostic?'':controls(s))}${replayReport(s)}
      ${s.parent?`<div class="actions">${link('view:'+s.parent,'返回原研究计划')}</div>`:''}
      ${!s.investigation&&s.status==='waiting'&&s.kind==='storage'&&!s.readonly?btn('lab/check:copper-pcm','打开板型初筛','flask'):''}`
   paint(`<div class="rsBar"><div>${pill(labels[s.status],tone(s.status))}<small>已用 ${s.used} / ${s.budget} 步</small></div>
     <div>${link('open','研究记录') }${link('export','导出 JSON')}</div></div>
     <div class="rsSummary"><h3>${esc(headline)}</h3>${txt?`<p>${txt}</p>`:''}</div>
     ${stats}
      <div class="rsColumns${comparison?' cpColumns':''}"><div>${panel}</div>
      <div class="rsTrace">${events(s)}</div></div>`,s.study)
   if(s.status==='running'&&!s.readonly)poll(s,$('researchPane'))
 }
 function poll(s,pane){
   setTimeout(async()=>{
     const active=()=>$('researchPane')===pane&&$('modal').open
     if(!active()||lock===pane)return
     try{
       const fresh=await api('study?study='+s.study)
       if(!active()||lock===pane)return
       if(fresh.status==='running'&&!fresh.readonly)poll(fresh,pane)
       else show(fresh)
     }catch(e){if(active())notice(e.message)}
   },2300)
 }
 function prepare(op){
   if(op==='inquire'||op==='manual'){
     const base=study,local=op==='manual'
     paint(`<form id="rsForm">${local?inquiryUI.manual(base):inquiryUI.form(base)}
       <div class="actions">${link('view:'+base.study,'返回')}<span class="spacer"></span><button class="btn primary" type="submit">${local?'本地预筛':'核对证据与判据'}</button></div></form>`)
     const form=$('rsForm')
     if(local)inquiryUI.bind(form,base)
     form.onsubmit=e=>{
       e.preventDefault()
       if(local)send('advance',{action:'submit',study:base.study,seq:base.seq,proposal:inquiryUI.proposal(form),match_wall:form.elements.match_wall.checked})
       else send('study',{id:base.project,revision:base.revision,parent:base.study,...inquiryUI.read(form)})
     }
     return
   }
   if(op==='explore'){
     const base=study
     paint(`<form id="rsForm">${explorationUI.form(base)}
       <div class="actions">${link('view:'+base.study,'返回基准')}<span class="spacer"></span><button class="btn primary" type="submit">预筛并生成假设</button></div></form>`)
     const form=$('rsForm')
     form.elements.objective.onchange=()=>form.elements.recovery.disabled=form.elements.objective.value==='conservative'
     form.onsubmit=e=>{
       e.preventDefault()
       try{
         send('study',{id:base.project,revision:base.revision,parent:base.study,...explorationUI.read(form)})
       }catch(err){notice(err.message)}
     }
     return
   }
   const heat=op==='thermal',base=op==='hydraulic'?null:study
   paint(`<form id="rsForm">${heat?investigation.thermal(base):investigation.flow(item,base)}
     <div class="actions">${link(base?'view:'+base.study:'open','返回')}<span class="spacer"></span><button class="btn primary" type="submit">评估下一步</button></div></form>`)
   const form=$('rsForm'),cell=form.elements.cell
   if(cell)cell.onchange=()=>form.querySelector('.rsCell').hidden=!cell.checked
   form.onsubmit=e=>{
     e.preventDefault()
     const params=investigation.read(form,item,base,heat)
     send('study',{id:item.id,revision:item.revision,budget:params.chain?2:1,...params})
   }
 }
 async function send(path,request){
   const pane=$('researchPane')
   if(!pane||lock===pane)return
   lock=pane
   const buttons=Array.from(pane.querySelectorAll('button'))
   buttons.forEach(el=>el.disabled=true)
   const alert=$('err')
   alert.textContent=''
   pane.setAttribute('aria-busy','true')
   const pending=document.createElement('div')
   pending.className='rsPending'
   pending.textContent=request.hotspot?'正在复核原始对照并请 Codex 设计热试验…':request.action==='generate'?'Codex 正在根据研究问题和历史证据提出假设…':request.action==='advise'?'Codex 正在比较可选动作…':'正在复核证据与计划…'
   pane.prepend(pending)
   try{
     const result=await api(path,request)
     if($('researchPane')===pane&&$('modal').open)show(result)
   }catch(e){
     alert.textContent=e.message
     if($('researchPane')===pane&&$('modal').open)alert.scrollIntoView({block:'nearest'})
   }finally{
     pending.remove()
     buttons.forEach(el=>el.disabled=false)
     pane.removeAttribute('aria-busy')
     if(lock===pane)lock=null
   }
 }
 async function action(arg){
   const [op,id]=arg.split(':')
   if(!item)throw Error('请先新建或恢复研究。')
   if(op==='open'||op==='source')return open(id)
   if(op==='view')return show(await api('study?study='+id))
   if(item.lifecycle==='deleted'&&op!=='record'&&op!=='export')throw Error('请先从回收站恢复研究。')
   if(op==='hydraulic')return prepare(op)
   if(op==='triage')return send('study',{id:item.id,revision:item.revision})
   if(!study||study.project!==item.id||study.revision!==item.revision)throw Error('请重新打开本版研究。')
   if(op==='ltne'){
     if(!canSplit(study))throw Error('请从已审查的流热复核继续。')
     return send('study',{id:item.id,revision:item.revision,parent:study.study,ltne:true,budget:1})
   }
   if(op==='conjugate'){
     if(!canCalibrate(study))throw Error('请从已审查的两组热点记录设计流热复核。')
     return send('study',{id:item.id,revision:item.revision,parent:study.study,conjugate:true,budget:1})
   }
   if(op==='hotspot'){
     if(!thermalPair(study))throw Error('请从两条热学解释进入。')
     return send('study',{id:item.id,revision:item.revision,parent:study.study,hotspot:true,budget:1})
   }
   if(op==='compare'){
     if(!canCompare(study))throw Error('请重新打开可比较的加密研究。')
     return send('study',{id:item.id,revision:item.revision,parent:study.study,compare:study.compare_peer,budget:2})
   }
   if(op==='generate'&&study.investigation==='comparison'&&!canAsk(study))throw Error('当前比较无法再征求补充解释。')
   if(op==='meshPlan')return send('study',{id:item.id,revision:item.revision,parent:study.study,refinement:true,budget:study.chain?2:1})
   if(['thermal','refine','explore','inquire','manual'].includes(op))return prepare(op)
   if(op==='record')return lab.openRecord(await api('record?run='+id),study.study)
   if(op==='export'){
     const a=document.createElement('a')
     a.href=URL.createObjectURL(new Blob([JSON.stringify(study,null,2)],{type:'application/json'}))
     a.download='research-'+study.study.slice(0,8)+'.json'
     a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1500);return
   }
   const payload={study:study.study,seq:study.seq,action:op}
   if(op==='choose'){payload.action='step';payload.choice=id}
   if(op==='switch'){payload.action='choose';payload.choice=id}
   if(op==='approve'){
     const field=$('rsFraction')
     payload.fraction=field.value===field.defaultValue?study.proposed:Number(field.value)/100
   }
   return send('advance',payload)
 }
 return {action,show,facts,plot,approval,controls,events}
})()
if(typeof module!=='undefined')module.exports=research
