const {test}=require('node:test')
const assert=require('node:assert/strict')
const {report}=require('../web/comparison.js')
const research=require('../web/research.js')
global.esc=v=>String(v).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
global.btn=(op,label)=>`<button data-act="${op}">${label}</button>`

// Synthetic, deliberately unsorted grids with different sample counts.
const arm=(ratio,porous_pa,grids)=>({
 study:(ratio<.1?'a':'b').repeat(32),cell:{ratio,axis:'y',pitch_mm:2},porous_pa,
 plate_kpa:3+porous_pa/1000,margin_kpa:3-porous_pa/1000,
 grids:grids.map(([size,k_m2,porosity])=>({size,k_m2,porosity,steps:size*100}))
})
const arms=[arm(.08,14.35,[[48,7.12e-8,.96],[32,7.3e-8,.965],[64,7.04e-8,.961]]),
            arm(.10,17.25,[[32,5.6e-8,.938],[48,5.8e-8,.94]])]
const pivot={lower_pa:5982.75,upper_pa:5985.65,extra_pa:3000,width_pa:2.9,switches:false}
const voxel={ratios:[.08,.1],size:64,phases:2,min_gap:.016,max_gap:.02,stable:true,overlap:false,
 spans:[.003,.001],rows:[{offset:[0,0,0],porosity:[.96,.94],min_open:[.896,.84]},
                         {offset:[.5,0,.5],porosity:[.957,.941],min_open:[.891,.845]}]}
const hypotheses=[{id:'mesh',label:'离散误差',claim:'两组的差值可能来自体素化。',
 falsifier:'改变采样位置后，孔隙率次序保持稳定。',verdict:'open',evidence:'现有网格不足以区分。'}]
const tests=[{id:'shift',label:'平移网格',kind:'local',targets:['mesh'],discriminator:'比较相同偏移。',
 cost:'仅生成掩膜',reason:'不必先求解。',state:'recommended'},
 {id:'repeat',label:'补做驱动',kind:'solver',targets:[],cost:'两个算例',state:'deferred'}]
const protocol={title:'实物对照',controls:'流量相同',observable:'测量压差',decision:'按泵压余量判断'}
const base={question:'改变杆径会影响泵压判定吗？',arms,pivot,hypotheses,tests}
const show=(changes={})=>report({investigation:'comparison',comparison:{...base,...changes}})

test('unrelated studies and absent comparisons return empty HTML',()=>{
 for(const s of [null,{}, {investigation:'flow',comparison:base},{investigation:'comparison'}])
   assert.equal(report(s),'')
})
test('pressures use the signed porous B minus A difference in Pa, with a common K scale',()=>{
 const original=JSON.stringify(base)
 const html=show()
 for(const label of [base.question,'0.08','0.10','Y 向','2 mm','14.35 Pa','17.25 Pa','+2.9 Pa',
                     '3.01435 kPa','2.98275 kPa','32³','64³','7.12e-8','孔隙率','6400','m²'])
   assert.ok(html.includes(label),label)
 assert.match(html,/<svg[^>]*role="img"/)
 assert.equal((html.match(/<polyline /g)||[]).length,2)
 assert.doesNotMatch(html,/data-act|<button|孔隙率包络|undefined|NaN/)
 assert.equal(JSON.stringify(base),original)
 assert.match(show({arms:[arms[0],{...arms[1],porous_pa:14.348}]}),/-0.002 Pa/)
})
test('common added loss uses the half-open interval and intersects the non-negative domain',()=>{
 const html=show()
 for(const text of ['共同附加损失','(5982.75, 5985.65] Pa','3000 Pa','宽度 2.9 Pa','当前判定相同'])
   assert.ok(html.includes(text),text)
 const sign=show({pivot:{lower_pa:-.5,upper_pa:2,extra_pa:0,width_pa:2,switches:true}})
 assert.match(sign,/\[0, 2\] Pa/)
 assert.match(sign,/当前判定不同/)
 const empty=show({pivot:{lower_pa:-3,upper_pa:-1,extra_pa:0,width_pa:0,switches:false}})
 assert.match(empty,/无非负适用区间/)
 assert.doesNotMatch(show({pivot:null}),/共同附加损失/)
 const tiny=show({pivot:{lower_pa:5982.7501,upper_pa:5982.7502,extra_pa:5982.75015,width_pa:.0001,switches:true}})
 assert.match(tiny,/\(5982\.7501, 5982\.7502\] Pa/)
 assert.match(tiny,/5982\.75015 Pa/)
})
test('hypotheses expose evidence and falsifiers, tests retain priority, target and cost',()=>{
 const html=show({protocol})
 for(const value of ['离散误差','待检验',hypotheses[0].claim,hypotheses[0].falsifier,hypotheses[0].evidence,
     '优先','可区分','比较相同偏移。','仅生成掩膜','不必先求解。','暂缓','两个算例',...Object.values(protocol)])
   assert.ok(html.includes(value),value)
 assert.ok(html.indexOf('平移网格')<html.indexOf('补做驱动'))
 assert.ok(html.indexOf(protocol.title)<html.indexOf(base.question))
 assert.ok(show({protocol:{...protocol,title:'下一步方案 · 测压'}}).includes('<summary>下一步方案 · 测压</summary>'))
 assert.match(html,/平移网格[\s\S]*离散误差/)
 for(const [verdict,word] of [['against','不支持'],['consistent','相符'],['limited','有限']])
   assert.ok(show({hypotheses:[{...hypotheses[0],verdict}]}).includes(word))
})
test('voxel envelopes use percentage points, retain offset data and cannot verify permeability',()=>{
 const html=show({voxel})
 for(const text of ['孔隙率包络','2 组偏移','95.70%','96.00%','94.00%','94.10%','1.6 至 2 个百分点',
                    '0.3 个百分点','0.5','89.10%','包络分离','不能验证渗透率'])
   assert.ok(html.includes(text),text)
 const mixed=show({voxel:{...voxel,overlap:true,stable:false,min_gap:-.001}})
 assert.match(mixed,/包络重叠/)
 assert.doesNotMatch(mixed,/包络分离|排序稳定/)
})
test('malformed measurements and untrusted strings cannot insert markup or CSS',()=>{
 const attack='"><img src=x onerror="bad">&'
 const html=show({question:attack,arms:[{cell:{axis:attack,ratio:attack,pitch_mm:NaN},porous_pa:null,
   grids:[{size:attack,k_m2:attack},{size:64,k_m2:Infinity}]}],
   voxel:{min_gap:attack,rows:[null,{porosity:[NaN,attack],offset:[attack]}]},
   hypotheses:[{...hypotheses[0],label:attack,evidence:attack,verdict:'constructor'}],
   tests:[{label:attack,targets:[attack],state:attack,cost:attack,kind:'__proto__'}],
   protocol:{...protocol,decision:attack}})
 assert.match(html,/&lt;img/)
 assert.doesNotMatch(html,/<img|undefined|NaN|Infinity|<button|\[object Object\]|function Object|width:.*img/)
 assert.doesNotThrow(()=>show({arms:[null],voxel:{},tests:[null],hypotheses:null}))
 assert.doesNotThrow(()=>show({tests:[{targets:['bad']}],hypotheses:[{id:'bad',label:{toString:null}}]}))
})

const flow={project:'p',revision:1,study:arms[0].study,investigation:'flow',refinement:true,
 status:'waiting',compare_peer:arms[1].study}
const compare={study:'c'.repeat(32),project:'p',revision:1,investigation:'comparison',status:'ready',
 seq:2,used:1,budget:2,summary:'比较工况',hint:'复用记录',goal:'判断排序',events:[],
 comparison:{...base,focus:'selection',selected:'shift',context:{focus:'selection',value:.045}}}
test('a verified refinement may open its comparison or start one, never duplicate it',()=>{
 assert.match(research.controls(flow),/research\/compare".*比较两种杆径/)
 const existing=research.controls({...flow,comparison_link:compare.study})
 assert.ok(existing.includes('research/view:'+compare.study))
 assert.match(existing,/查看竞争假设/)
 assert.doesNotMatch(existing,/research\/compare"/)
 for(const changed of [{refinement:false},{readonly:true},{compare_peer:null},{compare_peer:'"bad'}])
   assert.doesNotMatch(research.controls({...flow,...changed}),/research\/compare"/)
})
test('comparison has dedicated actions for each state, no solver shortcut, and safe source links',()=>{
 for(const status of ['ready','budget','waiting']){
   const html=research.controls({...compare,status})
   assert.equal(html.includes('运行八组几何对照'),status==='ready')
   assert.equal(html.includes('research/step'),status==='ready')
   assert.equal(html.includes('research/extend'),status==='budget')
   assert.equal(html.includes('自动推进已停止'),status==='waiting')
   for(const label of ['research/switch:mechanism','research/stop','优先','不必先求解。',
                       ...arms.map(a=>'research/view:'+a.study)])assert.ok(html.includes(label),label)
   assert.doesNotMatch(html,/research\/(launch|auto|switch:selection)/)
 }
 const changed=research.controls({...compare,comparison:{...compare.comparison,focus:'mechanism'}})
 assert.match(changed,/research\/switch:selection/)
 const forged=research.controls({...compare,comparison:{...compare.comparison,arms:[{study:'" onclick="bad'},arms[1]]}})
 assert.doesNotMatch(forged,/onclick/)
 assert.ok(forged.includes('research/view:'+arms[1].study))
 for(const state of [{status:'stopped'},{readonly:true}]){
   const html=research.controls({...compare,...state})
   assert.doesNotMatch(html,/research\/(switch|stop|generate|step|extend)/)
   assert.ok(html.includes('research/view:'+arms[0].study))
 }
})
test('Codex preview exposes only the projection and proposals stay inert',()=>{
 const attack='<b data-act="research/launch">bad</b>'
 const s={...compare,comparison:{...compare.comparison,question:'private',context:{...compare.comparison.context,x:attack}}}
 const html=research.controls(s)
 for(const label of ['请 Codex 提出其他解释','脱敏','0.045','research/generate','&lt;b']) assert.ok(html.includes(label),label)
 assert.doesNotMatch(html,/private|<b data-act/)
 const done={...s,rivals:[{claim:attack,mechanism:'机理仍待验证',falsifier:'若偏差不变',test:'blank'}]}
 assert.doesNotMatch(research.controls(done),/research\/generate/)
 const panel=report(done)
 for(const label of ['&lt;b','机理仍待验证','若偏差不变','空白件'])assert.ok(panel.includes(label),label)
 assert.doesNotMatch(panel,/<b data-act|<button/)
})
test('thermal proposals open a separate registered plan with one launch',()=>{
 const parent={...compare,status:'waiting',rivals:[{test:'thermal'},{test:'thermal'}],
     comparison:{...compare.comparison,voxel}}
 assert.match(research.controls(parent),/research\/hotspot/)
 assert.doesNotMatch(research.controls({...parent,readonly:true}),/research\/hotspot/)
 assert.doesNotMatch(research.controls({...parent,rivals:[{test:'shift'},{test:'thermal'}]}),/research\/hotspot/)
 const linked=research.controls({...parent,thermal_link:'f'.repeat(32)})
 assert.ok(linked.includes('research/view:'+'f'.repeat(32)))
 assert.doesNotMatch(linked,/research\/hotspot/)
 const trial={investigation:'thermal_trial',parent:compare.study,status:'solver'}
 assert.match(research.controls(trial),/research\/launch/)
 for(const status of ['tested','blocked','running']){
    assert.doesNotMatch(research.controls({...trial,status}),/research\/(launch|step|auto)/)
 }
})
test('COMSOL thermal validation is accessible only after audited thermal results',()=>{
 const hot={investigation:'thermal_trial',status:'tested',trial:{result:{audit:{ok:true}}},parent:compare.study}
 assert.match(research.controls(hot),/research\/conjugate/)
 assert.doesNotMatch(research.controls({...hot,readonly:true}),/research\/conjugate/)
 assert.doesNotMatch(research.controls({...hot,status:'blocked'}),/research\/conjugate/)
 const child={investigation:'conjugate',parent:compare.study,status:'solver'}
 const reviewed={...child,status:'tested',coupled:{result:{audit:{ok:true}}}}
 assert.match(research.controls(reviewed),/设计双温复核/)
 assert.doesNotMatch(research.controls({...reviewed,readonly:true}),/设计双温复核/)
 assert.match(research.controls({...reviewed,ltne_link:compare.study}),/查看双温复核/)
 assert.match(research.controls({...child,investigation:'ltne'}),/运行双温复核/)
 assert.match(research.controls(child),/research\/launch/)
 assert.doesNotMatch(research.controls({...child,status:'tested'}),/research\/launch/)
})
test('comparison rendering bypasses unrelated study panels and sends only scoped commands',async()=>{
 const sent=[]
 let html=''
 const pane={querySelectorAll:()=>[],setAttribute(){},removeAttribute(){},prepend(){}}
 const nodes={researchPane:pane,err:{},modal:{open:true}}
 global.$=name=>nodes[name]
 global.item={id:'p',revision:1,latest:1,name:'项目'}
 global.pill=x=>x
 global.modal=(title,body)=>{html=body}
 global.comparisonUI={report}
 global.document={createElement:()=>({remove(){}})}
 global.api=async(path,payload)=>{sent.push({path,payload});return compare}
 research.show(compare)
 assert.ok(html.indexOf('运行八组几何对照')<html.indexOf(base.question))
 assert.ok(html.includes(base.question))
 await research.action('switch:mechanism')
 assert.deepEqual(sent.pop(),{path:'advance',payload:{study:compare.study,seq:2,action:'choose',choice:'mechanism'}})
 for(const action of ['step','generate','stop','extend']){
    research.show({...compare,status:action==='extend'?'budget':'ready'})
    await research.action(action)
    assert.deepEqual(sent.pop(),{path:'advance',payload:{study:compare.study,seq:2,action}})
 }
 research.show({...compare,rivals:[{claim:'补充解释'}]})
 await assert.rejects(research.action('generate'),/补充解释/)
 assert.equal(sent.length,0)
 for(const key of ['refinementUI','memoryUI','investigation'])global[key]={report:()=>''}
 research.show({...flow,events:[],goal:'比较',facts:{},options:[],targets:{},system:{requirements:[]}})
 await research.action('compare')
 assert.deepEqual(sent.pop(),{path:'study',payload:{id:'p',revision:1,parent:arms[0].study,compare:arms[1].study,budget:2}})
})
