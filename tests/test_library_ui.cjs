const test=require('node:test')
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {runInNewContext}=require('node:vm')
const source=readFileSync(require.resolve('../web/lab.js'),'utf8')

function workspace(spec={kind:'research',topic:'flow'}){
 const state={html:'',title:'',requests:[],templates:[]}
 const plugins=[]
 function add(mode,layer,ids){
   for(const id of ids.split(' '))plugins.push({id,mode,layer,name:id,description:id+' detail',
    origin:mode==='numeric'?'local':'builtin',enabled:true,version:'1.0.0',fingerprint:'sha',inputs:[],outputs:[]})
 }
 add('monitor','meso','monitor')
 add('check','meso','flow lbm convection mass')
 add('check','component','comsol')
 add('experiment','meso','robin-slab flow-debug mass-debug mass-followup')
 add('pilot','meso','copper-flow flow-pilot')
 add('design','system','storage cooling')
 add('design','component','carbon')
 add('screen','component','copper-pcm')
 add('transient','component','pcm-transient copper-cht copper-hotspot copper-ltne')
 add('numeric','micro','custom-local')
 Object.assign(plugins.at(-1),{enabled:false,name:'<script>本机扩展'})
 const examples=Object.fromEntries(['monitor','monitor-transient','monitor-drift'].map(id=>
   [id,readFileSync(require.resolve('../examples/'+id+'.csv'),'utf8')]))
 const index={plugins,examples,errors:[{folder:'<folder>',error:'<error>'}],
   layers:{system:'系统',component:'部件',meso:'介观',micro:'微观'}}
 const el={modal:{open:false},labForm:{querySelector:()=>({})},logs:{},dataSource:{},logInfo:{},fieldHint:{}}
 function modal(title,html){
   Object.assign(state,{title,html})
   const controls=[]
   for(const [,attrs,body] of html.matchAll(/<select ([^>]+)>([\s\S]*?)<\/select>/g)){
     const options=[...body.matchAll(/<option value="([^"]+)"([^>]*)>/g)]
       .map(([,value,attrs])=>({value,selected:attrs.includes('selected')}))
     const value=(options.find(o=>o.selected)||options[0]).value
     const name=attrs.match(/name="([^"]+)"/)[1]
     const select={name,value,options}
     el[attrs.match(/id="([^"]+)"/)[1]]=controls[name]=select
     controls.push(select)
   }
   el.labForm.elements=controls
 }
 const item=spec===null?null:{id:'a',name:'<研究>',revision:2,latest:2,spec}
 const lab=runInNewContext(source+'\nlab',{
   $,modal,item,clearTimeout,esc:s=>String(s).replaceAll('<','&lt;').replaceAll('>','&gt;'),
   btn:(act,name)=>`<button data-act="${act}">${name}</button>`,pill:String,
   entry:{open:(topic,editing,origin,example)=>state.templates.push({topic,editing,origin,example})},
   materials:{references:()=>undefined,report:()=>''},tableHtml:()=>'',
   numeric:(v,k)=>{if(!Number.isFinite(+v))throw Error(k);return +v},
   FormData:class{constructor(form){return [...form.elements.map(f=>[f.name,f.value]),
     ['rtol','0.05'],['balance_tol','0.01'],['csv',examples.monitor]]}},
   notice:message=>{state.notice=message},
   api:async (path,payload)=>{
     state.requests.push({path,payload})
     if(path==='plugins')return index
     if(path.startsWith('runs?'))return [{name:'已存记录',started:'2026-12-15',run:'abc',layer:'meso',status:'candidate'}]
     if(path==='run')return {}
     throw Error(path)
   }
 })
 function $(id){return el[id]}
 return Object.assign(state,{action:lab.action,openRecord:lab.openRecord,el,item,plugins})
}

test('空工作区仍可打开模板和工具，运行前提示新建研究',async()=>{
 const ui=workspace(null)
 await ui.action('library')
 assert.match(ui.html,/lab\/template:foam-storage/)
 assert.doesNotMatch(ui.html,/lab\/history/)
 await ui.action('template:foam-storage')
 assert.equal(ui.templates.at(-1).topic,'foam-storage')
 await ui.action('open')
 assert.match(ui.html,/lab\/monitor/)
 assert.doesNotMatch(ui.html,/lab\/history/)
 await ui.action('plugin:custom-local')
 assert.match(ui.html,/plugin_host.py enable custom-local/)
 for(const op of ['check:flow','monitor','plugin:pcm-transient']){
   await ui.action(op)
   assert.match(ui.html,/新建研究/)
   assert.doesNotMatch(ui.html,/type="submit"|research\/open/)
 }
 assert.ok(ui.requests.every(r=>r.path==='plugins'))
})

test('回收站实验记录保留查阅和导出，恢复为已完成后可以重新运行',async()=>{
 const ui=workspace()
 const r={project:'a',revision:2,run:'abc',state:'finished',started:'2026-12-15',
   result:{},plugin:ui.plugins.find(p=>p.id==='flow'),inputs:{}}
 ui.item.lifecycle='deleted'
 await ui.action('history')
 assert.match(ui.html,/lab\/record:abc/)
 await ui.openRecord(r,'parent')
 for(const action of ['research/view:parent','lab/history','lab/export'])assert.ok(ui.html.includes(action))
 assert.doesNotMatch(ui.html,/lab\/repeat:|lab\/question/)
 await ui.action('check:flow')
 assert.match(ui.html,/恢复/)
 assert.doesNotMatch(ui.html,/type="submit"/)
 ui.item.lifecycle='completed'
 await ui.openRecord(r)
 assert.match(ui.html,/lab\/repeat:flow/)
 assert.match(ui.html,/lab\/question/)
})

test('算例库把基准、方法验证与可开题的学习案例分开，打开模板不运行',async()=>{
 const ui=workspace()
 await ui.action('library')
 assert.equal(ui.title,'算例库')
 for(const heading of ['LBM 基准','方法验证','部件案例','系统案例'])assert.ok(ui.html.includes(heading))
 for(const id of ['flow','lbm','convection','mass','comsol','robin-slab','flow-pilot']){
   assert.ok(ui.html.includes('data-act="lab/check:'+id+'"'),id)
 }
 for(const topic of ['foam-storage','foam-heat','storage','cooling']){
   assert.ok(ui.html.includes('data-act="lab/template:'+topic+'"'),topic)
   await ui.action('template:'+topic)
   assert.equal(ui.templates.at(-1).topic,topic)
 }
 assert.doesNotMatch(ui.html,/mass-debug|mass-followup|flow-debug|copper-|pcm-transient|custom-local|<研究>/)
 assert.ok(ui.requests.every(r=>r.path==='plugins'))
 await ui.action('check:flow')
 assert.match(ui.html,/lab\/library/)
 assert.match(ui.html,/固定/)
 assert.match(ui.html,/泊肃叶/)
 assert.match(ui.html,/项目性能/)
})

test('部件案例带入示例目标，不虚构实测、匹配结论或上游项目',async()=>{
 const ui=workspace()
 await ui.action('library')
 for(const [id,keys] of [
   ['foam-storage',['capacity_kwh','charge_h','discharge_h','material']],
   ['foam-heat',['flow_l_min','inlet_c','limit_kpa','load_kw','material','max_temp_c']],
   ['pressure',['fluid','length_mm','limit_kpa','velocity_m_s']]
 ]){
   assert.ok(ui.html.includes('lab/template:'+id))
   await ui.action('template:'+id)
   const {editing,origin,example}=ui.templates.at(-1)
   assert.ok(!editing&&!origin)
   assert.ok(example?.name&&example.question)
   assert.match(example.source,/演示数据/)
   assert.deepEqual(Object.keys(example.inputs).sort(),keys)
 }
})

test('工具页保留自装扩展、加载错误和本机工具，专用复核与故障复现默认折叠',async()=>{
 const ui=workspace()
 await ui.action('open')
 assert.equal(ui.title,'工具与扩展')
 const visible=ui.html.replace(/<details(?: class="[^"]*")?>[\s\S]*?<\/details>/g,'')
 for(const id of ['copper-flow','copper-pcm','pcm-transient','copper-cht','copper-ltne','copper-hotspot',
                   'flow-debug','mass-debug','mass-followup']){
   assert.ok(ui.html.includes('lab/plugin:'+id),id)
   assert.ok(!visible.includes('lab/plugin:'+id),id)
 }
 for(const act of ['tools','materials/open','lab/history','lab/guide','lab/plugin:custom-local','lab/monitor']){
   assert.ok(visible.includes('data-act="'+act+'"'),act)
 }
 assert.match(visible,/未启用/)
 assert.match(visible,/&lt;error&gt;/)
 assert.doesNotMatch(ui.html,/<script>|<folder>|<error>|<研究>/)
 await ui.action('plugin:custom-local')
 assert.match(ui.html,/plugin_host.py enable custom-local/)
 assert.doesNotMatch(ui.html,/type="submit"/)
})

test('扩展只预填本研究的可用数值，保留零值和旧回路引用',async()=>{
 const ui=workspace({kind:'research',topic:'pressure',inputs:{limit_kpa:0,length_mm:10}})
 const input=(key,fromDesign)=>({key,label:key,unit:'kPa',fromDesign})
 Object.assign(ui.plugins.at(-1),{enabled:true,inputs:[
   input('limit','research.pressure.limit_kpa'),input('other','research.foam-heat.limit_kpa'),
   input('unknown','research.pressure.measured_kpa'),input('pump','cooling.pump')
 ]})
 async function inspect(){
   await ui.action('plugin:custom-local')
   assert.doesNotMatch(ui.html,/undefined|NaN/)
   return Object.fromEntries([...ui.html.matchAll(/<input name="(\w+)"[^>]*value="([^"]*)"/g)]
     .map(([,key,value])=>[key,value]))
 }
 assert.deepEqual(await inspect(),{limit:'0',other:'',unknown:'',pump:''})
 assert.match(ui.html,/limit 0 kPa/)
 ui.item.spec={kind:'cooling',pump:50}
 assert.deepEqual(await inspect(),{limit:'',other:'',unknown:'',pump:'50'})
 assert.match(ui.html,/pump 50 kPa/)
})

test('旧层级入口和本版历史保留，历史版本不提交计算',async()=>{
 const ui=workspace()
 await ui.action('meso')
 assert.match(ui.html,/lab\/plugin:flow-debug/)
 await ui.action('layer:micro')
 assert.match(ui.html,/lab\/plugin:custom-local/)
 assert.doesNotMatch(ui.html,/lab\/plugin:flow-debug/)
 ui.item.latest=3
 await ui.action('history')
 assert.equal(ui.requests.at(-1).path,'runs?id=a&revision=2')
 assert.match(ui.html,/lab\/record:abc/)
 assert.match(ui.html,/lab\/library/)
 await ui.action('check:lbm')
 assert.match(ui.html,/历史版本/)
 assert.doesNotMatch(ui.html,/type="submit"/)
})

test('专用复核须从匹配的研究计划进入，错配时只引导开题',async()=>{
 const ui=workspace()
 await ui.action('check:copper-ltne')
 assert.match(ui.html,/lab\/template:cooling/)
 assert.doesNotMatch(ui.html,/research\/open|type="submit"/)
 ui.item.spec={kind:'storage'}
 await ui.action('plugin:pcm-transient')
 assert.match(ui.html,/research\/open/)
 assert.doesNotMatch(ui.html,/type="submit"/)
})

test('按项目选择物理场，显式切换保留数据，诊断提交字符串 field 和数值阈值',async()=>{
 const ui=workspace({kind:'research',topic:'convection'})
 await ui.action('check:monitor')
 const form=ui.el.labForm,field=form.elements.field
 assert.ok(field,'物理场选择')
 assert.equal(field.value,'convection')
 for(const id of ['generic','flow','heat','mass','convection','phase'])assert.ok(field.options.some(o=>o.value===id))
 const hint=()=>ui.el.fieldHint.textContent
 assert.match(hint(),/热场/)
 for(const name of ['flow_residual','flow_balance_error','flow_quantity'])assert.ok(hint().includes(name))
 ui.el.logs.value='用户数据'
 for(const [id,rule] of [['flow',/质量/],['heat',/能量/],['mass',/最小浓度/],['phase',/焓/]]){
   field.value=id
   field.onchange()
   assert.match(hint(),rule)
   assert.equal(ui.el.logs.value,'用户数据')
 }
 assert.equal(form.elements.mode.value,'transient')
 assert.equal(form.elements.mode.options[0].disabled,true)
 await form.onsubmit({target:form,preventDefault(){}})
 const request=ui.requests.at(-1)
 assert.equal(request.path,'run',ui.notice)
 assert.equal(request.payload.inputs.field,'phase')
 assert.equal(request.payload.inputs.mode,'transient')
 assert.equal(request.payload.inputs.rtol,.05)
 field.value='generic'
 field.onchange()
 assert.equal(form.elements.mode.options[0].disabled,false)
})

test('相变初始为瞬态，其他研究与既有设计默认通用诊断',async()=>{
 for(const [spec,field,mode] of [
   [{kind:'research',topic:'phase'},'phase','transient'],
   [{kind:'research',topic:'pressure'},'generic','steady'],
   [{kind:'storage'},'generic','steady']
 ]){
   const ui=workspace(spec)
   await ui.action('monitor')
   const inputs=ui.el.labForm.elements
   assert.equal(inputs.field?.value,field)
   assert.equal(inputs.mode.value,mode)
   await ui.action('sample:monitor')
   assert.equal(inputs.mode.value,mode)
 }
})

test('重放对流记录区分热场和流场，旧日志仍按通用诊断重设',async()=>{
 const ui=workspace({kind:'research',topic:'phase'})
 const plugin=ui.plugins.find(p=>p.id==='monitor')
 const csv='step,residual,quantity,flow_residual,flow_quantity\n0,1,2,3,4\n1,2,3,4,5'
 const r={project:'a',revision:2,run:'abc',state:'finished',started:'2026-12-15',
   result:{status:'insufficient',table:{rows:[['test']]}},plugin,inputs:{csv,mode:'steady',field:'convection'}}
 await ui.openRecord(r)
 for(const label of ['热场残差','热流','流场残差','流量'])assert.ok(ui.html.includes(label+'随步数变化'),label)
 await ui.action('repeat:monitor')
 assert.equal(ui.el.labForm.elements.field.value,'convection')
 await ui.openRecord({...r,inputs:{mode:'steady',csv:'step,residual\n0,1\n1,2'}})
 assert.doesNotMatch(ui.html,/流场残差|热场残差/)
 await ui.action('repeat:monitor')
 assert.equal(ui.el.labForm.elements.field.value,'generic')
 assert.equal(ui.el.labForm.elements.mode.value,'steady')
})
