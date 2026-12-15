const conjugateUI=(()=>{
 const finite=Number.isFinite
 const list=v=>Array.isArray(v)?v:[]
 const text=v=>typeof v==='string'?v.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;'):''
 const note=(key,v)=>text(v)?`<p><b>${key}</b>　${text(v)}</p>`:''
 const num=(v,p=6)=>finite(v)?String(+v.toPrecision(p)):'—'
 const signed=v=>(finite(v)&&v>0?'+':'')+num(v,4)
 const unit=(v,u,scale=1)=>finite(v)&&finite(v*scale)?num(v*scale)+' '+u:'—'
 const hUnit='W/(m²·K)'
 const power=i=>finite(i.probe_power)&&finite(i.power)?
   `COMSOL 求解功率 ${unit(i.probe_power,'W')}，设计功率 ${unit(i.power,'W')}。`:''

 function planBlock(plan){
   const i=plan.inputs||{}
   const fields=[['设计流量',unit(i.flow,'L/min',6e4)],['入口温度',unit(i.inlet,'℃')],['设计功率',unit(i.power,'W')],
     ['边长',unit(i.side,'mm',1e3)],['铜底板厚度',unit(i.face,'mm',1e3)],['多孔层厚度',unit(i.depth,'mm',1e3)]]
   const fraction=finite(i.fraction)&&i.fraction>=0&&i.fraction<=1?num(i.fraction*100)+'%':'—'
   return `<section class="cgPlan">
     <h3>${text(plan.question)||'共轭传热模型对照'}</h3>
     ${note('控制条件',plan.controls)}${note('判据',plan.criterion)}${note('适用范围',plan.scope)}
     <dl>${fields.map(([k,v])=>`<div><dt>${k}</dt><dd>${v}</dd></div>`).join('')}</dl>
     <p>${finite(i.probe_power)?'COMSOL 求解功率 '+unit(i.probe_power,'W')+'。':''}集中热源边长占比 ${fraction}，脉冲时长 ${unit(i.pulse,'s')}。</p>
     <p>原换热系数 h　${unit(i.old_h,hUnit)}</p>
   </section>`
 }
 function decision(r,passed){
   if(!r)return ''
   const verdict=passed?'审查通过':r.audit?.ok===false?'审查未通过':'等待数值审查'
   const changes=passed?list(r.revisions).filter(Boolean).map(v=>`<article>
      <div class="between"><b>${text(v.label)}</b><strong>${text(v.verdict)}</strong></div>
      <p>${text(v.reason)}</p></article>`):[]
   return `<section class="cgDecision${passed?'':' cgWarn'}">
     <h3>${verdict}</h3>${note('适用范围',r.scope)}${note('数值审查',r.audit?.detail)}
     ${changes.length?`<div class="cgChanges"><b>结论修订</b>${changes.join('')}</div>`:''}
     ${note('下一步',r.next)}
   </section>`
 }

 // Each figure shares one symmetric scale. Zero is halfway across every track.
 const extent=values=>values.reduce((m,v)=>finite(v)?Math.max(m,Math.abs(v)):m,0)
 function bar(v,peak){
   if(!finite(v))return ''
   const width=peak?+(50*(Math.abs(v)/peak)).toFixed(4):0
   const fill=width?`<i class="cgBar ${v>0?'cgPos':'cgNeg'}" style="width:${width}%"></i>`:''
   return `<span class="cgTrack" aria-hidden="true">${fill}</span>`
 }
 function calibration(input,inputs){
   const rows=list(input).slice(0,2)
   if(!rows.some(Boolean))return ''
   const peak=extent(rows.map(row=>row?.error_pct))
   const name=i=>i?'B':'A'
   const groups=rows.map((r,i)=>{
     if(!r)return ''
     const ratio=finite(r.ratio)&&r.ratio>0&&r.ratio<1?r.ratio.toFixed(2):'—'
     const error=finite(r.error_pct)?signed(r.error_pct)+'%':'—'
     return `<article>
       <div class="between"><b>${name(i)} · 杆径比 ${ratio}</b><span>反演 h　${unit(r.h,hUnit)}</span></div>
       <div class="cgError">${bar(r.error_pct,peak)}<strong>${error}</strong></div>
       <div>COMSOL ${unit(r.spot_c,'℃')}　回算 ${unit(r.predicted_c,'℃')}</div></article>`
   }).join('')
   const extra=rows.map((r,i)=>r?`<tr><th scope="row">${name(i)}</th>
     <td>${num(r.uniform_mean_c)}</td><td>${num(r.uniform_peak_c)}</td>
     <td>${num(r.outlet_c)}</td><td>${num(r.dp_pa)}</td></tr>`:'').join('')
   return `<figure class="cgCalibration">
     <figcaption>集中稳态 · 最高温升相对偏差</figcaption>
     <p>由 COMSOL 均布工况反演标量 h，再回算集中加热时的最高温。</p>
     <small>${power(inputs)}各温度值均为设计功率下的恒物性模型外推结果。</small>
     <p>零线左侧为低估，右侧为高估。</p>
     ${groups}
     <details><summary>误差定义与均布工况数据</summary>
       <p>温升以入口温度为基准。相对偏差 =（回算温升 − COMSOL 温升）/ COMSOL 温升 × 100%。</p>
       <div class="cgScroll"><table><thead><tr><th>组别</th><th>均温 ℃</th><th>最高温 ℃</th><th>出口 ℃</th><th>压降 Pa</th></tr></thead>
         <tbody>${extra}</tbody></table></div></details>
   </figure>`
 }
 function deltas(input){
   const rows=list(input).filter(Boolean)
   if(!rows.length)return ''
   const peak=extent(rows.flatMap(r=>[r.uniform,r.spot,r.pulse]))
   const cell=v=>`<td>${signed(v)}${bar(v,peak)}</td>`
   const data=rows.map(r=>`<tr><th scope="row">${text(r.label)}</th>${cell(r.uniform)}${cell(r.spot)}
     ${r.pulse===null?'<td class="cgMissing">未计算</td>':cell(r.pulse)}</tr>`).join('')
   return `<figure class="cgDeltas">
     <figcaption>热点温差 A − B（℃）</figcaption>
     <small>正值表示 A 更热，负值表示 B 更热。各列共用同一刻度，中线为零。</small>
     <div class="cgScroll"><table><thead><tr><th>模型</th><th>均布稳态</th><th>集中稳态</th><th>集中脉冲峰温</th></tr></thead>
     <tbody>${data}</tbody></table></div>
   </figure>`
 }
 function history(rows){
   const [a,b]=rows.map(r=>list(r?.curve))
   if(a.length<2||a.length!==b.length||a.some((v,i)=>!finite(v?.[0])||v[0]!==b[i]?.[0]||
          !finite(v[1])||!finite(b[i][1])||(i?v[0]<=a[i-1][0]:v[0]!==0)))return ''
   const values=a.concat(b).map(pair=>pair[1])
   const low=Math.min(...values),high=Math.max(...values),end=a.at(-1)[0]
   if(!(high>low&&finite(high-low)))return ''
   const line=series=>series.map(([t,v])=>[38+308*t/end,105-87*(v-low)/(high-low)]
       .map(x=>x.toFixed(2)).join(',')).join(' ')
   return `<figure style="margin:12px 0 0"><figcaption>脉冲加热 · 受热面最高温度（℃）</figcaption>
      <svg viewBox="0 0 380 137" style="width:100%;font-size:10px;fill:var(--text)" role="img" aria-label="脉冲最高温度曲线，A 实线，B 虚线">
       <path d="M38 18H346 M38 105H346" stroke="var(--line)" fill="none"/>
       <text x="34" y="21" text-anchor="end">${num(high,4)}</text>
       <text x="34" y="108" text-anchor="end">${num(low,4)}</text>
       <polyline fill="none" stroke="var(--amber)" stroke-width="2" points="${line(a)}"/>
       <polyline fill="none" stroke="var(--blue)" stroke-dasharray="5 3" stroke-width="2" points="${line(b)}"/>
       <text x="38" y="120" text-anchor="middle">0</text>
       <text x="346" y="120" text-anchor="middle">${num(end)} s</text>
       <text x="192" y="122" text-anchor="middle">A 实线　　B 虚线</text></svg>
       <small>关断时仍存于铜板与饱和泡沫内的输入能量占比为 A ${num(rows[0].stored_pct,4)}%、B ${num(rows[1].stored_pct,4)}%。</small></figure>`
 }
 function probe(rows,p){
   if(!Array.isArray(rows)||rows.length!==2)return ''
   const body=rows.map((r,i)=>`<tr><th scope="row">${i?'B':'A'} · ${num(r?.ratio)}</th>
     <td>${num(r?.uniform)}</td><td>${num(r?.steady)}</td><td>${num(r?.pulse)}</td></tr>`).join('')
   return `<section class="cgPlan"><h3>COMSOL · ${unit(p?.probe_power,'W')} 直接求解</h3>
     <small>底板受热面最高温度（℃），未外推。脉冲在 ${unit(p?.pulse,'s')} 关断。</small>
     <div class="cgScroll"><table><thead><tr><th>杆径比</th><th>均布稳态</th><th>集中稳态</th><th>集中脉冲</th></tr></thead>
     <tbody>${body}</tbody></table></div>${history(rows)}</section>`
 }
 function report(s){
   if(s?.investigation!=='conjugate'||!s.coupled)return ''
   const plan=s.coupled.plan||{},r=s.coupled.result
   const passed=r?.audit?.ok===true
   const pulse=s.coupled.pulse_check
   const notice=passed&&pulse?.errors?.length===2?
     `<section class="cgDecision${pulse.within?'':' cgWarn'}">
       <h3>脉冲温升复查 · ${pulse.within?'偏差在 5% 内':'稳态标量边界不宜用于脉冲'}</h3>
       <p>按均布稳态反演的 h 回算，A、B 的关断温度为 ${unit(pulse.predicted?.[0],'℃')}、${unit(pulse.predicted?.[1],'℃')}。
       相对 COMSOL 的脉冲温升偏差分别为 ${signed(pulse.errors[0])}%、${signed(pulse.errors[1])}%。此项未参与拟合。</p>
     </section>`:''
   return `<div class="cgPanel">
     ${passed?probe(s.coupled.probe,plan.inputs):''}
     ${notice}
     ${decision(r,passed)}
     ${passed?calibration(r.calibration,plan.inputs||{})+deltas(r.deltas)+
       `<details><summary>回看问题、判据与输入</summary>${planBlock(plan)}</details>`:planBlock(plan)}
   </div>`
 }
 return {report}
})()
if(typeof module!=='undefined')module.exports=conjugateUI
