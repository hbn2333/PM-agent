const test=require('node:test')
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {runInNewContext}=require('node:vm')
const source=['project','pilot','rbc','lab'].map(name=>readFileSync(require.resolve('../web/'+name+'.js'),'utf8')).join('\n')
const plugin={id:'rbc-mpi',name:'本机试算',mode:'pilot',layer:'meso',enabled:true,version:'1',fingerprint:'hash',description:'热对流'}
const flow={...plugin,id:'poiseuille-mpi',name:'泊肃叶流'}
const plan={ready:true,auto:true,reason:'按网格分配',ra:10000,pr:.71,alpha:.02,nx:200,ny:100,
  cpu:{physical:8,logical:16,available:12,usable:8},max_processes:8,recommended:4,processes:4}
function workspace(compute=plugin){
  const item={id:'a',name:'本机研究',revision:1,latest:1,spec:{kind:'research',topic:'convection',question:'瑞利–贝纳德'},
    result:{title:'对流',strategy:'验证',methods:[],requirements:[],benchmark:{local_solver:'rbc-mpi'}}}
  const button={},fieldset={},f={mode:{value:'conduction'},width:{value:'200'},height:{value:'100'},ratio:{checked:true},processes:{value:'0'},max_steps:{value:'500'}}
  if(compute===flow){
    item.spec.topic='flow'
    item.result.benchmark={local_solver:'poiseuille-mpi',nu:.11,umax:.02,grid:[184,80]}
    delete f.mode
    Object.assign(f,{width:{value:'184'},height:{value:'80'},nu:{value:'0.11'},umax:{value:'0.02'},ratio:{checked:false},max_steps:{value:'142000'}})
  }
  const form={elements:f,dataset:{},querySelector:q=>q==='fieldset'?fieldset:button}
  const el={labForm:form,rbcPlan:{},modal:{open:true}}
  const requests=[]
  const state={item,el,f,form,button,requests,plan:()=>plan}
  const ui=runInNewContext(source+'\n;({lab,rbcUI,projectUI})',{
    item,$:key=>el[key],URLSearchParams,clearTimeout,
    esc:s=>String(s).replaceAll('<','&lt;').replaceAll('>','&gt;'),pill:String,
    btn:(act,name)=>`<button data-act="${act}">${name}</button>`,
    modal:(title,html)=>{state.title=title;state.html=html},materials:{references:()=>undefined},
    notice:message=>{state.notice=message},
    api:async(path,payload)=>{
      requests.push({path,payload})
      if(path==='plugins')return {plugins:[plugin,flow,compute],layers:{meso:'介观'}}
      if(path.includes('-plan?'))return state.plan(path)
      if(path==='run')return {project:item.id,revision:1,plugin:compute,run:'abc',state:'finished',started:'now',
        result:{status:compute===flow?'poiseuille_result':'rbc_result',step:500},inputs:{...payload.inputs,plan}}
      throw Error(path)
    }
  })
  return Object.assign(state,ui)
}
test('本机入口仅对当前可编辑的瑞利–贝纳德基准开放，工具栏不能错误绑定',async()=>{
  const w=workspace()
  assert.match(w.projectUI.main(w.item),/lab\/check:rbc-mpi/)
  for(const change of [{lifecycle:'deleted'},{latest:2},{result:{...w.item.result,benchmark:{case:'forced'}}}]){
    const x=workspace()
    Object.assign(x.item,change)
    assert.doesNotMatch(x.projectUI.main(x.item),/lab\/check:rbc-mpi/)
    await x.lab.action('plugin:rbc-mpi')
    assert.doesNotMatch(x.html,/type="submit"/)
    assert.deepEqual(x.requests.map(r=>r.path),['plugins'])
  }
})
test('预览核心数和条带，按网格建议步数，保留手改值，确认后只提交五个输入',async()=>{
  const w=workspace(),{f}=w
  await w.lab.action('check:rbc-mpi')
  await new Promise(setImmediate)
  assert.match(w.html,/value="500"/)
  assert.equal(w.requests[1].path,'rbc-plan?id=a&revision=1&width=200&height=100&processes=0&mode=conduction')
  assert.match(w.el.rbcPlan.innerHTML,/8 个物理核（可用 8 核）.*16 个逻辑处理器（可用 12 个）/)
  assert.match(w.el.rbcPlan.innerHTML,/沿 x 方向分 4 条带/)
  assert.equal(w.requests.length,2)
  f.mode.value='convection';await f.mode.onchange()
  assert.equal(f.max_steps.value,'200000')
  f.height.value='64';await f.height.onchange()
  assert.equal(f.max_steps.value,'82000')
  f.max_steps.value='90000'
  f.height.value='50';await f.height.onchange()
  f.processes.value='2';await f.processes.onchange()
  await w.form.onsubmit({target:w.form,preventDefault(){}})
  const run=w.requests.at(-1)
  assert.equal(run.path,'run')
  assert.deepEqual(JSON.parse(JSON.stringify(run.payload)),{
    plugin:'rbc-mpi',id:'a',revision:1,fingerprint:'hash',inputs:{mode:'convection',width:100,height:50,processes:2,max_steps:90000}})
  assert.match(w.html,/试算完成/)
  await w.lab.action('repeat:rbc-mpi')
  assert.match(w.html,/value="90000"/)
  assert.match(w.html,/value="2" selected/)
  assert.doesNotMatch(w.html,/name="plan"/)
})
test('任意宽高独立可改，输入无效时停止预览，宽高与版本一同绑定',async()=>{
  const w=workspace(),{f}=w
  await w.lab.action('check:rbc-mpi')
  assert.match(w.html,/name="width" type="number"/)
  assert.match(w.html,/max="500000"/)
  f.width.value='149';await f.width.onchange()
  f.height.value='65';await f.height.onchange()
  assert.equal(f.width.value,'149')
  assert.equal(f.ratio.checked,false)
  assert.equal(w.rbcUI.read(w.form,w.item).height,65)
  f.width.value='150'
  assert.throws(()=>w.rbcUI.read(w.form,w.item))
  const count=w.requests.length
  for(const [x,y] of [['3','100'],['100','8.1'],['9','']]){
    f.width.value=x;f.height.value=y;await f.width.onchange()
    assert.equal(w.button.disabled,true)
  }
  assert.equal(w.requests.length,count)
  f.width.value='1250';f.height.value='700';await f.width.onchange()
  assert.equal(w.button.disabled,false)
  assert.match(w.requests.at(-1).path,/width=1250&height=700/)
  f.height.value='191';f.ratio.checked=true;await f.ratio.onchange()
  assert.equal(f.width.value,'382')
  assert.equal(w.button.disabled,false)
})
test('三类标量沿用各自参数，独立对照须标明用途并随预检和提交发送',async()=>{
  for(const topic of ['heat','mass','phase']){
    const plugin={...flow,id:topic+'-mpi'}
    const w=workspace(plugin)
    w.item.spec.topic=topic
    w.item.result.compute={plugin:plugin.id,model:'平板',reference:true,scope:'仅用于检验 <x>',defaults:{width:200,height:100,diffusivity:.12,latent:2}}
    delete w.f.mode
    w.f.diffusivity={value:'0.12'}
    w.f.latent={value:'2'}
    w.plan=()=>({...plan,diffusivity:.12,latent:2})
    assert.ok(w.projectUI.main(w.item).includes('lab/check:'+plugin.id))
    await w.lab.action('check:'+plugin.id)
    assert.match(w.html,/仅用于检验 &lt;x&gt;/)
    assert.equal(w.html.includes('name="latent"'),topic==='phase')
    assert.match(w.requests.at(-1).path,new RegExp('^'+topic+'-plan.*reference=1'))
    await w.form.onsubmit({target:w.form,preventDefault(){}})
    const sent=w.requests.at(-1).payload.inputs
    assert.equal(sent.diffusivity,.12)
    assert.equal(sent.latent,topic==='phase'?2:undefined)
    assert.equal(sent.reference,true)
    const result={step:500,field:{width:1,height:1,[topic==='mass'?'concentration':'temperature']:[.3],...(topic==='phase'?{liquid:[.4]}:{})},
      history:[100,500].map(step=>({step,mean:.3,lower_flux:.03,upper_flux:.02,balance_error:1e-8,liquid_fraction:.4,linear_error:.03}))}
    const r={state:'finished',plugin,inputs:{...sent,plan},result}
    const html=w.rbcUI.report(r,true,false)
    assert.match(html,/收支误差/)
    assert.match(html,/独立对照/)
    assert.doesNotMatch(html,/Ra =|Nu |NaN|undefined/)
    assert.ok(html.includes('rbc-'+({heat:'temperature',mass:'concentration',phase:'liquid'})[topic]))
    assert.match(w.rbcUI.summary(r),/独立对照/)
  }
})
test('泊肃叶沿用项目参数，校验可编辑项目与求解器，按预检结果提交手改设置',async()=>{
  const w=workspace(flow),{f}=w
  assert.match(w.projectUI.main(w.item),/lab\/check:poiseuille-mpi/)
  await w.lab.action('plugin:rbc-mpi')
  assert.doesNotMatch(w.html,/type="submit"/)
  assert.equal(w.requests.length,1)
  w.plan=()=>({...plan,force:.000001,re:8})
  await w.lab.action('check:poiseuille-mpi')
  assert.match(w.html,/value="184"/)
  assert.match(w.html,/value="0.11"/)
  assert.doesNotMatch(w.html,/纯导热|浮力对流|Ra、Pr/)
  assert.match(w.el.rbcPlan.innerHTML,/Re = 8/)
  assert.equal(w.requests.at(-1).path,'poiseuille-plan?id=a&revision=1&width=184&height=80&processes=0&nu=0.11&umax=0.02')
  f.umax.value='0.09';await f.umax.onchange()
  assert.equal(w.button.disabled,true)
  f.umax.value='0.05';await f.umax.onchange()
  await w.form.onsubmit({target:w.form,preventDefault(){}})
  const run=w.requests.at(-1)
  assert.deepEqual(JSON.parse(JSON.stringify(run.payload)),{
    plugin:'poiseuille-mpi',id:'a',revision:1,fingerprint:'hash',inputs:{width:184,height:80,nu:.11,umax:.05,processes:0,max_steps:142000}})
  assert.match(w.html,/Windows MPI · 泊肃叶流/)
  assert.doesNotMatch(w.html,/Ra =|Nu |undefined/)
})
test('Kelvin 三维周期单元沿用项目轴向和杆径比，仅允许调整分辨率、步数和进程数',async()=>{
  const k={...flow,id:'kelvin-mpi'}
  const w=workspace(k)
  w.item.spec.topic='flow'
  w.item.result.compute={plugin:k.id,defaults:{size:36,max_steps:6000,processes:0},reference:false}
  delete w.f.mode
  delete w.f.height
  delete w.f.width
  delete w.f.ratio
  w.f.size={value:'36'}
  w.f.max_steps.value='6000'
  w.plan=()=>({...plan,size:36,nx:36,ny:36,nz:36,axis:'x',ratio:.08,pitch_mm:2,assumed:['pitch_mm'],nu:.2,force:1e-6})
  await w.lab.openCompute(k.id,{ratio:.09,axis:'z'})
  assert.match(w.html,/name="size".*value="36"/)
  assert.doesNotMatch(w.html,/name="(width|height|ratio|axis|pitch_mm)"/)
  assert.match(w.el.rbcPlan.innerHTML,/杆径比 0.08/)
  assert.match(w.el.rbcPlan.innerHTML,/周期边长 2 mm/)
  assert.match(w.el.rbcPlan.innerHTML,/沿 z 方向分/)
  assert.match(w.el.rbcPlan.innerHTML,/建议|默认/)
  assert.equal(w.requests.at(-1).path,'kelvin-plan?id=a&revision=1&size=36&processes=0')
  w.f.size.value='40'
  await w.f.size.onchange()
  await w.form.onsubmit({target:w.form,preventDefault(){}})
  assert.deepEqual(JSON.parse(JSON.stringify(w.requests.at(-1).payload.inputs)),{size:40,max_steps:6000,processes:0})
  const r={plugin:k,state:'finished',inputs:{size:36,max_steps:6000,plan:w.plan()},
    result:{porosity:.91,converged:true,field:{width:1,height:2,speed:[0,.01]},history:[100,200].map(step=>
      ({step,mean_velocity:.02,max_speed:.03,mass_error:.00001,k_m2:1.23e-8,density_error:1e-4,drift:1e-5,flux_spread:.001}))}}
  const html=w.rbcUI.report(r,true,false)
  assert.match(html,/沿 z 分区/)
  for(const t of ['36³','1.23e-8','渗透率','中截面','孔隙率','网格','截面流量'])assert.ok(html.includes(t),t)
  assert.doesNotMatch(html,/Re =|Nu |扩散率|NaN|undefined/)
  assert.match(w.rbcUI.summary(r),/1.23e-8/)
})
test('新登记的计算只有输入和方案时显示排队状态和停止按钮',()=>{
  const w=workspace()
  for(const id of ['rbc-mpi','poiseuille-mpi','kelvin-mpi','heat-mpi','mass-mpi','phase-mpi']){
    const r={plugin:{...plugin,id},state:'running',result:{},inputs:{mode:id==='rbc-mpi'?'convection':undefined,size:32,plan,max_steps:1234}}
    const html=w.rbcUI.report(r,true,false)
    assert.match(html,/等待求解器启动/)
    assert.match(html,/0 \/ 1234 步/)
    assert.match(html,/lab\/stop/)
    assert.doesNotMatch(html,/undefined|NaN|试算完成|监测值/)
  }
})
test('咨询建议只预填和预检，不自动提交任务',async()=>{
  const w=workspace(flow)
  await w.lab.openCompute('poiseuille-mpi',{width:256,height:127,nu:.09,plan:{},max_steps:234567})
  for(const n of [256,127,.09,234567])assert.ok(w.html.includes('value="'+n+'"'))
  assert.doesNotMatch(w.html,/name="plan"/)
  assert.deepEqual(w.requests.map(t=>t.path.split('?')[0]),['plugins','poiseuille-plan'])
  await assert.rejects(w.lab.openCompute('rbc-mpi'))
  await assert.rejects(w.lab.openCompute('bad'))
})
test('强制和混合通道沿用当前项目 Re，展示实测 Re 且不会被预填改成其他模式',async()=>{
  for(const [mode,label] of [['forced','强制对流'],['mixed','混合对流']]){
    const w=workspace()
    w.f.mode.value=mode
    w.item.result.compute={plugin:'rbc-mpi',model:label,defaults:{mode}}
    w.plan=()=>({...plan,re:80,force:.0001,target_speed:.05,mode})
    await w.lab.openCompute('rbc-mpi',{mode:'convection'})
    assert.equal(w.title,label+' · 本机 MPI')
    assert.ok(w.html.includes(label))
    assert.doesNotMatch(w.html,/纯导热校验|浮力对流/)
    assert.ok(w.requests.at(-1).path.includes('mode='+mode))
    assert.match(w.el.rbcPlan.innerHTML,/Re = 80/)
    const r={plugin,inputs:{mode,plan:w.plan()},result:{history:[{step:110,measured_re:79.6,mean_speed:.049}]} }
    const summary=w.rbcUI.summary(r)
    assert.match(summary,/实测 Re 79.6/)
    assert.ok(summary.includes(label))
    w.f.mode.value='conduction'
    assert.throws(()=>w.rbcUI.read(w.form,w.item))
  }
})
test('泊肃叶按半格点区分最大节点参考值和中心值，显示剖面与误差',()=>{
  const w=workspace(flow)
  const profile=Array.from({length:64},(_,i)=>({y:i+.5,u:.02,exact:.021}))
  const history=[100,200].map(step=>({step,max_speed:.02999,mean_speed:.02,profile_error:.00012,flow_rate:1.28,mass_error:1e-13,residual:1e-10}))
  const r={state:'finished',plugin:flow,inputs:{max_steps:200,plan:{...plan,nx:128,ny:64,nu:.1,umax:.03,re:12.8}},
    result:{step:200,history,profile,verified:true,field:{width:2,height:2,speed:[.02,.03,.03,.02]}}}
  const html=w.rbcUI.report(r,true,false)
  for(const text of ['0.0299927','1.28','相对 L2','0.012%','速度剖面','rbc-speed','解析','质量','残差'])assert.ok(html.includes(text),text)
  assert.doesNotMatch(html,/Nu |NaN|undefined|rbc-temperature/)
  assert.match(w.rbcUI.summary(r),/0.012%/)
})
test('丢弃旧预览，未就绪和版本切换阻断提交，超出上限切回自动供确认',async()=>{
  const w=workspace()
  let finish
  w.plan=()=>new Promise(resolve=>{finish=resolve})
  const stale=w.rbcUI.setup(w.form,w.item)
  assert.equal(w.button.disabled,true)
  w.f.height.value='32'
  w.plan=()=>({...plan,cpu:{...plan.cpu,physical:null,usable:6},ready:false,detail:'缺少 MPI <error>'})
  await w.f.height.onchange()
  finish(plan)
  await stale
  assert.equal(w.button.disabled,true)
  assert.match(w.el.rbcPlan.innerHTML,/缺少 MPI &lt;error&gt;/)
  assert.match(w.el.rbcPlan.innerHTML,/保守估算可用 6 核/)
  w.plan=path=>{if(path.includes('processes=8'))throw Error('超过最大进程数');return plan}
  w.f.processes.value='8'
  await w.f.processes.onchange()
  assert.equal(w.f.processes.value,'0')
  assert.match(w.el.rbcPlan.innerHTML,/切回自动/)
  assert.equal(w.button.disabled,false)
  assert.throws(()=>w.rbcUI.read(w.form,{...w.item,revision:2}))
})
test('进度、停止、上下板 Nu、末步测值和热图，热板排在画布下侧',()=>{
  const w=workspace()
  const field={width:2,height:2,temperature:[1,1,0,0],speed:[0,0,0,0]}
  const r={state:'running',run:'r',plugin,inputs:{mode:'conduction',plan,max_steps:500},result:{
    folder:'output/<x>',step:200,history:[0,100,200].map(step=>({step,nu_bottom:1,nu_top:1,max_speed:0,mass_error:1e-12})),field}}
  const html=w.rbcUI.report(r,true,false)
  assert.match(html,/200 \/ 500 步/)
  assert.match(html,/lab\/stop/)
  assert.match(html,/上下板 Nu/)
  assert.match(html,/rbc-temperature/)
  assert.match(html,/rbc-speed/)
  assert.doesNotMatch(html,/NaN|Infinity|undefined|<x>/)
  assert.doesNotMatch(w.rbcUI.report(r,false,false),/lab\/stop/)
  assert.match(w.rbcUI.report(r,true,true),/已请求停止/)
  assert.match(w.rbcUI.summary(r),/下板 Nu 1，上板 Nu 1/)
  let image
  w.el['rbc-temperature']={getContext:()=>({createImageData:()=>({data:new Uint8ClampedArray(16)}),putImageData:x=>{image=x}})}
  w.rbcUI.paint(field)
  assert.ok(image.data[0]<image.data[2]&&image.data[8]>image.data[10])
  r.state='finished'
  r.result.solve_seconds=3.115
  assert.match(w.rbcUI.report(r,true,false),/求解耗时 3.115 秒/)
  field.temperature.pop()
  assert.doesNotMatch(w.rbcUI.report(r,true,false),/rbc-temperature|lab\/stop/)
})
