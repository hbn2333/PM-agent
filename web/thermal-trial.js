const thermalTrialUI=(()=>{
 const finite=Number.isFinite
 const list=v=>Array.isArray(v)?v.filter(Boolean):[]
 const text=v=>typeof v==='string'?v.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;'):''
 const num=(v,p=6)=>finite(v)?String(+v.toPrecision(p)):'—'
 const delta=(a,b)=>finite(a)&&finite(b)&&finite(a-b)?a-b:null
 const signed=(v,p=4)=>(finite(v)&&v>0?'+':'')+num(v,p)
 const pct=x=>finite(x)&&x>=0&&x<=1?num(x*100)+'%':'—'
 const ratio=m=>finite(m?.ratio)&&m.ratio>0&&m.ratio<1?m.ratio.toFixed(2):'—'
 const value=(v,u='',scale=1)=>finite(v)&&finite(v*scale)?num(v*scale)+(u?' '+u:''):'—'
 const note=(key,v)=>text(v)?`<p><b>${key}</b>　${text(v)}</p>`:''
 const cvUnit='J/(m³·K)',kUnit='W/(m·K)'

 function conditions(plan){
   const c=plan.conditions||{}
   const fields=[
    ['总功率',value(c.power,'W')],['入口温度',value(c.inlet,'℃')],['设计流量',value(c.flow,'L/min')],
    ['热源边长占比',pct(c.fraction)],['脉冲时长',value(c.pulse,'s')],['判据阈值',value(plan.threshold_c,'℃')]]
   const pair=(a,b,u)=>num(a)+' / '+num(b)+' '+u
   return `<section class="ttPlan">
      <h3>热响应对照方案</h3>
      ${note('设计依据',plan.rationale)}${note('控制条件',plan.controls)}
      <dl>${fields.map(([k,v])=>`<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>
      <details><summary>几何与热物性输入</summary>
       <p>边长 ${value(c.side,'mm',1000)}，多孔层厚度 ${value(c.thickness,'mm',1000)}，${finite(c.face)?'铜底板厚度 '+value(c.face,'mm',1000)+'，':''}换热系数 ${value(c.h,'W/(m²·K)')}。</p>
       <p>固相 / 流体导热系数　${pair(c.k_s,c.k_f,kUnit)}</p>
       <p>固相 / 流体体积热容　${pair(c.cv_s,c.cv_f,cvUnit)}</p></details>
    </section>`
 }
 function hypotheses(plan,revisions){
   const rows=list(plan.hypotheses).map(h=>{
     const r=list(revisions).find(item=>item.id===h.id)
     const title=h.id==='spread'?'热扩散':h.id==='storage'?'热容效应':'待检验'
     return `<article class="ttClaim">
       <div class="between"><b>${title}</b><strong>${text(r?.verdict)}</strong></div>
       ${note('假设',h.claim)}${r?note('依据',r.reason)+note('修订',r.revision):''}
       <details${r?'':' open'}><summary>预测与证伪条件</summary>
         ${note('预测',h.prediction)}${note('证伪条件',h.falsifier)}</details></article>`
   })
   return rows.length?`<section><h3>${list(revisions).length?'假设复核':'待检验假设'}</h3>${rows.join('')}</section>`:''
 }

 // Pair the original samples only. Dropping or interpolating a point could change the sign.
 function samples(spot){
   const a=spot?.a?.series,b=spot?.b?.series
   if(!Array.isArray(a)||!Array.isArray(b)||a.length!==b.length||a.length<2)return null
   const rows=[]
   for(let i=0;i<a.length;i++){
     const t=a[i]?.t_s
     const step=delta(a[i]?.step_c,b[i]?.step_c),pulse=delta(a[i]?.pulse_c,b[i]?.pulse_c)
     if(!finite(t)||t<0||t!==b[i]?.t_s||(i&&t<=a[i-1].t_s)||step===null||pulse===null)return null
     rows.push({t,step,pulse})
   }
   return rows
 }
 function plot(spot,pulse,media,tol){
   const rows=samples(spot)
   if(!rows)return '<p class="rsNote">集中热源的配对时间或温度数据不完整，无法绘制温差曲线。</p>'
   // Keep the initial transient readable. Trim only a settled tail, never the data table.
   const final=rows.at(-1)
   const settled=rows.findIndex((r,i)=>r.t>=Math.max(20,8*pulse)&&
     rows.slice(i).every(v=>Math.abs(v.step-final.step)<tol/10&&Math.abs(v.pulse-final.pulse)<tol/10))
   const shown=settled>=2?rows.slice(0,settled+1):rows
   const first=shown[0].t,last=shown.at(-1).t
   const active=finite(tol)&&tol>0?rows.filter(r=>Math.abs(r.step)>tol):[]
   const flips=active.filter((r,i)=>i>0&&active[i-1].step*r.step<0)
   let insight=''
   if(flips.length===1){
     const right=flips[0],left=active[active.indexOf(right)-1]
     insight=`<p>持续加热下，温差在 ${num(left.t)} s 与 ${num(right.t)} s 两个采样点间换向。先是 ${left.step<0?'A':'B'} 更冷，随后 ${left.step<0?'B':'A'} 更冷。仅比较温差超过 ${num(tol)} ℃ 的点。</p>`
   }
   const peak=rows.reduce((m,r)=>Math.max(m,Math.abs(r.step),Math.abs(r.pulse)),0)
   const x=t=>+(62+312*((t-first)/(last-first))).toFixed(3)
   const y=v=>+(73-57*(v/(peak||1))).toFixed(3)
   const off=finite(pulse)&&pulse>first&&pulse<last
   const marker=off?`<line class="ttOff" x1="${x(pulse)}" x2="${x(pulse)}" y1="16" y2="130"/>`:''
   const line=key=>`<polyline class="tt-${key}" points="${shown.map(r=>x(r.t)+','+y(r[key])).join(' ')}"/>`
   const ticks=peak?[-peak,peak].map(v=>`<path d="M62 ${y(v)}H374"/>
      <text x="55" y="${y(v)+4}" text-anchor="end">${signed(v,3)}</text>`).join(''):''
   const times=[first,first+(last-first)/2,last].map(t=>
     `<text x="${x(t)}" y="151" text-anchor="middle">${num(t,4)}</text>`).join('')
   const table=rows.map(r=>`<tr><th scope="row">${num(r.t)}</th><td>${signed(r.step)}</td><td>${signed(r.pulse)}</td></tr>`).join('')
   return `<figure class="ttPlot">
     <figcaption><b>集中热源 · 热点温差 A − B（℃）</b><span><i></i>阶跃　<i></i>脉冲</span></figcaption>
     <small>A 杆径比 ${ratio(media?.[0])}，B 杆径比 ${ratio(media?.[1])}。${off?'脉冲结束于 '+value(pulse,'s')+'，以竖线标出。':''}</small>
     <svg role="img" aria-label="热点温差随时间变化，实线为阶跃，虚线为脉冲，正值表示 A 更热" viewBox="0 0 405 173">
       ${ticks}${marker}<line class="ttZero" x1="62" y1="73" x2="374" y2="73"/>
       <text x="55" y="77" text-anchor="end">0</text>
       ${times}<text x="218" y="168" text-anchor="middle">时间（s）</text>
       ${line('step')}${line('pulse')}
     </svg>
     <small>正值表示 A 更热，负值表示 B 更热。${last<final.t?'图示前 '+num(last)+' s，完整序列见下表。':'零线表示两组热点等温。'}</small>
     ${insight}
     <details><summary>逐时查看热点温差</summary><div class="ttScroll"><table>
       <thead><tr><th>时间（s）</th><th>阶跃（℃）</th><th>脉冲（℃）</th></tr></thead>
       <tbody>${table}</tbody></table></div></details></figure>`
 }
 function outcomes(cases){
   if(!cases.length)return ''
   const cell=(a,b)=>`<td>${num(a)} / ${num(b)}<b>${signed(delta(a,b))}</b></td>`
   const rows=cases.map(c=>`<tr><th scope="row">${text(c.label)}</th>
     ${cell(c.a?.pulse_c,c.b?.pulse_c)}${cell(c.a?.steady_c,c.b?.steady_c)}</tr>`)
   return `<section class="ttCases"><h3>工况对照（℃）</h3>
     <small>上行为 A / B，下行为温差 A − B。</small>
     <div class="ttScroll"><table><thead><tr><th>工况</th><th>脉冲峰温</th><th>阶跃稳态</th></tr></thead>
     <tbody>${rows.join('')}</tbody></table></div></section>`
 }
 function media(input){
   const rows=(Array.isArray(input)?input:[]).slice(0,2).map((m,i)=>`<tr><th scope="row">${i?'B':'A'} · ${ratio(m)}</th>
     <td>${pct(m?.porosity)}</td><td>${num(m?.k_w_mk)}</td><td>${num(m?.cv)}</td></tr>`)
   if(!rows.length)return ''
   return `<details class="ttMedia"><summary>两组理想骨架的等效热物性</summary>
    <div class="ttScroll"><table><thead><tr><th>组别 · 杆径比</th><th>孔隙率</th><th>导热系数</th><th>体积热容</th></tr></thead>
    <tbody>${rows.join('')}</tbody></table></div><small>导热系数单位为 ${kUnit}，体积热容单位为 ${cvUnit}。</small></details>`
 }
 function report(s){
   if(s?.investigation!=='thermal_trial'||!s.trial)return ''
   const plan=s.trial.plan||{},r=s.trial.result
   const passed=r?.audit?.ok===true
   const status=passed?'审查通过':r?.audit?.ok===false?'审查未通过':'等待数值审查'
   const cases=list(r?.cases)
   return `<div class="ttPanel">
     ${r?`<section class="ttAudit${passed?'':' ttWarn'}">
       <h3>${status}</h3>${note('数值审查',r.audit?.detail)}
       ${note('下一步',r.next)}</section>`:''}
     ${note('适用范围',plan.scope)}
     ${passed?plot(cases.find(c=>c.id==='spot'),plan.conditions?.pulse,r.media,plan.threshold_c)+outcomes(cases)+media(r.media):conditions(plan)}
     ${hypotheses(plan,passed?r.revisions:null)}
     ${passed?`<details><summary>回看试验设计与输入</summary>${conditions(plan)}</details>`:''}
   </div>`
 }
 return {report}
})()
if(typeof module!=='undefined')module.exports=thermalTrialUI
