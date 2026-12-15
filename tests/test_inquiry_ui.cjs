const {test}=require('node:test')
const assert=require('node:assert/strict')
global.esc=x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
global.btn=(action,label)=>`<button data-act="${action}">${label}</button>`
const research=require('../web/research.js')
const ui=require('../web/inquiry.js')
const campaign={metric_label:'保守库存',baseline_kwh:69.79,target_kwh:70.79,required_kwh:80,tolerance_kwh:.4,
  context:{question:'<img onerror=1>',inputs:{area:55,thickness:50},ranges:{aspect:[27.5,110],htc:[500,2000]},
    history:{audited:[{},{}],screened:[{}],failures:[],steady:[]},fixed_material:true},
  candidates:[],excluded:[],trials:[]}
const draft={investigation:'contrast',campaign,inquiry:{question:'<img onerror=1>',fixed_material:true},status:'draft'}
test('draft displays scoped model data, allows local entry and keeps launch separate',()=>{
  const html=ui.draft(draft)
  assert.match(html,/research\/generate/)
  assert.match(html,/research\/manual/)
  assert.match(html,/70.79/)
  assert.match(html,/&lt;img/)
  assert.doesNotMatch(html,/<img|research\/launch|research\/auto|undefined|NaN/)
  const manual=ui.manual(draft)
  assert.match(manual,/value="aspect"/)
  assert.doesNotMatch(manual,/value="area"|value="fraction"/)
})
test('open study can start from an audited control and does not hide existing supply probe',()=>{
  const heat={status:'blocked',investigation:'heat',audit:{ok:true}}
  assert.match(research.controls(heat),/research\/inquire/)
  const complete={...draft,status:'tested',audit:{ok:true},campaign:{...campaign,trials:[{supported:true,missing_kwh:2}]}}
  assert.match(research.controls(complete),/research\/probe/)
  assert.match(research.controls(complete),/research\/inquire/)
  assert.doesNotMatch(research.controls({...complete,readonly:true}),/research\/inquire/)
  assert.doesNotMatch(research.controls({...complete,status:'review'}),/research\/inquire/)
})
test('screened and rejected proposals are only text and cannot supply executable actions',()=>{
  const proposal={hypothesis:'<svg>伪造',mechanism:'<code>test',falsifier:'<b>abc',factor:'evidence',value:null}
  const html=ui.ideas({...draft,status:'waiting',campaign:{...campaign,author:'codex',
    excluded:[{label:'待补实验',reason:'缺少证据',proposal}]}})
  assert.match(html,/缺少证据/)
  assert.match(html,/&lt;svg/)
  assert.doesNotMatch(html,/<svg|<code>|research\/launch|undefined|NaN/)
})
test('pair separates the control from the matched arms and uses the winner for follow-up',()=>{
  const c={...campaign, pair:{aspect:'p1',htc:'p2',ua_w_k:110000},comparison:{winner:'aspect',gap_kwh:1.03},
    candidates:[{factor:'p1',inputs:{area:110,thickness:25,htc:1000}},{factor:'p2',inputs:{area:55,thickness:50,htc:2000}}],
    base:{inputs:{area:55,htc:1000}},metric:'conservative_kwh',required_kwh:80,
    bounds:{conservative_ceiling_kwh:72.79},
    trials:[{factor:'p1',observed_kwh:72.15,conservative_kwh:72.15,supported:true},
      {factor:'p2',observed_kwh:71.12,conservative_kwh:71.12,supported:null,borderline:true}]}
  const html=ui.comparison(c)
  for (const p of [/110 m²/,/25 mm/,/0.64 kWh/,/7.85 kWh/,/1.03 kWh/,/0.80 kWh/,/临界/])assert.match(html,p)
  const actions=research.controls({...draft,status:'tested',campaign:c,audit:{ok:true}})
  assert.match(actions,/research\/probe/)
  assert.match(actions,/research\/inquire/)
})
test('equal source energy is disclosed and a blocked inquiry retains its question',()=>{
  global.inquiryUI=ui
  const view=require('../web/exploration.js')
  const c={...campaign,bounds:{},supply_probe:{recommended:'hours',threshold_kwh:80.4,
    hours:[{value:2.4,supply_kwh:120,conservative_kwh:84.35}],
    charge_kw:[{value:60,supply_kwh:120,conservative_kwh:83.64}]}}
  const html=view.report({campaign:c,status:'tested'})
  assert.match(html,/均为 120.00 kWh/)
  const block=view.report({...draft,status:'blocked',campaign:{...campaign,bounds:{},context:undefined}})
  assert.match(block,/&lt;img/)
  assert.doesNotMatch(block,/<img|research\/generate|research\/launch/)
})
