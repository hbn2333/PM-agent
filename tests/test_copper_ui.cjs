const test = require('node:test')
const assert = require('node:assert/strict')
const ui = require('../web/copper.js')
global.esc = s => String(s).replace(/[&<>"']/g, c => '&#'+c.charCodeAt(0)+';')

const defaults={area:50,thickness:50,fraction:.5,eps_a:.85,eps_b:.97,k_a:15,k_b:5,
  density:800,latent:200,utilization:.8,delta:8,source:'演示假设，填充态参数未经实测'}
const item={spec:{kind:'storage'},result:{status:'insufficient',requirements:[
  {name:'可用容量',value:'80 kWh'},{name:'充热峰值',value:'50 kW'},{name:'放热峰值',value:'30 kW'},
  {name:'忽略其余',value:'<img>'}
]}}

test('系统已有方案或存在缺热时停止，不要求材料参数',()=>{
  for (const status of ['feasible','infeasible']) {
    const html=ui.form({result:{...item.result,status,summary:'<img>站级原因',next:'后续安排'}})
    assert.match(html,/站级原因/)
    assert.match(html,/后续安排/)
    assert.doesNotMatch(html,/<input|<img|<select|<textarea|演示假设/)
  }
  assert.doesNotMatch(ui.form({spec:{kind:'cooling'},result:item.result}),/<input/)
})
test('假设值均可反填，允许留空，滑块不随表单提交',()=>{
  const html=ui.form(item)
  const fields=[...html.matchAll(/<input [^>]+>/g)].map(m=>m[0]).filter(s=>s.includes('name="'))
  const values=fields.map(s=>{
    const name=s.match(/name="([^"]+)"/)[1], value=s.match(/value="([^"]*)"/)[1]
    return [name,name==='source'?value:Number(value)]
  })
  assert.equal(fields.length,12)
  assert.deepEqual(Object.fromEntries(values),defaults)
  assert.match(html,/80 kWh[\s\S]*50 kW[\s\S]*30 kW/)
  assert.match(html,/type="range"/)
  assert.match(html,/25 mm/)
  assert.doesNotMatch(html,/忽略其余|<img|style=|on\w+=|required|<form/)
})
test('按反填数据更新分层图，缺项不沿用默认值，区分零和缺测',()=>{
  const elements=Object.fromEntries(Object.entries({...defaults,fraction:.25,thickness:80,k_b:''})
    .map(([k,v])=>[k,{value:String(v),setCustomValidity(msg){this.message=msg}}]))
  const el={labForm:{elements},cuSketch:{},cuMissing:{},cuSlider:{},cuStrip:{}}
  global.$=key=>el[key]
  ui.setup(item)
  assert.match(el.cuSketch.innerHTML,/20 mm[\s\S]*60 mm/)
  assert.match(el.cuMissing.textContent,/B 层/)
  el.cuSlider.value='0.75'
  el.cuSlider.oninput()
  assert.equal(Number(elements.fraction.value),.75)
  assert.match(el.cuSketch.innerHTML,/60 mm[\s\S]*20 mm/)
  elements.fraction.value=''
  elements.fraction.oninput()
  assert.doesNotMatch(el.cuSketch.innerHTML,/60 mm|25 mm|NaN/)
  assert.match(el.cuMissing.textContent,/占比/)
  elements.fraction.value='0'
  elements.fraction.oninput()
  assert.ok(elements.fraction.message)
  delete global.$
})
const result={targets:{capacity_kwh:80,charge_kw:50,discharge_kw:30,peak_kw:50},
  cases:{
    uniform_a:{capacity_kwh:75.555,power_kw:120,candidate:false},
    uniform_b:{capacity_kwh:86.22,power_kw:40,candidate:false},
    layered:{capacity_kwh:80.8888888,power_kw:60,fraction:.5,candidate:true}
  },fraction_range:[.3,7/12]}
test('容量和导热分开标出目标与余量，同步显示可选占比',()=>{
  const html=ui.report(result)
  for(const token of ['80 kWh','50 kW','80.89','+0.89','+10','−10','30%','58.33%','50%'])assert.ok(html.includes(token),token)
  assert.doesNotMatch(html,/style=|on\w+=|NaN|undefined|Infinity|<table/)
  assert.match(ui.report({...result,fraction_range:null}),/没有|无法/)
  assert.match(ui.report({...result,fraction_range:[0,0]}),/仅均匀 B/)
  assert.match(ui.report({...result,fraction_range:[1,1]}),/仅均匀 A/)
})
test('缺项或无结果时不生成误导的达标图',()=>{
  assert.equal(ui.report({cases:{}}),'')
  const missing=ui.report({missing:['eps_b','source','<img>'],cases:{}})
  assert.match(missing,/B 层孔隙率/)
  assert.match(missing,/来源/)
  assert.doesNotMatch(missing,/<img|<svg/)
  const exact=structuredClone(result)
  Object.assign(exact.cases.layered,{capacity_kwh:80,capacity_margin_kwh:-1e-15,candidate:false})
  assert.match(ui.report(exact),/−1e-15/)
})
