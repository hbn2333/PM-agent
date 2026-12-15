const refinementUI=(()=>{
 const finite=Number.isFinite
 const positive=x=>finite(x)&&x>0
 const count=x=>Number.isSafeInteger(x)&&x>0
 const fraction=x=>finite(x)&&x>=0&&x<=1
 const pct=x=>finite(x*100)?(x*100).toFixed(2)+'%':'—'
 const text=v=>typeof v==='string'?v.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;'):''
 const label=x=>count(x)?x+'³':'—'

 function chart(rows){
   const peak=rows.reduce((v,g)=>positive(g.k_m2)?Math.max(v,g.k_m2):v,0)
   const row=g=>{
     const k=g.k_m2
     const bar=positive(k)?`<span class="rfTrack" aria-hidden="true"><i style="width:${+(k/peak*100).toFixed(1)}%"></i></span>`:''
     return `<tr><th scope="row">${label(g.size)}</th><td>${fraction(g.porosity)?pct(g.porosity):'—'}</td>
      <td>${positive(k)?k.toExponential(3):'—'}${bar}</td><td>${count(g.steps)?g.steps:'—'}</td></tr>`
   }
   return `<div class="rfScroll"><table aria-label="各档网格的孔隙率、渗透率与最大步数">
     <thead><tr><th>网格</th><th>孔隙率</th><th>K（m²）</th><th>最大步数</th></tr></thead>
     <tbody>${rows.map(row).join('')}</tbody></table></div>
     <p class="rsNote">各档横条从零起算。理想骨架的 K 仅供诊断，不能用作样品实测值。</p>`
 }

 function checks(data,rows){
   const a=rows.at(-2),b=rows.at(-1)
   const pair=a?label(a.size)+' → '+label(b.size):'最细两档'
   const drift=data.max_drift
   const solid=finite(data.solid_delta)?data.solid_delta:
     fraction(a?.porosity)&&a.porosity<1&&fraction(b?.porosity)?(1-b.porosity)/(1-a.porosity)-1:null
   const mesh=data.mesh_delta
   const warning=positive(mesh)&&mesh>.05
   const limit=finite(mesh)&&mesh>=0?(warning?'超过':'未超过')+' 5% 筛查线':'筛查线为 5%'
   const fact=(key,value,flag)=>`<div><span>${key}</span><b class="${flag?'rfWarn':''}">${value}</b></div>`
   return `<div class="rfChecks">
     ${fact('网格 · K 相对差',finite(mesh)&&mesh>=0?pct(mesh):'—',warning)}
     ${fact('几何 · 固相变化',finite(solid)?(solid>0?'+':'')+pct(solid):'—')}
     ${fact('时间 · 最大末窗变化',fraction(drift)?String(+drift.toPrecision(3)):'—',fraction(drift)&&drift>=1e-6)}
    </div>
    <p class="rsNote">${pair}，K 的相对差以细网格为分母，${limit}。</p>
    <details><summary>如何区分三项检查</summary>
     <p>末窗变化衡量速度场随时间的稳定性。连续两窗低于 10⁻⁶ 仍需另查网格敏感性。</p>
     <p>固相变化是加密后骨架体积分数相对前一档的变化。体素化会改变几何，仅凭两档结果无法确定 K 变化的原因。</p>
    </details>`
 }

 function cost(c,reuse){
   if(reuse)return '<div class="rfCost"><b>复用已有记录，无需启动新求解。</b></div>'
   if(!c)return ''
   const seconds=c.estimated_seconds
   const elapsed=positive(seconds)?'合计约 '+Math.ceil(seconds)+' 秒':'耗时待估'
   const timeout=positive(c.timeout_seconds)?'，三次求解时限合计 '+c.timeout_seconds+' 秒':''
   const updates=count(c.cell_updates)?'，共约 '+c.cell_updates.toExponential(2)+' 次格点更新':''
   const steps=count(c.estimated_steps)?'每次预计 '+c.estimated_steps+' 步':'每次步数待估'
   return `<div class="rfCost"><b>${label(c.size)} · ${count(c.drives)?c.drives:'—'} 次驱动</b>
      <span>${elapsed}${timeout}</span>
      <div>${steps}，上限 ${count(c.max_steps)?c.max_steps:'—'} 步${updates}。</div>
      <small>${c.basis_run?'耗时按本项目同方向 64³ 实测单步时间估算。':'按 48³ 的步数和格点更新成本外推。'}不含编译和审查。</small></div>`
 }

 function elapsed(s){
   if(!positive(s.timing?.seconds)||s.route?.reuse)return ''
   const expected=s.forecast?.estimated_seconds
   return `<div class="rfCost"><b>实际求解 ${s.timing.seconds} 秒</b>
      ${positive(expected)?`<span>预计 ${expected} 秒</span>`:''}
      <div>仅计 64³ 三次驱动，不含编译和审查。${s.forecast?.basis_run?'估时已参考本项目 64³ 实测单步时间。':''}</div></div>`
 }

 function report(s){
   if(s?.investigation!=='flow'||(!s.diagnosis&&!s.refinement))return ''
   const d=s.diagnosis||{}
   const child=s.refinement===true
   const pending=['solver','ready','paused','running'].includes(s.status)
   const done=child&&s.audit&&!pending
   if(child&&s.status&&!pending&&!done&&d.action==='refine')return ''
   const data=done?s.audit.metrics||{}:d
   const rows=Array.isArray(data.grids)?data.grids.filter(g=>count(g?.size)).sort((a,b)=>a.size-b.size):[]
   // The pending child retains the parent's diagnosis. Never carry it into a completed audit.
   const info=done&&(!d.action||d.action==='refine'||s.audit.ok===false)?s.audit:d
   const reason=text(info.reason),next=text(info.next)
   const action=d.action
   const status=done?'加密复核':child?'加密前的网格诊断':'网格诊断'
   const followed=!child&&s.followups?.length&&s.followups[0].status!=='stopped'
   const estimate=action==='refine'&&!done&&!followed&&s.status!=='stopped'
   const badge=s.status==='stopped'?'已停止':done&&s.audit.ok===false?'待复核':
     followed?'已有后续研究':child&&s.status==='running'?'计算中':estimate?'建议加密':
     action==='finish'?'本轮结束':action==='stop'?'停止加密':'待复核'
   return `<section class="rsPlot rfPanel"><div class="between"><h3>Kelvin 骨架 · ${status}</h3>
      <span class="rfBadge">${badge}</span></div>
     ${reason?`<p>${reason}</p>`:''}
     ${done&&s.audit.ok&&positive(data.prior_mesh_delta)?`<div class="rfSummary">相邻网格差　${pct(data.prior_mesh_delta)} → ${pct(data.mesh_delta)}</div>`:''}
     ${rows.length?chart(rows):''}
     ${rows.length||finite(data.mesh_delta)||finite(data.max_drift)?checks(data,rows):''}
     ${d.trend==='reversal'&&rows.length>2?'<p class="rsNote">K 随网格加密出现反向变化。相邻两档接近仍不足以证明网格无关。</p>':''}
     ${next&&!followed?`<p class="rfNext">${next}</p>`:''}
     ${cost(estimate?d.cost:null,child&&s.route?.reuse)}
     ${done?elapsed(s):''}
    </section>`
 }
 return {report}
})()
if(typeof module!=='undefined')module.exports=refinementUI
