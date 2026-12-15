const materials = (function evidencePanel(){
  const origins = {experiment:'实验', literature:'文献', simulation:'仿真', demo:'示例'}
  const layers = {k1:'第一层', k2:'第二层'}
  const keys = Object.keys(layers)
  const button = (op,title,style='btn') => btn('materials/'+op,title,'',style)
  const origin = r => Object.hasOwn(origins,r.origin) ? origins[r.origin] : '来源待确认'
  const speed = r => `${esc(r.speed_min)} – ${esc(r.speed_max)} m/s`
  const caption = r => `${esc(r.sample)} · ${esc(r.material)} · ${esc(r.direction)}`
  const medium = r => `${esc(r.fluid)} · ${esc(r.temperature)} °C`
  const identity = r => `${esc(origin(r))} · ${esc(r.id.slice(0,8))}`
  const line = r => `${caption(r)}　${esc(r.permeability)} m²　${medium(r)}　${identity(r)}`
  const view = (title,body) => {
    modal(title,`<div id="matPanel">${body}</div>`)
    $('modal').scrollTop=0
  }
  function card(r){
    return `<details class="matCard">
      <summary><span class="matRow"><b>${caption(r)}</b><strong>${esc(r.permeability)} m²</strong></span>
        <span class="matRow"><span>${medium(r)}　${speed(r)}</span>
          <small class="${r.origin==='demo'?'warnTxt':''}">${identity(r)}</small></span></summary>
      <p>${esc(r.source)}</p>${r.note?`<p class="sub">${esc(r.note)}</p>`:''}
      <small>${esc(r.created.replace('T',' '))}　${esc(r.id)}</small>
      ${r.origin==='demo'?'<p class="msg">仅用于示例，不能引用到实际计算。</p>':''}
    </details>`
  }
  async function open(saved){
    view('渗透率证据库','<p id="matLoading" class="sub">正在读取本机记录…</p>')
    const target = $('matLoading')
    const rows = await api('evidence')
    if(target!==$('matLoading') || !$('modal').open)return
    view('渗透率证据库',`
      <div class="matRow matTop"><span class="sub">本机共 ${rows.length} 条 · 按登记时间倒序</span>
        ${button('new','登记渗透率','btn primary')}</div>
      ${saved?'<div class="note" role="status">新记录已保存，先前记录保留。</div>':''}
      ${rows.length?`<input type="search" id="matSearch" placeholder="按样品、材料、流体或出处查找" aria-label="查找渗透率记录">
          <div id="matList"></div>`:
          '<div class="matEmpty"><b>还没有渗透率记录</b><p>先登记已知样品的方向渗透率及适用速度范围，再到双层泡沫冷板压降初筛中按工况引用。</p></div>'}
      <p class="sub">同一样品可保留多条依据。修订时新增记录，并在备注中注明原编号。核对条件后仍需判断材料状态与流动范围是否适用。</p>`)
    if(!rows.length)return
    const show = ()=>{
      const query = $('matSearch').value.trim().toLowerCase()
      const found = rows.filter(r=>[r.sample,r.material,r.fluid,r.direction,r.source,r.id,origin(r)]
        .some(v=>v.toLowerCase().includes(query)))
      $('matList').innerHTML = found.map(card).join('') || '<p class="sub">没有相符的记录。</p>'
    }
    $('matSearch').oninput=show
    show()
  }
  const numberInput = (id,label,attrs='')=>`<label>${label}<input id="${id}" type="number" step="any" ${attrs}></label>`
  const textInput = (id,label,hint,attrs='')=>`<label>${label}<input id="${id}" maxlength="120" placeholder="${hint}" ${attrs}></label>`
  function num(input,label){
    if(!input.value.trim() || !Number.isFinite(Number(input.value)))throw Error('请填写有效的'+label)
    return Number(input.value)
  }
  function register(){
    view('登记方向渗透率',`<form id="matAdd">
      <p class="sub">按原报告填写。速度以总迎流截面为准，只有单点数据时上下限填同一正值。</p>
      <div class="matPair">
        ${textInput('matSample','样品编号','与原始记录一致','required')}
        ${textInput('matMaterial','材料','材料及制备状态','required')}
        ${textInput('matDirection','方向','如 x、y、z 或沿厚度','required')}
        ${textInput('matFluid','流体','介质及状态','required')}
        ${numberInput('matTemperature','温度 · °C','required')}
        ${numberInput('matK','方向渗透率 · m²','required min="0" placeholder="支持科学计数法"')}
        ${numberInput('matMin','速度下限 · m/s','required min="0"')}
        ${numberInput('matMax','速度上限 · m/s','required min="0"')}
      </div>
      <label>来源类型<select id="matOrigin" required><option value="">请选择数据来源</option>
        ${Object.entries(origins).map(([value,label])=>`<option value="${value}">${label}${value==='demo'?'（仅供演示）':''}</option>`).join('')}</select></label>
      <label>数据出处<input id="matSource" required maxlength="2000" placeholder="报告与页码、实验记录编号或仿真版本"></label>
      <label>备注（可选）<textarea id="matNote" rows="2" maxlength="2000" placeholder="截面定义、线性区依据、测量误差或修订原因"></textarea></label>
      <div class="actions">${button('open','返回列表')}<button class="btn primary" type="submit">保存记录</button></div>
    </form>`)
    const form = $('matAdd')
    form.onsubmit = async event=>{
      event.preventDefault()
      const submit = form.querySelector('[type=submit]')
      if(submit.disabled)return
      try {
        const data = {
          sample:$('matSample').value.trim(), material:$('matMaterial').value.trim(),
          direction:$('matDirection').value.trim(), fluid:$('matFluid').value.trim(),
          temperature:num($('matTemperature'),'温度'), permeability:num($('matK'),'方向渗透率'),
          speed_min:num($('matMin'),'速度下限'), speed_max:num($('matMax'),'速度上限'),
          origin:$('matOrigin').value, source:$('matSource').value.trim(), note:$('matNote').value.trim()
        }
        submit.disabled=true
        await api('evidence',data)
        if(form===$('matAdd')&&$('modal').open)await open(true)
        else notice('渗透率记录已保存。')
      } catch(err){notice(err.message)}
      finally {submit.disabled=false}
    }
  }

  function fields(){
    return `<details id="matRefs" class="matRefs"><summary>从证据库引用渗透率（可选）</summary>
      <p class="sub">按当前算例独立填写目标条件。未引用的层仍用上方手填值。</p>
      <div class="matPair">
        ${textInput('refFluid','目标流体','与记录逐字核对')}
        ${numberInput('refTemperature','目标温度 · °C')}
      </div>
      ${keys.map(k=>`<div class="refLayer">
        <label>${layers[k]}依据<select id="ref-${k}"><option value="">手动输入</option></select></label>
        <div id="refInfo-${k}" hidden>
          <div class="sub" id="refSource-${k}"></div>
          <div class="matPair">
            ${textInput('refSample-'+k,layers[k]+'目标样品编号','填写实际样品')}
            ${textInput('refDirection-'+k,layers[k]+'目标方向','填写实际流向')}
          </div>
        </div></div>`).join('')}
      <div class="matRow">${button('match','核对并填入')}<span id="refResult" class="sub" role="status">正在读取证据库…</span></div>
    </details>`
  }
  function status(message,warn=false){
    const target=$('refResult')
    if(!target)return
    target.textContent=message
    target.className=warn?'msg':'sub'
  }
  async function setup(previous){
    const box=$('matRefs')
    if(!box)return
    const form=box.closest('form')
    const refs=previous?.references
    const choices=k=>$('ref-'+k)
    function fillOptions(records,restore=false){
      for(const k of keys){
        const selector=choices(k), id=restore?refs.layers[k]?.id:selector.value
        selector.innerHTML='<option value="">手动输入</option>'+records.map(r=>
          `<option value="${esc(r.id)}">${line(r)}</option>`).join('')
        if(id && !records.some(r=>r.id===id))selector.add(new Option('原记录不可用，请重新核对',id))
        selector.value=id || ''
        selector.onchange=()=>{
          const row=records.find(r=>r.id===selector.value)
          const field=form.elements.namedItem(k)
          if(field.dataset.refId && field.dataset.refId!==selector.value){
            if(field.value===field.dataset.refValue)field.value=''
            delete field.dataset.refId
            delete field.dataset.refValue
          }
          $('refInfo-'+k).hidden=!selector.value
          $('refSource-'+k).textContent=row?`${row.speed_min} – ${row.speed_max} m/s　${row.source}`:''
          status(keys.some(key=>choices(key).value)?'请按工况核对记录。':'两层均为手动输入。')
        }
        selector.onchange()
      }
    }
    if(refs){
      box.open=true
      $('refFluid').value=refs.fluid
      $('refTemperature').value=refs.temperature
      for(const k of keys){
        const target=refs.layers[k]
        if(!target)continue
        $('refSample-'+k).value=target.sample
        $('refDirection-'+k).value=target.direction
        const field=form.elements.namedItem(k)
        field.dataset.refId=target.id
        field.dataset.refValue=field.value
      }
      fillOptions(Object.values(previous.records),true)
    }
    const changed=()=>{
      if(keys.some(k=>choices(k).value))status('输入已改动，请重新核对。',true)
    }
    box.addEventListener('input',changed)
    for(const name of ['flow','area',...keys])form.elements.namedItem(name).addEventListener('input',changed)
    try{
      const records=await api('evidence')
      if(box!==$('matRefs'))return
      fillOptions(records)
      if(!records.length)status('库中尚无记录。可先手填，或从左侧证据库登记。')
    }catch(err){
      if(box===$('matRefs'))status('读取失败。'+err.message,true)
    }
  }
  function references(){
    if(!$('matRefs'))return undefined
    const selected={}
    for(const k of keys){
      const id=$('ref-'+k).value
      if(!id)continue
      const sample=$('refSample-'+k).value.trim(), direction=$('refDirection-'+k).value.trim()
      if(!sample || !direction)throw Error('请填写'+layers[k]+'目标样品编号与方向。')
      selected[k]={id,sample,direction}
    }
    if(!Object.keys(selected).length)return undefined
    const fluid=$('refFluid').value.trim()
    if(!fluid)throw Error('请填写目标流体。')
    return {fluid,temperature:num($('refTemperature'),'目标温度'),layers:selected}
  }
  async function match(){
    const box=$('matRefs')
    if(!box)return
    const form=box.closest('form'), port=k=>form.elements.namedItem(k)
    const payload=()=>({references:references(),flow:num(port('flow'),'目标流量'),area:num(port('area'),'总迎流面积')})
    const control=box.querySelector('[data-act="materials/match"]')
    try{
      if(!keys.some(k=>$('ref-'+k).value))throw Error('请至少选择一层记录。')
      const input=payload(), before=keys.map(k=>port(k).value)
      control.disabled=true
      status('正在核对…')
      const checked=await api('match',input)
      if(box!==$('matRefs'))return
      if(JSON.stringify(input)!==JSON.stringify(payload()) || keys.some((k,i)=>port(k).value!==before[i]))
        throw Error('输入已改动，请重新核对。')
      const selected=Object.keys(input.references.layers)
      for(const k of selected){
        const row=checked.records[k]
        if(row?.id!==input.references.layers[k].id || row.origin==='demo' || !(row.permeability>0))
          throw Error('记录不可引用，请重新核对。')
      }
      for(const k of selected){
        const field=port(k), r=checked.records[k]
        field.value=r.permeability
        field.dataset.refId=r.id
        field.dataset.refValue=field.value
      }
      status(`表观速度 ${Number(checked.speed.toPrecision(8))} m/s，已填入${selected.map(k=>layers[k]).join('、')}。仍需复核线性范围。`)
    }catch(err){if(box===$('matRefs'))status(err.message,true)}
    finally{control.disabled=false}
  }
  function report(evidence){
    if(!evidence)return ''
    const rows=evidence.records
    return `<section class="matReport"><div class="matRow"><b>渗透率引用依据</b>
      <small>表观速度 ${esc(Number(evidence.speed.toPrecision(8)))} m/s</small></div>
      ${keys.map(k=>{
        const r=rows[k]
        return `<p><b>${layers[k]}</b>　${r?`${line(r)}<br><span class="sub">适用速度 ${speed(r)}　出处 ${esc(r.source)}</span>`:'手动输入'}</p>`
      }).join('')}
      <small>条件匹配仅供选用。需另核实材料状态、线性范围和整件工况。</small>
    </section>`
  }
  async function action(op){
    if(op==='open')return open(false)
    if(op==='new')return register()
    if(op==='match')return match()
  }
  return {action,fields,setup,references,report}
})()
