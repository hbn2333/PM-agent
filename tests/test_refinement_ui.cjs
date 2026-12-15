const {test}=require('node:test')
const assert=require('node:assert/strict')
const {report}=require('../web/refinement.js')

// Synthetic geometry and solve costs only.
const grids=[
  {size:24,porosity:.941,k_m2:6e-8,steps:1200},
  {size:32,porosity:.96,k_m2:7.7e-8,steps:1900},
  {size:48,porosity:.95,k_m2:7e-8,steps:3600}
]
const cost={size:64,drives:3,max_steps:12000,estimated_steps:6400,estimated_seconds:151,
  timeout_seconds:720,cell_updates:5033164800}
const diagnosis={action:'refine',reason:'网格变化仍明显。',next:'先核对更细的体素。',grids,
  mesh_delta:.1,solid_delta:.25,max_drift:3.2e-7,cost}
const parent={investigation:'flow',diagnosis}
const child={...parent,refinement:true,status:'solver',route:{}}

test('the panel belongs only to diagnosed flow studies',()=>{
 for(const s of [{},{investigation:'flow'},{...parent,investigation:'heat'}]) assert.equal(report(s),'')
})

test('shows K on a common scale with labelled geometry, time and space checks',()=>{
 const html=report(parent)
 for(const text of ['24³','32³','48³','孔隙率','94.10%','K','m²','7.700e-8','3600',
   '10.00%','5%','+25.00%','3.2e-7','网格变化仍明显。','先核对更细的体素。','仅供诊断'])
   assert.ok(html.includes(text),text)
 assert.match(html,/<table .*aria-label=/)
 assert.match(html,/width:100%/)
 assert.doesNotMatch(html,/<button|data-act|undefined|NaN/)
})

test('cost separates per-drive steps from the three-drive total and can omit clock estimates',()=>{
 const html=report(child)
 for(const pattern of [/64³/,/3 次驱动/,/每次.*6400 步/,/12000 步/,/合计.*151 秒/,/720 秒/,/格点更新/])
   assert.match(html,pattern)
 const noTime=report({...parent,diagnosis:{...diagnosis,cost:{...cost,estimated_seconds:null}}})
 assert.doesNotMatch(noTime,/null|合计约 0 秒|NaN/)
 assert.match(noTime,/耗时待估/)
 const reused=report({...child,route:{reuse:'secret-id'}})
 assert.match(reused,/复用.*无需启动/)
 assert.doesNotMatch(reused,/151 秒|secret-id/)
})

test('local timing feedback distinguishes a forecast from actual solver seconds',()=>{
 const forecast={...cost,basis_run:'d'.repeat(32)}
 const calibrated=report({...child,diagnosis:{...diagnosis,cost:forecast}})
 assert.match(calibrated,/64³ 实测/)
 const complete=report({...child,status:'waiting',audit:{ok:true,metrics:{grids}},forecast,
   diagnosis:{action:'finish'},timing:{seconds:77.6,steps:[5700,5700,5700]}})
 assert.match(complete,/实际求解 77.6 秒/)
 assert.match(complete,/预计 151 秒/)
 assert.doesNotMatch(complete,/建议加密/)
})

test('the completed refinement uses the audited fine pair and drops the proposed launch cost',()=>{
 const metrics={grids:[grids[2],{size:64,porosity:.952,k_m2:6.8e-8,steps:6300}],
   mesh_delta:Math.abs(7/6.8-1),max_drift:2.5e-7}
 const html=report({...child,status:'waiting',audit:{ok:true,metrics}})
 for(const text of ['48³','64³','2.94%','-4.00%','2.5e-7','6300']) assert.ok(html.includes(text),text)
 assert.doesNotMatch(html,/24³|10.00%|25.00%|网格变化仍明显|先核对更细|151 秒|建议加密/)
 const cached=report({...child,status:'waiting',route:{reuse:'private-id'},audit:{ok:true,metrics},
   diagnosis:{action:'finish',reason:'已核对四档网格。'}})
 assert.match(cached,/复用.*无需启动/)
 assert.doesNotMatch(cached,/private-id|151 秒|建议加密/)
})

test('withdrawn or stopped refinement cannot suggest launching a superseded plan',()=>{
 for(const status of ['waiting','stopped']){
   const html=report({...child,status,route:null})
   assert.doesNotMatch(html,/151 秒|建议加密|先核对更细/)
 }
})

test('failed reviews never present old data as new, terminal actions never show launch costs',()=>{
 const html=report({...child,status:'review',audit:{ok:false,reason:'暂未通过。',metrics:{}}})
 assert.match(html,/暂未通过/)
 assert.doesNotMatch(html,/7.700e-8|151 秒|建议加密/)
 for(const action of ['review','finish','stop']){
   const view=report({...parent,diagnosis:{...diagnosis,action}})
   assert.doesNotMatch(view,/151 秒|建议加密/)
 }
})

test('invalid and missing values stay inert, including text and CSS injection',()=>{
 const attack='"><img src=x onerror="bad">'
 const html=report({investigation:'flow',diagnosis:{action:'refine',reason:attack,next:attack,
   grids:[null,{size:32,porosity:NaN,k_m2:attack,steps:attack},{size:attack,k_m2:Infinity}],
   cost:{size:attack,estimated_seconds:Infinity,cell_updates:attack},max_drift:null}})
 assert.match(html,/&lt;img/)
 assert.doesNotMatch(html,/<img|Infinity|NaN|undefined|null|width:.*img|0\.00%/)
 assert.doesNotThrow(()=>report({investigation:'flow',diagnosis:{action:'review'}}))
})
