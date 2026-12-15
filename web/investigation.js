const investigation=(()=>{
 const num=x=>Number.isFinite(x)?String(+x.toPrecision(5)):'—'
 const pct=x=>Number.isFinite(x)?num(x*100)+'%':'—'
 const fact=(label,value)=>`<div class="rsFact"><span>${esc(label)}</span><b>${esc(value)}</b></div>`
 const data=(label,key,value,unit='')=>`<label>${esc(label)}${unit?'（'+unit+'）':''}<input required type="number" min="0" step="any" name="${key}" value="${esc(value??'')}"></label>`
 const field=(label,key,value)=>`<label>${label}<input required name="${key}" maxlength="120" value="${esc(value??'')}"></label>`
 const select=(label,key,values,v)=>`<label>${label}<select name="${key}">${values.map(x=>`<option ${v===x?'selected':''}>${esc(x)}</option>`).join('')}</select></label>`
 function thermal(s){
  const demo=s.inputs?.source.includes('演示')
  return `<h3>充热窗口复核</h3>
   <p>沿用已核对的板型和供需，检查首个充热时段末的库存。请优先查找同温区整件曲线。以下设置仅用于缺少整件数据时的试算。</p>
   <div class="rsPair">${data('壁面换热系数','htc',demo?1000:'','W/(m²·K)')+data('PCM 比热','pcm_cp',demo?2000:'','J/(kg·K)')}</div>
   <div class="rsNote">${demo?'预填值是演示假设。':''}A 层朝热源，背面绝热。初始温度在相变下界，线性相变温区宽度取原板温差，铜基体体积热容取 3.45 MJ/(m³·K)。</div>
   <p>先按热源和换热边界估算上限。只有上限允许且没有同条件结果时，才会建议运行 COMSOL。</p>`
 }
 function flow(item,s){
  const example=item.source.includes('演示')
  const h=s?.hydraulics||(example?{area:20,mu:2,l1:6,l2:4,extra:3,fluid:'水'}:{})
  const layer=(k,i)=>{
    const l=h.layers?.[k]||(example?{sample:'演示铜板 '+(i===1?'A':'B'),direction:'y'}:{})
    const choices=s?.match?.choices[k]||[]
    return `<div class="rsPair">${field('第 '+i+' 层样品编号','sample'+i,l.sample)+field('流向','dir'+i,l.direction)}</div>
     ${choices.length>1?`<label>第 ${i} 层证据<select name="id${i}"><option value="">自动匹配</option>
     ${choices.map(r=>`<option value="${esc(r.id)}" ${l.id===r.id?'selected':''}>${esc(r.source)} · ${num(r.permeability)} m² · ${esc(r.id.slice(0,8))}</option>`).join('')}</select></label>`:''}`
  }
  return `<h3>冷板水力复核</h3><p>沿用回路的 ${num(item.spec.flow)} L/min 流量与 ${num(item.spec.inlet)} °C 入口温度。按样品、流向、流体和速度范围核对证据库。</p>
   <div class="rsNote">${example?'预填值仅为演示假设。':''}限等截面双层串联、单相线性 Darcy 流动。</div>
   <div class="rsPair">${field('流体','fluid',h.fluid)+data('动力黏度','mu',h.mu,'mPa·s')+
     data('总迎流面积','area',h.area,'cm²')+data('板内附加损失','extra',h.extra,'kPa')+
     data('第一层厚度','l1',h.l1,'mm')+data('第二层厚度','l2',h.l2,'mm')}</div>
   ${layer('k1',1)}${layer('k2',2)}
   <label class="rsCheck"><input type="checkbox" name="cell" ${s?.cell?'checked':''}>缺少证据时，考虑理想 Kelvin 骨架对照</label>
   <div class="rsPair rsCell" ${s?.cell?'':'hidden'}>${select('流向','axis',['x','y','z'],s?.cell?.axis||(example?'y':'x'))+
       select('胞元边长（mm）','pitch_mm',[1,2,3],s?.cell?.pitch_mm||2)+select('杆径比','ratio',[.06,.08,.10],s?.cell?.ratio||.08)}
    <div class="rsNote">优先复核同工况记录。新求解需单独确认。</div>
    <label class="rsCheck rsChain"><input type="checkbox" name="chain" ${s?.chain===false?'':'checked'}>网格审查通过后，再算一次理想冷板压降</label>
    <div class="rsNote rsChain">共计两步。仅替代同向缺失层，两层都缺时共用同一理想渗透率。结果不写入实物证据库。</div></div>`
 }
 function read(form,item,s,heat){
   const v=Object.fromEntries(new FormData(form))
   if(heat)return {parent:s.study,thermal:{htc:Number(v.htc),pcm_cp:Number(v.pcm_cp)}}
   const layer=i=>({sample:v['sample'+i].trim(),direction:v['dir'+i].trim(),id:v['id'+i]||''})
   const hydraulics={fluid:v.fluid.trim(),temperature:item.spec.inlet,layers:{k1:layer(1),k2:layer(2)}}
   for(const k of ['area','mu','extra','l1','l2'])hydraulics[k]=Number(v[k])
   const result={hydraulics}
   if(v.cell){
     result.cell={pitch_mm:Number(v.pitch_mm),ratio:Number(v.ratio),axis:v.axis}
     result.chain=v.chain==='on'
   }
   return result
 }
 function chart(w,m){
   const need=w.required_kwh, rows=m.rows
   if(!rows?.length)return ''
   const x=r=>16+362*r[0]/w.hours
   const y=v=>120-98*v/Math.max(need,m.upper_kwh,1e-12)
   const upper=r=>Math.min(r[2]*w.efficiency,r[3],w.upper_kwh)
   const line=(value,stroke)=>`<polyline fill="none" stroke="${stroke}" stroke-width="2.5" points="${rows.map(r=>x(r)+','+y(value(r))).join(' ')}"/>`
   return `<svg viewBox="0 0 394 145" aria-label="库存上限和保守估计，单位千瓦时" role="img">
    <path d="M16 16V120H378" fill="none" stroke="var(--rule)"/>
    <path d="M16 ${y(need)}H378" stroke="var(--amber)" stroke-dasharray="4 4"/>
    <text x="72" y="${y(need)-6}">目标 ${num(need)} kWh</text>
    ${line(upper,'var(--muted)')}${line(r=>Math.min(upper(r),r[5]),'var(--blue)')}
    <text x="26" y="137">0 h</text><text x="360" y="137">${num(w.hours)} h</text></svg>
    <div class="rsLegend"><span>库存上限</span><b>保守估计</b></div>`
 }
 function pressureTarget(plan){
   if(plan?.action!=='measure_plate')return ''
   return `<section class="rsNext rsImpact"><h3>先核对整件冷板</h3>
    ${fact(num(plan.inlet_c)+' °C · '+num(plan.flow_l_min)+' L/min 下总压降上限',num(plan.max_plate_kpa)+' kPa')}
    ${fact('扣除板内附加损失后',num(plan.porous_budget_kpa)+' kPa')}
    ${fact('串联两层整体所需的等效 K 下限',num(plan.min_keq_m2)+' m²')}
    ${plan.priority?fact('理想推演 · 两层多孔阻力',num(plan.porous_loss_pa)+' Pa · 占 '+pct(plan.porous_share)):''}
    <p>${esc(plan.reason)}</p>
    <div class="rsNote">等效 K 下限按回路压差与线性 Darcy 假设反推，与理想骨架结果无关。</div></section>`
 }
 function impact(data,plan){
   if(!data)return ''
   const gap=data.missing_kwh
   const heading=gap?'第 '+data.first_gap+' 时段出现缺热':plan?.action==='measure_release'?'优先补测可释放热量':'按库存上限推算，后续能量可覆盖需求'
   return `<section class="rsNext rsImpact"><h3>${esc(heading)}</h3>
    ${gap?`<p>按库存上限计算，全周期仍至少缺 ${num(gap)} kWh。</p>`:''}
    ${plan?fact('首窗末必要库存'+(plan.binding_period?' · 受第 '+plan.binding_period+' 段约束':''),num(plan.minimum_kwh)+' kWh')+
        fact('按保守估计的全周期缺热下限',num(plan.conservative_gap_kwh)+' kWh')+`<p>${esc(plan.reason)}</p>`:''}
    ${plan?.supply_limited?`<p>沿用材料和保守折算，即使吸收全部余热也至多计入 ${num(plan.conservative_ceiling_kwh)} kWh。只改板型无法补足，首窗至少需输入 ${num(plan.minimum_input_kwh)} kWh。</p>`:''}
    <div class="rsNote">首窗前不预充，按原供需和效率推算，放宽后续功率和容量限制，忽略保温损失。</div>
    <details><summary>按库存上限查看逐段缺口</summary>${data.rows.map(r=>fact('第 '+r.period+' 段',num(r.inventory)+' kWh · 缺 '+num(r.missing)+' kWh')).join('')}</details></section>`
 }
 function report(s){
   let follow=''
   if(s.followups?.length&&s.investigation!=='flow'){
     const last=s.followups[0]
     follow=`<section class="rsCall"><h3>${s.investigation==='heat'?'后续对照实验':'后续充热复核'}</h3><div>${esc(last.summary)}</div>
        ${btn('research/view:'+esc(last.study),'查看最新复核','','link')}</section>`
   }
   const m=s.audit?.metrics,w=s.window
   if(w){
     const h=s.thermal
     return `${follow}${impact(s.impact,s.next_test)}<section class="rsPlot"><div class="between"><h3>第 ${w.index} 时段 · ${num(w.hours)} h</h3><small>${esc(w.name)} · A 层 ${pct(w.fraction)}</small></div>
       ${m?.rows?chart(w,m):''}
       ${fact('期末可用库存目标',num(w.required_kwh)+' kWh')}
       ${m?.rows?
         fact('累计输入热量',num(m.input_kwh)+' kWh')+fact('可计入库存上限',num(m.upper_kwh)+' kWh')+
         fact('按已熔潜热折算',num(m.conservative_kwh)+' kWh')+fact('按上限仍缺',num(m.gap_kwh)+' kWh')+
         fact('能量相对误差',pct(m.balance_error))+fact('两档网格相对差',pct(m.refinement_error)):
         fact('理想换热下库存上限',num(w.upper_kwh)+' kWh')}
       <p class="rsNote">壁面换热系数 ${num(h.htc)} W/(m²·K)，PCM 比热 ${num(h.pcm_cp)} J/(kg·K)，可用比例 ${pct(w.utilization)}。仅核对首个充热窗口。</p>
       ${m?.rows?`<details><summary>能量折算依据</summary><p>实际输入按系统效率折算后，与已熔潜热和整板可用潜热取最小值。保守情形另以已熔潜热乘可用比例为限。系统效率仅计一次。</p>
         ${fact('累计潜热',num(m.latent_kwh)+' kWh')+fact('累计显热',num(m.sensible_kwh)+' kWh')}</details>`:''}
       </section>`
   }
   if(!s.match)return follow
   const a=s.match
   const layers=Object.entries(s.hydraulics.layers).map(([key,l])=>{
     const r=a.records[key]
     return fact(l.sample+' · '+l.direction,r?num(r.permeability)+' m²':a.ambiguous?.includes(key)?'多条匹配':'缺少证据')+
        (r?`<small>${esc(r.source)}</small>`:'')+(a.min_k[key]?fact('该层至少需要',num(a.min_k[key])+' m²'):'')
   }).join('')
   return `${pressureTarget(s.next_test)}<section class="rsPlot"><h3>渗透率证据</h3>${fact('表观速度',num(a.speed)+' m/s')}${layers}
     ${s.route?.tool==='copper-flow'?`<h3>理想 Kelvin 骨架 · ${esc(s.cell.axis.toUpperCase())} 向</h3>
       <p>${num(s.cell.pitch_mm)} mm 周期胞元，杆径比 ${num(s.cell.ratio)}。${s.refinement?
           '复核原三档网格。64³ 补算正向、反向和双倍驱动，每次上限 12000 步。':
           '24³、32³、48³ 各做正向、反向和双倍驱动，每次上限 6000 步。'}</p>
       ${m?.trials?fact('已核对驱动数',m.trials)+fact('两档网格渗透率差',pct(m.mesh_delta))+fact('最大质量相对误差',num(m.max_mass_error))+fact('最大末窗相对变化',num(m.max_drift)):''}
       <div class="rsNote">理想骨架估算不会写入实物证据库。</div>`:''}
     ${m?.plate!=null?fact('第一层 / 第二层',num(m.dp1)+' / '+num(m.dp2)+' kPa')+fact('板内总压降',num(m.plate)+' kPa')+fact('回路压差余量',num(m.margin)+' kPa'):''}
    </section>`
 }
 return {thermal,flow,read,report}
})()
if(typeof module!=='undefined')module.exports=investigation
