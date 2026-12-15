const comparisonUI=(()=>{
 const list=v=>Array.isArray(v)?v:[]
 const finite=Number.isFinite
 const valid=x=>finite(x)&&x>0
 const count=x=>Number.isSafeInteger(x)&&x>0
 const fraction=x=>finite(x)&&x>=0&&x<=1
 const text=v=>typeof v==='string'?v.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;'):''
 const num=(v,p=6)=>finite(v)?String(+v.toPrecision(p)):'—'
 const pressure=(v,u='Pa')=>finite(v)?num(v)+' '+u:'—'
 const pct=v=>fraction(v)?(100*v).toFixed(2)+'%':'—'
 const ratio=v=>fraction(v)?v.toFixed(2):'—'
 const mesh=n=>count(n)?n+'³':'—'
 const series=a=>list(a?.grids).filter(g=>count(g?.size)).sort((a,b)=>a.size-b.size)
 const name=i=>i?'B':'A'

 function arm(a,i){
   const cell=a?.cell||{}
   const axis=['x','y','z'].includes(cell.axis)?cell.axis.toUpperCase()+' 向':'—'
   return `<div class="cpArm"><b>${name(i)} · 杆径比 ${ratio(cell.ratio)}</b>
     <span>${axis} · ${num(cell.pitch_mm)} mm</span>
     <span>多孔层 <strong>${pressure(a?.porous_pa)}</strong></span>
     <span>整板压降 ${pressure(a?.plate_kpa,'kPa')}</span>
     <span>泵压余量 ${pressure(a?.margin_kpa,'kPa')}</span></div>`
 }

 function interval(p){
   if(!p||!finite(p.lower_pa)||!finite(p.upper_pa))return ''
   const {lower_pa:low,upper_pa:high}=p
   // Preserve narrow intervals and the side of each endpoint containing the operating point.
   const points=[...new Set([low,high,p.extra_pa].filter(finite))]
   let digits=6
   while(digits<17&&new Set(points.map(x=>num(x,digits))).size<points.length)digits++
   const range=high<0||low>=high?'无非负适用区间':
     (low<0?'[0':'('+num(low,digits))+', '+num(high,digits)+'] Pa'
   const verdict=p.switches===true?'当前判定不同':p.switches===false?'当前判定相同':'待核对'
   return `<div class="cpPivot"><b>共同附加损失 ${num(p.extra_pa,digits)} Pa · ${verdict}</b>
    <div>改变泵压达标判断的区间　${range}，宽度 ${pressure(p.width_pa)}</div>
    <small>固定流量，两组板内附加损失相同。圆括号不含端点，方括号含端点。</small></div>`
 }

 function trend(arms){
   const groups=arms.map(series)
   const sizes=[...new Set(groups.flat().map(g=>g.size))].sort((a,b)=>a-b)
   const peak=groups.flat().reduce((m,g)=>valid(g.k_m2)?Math.max(m,g.k_m2):m,0)
   if(!peak)return ''
   const x=n=>sizes.length===1?210:62+292*(n-sizes[0])/(sizes.at(-1)-sizes[0])
   const y=k=>94-82*(k/peak)
   const axis=[0,peak/2,peak].map(t=>`<path d="M62 ${y(t)}H354"/>
      <text x="55" y="${y(t)+4}" text-anchor="end">${num(t,3)}</text>`).join('')
   const line=(grids,i)=>{
     const pts=grids.filter(g=>valid(g.k_m2)).map(g=>[x(g.size),y(g.k_m2)])
     const mark=([a,b])=>i?`<rect x="${a-3}" y="${b-3}" width="6" height="6"/>`:`<circle cx="${a}" cy="${b}" r="3.5"/>`
     return `<g class="cp${name(i)}"><polyline points="${pts.map(p=>p.join(',')).join(' ')}"/>${pts.map(mark).join('')}</g>`
   }
   const table=groups.map((rows,i)=>rows.map(g=>`<tr><th scope="row">${name(i)} · ${mesh(g.size)}</th>
     <td>${valid(g.k_m2)?num(g.k_m2):'—'}</td><td>${pct(g.porosity)}</td><td>${count(g.steps)?g.steps:'—'}</td></tr>`).join('')).join('')
   return `<figure class="cpTrend">
     <figcaption>渗透率 K（m²）随网格加密的变化 <span><b class="cpA">● A</b>　<b class="cpB">■ B</b></span></figcaption>
     <svg viewBox="0 0 380 119" role="img" aria-label="两组理想骨架在不同网格上的渗透率，圆点为 A，方块为 B">
       ${axis}${groups.map(line).join('')}
       ${sizes.map(n=>`<text x="${x(n)}" y="113" text-anchor="middle">${mesh(n)}</text>`).join('')}
     </svg>
     <details><summary>逐档查看 K、孔隙率与步数</summary><div class="cpScroll"><table>
       <thead><tr><th>网格</th><th>K（m²）</th><th>孔隙率</th><th>步数</th></tr></thead>
       <tbody>${table}</tbody></table></div></details>
   </figure>`
 }

 function geometry(v){
   if(!v)return ''
   const rows=list(v.rows).filter(r=>fraction(r?.porosity?.[0])&&fraction(r.porosity[1]))
   if(!rows.length)return ''
   const envelopes=[0,1].map(i=>{
     const values=rows.map(r=>r.porosity[i])
     return [Math.min(...values),Math.max(...values)]
   })
   const low=Math.min(...envelopes.flat()),high=Math.max(...envelopes.flat())
   const pos=x=>high>low?100*((x-low)/(high-low)):50
   const bars=envelopes.map(([a,b],i)=>`<div class="cpRange cp${name(i)}">
     <b>${name(i)} · ${ratio(v.ratios?.[i])}</b><span class="cpBand" aria-hidden="true">
       <i style="left:${pos(a)}%;width:${pos(b)-pos(a)}%"></i></span>
     <span>${pct(a)} – ${pct(b)}</span></div>`).join('')
   const gap=finite(v.min_gap)&&finite(v.max_gap)?
     `同一偏移下 A − B 为 ${num(100*v.min_gap,4)} 至 ${num(100*v.max_gap,4)} 个百分点。`:''
   const status=v.overlap===true?'包络重叠':v.overlap===false?'包络分离':'包络待核'
   const order=v.stable===true?'排序稳定':v.stable===false?'排序未定':''
   const detail=rows.map(r=>`<tr><th scope="row">${list(r.offset).map(u=>num(u)).join(' / ')}</th>
      <td>${pct(r.porosity[0])} / ${pct(r.porosity[1])}</td>
      <td>${pct(r.min_open?.[0])} / ${pct(r.min_open?.[1])}</td></tr>`).join('')
   const spans=envelopes.map(([a,b],i)=>name(i)+' 跨度 '+num(100*(finite(v.spans?.[i])?v.spans[i]:b-a),4)+' 个百分点')
   return `<section class="cpVoxel"><h3>孔隙率包络 · ${mesh(v.size)} · ${count(v.phases)?v.phases:rows.length} 组偏移</h3>
     ${bars}
     <p>${gap}${status}${order?'，'+order:''}。几何对照不能验证渗透率。</p>
     <details><summary>逐组查看采样偏移与开孔率</summary>
       <p>${spans.join('，')}。偏移以网格间距为单位。</p>
       <div class="cpScroll"><table><thead><tr><th>偏移 x / y / z</th><th>孔隙率 A / B</th><th>最小开孔率 A / B</th></tr></thead>
       <tbody>${detail}</tbody></table></div></details></section>`
 }

 const verdicts={open:'待检验',against:'证据不支持',consistent:'与证据相符',limited:'证据有限'}
 const kinds={archive:'复核记录',local:'本地核算',experiment:'实物试验',solver:'数值求解'}
 const states={recommended:'优先',done:'已完成',deferred:'暂缓',pending:'待安排',skipped:'已跳过'}
 const caption=(labels,k)=>typeof k==='string'&&Object.hasOwn(labels,k)?labels[k]:'待核对'
 const note=(label,v)=>text(v)?`<p><b>${label}</b>　${text(v)}</p>`:''
 function decisions(c){
   const hypotheses=list(c.hypotheses).filter(Boolean)
   const cards=hypotheses.map(h=>`<details class="cpItem">
    <summary>${text(h.label)}<small>${caption(verdicts,h.verdict)}</small></summary>
    ${note('假设',h.claim)}${note('证据',h.evidence)}${note('证伪条件',h.falsifier)}</details>`)
   const trials=list(c.tests).filter(Boolean).map((t,i)=>{
     const links=list(t.targets).map(id=>hypotheses.find(h=>h.id===id)?.label).filter(v=>typeof v==='string')
     const selected=t.state==='recommended'
     return `<details class="cpItem${selected?' cpPriority':''}"${selected?' open':''}>
       <summary>${i+1} · ${text(t.label)}<small>${caption(states,t.state)} · ${caption(kinds,t.kind)}</small>
       <span>成本　${text(t.cost)||'待估'}</span></summary>
       ${note('可区分的假设',links.join('、'))}${note('判别依据',t.discriminator)}${note('排序理由',t.reason)}</details>`
   })
   return (cards.length?`<section><h3>假设与证据</h3>${cards.join('')}</section>`:'')+
     (trials.length?`<section><h3>试验优先级</h3>${trials.join('')}</section>`:'')
 }

 const checks={blank:'空白件与两种结构同流量扫描',shift:'平移采样后复核两组 64³ 速度场',thermal:'整件热点与压降',other:'其他试验'}
 function drafts(rivals){
   const cards=list(rivals).filter(Boolean).map(r=>`<article>
     ${note('假设',r.claim)}${note('机制',r.mechanism)}${note('证伪条件',r.falsifier)}
     ${note('建议检验',caption(checks,r.test))}</article>`)
   return cards.length?`<details class="cpDrafts" open><summary>Codex 补充解释 · 仅供审阅</summary>
     <small>草案未纳入试验排序，不会自动执行。</small>${cards.join('')}</details>`:''
 }
 function report(s){
   if(s?.investigation!=='comparison'||!s.comparison)return ''
   const c=s.comparison,arms=list(c.arms).slice(0,2),p=c.protocol
   const delta=arms.length===2&&arms.every(a=>finite(a?.porous_pa))?arms[1].porous_pa-arms[0].porous_pa:null
   return `<div class="cpReport">
     ${p?`<details class="cpProtocol" open><summary>${text(p.title)||'试验方案'}</summary>
       ${note('控制条件',p.controls)}${note('观测量',p.observable)}${note('判据',p.decision)}</details>`:''}
     ${drafts(s.rivals)}
     <section class="cpOverview"><h3>${text(c.question)}</h3>
       <div class="cpDiff"><span>多孔层压降差（B − A）</span><b>${valid(delta)?'+':''}${pressure(delta)}</b></div>
       <div class="cpArms">${arms.map(arm).join('')}</div>
       ${interval(c.pivot)}${trend(arms)}
       <small>理想骨架的压力估算仅用于比较，实物冷板仍需同工况测量。</small>
     </section>
     ${geometry(c.voxel)}${decisions(c)}
   </div>`
 }
 return {report}
})()
if(typeof module!=='undefined')module.exports=comparisonUI
