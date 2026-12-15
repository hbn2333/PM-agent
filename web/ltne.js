const ltneUI=(()=>{
 const finite=Number.isFinite
 const list=v=>Array.isArray(v)?v:[]
 const text=v=>typeof v==='string'?v.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;'):''
 const note=(k,v)=>text(v)?`<p><b>${k}</b>　${text(v)}</p>`:''
 const num=v=>finite(v)?String(+v.toPrecision(6)):'—'
 const unit=(v,u,scale=1)=>finite(v)&&finite(v*scale)?num(v*scale)+' '+u:'—'
 const ratio=v=>finite(v)&&v>0&&v<1?v.toFixed(2):'—'
 const validLoad=v=>finite(v)&&v>=0
 const group=i=>i?'B':'A'
 const gUnit='W/(m³·K)'

 function conditions(i){
   const fields=[['设计功率',unit(i.power,'W')],['直接求解功率',unit(i.probe_power,'W')],['温限',unit(i.limit,'℃')],
      ['流量',unit(i.flow,'L/min',60000)],['入口温度',unit(i.inlet,'℃')],['脉冲时长',unit(i.pulse,'s')]]
   return `<dl>${fields.filter(([,v])=>v!=='—').map(([k,v])=>`<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>`
 }
 function design(plan){
   const i=plan.inputs||{}
   const ratios=list(i.ratios).slice(0,2).map((r,j)=>group(j)+' '+ratio(r)).join('，')
   const values=list(i.g_values).map(num).join('、')
   return `<section class="lnPlan">
      <h3>${text(plan.question)||'局部热非平衡对照'}</h3>
      ${note('控制条件',plan.controls)}${note('判据',plan.criterion)}${note('适用范围',plan.scope)}
      ${conditions(i)}
      ${ratios?`<p>杆径比　${ratios}</p>`:''}
      ${values?`<p>假设体积换热系数 g　${values} ${gUnit}</p>`:''}
   </section>`
 }
 function decision(r,passed){
   if(!r)return ''
   const verdict=passed?'审查通过':r.audit?.ok===false?'审查未通过':'等待数值审查'
   const audit=r.audit?.detail?.replace?.(/ 0\.000%/g,' 小于 0.001%')
   return `<section class="lnDecision${passed?'':' lnWarn'}">
     <h3>${verdict} · 模型筛查</h3>
     ${passed?note('研究决策',r.decision):''}${note('下一步',r.next)}${note('适用范围',r.scope)}
     ${note('数值审查',audit)}
   </section>`
 }
 function reasoning(r){
   const items=list(r.revisions).filter(Boolean).map(v=>`<article>
      <div class="between"><b>${text(v.label)}</b><strong>${text(v.verdict)}</strong></div>
      <p>${text(v.reason)}</p></article>`)
   const scenarios=list(r.scenarios).filter(Boolean).map(s=>`<article>
      <div class="between"><b>${text(s.label)} · ${unit(s.power,'W')}</b><strong>${text(s.decision)}</strong></div>
      <p>${text(s.reason)}</p></article>`)
   return (items.length?`<section class="lnReasons"><h3>判断依据与修订</h3>${items.join('')}</section>`:'')+
     (scenarios.length?`<section class="lnReasons"><h3>原流量下的负载场景</h3>
       <small>复用主工况结果，评估各负载下是否需要继续研究。</small>${scenarios.join('')}</section>`:'')
 }

 function loads(arms,peak){
   const values=arms.map(a=>a?.limit_w)
   const diff=values.every(validLoad)?values[1]-values[0]:null
   const direction=diff===0?'两组相同':diff>0?'B 更高':'A 更高'
   const rows=values.map((v,j)=>{
     const bar=validLoad(v)&&peak>0?`<i class="lnBar" style="width:${+(100*(v/peak)).toFixed(4)}%"></i>`:''
     return `<div class="lnLoad"><b>${group(j)}</b>
       <span class="lnTrack" aria-hidden="true">${bar}</span><span>${validLoad(v)?unit(v,'W'):'—'}</span></div>`
   })
   return `<div class="lnPair">${rows.join('')}</div>`+
     (finite(diff)?`<small>B − A　${diff>0?'+':''}${unit(diff,'W')} · ${direction}</small>`:'')
 }
 function temperatures(groups,i){
   const heading=finite(i.probe_power)?unit(i.probe_power,'W')+' 直接求解':'直接求解'
   const rows=groups.map(g=>g.arms.map((a,j)=>`<tr>
       <th scope="row">${g.label} · ${group(j)}</th>
       <td>${num(a?.steady_c)} / ${num(a?.pulse_c)}</td>
       <td>${g.lte?'单温度场':num(a?.delta_steady_k)+' / '+num(a?.delta_pulse_k)}</td></tr>`).join('')).join('')
   return `<details class="lnTemperatures"><summary>${heading} · 热点温度与两相温差</summary>
     <p>两列均按稳态 / 脉冲排列。${finite(i.pulse)?'脉冲时长 '+unit(i.pulse,'s')+'。':''}</p>
     <div class="lnScroll"><table><thead><tr><th>模型与组别</th><th>热点温度（℃）</th><th>两相温差（K）</th></tr></thead>
       <tbody>${rows}</tbody></table></div></details>`
 }
 function figure(r,i){
   const rows=list(r.rows).filter(row=>finite(row?.g)&&row.g>0)
   const base=list(r.baseline)
   const data=rows.map(row=>({label:'g = '+num(row.g),arms:list(row.arms)}))
   if(base.length)data.unshift({label:'LTE',arms:base,lte:true})
   if(!data.length)return ''
   // Keep the same material in A and B even if one calculation reports the arms in reverse order.
   const ratios=[0,1].map(j=>i.ratios?.[j]??data[0].arms[j]?.ratio)
   const groups=data.map(g=>({...g,arms:ratios.map(v=>
     finite(v)&&v>0&&v<1?g.arms.find(a=>a?.ratio===v):null)}))
   const peak=groups.flatMap(g=>g.arms).reduce((m,a)=>validLoad(a?.limit_w)?Math.max(m,a.limit_w):m,0)
   const title=finite(i.limit)?'达到 '+unit(i.limit,'℃')+' 的模型负载':'达到温限的模型负载'
   const bars=groups.map(g=>`<article><b>${g.label}</b>${loads(g.arms,peak)}</article>`).join('')
   return `<figure class="lnChart">
     <figcaption>持续集中加热 · ${title}</figcaption>
     <p>杆径比　<b class="lnA">A ${ratio(ratios[0])}</b>　<b class="lnB">B ${ratio(ratios[1])}</b></p>
     <small>LTE 为局部热平衡基准。LTNE 分别计算两相温度，假设体积换热系数 g 的单位为 ${gUnit}。</small>
     ${bars}
     <small>同图各条从零起算。负载仅用于模型筛查，不能作为实物额定功率。</small>
     ${temperatures(groups,i)}
   </figure>`
 }
 function verification(c){
   if(!c)return ''
   const i=c.inputs||{}
   return `<section class="lnChallenge"><h3>额外验证 · ${text(c.label)||'改变流量与负载'}</h3>
     ${note('研究决策',c.decision)}${note('下一步',c.next)}${note('适用范围',c.scope)}
     ${conditions(i)}${figure(c,i)}</section>`
 }
 function report(s){
   if(s?.investigation!=='ltne'||!s.ltne)return ''
   const plan=s.ltne.plan||{},r=s.ltne.result
   const passed=r?.audit?.ok===true
   return `<div class="lnPanel">
     ${decision(r,passed)}
     ${passed?`${conditions(plan.inputs||{})}${figure(r,plan.inputs||{})}${reasoning(r)}
       <details><summary>回看主工况方案和判据</summary>${design(plan)}</details>
       ${verification(r.challenge)}`:design(plan)}
   </div>`
 }
 return {report}
})()
if(typeof module!=='undefined')module.exports=ltneUI
