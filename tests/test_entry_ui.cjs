const {test}=require('node:test')
const assert=require('node:assert/strict')
global.esc=s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const entry=require('../web/entry.js')

test('对流算例从问题开题，详细工况可选，估算和旧版测量值独立保留',()=>{
  const topic={id:'convection',title:'对流',summary:'问题',scope:'范围',output:'计划',fields:[
    {key:'goal',label:'目标',type:'select',options:{benchmark:'拟定对流算例',estimate:'估算换热系数'},default:'benchmark'},
    {key:'regime',label:'对流类型',type:'select',options:{auto:'自动',forced:'强制'},default:'auto',
      when:{key:'goal',value:'benchmark'},advanced:true},
    {key:'geometry',label:'几何与尺寸',type:'text',when:{key:'goal',value:'benchmark'},advanced:true},
    {key:'delta_k',label:'温差',type:'number',when:{key:'goal',value:'estimate'}},
    {key:'flux_w_m2',label:'热流',type:'number',requiresSource:true,when:{key:'goal',value:'estimate'}}
  ]}
  const d=entry.draft(topic),form=entry.form(topic,d)
  assert.match(form,/<details[^>]*>\s*<summary>[^<]*边界/)
  assert.match(form,/name="delta_k"[^>]*disabled/)
  const raw={name:'项目',question:'绕流',source:'',goal:'benchmark',regime:'forced',geometry:'圆柱',flux_w_m2:'300'}
  assert.deepEqual(entry.payload(topic,d,raw).spec.inputs,{goal:'benchmark',regime:'forced',geometry:'圆柱'})
  const old=inputs=>entry.draft(topic,{name:'旧版',spec:{inputs,question:'问题'},revision:1,latest:1})
  assert.equal(old({}).inputs.goal,'benchmark')
  const legacy=old({delta_k:6})
  assert.equal(legacy.inputs.goal,'estimate')
  assert.doesNotMatch(entry.form(topic,legacy),/name="delta_k"[^>]*disabled/)
  assert.throws(()=>entry.payload(topic,legacy,{...raw,goal:'estimate'}),/来源/)
})

const flow={
  id:'flow',layer:'meso',title:'LBM 流动研究',level:'ready',
  summary:'选择方向 <x>',output:'渗透率 K',scope:'周期几何',
  fields:[
    {key:'goal',type:'select',label:'研究目标',options:{k:'渗透率',drag:'流动阻力'},default:'k',required:true},
    {key:'axis',type:'text',label:'流向'},
    {key:'limit',type:'number',label:'压降 kPa',min:0,max:100,when:{key:'goal',value:'drag'}}
  ]
}
const topics=[
  {...flow,id:'storage',layer:'system',title:'储热站',fields:[]},
  {...flow,id:'cooling',layer:'system',title:'冷却回路',fields:[]},
  {...flow,id:'pressure',layer:'component',title:'滤芯压降',level:'limited'},
  flow,
  {...flow,id:'heat',title:'传热基准',level:'benchmark'},
  {...flow,id:'interface',layer:'micro',title:'界面 <img>',level:'planned'},
  {...flow,id:'custom',layer:'component',title:'自定义研究问题',fields:[]}
]
test('directory groups API topics by layer and previews without treating planned models as available',()=>{
  const html=entry.directory(topics,flow)
  for(const label of ['系统分析','部件设计','介观输运','微观物理','储热站','滤芯压降','LBM 流动研究','界面 &lt;img&gt;','基准','规划'])
    assert.ok(html.includes(label),label)
  assert.equal(html.match(/data-topic="custom"/g).length,1)
  assert.match(html,/data-topic="flow"[^>]+aria-pressed="true"/)
  assert.doesNotMatch(html,/<img>|undefined|NaN/)
  const preview=entry.preview(flow,{goal:'drag'})
  for(const label of ['&lt;x&gt;','压降 kPa','流动阻力','周期几何','渗透率 K'])
    assert.ok(preview.includes(label),label)
  assert.doesNotMatch(entry.preview(flow,{goal:'k'}),/压降 kPa/)
  assert.match(entry.preview(topics[5],{}),/规划/)
})
test('component directory separates the seven independent designs from library examples',()=>{
  const design=['general-heat','general-flow','general-storage','foam-heat','foam-flow','foam-storage','geometry']
  const choices=design.map(id=>({...topics[2],id,title:id}))
  const example={...topics[2],entry:'example'}
  const html=entry.directory([...choices,example],choices[4])
  assert.deepEqual([...html.matchAll(/data-topic="([^"]+)"/g)].map(m=>m[1]),design)
  assert.doesNotMatch(html,/滤芯压降/)
  assert.match(html,/data-topic="foam-flow" aria-pressed="true"/)
  assert.match(entry.form(example,entry.draft(example,null,null,{},{name:'滤芯压降',question:'压降？'})),/示例工况/)
})
test('preview uses decorative schematics for each layer and keeps the study action explicit',()=>{
  const diagrams=new Set()
  for(const topic of [topics[0],{...topics[2],id:'geometry'},flow,topics[5]]){
    const html=entry.preview(topic,{goal:'k'})
    const drawing=html.match(/<svg class="entry-diagram"[^>]*>[\s\S]*?<\/svg>/)?.[0]
    assert.ok(drawing,topic.id)
    assert.match(drawing,/aria-hidden="true"/)
    assert.doesNotMatch(drawing,/<text|undefined|NaN/)
    diagrams.add(drawing)
    assert.match(html,topic.layer==='system'?/填写系统工况/:/填写研究问题/)
  }
  assert.equal(diagrams.size,4)
})
test('both system topics keep using the existing system editor',async()=>{
  const edits=[]
  global.editor=(...args)=>edits.push(args)
  global.api=async()=>({topics})
  await entry.open('storage')
  await entry.open('cooling')
  assert.deepEqual(edits,[[true,'storage'],[true,'cooling']])
})

const upstream={
  id:'b'.repeat(32),revision:5,name:'回路 <script>',question:'压降是否符合要求？',
  inputs:{goal:'drag',limit:0,other:88},source:'上游报告'
}
const raw={name:' 新研究 ',question:' 怎样验证？ ',source:' 实验记录 ',goal:'drag',axis:' X ',limit:'0',unsafe:'x'}

test('new projects prefill only catalog defaults and preview choices, preserving unknowns',()=>{
  const draft=entry.draft(flow)
  assert.deepEqual(draft.inputs,{goal:'k'})
  const html=entry.form(flow,draft)
  assert.match(html,/value="k" selected/)
  assert.match(html,/name="goal"[^>]*required/)
  assert.match(html,/name="limit"[^>]*min="0"[^>]*max="100"[^>]*disabled/)
  assert.doesNotMatch(html,/name="limit"[^>]*value="0"|undefined|NaN/)
  const changed=entry.draft(flow,null,null,{goal:'drag'})
  assert.match(entry.form(flow,changed),/value="drag" selected/)
  assert.doesNotMatch(entry.form(flow,changed),/name="limit"[^>]*disabled/)
  assert.equal(entry.draft(topics.at(-1)).question,'')
})
test('a downstream study shows inherited fields and pins only the upstream ID and revision',()=>{
  const draft=entry.draft(flow,null,upstream)
  assert.deepEqual(draft.inputs,{goal:'drag',limit:0})
  const html=entry.form(flow,draft)
  assert.match(html,/回路 &lt;script&gt;/)
  assert.match(html,/v5/)
  assert.match(html,/压降是否符合要求/)
  assert.match(html,/name="limit"[^>]*value="0"/)
  assert.doesNotMatch(html,/<script>|上游报告|other|undefined/)
  assert.deepEqual(entry.payload(flow,draft,raw),{
    name:'新研究',source:'实验记录',
    spec:{kind:'research',topic:'flow',question:'怎样验证？',inputs:{goal:'drag',axis:'X',limit:0},
      origin:{id:upstream.id,revision:5}}
  })
})
test('disabled fields, blanks and unrecognized inputs are left out, numeric data stay numeric',()=>{
  const draft=entry.draft(flow)
  assert.deepEqual(entry.payload(flow,draft,{...raw,goal:'k',axis:'  '}).spec,{
    kind:'research',topic:'flow',question:'怎样验证？',inputs:{goal:'k'}
  })
  assert.deepEqual(entry.payload(flow,draft,{...raw,limit:''}).spec.inputs,{goal:'drag',axis:'X'})
  assert.equal(entry.payload(flow,draft,{...raw,limit:'1e-10'}).spec.inputs.limit,1e-10)
  assert.throws(()=>entry.payload(flow,draft,{...raw,limit:'1e999'}),/压降/)
  assert.throws(()=>entry.payload(flow,draft,{...raw,goal:''}),/研究目标/)
})
test('edits use the original revision and upstream reference, historical projects become copies',()=>{
  const current={id:'a'.repeat(32),revision:2,latest:2,name:'当前项目',source:'<img>"',
    spec:{kind:'research',topic:'flow',question:'<b>旧问题',inputs:{axis:'<x>'},origin:{id:upstream.id,revision:3}}}
  const draft=entry.draft(flow,current,upstream)
  const html=entry.form(flow,draft)
  assert.match(html,/当前项目/)
  assert.match(html,/&lt;img&gt;/)
  assert.match(html,/&lt;b&gt;旧问题/)
  assert.match(html,/&lt;x&gt;/)
  assert.doesNotMatch(html,/<img>|<x>|<b>旧问题|回路|value="k" selected/)
  const edit=entry.payload(flow,draft,raw)
  assert.equal(edit.id,current.id)
  assert.equal(edit.revision,2)
  assert.deepEqual(edit.spec.origin,current.spec.origin)
  const copy=entry.draft(flow,{...current,latest:3})
  assert.match(entry.form(flow,copy),/副本/)
  const data=entry.payload(flow,copy,raw)
  assert.deepEqual(data.spec.origin,current.spec.origin)
  assert.ok(!('id' in data)&&!('revision' in data))
})
test('evidence including zero requires its own source only when active',()=>{
  const evidence={...flow,fields:flow.fields.map(f=>f.key==='limit'?{...f,requiresSource:true}:f)}
  const draft=entry.draft(evidence,null,upstream)
  const html=entry.form(evidence,draft)
  assert.match(html,/name="question"[^>]+maxlength="500"/)
  assert.match(html,/name="source"[^>]+required/)
  assert.doesNotMatch(entry.form(evidence,entry.draft(evidence)),/name="source"[^>]+required/)
  assert.throws(()=>entry.payload(evidence,draft,{...raw,source:' '}),/来源/)
  assert.throws(()=>entry.payload(evidence,draft,{...raw,question:' '}),/研究问题/)
  assert.throws(()=>entry.payload(evidence,draft,{...raw,name:' '}),/研究名称/)
  assert.equal(entry.payload(evidence,draft,{...raw,source:'',goal:'k'}).source,'')
  assert.equal(entry.payload(evidence,draft,{...raw,source:'',limit:''}).source,'')
})
test('goal-specific preview text comes from the catalog',()=>{
  const specific={...flow,goals:{drag:{summary:'流量 <Q>',output:'流动阻力曲线',scope:'达西区间'}}}
  const preview=entry.preview(specific,{goal:'drag'})
  assert.match(preview,/流量 &lt;Q&gt;/)
  assert.match(preview,/流动阻力曲线/)
  assert.match(preview,/达西区间/)
  assert.doesNotMatch(preview,/周期几何|渗透率 K/)
})
test('discrete numeric choices are discoverable and checked without inventing a default',()=>{
  const topic={...flow,fields:[{key:'ratio',label:'杆径比 (0.06、0.08 或 0.10)',type:'number',allowed:[.06,.08,.10]}]}
  const d=entry.draft(topic)
  const html=entry.form(topic,d)
  assert.match(html,/name="ratio"[^>]*value=""[^>]*list="entry-ratio"/)
  assert.match(html,/<datalist id="entry-ratio">.*value="0.08"/)
  assert.throws(()=>entry.payload(topic,d,{...raw,ratio:'.07'}),/杆径比/)
  assert.deepEqual(entry.payload(topic,d,{...raw,ratio:'.1'}).spec.inputs,{ratio:.1})
  assert.deepEqual(entry.payload(topic,d,raw).spec.inputs,{})
})
test('preview summarizes conditions without copying input limits and confirmation questions into a list',()=>{
  const topic={...flow,fields:[{key:'length',type:'number',label:'厚度 (mm，1、2 或 3)'},
    {key:'match',type:'select',label:'适用于该工况？',options:{unknown:'待核实'}}]}
  const html=entry.preview(topic,{})
  assert.match(html,/厚度/)
  assert.doesNotMatch(html,/1、2 或 3|适用于该工况？/)
})
test('hiding a parent condition also disables its dependent inputs and source requirements',()=>{
  const chain={...flow,fields:[flow.fields[0],
    {key:'structure',label:'孔结构',type:'select',default:'kelvin',options:{kelvin:'Kelvin'},when:{key:'goal',value:'k'}},
    {key:'length',label:'周期边长',type:'number',requiresSource:true,when:{key:'structure',value:'kelvin'}}]}
  const d=entry.draft(chain,null,null,{goal:'drag',length:2})
  assert.doesNotMatch(entry.preview(chain,d.inputs),/孔结构|周期边长/)
  assert.match(entry.form(chain,d),/name="length"[^>]+disabled/)
  const changed=entry.payload(chain,d,{...raw,source:'',structure:'kelvin',length:'2'})
  assert.deepEqual(changed.spec.inputs,{goal:'drag'})
})
test('library examples are labeled and never override an upstream link or saved project',()=>{
  const sample={name:'示例研究',question:'示例问题',source:'演示数据',inputs:{goal:'drag',limit:3,other:88}}
  const d=entry.draft(flow,null,null,{},sample)
  assert.deepEqual(d.inputs,{goal:'drag',limit:3})
  assert.equal(d.name,sample.name)
  assert.equal(d.question,sample.question)
  assert.equal(d.source,sample.source)
  assert.match(entry.form(flow,d),/示例工况/)
  const child=entry.draft(flow,null,upstream,{},sample)
  assert.equal(child.inputs.limit,0)
  assert.doesNotMatch(entry.form(flow,child),/示例工况|演示数据|示例问题/)
  const old={name:'已有',source:'实测',revision:1,latest:1,id:'a'.repeat(32),spec:{question:'原问题',inputs:{}}}
  assert.doesNotMatch(entry.form(flow,entry.draft(flow,old,null,{},sample)),/示例工况|演示数据|示例问题/)
})

const pressure={
  ...flow,id:'foam-flow',layer:'component',
  fields:[
    ...['flow_l_min','limit_kpa','measured_kpa','k_m2'].map(key=>({key,type:'number',label:key})),
    ...['measured_match','darcy','ideal_darcy'].map(key=>({
      key,type:'select',label:key,options:{yes:'是',unknown:'待核对',no:'否'}
    }))
  ]
}
const existing={
  id:'c'.repeat(32),revision:1,latest:1,name:'泡沫材料',source:'报告 A',
  spec:{topic:pressure.id,question:'压降合格吗？',inputs:{
    flow_l_min:6,limit_kpa:3,measured_kpa:2.4,k_m2:1e-10,
    measured_match:'yes',darcy:'yes',ideal_darcy:'yes'
  }}
}
const fieldsFor=p=>({name:p.name,question:p.spec.question,source:p.source,
  ...Object.fromEntries(Object.entries(p.spec.inputs).map(([key,value])=>[key,String(value)]))})

test('edits and historical copies retain raw evidence but invalidate inherited confirmations',()=>{
  const raw={...fieldsFor(existing),flow_l_min:'60'}
  for(const latest of [1,2]){
    const draft=entry.draft(pressure,{...existing,latest})
    const data=entry.payload(pressure,draft,raw)
    assert.deepEqual(data.spec.inputs,{...existing.spec.inputs,flow_l_min:60,
      measured_match:'unknown',darcy:'unknown',ideal_darcy:'unknown'})
    assert.match(entry.form(pressure,draft),/重新确认/)
    if(latest===2)assert.deepEqual(data.copy_from,{id:existing.id,revision:1})
    else assert.equal(data.copy_from,undefined)
    const confirmed=entry.payload(pressure,draft,raw,['measured_match'])
    assert.deepEqual(confirmed.reconfirm,['measured_match'])
    assert.equal(confirmed.spec.inputs.measured_match,'yes')
    assert.equal(confirmed.spec.inputs.darcy,'unknown')
  }
})

test('only changed conditions reset evidence, independently of fresh data for another claim',()=>{
  const raw=fieldsFor(existing), d=entry.draft(pressure,existing)
  const same=entry.payload(pressure,d,{...raw,flow_l_min:'6.0',limit_kpa:'2'})
  assert.deepEqual(same.spec.inputs,{...existing.spec.inputs,limit_kpa:2})
  const changed=entry.payload(pressure,d,{...raw,source:'报告 B',measured_kpa:'0'})
  assert.equal(changed.spec.inputs.measured_match,'yes')
  assert.equal(changed.spec.inputs.darcy,'unknown')
  const measured=entry.payload(pressure,d,{...raw,flow_l_min:'60',k_m2:'1e-8'})
  assert.equal(measured.spec.inputs.darcy,'yes')
  assert.equal(measured.spec.inputs.measured_match,'unknown')
})

test('an explicit confirmation in the form is only valid until the next operating point',async t=>{
  const controls=Object.fromEntries(Object.entries(fieldsFor(existing)).map(([name,value])=>[name,{name,value}]))
  const panel={elements:{namedItem:k=>controls[k]}}
  const nodes={entryForm:panel,entryScope:{},entrySourceMark:{},modal:{}}
  global.item=existing
  global.modal=()=>{}
  global.api=async()=>({topics:[pressure]})
  global.$=id=>nodes[id]
  t.after(()=>{for(const key of ['item','modal','api','$'])delete global[key]})
  await entry.open(pressure.id,true)
  const edit=(name,value)=>{
    const target=controls[name]
    target.value=value
    panel.oninput({target})
  }
  edit('flow_l_min','60')
  assert.match(nodes.entryScope.textContent,/待核对/)
  assert.equal(controls.measured_match.value,'unknown')
  edit('measured_match','yes')
  edit('limit_kpa','2')
  assert.equal(controls.measured_match.value,'yes')
  assert.equal(controls.ideal_darcy.value,'unknown')
  edit('flow_l_min','80')
  assert.equal(controls.measured_match.value,'unknown')
  edit('flow_l_min','6')
  assert.equal(controls.measured_match.value,'yes')
  assert.equal(controls.ideal_darcy.value,'yes')
})
