const lab=(function labModule(){
 const labels={design:'设计核算',numeric:'本地扩展',monitor:'日志诊断',experiment:'对照实验',check:'基准'}
 const stages={running:'运行中',finished:'已记录',failed:'执行失败',interrupted:'已中断'}
 const results={candidate:'待复核',invalid:'输入或物理异常',insufficient:'证据不足',stalled:'疑似停滞',unsettled:'尚未稳定',transient:'瞬态检查',diverging:'有发散风险',comparison:'对照完成',benchmark:'基准完成',estimate:'假设计算',feasible:'条件满足',infeasible:'当前不可行'}
 labels.pilot='半自主排查'
 const isMPI=id=>typeof rbcUI!=='undefined'&&rbcUI.supports(id)
 const solver=id=>isMPI(id)?rbcUI:id==='comsol-model'&&typeof builderUI!=='undefined'?builderUI:id==='comsol-macro'&&typeof comsolUI!=='undefined'?comsolUI:null
 const pluginLabel=p=>solver(p.id)?'本机计算':labels[p.mode]
 for(const status of ['rbc_result','poiseuille_result','heat_result','mass_result','phase_result','scalar_result','kelvin_result'])results[status]='试算完成'
 labels.screen='部件初筛'
 labels.transient='部件瞬态'
 Object.assign(results,{pore_review:'待复核',pore_local:'周期单元结果',pore_failed:'求解失败'})
 Object.assign(results,{warning:'存在物理告警',pilot_met:'本例达标',pilot_limited:'到达上限',pilot_review:'需人工复核',pilot_failed:'排查失败',stopped:'已停止'})
 const samples={'monitor-drift':'示例 · 目标量漂移',monitor:'示例 · 稳态候选','monitor-transient':'示例 · 瞬态过程'}
 const warnStatus=s=>['invalid','diverging','unsettled','stalled','insufficient','infeasible','warning','pilot_limited','pilot_review','pilot_failed','pore_review','pore_failed','stopped'].includes(s)
 let index,selected,record,watch=null
 const local=(k,label,style='btn')=>btn('lab/'+k,label,'',style)
 const getPlugin=key=>index.plugins.find(p=>p.id===key)
 function inputValue(port){
   const path=port.fromDesign?.split('.'),spec=item.spec
   if(!path||path[0]!==spec.kind)return ''
   if(spec.kind==='research'){
     if(path.length!==3||path[1]!==spec.topic)return ''
     return spec.inputs?.[path[2]]??''
   }
   return path.length===2?spec[path[1]]??'':''
 }
 const binding=port=>inputValue(port)!==''
 function numericField(port){
   const {key,label,unit,min,max,exclusiveMin}=port
   const limits=[min!=null?`min="${min}"`:'',max!=null?`max="${max}"`:'',
     exclusiveMin!=null?`placeholder="大于 ${exclusiveMin}"`:''].join(' ')
   return numberField(key,label+' · '+unit,inputValue(port),'required '+limits)
 }
 function numericTable(table){
   return {headers:table.headers,rows:table.rows.map(([label,value,unit])=>
     [label,Number(value.toPrecision(9)),unit])}
 }
 function designContext(r){
   const before=r.result.design_values||{}
   const ports=r.plugin.inputs.filter(a=>Object.hasOwn(before,a.key))
   if(!ports.length)return ''
   const changes=ports.filter(a=>before[a.key]!==r.inputs[a.key])
   if(!changes.length)return `<p class="sub">与本版一致　${ports.map(a=>esc(a.label+' '+before[a.key]+' '+a.unit)).join('　')}</p>`
   return `<p class="msg">试算条件有变化　${changes.map(a=>esc(a.label+' '+before[a.key]+' → '+r.inputs[a.key]+' '+a.unit)).join('　')}</p>`
 }
 const canEdit=()=>item&&item.lifecycle!=='deleted'&&item.revision===item.latest
 const context=()=>item?`<div class="lab-context">${esc(item.name)}　·　v${item.revision}${item.revision!==item.latest?'　历史版本':''}${item.lifecycle==='deleted'?'　回收站 · 只读':''}</div>`:
   '<div class="lab-context">可按模板新建研究，或从回收站恢复研究。</div>'
 const tabs={library:'算例库',open:'工具与扩展',history:'实验记录'}
 const sections=active=>`<div class="lab-tabs">${Object.entries(tabs).filter(([id])=>item||id!=='history').map(([id,title])=>local(id,title,'tab '+(active===id?'sel':''))).join('')}</div>`
 function screen(title,body){
   modal(title,`<div id="labPane">${context()}${body}</div>`)
   $('modal').scrollTop=0
 }
 const benchmarks={
   flow:['流动 · 平行板通道','将速度剖面与泊肃叶解析解对照。'],
   lbm:['导热 · 均匀材料','检查温度场与线性温度解的最大偏差。'],
   convection:['对流 · 方腔','比较开启和关闭浮力时的速度与温度。'],
   mass:['传质 · 氧输运','核对解析通量、组分收支与浓度界限。']
 }
 const methods={
   'robin-slab':['一维反应扩散','用 Robin 边界解析解复核浓度和通量。'],
   'flow-pilot':['通道流误差验证','逐组调整边界同步、计算时长和网格。'],
   comsol:['COMSOL 批处理检查','用自带平板导热例题检查本机批处理和结果保存。']
 }
 const mpiCases={
   'poiseuille-mpi':['flow','泊肃叶流','计算平行板泊肃叶流，比较数值与解析速度剖面。',{goal:'validation'}],
   'kelvin-mpi':['flow','Kelvin 周期骨架','估算三维 Kelvin 周期骨架的单相渗透率。',{goal:'permeability',structure:'kelvin',axis:'x',ratio:.08,pitch_mm:2}],
   'rbc-mpi':['convection','瑞利–贝纳德对流','验证二维瑞利–贝纳德对流，比较纯导热与浮力对流。',{goal:'benchmark',regime:'auto'}],
   'heat-mpi':['heat','平板导热','计算平板导热，核对温度场与热流收支。'],
   'mass-mpi':['mass','平板扩散','计算平板纯扩散，核对浓度场与组分收支。'],
   'phase-mpi':['phase','平板相变','计算平板相变，跟踪温度、液相率和焓收支。']
 }
 const components={
   'foam-storage':['相变储热板','80 kWh 储热板要在 3 小时内充满、2 小时内放完，充放热功率各需达到多少？',
     {material:'泡沫铜与相变材料',capacity_kwh:80,charge_h:3,discharge_h:2}],
   'foam-heat':['泡沫铜冷板','热负荷 2 kW，热点不超过 65 °C，冷板热阻和压降须满足什么条件？',
     {material:'泡沫铜与水',load_kw:2,inlet_c:25,max_temp_c:65,flow_l_min:6,limit_kpa:6}],
   pressure:['多孔滤芯压降','水以 0.02 m/s 通过 10 mm 厚的滤芯，本体压降能否控制在 3 kPa 以内？',
     {fluid:'水，20 °C',length_mm:10,velocity_m_s:.02,limit_kpa:3}]
 }
 const systems={
   storage:['储热站供需','根据逐时供需推算容量和充放热功率。'],
   cooling:['冷却回路选型','给定热负荷与流量，确定冷板的温度和压降约束。']
 }
 const lessons={...benchmarks,...methods}
 const inLibrary=p=>Object.hasOwn(lessons,p.id)
 const goBack=p=>inLibrary(p)?local('library','返回算例库'):local('open','工具与扩展')
 const row=(act,name,detail,tag='')=>btn(act,`<span><b>${esc(name)}</b><small>${esc(detail)}</small></span>${tag}`,'','labRow')
 const group=(title,body,tag='')=>`<section class="labGroup"><div class="between"><h3>${title}</h3>${tag}</div>${body}</section>`
 function library(){
   const lessonRows=entries=>Object.entries(entries).map(([id,[name,detail]])=>{
     const p=getPlugin(id)
     return p?row('lab/check:'+id,name,detail,p.enabled?'':pill('未启用','warn')):''
   }).join('')||'<p class="sub">本机未找到相应插件。</p>'
   const cases=entries=>Object.entries(entries).map(([id,[name,detail]])=>row('lab/template:'+id,name,detail)).join('')
   const mpi=Object.entries(mpiCases).filter(([k])=>getPlugin(k)?.enabled).map(([id,[topic,name,question]])=>
     row('lab/mpi-example:'+id,name,question)).join('')
   const macro=getPlugin('comsol-macro')?.enabled&&solver('comsol-macro')&&Object.entries(comsolUI.models)
     .map(([k,s])=>row('lab/comsol-example:'+k,s.name,s.question)).join('')
   const builder=getPlugin('comsol-model')?.enabled?`<div class="cuEntry"><div><b>COMSOL 自主建模</b><br><small>描述工况，由 Codex 选择几何、物理场和网格，求解后按需迭代。</small></div>
      ${btn('builderNew','新建自主模型','plus')}</div>`:''
   screen(tabs.library,sections('library')+builder+(mpi?group('新建介观研究',`<div class="labRows">${mpi}</div>`,pill('MPI · 自定义网格')):'')+
     (macro?group('COMSOL 宏观仿真',`<div class="comsolCases">${macro}</div>`,pill('二维稳态 · 自定义网格')):'')+`
     <p class="panelText">基准与方法验证仅用于核查工具。运行后记录保存在当前版本，不能作为项目性能证据。</p>
     <div class="labGroups">${group('LBM 基准',lessonRows(benchmarks),pill('固定算例','neutral'))}
     ${group('方法验证',lessonRows(methods),pill('本机对照','neutral'))}</div>
     <p class="panelText">学习案例会打开新的研究表单。请核对示例条件，按需补充数据后再保存。</p>
     <div class="labGroups">${group('部件案例',cases(components),pill('按模板开题'))}
     ${group('系统案例',cases(systems),pill('按模板开题'))}</div>`)
 }
 function tools(layer){
   const plugins=index.plugins.filter(p=>!layer||p.layer===layer)
   const rows=cards=>cards.map(p=>row('lab/plugin:'+esc(p.id),p.name,
     `${index.layers[p.layer]}　·　${p.id}　·　v${p.version}`,p.enabled?pill(pluginLabel(p),'neutral'):pill('未启用','warn'))).join('')
   const disclosures=(title,cards)=>cards.length?`<details class="labFold"><summary>${title}　${cards.length}</summary>
     <div class="labRows">${rows(cards)}</div></details>`:''
   const extensions=plugins.filter(p=>p.origin==='local')
   const builtins=plugins.filter(p=>p.origin!=='local'&&p.mode!=='monitor'&&!inLibrary(p))
   const monitor=plugins.find(p=>p.id==='monitor')
   const diagnostic=monitor?group('数值审查',row('lab/monitor','LBM 监测诊断','按物理场检查残差、收支和目标量。导入 CSV 后，诊断结果保存在当前研究版本。',
     monitor.enabled?'':pill('未启用','warn'))):''
   const shortcuts=layer?`<div class="row">${local('open','全部工具','link')}${Object.entries(index.layers).map(([id,s])=>
     local('layer:'+id,s,'chip '+(layer===id?'sel':''))).join('')}</div>${disclosures('基准与方法验证',plugins.filter(inLibrary))}${diagnostic}`:
     `<div class="labGroups">${group('求解器与模型',row('tools','本机工具库','查看源码路径、安装情况和本机基准记录。')+
       row('materials/open','渗透率证据库','按流向和工况查找可复用的材料记录。'))}${diagnostic}</div>`
   screen(tabs.open,sections('open')+shortcuts+`
     ${group('扩展管理',`<div class="labRows">${rows(extensions)||'<p class="sub">暂无本地扩展。</p>'}</div>`,local('guide','开发者说明','link'))}
     ${index.errors.map(e=>`<p class="msg">目录 ${esc(e.folder)} 未加载　${esc(e.error)}</p>`).join('')}
     ${disclosures('专家插件 · 设计复算与专用模型',builtins.filter(p=>p.mode!=='experiment'))}
     ${disclosures('回归测试 · 故障复现',builtins.filter(p=>p.mode==='experiment'))}`)
 }
 function recordStatus(r){
   if(['comsol-macro','comsol-model'].includes(r.plugin)&&r.state==='finished'){
     return pill(comsolUI.finishedLabel(r.verified),r.verified===0||r.verified===false?'warn':'neutral')
   }
   return pill(r.warnings&&r.status==='comparison'?'对照有告警':results[r.status]||stages[r.state],
     r.state==='finished'&&!warnStatus(r.status)&&!r.warnings?'neutral':'warn')
 }
 async function history(){
   if(!item)return library()
   const version=item,rows=await api(`runs?id=${item.id}&revision=${item.revision}`)
   if(item!==version)return
   screen(tabs.history,sections('history')+rows.map(r=>`<button class="recordRow" data-act="lab/record:${r.run}">
    <div><b>${esc(r.name)}</b>${r.source?`<span class="caseName">${esc(r.source)}</span>`:''}<br><small>${esc(r.started.replace('T',' '))}　·　${esc(index.layers[r.layer])}</small></div>
    ${recordStatus(r)}</button>`).join('')+
    (!rows.length?'<p>此版本还没有插件记录。完成一次诊断后，输入、判据和结果会在这里保留。</p>':''))
 }
 const numberField=(key,label,defaultValue='',attrs='')=>`<label>${esc(label)}<input name="${key}" type="number" step="any" value="${esc(defaultValue)}" ${attrs}></label>`
 const fields={
   generic:['通用','quantity 为目标量，balance_error 为归一化收支误差。'],
   flow:['流动','quantity 为流量或渗透率 K，balance_error 为质量收支误差。'],
   heat:['传热','quantity 为热流，balance_error 为能量收支误差。'],
   mass:['传质','quantity 为组分通量，balance_error 为组分收支误差。minimum 为全域最小浓度，须 ≥ 0。'],
   convection:['对流','主列检查热场，quantity 为热流，balance_error 为能量收支误差。请在同一步补齐流场残差 flow_residual、质量收支误差 flow_balance_error 和流量 flow_quantity。缺列时仅审查热场，流场待补。'],
   phase:['相变','按瞬态审查。balance_error 为含潜热的焓收支误差，minimum 和 maximum 为全域液相率极值，须在 [0, 1] 内。']
 }
 function monitorFields(){
   const topic=item.spec.kind==='research'?item.spec.topic:null
   const field=Object.hasOwn(fields,topic)?topic:'generic'
   const preset=field==='phase'?'monitor-transient':'monitor-drift'
   return `<div class="grid"><label>物理场<select name="field" id="analysisField" aria-describedby="fieldHint">
     ${Object.entries(fields).map(([id,[label]])=>`<option value="${id}"${id===field?' selected':''}>${label}</option>`).join('')}</select></label>
     <label>分析模式<select name="mode" id="analysisMode"><option value="steady">稳态</option><option value="transient">瞬态</option></select></label></div>
   <div class="from-design" id="fieldHint" aria-live="polite"></div>
   <div class="grid">${numberField('rtol','相对收敛阈值',.0001,'required min="0"')}${numberField('balance_tol','守恒误差上限',.001,'required min="0"')}${numberField('lower_bound','物理下限（可选）')}${numberField('upper_bound','物理上限（可选）')}</div>
   <label>工况与来源<input id="dataSource" name="source" maxlength="200" placeholder="算例、目标量与单位、守恒误差定义" value="${samples[preset]}"></label>
   <div class="between"><b>监测记录</b><input id="logFile" type="file" accept=".csv,.txt" hidden>${local('import','导入 CSV','link')}</div>
   <textarea id="logs" name="csv" rows="6" required spellcheck="false" aria-label="监测记录 CSV" aria-describedby="logInfo fieldHint" class="code">${esc(index.examples[preset])}</textarea>
   <small id="logInfo">step 与 residual 必填。收支误差请先归一化，物理上下限分别作用于 minimum 和 maximum。</small>
   <div class="row labSamples"><small>载入示例</small>${local('sample:monitor-drift','目标量漂移','chip')}${local('sample:monitor','稳态候选','chip')}${local('sample:monitor-transient','瞬态过程','chip')}</div>`
 }
 function setupMonitor(){
   const field=$('analysisField'),mode=$('analysisMode')
   function update(){
     const phase=field.value==='phase'
     if(phase)mode.value='transient'
     mode.options[0].disabled=phase
     $('fieldHint').textContent=fields[field.value][1]
   }
   field.onchange=update
   update()
 }
 function choose(k,previous,preset){
   selected=getPlugin(k)
   if(!selected)throw Error('此插件已移除。实验记录仍可查阅。')
   const p=selected, m=p.mode, localUI=solver(k)
   if(previous&&p.fingerprint!==previous.plugin.fingerprint)throw Error('插件已变更，请从列表重新核对输入与单位。')
   const description=m==='check'&&inLibrary(p)?lessons[k].join('　'):p.description
   let body=`<div class="between"><p class="sub">${esc(index.layers[p.layer])}　/　${pluginLabel(p)}　·　v${esc(p.version)}</p><small>${esc(p.fingerprint.slice(0,12))}</small></div>
    <p>${esc(description)}</p>`
   if(!p.enabled)body+=`<p class="msg">${p.origin==='local'?'请先在本机审查插件文件。启用命令为 python plugin_host.py enable '+esc(k):'未找到本机文件。'}</p>`
   if(k==='comsol-model')return screen(p.name,body+`<div class="actions">${goBack(p)}${btn('builderNew','新建自主模型','plus','btn primary')}</div>`)
   if(!item||item.lifecycle==='deleted'){
     const hint=item?'恢复研究后可在本版运行工具。':'运行工具需要先选择研究来保存实验记录。'
     return screen(p.name,body+`<p>${hint}</p><div class="actions">${goBack(p)}${btn('new','新建研究','plus','btn primary')}</div>`)
   }
   if(m==='transient'){
     const guide=k==='copper-ltne'?'从已审查的流热复核进入“设计双温复核”，确认工况后运行。':
       k==='copper-cht'?'从已审查的冷板热学对照进入“设计流热复核”，再确认 COMSOL 求解。':
       k==='copper-hotspot'?'打开冷板研究计划，选择“比较两种杆径”，再确认热点对照。':
       '在储热站的研究计划中，先复核板型和时序，再从“待整件验证”的记录进入充热窗口复核。'
     const target=k==='pcm-transient'?'storage':'cooling'
     const next=item.spec&&item.spec.kind!==target?
       local('template:'+target,'新建'+(target==='storage'?'储热站':'冷却回路'),'btn primary'):
       btn('research/open','研究计划','list','btn primary')
     screen(p.name,body+`<p>${guide}</p><div class="actions">${goBack(p)}${next}</div>`)
     return
   }
   if(!p.enabled)return screen(p.name,body+`<div class="actions">${goBack(p)}${local('history','实验记录')}</div>`)
   if(localUI&&canEdit()&&localUI.binding(item)?.plugin!==k){
     if(k==='comsol-macro')return screen(p.name,body+`<p>当前研究未绑定 COMSOL 模型。可单独新建宏观仿真研究。</p>
       <div class="actions">${goBack(p)}${local('comsol-example:heat','新建 COMSOL 研究','btn primary')}</div>`)
     return screen(p.name,body+`<p>当前研究未绑定此求解器。请打开相应的研究，或新建${rbcUI.names[k]}算例。</p>
       <div class="actions">${goBack(p)}${local('mpi-example:'+k,'新建研究','btn primary')}</div>`)
   }
   let go='开始计算'
   const eligible=canEdit()&&(m!=='design'||k===item.spec.kind)&&(m!=='screen'||item.spec.kind==='storage')
   if(item.latest!==item.revision)body+='<p class="msg">历史版本只可查阅。请先返回最新版本。</p>'
   else if(m==='design'&&k!==item.spec.kind)body+=`<p>当前设计类型不匹配。可以单独新建一个任务。</p>${btn('lab/new:'+k,'新建'+types[k],'plus')}`
   else if(m==='screen'){
     body+=copperUI.form(item)
     if(item.spec.kind!=='storage'){
       const demo=items.find(x=>x.kind==='storage'&&x.status==='insufficient')
       body+=demo?local('station:'+demo.id,'打开储热站 · '+esc(demo.name)):local('new:storage','新建储热站')
     }
     go=item.result.status==='insufficient'?'比较板型':'记录系统判断'
   }else if(m==='monitor'){
     body+=monitorFields();go='诊断监测记录'
   }else if(localUI){
     body+=localUI.form(previous?.inputs??preset,item)
     go=localUI.binding(item).reference?'运行独立对照':'确认并计算'
   }else if(m==='pilot'){
     body+=k==='copper-flow'?poreUI.form():pilotUI.form();go='开始排查'
   }else if(m==='numeric'){
     const ports=p.inputs.filter(binding)
     if(ports.length)body+=`<div class="from-design">来自 v${item.revision}　${ports.map(a=>esc(a.label+' '+inputValue(a)+' '+a.unit)).join('　')}<br>仅用作初值。修改试算条件不会更改原设计。</div>`
     body+=`<div class="grid">${p.inputs.map(numericField).join('')}</div>
       ${p.id==='foam-pressure'&&p.references?materials.fields():''}
       <label>参数来源与工况<input id="numericSource" maxlength="200" placeholder="标注假设、样品编号、文献或测量条件" value="${esc(previous?.result.source||'')}"></label>
       <p class="sub">输出　${p.outputs.map(o=>esc(o.label+' · '+o.unit)).join('，')}</p>`
   }else if(m==='design'){
     body+='<p>读取该版本保存的输入并独立复算。原设计结论与人工意见不会被覆盖。</p>';go='复算本版'
   }else{
     body+=`<div class="checkrow">${m==='experiment'?'使用原始程序的独立小算例副本，保留原顺序和修改后的结果。完成对照不代表所有物理检查都已通过。':'仅在本机运行固定算例，不提交远程作业。基准结果不能作为当前项目性能证据。'}</div>`
     go=m==='experiment'?'运行对照实验':'运行基准'
   }
   const model=isMPI(k)&&rbcUI.binding(item)?.model
   screen(model?model+' · 本机 MPI':p.name,`<form id="labForm">${body}<div class="actions">${goBack(p)}${local('history','实验记录')}
    ${eligible?`<button type="submit" class="btn primary">${go}</button>`:''}</div></form>`)
   if(eligible&&localUI){
     $('labForm').onsubmit=submit
     return localUI.setup($('labForm'),item)
   }
   else if(eligible&&previous&&['monitor','numeric','pilot','screen'].includes(m)){
     for(const field of $('labForm').elements){
       if(field.name)field.value=previous.inputs[field.name]??(m==='monitor'&&field.name==='field'?'generic':'')
     }
     if(m==='screen'&&previous.inputs.source?.startsWith('Agent 对照 · ')){
       $('labForm').elements.source.value='手动复算 · 基于实验 '+previous.run+'，假设待核对'
     }
   }
   if(eligible&&m==='monitor')setupMonitor()
   if(eligible&&k==='copper-flow')poreUI.setup()
   if(eligible&&m==='screen')copperUI.setup(item)
   if($('matRefs'))materials.setup(previous?.result?.evidence)
   if($('logs'))$('logs').oninput=()=>{
     if(Object.values(samples).includes($('dataSource').value))$('dataSource').value=''
   }
   if($('logFile'))$('logFile').onchange=async e=>{
     try{
       const file=e.target.files[0];if(!file)return
       if(file.size>160000)throw Error('请选择小于 160 KB 的监测表。')
       const text=await file.text()
       if(e.target!==$('logFile'))return
       $('logs').value=text
       $('dataSource').value=file.name.slice(0,200)
     }catch(err){notice(err.message)}
   }
   if(eligible)$('labForm').onsubmit=submit
 }
 async function submit(e){
   e.preventDefault()
   if(!canEdit())return notice('请先打开可编辑的研究。')
   const form=e.target, p=selected
   const submitButton=form.querySelector('button[type=submit]')
   if(!submitButton||submitButton.disabled)return
   const localUI=solver(p.id)
   try{
    const inputs=localUI?localUI.read(form,item):{}
    if(localUI)form.querySelector('fieldset').disabled=true
    else for(const [k,v] of new FormData(form)){
      if(p.mode==='pilot'){inputs[k]=(p.id==='copper-flow'?poreUI:pilotUI).parse(k,v);continue}
      if(p.mode==='screen'&&k==='source'){inputs[k]=v;continue}
      if(v!=='')inputs[k]=p.mode==='monitor'&&['csv','field','mode','source'].includes(k)?v:numeric(v,k)
    }
    if(p.mode==='monitor'){
      const sample=Object.keys(samples).find(k=>index.examples[k].trim().replaceAll('\r','')===inputs.csv.trim().replaceAll('\r',''))
      if(sample&&!inputs.source?.startsWith('示例'))inputs.source=samples[sample]
    }
    submitButton.disabled=true;submitButton.textContent='正在提交…'
    const r=await api('run',{plugin:p.id,id:item.id,revision:item.revision,inputs,fingerprint:p.fingerprint,
       source:$('numericSource')?.value,references:materials.references()})
    if(localUI&&item?.id===r.project&&item?.revision===r.revision&&typeof projectUI!=='undefined')
      projectUI.localRun?.(item).catch(e=>notice(e.message))
    if($('labForm')===form&&$('modal').open)showRecord(r)
    else notice('已登记到实验记录。')
   }catch(err){notice(err.message)}
   finally{
     if(localUI)form.querySelector('fieldset').disabled=false
     submitButton.disabled=false;submitButton.textContent='重试'
   }
 }
 function showRecord(r,fromStudy){
   if(!item||r.project!==item.id||r.revision!==item.revision)return
   clearTimeout(watch);record=r
   const v=r.result||{},p=r.plugin,wait=r.state==='running',failed=r.state!=='finished'
   const pore=p.id==='copper-flow',mpi=isMPI(p.id),builder=p.id==='comsol-model',macro=builder||p.id==='comsol-macro',localUI=solver(p.id)
   const controlWarn=warnStatus(v.status)||failed||v.warnings?.length||macro&&v.verified===false
   const source=builder?(v.source||'COMSOL 自主建模'):macro?(v.source||'COMSOL · 二维稳态'):mpi?'Windows MPI · '+rbcUI.names[p.id]:pore?(v.source||'理想化开孔泡沫铜 · 独立周期算例'):p.mode==='screen'?(v.source||'储热站部件初筛'):
     p.id==='copper-ltne'?(v.source||'泡沫铜双温有限体积对照'):
     p.id==='copper-cht'?(v.source||'COMSOL · 冷板流热复核'):
     p.id==='copper-hotspot'?(v.source||'理想骨架 · 冷板热点对照'):
     ['check','experiment','pilot'].includes(p.mode)?'固定小算例 · 仅用于核查求解器，不代表当前设计性能':
     p.mode==='numeric'?'独立试算 · '+(v.source||'未登记参数来源'):r.inputs.source||'未登记数据来源'
   const track=`<div class="between"><small>${esc(r.started.replace('T',' '))}　·　${esc(p.id)} v${esc(p.version)}</small>
   ${pill(macro&&!failed?comsolUI.finishedLabel(v.verified):results[v.status]||stages[r.state],controlWarn?'warn':'neutral')}</div><div class="lab-context">${esc(source)}</div>`
   const body=localUI?localUI.report(r,item.lifecycle!=='deleted',pilotUI.isStopping(r.run)):
    wait&&p.mode==='pilot'&&item.lifecycle!=='deleted'?(pore?poreUI.progress(v):pilotUI.progress(r)):wait?`<div class="checkrow"><strong>正在本机执行…</strong><p>可以关闭此面板。在同一版本的实验记录中查看进度和结果。</p></div>`:
    `<div class="checkrow ${controlWarn?'amber':''}">${v.title?`<b>${esc(v.title)}</b>`:''}<p>${esc(v.detail||'')}</p></div>
    ${p.mode==='monitor'&&!failed&&v.table?.rows.length?trace(r.inputs):''}
    ${designContext(r)}
    ${pore?poreUI.report(v):p.mode==='screen'?copperUI.report(v):''}
    ${materials.report(v.evidence)}
    ${v.table&&v.table.rows.length?tableHtml(p.mode==='numeric'?numericTable(v.table):p.mode==='transient'?
      {headers:v.table.headers,rows:v.table.rows.map(row=>row.map(x=>+x.toPrecision(6)))}:v.table):''}
    ${(v.warnings||[]).filter(t=>!v.findings?.includes(t)).map(t=>`<p class="msg">${esc(t)}</p>`).join('')}
    ${(v.findings||[]).map(t=>`<p class="panelText">•　${esc(t)}</p>`).join('')}
    ${p.id==='flow-pilot'?pilotUI.monitors(r):''}
    ${v.next?`<div class="next"><b>下一步</b>　${esc(v.next)}</div>`:''}
    <details><summary>输入与运行依据</summary>
    ${v.design_source?`<small>供需数据来源</small><code>${esc(v.design_source)}</code>`:''}<small>插件 SHA-256</small><code>${esc(p.fingerprint)}</code>
    ${v.run_id?`<small>本机运行目录</small><code>.runtime/${esc(p.id)}/${esc(v.run_id)}</code>`:''}
    ${v.source_sha256?`<small>求解源码 SHA-256</small><code>${esc(JSON.stringify(v.source_sha256,null,2))}</code>`:''}
    <code>${esc(JSON.stringify(r.inputs,null,2))}</code></details>`
   const title=p.id==='rbc-mpi'?rbcUI.modeName(v.mode||r.inputs.mode):null
   screen(title?title+' · 本机 MPI':p.name,`<div id="recordView" data-run="${esc(r.run)}">${track}${body}
   <div class="actions">${fromStudy?btn('research/view:'+esc(fromStudy),'返回研究计划','back'):''}${local('history','实验记录')}${goBack(p)}
   ${p.mode==='screen'&&!failed&&canEdit()&&v.cases?.layered&&!v.source?.startsWith('Agent 对照 · ')?btn('research/source:'+r.run,'建立研究计划','list'):''}
   ${r.previous?local('compare','对比上次'):''}
   ${!wait&&canEdit()&&p.mode!=='transient'?(builder?local('revise',failed?'修正并重试':'修改模型') :local('repeat:'+p.id,'重新设置')):''}
   ${!wait&&!failed&&canEdit()?local('question','填入咨询框'):''}
   ${!wait?local('export','导出记录','btn primary'):''}</div></div>`)
   if(mpi&&v.field)rbcUI.paint(v.field)
   if(macro&&v.field&&localUI&&!failed)localUI.paint(r)
   if(wait)watch=setTimeout(async()=>{
      if(!$('modal').open||$('recordView')?.dataset.run!==r.run)return
      try{
        const updated=await api('record?run='+r.run)
        if($('modal').open&&$('recordView')?.dataset.run===r.run){
          const scroll=$('modal').scrollTop
          showRecord(updated)
          if(updated.state==='running')$('modal').scrollTop=scroll
        }
      }catch(err){notice(err.message)}
   },1300)
 }
 async function compare(){
   const b=record,a=await api('record?run='+b.previous)
   if(!$('modal').open||$('recordView')?.dataset.run!==b.run)return
   const {changed,outputs}=compareNumeric(a,b)
   const row=r=>esc(r.started.replace('T',' ')+'　'+(r.result.source||'未登记参数来源'))
   const section=(title,rows)=>tableHtml({headers:[title,'单位','上次','本次','本次 − 上次'],rows})
   screen(b.plugin.name+' · 试算对比',`<p>上次　${row(a)}<br>本次　${row(b)}</p>
     <div class="from-design">同一设计版本与插件指纹。${changed.length===0?'输入完全一致。':
       changed.length===1?'只有一项数值输入改变。':'多项输入同时改变，不能将输出差异归因于单一参数。'}</div>
     ${changed.length?section('变化的输入',changed):''}
     ${section('计算结果',outputs)}
     <div class="actions">${local('history','实验记录')}${local('record:'+a.run,'查看上次')}${local('record:'+b.run,'返回本次','btn primary')}</div>`)
 }
 function trace(data){
   const [titles,...rows]=data.csv.trim().split(/\r?\n/).filter(l=>l.trim())
   const cell=x=>x.trim().replace(/^"(.*)"$/,'$1').trim()
   const fields=titles.split(',').map(cell)
   const values=k=>rows.map(l=>Number(cell(l.split(',')[fields.indexOf(k)]??'')||NaN))
   const steps=values('step')
   if(steps.length<2||!steps.every(Number.isFinite))return ''
   function spark(key,label,log){
     if(!fields.includes(key))return ''
     const v=values(key)
     if(!v.every(Number.isFinite))return `<div class="spark">${label}有缺测，未绘制该曲线。</div>`
     const yv=log&&v.every(x=>x>0)?v.map(x=>Math.log10(x)):v
     const lo=Math.min(...yv), hi=Math.max(...yv), first=steps[0],span=steps.at(-1)-first
     if(!Number.isFinite(hi-lo)||!Number.isFinite(span)||span<=0)return ''
     const line=yv.map((y,i)=>`${i?'L':'M'}${6+268*((steps[i]-first)/span)} ${hi===lo?39:70-60*((y-lo)/(hi-lo))}`).join('')
     return `<div class="spark"><div class="between"><b>${label}${yv!==v?' · 对数轴':''}</b><small>${v[0].toPrecision(3)} → ${v.at(-1).toPrecision(3)}</small></div>
     <svg viewBox="0 0 280 82" role="img" aria-label="${label}随步数变化"><path d="M6 10H274M6 40H274M6 70H274" stroke="var(--line)" stroke-dasharray="3 3"/>
     <path d="${line}" fill="none" stroke="${log?'var(--blue)':'var(--amber)'}" stroke-width="2.2"/></svg>
     <div class="between"><small>步 ${first}</small><small>步 ${steps.at(-1)}</small></div></div>`
   }
   if(data.field==='convection')return `<div class="sparkGrid">
     ${spark('residual','热场残差',true)}${spark('quantity','热流',false)}
     ${spark('flow_residual','流场残差',true)}${spark('flow_quantity','流量',false)}</div>`
   return `<div class="sparkGrid">${spark('residual','残差',true)}${spark('quantity','目标量',false)}</div>`
 }
 async function action(arg){
   if(['question','revise'].includes(arg)&&!canEdit())throw Error('请先打开可编辑的研究。')
   if(arg==='stop'&&(!item||item.lifecycle==='deleted'))throw Error('请先恢复研究。')
   if(arg==='stop')return pilotUI.stop(record.run)
   clearTimeout(watch)
   const [op,k]=arg.split(':')
   if(!index||['library','open','meso','monitor','repeat','check','history'].includes(op))index=await api('plugins')
   switch(op){
   case 'library':library();break
   case 'comsol-example':await comsolUI.example(k);break
   case 'mpi-example':{
     if(!Object.hasOwn(mpiCases,k))throw Error('未找到介观算例。')
     const [topic,name,question,inputs={}]=mpiCases[k]
     await entry.open(topic,false,null,{name,question,inputs})
     break
   }
   case 'template':{
     if(Object.hasOwn(components,k)){
       const [name,question,inputs]=components[k]
       await entry.open(k,false,null,{name,question,inputs,source:'演示数据 · 仅含示例工况与目标，未提供实测记录。'})
     }else await entry.open(k)
     break
   }
   case 'open':tools();break
   case 'meso':tools('meso');break
   case 'curve':{
     const c=record.result.cases[Number(k)]
     screen('第 '+(Number(k)+1)+' 组 · 速度场监测',`<p>H = ${c.height}　·　${c.steps} 步　·　${c.mode==='sync'?'补同步':'原顺序'}</p>
       <p class="sub">这里的残差是相邻窗的速度场相对 L2 变化。目标量为流体格点平均轴向速度，单位为格距 / 时间步。</p>
       ${trace({csv:c.monitor_text})}
       <p>末窗变化 ${esc(c.drift.toPrecision(5))}，相对解析速度误差 ${esc((100*c.error).toPrecision(5))}%。</p>
       <p class="sub">通用诊断复查末三点变化，使用的窗口与本基准末窗判据不同。</p>
       <div class="actions">${local('record:'+record.run,'返回排查')}${canEdit()?local('inspect:'+k,'带入收敛诊断','btn primary'):''}</div>`)
     break
   }
   case 'inspect':{
     const c=record.result.cases[Number(k)]
     choose('monitor',{plugin:getPlugin('monitor'),inputs:{csv:c.monitor_text,field:'flow',mode:'steady',rtol:1e-5,balance_tol:1e-6,
        lower_bound:.999999,upper_bound:1.000001,source:`平行板排查 ${record.run} · 第 ${Number(k)+1} 组 · 轴向速度均值（格子单位）`}})
     break
   }
   case 'monitor':choose('monitor');break
   case 'station':await openItem(k);choose('copper-pcm');break
   case 'new':editor(true,k);break
   case 'check':case 'plugin':await choose(k);break
   case 'repeat':await choose(k,record);break
   case 'layer':tools(k);break
   case 'history':await history();break
   case 'compare':await compare();break
   case 'record':showRecord(await api('record?run='+k));break
   case 'sample':{
     if($('analysisField').value==='phase'&&k!=='monitor-transient')break
     $('logs').value=index.examples[k]
     $('dataSource').value=samples[k]
     $('analysisMode').value=k==='monitor-transient'?'transient':'steady'
     break
   }
   case 'import':$('logFile').click();break
   case 'guide':screen('开发者说明',`<p>在 plugins 下新建一个目录，放入 plugin.json 与 run.py。每个插件选定一个物理层级，声明版本、输入、单位和输出。</p><p>可参考 axis-projection。运行前审查源码，使用 python plugin_host.py enable 插件编号 启用。内容变化后需重新审核。扩展以当前用户身份运行，请仅启用可信代码。</p><p>完整约定见 docs/plugins.md。</p>${local('open','返回工具与扩展')}`);break
   case 'export':{
      const link=document.createElement('a')
      link.href=URL.createObjectURL(new Blob([JSON.stringify(record,null,2)],{type:'application/json'}))
      link.download=record.plugin.id+'-'+record.run.slice(0,8)+'.json';link.click()
      setTimeout(()=>URL.revokeObjectURL(link.href),2000);break
   }
   case 'question':case 'revise':{
     const v=record.result
     const {csv,...params}=record.inputs
     const p=record.plugin
     const conditions=solver(p.id)?solver(p.id).summary(record):
       p.mode==='numeric'?p.inputs.map(a=>a.label+' '+params[a.key]+' '+a.unit).join('，'):
       p.mode==='design'?params.source:JSON.stringify(params)
     const text=[op==='revise'?`请根据以下 COMSOL 实验 ${record.run} 复核建模方案，保留原研究目标，调整不合适的几何、边界或网格后重新求解，读取结果并比较变化。`:
       ['comsol-macro','comsol-model'].includes(p.id)?`请只分析本版已有的 COMSOL 实验 ${record.run}，不启动新计算。请核对数值误差、模型假设和适用范围，并建议下一组网格对照。`:
       `针对「${p.name}」v${p.version} 在设计第 ${record.revision} 版的独立检查，请区分已验证的现象、尚未排除的原因和最低成本的下一组单变量对照。不要把基准当作当前设计的性能。`,
       v.source,conditions,v.title,v.detail,...(v.warnings||[]),...(v.findings||[]),v.next,v.table&&JSON.stringify(v.table)].filter(Boolean).join('\n')
     $('modal').close()
     $('question').value=text.slice(0,7600);$('question').focus();break
   }
   }
 }
 async function openRecord(r,fromStudy){
   index=await api('plugins')
   showRecord(r,fromStudy)
 }
 async function openCompute(plugin,inputs={}){
   if(!canEdit()||solver(plugin)?.binding(item)?.plugin!==plugin)throw Error('请先打开与本机算例匹配的研究版本。')
   const project=item
   const catalog=await api('plugins')
   if(item!==project||!canEdit())throw Error('当前研究已切换，请重新核对计算设置。')
   clearTimeout(watch)
   index=catalog
   await choose(plugin,null,inputs)
 }
 return {action,openRecord,openCompute}
})()
