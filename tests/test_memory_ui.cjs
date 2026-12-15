const {test}=require('node:test')
const assert=require('node:assert/strict')
const {report}=require('../web/memory.js')

const exact={scope:'project',project:'a'.repeat(32),run:'b'.repeat(32),revision:3,digest:'private'}
const route={tool:'copper-flow',reuse:exact.run,memory:{exact,near:[]}}
const audit={ok:true,usable:true,metrics:{axis:'x',sample_eligible:false,permeability_m2:1e-10}}
const metrics={assumed_layers:['k1','k2'],ideal_k_m2:1e-10,min_k_m2:1.42857142857e-10,
  axis:'x',plate:13,margin:-3,sample_eligible:false}
const component={tool:'foam-pressure',run:'c'.repeat(32),audit:{ok:true,usable:true,sample_eligible:false,metrics}}

test('ordinary plans add no memory panel',()=>{
  for(const s of [{},{route:{}},{route:{tool:'foam-pressure'},chain:true},{chain:true,audit}])
    assert.equal(report(s),'')
})

test('historical results are linked and audited separately from source validation',()=>{
  const pending=report({route,status:'ready'})
  for(const r of [/跨项目/,/aaaaaaaa/,/v3/,/同工况/,/原始数据待重审/,/target="_blank"/,/rel="noopener noreferrer"/])
    assert.match(pending,r)
  assert.ok(pending.includes('href="/?run='+exact.run+'"'))
  assert.doesNotMatch(pending,/private|已重审|NaN|undefined/)
  assert.match(report({route,audit}),/原始数据已重审/)
  assert.match(report({route,audit:{ok:false}}),/重审未通过/)
  for(const [scope,label] of [['revision',/跨版本/],['local',/本版/]]){
    const r={...route,tool:'pcm-transient',memory:{exact:{...exact,scope}}}
    assert.match(report({route:r}),label)
    assert.doesNotMatch(report({route:r,chain:true}),/冷板/)
  }
})

test('near runs explain exclusions, links require exact hexadecimal IDs, untrusted text is escaped',()=>{
  const attack='<img src=x onerror=alert(1)>'
  const near=[{...exact,scope:'revision',reason:'周期边长不同。'},
    {...exact,run:exact.run+attack,project:attack,revision:attack,reason:attack},
    {...exact,run:'javascript:alert(1)',reason:'网格不同。'}]
  const html=report({route:{tool:'copper-flow',memory:{exact:null,near}},status:'solver'})
  assert.match(html,/未找到同工况/)
  assert.match(html,/<details>.+周期边长不同。/s)
  assert.match(html,/&lt;img/)
  assert.doesNotMatch(html,/<img|javascript:|private|undefined/)
  assert.equal((html.match(/<a /g)||[]).length,1)
})

test('requested chain honors numerical rejection, route and missing-layer directions',()=>{
  const s={route,chain:true,audit,match:{missing:['k2']},hydraulics:{layers:{k2:{direction:'X'}}}}
  assert.match(report(s),/理想.*压降/)
  assert.match(report({...s,chain:false}),/未启用/)
  assert.match(report({...s,audit:{...audit,usable:false}}),/未采用|不可用/)
  assert.match(report({...s,hydraulics:{layers:{k2:{direction:'z'}}}}),/流向/)
  const skipped=report({...s,chain_skip:'<img> 证据已更新'})
  assert.match(skipped,/&lt;img&gt; 证据已更新/)
  assert.doesNotMatch(skipped,/<img>|可用理想 K/)
})

test('ideal K comparison shows signed margin and layer scope, keeps sample limits explicit',()=>{
  const html=report({route,audit,chain:true,component})
  for(const r of [/两层/,/理想 K/,/所需下限/,/1e-10 m²/,/1.4286e-10 m²/,/13 kPa/,/-3 kPa/,/实物/])
    assert.match(html,r)
  assert.ok(html.includes('href="/?run='+component.run+'"'))
  assert.doesNotMatch(html,/已达标|批准|NaN|Infinity|undefined/)
  const single={...metrics,assumed_layers:['k2'],min_k_m2:1e-10,margin:0}
  const result=report({component:{...component,audit:{...component.audit,metrics:single}}})
  assert.match(result,/第 2 层/)
  assert.match(result,/0 kPa/)
})

test('failed or inconsistent component never renders hydraulic values as a result',()=>{
  for(const patch of [{ok:false},{usable:false},{ok:'false'},{metrics:{...metrics,assumed_layers:['k1','k1']}},
    {metrics:{...metrics,ideal_k_m2:Infinity}},
    {metrics:{...metrics,sample_eligible:true}},{metrics:{...metrics,min_k_m2:0}}]){
    const html=report({component:{...component,audit:{...component.audit,...patch}}})
    assert.doesNotMatch(html,/13 kPa|NaN|Infinity|undefined/)
    assert.match(html,/复核|审查/)
  }
})
