const explorationUI=(()=>{
 const fixed=(x,digits=2)=>Number.isFinite(x)?x.toFixed(digits):'—'
 const unit=x=>fixed(x)+' kWh'
 const change=x=>Number.isFinite(x)?(x>0?'+':'')+Number(x.toFixed(2))+'%':'—'
 const material=a=>`铜体积 ${change(a.changes.copper_change_pct)}　PCM 体积 ${change(a.changes.pcm_change_pct)}`
 const stat=(label,value)=>`<div class="rsFact"><span>${esc(label)}</span><b>${esc(value)}</b></div>`
 function form(s){
   const m=s.audit.metrics
   const opts=[['order','反转层序','交换迎热面，材料不变'],['htc','壁面换热系数','提高 50% 或 100%'],
     ['area','迎热面积','增加 10% 或 25%'],['thickness','整板厚度','增加 10% 或 25%']]
   return `<h3>设计单变量对照</h3>
    <p>基准库存上限 ${unit(m.upper_kwh)}，保守估计 ${unit(m.conservative_kwh)}，目标 ${unit(s.window.required_kwh)}。</p>
    <label>研究问题<select name="objective"><option value="diagnose">哪项改动能缓解库存缺口？</option>
      <option value="conservative">保守库存能达到原目标吗？</option></select></label>
    <div class="rsPair"><label>至少补回上限缺口（%）<input name="recovery" value="50" type="number" min="0.01" max="100" step="any" required></label>
     <label>最多复核几组<select name="budget"><option>1</option><option selected>2</option><option>3</option><option>4</option></select></label></div>
    <h3>允许改变的因素</h3><div class="xpFactors">${opts.map(([id,title,note])=>`<label class="rsCheck">
      <input type="checkbox" name="factor" value="${id}" checked><span>${title}<small>${note}</small></span></label>`).join('')}</div>
    <div class="rsNote">每组均从基准板出发。先检查供能上限，再用有限体积模型预筛。每次 COMSOL 复核单独确认，复用已有结果也计一组。达到判据时提前停止。</div>`
 }
 function read(form){
   const fields=new FormData(form)
   const factors=fields.getAll('factor')
   if(!factors.length)throw Error('请至少选择一个允许改变的因素。')
   return {budget:Number(fields.get('budget')),explore:{factors,objective:fields.get('objective'),
     recovery:Number(fields.get('recovery')||50)/100}}
 }
 function result(t,c){
   const verdict=Math.abs(t.discrepancy_kwh)>c.tolerance_kwh?'预测偏差过大，暂缓判断':
     t.borderline?'接近判据，暂缓判断':t.supported?'达到对照判据':'未达对照判据'
   const max=Math.max(c.required_kwh,t.observed_kwh,t.predicted_kwh,c.baseline_kwh)
   const bar=(name,v,style)=>`<div class="xpRow"><span>${name}</span>
     <div><i class="${style}" style="width:${v/max*100}%"></i><em style="left:${c.target_kwh/max*100}%"></em></div><b>${fixed(v)}</b></div>`
   return `<section class="rsPlot xpOutcome"><div class="between"><h3>${esc(t.label)}</h3><small>${verdict}</small></div>
     <p>${esc(t.condition)}</p>
     <div class="xpChart">${bar('原板',c.baseline_kwh,'xpBase')+bar('预估',t.predicted_kwh,'xpPred')+bar('COMSOL',t.observed_kwh,'xpActual')}</div>
     <small>${esc(c.metric_label)}（kWh）　竖线为检验线 ${fixed(c.target_kwh)}</small>
     ${stat('本次提高',unit(t.gain_kwh))+stat(c.metric==='conservative_kwh'?'库存上限':'保守库存',unit(c.metric==='conservative_kwh'?t.upper_kwh:t.conservative_kwh))+stat('按上限回代，至少缺热',unit(t.missing_kwh))}
     <div class="rsNote">${material(t)}。固定原供需，后续放宽功率和容量上限。结论仅适用于该模型与工况。</div>
     <details><summary>查看预设问题和逐段结果</summary><p>${esc(t.hypothesis)}</p>
       ${stat('预测偏差（求解值减预估）',fixed(t.discrepancy_kwh,3)+' kWh')}
       ${(t.impact?.rows||[]).map(r=>stat('第 '+r.period+' 段',unit(r.inventory)+' · 缺 '+unit(r.missing))).join('')}</details>
    </section>`
 }
 function supply(c){
   const probe=c.supply_probe
   if(!probe)return ''
   const hot=probe.recommended
   const h=probe.hours.at(-1),p=probe.charge_kw.at(-1)
   const equal=hot&&h.conservative_kwh>=probe.threshold_kwh&&p.conservative_kwh>=probe.threshold_kwh&&h.supply_kwh===p.supply_kwh
   const group=(key,label,suffix)=>{
     const rows=probe[key],last=rows.at(-1)
     const head=label+' '+last.value+suffix
     return `<details><summary>${head} · ${unit(last.conservative_kwh)}</summary>
       <p>每档依次列出可供热量、实际吸热预估和保守库存预估，单位 kWh。</p>
       ${rows.map(r=>stat(r.value+suffix,[r.supply_kwh,r.input_kwh,r.conservative_kwh].map(v=>fixed(v)).join(' / '))).join('')}</details>`
   }
   const summary=hot?(hot==='hours'?'优先核实能否延长充热时间':'优先核实能否提高净供热功率'):'所试条件均未超过筛查线'
   return `<section class="rsPlot xpSupply"><h3>${summary}</h3>
     <p>固定${c.comparison?.winner==='aspect'?'等体积改形板':c.comparison?.winner==='htc'?'增强壁面换热组':'对照板'}，分别预估两种条件下的保守库存。原供需未变，以下条件尚未经 COMSOL 复核。</p>
     ${group('hours','延长到',' h')+group('charge_kw','提高到',' kW')}
     ${equal?`<p>两档可供热量均为 ${unit(h.supply_kwh)}。同供热量时优先核对保持原功率的方案，实际选择取决于可用时长和功率。</p>`:''}
     <p class="rsNote">从原值增加 10% 起，每档增加原值的 10%，最多增至两倍。列出各自首次达到 ${unit(probe.threshold_kwh)} 或最后一档。优先核实达线且所需供热量较小的条件。仍需确认热源和时段能否调整。</p></section>`
 }
 function report(s){
   const c=s.campaign,b=c.bounds
   if(s.status==='draft')return ''
   const row=a=>`<details class="xpCandidate"><summary><span>${esc(a.label)}</span><b>${unit(a.predicted_kwh)}</b>
     <small>${esc(a.condition)}${a.factor===c.selected?' · 本次选择':''}</small></summary>
     <div>${esc(a.reason)}</div><p>${material(a)}</p>
     ${a.screen.map(p=>stat(p.condition,unit(p.predicted_kwh))).join('')}</details>`
   const active=c.candidates.find(a=>a.factor===c.selected)
   return `${c.pair?inquiryUI.comparison(c):''}
    ${active?`<section class="rsPlot"><h3>待检验 · ${esc(active.label)}</h3>
      ${stat('改变条件',active.condition)+stat('原板'+c.metric_label,unit(c.baseline_kwh))+
        stat('对照检验线',unit(c.target_kwh))+stat('预计'+c.metric_label,unit(active.predicted_kwh))}
      <p class="rsNote">${material(active)}。每次只调整当前因素。</p></section>`:''}
    ${c.pair&&c.comparison?`${supply(c)}<details class="iqArchive"><summary>逐组查看 COMSOL 复核与供需回算</summary>${c.trials.map(t=>result(t,c)).join('')}</details>`:
      [...c.trials].reverse().map(t=>result(t,c)).join('')+supply(c)}
    ${s.inquiry?(c.author?inquiryUI.ideas(s):`<p>研究问题　${esc(s.inquiry.question)}</p>`):''}
    <section class="xpLimits"><h3>供能约束</h3>
      ${stat('本段最多供热',unit(b.supply_kwh))+stat('保守库存理论上限',unit(b.conservative_ceiling_kwh))}
      <p>在给定材料和线性相变假设下，要让保守库存达到 ${unit(c.required_kwh)}，至少需输入 <b>${unit(b.needed_input_kwh)}</b>。实际需求可能更高。</p>
      <details><summary>查看计算前提</summary><p>${esc(b.reason)}</p><p>保守估计按已熔潜热乘可用比例，另受系统效率限制。这里取两层中较低的显热与潜热之比，给出乐观的供能下限。</p></details>
    </section>
    ${!s.inquiry&&c.candidates.length?`<section class="xpReview"><h3>单变量预筛</h3>
     <p class="rsNote">各因素只列出一个代表条件，点开看全部预估。优先选择有望超过检验线且材料增量小的条件。</p>
     ${c.candidates.map(row).join('')}
     <small>基准最大偏差 ${fixed(c.baseline_error_kwh,3)} kWh。差异筛查线 ${unit(c.tolerance_kwh)}。预估用于排序。</small></section>`:''}
    ${s.inquiry?'':c.excluded.map(a=>`<p class="rsNote">${esc(a.label)} · ${esc(a.reason)}</p>`).join('')}`
 }
 return {form,read,report}
})()
if(typeof module!=='undefined')module.exports=explorationUI
