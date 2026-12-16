const test=require('node:test')
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {runInNewContext}=require('node:vm')
const source=['project','pilot','rbc','comsol','lab'].map(name=>readFileSync(require.resolve('../web/'+name+'.js'),'utf8')).join('\n')
const plugin={id:'comsol-macro',mode:'pilot',name:'COMSOL 宏观仿真',enabled:true,layer:'component',version:'1',fingerprint:'auth',description:'有限元'}
const values={length_mm:60,height_mm:10,nx:60,ny:20,cores:0,k_w_mk:15,flux_w_m2:1000,h_w_m2k:100,inlet_c:20,
 fraction:1,dp_pa:.01,mu_mpa_s:1,capacity_j_m3k:4180000}
const plan={ready:true,reason:'自动选择 2 核，本机共享内存求解。',cpu:{physical:8,usable:7},recommended:2,cores:2,max_cores:7}
const run='a'.repeat(32)
function workspace(model='heat',reference=false){
 const cap={plugin:plugin.id,defaults:{model,...values},reference,model:{heat:'平板导热',flow:'平行板流动',channel:'通道受热'}[model],scope:'核对实际边界'}
 const item={id:'a',name:'测试',latest:2,revision:2,spec:{kind:'research',topic:'comsol',question:'问题'},result:{title:'仿真',compute:cap,methods:[],requirements:[]}}
 const f=Object.fromEntries(Object.entries(values).map(([k,v])=>[k,{value:String(v)}]))
 const button={},fieldset={},form={elements:f,dataset:{},querySelector:s=>s==='fieldset'?fieldset:button,checkValidity:()=>true}
 const el={labForm:form,comsolPlan:{},modal:{open:true,close(){this.open=false}},question:{focus(){}}}
 const requests=[],templates=[]
 const record={run,project:item.id,revision:2,started:'now',state:'finished',plugin,inputs:{...cap.defaults,plan},result:{ok:true,metrics:{max_c:26.73,balance_error:.001},
   field:{nx:2,ny:2,values:[26.73,26,25,25]},solve_seconds:2.5,detail:'完成'}}
 const w={item,f,button,form,el,requests,templates,record,plan:()=>plan}
 const ui=runInNewContext(source+'\n;({lab,comsolUI,projectUI})',{
   item,URLSearchParams,clearTimeout,$:k=>el[k],esc:v=>String(v).replaceAll('<','&lt;').replaceAll('>','&gt;'),pill:String,
   btn:(act,name)=>`<button data-act="${act}">${name}</button>`,
   notice:message=>{w.error=message},modal:(title,html)=>{w.title=title;w.html=html},
   materials:{references:()=>undefined},entry:{open:(...params)=>templates.push(params)},
   api:async(path,payload)=>{
     requests.push({path,payload})
     if(path==='plugins')return {plugins:[plugin],layers:{component:'部件'}}
     if(path.startsWith('runs?'))return w.runs||[]
     if(path.startsWith('comsol-plan?'))return w.plan(path)
     if(path==='run')return record
     throw Error(path)
   }
 })
 return Object.assign(w,ui)
}
test('COMSOL settings follow model, validate the exact grid and bind the version without MPI',async()=>{
 const w=workspace()
 const project=w.projectUI.main(w.item)
 assert.match(project,/lab\/check:comsol-macro/)
 assert.doesNotMatch(project,/MPI/)
 await w.lab.openCompute(plugin.id)
 assert.match(w.html,/name="h_w_m2k"/)
 assert.doesNotMatch(w.html,/name="dp_pa"|MPI|固定小算例/)
 const query=new URLSearchParams(w.requests.at(-1).path.split('?')[1])
 for(const [k,v] of Object.entries({id:'a',revision:'2',model:'heat',cores:'0',nx:'60'}))assert.equal(query.get(k),v)
 assert.match(w.el.comsolPlan.innerHTML,/2 核/)
 assert.equal(w.button.disabled,false)
 w.f.nx.value='73'
 assert.throws(()=>w.comsolUI.read(w.form,w.item))
 await w.form.onchange()
 await w.form.onsubmit({target:w.form,preventDefault(){}})
 const last=w.requests.at(-1)
 assert.equal(last.path,'run',w.error)
 assert.deepEqual(JSON.parse(JSON.stringify(last.payload)),{plugin:plugin.id,fingerprint:'auth',id:'a',revision:2,inputs:{model:'heat',...values,nx:73}})
 assert.match(w.html,/26.73/)
 assert.match(w.html,/0.1%/)
 assert.match(w.html,/<canvas/)
 assert.match(w.html,/comsol-file\?run=a{32}&amp;file=result.mph/)
 assert.match(w.html,/file=field.csv/)
 assert.doesNotMatch(w.html,/MPI|固定小算例|半自主排查/)
 await w.lab.action('question')
 assert.match(w.el.question.value,/26.73/)
 assert.doesNotMatch(w.el.question.value,/field.csv|\.mph|values|MPI/)
})
test('COMSOL references remain distinct and disabled on mismatched or historical projects',async()=>{
 const w=workspace('flow',true)
 await w.lab.action('check:comsol-macro')
 assert.match(w.html,/运行独立对照/)
 assert.match(w.html,/name="dp_pa"/)
 assert.doesNotMatch(w.html,/name="flux_w_m2"/)
 assert.match(w.requests.at(-1).path,/reference=1/)
 assert.equal(w.comsolUI.read(w.form,w.item).reference,true)
 w.item.latest=3
 assert.doesNotMatch(w.projectUI.main(w.item),/lab\/check:comsol-macro/)
 await assert.rejects(()=>w.lab.openCompute(plugin.id))
 w.item.latest=2
 w.item.result.compute={plugin:'heat-mpi'}
 await w.lab.action('check:comsol-macro')
 assert.doesNotMatch(w.html,/type="submit"/)
 assert.match(w.html,/comsol-example:heat/)
})
test('COMSOL library opens independent projects, and availability blocks submission',async()=>{
 const w=workspace('channel')
 await w.lab.action('library')
 for(const model of ['heat','flow','channel']){
   assert.ok(w.html.includes('lab/comsol-example:'+model))
   await w.lab.action('comsol-example:'+model)
   const [topic,edit,origin,sample]=w.templates.at(-1)
   assert.equal(topic,'comsol');assert.equal(edit,false);assert.equal(origin,null);assert.equal(sample.inputs.goal,model)
 }
 w.plan=()=>({...plan,ready:false,detail:'未检测到 COMSOL'})
 await w.lab.openCompute(plugin.id)
 assert.match(w.html,/name="capacity_j_m3k"/)
 assert.match(w.el.comsolPlan.innerHTML,/未检测到/)
 assert.equal(w.button.disabled,true)
 assert.throws(()=>w.comsolUI.read(w.form,w.item))
})
test('COMSOL running and failed records do not offer fabricated output files',()=>{
 const w=workspace()
 for(const state of ['running','failed','interrupted']){
   const html=w.comsolUI.report({...w.record,state,result:{detail:'<img>',stage:'<script>'}},true,false)
   assert.doesNotMatch(html,/<img>|<script>|comsol-file|<canvas/)
   if(state==='running')assert.match(html,/lab\/stop/)
   else assert.doesNotMatch(html,/lab\/stop/)
 }
 assert.doesNotMatch(w.comsolUI.report({...w.record,run:'bad'},true,false),/comsol-file/)
})
test('COMSOL history preserves numeric cautions without treating missing flags as failures',async()=>{
 const w=workspace()
 w.runs=[null,0,1].map(verified=>({run,started:'now',name:'COMSOL',layer:'component',plugin:plugin.id,
   verified,status:'estimate',state:'finished'}))
 await w.lab.action('history')
 assert.equal(w.html.match(/数值待复核/g).length,1)
 assert.equal(w.html.match(/试算完成/g).length,2)
 assert.doesNotMatch(w.html,/假设计算/)
})
test('shared boundary inputs follow the selected COMSOL model in the entry form and payload',()=>{
 const entry=runInNewContext(readFileSync(require.resolve('../web/entry.js'),'utf8')+'\n;entry',{esc:String})
 const topic={id:'comsol',fields:[
   {key:'goal',label:'模型',type:'select',options:{heat:'平板导热',flow:'流动',channel:'通道受热'},default:'heat'},
   {key:'flux_w_m2',label:'热流',type:'number',when:{key:'goal',value:['heat','channel']}}
 ]}
 for(const goal of ['heat','flow','channel']){
   const d=entry.draft(topic,null,null,{goal})
   const raw={name:'测试',question:'问题',source:'',goal,flux_w_m2:'1000'}
   assert.equal(entry.payload(topic,d,raw).spec.inputs.flux_w_m2,goal==='flow'?undefined:1000)
   assert.equal(/name="flux_w_m2"[^>]+disabled/.test(entry.form(topic,d)),goal==='flow')
 }
})
