// The same server decision is displayed on the project, in the study and in the export.
const projectUI=(()=>{
 const initial={flow:'检验当前结构沿指定方向的渗透率及其网格敏感性。',geometry:'检查泡沫骨架和孔隙的贯通性。',
   'general-heat':'给定热负荷和参考温度，部件的热阻能否满足温限？',
   'general-flow':'在目标流量下，部件压降能否控制在预算内？',
   'general-storage':'部件可用容量和持续充放热功率能否满足供需要求？',
   'foam-heat':'给定工况下，部件能否同时满足热点温限和允许压降？',
   'foam-flow':'在目标工况下，泡沫材料的压降能否控制在预算内？',
   'foam-storage':'给定供需下，可用容量与充放热能力能否满足系统目标？',
   heat:'该结构的有效导热系数能否解释现有传热表现？',pressure:'给定流速下，介质本体压降是否满足要求？'}
 const link=(topic,label)=>btn('project/child:'+topic,label,'arrow','btn')
 const canEdit=p=>p.lifecycle!=='deleted'&&p.latest===p.revision
 const title={feasible:'通过初筛',insufficient:'待补证据',infeasible:'未通过'}
 const foamTargets={
   'general-heat':['load_kw','inlet_c','max_temp_c','flow_l_min'],
   'foam-heat':['load_kw','inlet_c','max_temp_c','flow_l_min'],
   'foam-flow':['flow_l_min','limit_kpa','fluid','area_cm2','material'],
   'foam-storage':['capacity_kwh','charge_kw','discharge_kw','charge_h','discharge_h','charge_basis']
 }
 function inherit(p,topic){
   const s=p.spec, v=s.inputs||{}, inputs={}
   if(s.kind==='storage'&&['general-storage','foam-storage'].includes(topic)){
     const t=p.result.storage_targets
     if(t)Object.assign(inputs,{capacity_kwh:t.capacity_kwh,charge_kw:t.charge_kw,discharge_kw:t.discharge_kw,charge_basis:'plan'})
   }
   if(s.kind==='cooling'){
     if(topic==='general-heat'||topic==='foam-heat'){
       Object.assign(inputs,{load_kw:s.load,inlet_c:s.inlet,max_temp_c:s.max_temp,flow_l_min:s.flow})
     }
     if(['general-flow','foam-flow','foam-heat'].includes(topic)){
       inputs.flow_l_min=s.flow
       if(s.pump>s.other)inputs.limit_kpa=+(s.pump-s.other).toPrecision(12)
     }
   }
   // Do not inherit measurements or applicability attestations from a different experiment.
   if(s.kind==='research'){
     const keys=foamTargets[topic]||['axis','pitch_mm','ratio','structure','fluid','velocity_m_s','viscosity_mpa_s','length_mm','material']
     for(const k of keys){
       if(v[k]!=null&&v[k]!=='unknown')inputs[k]=v[k]
     }
     if(topic==='flow'){
       inputs.goal='permeability'
       if(v.structure==='orthogonal'){
         inputs.structure='other'
         delete inputs.pitch_mm
         delete inputs.ratio
       }
     }
   }
   return {id:p.id,revision:p.revision,name:p.name,question:initial[topic]||'',inputs}
 }
 function downstream(p){
   const s=p.spec
   const rejected=s.kind==='cooling'&&p.result.status==='infeasible'&&s.evidence==='tested'&&
     s.candidates?.length&&s.pump>s.other&&s.max_temp>s.inlet
   if(!canEdit(p)||(!rejected&&p.result.status!=='insufficient'))return ''
   const choices=[]
   if(s.kind==='storage'){
     choices.push(link('general-storage','一般储热设计'),link('foam-storage','泡沫材料储热设计'))
   }
   if(s.kind==='cooling'){
     const heat=s.max_temp>s.inlet,flow=s.pump>s.other
     if(heat)choices.push(link('general-heat','一般传热设计'))
     if(flow)choices.push(link('general-flow','一般流动设计'))
     if(heat&&flow)choices.push(link('foam-heat','泡沫材料传热设计'))
     if(flow)choices.push(link('foam-flow','泡沫材料流动设计'))
   }
   if(!choices.length)return ''
   return `<div class="pmDown"><b>把系统要求带入部件研究</b>
      <p>${s.kind==='storage'?'沿用容量与功率。计划充热峰值允许重排，指定功率下限单独核对。':rejected?'现有候选超限。可保留原回路约束，设计替代部件。':'按所选方向带入热负荷与温限、流量与压降预算。'}</p>
      <div class="pmChoices">${choices.join('')}</div></div>`
 }
 function actionFor(id){
   if(!/^[a-z][a-z0-9_-]{0,47}$/.test(id))return ''
   const routes={'copper-flow':'research/open','geometry-preview':'project/geometry',materials:'materials/open',edit:'edit'}
   return Object.hasOwn(routes,id)?routes[id]:'lab/check:'+id
 }
 function methods(d){
   return (d.methods||[]).map(m=>{
     const action=actionFor(m.id)
     if(!action)return ''
     const name=m.id==='copper-flow'?'查看流动研究计划':m.label
     return `<div class="pmMethod"><div>${btn(action,esc(name),'arrow','link')}</div><p>${esc(m.reason)}</p></div>`
   }).join('')
 }
 function connections(p){
   const t=p.spec.topic
   if(t==='geometry'&&p.spec.inputs.structure==='kelvin'&&p.result.methods.some(m=>m.id==='geometry-preview'))return link('flow','研究流动')
   if(['pressure','foam-flow'].includes(t)&&p.result.decision==='structure')return link('flow','建立流动研究')
   if(t==='foam-heat'&&p.result.gaps){
     const need=p.result.gaps
     return (need.includes('thermal')?link('general-heat','核对传热条件'):'')+
       (need.includes('hydraulic')?link('foam-flow','核对流动条件'):'')
   }
   if(p.result.status!=='insufficient')return ''
   if(t==='general-heat')return link('foam-heat','泡沫材料传热设计')
   if(t==='general-flow')return link('foam-flow','泡沫材料流动设计')
   if(t==='general-storage')return link('foam-storage','泡沫材料储热设计')
   if(t==='foam-heat')return ''
   if(t==='foam-storage')return link('geometry','生成结构')+link('heat','研究导热')
   return ''
 }
 const states={proposed:'拟定方案',estimated:'仅估算',screened:'模型初筛通过',met:'目标满足',blocked:'未满足',review:'需复核',waiting:'待补证据'}
 const actions={benchmark:'基准验证',stop:'停止下钻',define:'明确判据',collect:'补齐证据',review:'复核条件',compare:'先查物性，再考虑孔尺度',mesh:'先查历史计算',validate:'核验实物',revise:'调整方案'}
 const evidence={proposal:'起步假设',measured:'整件实测',estimate:'模型估算',geometry:'代表性结构',replay:'供需回放',
   partial:'部分实测',missing:'证据不足',unmatched:'工况未对齐'}
 function decision(d,topic){
   const p=d.plan
   if(!p)return ''
   if(topic==='comsol-model')return '<div class="pmDecision"><div>自主建模<span>→</span>求解<span>→</span>复核与迭代</div></div>'
   if(d.compute&&!d.compute.reference&&['benchmark','missing'].includes(d.decision))
     return '<div class="pmDecision"><div>起步假设<span>→</span>本机验证</div></div>'
   const a=d.assessment
   const line=a&&Number.isFinite(a.threshold)?
     `<p>判据　${esc(a.quantity==='conductivity'?'方向导热率':'压降')} ${esc(a.operator)} ${esc(a.threshold)} ${esc(a.unit)}　·　${a.meets?'满足':'未满足'}</p>`:''
   const body=p.evidence==='measured'&&['pressure','foam-flow'].includes(topic)
   return `<div class="pmDecision"><div>${esc(body?'本体实测':evidence[p.evidence]||'输入条件')}<span>→</span>${esc(actions[p.action]||'复核条件')}</div>${line}</div>`
 }
 const fmt=v=>Number.isFinite(v)?Number(v.toPrecision(7)):'—'
 const selected=methods=>methods?.find(m=>m.eligible===true&&m.selected===true)
 function runLink(run){
   return typeof run==='string'&&/^[a-f0-9]{32}$/.test(run)?
     `<a href="/?run=${run}" target="_blank" rel="noopener noreferrer">实验 ${run.slice(0,8)} ↗</a>`:''
 }
 function methodInfo(m,title,collapsed=false){
   const inputs=(m.bindings||[]).map(i=>`<div class="kv"><span>${esc(i.name)}</span><b>${esc(i.value)} ${esc(i.unit)}</b></div>`).join('')
   const rules=(m.rules||[]).map(r=>`<li>${esc(r)}</li>`).join('')
   const quantity=m.quantity_label?` · ${esc(m.quantity_label)} (${esc(m.unit)})`:''
   const version=m.version?` v${esc(m.version)}`:''
   const cost=Number.isInteger(m.cost)?` · 相对开销 ${m.cost}`:''
   const id=typeof m.fingerprint==='string'&&/^[a-f0-9]{64}$/.test(m.fingerprint)?` · 指纹 ${m.fingerprint.slice(0,12)}`:''
   const reason=`<p>${esc(m.reason)}</p>`
   const info=`<p>${esc(m.assumptions)}</p>
     ${rules?`<b>审查规则</b><ul>${rules}</ul>`:''}
     ${inputs?`<details><summary>本版输入 · ${m.bindings.length}</summary>${inputs}</details>`:''}`
   return `<div class="pmCapability">
     <div class="between"><b>${esc(m.label)}</b><small>${title}${quantity}</small></div>
     <small>${esc(m.tool)}${version}${cost}${id}</small>
     ${collapsed&&m.selected?'':reason}
     ${collapsed?`<details><summary>适用条件与审查规则</summary>${m.selected?reason:''}${info}</details>`:info}
     ${m.reuse&&!collapsed?runLink(m.reuse):''}
   </div>`
 }
 function capabilities(entries){
   if(!entries?.length)return ''
   const pick=selected(entries), other=entries.filter(m=>m!==pick)
   return `${pick?methodInfo(pick,pick.reuse?'推荐扩展 · 优先复核':'推荐扩展'):''}
     ${other.length?`<details class="pmAlternatives"><summary>未选扩展 · ${other.length}</summary>
       ${other.map(m=>methodInfo(m,m.eligible?'备选':'未采用',true)).join('')}</details>`:''}`
 }
 function extension(s){
   const a=s.audit, route=s.route, m=a?.metrics, ok=a?.ok===true
   const method=route?methodInfo(route,'本轮扩展',!!a):''
   if(!a)return method
   const checks=(a.checks||[]).map(c=>`<div class="pmCheck"><b>${esc(c.name)}</b><span>${esc(c.value)}</span>
       <strong class="${c.passes?'okTxt':'warnTxt'}">${c.passes?'通过':'未通过'}</strong></div>`).join('')
   return `${method}<section class="pmAudit">
      <div class="between"><b class="${ok?'okTxt':'warnTxt'}">${ok?'审查通过':'审查未通过'}</b>${runLink(a.run||route?.reuse)}</div>
      ${ok&&Number.isFinite(m?.value)?`<div class="pmEstimate">${esc(route?.quantity_label||'模型')}估算　<b>${fmt(m.value)} ${esc(m.unit)}</b></div>`:''}
      ${checks}<p>${esc(a.reason)}</p>
    </section>${ok?feedback(s.feedback):''}`
 }
 function feedback(r,compact=false){
   if(!r)return ''
   const storage=r.kind==='storage', assumed=['ideal','estimate'].includes(r.evidence)
   const heading=r.skipped?'回代暂停':storage?'储热站逐段回放':r.kind==='cooling'?'冷却回路复核':'部件压降复核'
   const tag=assumed?'假设推演':r.status==='feasible'?'工况满足':r.status==='infeasible'?'存在超限':'待补证据'
   const ref=r.origin
   const checks=(r.checks||[]).map(c=>`<div class="kv"><span>${esc(c.name)}</span><b class="${c.passes?'':'warnTxt'}">${esc(c.value)}</b></div>`).join('')
   const table=storage&&r.rows?.length?`<details><summary>查看 ${r.rows.length} 个时段的收支</summary>
     ${tableHtml({headers:r.headers,rows:r.rows.map(row=>row.map(fmt))})}</details>`:''
   const values=storage&&Number.isFinite(r.planned_charge_kw)?`<p>原计划充热峰值 ${fmt(r.planned_charge_kw)} kW　·　回放充热上限 ${fmt(r.charge_kw)} kW　·　放热上限 ${fmt(r.discharge_kw)} kW</p>`:''
   const model=r.evidence==='ideal'?`<p>方向渗透率 ${fmt(r.permeability_m2)} m²　·　表观流速 ${fmt(r.velocity_m_s)} m/s</p>`:''
   const drop=Number.isFinite(r.drop_kpa)?`<p>${r.gaps?.includes('whole')||r.kind==='foam-flow'?'泡沫本体':'部件'}压降 ${fmt(r.drop_kpa)} kPa${Number.isFinite(r.other_kpa)?'　·　管路压降 '+fmt(r.other_kpa)+' kPa':''}</p>`:''
   return `<section class="pmFeedback">
    <div class="between"><b>${heading}</b><small>${tag}</small></div>
    ${compact?'':`<p>${esc(r.summary)}</p>`}${values}${model}${drop}${checks}${table}
    ${assumed?'<small>仅检验模型假设，不能替代样品实测或整件验收。</small>':''}
    ${!compact&&r.next?`<p>${esc(r.next)}</p>`:''}
    ${ref&&/^[a-f0-9]{32}$/.test(ref.id)&&Number.isInteger(ref.revision)?btn('project/reference:'+ref.id+'-'+ref.revision,'查看回代依据 · v'+ref.revision,'back','link'):''}
   </section>`
 }
 function returns(entries){
   if(!entries?.length)return ''
   const buttons=entries.filter(t=>/^[a-f0-9]{32}$/.test(t.study)).map(t=>
     `<button class="pmReturn" type="button" data-act="project/report:${t.study}">
       <span>${esc(t.name)} · v${esc(t.revision)}</span><small>${esc(t.summary)}</small></button>`).join('')
   return buttons?`<details class="pmReturns"><summary>下游回代记录 · ${entries.length}</summary>${buttons}</details>`:''
 }
 function conditions(d){
   if(!d.benchmark||!d.conditions)return ''
   const labels={fluid:'流体或偏好',geometry:'几何与尺寸',thermal_boundary:'热边界',flow_boundary:'流动边界',velocity:'表观流速',initial:'初始条件',lattice:'格子参数'}
   const rows=Object.keys(labels).filter(key=>d.conditions[key])
     .map(key=>`<dt>${labels[key]}</dt><dd>${esc(d.conditions[key])}</dd>`)
   return rows.length?`<dl class="pmConditions">${rows.join('')}</dl>`:''
 }
 function main(p){
   const d=p.result,s=p.spec,editable=canEdit(p)
   const comsol=editable&&typeof comsolUI!=='undefined'&&comsolUI.binding(p)
   const builder=editable&&typeof builderUI!=='undefined'&&builderUI.binding(p)
   const local=builder||comsol||editable&&typeof rbcUI!=='undefined'&&rbcUI.binding(p)
   const comparison=local&&typeof comsolUI!=='undefined'&&({'poiseuille-mpi':'flow','heat-mpi':'heat','rbc-mpi':'channel'})[local.plugin]
   const next=editable?methods(d):'',related=editable?connections(p):''
   const summary=d.plan?.reason||d.summary, hint=d.plan?.next||d.next
   return `<section class="pmStudy">
    <div class="by">${esc(d.title)}<span id="pmStatus" class="pill ${d.benchmark||local&&!local.reference?'neutral':d.plan?.verified?'':'warn'}">${esc(local&&!local.reference&&['benchmark','missing'].includes(d.decision)?'可试算':states[d.plan?.state]||title[d.status]||'研究草案')}</span></div>
    <h1>${esc(s.question)}</h1>
    ${local?`<div class="pmProjectActions">${builder?btn('builderRun','建模并求解','terminal','btn primary'):btn('lab/check:'+local.plugin,local.reference?'本机计算 · 独立对照':'本机计算','terminal','btn primary')}
      ${btn('lab/history','实验记录','flask')}
      ${comparison?btn('lab/comsol-example:'+comparison,'新建 COMSOL 对照','plus'):''}
      ${comsol?btn('builderNew','新建自主模型','plus'):''}
      <small>${builder?`按研究问题调用本机 COMSOL · ${builder.defaults.cores?esc(builder.defaults.cores)+' 核':'自动选核'} · <span id="builderBudget"></span>`:`${comsol?'COMSOL · ':''}${esc(local.model||rbcUI.names[local.plugin])} · 自定义网格 · ${comsol?'自动分配核心':'MPI 自动分配进程'}`}</small></div>
      ${local.reference?`<p class="msg">${esc(local.scope||'此算例仅用于独立对照。')}</p>`:''}<div id="pmMpiRecent"></div>`:''}
    ${s.origin?`<div class="pmOrigin">${btn('project/origin','查看上游研究 · v'+esc(s.origin.revision),'back','link')}</div>`:''}
    <div id="pmInitial"><section class="pmAnswer">${decision(d,s.topic)}<b>${esc(summary)}</b><p>${esc(hint)}</p></section>
    ${feedback(d.replay,d.replay?.summary===summary&&d.replay?.next===hint)}</div>
    <div id="pmRecent"></div>
    ${d.requirements.length?`<div class="pmFacts">${d.requirements.map(f=>`<div><small>${esc(f.name)}</small><strong>${esc(f.value)}</strong></div>`).join('')}</div>`:''}
    ${conditions(d)}<p class="pmScope">${esc(d.strategy)}</p>
    ${next?`<section class="pmMethods"><h3>可用方法</h3>${next}</section>`:''}
    ${related?`<div class="pmFollow"><small>${s.topic==='general-heat'?'沿用前请核对参考温度是否为入口温度、测点是否为热点。':'沿用条件继续研究'}</small><div class="row">${related}</div></div>`:''}
    <div class="pmProjectActions">${btn('research/open','研究计划与记录','list',local?'btn':'btn primary')}
    ${editable&&s.topic==='flow'?btn('lab/check:monitor','流动数值审查','flask'):''}
    ${editable&&['flow','pressure','foam-flow'].includes(s.topic)&&!d.methods.some(m=>m.id==='materials')?btn('materials/open','渗透率资料','group'):''}</div>
   </section>`
 }
 let runTicket=0
 async function localRun(p){
   const holder=$('pmMpiRecent'),cap=p?.result?.compute
   if(!holder||!cap)return
   const ticket=++runTicket
   const rows=await api(`runs?id=${p.id}&revision=${p.revision}`)
   const r=rows.find(r=>r.plugin===cap.plugin)
   if(!r||ticket!==runTicket||$('pmMpiRecent')!==holder||!/^[0-9a-f]{32}$/.test(r.run))return
   const finished=['comsol-macro','comsol-model'].includes(r.plugin)?comsolUI.finishedLabel(r.verified):'试算完成'
   const state={running:'正在计算',finished,interrupted:'已中止',failed:'计算失败'}[r.state]
   holder.innerHTML=`<div class="pmLast"><div class="between"><b>最近计算 · ${esc(state||'待核对')}</b>
    ${btn('lab/record:'+r.run,r.state==='running'?'查看进度或停止':'查看结果','flask','link')}</div>
    <small>${esc(r.source||cap.model)}　${esc(r.started.replace('T',' '))}</small></div>`
   if(r.state==='running')setTimeout(()=>{
     if(ticket===runTicket&&$('pmMpiRecent')===holder)localRun(p).catch(e=>notice(e.message))
   },2000)
 }
 async function recent(p){
   localRun(p).catch(e=>notice(e.message))
   const box=$('pmRecent'),back=$('pmBack')
   if(!box&&!back)return
   const {history,feedback:reports,capabilities:entries}=await api(`studies?id=${p.id}&revision=${p.revision}`)
   if(back&&$('pmBack')===back)back.innerHTML=returns(reports)
   if(!box||$('pmRecent')!==box)return
   const last=history[0]
   const pick=canEdit(p)&&selected(entries)
   const suggestion=pick&&last?.investigation!=='extension'?`<div class="pmLast"><div class="between"><b>${pick.reuse?'可复核已有实验':'推荐扩展'} · ${esc(pick.label)}</b>
       ${btn('research/open','查看研究计划','arrow','link')}</div><p>${esc(pick.reason)}</p></div>`:''
   if(!last){box.innerHTML=suggestion;return}
   if(!/^[a-f0-9]{32}$/.test(last.study))return
   if(last.investigation==='extension'||(p.spec.topic==='flow'&&p.result.methods.some(m=>m.id==='copper-flow'))){
     const labels={solver:'待授权',ready:'可复用',running:'计算中',review:'需复核',tested:'对照完成',
       waiting:'待补证据',paused:'已暂停',stopped:'已停止',archived:'旧版已归档',screened:'模型初筛通过',blocked:'未满足'}
     if(Object.hasOwn(labels,last.status)){
       $('pmInitial').hidden=true
       $('pmStatus').textContent=labels[last.status]
       $('pmStatus').className=['tested','ready','running','screened'].includes(last.status)?'pill':'pill warn'
     }
   }else if($('pmInitial').hidden){
     $('pmInitial').hidden=false
     $('pmStatus').textContent=states[p.result.plan?.state]||title[p.result.status]||'研究草案'
     $('pmStatus').className=p.result.plan?.verified?'pill':'pill warn'
   }
   box.innerHTML=`<div class="pmLast"><div class="between"><b>最近一轮</b>${btn('research/view:'+last.study,'查看研究记录','list','link')}</div>
     <p>${esc(last.summary)}</p></div>${suggestion}`
 }
 function facts(p){
   const d=p.result,deleted=p.lifecycle==='deleted'
   return `<div class="part"><div class="between"><h3>研究条件</h3>${deleted?'':btn('edit','编辑','edit','link')}</div>
    ${d.requirements.map(v=>kv(v.name,v.value)).join('')||`<p class="sub">${deleted?'未填写研究参数。':'可在编辑条件中补充研究参数。'}</p>`}</div>
    <div class="part"><h3>来源与适用条件</h3><p class="evidence">${esc(p.source||(d.benchmark?'未指定的参数为建议值，需通过计算验证。':'未登记数据来源'))}</p></div>
    <div class="part"><h3>判断过程</h3><div class="steps">${d.steps.map(v=>`<div class="step ${v.state==='ok'?'ok':'wait'}">
      <span class="status">${ic(v.state==='ok'?'tick':'info')}</span><b>${esc(v.name)}</b><p>${esc(v.detail)}</p></div>`).join('')}</div></div>`
 }
 function study(s){
   if(s.investigation==='extension')
     return `<section class="pmStudy"><h3>${esc(s.goal)}</h3>${extension(s)}</section>`
   const p=s.topic_plan
   const d=s.audit?.metrics||{}
   const k=Number.isFinite(d.permeability_m2)&&s.audit?.usable?`<p class="rsCall">理想结构渗透率　${esc(d.permeability_m2.toExponential(5))} m²</p>`:''
   const inputs=s.route?.inputs
   return `<section class="pmStudy"><h3>${esc(s.goal)}</h3>
   ${inputs?`<p>${esc(inputs.pitch_mm)} mm 周期 · 杆径比 ${esc(inputs.ratio)} · ${esc(inputs.axis.toUpperCase())} 向 · ${s.refinement?'64³ 加密':'24³ / 32³ / 48³ 网格'}</p>`:''}
   ${k}${s.route?'':decision(p,s.spec?.topic)}${conditions(p)}<p>${esc(p.strategy)}</p>${feedback(s.feedback)}
   ${s.readonly||s.route?'':methods(p)}
   </section>`
 }
 async function geometry(){
   const snapshot=item, v=snapshot.spec.inputs
   const request={structure:v.structure||'kelvin',size:Number(v.size||32),axis:v.axis,pitch_mm:Number(v.pitch_mm),ratio:Number(v.ratio)}
   const g=await api('geometry',request)
   if(item!==snapshot)return
   modal(g.structure==='kelvin'?'周期 Kelvin 骨架':'周期正交杆系',`<p>本次只生成体素结构，材料物性另行指定。${g.structure==='orthogonal'?'三根等直径圆杆在胞元中心正交相交。当前只供几何分析与导出。':''}</p>
     <div id="labPane">${poreUI.geometry(g,g.reason)}</div>
     <div class="actions">${btn('project/download','导出体素与几何参数','list')}
     ${g.flow_enabled?link('flow','沿用结构研究流动'):''}</div>`)
   if(g.bits)poreUI.mountSlice(g)
   $('modal').querySelector('[data-act="project/download"]').onclick=event=>{
     event.stopPropagation()
     const data={...g,layout:'ZYX, x fastest, least significant bit first, base64, 1 = solid',
       origin:{id:snapshot.id,revision:snapshot.revision}}
     const a=document.createElement('a')
     a.href=URL.createObjectURL(new Blob([JSON.stringify(data)],{type:'application/json'}))
     a.download=`${g.structure}-${g.size}-${g.axis}.json`
     a.click()
     setTimeout(()=>URL.revokeObjectURL(a.href),1000)
   }
 }
 async function action(key){
   const [op,topic]=key.split(':')
   if((op==='child'||op==='geometry')&&(!item||!canEdit(item)))throw Error('请先打开可编辑的研究。')
   if(op==='child')return entry.open(topic,false,inherit(item,topic))
   if(op==='geometry')return geometry()
   if(op==='reference'&&/^[a-f0-9]{32}-[0-9]+$/.test(topic)){
     const [id,revision]=topic.split('-')
     if($('modal').open)$('modal').close()
     return openItem(id,Number(revision))
   }
   if(op==='report'&&/^[a-f0-9]{32}$/.test(topic)){
     const state=await api('study?study='+topic)
     await openItem(state.project,state.revision)
     research.show(state)
     return
   }
   if(op==='origin'&&item){
     const ref=item.spec.origin
     if($('modal').open)$('modal').close()
     return openItem(ref.id,ref.revision)
   }
 }
 return {inherit,methods,main,downstream,facts,action,study,recent,localRun,feedback,returns,capabilities}
})()
if(typeof module!=='undefined')module.exports=projectUI
