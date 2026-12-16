const entry=(()=>{
  const layers=[
    ['system','系统分析','从运行目标出发','M3 4h7v6H3zM14 14h7v6h-7zM10 7h8v7M14 17H6v-7'],
    ['component','部件设计','材料、结构和性能','M12 2 22 7 12 12 2 7zM2 12l10 5 10-5M2 17l10 5 10-5'],
    ['meso','介观输运','按物理场开题','M2 6c6-6 11 6 20 0M2 12c6-6 11 6 20 0M2 18c6-6 11 6 20 0'],
    ['micro','微观物理','材料与界面参数','M12 6v6l-6 5M12 12l6 5M9 4a3 3 0 1 0 6 0 3 3 0 0 0-6 0M2 19a3 3 0 1 0 6 0 3 3 0 0 0-6 0M16 19a3 3 0 1 0 6 0 3 3 0 0 0-6 0']
  ]
  const levels={ready:'已接入',limited:'部分',benchmark:'基准',planned:'规划'}
  const icon=path=>`<svg aria-hidden="true" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round"><path d="${path}"/></svg>`
  const system=t=>t.id==='storage'||t.id==='cooling'
  function shown(topic,field,values){
    if(!field.when)return true
    const {key,value}=field.when
    const matches=Array.isArray(value)?value.includes(values[key]):values[key]===value
    return matches&&shown(topic,topic.fields.find(f=>f.key===key),values)
  }
  const describe=(topic,values)=>({...topic,...topic.goals?.[values.goal]})
  const needsSource=(topic,values)=>topic.fields.some(f=>
    f.requiresSource&&shown(topic,f,values)&&String(values[f.key]??'').trim())

  // Mirror workbench._revision_spec for immediate feedback. Save checks again against the stored version.
  const conditions=['material','axis','fluid','flow_l_min','velocity_m_s','viscosity_mpa_s',
    'path_model','density_kg_m3','thermal_model','htc_w_m2k',
    'area_cm2','length_mm','structure','pitch_mm','ratio','load_kw','inlet_c','goal']
  const evidence={
    measured_match:['measured_kpa','resistance_k_w','available_kwh','available_charge_kw','available_discharge_kw'],
    darcy:['k_m2'],ideal_darcy:[],loop_reference:[]
  }
  function inherited(d,inputs,source){
    if(source===d.source&&!conditions.some(k=>d.inputs[k]!==inputs[k]))return []
    return Object.keys(evidence).filter(flag=>{
      const keys=evidence[flag].filter(k=>k in inputs)
      return d.inputs[flag]==='yes'&&(!keys.length||keys.some(k=>inputs[k]===d.inputs[k]))
    })
  }

  // Schematic linework only. The preview has no solver data or measurement scale.
  const streamlines=`
    <path d="M8 9H75C132 9 139 5 180 5S228 9 285 9H352
      M8 15H78C132 15 144 9 180 9S228 15 282 15H352
      M8 21H83C138 21 147 13 180 13S222 21 277 21H352
      M8 27H90C144 27 149 17 180 17S216 27 270 27H352
      M8 39H115C157 39 158 24 180 24S203 39 245 39H352"/>
    <path class="entry-trace" d="M8 33H102C149 33 154 21 180 21S211 33 258 33H352
      M83 30l5 3-5 3M285 30l5 3-5 3"/>`
  const diagrams={
    system:`<path d="M64 20H18M64 64H18M290 20H342M290 64H342" stroke-dasharray="3 4"/>
      <ellipse cx="86" cy="14" rx="22" ry="6"/><path d="M64 14v56a22 6 0 0 0 44 0V14"/>
      <path d="M64 48a22 6 0 0 0 44 0M64 60a22 6 0 0 0 44 0M108 64H248"/>
      <path class="entry-trace" d="M108 20H167M193 20H248M210 16l6 4-6 4M150 60l-6 4 6 4"/>
      <circle cx="180" cy="20" r="13"/><path d="M171 11l22 9-22 9"/>
      <rect x="248" y="8" width="42" height="68" rx="3"/>
      <path class="entry-trace" d="M248 20h31l-20 11 20 11-20 11 20 11h-31"/>`,
    component:`<path d="M26 31l314 48M26 49l314-32" opacity=".4" stroke-dasharray="3 4"/>
      <path d="M78 39l72-32 132 20-72 32zM78 39v18l132 20 72-32V27M210 59v18"/>
      <path d="M78 48l132 20 72-32M150 7v18l132 20M78 57l72-32" opacity=".55" stroke-dasharray="3 4"/>
      <path class="entry-trace" d="M90 34l132 20M102 28l132 20M114 23l132 20M126 18l132 20M138 12l132 20"/>
      <path d="M70 39H46M70 57H46M50 34v28m-3-20 6-6m-6 24 6-6"/>`,
    meso:`<g opacity=".65">${streamlines}</g><g transform="translate(0 84) scale(1 -1)" opacity=".65">${streamlines}</g>
      <circle cx="180" cy="42" r="15"/><path d="M175 42h10m-5-5v10"/>
      <path class="entry-trace" d="M8 42H117M111 38l6 4-6 4M243 42H352M346 38l6 4-6 4"/>`,
    micro:`<path opacity=".5" d="M24 10H336M36 26H324M36 58H324M24 74H336
      ${Array.from({length:13},(_,i)=>`M${24+i*24} 10l24 32-24 32m24 0-24-32 24-32`).join('')}"/>
      <path d="M24 10H337M36 26H325M36 58H325M24 74H337" stroke-width="5" stroke-dasharray=".1 23.9"/>
      <path class="entry-trace" d="M24 42H336"/>
      ${Array.from({length:14},(_,i)=>`<circle class="entry-trace" cx="${24+i*24}" cy="42" r="3" fill="var(--panel)"/>`).join('')}`
  }
  function schematic(topic){
    const drawing=diagrams[topic.layer]
    return drawing?`<svg class="entry-diagram" aria-hidden="true" viewBox="0 0 360 84" fill="none" stroke="currentColor"
      stroke-linecap="round" stroke-linejoin="round" stroke-width="1.2">${drawing}</svg>`:''
  }
  function directory(topics,selected){
    const custom=topics.find(t=>t.id==='custom')
    const choice=t=>`<button type="button" data-topic="${esc(t.id)}" aria-pressed="${t===selected}" aria-controls="entryPreview"><span>${esc(t.title)}</span>${t.level==='ready'||t===custom?'':`<small>${levels[t.level]}</small>`}</button>`
    return `<p class="entry-lead">各层均可独立开题，也可从项目页沿用工况和判据。</p>
      <div id="entryDirectory">
        <div class="entry-list">${layers.map(([key,title,hint,path])=>`<section class="entry-layer" data-layer="${key}">
          <div class="row">${icon(path)}<h3>${title}</h3><small>${hint}</small></div>
          <div class="entry-choices">${topics.filter(t=>t.layer===key&&t!==custom&&t.entry!=='example').map(choice).join('')}</div>
        </section>`).join('')}
        ${custom?`<div class="entry-custom">${choice(custom)}</div>`:''}
        <small class="entry-legend">基准仅提供固定算例，规划中的模型暂未接入。</small></div>
        <section id="entryPreview" aria-label="研究预览" aria-live="polite"></section>
      </div>`
  }
  function preview(topic,values){
    const {summary,output,scope,given}=describe(topic,values)
    const goal=topic.fields.find(f=>f.key==='goal'&&f.type==='select')
    const choices=goal?`<div class="entry-choices" role="group" aria-label="${esc(goal.label)}">
      ${Object.entries(goal.options).map(([key,label])=>`<button type="button" data-goal="${esc(key)}" aria-pressed="${key===values.goal}">${esc(label)}</button>`).join('')}
    </div>`:''
    const labels=topic.fields.filter(f=>f!==goal&&shown(topic,f,values)&&!f.label.endsWith('？'))
      .map(f=>f.label.split(' (')[0])
    const inputs=labels.length?labels.join('、'):system(topic)?'在系统工况表中填写运行条件和目标。':'研究问题、判断依据和已有资料'
    return `<div class="entry-intro">
      <div class="between"><h3>${esc(topic.title)}</h3><small>${topic.level==='limited'?'部分接入':levels[topic.level]}</small></div>
      <p>${esc(summary)}</p></div>
      ${schematic(topic)}${choices}
      <dl class="entry-summary">
        <dt>给定条件</dt><dd>${esc(given||inputs)}</dd>
        <dt>预期结果</dt><dd>${esc(output)}</dd>
        <dt>适用范围</dt><dd>${esc(scope)}</dd>
      </dl>
      <button type="button" class="btn primary" id="entryBegin">${system(topic)?'填写系统工况':'填写研究问题'}${icon('M4 12h16M14 6l6 6-6 6')}</button>`
  }
  function draft(topic,project=null,origin=null,choices={},example=null){
    const sample=project||origin?null:example
    const initial=origin||sample
    const inputs={}
    for(const field of topic.fields){
      const key=field.key
      const value=project?project.spec.inputs[key]:choices[key]??initial?.inputs?.[key]??field.default
      if(value!=null)inputs[key]=value
    }
    // Pre-existing estimates have no goal. Keep their readings visible when editing or copying.
    if(project&&topic.id==='convection'&&!inputs.goal)
      inputs.goal=['delta_k','flux_w_m2'].some(k=>k in inputs)?'estimate':'benchmark'
    if(topic.id==='convection'&&inputs.goal==='benchmark')inputs.regime??='auto'
    const copy=!!project&&project.latest!==project.revision
    return {
      name:copy?project.name.slice(0,75)+' · 副本':project?.name??sample?.name??topic.title,
      source:project?.source??sample?.source??'',question:project?project.spec.question:initial?.question??'',
      example:!!sample,benchmark:project?.result?.benchmark,
      origin:project?project.spec.origin:origin,inputs,copy,
      copyFrom:copy?{id:project.id,revision:project.revision}:null,
      current:project&&!copy?{id:project.id,revision:project.revision}:null
    }
  }
  function control(topic,field,values,benchmark){
    const {key,label,type,options,required,min,max,allowed}=field
    const hidden=!shown(topic,field,values)
    const attrs=`name="${esc(key)}"${required?' required':''}`
    const disabled=hidden?' disabled':''
    const value=values[key]??''
    let input
    if(type==='select'){
      const empty=required?'请选择':'暂未确定'
      input=`<select ${attrs}${disabled}><option value="">${empty}</option>${Object.entries(options).map(([v,text])=>
        `<option value="${esc(v)}"${v===value?' selected':''}>${esc(text)}</option>`).join('')}</select>`
    }else{
      const bounds=(min==null?'':` min="${esc(min)}"`)+(max==null?'':` max="${esc(max)}"`)
      const step=['comsol','comsol-model'].includes(topic.id)&&['cores','nx','ny','rounds'].includes(key)?'1':'any'
      const kind=type==='number'?`type="number" step="${step}"`:'type="text" maxlength="500"'
      const list=allowed?` list="entry-${esc(key)}"`:''
      const hint=benchmark?.suggested?.includes(key)?` placeholder="建议 ${esc(benchmark[key])}"`:''
      input=`<input ${attrs} ${kind} value="${esc(value)}"${hint}${bounds}${disabled}${list}>`
      if(allowed)input+=`<datalist id="entry-${esc(key)}">${allowed.map(v=>`<option value="${esc(v)}"></option>`).join('')}</datalist>`
    }
    return `<label${hidden?' hidden':''}>${esc(label)}${required?'<span> *</span>':''}${input}</label>`
  }
  function form(topic,d){
    const {origin,copy,current,example}=d
    const {summary,scope}=describe(topic,d.inputs)
    const requireSource=needsSource(topic,d.inputs)
    const fields=topic.fields.filter(f=>!f.linkedOnly||origin)
    const extra=fields.filter(f=>f.advanced)
    const controls=list=>`<div class="entry-fields">${list.map(f=>control(topic,f,d.inputs,d.benchmark)).join('')}</div>`
    const advanced=extra.length?`<details id="entryAdvanced"${extra.some(f=>shown(topic,f,d.inputs))?'':' hidden'}${extra.some(f=>d.inputs[f.key]!=null&&d.inputs[f.key]!==f.default)?' open':''}>
      <summary>${advancedTitle(topic,d.inputs.goal)}</summary>
      ${controls(extra)}</details>`:''
    const ref=origin?`<div class="entry-ref">上游研究　<b>${esc(origin.name||origin.id.slice(0,8))} · v${esc(origin.revision)}</b>
      <small>修改本研究的条件不会改动上游记录。</small></div>`:''
    return `<form id="entryForm">
      <p class="entry-lead">${esc(scope)}</p>${ref}
      ${example?'<div class="entry-ref"><b>示例工况</b>　预填参数仅供试用。用于实际研究前，请替换参数并更新来源。</div>':''}
      <label>研究名称 <span>*</span><input name="name" required maxlength="80" value="${esc(d.name)}"></label>
      <label>研究问题 <span>*</span><textarea name="question" required maxlength="500" rows="${topic.id==='comsol-model'?4:2}" placeholder="${topic.id==='comsol-model'?'例如，铝板长 60 mm、宽 30 mm，中心开直径 8 mm 的圆孔。左端 80 °C，右端 20 °C，其余边界绝热。计算稳态温度场并加密网格复核。':esc(summary)}">${esc(d.question)}</textarea></label>
      ${topic.fields.length?`<div class="entry-divider"><b>${topic.id==='comsol-model'?'求解设置':'已知条件'}</b><small>${topic.id==='comsol-model'?'创建研究后，可由 Codex 按研究问题建模求解。':'带 * 的项目必填，未知数据请留空。'}</small></div>
        ${controls(fields.filter(f=>!f.advanced))}${advanced}`:''}
      <label>数据来源、适用工况与假设 <span id="entrySourceMark"${requireSource?'':' hidden'}>* 请注明证据出处</span>
        <textarea name="source" maxlength="500" rows="2"${requireSource?' required':''} placeholder="记录试验编号、文献出处或采用的假设">${esc(d.source)}</textarea></label>
      ${Object.keys(evidence).some(k=>d.inputs[k]==='yes')?'<div class="entry-ref" id="entryScope" role="status">修改工况或来源后，请重新确认沿用的证据。只改限值可直接复核。</div>':''}
      <small>${current?'保存会新增版本，原有记录保留。':copy?'将另存为新研究，原项目不变。':'保存后查看研究计划，不会自动启动求解。'}</small>
      <div class="actions">
        ${!origin&&!current&&!copy&&!example?'<button type="button" class="link" id="entryBack">← 返回研究目录</button>':''}
        <button type="button" class="btn" data-act="close">取消</button>
        <button type="submit" class="btn primary">${current?'保存新版本':copy?'保存副本':'创建研究'}</button>
      </div>
    </form>`
  }
  function advancedTitle(topic,goal){
    if(topic.id==='comsol')return '工况与物性（选填）'
    return goal==='estimate'?'流动条件（选填）':'几何、边界与对流参数（选填）'
  }
  function readInputs(topic,raw,validate){
    const inputs={}
    for(const f of topic.fields){
      if(!shown(topic,f,raw))continue
      const value=(raw[f.key]??'').trim()
      if(!value){
        if(validate&&f.required)throw Error(`请填写${f.label}`)
        continue
      }
      const parsed=f.type==='number'?Number(value):value
      if(validate&&f.type==='number'&&!Number.isFinite(parsed))throw Error(`请检查${f.label}`)
      if(validate&&f.allowed&&!f.allowed.includes(parsed))throw Error(`请按限定值填写${f.label}`)
      inputs[f.key]=parsed
    }
    return inputs
  }
  function payload(topic,d,raw,confirmed=[]){
    if(!raw.name.trim())throw Error('请填写研究名称。')
    if(!raw.question.trim())throw Error('请填写研究问题。')
    if(needsSource(topic,raw)&&!raw.source.trim())throw Error('请注明数据来源与适用工况。')
    const inputs=readInputs(topic,raw,true),source=raw.source.trim()
    const spec={kind:'research',topic:topic.id,question:raw.question.trim(),inputs}
    if(d.origin)spec.origin={id:d.origin.id,revision:d.origin.revision}
    const data={...d.current,name:raw.name.trim(),source,spec}
    if(d.copyFrom)data.copy_from=d.copyFrom
    for(const flag of inherited(d,inputs,source)){
      if(inputs[flag]!=='yes')continue
      if(confirmed.includes(flag))(data.reconfirm??=[]).push(flag)
      else inputs[flag]='unknown'
    }
    return data
  }
  function showForm(topics,topic,d){
    const title=d.current?'编辑研究':d.copy?'复制历史版本':'新建研究'
    modal(`${title} · ${topic.title}`,form(topic,d))
    const panel=$('entryForm')
    const confirmed=new Set(),reset=new Set(),scopeNote=$('entryScope')
    if($('entryBack'))$('entryBack').onclick=()=>showDirectory(topics,topic,d.inputs)
    panel.oninput=event=>{
      const values=Object.fromEntries(topic.fields.map(f=>[f.key,panel.elements.namedItem(f.key).value]))
      for(const f of topic.fields){
        if(!f.when)continue
        const input=panel.elements.namedItem(f.key)
        if(!input)continue
        const active=shown(topic,f,values)
        input.disabled=!active
        input.closest('label').hidden=!active
      }
      if($('entryAdvanced')){
        $('entryAdvanced').hidden=!topic.fields.some(f=>f.advanced&&shown(topic,f,values))
        $('entryAdvanced').querySelector('summary').textContent=advancedTitle(topic,values.goal)
      }
      const required=needsSource(topic,values)
      panel.elements.namedItem('source').required=required
      $('entrySourceMark').hidden=!required
      if(scopeNote){
        const key=event.target.name
        const pending=inherited(d,readInputs(topic,values,false),panel.elements.namedItem('source').value.trim())
        for(const flag of Object.keys(evidence)){
          const field=panel.elements.namedItem(flag)
          if(!field)continue
          if(key===flag){
            reset.delete(flag)
            if(field.value==='yes')confirmed.add(flag)
            else confirmed.delete(flag)
          }else if(key==='source'||conditions.includes(key)||evidence[flag].includes(key)){
            confirmed.delete(flag)
          }
          if(pending.includes(flag)&&field.value==='yes'&&!confirmed.has(flag)){
            field.value='unknown'
            reset.add(flag)
          }else if(!pending.includes(flag)&&reset.delete(flag)){
            field.value='yes'
          }
        }
        scopeNote.textContent=reset.size?'工况或来源已变。沿用的证据已设为“待核对”。确认仍适用时，请在对应项重新选择“是”。':
          '修改工况或来源后，请重新确认沿用的证据。只改限值可直接复核。'
      }
      if(topic.goals){
        const {summary,scope}=describe(topic,values)
        panel.querySelector('.entry-lead').textContent=scope
        panel.elements.namedItem('question').placeholder=summary
      }
    }
    panel.onsubmit=async event=>{
      event.preventDefault()
      const submit=panel.querySelector('[type="submit"]')
      if(submit.disabled)return
      submit.disabled=true
      try{
        const data=payload(topic,d,Object.fromEntries(new FormData(panel)),[...confirmed])
        const saved=await api('save',data)
        $('modal').close()
        dismiss()
        await refresh(saved)
        notice(`已保存研究 · v${saved.revision}`)
      }catch(error){
        notice(error.message)
        $('err')?.scrollIntoView({block:'nearest'})
      }
      finally{submit.disabled=false}
    }
    $('modal').scrollTop=0
  }
  function showDirectory(topics,selected,values){
    modal('新建研究',directory(topics,selected))
    const list=$('entryDirectory'),card=$('entryPreview')
    const goals=new Map([[selected.id,values?.goal]])
    function draw(){
      const d=draft(selected,null,null,{goal:goals.get(selected.id)})
      card.innerHTML=preview(selected,d.inputs)
      $('entryBegin').onclick=()=>{
        $('modal').scrollTop=0
        if(system(selected))editor(true,selected.id)
        else showForm(topics,selected,d)
      }
    }
    list.onclick=event=>{
      const button=event.target.closest('button')
      if(!button)return
      if(button.dataset.topic){
        selected=topics.find(t=>t.id===button.dataset.topic)
        for(const b of list.querySelectorAll('[data-topic]'))b.setAttribute('aria-pressed',b===button)
        draw()
      }else if(button.dataset.goal){
        goals.set(selected.id,button.dataset.goal)
        draw()
        card.querySelector('[aria-pressed="true"]').focus({preventScroll:true})
      }else return
      if(matchMedia('(max-width: 760px)').matches)card.scrollIntoView({block:'nearest'})
    }
    draw()
    $('modal').scrollTop=0
  }
  async function open(topicId,editing=false,origin=null,example=null){
    const project=editing?item:null
    const {topics}=await api('topics')
    if(!topics.length)throw Error('研究目录为空。')
    if(!topicId&&!editing)return showDirectory(topics,topics.find(t=>t.id==='flow')||topics[0])
    const topic=topics.find(t=>t.id===(topicId||project?.spec.topic))
    if(!topic||editing&&project?.spec.topic!==topic.id)throw Error('当前研究题目不在目录中。')
    if(system(topic))return editor(true,topic.id)
    showForm(topics,topic,draft(topic,project,origin,{},example))
  }
  return {open,directory,preview,draft,form,payload}
})()
if(typeof module!=='undefined')module.exports=entry
