const pilotUI=(function(){
  const modes={original:'原边界顺序',sync:'反弹后补同步'}
  function field(key,label,items,value){
    const choices=Object.entries(items).map(([k,text])=>
      `<option value="${k}" ${k===String(value)?'selected':''}>${text}</option>`)
    return `<label>${label}<select name="${key}">${choices.join('')}</select></label>`
  }
  const numbers=(values,unit)=>Object.fromEntries(values.map(n=>[n,n+' '+unit]))
  const grid=numbers([12,24,48],'格')
  const form=()=>`<div class="from-design"><b>平行板单相流 · Re = 1.08</b><br>固定本机基准，每组从静止初态重算。只使用程序副本，不更改当前设计。</div>
    <div class="grid">
      ${field('height','起始通道高度',grid,12)}
      ${field('mode','起始边界',modes,'original')}
      ${field('windows','起始计算时长',numbers([2,4,6,12],'窗'),4)}
      ${field('budget','最多运行',numbers([1,2,3,4,5,6],'组'),5)}
    </div>
    <div class="grid">
      ${field('max_height','最大通道高度',grid,48)}
      ${field('allow_sync','自动切换边界',{true:'允许试验补同步',false:'仅用起始边界'},'true')}
      ${field('confirm','达标后的处理',{true:'加密一档复核',false:'本档通过即停'},'true')}
    </div>
    <div class="pilotPath"><b>排查顺序</b>
      <div><span>1</span>首步质量损失符合预测时，只改变边界同步顺序。</div>
      <div><span>2</span>速度变化未达标时，仅延长计算时长。</div>
      <div><span>3</span>速度稳定后再检查局部密度和剖面误差，必要时加密。</div>
    </div>
    <p class="sub">各档高度每窗分别为 250、1 000、4 000 步。遇到未知异常或达到上限会停下，运行中也能要求本组结束后停止。</p>`
  function parse(k,v){
    if(k==='mode')return v
    if(k==='confirm'||k==='allow_sync')return v==='true'
    if(!/^\d+$/.test(v))throw Error('请检查选择的网格、时长和预算。')
    return Number(v)
  }
  const stopping=new Set()
  async function stop(id){
    await api('stop',{run:id})
    stopping.add(id)
    const button=$('pilotStop')
    if(button&&$('recordView')?.dataset.run===id){
      button.disabled=true
      button.textContent='已请求停止'
    }
  }
  function progress(r){
    const v=r.result,n=v.cases?.length||0,c=v.current
    const status=c?`第 ${n+1} 组　H = ${c.height} · ${modes[c.mode]} · ${c.windows} 窗`:'正在建立独立算例目录…'
    const wait=stopping.has(r.run)
    return `<div class="pilotProgress">
      <div class="between"><strong>${esc(status)}</strong><small>已完成 ${n} / ${r.inputs.budget} 组</small></div>
      <div class="pilotSteps">${Array.from({length:r.inputs.budget},(_,i)=>`<i class="${i<n?'done':i===n?'active':''}"></i>`).join('')}</div>
      <div class="between"><small>关闭后可在本版实验记录中查看。</small>
      <button class="btn" id="pilotStop" type="button" data-act="lab/stop" ${wait?'disabled':''}>${wait?'本组完成后停止':'本组后停止'}</button></div>
    </div>${v.table?.rows.length?tableHtml(v.table):''}
    ${(v.findings||[]).map(t=>`<p class="panelText">${esc(t)}</p>`).join('')}`
  }
  function monitors(r){
    const cases=r.result.cases
    if(!cases?.some(c=>c.monitor_text))return ''
    return `<details><summary>逐组监测曲线与首步收支</summary><p class="sub">首步质量损失用初始总质量归一化。可将每组原始监测列带入通用诊断，单独复查末三点趋势。</p>
    ${cases.map((c,i)=>`<div class="between pilotRow"><span>第 ${i+1} 组 · H = ${c.height} · ${c.windows} 窗</span>
      <span>首步损失 ${Math.abs(c.first_loss)<1e-14?'&lt; 1e−14':esc(c.first_loss.toPrecision(5))}</span>
      ${btn('lab/curve:'+i,'查看曲线','list','link')}</div>`).join('')}</details>`
  }
  return {form,parse,progress,monitors,stop,isStopping:run=>stopping.has(run)}
})()
if(typeof module!=='undefined')module.exports=pilotUI
