// Dedicated COMSOL projects and optional comparisons use the same local experiment journal.
const comsolUI=(()=>{
 const models={
   heat:{name:'平板导热',question:'求解平板稳态温度场，复核最高温度与热量收支。',
     scope:'底面居中施加热流，上表面对环境散热，左右两端绝热。',
     fields:['k_w_mk','flux_w_m2','fraction','h_w_m2k','inlet_c']},
   flow:{name:'平行板流动',question:'按给定压差计算充分发展层流，比较速度剖面和解析流量。',
     scope:'两壁无滑移，以压差除以通道长度得到驱动梯度。仅求解充分发展流的轴向速度。',
     fields:['dp_pa','mu_mpa_s']},
   channel:{name:'通道受热',question:'用充分发展速度分布计算通道受热，核对出口温度和热量收支。',
     scope:'按压差给定抛物线速度剖面，底壁居中加热，顶壁绝热。求解稳态温度场。',
     fields:['dp_pa','mu_mpa_s','inlet_c','capacity_j_m3k','k_w_mk','flux_w_m2','fraction']}
 }
 const fields={
   length_mm:['长度','mm',.001,1e6],height_mm:['高度','mm',.001,1e6],
   nx:['沿长度方向','单元数',2],ny:['沿高度方向','单元数',2],
   k_w_mk:['导热系数','W/(m·K)',1e-5,1e5],
   flux_w_m2:['加热区热流密度','W/m²',1e-6,1e9],
   h_w_m2k:['表面换热系数','W/(m²·K)',1e-5,1e8],
   inlet_c:['入口温度','°C',-273.14,1e4],fraction:['加热长度占比','0.001 至 1',.001,1],
   dp_pa:['压差','Pa',1e-9,1e8],mu_mpa_s:['动力黏度','mPa·s',1e-5,1e9],
   capacity_j_m3k:['体积热容','J/(m³·K)',1,1e9]
 }
 const names={heat:models.heat.name,flow:models.flow.name,channel:models.channel.name}
 const number=x=>Number.isFinite(x)?String(+x.toPrecision(7)):'—'
 function binding(p){
   const cap=p?.result?.compute
   return cap?.plugin==='comsol-macro'&&Object.hasOwn(models,cap.defaults?.model)?cap:null
 }
 function finishedLabel(verified){
   return verified===false||verified===0?'数值待复核':'试算完成'
 }
 function example(goal){
   if(!Object.hasOwn(models,goal))throw Error('未找到对应的 COMSOL 模型。')
   const {name,question}=models[goal]
   return entry.open('comsol',false,null,{name:'COMSOL · '+name,question,
     inputs:{goal,length_mm:60,height_mm:10,nx:60,ny:20},
     source:'独立示例 · 未指定的参数采用模型建议值，请按实际工况复核。'})
 }
 function coreOptions(count,selected,recommended){
   const auto=recommended?`自动 · ${number(recommended)} 核`:'自动'
   // Before preflight the saved count may exceed this machine's capacity.
   const choices=count?Array.from({length:count},(_,i)=>i+1):selected?[selected]:[]
   return `<option value="0">${auto}</option>`+choices.map(n=>
     `<option value="${n}"${n===selected?' selected':''}>${n} 核</option>`).join('')
 }
 const label=(key,model)=>key==='inlet_c'&&model==='heat'?'环境温度':fields[key][0]
 function form(previous={},project){
   const cap=binding(project),d={...cap.defaults,...previous},model=cap.defaults.model
   const input=key=>{
     const [,unit,min,max]=fields[key]
     return `<label>${label(key,model)} <small>${unit}</small>
       <input name="${key}" type="number" required min="${min}"${max==null?'':` max="${max}"`}
         step="${max==null?1:'any'}" value="${Number.isFinite(d[key])?d[key]:''}"></label>`
   }
   const n=Number.isInteger(d.cores)&&d.cores>0?d.cores:0
   return `${cap.reference?`<div class="checkrow amber"><b>独立对照</b><p>${esc(cap.scope)}</p></div>`:''}
    <fieldset class="comsolSettings">
      <legend>${names[model]} · 二维稳态</legend>
      <p class="sub">${models[model].scope}</p>
      <div class="comsolInputs">${['length_mm','height_mm',...models[model].fields].map(input).join('')}</div>
      <h3>网格与计算资源</h3>
      <div class="comsolInputs">${input('nx')}${input('ny')}<label>本机核心数<select name="cores">${coreOptions(0,n)}</select></label></div>
    </fieldset>
    <div id="comsolPlan" class="pilotProgress" aria-live="polite"></div>
    <small>修改试算条件只影响本次实验。求解时将使用本机 COMSOL 许可，完成后可下载模型和采样数据。</small>`
 }
 function values(form,cap){
   const {model}=cap.defaults
   const inputs={model}
   for(const key of [...Object.keys(fields),'cores']){
     const control=form.elements[key]
     inputs[key]=control?+control.value:cap.defaults[key]
   }
   if(cap.reference)inputs.reference=true
   return inputs
 }
 function planKey(form,p){
   const cap=binding(p)
   if(!cap)return ''
   const data=values(form,cap)
   if(cap.reference)data.reference=1
   return 'comsol-plan?'+new URLSearchParams({id:p.id,revision:p.revision,...data})
 }
 function setup(form,p){
   const panel=$('comsolPlan'),button=form.querySelector('button[type=submit]'),f=form.elements
   let serial=0,timer
   function pending(){
     clearTimeout(timer)
     delete form.dataset.comsolReady
     button.disabled=true
     panel.textContent=form.checkValidity()?'正在检查 COMSOL、网格和可用核心…':'请核对输入范围，网格每个方向至少需要 2 个单元。'
     return ++serial
   }
   async function refresh(){
     const ticket=pending()
     if($('labForm')!==form||!form.checkValidity())return
     const key=planKey(form,p)
     const current=()=>ticket===serial&&$('labForm')===form&&key===planKey(form,p)
     try{
       const plan=await api(key)
       if(!current())return
       const selected=+f.cores.value
       if(selected>plan.max_cores){
         panel.textContent='当前可用核心数少于上次设置，请重新选择核心数或自动分配。'
         return
       }
       f.cores.innerHTML=coreOptions(plan.max_cores,selected,plan.recommended)
       const elements=+f.nx.value*+f.ny.value
       const memory=Number.isFinite(plan.estimated_bytes)?` · 预估内存 ${(plan.estimated_bytes/2**30).toFixed(2)} GiB`:''
       panel.innerHTML=`<div class="between"><b>${esc(plan.reason||`分配 ${number(plan.cores)} 核`)}</b>
         <small>可用 ${number(plan.max_cores)} 核</small></div>
         <small>${elements.toLocaleString('zh-CN')} 个四边形单元${memory}</small>
         ${!plan.ready?`<p class="msg">${esc(plan.detail||'COMSOL 环境未就绪。')}</p>`:''}`
       if(plan.ready){form.dataset.comsolReady=key;button.disabled=false}
     }catch(error){if(current())panel.textContent=error.message}
   }
   form.oninput=()=>{pending();timer=setTimeout(refresh,250)}
   form.onchange=()=>{if(form.dataset.comsolReady!==planKey(form,p))return refresh()}
   return refresh()
 }
 function read(form,p){
   if(!binding(p)||!form.checkValidity()||form.dataset.comsolReady!==planKey(form,p))throw Error('请先核对 COMSOL 计算设置。')
   return values(form,binding(p))
 }
 const metrics={
   min_c:['最低采样温度','°C'],max_c:['最高温度','°C'],mean_c:['平均温度','°C'],top_c:['顶面平均温度','°C'],
   outlet_c:['出口混合杯温度','°C'],input_w_m:['单位宽度输入热功率','W/m'],output_w_m:['单位宽度输出热功率','W/m'],
   balance_error:['收支相对误差','%'],load_error:['加热功率相对误差','%'],
   reference_max_c:['最高温度解析值','°C'],abs_error_k:['最高温度绝对误差','K'],
   peak_m_s:['峰值速度','m/s'],mean_m_s:['平均速度','m/s'],flow_m2_s:['单位宽度流量','m²/s'],
   reference_peak_m_s:['峰值速度解析值','m/s'],reference_flow_m2_s:['单位宽度流量解析值','m²/s'],
   flow_error:['流量相对误差','%'],profile_error:['速度剖面相对 L2 误差','%']
 }
 function readings(v){
   return Object.entries(metrics).filter(([key])=>Number.isFinite(v.metrics?.[key])).map(([key,[name,unit]])=>{
     const x=v.metrics[key]
     return [name,unit==='%'?number(100*x)+'%':number(x)+' '+unit]
   })
 }
 function config(r){
   const i=r.inputs
   return `${i.reference?'独立对照 · ':''}${names[i.model]||'二维稳态'} · ${number(i.length_mm)} × ${number(i.height_mm)} mm · ${number(i.nx)} × ${number(i.ny)} 单元 · ${number(r.result?.cores??i.plan?.cores)} 核`
 }
 function summary(r){
   const i=r.inputs
   const parameters=(models[i.model]?.fields||[]).map(k=>`${label(k,i.model)} ${number(i[k])}${k==='fraction'?'':' '+fields[k][1]}`)
   return [`COMSOL ${config(r)}`,parameters.join('，'),readings(r.result).map(a=>a.join(' ')).join('，')].join('\n')
 }
 function samples(r){
   const f=r.result?.field
   return {width:f?.nx,height:f?.ny,[r.inputs.model==='flow'?'axialSpeed':'temperatureC']:f?.values}
 }
 function downloads(run){
   if(!/^[a-f0-9]{32}$/.test(run))return ''
   const link=(file,title)=>`<a href="/api/comsol-file?run=${run}&amp;file=${file}" download>${title}</a>`
   return `<div class="row comsolDownloads">${link('result.mph','下载模型 .mph')}${link('field.csv','下载采样场 .csv')}</div>`
 }
 function report(r,editable,stopping){
   const v=r.result||{},running=r.state==='running',done=r.state==='finished'&&v.ok
   const rows=done?readings(v):[]
   const fig=done&&rbcUI.preview(samples(r),r.inputs.length_mm,r.inputs.height_mm)
   const stop=running&&editable?`<button type="button" class="btn" id="pilotStop" data-act="lab/stop" ${stopping?'disabled':''}>${stopping?'已请求停止':'停止计算'}</button>`:''
   const elapsed=v.solve_seconds>0?`<small>求解耗时 ${number(v.solve_seconds)} 秒</small>`:''
   return `<div class="pilotProgress rbcRun">
      <div class="between"><b>${esc(config(r))}</b>${stop}${elapsed}</div>
      ${running?`<progress aria-label="正在计算"></progress><b>${esc(v.stage||'等待求解器启动')}</b>`:''}
      <p>${esc(v.detail||'')}</p>
      ${r.inputs.reference?'<p class="msg">独立对照仅供核查模型，不能替代项目工况的验证。</p>':''}
      ${running?'<small>关闭面板后计算会继续，可从实验记录查看进度。</small>':''}
    </div>
    ${fig?`${fig}<small>采样点 ${number(v.field.nx)} × ${number(v.field.ny)}，横向为长度，纵向为高度。完整有限元解保存在模型文件中。</small>`:''}
    ${done?downloads(r.run):''}
    ${rows.length?`<div class="scrollTable"><table class="comsolMetrics"><thead><tr><th>检查项</th><th>计算值</th></tr></thead><tbody>
      ${rows.map(([name,value])=>`<tr><td>${name}</td><td>${value}</td></tr>`).join('')}</tbody></table></div>`:''}
    ${(v.warnings||[]).map(s=>`<p class="msg">${esc(s)}</p>`).join('')}
    <details><summary>输入与运行依据</summary><small>插件 SHA-256</small><code>${esc(r.plugin.fingerprint)}</code>
      ${v.model_sha256?`<small>模型源码 SHA-256</small><code>${esc(v.model_sha256)}</code>`:''}
      <small>试算参数与运行设置</small><code>${esc(JSON.stringify(r.inputs,null,2))}</code>
      <small>本机运行目录</small><code>.runtime/comsol-macro/${esc(r.run)}</code></details>`
 }
 function paint(r){rbcUI.paint(samples(r))}
 return {models,example,binding,form,setup,read,report,paint,summary,finishedLabel}
})()
