const {test}=require('node:test')
const assert=require('node:assert/strict')
global.esc=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
global.btn=(id,name)=>`<button data-act="${id}">${name}</button>`
const project=require('../web/project.js')
test('对流研究和计划展示起步方案，按文本显示自定义边界',()=>{
 const result={title:'LBM 对流研究',methods:[],requirements:[{name:'雷诺数 Re',value:'120'}],strategy:'验证',
   plan:{state:'proposed',evidence:'proposal',action:'benchmark',reason:'建议',next:'对照'},
   benchmark:{case:'forced'},conditions:{geometry:'圆管 <img>',thermal_boundary:'壁面恒热流'}}
 const spec={kind:'research',topic:'convection',question:'管内流动'}
 const view=project.main({spec,result,latest:1,revision:1})
 assert.match(view,/拟定方案/)
 for(const html of [view,project.study({spec,topic_plan:result,goal:spec.question})]){
   assert.match(html,/圆管 &lt;img&gt;/)
   assert.match(html,/壁面恒热流/)
   assert.doesNotMatch(html,/证据不足|待补证据|明确判据|<img>|check:convection|undefined/)
 }
})
const item={name:'试验项目',id:'a'.repeat(32),revision:1,latest:1,spec:{kind:'research',topic:'flow',inputs:{pitch_mm:2,axis:'z',ratio:.08},question:'<img>'},result:{methods:[{id:'monitor',label:'数值审查',reason:'可疑<script>'},{id:'copper-flow',label:'计算',reason:'K'}],requirements:[],steps:[],next:'继续',strategy:'abc',summary:'待计算',title:'流动'}}
test('solver via registered plan, methods escape metadata and do not run on open',()=>{
 const html=project.methods(item.result)
 assert.match(html,/lab\/check:monitor/)
 assert.match(html,/research\/open/)
 assert.doesNotMatch(html,/lab\/check:copper-flow|<script>|onclick/)
 assert.doesNotMatch(project.methods({methods:[{id:'invalid"x',label:'点击',reason:'脚本'}]}),/invalid/)
})
test('versioned research can carry geometry into an independent topic',()=>{
 const link=project.inherit(item,'flow')
 assert.equal(link.id,item.id)
 assert.equal(link.revision,1)
 assert.equal(link.inputs.axis,'z')
 assert.equal(link.inputs.pitch_mm,2)
 assert.equal(Number(link.inputs.ratio),.08)
 assert.notEqual(link.inputs,item.spec.inputs)
})
test('no executable links on an archived research version',()=>{
 const html=project.main({...item,latest:2})
 assert.doesNotMatch(html,/lab\/check|<img>|onclick/)
 assert.match(html,/&lt;img&gt;/)
})
const cooling={...item,spec:{kind:'cooling',load:2,inlet:20,max_temp:65,flow:5,pump:6.3,other:.1,
 candidates:[{resistance:.01,drop:2}]},result:{status:'insufficient',requirements:[],next:'查整件'}}
const storage={...item,spec:{kind:'storage'},result:{status:'insufficient',requirements:[],
 storage_targets:{capacity_kwh:17.2,charge_kw:10,discharge_kw:5,missing_kwh:0}}}
test('回收站研究保留查阅入口，隐藏编辑和衍生研究，已完成研究仍可操作',()=>{
 const deleted={...item,lifecycle:'deleted'}
 assert.match(project.main(deleted),/research\/open/)
 assert.doesNotMatch(project.main(deleted),/lab\/check|project\/child|materials\/open/)
 assert.doesNotMatch(project.facts(deleted),/编辑/)
 assert.equal(project.downstream({...cooling,lifecycle:'deleted'}),'')
 const done={...item,lifecycle:'completed'}
 assert.match(project.main(done),/lab\/check/)
 assert.match(project.facts(done),/编辑/)
})
test('cooling separates the thermal and flow requirements, keeping the combined foam option',()=>{
 const heat={load_kw:2,inlet_c:20,max_temp_c:65,flow_l_min:5}
 const flow={flow_l_min:5,limit_kpa:6.2}
 for(const [topic,inputs] of [['general-heat',heat],['general-flow',flow],['foam-flow',flow],['foam-heat',{...heat,...flow}]]){
   const child=project.inherit(cooling,topic)
   assert.deepEqual(child.inputs,inputs)
   assert.ok(child.question)
   assert.equal(child.id,cooling.id)
   assert.equal(child.revision,cooling.revision)
 }
 const html=project.downstream(cooling)
 for(const label of ['一般传热设计','一般流动设计','泡沫材料传热设计','泡沫材料流动设计'])assert.ok(html.includes(label))
 assert.doesNotMatch(html,/pressure|storage/)
 const noPressure=project.downstream({...cooling,spec:{...cooling.spec,pump:.1}})
 assert.match(noPressure,/general-heat/)
 assert.doesNotMatch(noPressure,/general-flow|foam-heat|foam-flow/)
 const noHeat=project.downstream({...cooling,spec:{...cooling.spec,max_temp:20}})
 assert.match(noHeat,/foam-flow/)
 assert.doesNotMatch(noHeat,/general-heat|foam-heat/)
})
test('storage carries the same capacity and power targets to general and foam studies',()=>{
 const html=project.downstream(storage)
 for(const label of ['一般储热设计','泡沫材料储热设计'])assert.ok(html.includes(label))
 assert.doesNotMatch(html,/general-heat|general-flow/)
 for(const topic of ['general-storage','foam-storage']){
   const child=project.inherit(storage,topic)
   assert.deepEqual(child.inputs,{capacity_kwh:17.2,charge_kw:10,discharge_kw:5,charge_basis:'plan'})
   assert.ok(child.question)
 }
 assert.equal(project.downstream({...storage,latest:2}),'')
 assert.equal(project.downstream({...storage,result:{...storage.result,status:'feasible'}}),'')
})
test('a foam design inherits generic targets only, keeping measurements with their source',()=>{
 for(const [kind,targets] of [['heat',{load_kw:3,inlet_c:0,max_temp_c:65,flow_l_min:4}],
     ['flow',{fluid:'水 20 °C',limit_kpa:3,flow_l_min:4,area_cm2:0.5}],
     ['storage',{capacity_kwh:17.2,charge_kw:10,discharge_kw:5,discharge_h:3,charge_h:2}]]){
   const p={...item,spec:{kind:'research',topic:'general-'+kind,inputs:{...targets,resistance_k_w:.01,
     available_kwh:19,available_charge_kw:11,measured_kpa:.1,measured_match:'yes'}},result:{...item.result,status:'insufficient',methods:[]}}
   const child=project.inherit(p,'foam-'+kind)
   assert.deepEqual(child.inputs,targets)
   assert.ok(project.main(p).includes('project/child:foam-'+kind))
   if(kind==='heat')assert.match(project.main(p),/参考温度.*入口.*测点.*热点/)
   assert.doesNotMatch(project.main({...p,latest:2}),/project\/child/)
   assert.doesNotMatch(project.main({...p,result:{...p.result,status:'feasible'}}),/project\/child/)
 }
})
test('foam flow and legacy filter cases keep the same optional pore research routes',()=>{
 for(const topic of ['foam-flow','pressure']){
   const p={...item,spec:{...item.spec,topic},result:{...item.result,decision:'structure',methods:[]}}
   assert.match(project.main(p),/project\/child:flow/)
   assert.match(project.main(p),/materials\/open/)
   assert.doesNotMatch(project.main({...p,result:{...p.result,decision:'measured'}}),/project\/child:flow/)
   const withMethod=project.main({...p,result:{...p.result,methods:[{id:'materials',label:'查阅渗透率',reason:'核对样品'}]}})
   assert.equal(withMethod.match(/materials\/open/g).length,1)
 }
})
test('the plan dialog offers the same downstream studies without losing existing copper workflows',async t=>{
 const research=require('../web/research.js')
 let panel='',sources=[]
 Object.assign(global,{projectUI:project,api:async()=>({sources,history:[]}),modal:(_,html)=>{panel=html},$:id=>id==='modal'?{}:null})
 t.after(()=>{for(const name of ['item','projectUI','api','modal','$'])delete global[name]})
 global.item=cooling
 await research.action('open')
 for(const id of ['general-heat','general-flow','foam-heat','foam-flow'])assert.ok(panel.includes('project/child:'+id))
 assert.match(panel,/research\/hydraulic/)
 global.item=storage
 await research.action('open')
 assert.match(panel,/project\/child:general-storage/)
 assert.match(panel,/project\/child:foam-storage/)
 assert.match(panel,/lab\/check:copper-pcm/)
 sources=[{run:'test',started:'2026-12-15T00:00',fraction:.3,utilization:.9}]
 await research.action('open')
 assert.match(panel,/project\/child:general-storage/)
 assert.match(panel,/name="seed"/)
 global.item={...storage,latest:2}
 await research.action('open')
 assert.doesNotMatch(panel,/project\/child/)
})
test('independent mesh result supersedes the opening estimate on the project',async t=>{
 const elements={pmRecent:{},pmInitial:{},pmStatus:{}}
 global.$=id=>elements[id]
 const last={study:'b'.repeat(32),status:'tested',summary:'理想骨架 <K>'}
 global.api=async()=>({history:[last]})
 t.after(()=>{delete global.$;delete global.api})
 await project.recent(item)
 assert.equal(elements.pmStatus.textContent,'对照完成')
 assert.equal(elements.pmInitial.hidden,true)
 assert.match(elements.pmRecent.innerHTML,/理想骨架 &lt;K&gt;/)
 last.status='review'
 await project.recent(item)
 assert.equal(elements.pmStatus.textContent,'需复核')
 assert.match(elements.pmStatus.className,/warn/)
})
test('failed tested candidates allow a fresh design while impossible boundaries stop',()=>{
 const p={...cooling,spec:{...cooling.spec,evidence:'tested'},result:{status:'infeasible'}}
 assert.match(project.downstream(p),/general-flow/)
 assert.doesNotMatch(project.downstream({...p,spec:{...p.spec,pump:0}}),/project\/child/)
 assert.doesNotMatch(project.downstream({...p,spec:{...p.spec,inlet:100}}),/project\/child/)
})
test('thermal and hydraulic evidence lead to different component follow-ups',()=>{
 const p={...item,spec:{...item.spec,topic:'foam-heat'},result:{...item.result,status:'insufficient'}}
 const html=gaps=>project.main({...p,result:{...p.result,gaps}})
 assert.match(html(['thermal']),/核对传热条件/)
 assert.doesNotMatch(html(['thermal']),/child:flow|child:geometry/)
 assert.match(html(['hydraulic']),/child:foam-flow/)
 assert.doesNotMatch(html(['hydraulic']),/child:heat/)
})
test('decision, recorded upstream returns and ideal estimates keep different scopes',()=>{
 const plan={state:'estimated',action:'define',evidence:'estimate',reason:'<demo>',next:'核对'}
 const p={...item,result:{...item.result,plan,status:'feasible'}}
 assert.match(project.main(p),/仅估算/)
 assert.doesNotMatch(project.main(p),/通过初筛|<demo>/)
 const r={kind:'cooling',origin:{id:'f'.repeat(32),revision:2},evidence:'ideal',status:'insufficient',
    summary:'<p>',next:'核对整件',checks:[{name:'泵压',value:'16 / 18 kPa',passes:true}],permeability_m2:1e-10}
 const html=project.feedback(r)
 assert.match(html,/假设/)
 assert.match(html,/16 \/ 18 kPa/)
 assert.match(html,/&lt;p&gt;/)
 assert.doesNotMatch(html,/整件通过|undefined/)
 const rows=project.returns([{study:'f'.repeat(32),name:'<x>',summary:'<b>',revision:1}])
 assert.match(rows,/project\/report:/)
 assert.doesNotMatch(rows,/<x>|<b>/)
})
test('body evidence is never labelled as a complete assembly and station replay appears once',()=>{
 const plan={state:'met',action:'stop',evidence:'measured',verified:true}
 const p={...item,spec:{...item.spec,topic:'foam-flow'},result:{...item.result,plan}}
 assert.match(project.main(p),/本体实测/)
 assert.doesNotMatch(project.main(p),/整件实测/)
 const replay={kind:'storage',summary:'整件回放结论',next:'保留原始依据',status:'feasible'}
 const storage={...p,spec:{...p.spec,topic:'foam-storage'},result:{...p.result,...replay,replay}}
 assert.equal(project.main(storage).split(replay.summary).length,2)
 assert.equal(project.main(storage).split(replay.next).length,2)
})
