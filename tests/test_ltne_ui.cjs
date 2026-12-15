const {test}=require('node:test')
const assert=require('node:assert/strict')
const {report}=require('../web/ltne.js')

const inputs={power:2000,probe_power:200,limit:65,inlet:25,flow:.0001,pulse:.5,ratios:[.08,.1],g_values:[50000,200000]}
const plan={question:'热非平衡会改变两组的排序吗？',controls:'固定流量与接触边界。',
 criterion:'比较持续集中加热的温限负载。',scope:'理想骨架的两温度模型。',inputs}
const baseline=[{ratio:.08,steady_c:35,pulse_c:28.6,limit_w:800},{ratio:.1,steady_c:33,pulse_c:28.1,limit_w:1000}]
const rows=[
 {g:50000,arms:[{ratio:.08,steady_c:41,pulse_c:30.2,delta_steady_k:8.2,delta_pulse_k:3.42,limit_w:500},
   {ratio:.1,steady_c:45,pulse_c:31.1,delta_steady_k:9.3,delta_pulse_k:4.12,limit_w:400}]},
 {g:200000,arms:[{ratio:.08,steady_c:37.8,pulse_c:29.1,delta_steady_k:5.2,delta_pulse_k:2.14,limit_w:625},
   {ratio:.1,steady_c:35,pulse_c:28.7,delta_steady_k:3.3,delta_pulse_k:1.21,limit_w:800}]}]
const revisions=[{label:'稳态排序',verdict:'有条件成立',reason:'低换热系数下顺序改变。'}]
const scenarios=[{power:450,label:'降载场景',decision:'继续测量',reason:'不同假设下判断不同。'},
 {power:1500,label:'持续负载',decision:'停止细化',reason:'所有模型均超出温限。'}]
const result={audit:{ok:true,detail:'各档收支闭合。'},rows,baseline,revisions,decision:'停止当前分支。',
 next:'先重新分配负载。',scope:'尚未获得实物证据。',scenarios}
const show=ltne=>report({investigation:'ltne',ltne})
const widths=html=>[...html.matchAll(/class="lnBar" style="width:([\d.]+)%"/g)].map(m=>+m[1])

test('LTNE-only plan distinguishes imposed power from design power and identifies assumed parameters',()=>{
 for(const s of [null,{}, {investigation:'conjugate',ltne:{plan}},{investigation:'ltne'}])assert.equal(report(s),'')
 const html=show({plan})
 for(const term of [plan.question,plan.controls,plan.criterion,plan.scope,'设计功率','2000 W','直接求解','200 W',
   '65 ℃','25 ℃','6 L/min','0.5 s','0.08','0.10','50000','200000','假设','W/(m³·K)'])assert.ok(html.includes(term),term)
 assert.doesNotMatch(html,/审查通过|<button|data-act|href=|NaN|undefined|lnBar/)
})
test('only screened evidence leads to decisions, revisions and reusable power scenarios',()=>{
 const html=show({plan,result})
 for(const term of ['审查通过','模型筛查',result.audit.detail,result.scope,result.decision,result.next,
  '450 W','1500 W',...scenarios.flatMap(s=>[s.label,s.reason,s.decision]),...Object.values(revisions[0])])
   assert.ok(html.includes(term),term)
 assert.ok(html.indexOf(result.decision)<html.indexOf('lnBar'))
 assert.ok(html.indexOf(result.next)<html.indexOf('lnBar'))
 assert.doesNotMatch(html,/<button|data-act|href=|额外验证/)
})
test('common limits use a zero origin and show the direction for each paired model',()=>{
 const frozen=JSON.stringify(result)
 const html=show({plan,result})
 for(const v of ['持续集中加热','LTE','LTNE','B − A','+200 W','-100 W','+175 W','A 更高','B 更高',
   '1000 W','625 W','500 W','400 W','50000','200000'])assert.ok(html.includes(v),v)
 assert.deepEqual(widths(html),[80,100,50,40,62.5,80])
 const swapped=show({plan,result:{...result,rows:[{...rows[0],arms:rows[0].arms.slice().reverse()}]}})
 assert.deepEqual(widths(swapped),[80,100,50,40])
 assert.ok(swapped.includes('-100 W'))
 assert.equal(JSON.stringify(result),frozen)
 const tied=show({plan,result:{...result,baseline:baseline.map(m=>({...m,limit_w:700})),rows:[]}})
 assert.match(tied,/相同/)
 assert.doesNotMatch(tied,/A 更高|B 更高/)
})
test('two-phase temperature gaps are separate from the directly computed temperatures',()=>{
 const html=show({plan,result})
 for(const v of ['200 W 直接求解','两相温差','稳态','脉冲','℃','K','35','33','28.6','28.1','41','30.2','8.2',
  '3.42','45','31.1','9.3','4.12','37.8','29.1','5.2','2.14','28.7','3.3','1.21'])
   assert.ok(html.includes(v),v)
 assert.doesNotMatch(html,/外推温度|设计功率下的温度/)
})
test('an independent validation does not inherit main-case power or flow',()=>{
 const challenge={label:'改变流量后的对照',scope:'新的验证边界。',next:'测量新工况。',
   decision:'保留该分支。',baseline,rows:[rows[0]],inputs:{power:600,flow:.00005,probe_power:150,limit:60}}
 const html=show({plan,result:{...result,challenge}})
 const panel=html.slice(html.indexOf('额外验证'))
 for(const v of [challenge.label,challenge.scope,challenge.next,challenge.decision,'600 W','3 L/min','150 W','60 ℃'])
   assert.ok(panel.includes(v),v)
 assert.deepEqual(widths(panel),[80,100,50,40])
 assert.doesNotMatch(panel,/2000 W|200 W 直接求解|6 L\/min/)
 const minimal=show({plan,result:{...result,challenge:{...challenge,inputs:undefined}}})
 assert.doesNotMatch(minimal.slice(minimal.indexOf('额外验证')),/2000 W|200 W 直接求解|6 L\/min/)
})
test('rejected or absent audits cannot expose conclusions, extra validation or temperature data',()=>{
 for(const audit of [null,{}, {ok:1},{ok:'true'},{ok:false,detail:'未通过热量核对。'}]){
   const html=show({plan,result:{...result,audit,challenge:{...result,label:'额外负载'}}})
   assert.doesNotMatch(html,/审查通过|lnBar|额外负载|3\.42|有条件成立|降载场景|停止当前分支/)
   assert.ok(html.includes(plan.criterion))
   if(audit?.ok===false)for(const term of ['审查未通过',audit.detail,result.next])assert.ok(html.includes(term),term)
 }
})
test('defensive rendering escapes claims and excludes malformed numbers from every scale',()=>{
 const x='</summary><img src=x onerror="bad()">&'
 const baseline=[null,{ratio:x,steady_c:Infinity,pulse_c:x,limit_w:x}]
 const html=show({plan:{question:x,controls:x,criterion:x,scope:x,inputs:{power:x,flow:x,ratios:[x],g_values:[x]}},
   result:{audit:{ok:true,detail:x},decision:x,next:x,scope:x,baseline,revisions:[null,{label:x,verdict:x,reason:x}],
     scenarios:[null,{power:x,decision:x,label:x,reason:x}],rows:[null,{g:x,arms:[{ratio:x,limit_w:NaN},{limit_w:-5}]}],
     challenge:{label:x,next:x,decision:x,scope:x,baseline}}})
 assert.ok((html.match(/&lt;img/g)||[]).length>=16)
 assert.doesNotMatch(html,/<img|NaN|Infinity|undefined|lnBar|width:.*img|\[object Object\]/)
 for(const data of [{},{plan:null},{plan:{inputs:[]},result:{audit:{ok:true},baseline:{},rows:'x',scenarios:1}}])
    assert.doesNotThrow(()=>show(data))
})
