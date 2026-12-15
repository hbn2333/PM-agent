const {test}=require('node:test')
const assert=require('node:assert/strict')
const ui=require('../web/research.js')
test('only an eligible parent can offer a 64³ proposal, launch remains separate',()=>{
 const parent={investigation:'flow',status:'review',diagnosis:{action:'refine'}}
 assert.match(ui.controls(parent),/research\/meshPlan/)
 assert.doesNotMatch(ui.controls(parent),/research\/launch/)
 for(const change of [{diagnosis:{action:'review'}},{readonly:true},{refinement:true}]){
    assert.doesNotMatch(ui.controls({...parent,...change}),/meshPlan/)
 }
 const child={...parent,refinement:true,status:'solver',route:{tool:'copper-flow',label:'LBM'}}
 assert.match(ui.controls(child),/确认运行 64³/)
 assert.doesNotMatch(ui.controls({...child,status:'ready'}),/research\/launch/)
 assert.match(ui.controls({...parent,followups:[{study:'f'.repeat(32),status:'review'}]}),/查看加密研究/)
 const view=require('../web/investigation.js')
 const html=view.report({...child,cell:{axis:'y',pitch_mm:2,ratio:.1},match:{},hydraulics:{layers:{}}})
 assert.match(html,/12000/)
 assert.doesNotMatch(html,/6000/)
})
test('a contrast requires verified heat data and only a named proposal may be confirmed',()=>{
 const heat={investigation:'heat',status:'blocked',audit:{ok:true},window:{required_kwh:80}}
 assert.match(ui.controls(heat),/research\/explore/)
 assert.doesNotMatch(ui.controls({...heat,audit:{ok:false}}),/research\/explore/)
 const s={status:'solver',investigation:'contrast',campaign:{selected:'area'},options:[
   {id:'area',label:'增加迎热面积'},{id:'htc',label:'增强热端换热'}],route:{label:'增加迎热面积',tool:'pcm-transient'}}
 const actions=ui.controls(s)
 assert.match(actions,/research\/switch:htc/)
 assert.match(actions,/research\/launch/)
 assert.doesNotMatch(actions,/research\/auto/)
 assert.doesNotMatch(ui.controls({...s,status:'tested'}),/research\/launch/)
})
test('contrast report separates predicted and tested results and material costs',()=>{
 const view=require('../web/exploration.js')
 const changes={copper_change_pct:10,pcm_change_pct:10}
 const data={factor:'area',label:'增加迎热面积',condition:'50 → 55 m²',predicted_kwh:77.43,
   gain_kwh:4.08,changes,screen:[],reason:'<x>',hypothesis:'达到检验线？'}
 const s={status:'tested',explore:{objective:'diagnose'},campaign:{base:{},metric_label:'库存上限',baseline_kwh:73.35,
   target_kwh:76.677,required_kwh:80,tolerance_kwh:.4,candidates:[data],excluded:[],
   trials:[{...data,observed_kwh:77.45,supported:true,missing_kwh:2.55,conservative_kwh:69.8,upper_kwh:77.45}],
   bounds:{conservative_ceiling_kwh:72.79,needed_input_kwh:109.91,reason:'<untrusted>'}}}
 const html=view.report(s)
 for(const re of [/77.43/,/77.45/,/10%/,/109.91/,/2.55/,/COMSOL/])assert.match(html,re)
 assert.doesNotMatch(html,/<untrusted>|<x>|NaN|undefined/)
 s.investigation='contrast'
 assert.match(ui.controls(s),/research\/probe/)
 assert.doesNotMatch(ui.controls({...s,readonly:true}),/research\/probe/)
 s.campaign.supply_probe={threshold_kwh:80.4,recommended:'hours',
   hours:[{value:2.8,conservative_kwh:81.39,supply_kwh:140,input_kwh:113}],
   charge_kw:[{value:100,conservative_kwh:79.89,supply_kwh:200,input_kwh:111}]}
 const future=view.report(s)
 for(const re of [/2.8 h/,/100 kW/,/81.39/,/79.89/,/140.00/,/113.00/,/原供需/])assert.match(future,re)
 assert.doesNotMatch(ui.controls(s),/research\/probe|research\/launch/)
 delete s.campaign.supply_probe
 s.campaign.trials[0].discrepancy_kwh=4
 s.campaign.trials[0].supported=null
 const flagged=view.report(s)
 assert.match(flagged,/预测偏差过大/)
 assert.doesNotMatch(flagged,/达到对照判据|未达对照判据/)
})

test('solver launch requires its own explicit control and cannot use auto or model',()=>{
 const choice={investigation:'flow',status:'solver',route:{tool:'copper-flow',label:'LBM'}}
 const prompt=ui.controls(choice)
 assert.match(prompt,/research\/launch/)
 assert.match(ui.controls({...choice,chain:true,budget:2,used:0}),/假设压降/)
 assert.doesNotMatch(prompt,/假设压降/)
 assert.doesNotMatch(prompt,/research\/auto|research\/advise/)
 assert.doesNotMatch(ui.controls({...choice,status:'running'}),/research\/launch/)
 assert.doesNotMatch(ui.controls({...choice,readonly:true}),/research\/launch/)
})
test('only a reviewed system candidate can enter the COMSOL form',()=>{
 const study={kind:'storage',status:'conditional',replay:{feasible:true}}
 assert.match(ui.controls(study),/research\/thermal/)
 for(const s of [{...study,investigation:'heat'},{...study,readonly:true},{...study,status:'met'}]){
   assert.doesNotMatch(ui.controls(s),/research\/thermal/)
 }
})
test('physical audit distinguishes charged inventory and inlet heat and escapes sample names',()=>{
 const view=require('../web/investigation.js')
 const s={window:{index:1,name:'A',hours:2,required_kwh:80,upper_kwh:80,fraction:.4,utilization:.79},
   audit:{ok:true,metrics:{input_kwh:91.69,upper_kwh:73.35,conservative_kwh:66.12,rows:[],gap_kwh:6.65}},
   route:{tool:'pcm-transient',inputs:{charge_kw:50}},thermal:{htc:1000,pcm_cp:2000},
   impact:{first_gap:4,missing_kwh:6.65,rows:[{period:4,inventory:0,missing:6.65}]}}
 const html=view.report(s)
 assert.match(html,/91.69/)
 assert.match(html,/73.35/)
 assert.match(html,/66.12/)
 assert.match(html,/第 4 时段出现缺热/)
 const resolved=view.report({...s,impact:{first_gap:null,missing_kwh:0,rows:[]},
   next_test:{action:'measure_release',minimum_kwh:76,conservative_gap_kwh:9.88,binding_period:2,reason:'补测整件放热量'}})
 assert.match(resolved,/9.88 kWh/)
 assert.match(resolved,/补测整件放热量/)
 assert.doesNotMatch(resolved,/余热有机会补足/)
 assert.match(view.report({followups:[{study:'f'.repeat(32),summary:'缺热'}]}),/查看最新复核/)
 const match={speed:.05,records:{},min_k:{k2:1e-10}}
 const panel=view.report({match,hydraulics:{layers:{k1:{sample:'<X>',direction:'x'},k2:{sample:'B',direction:'x'}}}})
 assert.doesNotMatch(panel,/<X>/)
 assert.match(panel,/&lt;X&gt;/)
 const missing=view.report({match,hydraulics:{layers:{}},next_test:{action:'measure_plate',
   min_keq_m2:3.3333e-10,max_plate_kpa:6,porous_budget_kpa:3,inlet_c:25,flow_l_min:6,reason:'<test>'}})
 assert.match(missing,/6 kPa/)
 assert.match(missing,/3.3333e-10 m²/)
 assert.doesNotMatch(missing,/<test>/)
})

global.esc=value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
global.btn=(action,label)=>`<button data-act="${action}">${label}</button>`
const ready={status:'ready',options:[
  {id:'challenge',label:'检查下限',reason:'检查容量余量'},
  {id:'nominal',label:'核对名义时序'},
  {id:'pause',label:'暂停'}
]}
const baseline={fraction:.5,utilization:.8,capacity_kwh:80.88889,power_kw:60,candidate:true,min_utilization:.791208791}
const challenge={...baseline,utilization:.79,capacity_kwh:79.877778,candidate:false,fraction_range:[.3,.488396624]}
const approval={status:'approval',proposed:.4,facts:{baseline,challenge},lower:.79,options:[{id:'adjust',label:'调层厚'}]}

test('only ready plans offer automatic progress, approval stays explicit even with advice',()=>{
 const main=ui.controls(ready)
 assert.match(main,/research\/auto/)
 assert.match(main,/research\/choose:nominal/)
 assert.match(main,/发送摘要给 Codex/)
 const step=ui.controls({...approval,advice:{choice:'adjust',reason:'容量不足',hypothesis:'补足缺口'}})
 assert.match(step,/value="40"/)
 assert.match(step,/research\/approve/)
 assert.doesNotMatch(step,/research\/(auto|step|choose:adjust)/)
 assert.match(ui.controls({status:'budget',budget:2}),/增至 4 步/)
 assert.match(ui.controls({status:'paused'}),/恢复研究/)
 for(const state of [{...approval,readonly:true},{status:'conditional'},{status:'review'},{status:'stopped'}]){
   assert.doesNotMatch(ui.controls(state),/<button/)
 }
})
test('displayed range stays inside the valid bounds and never suggests a rounded infeasible upper limit',()=>{
 const html=ui.approval(approval)
 assert.match(html,/30% 至 48.8396%/)
 assert.doesNotMatch(html,/48.84%/)
})
test('metrics follow calculation order and mark an audited negative result as insufficient',()=>{
 const html=ui.facts(approval)
 assert.match(html,/原分层板[\s\S]*80.889[\s\S]*通过[\s\S]*下限对照[\s\S]*79.878[\s\S]*不足/)
 assert.match(html,/79.121%/)
 const plot=ui.plot({rows:[80,20,60,0].map(n=>[0,0,0,0,0,n,99])})
 assert.match(plot,/第 4 段 · 0 kWh/)
 assert.doesNotMatch(plot,/99 kWh|NaN|Infinity/)
 assert.equal(plot.match(/<rect /g).length,4)
})
test('decision record keeps alternatives, provenance and escapes untrusted strings',()=>{
 const attack='<b onclick=bad()>x</b>'
 const html=ui.events({events:[{label:'已复用',reason:attack,observation:attack,run:'a'.repeat(32),
  reused:true,alternatives:ready.options,choice:'nominal'}],inputs:{source:attack},goal:'复核'})
 assert.match(html,/复用记录/)
 assert.ok(html.includes('/?run='+'a'.repeat(32)))
 assert.match(html,/noopener/)
 assert.match(html,/建议　核对名义时序/)
 assert.match(html,/&lt;b onclick/)
 assert.doesNotMatch(html,/<b onclick/)
 const advice=ui.controls({...ready,advice:{choice:'nominal',reason:attack,hypothesis:attack}})
 assert.doesNotMatch(advice,/<b onclick/)
 assert.match(advice,/采纳并执行此步/)
})
