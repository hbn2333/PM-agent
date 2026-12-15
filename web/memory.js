const memoryUI=(()=>{
  const text=x=>typeof x==='string'?x.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;'):''
  const valid=x=>typeof x==='string'&&/^[a-f0-9]{32}$/i.test(x)
  const link=(run,label)=>valid(run)?
    `<a href="/?run=${run}" target="_blank" rel="noopener noreferrer">${label} ↗</a>`:''
  const num=x=>Number.isFinite(+x.toPrecision(5))?String(+x.toPrecision(5)):x.toString()
  function source(item){
    const scope=item.scope==='local'?'本版':item.scope==='revision'?'本项目 · 跨版本':
      item.scope==='project'?'跨项目'+(valid(item.project)?' · '+item.project.slice(0,8):''):'历史记录'
    return scope+(Number.isSafeInteger(item.revision)&&item.revision>0?' · v'+item.revision:'')
  }
  function history(s,memory){
    const {exact,near}=memory
    const rejected=Array.isArray(near)?near.filter(r=>r&&r.reason).slice(0,3):[]
    const status=s.audit?.ok===true?'原始数据已重审':s.audit?.ok===false?'原始数据重审未通过':'原始数据待重审'
    const rows=rejected.map(r=>`<li><div class="memLine"><span>${source(r)}</span>${link(r.run,'原记录')}</div>${text(r.reason)}</li>`).join('')
    return `<div class="memHistory">
      ${exact?`<div class="memLine"><b>同工况 · ${source(exact)}</b>${link(exact.run,'来源实验')}</div>
        <div>${status}。按本版${s.kind==='research'?'研究条件':'系统约束'}判断。</div>`:
        `<b>调度时未找到同工况的可复核记录</b>${s.status==='solver'?'，新求解需单独确认。':''}`}
      ${rows?`<details><summary>相近记录未采用的原因 · ${rejected.length}</summary><ul>${rows}</ul></details>`:''}
      </div>`
  }
  function chain(s){
    if(s.kind==='research'||s.route?.tool!=='copper-flow'||typeof s.chain!=='boolean')return ''
    const a=s.audit
    if(typeof s.chain_skip==='string'&&s.chain_skip)return text(s.chain_skip)
    if(!s.chain)return '未启用理想冷板压降推演。'
    if(!a)return s.status==='running'?'待骨架结果通过审查后核对流向。':''
    if(a.ok!==true||a.usable!==true||a.metrics?.sample_eligible!==false)
      return '上游结果不可用，跳过理想冷板压降推演。'
    const missing=s.match?.missing
    if(!Array.isArray(missing)||!missing.length||s.match.ambiguous?.length)return '须重新核对缺证层和引用条件，暂缓压降推演。'
    if(!missing.every(k=>String(s.hydraulics?.layers?.[k]?.direction).toLowerCase()===a.metrics.axis))
      return '缺证层流向与骨架计算方向不一致，跳过压降推演。'
    return '网格审查通过，缺证层与骨架同向。可用理想 K 推演冷板压降。'
  }
  function pressure(component){
    const a=component.audit,m=a?.metrics,layers=m?.assumed_layers
    const header=`<div class="memLine"><b>理想冷板 · 压降推演</b>${link(component.run,'压降实验')}</div>`
    if(component.tool!=='foam-pressure'||a?.ok!==true||a.usable!==true||m?.sample_eligible!==false||
       !Array.isArray(layers)||!layers.length||new Set(layers).size!==layers.length||
       !layers.every(k=>k==='k1'||k==='k2')||
       a.sample_eligible===true||![m.ideal_k_m2,m.min_k_m2,m.plate,m.margin].every(Number.isFinite)||
       m.ideal_k_m2<=0||m.min_k_m2<=0||m.plate<=0)
      return header+`<div class="memWarning">压降结果待复核。${text(a?.reason)}</div>`
    const what=layers.length===2?'两层共用同一理想 K':layers[0]==='k1'?'第 1 层采用理想 K':'第 2 层采用理想 K'
    const top=Math.max(m.ideal_k_m2,m.min_k_m2)
    const bar=(label,x)=>`<div class="memRow"><span>${label}</span>
      <div class="memTrack" aria-hidden="true"><i style="width:${x/top*100}%"></i></div>
      <b>${num(x)} m²</b></div>`
    return header+`<div>网格审查通过，缺证层与骨架同向。${what}。</div>
      <div class="memBars">${bar('理想 K',m.ideal_k_m2)+bar('所需下限',m.min_k_m2)}</div>
      <div class="memLine"><span>冷板压降 ${num(m.plate)} kPa</span>
       <strong class="${m.margin<=0?'memWarning':''}">压差余量 ${num(m.margin)} kPa</strong></div>
      <div class="memNote">理想骨架不能替代实物证据，仍需核实线性区、整件压降和热点。</div>`
  }
  function report(s){
    const memory=s.route?.memory
    if(!memory&&!s.component)return ''
    const next=s.component?'':chain(s)
    return `<section class="memReport" aria-label="实验复用与后续推演">
      ${memory?history(s,memory):''}
      ${s.component?`<div class="memPressure">${pressure(s.component)}</div>`:next?`<div class="memNote">${next}</div>`:''}
      </section>`
  }
  return {report}
})()
if(typeof module!=='undefined')module.exports=memoryUI
