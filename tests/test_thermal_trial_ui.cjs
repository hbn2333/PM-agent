const {test}=require('node:test')
const assert=require('node:assert/strict')
const {report}=require('../web/thermal-trial.js')

const conditions={power:470,inlet:22.5,flow:3.6,fraction:.25,pulse:8,side:.12,thickness:.006,
 h:600,cv_s:3400000,cv_f:4100000,k_s:392,k_f:.61}
const plan={rationale:'用反事实对照区分两种效应。',controls:'保持总功率相同。',scope:'仅适用于本组理想模型。',
 threshold_c:.05,conditions,hypotheses:[
   {id:'spread',claim:'骨架可横向导热。',prediction:'局部温差增大。',falsifier:'消除导热差异后仍成立。'},
   {id:'storage',claim:'热容主导脉冲响应。',prediction:'脉冲排序改变。',falsifier:'等热容后无变化。'}]}
const series=rows=>rows.map(([t_s,step_c,pulse_c])=>({t_s,step_c,pulse_c}))
const a={pulse_c:27.4,steady_c:29.1,series:series([[0,22,22],[2,24.5,23.7],[8,26,27.4],[16,28,25.1]])}
const b={pulse_c:26.9,steady_c:28.3,series:series([[0,22,22],[2,24,24.2],[8,25,26.9],[16,26,25.4]])}
const spot={id:'spot',label:'集中加热',a,b}
const cases=[{id:'uniform',label:'均匀加热',a:{pulse_c:24.6,steady_c:25.7},b:{pulse_c:24.7,steady_c:25.7}},
 spot,{id:'capacity',label:'固定热容',a:{pulse_c:27.55,steady_c:29.1},b},
 {id:'conductivity',label:'固定导热率',a,b:{pulse_c:27.3,steady_c:29.1}}]
const result={cases,media:[{ratio:.08,k_w_mk:6.75,cv:4070000,porosity:.954},{ratio:.10,k_w_mk:8.24,cv:4060000,porosity:.939}],
 audit:{ok:true,detail:'两组均通过残差复核。'},next:'测量接触热阻。',
 revisions:[{id:'storage',verdict:'暂缓判断',reason:'脉宽范围有限。',revision:'改用多个脉宽。'},
 {id:'spread',verdict:'与预期一致',reason:'等导热率时温差消失。',revision:'限制结论范围。'}]}
const show=trial=>report({investigation:'thermal_trial',trial})

test('only thermal trials render, a plan states controlled conditions and predictions before results',()=>{
 for(const s of [null,{}, {investigation:'thermal_trial'}, {investigation:'heat',trial:{plan}}])assert.equal(report(s),'')
 const html=show({plan})
 for(const v of [plan.rationale,plan.controls,plan.scope,'0.05','470 W','22.5 ℃','3.6 L/min','边长','25%','8 s',
 '120 mm','6 mm','600 W','392','0.61','3400000','4100000','J/(m³·K)',...plan.hypotheses.flatMap(h=>[h.claim,h.prediction,h.falsifier])])
   assert.ok(html.includes(v),v)
 assert.doesNotMatch(html,/<svg|审查通过|<button|data-act|href=/)
 assert.ok(show({plan:{...plan,conditions:{...conditions,face:.001}}}).includes('铜底板厚度 1 mm'))
})
test('passed audit, next decision, matched revisions, paired values and media are visible',()=>{
 const html=show({plan,result})
 for(const v of ['审查通过',result.audit.detail,result.next,'脉冲峰温','阶跃稳态','27.4','26.9','+0.5','+0.8',
  '24.6','24.7','-0.1','27.55','27.3','0.08','0.10','6.75','8.24','4070000','4060000','95.4%','93.9%',
  ...cases.map(c=>c.label),...result.revisions.flatMap(r=>[r.verdict,r.reason,r.revision])])assert.ok(html.includes(v),v)
 assert.ok(html.indexOf(result.next)<html.indexOf('<svg'))
 assert.match(html,/骨架可横向导热。[\s\S]*等导热率时温差消失。[\s\S]*热容主导脉冲响应。[\s\S]*脉宽范围有限。/)
})
test('spot graph uses paired signed A minus B on one scale, physical time and a zero reference',()=>{
 const html=show({plan,result})
 for(const label of ['A − B','正值','负值','阶跃','脉冲','时间','-0.5','-0.3','+2'])assert.ok(html.includes(label),label)
 assert.match(html,/A 杆径比 0\.08.*B 杆径比 0\.10/)
 assert.ok(html.includes('脉冲结束于 8 s'))
 assert.match(html,/<svg[^>]*role="img"/)
 const zero=Number(html.match(/<line class="ttZero"[^>]*y1="([\d.]+)"/)?.[1])
 const lines=[...html.matchAll(/<polyline [^>]*points="([^"]*)"/g)].map(match=>
   match[1].split(' ').map(pair=>pair.split(',').map(Number)))
 assert.equal(lines.length,2)
 const [step,pulse]=lines
 assert.equal(step.length,4)
 assert.equal(step[0][1],zero)
 assert.equal(pulse[0][1],zero)
 assert.equal(step[1][1]+pulse[1][1],2*zero)
 assert.ok(step[1][1]<zero && pulse[1][1]>zero && pulse[3][1]>zero)
 assert.equal((step[1][0]-step[0][0])/(step[3][0]-step[0][0]),2/16)
 const cutoff=Number(html.match(/<line class="ttOff" x1="([\d.]+)"/)?.[1])
 assert.equal(cutoff,step[2][0])
 assert.doesNotMatch(show({plan:{...plan,conditions:{pulse:50}},result}),/ttOff/)
 const flat=show({plan,result:{...result,cases:[{...spot,b:a}]}})
 assert.match(flat,/<svg/)
 assert.doesNotMatch(flat,/NaN|Infinity/)
})
test('resolve both signs before compressing the long steady tail, retaining all samples',()=>{
 const times=[0,.5,4.5,5,5.5,6.5,13,20,240]
 const y=[0,-.025,-.018,-.007,.003,.023,.08,.08,.08]
 const trial={...spot,a:{...a,series:series(times.map((t,i)=>[t,30+y[i],30]))},
      b:{...b,series:series(times.map(t=>[t,30,30]))}}
 const html=show({plan:{...plan,threshold_c:.01,conditions:{pulse:.5}},result:{...result,cases:[trial]}})
 assert.ok(html.includes('4.5 s')&&html.includes('6.5 s'))
 assert.ok(html.includes('20 s')&&html.includes('240</th>'))
 assert.match(html,/换向/)
 assert.doesNotMatch(show({plan:{...plan,threshold_c:.2},result:{...result,cases:[trial]}}),/换向/)
})
test('failed and incomplete audits cannot imply verified measurements or revised hypotheses',()=>{
 for(const audit of [{ok:false,detail:'能量核对失败。'},null,{}, {ok:'true'}]){
   const html=show({plan,result:{...result,audit}})
   assert.doesNotMatch(html,/<svg|审查通过|暂缓判断|与预期一致|27\.55|6\.75/)
   if(audit?.ok===false)for(const value of ['审查未通过',audit.detail,result.next])assert.ok(html.includes(value),value)
 }
})
test('time mismatches, malformed values and non-finite differences never draw misleading curves',()=>{
 for(const rows of [[],[{},{}],series([[0,22,22],[1,24,24],[8,25,25],[16,26,26]]),
     series([[0,22,22],[2,NaN,24],[8,25,25],[16,26,26]]),series([[0,22,22],[2,24,24],[8,25,25],[16,26,Infinity]])]){
   const html=show({plan,result:{...result,cases:[{...spot,b:{...b,series:rows}}]}})
   assert.doesNotMatch(html,/<svg|undefined|NaN|Infinity/)
   assert.match(html,/无法绘制/)
 }
})
test('free text is escaped throughout and cannot add controls, links or active SVG',()=>{
 const x='</summary><img src=x onerror="go()">&<button data-act="fake">'
 const html=show({plan:{rationale:x,controls:x,threshold_c:x,scope:x,conditions:{fraction:x},
  hypotheses:[null,{id:'spread',claim:x,prediction:x,falsifier:x}]},
  result:{audit:{ok:true,detail:x},next:x,cases:[null,{...spot,label:x}],media:[null,{ratio:x}],
   revisions:[null,{id:'spread',verdict:x,reason:x,revision:x}]}})
 assert.ok((html.match(/&lt;img/g)||[]).length>=12)
 assert.doesNotMatch(html,/<img|<button|undefined|NaN|Infinity|\[object Object\]/)
 for(const trial of [{},{plan:{}},{plan:{conditions:[]},result:{audit:{ok:true},media:{},revisions:{}}}])
    assert.doesNotThrow(()=>show(trial))
})
