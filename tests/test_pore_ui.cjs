const assert = require('node:assert/strict')
const test = require('node:test')
const ui = require('../web/pore.js')
global.esc = value => String(value).replace(/[&<>"']/g, c => '&#' + c.charCodeAt(0) + ';')

test('Kelvin 表单只发七个指定输入并保留类型', () => {
  const html = ui.form()
  const fields = [...html.matchAll(/<select name="(\w+)">([\s\S]*?)<\/select>/g)]
  const values = fields.map(([,k,options])=> [k,ui.parse(k,options.match(/value="([^"]+)" selected/)[1])])
  assert.deepEqual(Object.fromEntries(values),{
    size:32,ratio:.08,pitch_mm:2,axis:'x',study:'mesh',max_steps:6000,reuse:true
  })
  assert.equal(ui.parse('reuse','false'),false)
  assert.equal(ui.parse('ratio','0.10'),.1)
  assert.match(html,/Kelvin/)
  assert.match(html,/未标定/)
  assert.doesNotMatch(html,/053|泡沫碳|CT|style=|<form|type="submit"/)
})

test('解包 ZYX 小端位图，三个切片方向均可定位，滑动无额外请求', async () => {
  const bytes=Buffer.alloc(24**3/8)
  const i=(7*24+5)*24+3
  bytes[i>>3]|=1<<(i&7)
  let calls=0
  const fields={size:'24',ratio:'0.08',pitch_mm:'2',axis:'x',study:'mesh'}
  const elements=Object.fromEntries(Object.entries(fields).map(([k,value])=>
    [k,{value,setCustomValidity(reason){this.reason=reason}}]))
  const el={labForm:{elements},poreDepth:{setAttribute(){}},porePixels:{setAttribute(k,v){this[k]=v}},
    poreCaption:{},porePreview:{},poreScope:{}}
  global.$=id=>el[id]
  global.api=async (key,payload)=>{
    calls++
    assert.equal(key,'pore-preview')
    assert.deepEqual(payload,{size:24,ratio:.08,pitch_mm:2,axis:elements.axis.value})
    return {...payload,bits:bytes.toString('base64'),eligible:true,connected:true,periodic_connected:true,
      fully_periodic_connected:true,spacing_um:83.333,porosity:.82,inlet_open:.81,outlet_open:.81,seam_open:.8}
  }
  await ui.setup()
  assert.match(el.porePreview.innerHTML,/82.00%/)
  assert.match(el.poreScope.textContent,/24.*32.*48/)
  for (const [axis,depth,start] of [['x',3,'M5 7'],['y',5,'M3 7'],['z',7,'M3 5']]) {
    if (axis!=='x') {
      elements.axis.value=axis
      await elements.axis.onchange()
    }
    el.poreDepth.value=depth
    el.poreDepth.oninput()
    assert.equal(el.porePixels.d,start+'h1v1H'+start.split(' ')[0].slice(1)+'Z')
    el.poreDepth.value=0
    el.poreDepth.oninput()
    assert.equal(el.porePixels.d,'')
  }
  assert.equal(calls,3)
  elements.study.value='ratios'
  elements.study.onchange()
  assert.match(el.poreScope.textContent,/0.06.*0.08.*0.10/)
  assert.equal(calls,3)
  let resolveSlow
  global.api=()=>new Promise(resolve=>{resolveSlow=resolve})
  const slow=elements.size.onchange()
  global.api=async (_,payload)=>({...payload,eligible:false,bits:bytes.toString('base64'),reason:'<script>不满足</script>'})
  elements.axis.value='x'
  await elements.axis.onchange()
  resolveSlow({eligible:true,porosity:.75})
  await slow
  assert.match(el.porePreview.innerHTML,/不满足/)
  assert.doesNotMatch(el.porePreview.innerHTML,/<script>|75.00%/)
  assert.equal(elements.study.reason,'')
  elements.study.value='single'
  elements.study.onchange()
  assert.match(elements.study.reason,/不满足/)
  delete global.$
  delete global.api
})

test('只展示有效的局部对角项，未得到结果的组保留原因', () => {
  const geo = {axis:'x', size:32}
  const html = ui.report({groups:[
    {geo, k_m2:1e-10, reused_from:'abc<id>'},
    {geo, k_m2:2e-10},
    {geo, k_m2:null, reason:'<script>未贯通</script>'},
    {geo, k_m2:NaN, reason:'缺少结果'}
  ]})
  assert.match(html,/未标定/)
  assert.match(html,/局部周期/)
  assert.match(html,/对角项/)
  assert.match(html,/m²/)
  assert.match(html,/未贯通/)
  assert.match(html,/缺少结果/)
  assert.match(html,/复用/)
  assert.match(html,/width="50%"/)
  assert.match(html,/width="100%"/)
  assert.doesNotMatch(html,/<script>|<id>|NaN|Infinity|style=|on\w+=/)
  assert.equal(ui.report({}),'')
  assert.doesNotMatch(ui.report({groups:[{geo,k_m2:null, reason:'尚未稳定'}]}),/<svg/)
})

test('进度保留当前组和阶段，支持复用停止按钮', () => {
  const html = ui.progress({current:{label:'<img> A 组', stage:'校验 <a>'}})
  assert.match(html,/A 组/)
  assert.match(html,/校验/)
  assert.match(html,/id="pilotStop"/)
  assert.match(html,/data-act="lab\/stop"/)
  assert.doesNotMatch(html,/<img>|<a>|style=|on\w+=/)
})
