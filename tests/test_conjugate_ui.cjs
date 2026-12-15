const {test}=require('node:test')
const assert=require('node:assert/strict')
const {report}=require('../web/conjugate.js')

const inputs={power:1800,inlet:23,flow:.0001,side:.1,face:.001,depth:.008,fraction:.5,pulse:.25,old_h:20000}
const plan={question:'等效边界能迁移到集中加热吗？',controls:'固定总功率与流量。',
 scope:'理想骨架的数值对照。',criterion:'用集中工况的温升误差检验。',inputs}
const calibration=[
 {ratio:.08,h:11050,uniform_mean_c:38.6,uniform_peak_c:42.1,spot_c:63,predicted_c:68,
  error_pct:12.5,outlet_c:27.4,dp_pa:15.2},
 {ratio:.10,h:12340,uniform_mean_c:37.6,uniform_peak_c:41.2,spot_c:55,predicted_c:53,
  error_pct:-6.25,outlet_c:27.2,dp_pa:18.7}]
const deltas=[
 {label:'原边界',uniform:0,spot:2,pulse:-.25},
 {label:'共同系数',uniform:0,spot:4,pulse:.00123},
 {label:'分组反演',uniform:1.0,spot:15,pulse:-1.5},
 {label:'COMSOL',uniform:.9,spot:8,pulse:null}]
const revisions=[{label:'标量换热边界',verdict:'暂不采纳',reason:'温升偏差偏大。'},
 {label:'热点温差方向',verdict:'模型内一致',reason:'集中工况符号相同。'}]
const result={audit:{ok:true,detail:'能量收支核对通过。'},calibration,deltas,revisions,
 next:'比较面内温度场。',scope:'只比较两种模型，未完成实物验证。'}
const show=coupled=>report({investigation:'conjugate',coupled})

test('plan only renders for a coupled study and preserves the physical dimensions',()=>{
 for(const s of [null,{}, {investigation:'thermal_trial',coupled:{plan}},{investigation:'conjugate'}])
   assert.equal(report(s),'')
 const html=show({plan})
 for(const term of [plan.question,plan.controls,plan.scope,plan.criterion,'1800 W','23 ℃','6 L/min',
 '100 mm','1 mm','8 mm','50%','0.25 s','20000 W/(m²·K)'])assert.ok(html.includes(term),term)
 assert.doesNotMatch(html,/审查通过|<button|data-act|href=|NaN|undefined/)
})
test('decisions and limitations lead the report, then signed temperature-rise errors against COMSOL',()=>{
 const html=show({plan,result})
 for(const term of ['审查通过',result.audit.detail,result.next,result.scope,plan.question,plan.criterion,
  ...revisions.flatMap(r=>Object.values(r)),'A','B','0.08','0.10','11050','12340','+12.5%','-6.25%',
  '均布','反演','温升','回算','38.6','42.1','63 ℃','68 ℃','27.4','15.2',
  '37.6','41.2','55 ℃','53 ℃','27.2','18.7','Pa','恒物性模型外推'])
   assert.ok(html.includes(term),term)
 for(const term of [result.next,result.scope,revisions[0].verdict])assert.ok(html.indexOf(term)<html.indexOf('+12.5%'),term)
 assert.doesNotMatch(html,/<button|data-act|href=|实物校准/)
 const bars=[...html.matchAll(/class="cgBar (cgPos|cgNeg)" style="width:([\d.]+)%"/g)]
 assert.deepEqual(bars.slice(0,2).map(m=>m.slice(1)),[['cgPos','50'],['cgNeg','25']])
})
test('the numerical load and the design load are distinguished beside absolute temperatures',()=>{
 const p={...plan,inputs:{...inputs,probe_power:180}}
 const html=show({plan:p,result})
 assert.match(html,/COMSOL 求解功率 180 W，设计功率 1800 W/)
 assert.ok(html.indexOf('恒物性模型外推')<html.indexOf('63 ℃'))
 assert.ok(show({plan:p}).includes('COMSOL 求解功率 180 W'))
 assert.doesNotMatch(show({plan,result}),/COMSOL 求解功率 —/)
})
test('direct COMSOL output is visible separately from design extrapolation',()=>{
 const p={...plan,inputs:{...inputs,probe_power:180}}
 const probe=[{ratio:.08,steady:37.6799,pulse:30.8,uniform:28.12},{ratio:.1,steady:34,pulse:29,uniform:28}]
 const main=show({plan:p,result,probe})
 for(const label of ['37.6799','30.8','180 W','未外推']) assert.ok(main.includes(label),label)
 assert.doesNotMatch(show({plan:p,result:{...result,audit:{ok:false}},probe}),/37\.6799/)
})
test('direct history shows both traces with paired instants and shutdown energy',()=>{
 const probe=[{curve:[[0,25],[.5,31]],stored_pct:98.3},{curve:[[0,25],[.5,30]],stored_pct:97.8}]
 const html=show({plan,result,probe})
 assert.equal((html.match(/<polyline/g)||[]).length,2)
 assert.match(html,/98.3%/)
 probe[0].curve[1][0]=.4
 assert.doesNotMatch(show({plan,result,probe}),/<polyline/)
})
test('stationary calibration does not imply accurate short pulse predictions',()=>{
 const p={...plan,inputs:{...inputs,probe_power:180}}
 const pulse_check={errors:[-87.32,-86.42],predicted:[25.83,25.7],within:false}
 const html=show({plan:p,result,pulse_check})
 assert.ok(html.includes('脉冲温升')&&html.includes('−87.32')||html.includes('-87.32'))
 assert.match(html,/不宜用于脉冲/)
 assert.doesNotMatch(show({plan:p,result:{...result,audit:{ok:false}},pulse_check}),/-87.32|不宜用于脉冲/)
})
test('all models share the same signed A minus B scale and unavailable pulses are not zero',()=>{
 const html=show({plan,result})
 for(const term of ['A − B','正值','负值','均布稳态','集中稳态','集中脉冲峰温',
  ...deltas.map(d=>d.label),'+0.9','+8','-0.25','+0.00123','-1.5'])assert.ok(html.includes(term),term)
 assert.match(html,/COMSOL<\/th>[^]*?未计算/)
 assert.equal((html.match(/未计算/g)||[]).length,1)
 const alternate=show({plan,result:{...result,calibration:[],deltas:[
    {label:'对照',uniform:-1,spot:4,pulse:2},{label:'参考',uniform:.5,spot:0,pulse:null}]}})
 const bars=[...alternate.matchAll(/class="cgBar (cgPos|cgNeg)" style="width:([\d.]+)%"/g)]
 assert.deepEqual(bars.map(m=>m.slice(1)),[['cgNeg','12.5'],['cgPos','50'],['cgPos','25'],['cgPos','6.25']])
 const zero=show({plan,result:{...result,calibration:[{...calibration[0],error_pct:0}],
   deltas:[{label:'相同',uniform:0,spot:0,pulse:0}]}})
 assert.match(zero,/0%/)
 assert.doesNotMatch(zero,/未计算|NaN|Infinity|class="cgBar /)
})
test('only a successful audit can expose measurements, bars or revised verdicts',()=>{
 for(const audit of [null,{}, {ok:1},{ok:'true'},{ok:false,detail:'流量不守恒。'}]){
   const html=show({plan,result:{...result,audit}})
   assert.doesNotMatch(html,/审查通过|11050|cgBar|12\.5%|暂不采纳|模型内一致/)
   assert.ok(html.includes(plan.criterion))
   if(audit?.ok===false){
     for(const term of ['审查未通过',audit.detail,result.next])assert.ok(html.includes(term),term)
   }
 }
})
test('free text is inert and malformed measurements cannot insert markup or break the scale',()=>{
 const x='</summary><img src=x onerror="bad()">&'
 const html=show({plan:{question:x,controls:x,scope:x,criterion:x,inputs:{power:x,flow:NaN,fraction:Infinity}},
  result:{audit:{ok:true,detail:x},next:x,scope:x,revisions:[null,{label:x,verdict:x,reason:x}],
  calibration:[null,{...calibration[1],ratio:x,spot_c:NaN,predicted_c:Infinity,error_pct:x}],
  deltas:[null,{label:x,uniform:x,spot:-Infinity,pulse:NaN}]}})
 assert.ok((html.match(/&lt;img/g)||[]).length>=10)
 assert.doesNotMatch(html,/<img|NaN|Infinity|undefined|class="cgBar |width:.*img|\[object Object\]/)
 for(const data of [{},{plan:null},{plan:{inputs:[]},result:{audit:{ok:true},calibration:'x',revisions:{},deltas:42}}])
    assert.doesNotThrow(()=>show(data))
})
