const inquiryUI=(()=>{
 const energy=x=>Number.isFinite(x)?x.toFixed(2)+' kWh':'—'
 const action=(id,label,primary=false)=>btn('research/'+id,label,'',primary?'btn primary':'btn')
 const fact=(key,value)=>`<div class="rsFact"><span>${esc(key)}</span><b>${esc(value)}</b></div>`
 const names={aspect:'等体积调整面积（m²）',area:'仅改面积（m²）',thickness:'板厚（mm）',fraction:'A 层占比（小数）',
   htc:'壁面换热系数（W/(m²·K)）',order:'反转层序',evidence:'待补实验或其他想法'}
 function form(s){
   const pair=s.campaign?.pair,winner=s.campaign?.comparison?.winner
   const m=winner?s.campaign.trials.find(t=>t.factor===pair[winner]).audit.metrics:s.audit.metrics
   const gain=Number((s.window.required_kwh*.0125).toPrecision(4))
   return `<h3>提出新的研究问题</h3>
    <p>从本次已复核的板型出发。库存上限 ${energy(m.upper_kwh)}，保守库存 ${energy(m.conservative_kwh)}。</p>
    <label>研究问题<input name="question" type="text" required maxlength="400" value="保持供需不变，怎样提高首个充热时段末的可用库存？"></label>
    <div class="rsPair"><label>检验指标<select name="metric"><option value="conservative_kwh">保守库存</option><option value="upper_kwh">库存上限</option></select></label>
    <label>至少提高（kWh）<input name="gain_kwh" type="number" min="0" step="any" value="${gain}" required></label></div>
    <label class="rsCheck"><input name="fixed_material" type="checkbox" checked>保持铜与 PCM 用量不变</label>
    <p class="rsNote">用量固定时可等体积调整板型、改变壁面换热或反转层序。取消勾选也可改变面积、厚度或层厚比例。计算条件由这些选项约束，请核对提案是否符合问题中的其他要求。</p>
    <label>最多复核几组<select name="budget"><option>1</option><option selected>2</option><option>3</option></select></label>
    <p class="rsNote">先在本机核对原始证据和供能上限。下一步可预览将发送给 Codex 的内容，也可以手填假设。</p>`
 }
 function read(form){
   const f=new FormData(form)
   return {budget:Number(f.get('budget')),inquiry:{question:f.get('question').trim(),metric:f.get('metric'),
     gain_kwh:Number(f.get('gain_kwh')),fixed_material:f.has('fixed_material')}}
 }
 function brief(s){
   const c=s.campaign,x=c.context
   if(!x)return ''
   const h=x.history
   return `<section class="iqBrief"><h3>${esc(s.inquiry.question)}</h3>
    ${fact('基准板',x.inputs.area+' m² · '+x.inputs.thickness+' mm')+fact(c.metric_label,energy(c.baseline_kwh)+' → '+energy(c.target_kwh))}
    <p class="rsNote">${x.fixed_material?'铜和 PCM 用量固定':'允许材料用量变化'} · 审查记录 ${h.audited.length} 条 · 稳态初筛 ${h.steady.length} 条 · 快速预估 ${h.screened.length} 条 · 失败记录 ${h.failures.length} 条</p>
    <details><summary>${s.status==='draft'?'预览发送给 Codex 的数据':'查看登记的问题与证据摘要'}</summary><pre>${esc(JSON.stringify(x,null,2))}</pre></details></section>`
 }
 function draft(s){
   return `${brief(s)}<section class="rsNext iqStart">
     <h3>生成实验提案</h3>
     <p>将上述问题、参数和历史摘要发给当前配置的 Codex，最多提出三项假设。请勿在问题中填写敏感信息。新求解需要另行确认。</p>
     <div class="row">${action('generate','发送并生成假设',true)}${action('manual','仅在本机填写')}</div>
    </section><div class="rsMinor">${action('stop','结束本轮')}</div>`
 }
 function manual(s){
   const c=s.campaign
   const options=[...Object.keys(c.context.ranges),'order','evidence'].map(k=>`<option value="${k}">${names[k]}</option>`)
   return `<h3>在本机提出假设</h3><p>${esc(s.inquiry.question)}</p>
     <p>${esc(c.metric_label)}的检验线为 ${energy(c.target_kwh)}。只做本地预筛。</p>
     <label>研究假设<input name="hypothesis" required maxlength="160"></label>
     <label>物理机理<input name="mechanism" required maxlength="160"></label>
     <label>什么结果会推翻假设<input name="falsifier" required maxlength="160"></label>
     <div class="rsPair"><label>单项改动<select name="factor">${options.join('')}</select></label>
     <label>新取值（绝对值）<input name="value" type="number" step="any" required></label></div>
     <div class="rsNote" id="iqRange"></div>
     <div id="iqMatchOption" hidden><label class="rsCheck"><input type="checkbox" name="match_wall">同时预筛原板型上相同壁面总热导的换热组</label></div>`
 }
 function bind(form,s){
   const {factor,value}=form.elements
   factor.onchange=()=>{
     const range=s.campaign.context.ranges[factor.value]
     value.disabled=!range
     value.value=''
     if(range)[value.min,value.max]=range
     form.elements.match_wall.checked=false
     form.querySelector('#iqMatchOption').hidden=factor.value!=='aspect'||s.budget<2
     form.querySelector('#iqRange').textContent=range?'可选范围 '+range.join(' 至 '):'该项无需填写数值。'
   }
   factor.onchange()
 }
 function proposal(form){
   const f=new FormData(form)
   return {hypothesis:f.get('hypothesis'),mechanism:f.get('mechanism'),falsifier:f.get('falsifier'),
     factor:f.get('factor'),value:f.has('value')?Number(f.get('value')):null}
 }
 function ideas(s){
   const c=s.campaign
   if(!c.author)return ''
   const card=(r,excluded)=>{
     const p=r.proposal
     const trial=c.trials.find(t=>t.factor===r.factor)
     const selected=c.selected===r.factor
     const status=excluded?'未安排':trial?'已复核':selected?'本次选择':'备选'
     return `<details class="iqItem" ${selected||trial?'open':''}>
       <summary>${esc(r.label)}<small>${status}</small></summary>
       <p>${esc(p.hypothesis)}</p><p><b>机理假设</b>　${esc(p.mechanism)}</p>
       <p><b>证伪条件</b>　${esc(p.falsifier)}</p>
       ${r.condition?fact('实际改动',r.condition):''}
       ${Number.isFinite(r.predicted_kwh)?fact('本地预估',energy(r.predicted_kwh)):''}
       ${excluded?`<p class="iqReason">${esc(r.reason)}</p>`:`<p class="rsNote">${esc(r.reason)}</p>`}
       </details>`
   }
   return `<section class="iqIdeas"><h3>${c.author==='codex'?'Codex 提案':'研究者提案'}与本地审查</h3>
    <p class="rsNote">仅按登记的库存指标判断。机理与证伪条件是研究设想，需独立验证。</p>
    ${c.candidates.map(r=>card(r,false)).join('')}${c.excluded.map(r=>card(r,true)).join('')}
    </section><details class="iqArchive"><summary>研究问题与历史证据</summary>${brief(s)}</details>`
 }
 function comparison(c){
   const trial=key=>c.trials.find(t=>t.factor===c.pair[key])
   const winner=c.comparison?.winner, best=winner&&trial(winner)
   const row=(name,key)=>{
     const t=trial(key),r=c.candidates.find(r=>r.factor===c.pair[key]),p=r.inputs
     const fmt=v=>Number.isFinite(v)?Number(v.toPrecision(6)):'—'
     const status=!t?'快速预估':t.borderline?'临界，待判断':t.supported==null?'偏差待查':t.supported?'达到检验线':'低于检验线'
     return `<div class="iqArm ${key===winner?'iqBest':''}"><b>${name}</b>
       <strong>${energy(t?t.observed_kwh:r.predicted_kwh)}</strong>
       <span>${fmt(p.area)} m² · ${fmt(p.thickness)} mm</span>
       <span>h = ${fmt(p.htc)} W/(m²·K)</span>
       <small>${status}</small></div>`
   }
   const left=best?c.required_kwh-best.conservative_kwh:0
   const room=best?Math.max(0,c.bounds.conservative_ceiling_kwh-best.conservative_kwh):0
   return `<section class="iqMatch"><h3>配对比较 · ${esc(c.metric_label)}</h3>
    <small>两组铜与 PCM 用量相同，壁面总热导 hA 均为 ${Number((c.pair.ua_w_k/1000).toPrecision(6))} kW/K</small>
    <div class="iqArms">${row('等体积改形','aspect')+row('增强壁面换热','htc')}</div>
    ${fact('原板'+c.metric_label,energy(c.baseline_kwh))}
    ${c.comparison?fact('改形组减换热组',energy(c.comparison.gap_kwh)):''}
    <p class="rsNote">两组差值的绝对值超过 ${energy(2*c.tolerance_kwh)} 才判断高低。单组检验线为 ${energy(c.target_kwh)}，临界范围为 ±${energy(c.tolerance_kwh)}。</p>
    ${left>0?`<p class="iqLimit">按${winner==='aspect'?'改形组':'换热组'}的保守库存，距原目标还差 <b>${energy(left)}</b>。在当前材料、可用比例和供热窗口下，最多还能提高 ${energy(room)}。建议先核对热源条件。</p>`:''}
   </section>`
 }
 return {form,read,draft,manual,bind,proposal,ideas,comparison}
})()
if(typeof module!=='undefined')module.exports=inquiryUI
