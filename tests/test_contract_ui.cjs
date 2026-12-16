const {test}=require('node:test')
const assert=require('node:assert/strict')
const project=require('../web/project.js')
const research=require('../web/research.js')

const run='d'.repeat(32)
const item={id:'a'.repeat(32),name:'一般流动',revision:1,latest:1,
 spec:{kind:'research',topic:'general-flow',inputs:{},question:'压降满足预算吗？'},
 result:{title:'问题',status:'insufficient',requirements:[],methods:[],summary:'原始问题',next:'需核对旧数据',strategy:'初筛规则'}}
const route={tool:'local-1',version:'1.0.0',label:'直管 <演示>',quantity:'component_pressure_drop',quantity_label:'部件压降',output:'dp',unit:'kPa',
 assumptions:'圆管 <假设>',cost:2,eligible:true,selected:true,reason:'工况匹配 <条件>',
 bindings:[{name:'流量 <特例>',value:6,unit:'L/min'}],rules:['Re < 2000','核对两个结果'],reuse:null,
 inputs:{flow:6},fingerprint:'f'.repeat(64)}
const excluded={...route,selected:false,eligible:false,tool:'local-2',label:'层流 <备选>',reason:'黏度 <缺失>'}
const state={study:'b'.repeat(32),project:item.id,revision:1,kind:'research',investigation:'extension',
 status:'solver',goal:'是否超限？',events:[],spec:item.spec,system:item.result,topic_plan:item.result,
 targets:{},used:0,budget:5,route,summary:'本地扩展',hint:'待授权'}
const audit={ok:true,reason:'核算一致',checks:[{name:'压降 <偏差>',value:'差值 <容差>',passes:true}],
 metrics:{value:1.5,unit:'kPa'},run}
const feedback={kind:'cooling',evidence:'estimate',summary:'回路余量估算',status:'insufficient'}
global.esc=v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
global.btn=(id,label)=>`<button data-act="${id}">${label}</button>`
global.pill=global.esc
global.projectUI=project
global.item=item
let panel
global.modal=(_,html)=>{panel=html}
global.$=id=>id==='modal'?{}:null

test('a matching capability is registered through the research plan, with ineligible methods explained',async()=>{
 const data={history:[],sources:[],capabilities:[excluded,route]}
 global.api=async()=>data
 await research.action('open')
 for(const re of [/推荐扩展/,/直管 &lt;演示&gt;/,/工况匹配 &lt;条件&gt;/,/圆管 &lt;假设&gt;/,
                  /流量 &lt;特例&gt;/,/6 L\/min/,/Re &lt; 2000/,/未选/,/黏度 &lt;缺失&gt;/,/research\/triage/,
                  /local-1/,/local-2/,/相对开销 2/,/部件压降/,/v1\.0\.0/])
   assert.match(panel,re)
 assert.doesNotMatch(panel,/research\/launch|lab\/check|<演示>|<条件>|<备选>|<假设>|<缺失>/)
 data.capabilities=[excluded]
 await research.action('open')
 assert.doesNotMatch(panel,/推荐扩展/)
 assert.match(panel,/黏度 &lt;缺失&gt;/)
 data.capabilities=[]
 await research.action('open')
 assert.doesNotMatch(panel,/推荐扩展|未选/)
 data.capabilities=[route]
 global.item={...item,latest:2}
 try{
   await research.action('open')
   assert.doesNotMatch(panel,/推荐扩展|research\/triage/)
 }finally{global.item=item}
})

test('回收站研究可以查看、导出已有研究记录，不能新开或推进',async t=>{
 global.item={...item,lifecycle:'deleted'}
 t.after(()=>{global.item=item})
 global.api=async()=>({history:[{study:state.study,updated:'2026-12-15',used:0,summary:'已有记录',status:'solver'}],
   sources:[],capabilities:[route]})
 await research.action('open')
 assert.match(panel,/research\/view:/)
 assert.doesNotMatch(panel,/开启新一轮|research\/triage/)
 research.show({...state})
 assert.match(panel,/research\/export/)
 assert.match(panel,/research\/open/)
 assert.doesNotMatch(panel,/research\/launch|research\/stop/)
 await assert.rejects(research.action('triage'),/恢复/)
})

test('generic extensions run by confirmation or reuse, without flow geometry or other solver assumptions',()=>{
 research.show({...state,hint:route.reason})
 assert.match(panel,/确认运行扩展/)
 assert.match(panel,/research\/launch/)
 assert.match(panel,/直管 &lt;演示&gt;/)
 assert.match(panel,/指纹 f{12}/)
 assert.match(panel,/核对两个结果/)
 assert.equal(panel.split('工况匹配').length,2)
 assert.doesNotMatch(panel,/确认运行 (COMSOL|LBM)|64³|undefined|NaN|research\/step/)
 research.show({...state,status:'ready',route:{...route,reuse:run}})
 assert.match(panel,/research\/step/)
 assert.match(panel,new RegExp('run='+run))
 assert.doesNotMatch(panel,/research\/launch/)
 for(const changes of [{readonly:true},{status:'review'},{status:'screened'},{status:'blocked'}])
   assert.doesNotMatch(research.controls({...state,...changes}),/research\/(step|launch)/)
 assert.match(research.controls({...state,status:'paused'}),/research\/resume/)
})

test('only audited estimates can appear in the original loop, an audit pass alone never certifies the system',()=>{
 for(const status of ['screened','blocked']){
   research.show({...state,status,audit,feedback})
   for(const re of [/审查通过/,/核算一致/,/1.5 kPa/,/部件压降估算/,/压降 &lt;偏差&gt;/,/差值 &lt;容差&gt;/,
                    /假设推演/,/回路余量估算/,new RegExp('run='+run)])
     assert.match(panel,re)
   assert.doesNotMatch(panel,/目标满足|工况满足|<偏差>|<容差>/)
 }
 const failed={...audit,ok:false,reason:'超出适用范围 <信息>',run:'bad"<img>',
   checks:[{name:'Re',value:'3000',passes:false}]}
 research.show({...state,status:'review',audit:failed,feedback})
 assert.match(panel,/审查未通过/)
 assert.match(panel,/超出适用范围 &lt;信息&gt;/)
 assert.match(panel,/3000/)
 assert.doesNotMatch(panel,/<img>|<信息>|回路余量估算|1.5 kPa|run=bad/)
})

test('project offers a matched method and keeps a finished review visible after the extension was disabled',async t=>{
 const els={pmInitial:{},pmRecent:{},pmStatus:{}}
 const original=global.$
 global.$=k=>els[k]
 t.after(()=>{global.$=original})
 const data={capabilities:[route],history:[]}
 global.api=async()=>data
 await project.recent(item)
 assert.match(els.pmRecent.innerHTML,/直管 &lt;演示&gt;/)
 assert.doesNotMatch(els.pmRecent.innerHTML,/lab\/check/)
 data.history=[{study:state.study,investigation:'independent',summary:'仍需测量',status:'waiting'}]
 await project.recent(item)
 assert.match(els.pmRecent.innerHTML,/直管 &lt;演示&gt;/)
 assert.match(els.pmRecent.innerHTML,/仍需测量/)
 await project.recent({...item,lifecycle:'deleted'})
 assert.match(els.pmRecent.innerHTML,/research\/view:/)
 assert.doesNotMatch(els.pmRecent.innerHTML,/推荐扩展/)
 data.capabilities=[]
 const last={investigation:'extension',study:state.study,status:'screened',summary:'扩展估算 <情形>'}
 data.history=[last]
 await project.recent(item)
 assert.equal(els.pmInitial.hidden,true)
 assert.equal(els.pmStatus.textContent,'模型初筛通过')
 assert.match(els.pmRecent.innerHTML,/扩展估算 &lt;情形&gt;/)
 last.status='review'
 await project.recent(item)
 assert.equal(els.pmStatus.textContent,'需复核')
 assert.match(els.pmStatus.className,/warn/)
 data.history=[{...last,investigation:'independent',status:'waiting'}]
 await project.recent(item)
 assert.equal(els.pmInitial.hidden,false)
 assert.equal(els.pmStatus.textContent,'待补证据')
})
