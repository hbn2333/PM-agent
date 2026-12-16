// Local MPI solvers share the same project binding, grid planner and experiment journal.
const rbcUI=(()=>{
 const names={'rbc-mpi':'通道对流','poiseuille-mpi':'泊肃叶流','heat-mpi':'导热','mass-mpi':'传质','phase-mpi':'相变','kelvin-mpi':'Kelvin 周期骨架'}
 const modes={conduction:'纯导热校验',convection:'浮力对流',forced:'强制对流',mixed:'混合对流'}
 const modeName=mode=>Object.hasOwn(modes,mode)?modes[mode]:null
 const driven=mode=>mode==='forced'||mode==='mixed'
 const partitionAxis=plugin=>plugin==='kelvin-mpi'?'z':'x'
 const number=x=>Number.isFinite(x)?String(+x.toPrecision(6)):'—'
 const percent=x=>Number.isFinite(x)?number(x*100)+'%':'—'
 const supports=id=>Object.hasOwn(names,id)
 function binding(p){
   const {compute,benchmark}=p?.result||{}
   if(compute)return supports(compute.plugin)?compute:null
   const plugin=benchmark?.local_solver
   if(!supports(plugin))return null
   const {grid,nu,umax}=benchmark
   return {plugin,defaults:{width:grid?.[0],height:grid?.[1],nu,umax}}
 }
 const option=(v,label,selected)=>`<option value="${v}"${selected===v?' selected':''}>${label}</option>`
 function processOptions(n,selected,auto){
   return option(0,auto?`自动 · ${number(auto)} 进程`:'自动',selected)+
     Array.from({length:n},(_,i)=>option(i+1,`${i+1} 进程`,selected)).join('')
 }
 const fluid={
   nu:['格子运动黏度 ν',.02,.3,.1],
   umax:['目标中心速度',.001,.08,.03]
 }
 const diffusion={diffusivity:['格子扩散率',.005,.3,.1]}
 const params={
   'rbc-mpi':{},'kelvin-mpi':{},'poiseuille-mpi':fluid,'heat-mpi':diffusion,'mass-mpi':diffusion,
   'phase-mpi':{...diffusion,latent:['无量纲潜热比',.01,100,1]}
 }
 function steps(plugin,mode,h,nu){
   if(plugin==='kelvin-mpi')return 6000
   if(plugin==='rbc-mpi'&&mode==='conduction')return 500
   const n=plugin==='poiseuille-mpi'?100000*(h/64)**2*.1/nu:
      plugin==='rbc-mpi'?20*h*h:20000*(h/64)**2
   return Math.min(500000,Math.max(1000,1000*Math.round(n/1000)))
 }
 function form(previous={},project){
   const {plugin,defaults={},reference,scope}=binding(project)
   const rb=plugin==='rbc-mpi',kelvin=plugin==='kelvin-mpi'
   const fixed=!reference&&driven(defaults.mode)
   const choices=fixed?[defaults.mode]:['conduction','convection']
   const mode=choices.includes(previous.mode)?previous.mode:choices.includes(defaults.mode)?defaults.mode:choices[0]
   const h=previous.height??defaults.height??(rb?100:64)
   const w=previous.width??(previous.height!=null?2*h:defaults.width??2*h)
   const count=previous.processes??defaults.processes
   const n=Number.isSafeInteger(count)&&count>0?count:0
   const suggested=steps(plugin,mode,h,previous.nu??defaults.nu??.1)
   const total=previous.max_steps??(previous.mode!=null||previous.height!=null||previous.nu!=null?suggested:defaults.max_steps??suggested)
   const input=(name,value,min,max,step=1)=>`<input name="${name}" type="number" required min="${min}"${max==null?'':` max="${max}"`} step="${step}" value="${Number.isFinite(value)?value:''}">`
   const grid=kelvin?`<label class="mpiMode">三维周期网格 · 每条边的格点数${input('size',previous.size??defaults.size??32,4)}</label>`:
     `<div class="between mpiGridHeader"><b>二维网格</b><label><input type="checkbox" name="ratio"${w===2*h?' checked':''}>按高度保持宽高比 2∶1</label></div>
      <label>宽度 · x 方向${input('width',w,4)}</label>
      <label>高度 · y 方向${input('height',h,4)}</label>`
   const controls=Object.entries(params[plugin]).map(([name,[title,min,max,def]])=>
     `<label>${title} <small>${min} 至 ${max}</small>${input(name,previous[name]??defaults[name]??def,min,max,'any')}</label>`).join('')
   return `${reference?`<div class="checkrow amber"><b>独立对照 · 不能替代当前项目的计算结果</b>${scope?`<p>${esc(scope)}</p>`:''}</div>`:''}
   <fieldset class="rbcSettings">
     ${grid}
     ${rb?`<label class="mpiMode">计算模式<select name="mode"${fixed?' disabled':''}>${choices.map(v=>option(v,modes[v],mode)).join('')}</select></label>`:controls}
     <label>MPI 进程数<select name="processes">${processOptions(n,n)}</select></label>
     <label>目标步数 <small>100 至 500000</small>${input('max_steps',total,100,500000)}</label>
   </fieldset>
   <div id="rbcPlan" class="pilotProgress" aria-live="polite"></div>
   <small>${rb?'调整网格时会重新换算格子参数。':''}达到目标步数只表示本次试算结束，仍需检查收敛性。</small>`
 }
 const axisLabel=x=>['x','y','z'].includes(x)?x.toUpperCase():'—'
 function physics(plugin,plan,mode){
   if(plugin==='kelvin-mpi'){
     const labels={pitch_mm:'周期边长',ratio:'杆径比',axis:'驱动方向'}
     const assumed=plan.assumed?.length?`<br>默认采用建议值的参数为${plan.assumed.map(k=>esc(Object.hasOwn(labels,k)?labels[k]:k)).join('、')}。`:''
     return `${number(plan.size)}³ 网格　周期边长 ${number(plan.pitch_mm)} mm　杆径比 ${number(plan.ratio)}　${axisLabel(plan.axis)} 向驱动
       <br>格距 ${number(plan.spacing_um)} µm，名义杆径占 ${number(plan.ratio*plan.size)} 格。变更几何或驱动方向需编辑研究条件。${assumed}`
   }
   if(plugin==='poiseuille-mpi')return `Re = ${number(plan.re)}（按解析平均速度）　<span>格子体力 = ${number(plan.force)}</span>
     <br>水平周期，上下板无滑移。对照解析速度剖面、质量漂移和末窗残差。`
   if(plugin==='rbc-mpi'){
     const hint=mode==='conduction'?'本次关闭浮力（Ra = 0），检查上下板 Nu 是否接近 1。':
       mode==='convection'?'本次开启浮力，观察上下板 Nu 随步数的变化。':
       `${mode==='mixed'?'同时开启水平驱动与浮力':'开启水平驱动，关闭浮力'}，目标平均速度 ${number(plan.target_speed)}，格子体力 ${number(plan.force)}。`
     const re=driven(mode)?`目标 Re = ${number(plan.re)}　`:''
     return `${re}Ra = ${mode==='forced'||mode==='conduction'?0:number(plan.ra)}　Pr = ${number(plan.pr)}　<span>格子热扩散率 α = ${number(plan.alpha)}</span><br>${hint}`
   }
   return `水平周期，下板${plugin==='mass-mpi'?'浓度':'温度'}为 1，上板为 0。${plugin==='phase-mpi'?'初始固相温度为 0，熔点为 0.5。':'对照稳态线性分布与上下板通量。'}`
 }
 function describe(plan,plugin,mode){
   const {cpu,processes,reason,recommended}=plan
   const physical=cpu.physical?`${number(cpu.physical)} 个物理核（可用 ${number(cpu.usable)} 核）`:
     `物理核数未知，保守估算可用 ${number(cpu.usable)} 核`
   return `<div class="between"><b>${plan.auto?'自动分配':'手动指定'} ${number(processes)} 进程 · 沿 ${partitionAxis(plugin)} 方向分 ${number(processes)} ${plugin==='kelvin-mpi'?'层':'条带'}</b>
     <small>经验建议 ${number(recommended)} 进程，可手动调整</small></div>
     <p>${physical} · ${number(cpu.logical)} 个逻辑处理器（可用 ${number(cpu.available)} 个）</p>
     <small>${esc(reason||'')}</small>
     <div class="rbcBoundary">${physics(plugin,plan,mode)}</div>${!plan.ready?`<p class="msg">${esc(plan.detail||'计算环境未就绪。')}</p>`:''}`
 }
 function values(f,{plugin,reference}){
   const inputs=plugin==='kelvin-mpi'?{size:+f.size.value}:{width:+f.width.value,height:+f.height.value}
   inputs.processes=+f.processes.value
   if(plugin==='rbc-mpi')inputs.mode=f.mode.value
   for(const key of Object.keys(params[plugin]))inputs[key]=+f[key].value
   if(reference)inputs.reference=true
   return inputs
 }
 function planKey(f,p){
   const target=binding(p)
   if(!target)return ''
   const data=values(f,target)
   if(data.reference)data.reference=1
   return target.plugin.slice(0,-4)+'-plan?'+new URLSearchParams({id:p.id,revision:p.revision,...data})
 }
 function invalid(f,plugin){
   if(plugin==='kelvin-mpi')return Number.isSafeInteger(+f.size.value)&&+f.size.value>=4?null:'每边格点数需为至少 4 的整数。'
   if(![+f.width.value,+f.height.value].every(n=>Number.isSafeInteger(n)&&n>=4))return '宽度与高度都需填写至少为 4 的整数。'
   for(const [name,[title,min,max]] of Object.entries(params[plugin])){
     const n=+f[name].value
     if(!Number.isFinite(n)||n<min||n>max)return `${title}需在 ${min} 至 ${max} 之间。`
   }
 }
 function setup(form,p){
   const f=form.elements, panel=$('rbcPlan'), submit=form.querySelector('button[type=submit]')
   const {plugin}=binding(p)
   const recommended=()=>steps(plugin,f.mode?.value,+f.height?.value,+f.nu?.value)
   let request=0, timer, suggestion=recommended()
   function pending(){
     clearTimeout(timer)
     submit.disabled=true
     delete form.dataset.rbcReady
     panel.textContent=invalid(f,plugin)||'正在读取本机核心数并计算分区…'
     return ++request
   }
   async function refresh(fallback=false){
     const ticket=pending()
     if(invalid(f,plugin)||$('labForm')!==form)return
     const key=planKey(f,p)
     try{
       const plan=await api(key)
       if(ticket!==request||$('labForm')!==form||key!==planKey(f,p))return
       const selected=+f.processes.value
       if(selected>0&&selected>plan.max_processes){
         f.processes.value='0'
         return refresh(true)
       }
       f.processes.innerHTML=processOptions(plan.max_processes,selected,plan.recommended)
       panel.innerHTML=(fallback?'<p class="msg">原进程数无法使用，已切回自动分配。请核对后再开始。</p>':'')+describe(plan,plugin,f.mode?.value)
       if(plan.ready){
         form.dataset.rbcReady=key
         submit.disabled=false
       }
     }catch(error){
       if(ticket!==request||$('labForm')!==form)return
       if(+f.processes.value>0){
         f.processes.value='0'
         return refresh(true)
       }
       panel.textContent=error.message
     }
   }
   function update(name){
     if(name==='width')f.ratio.checked=false
     if((name==='ratio'||name==='height')&&f.ratio.checked&&+f.height.value>=4)f.width.value=String(+f.height.value*2)
     if(!invalid(f,plugin)){
       const next=recommended()
       if(+f.max_steps.value===suggestion)f.max_steps.value=String(next)
       suggestion=next
     }
   }
   const fields=plugin==='kelvin-mpi'?['size']:['width','height',...Object.keys(params[plugin])]
   for(const name of fields){
     f[name].oninput=()=>{
       update(name)
       pending()
       timer=setTimeout(()=>refresh(),280)
     }
     f[name].onchange=()=>{
       update(name)
       if(form.dataset.rbcReady!==planKey(f,p))return refresh()
     }
   }
   if(f.mode)f.mode.onchange=()=>{update('mode');return refresh()}
   if(f.ratio)f.ratio.onchange=()=>{update('ratio');return refresh()}
   f.processes.onchange=()=>refresh()
   return refresh()
 }
 function read(form,p){
   const f=form.elements, target=binding(p)
   if(!target||form.dataset.rbcReady!==planKey(f,p)||invalid(f,target.plugin))throw Error('请先核对本版的本机计算设置。')
   const inputs=values(f,target)
   inputs.max_steps=+f.max_steps.value
   return inputs
 }

 function curve(history,plugin){
   const flow=plugin==='poiseuille-mpi'
   const [a,b,label,left,right,caption]=plugin==='kelvin-mpi'?
     ['mean_velocity','max_speed','格子速度','平均速度','最大速度','平均速度与最大速度随步数变化']:flow?
     ['profile_error','residual','误差与残差 · 对数刻度','剖面误差','残差','相对误差和残差随步数变化']:
     plugin==='rbc-mpi'?['nu_bottom','nu_top','努塞尔数 Nu','下板','上板','上下板 Nu 随计算步数变化']:
     plugin==='phase-mpi'?['mean','liquid_fraction','平均温度与液相率','平均温度','液相率','平均温度与液相率随计算步数变化']:
     ['lower_flux','upper_flux','壁面通量','下板','上板','上下板通量随计算步数变化']
   const rows=history.filter(t=>[t.step,t[a],t[b]].every(Number.isFinite))
   if(rows.length<2)return ''
   const first=rows[0].step,last=rows.at(-1).step
   if(last<=first)return ''
   const scale=x=>flow?Math.log10(Math.max(1e-16,x)):x
   let low=Infinity, high=-Infinity
   for(const t of rows){
     low=Math.min(low,scale(t[a]),scale(t[b]))
     high=Math.max(high,scale(t[a]),scale(t[b]))
   }
   if(flow){
     low=Math.floor(low)
     high=Math.max(low+1,Math.ceil(high))
   }
   const mid=(low+high)/2, radius=flow?(high-low)/2:Math.max(Math.abs(mid)*.005,1e-9,.56*(high-low))
   const labelAt=x=>flow?(+Math.pow(10,x).toPrecision(2)).toExponential():number(x)
   const path=key=>rows.map((t,i)=>`${i?'L':'M'}${(500*(t.step-first)/(last-first)).toFixed(2)} ${(50-50*(scale(t[key])-mid)/radius).toFixed(2)}`).join('')
   return `<div class="spark rbcCurve"><div class="between">
     <b>${label}</b><span>${left} <i></i>　${right} <i class="top"></i></span></div>
     <div class="rbcChart">
     <div>${[1,0,-1].map(v=>`<span>${labelAt(mid+v*radius)}</span>`).join('')}</div>
     <svg viewBox="0 0 500 100" preserveAspectRatio="none" role="img" aria-label="${caption}">
     <path d="M0 0H500M0 50H500M0 100H500" stroke="var(--line)" stroke-dasharray="4 4"/>
     <g stroke-width="2.5" fill="none"><path d="${path(a)}" stroke="var(--accent)" vector-effect="non-scaling-stroke"/>
     <path d="${path(b)}" stroke="var(--blue)" stroke-dasharray="7 5" vector-effect="non-scaling-stroke"/></g>
     </svg><div class="between"><span>${first} 步</span><span>${last} 步</span></div></div>
     ${flow&&rows.some(t=>Math.min(t[a],t[b])<1e-16)?'<small>小于 10⁻¹⁶ 的数值显示在 10⁻¹⁶ 处。</small>':''}</div>`
 }

 function profile(v,height){
   if(!Array.isArray(v.profile)||!(height>0))return ''
   const rows=v.profile.filter(t=>[t.y,t.u,t.exact].every(Number.isFinite))
   if(rows.length<2)return ''
   let low=0,high=0
   for(const t of rows){low=Math.min(low,t.u,t.exact);high=Math.max(high,t.u,t.exact)}
   if(high<=low)return ''
   const x=s=>((s-low)/(high-low)*300).toFixed(2),y=t=>(160*(1-t.y/height)).toFixed(2)
   const path=rows.map((t,i)=>`${i?'L':'M'}${x(t.exact)} ${y(t)}`).join('')
   const stride=Math.ceil(rows.length/32)
   const points=rows.filter((_,i)=>i%stride===0||i===rows.length-1)
   return `<div class="spark flowProfile">
     <div class="between"><b>速度剖面</b><small>● 数值　<span>━ 解析</span></small></div>
     <div class="rbcChart"><div><span>${number(height)}</span><span>y</span><span>0</span></div>
       <svg viewBox="0 0 300 160" preserveAspectRatio="none" role="img" aria-label="轴向格子速度沿高度的数值和解析剖面">
       <path d="M0 0H300M0 80H300M0 160H300" stroke="var(--line)" stroke-dasharray="4 4"/>
       <path d="${path}" fill="none" stroke="var(--blue)" stroke-width="2.2" vector-effect="non-scaling-stroke"/>
       <g fill="var(--accent)">${points.map(t=>`<circle cx="${x(t.u)}" cy="${y(t)}" r="2.3"><title>y = ${number(t.y)}　数值 ${number(t.u)}　解析 ${number(t.exact)}</title></circle>`).join('')}</g>
       </svg>
       <div class="between"><span>${number(low)}</span><span>uₓ</span><span>${number(high)}</span></div>
     </div>
   </div>`
 }
 function flowTable(last,height,umax){
   if(!last||!(height>0&&umax>0))return ''
   const mean=umax*2/3, peak=umax*(height%2?1:1-1/height**2)
   const rows=[['最大节点速度',peak,last.max_speed],['平均速度',mean,last.mean_speed],['单位深度流量',mean*height,last.flow_rate]]
   return `<div class="scrollTable"><table><thead><tr><th>格子单位</th><th>解析值</th><th>计算值</th></tr></thead>
     <tbody>${rows.map(([label,u,v])=>`<tr><td>${label}</td><td>${number(u)}</td><td>${number(v)}</td></tr>`).join('')}</tbody></table></div>
     <small>最大节点速度按半格壁面取样。平均速度和流量采用连续解析解。</small>`
 }

 const maps={
   temperature:{name:'温度 · 无量纲',colors:[[42,82,176],[236,231,203],[205,60,30]]},
   concentration:{name:'浓度 · 无量纲',colors:[[42,47,102],[65,165,184],[253,226,128]]},
   liquid:{name:'液相率',colors:[[50,78,132],[40,156,171],[195,243,205]]},
   speed:{name:'速度大小 · 格子单位',colors:[[24,33,77],[18,155,161],[251,227,110]]}
 }
 // SI fields use the actual range of sampled values rather than the unit interval.
 maps.temperatureC={...maps.temperature,name:'温度 · °C',dimensional:true}
 maps.axialSpeed={...maps.speed,name:'轴向速度 · m/s',dimensional:true}
 // The solver stores the hot bottom plate first. Canvas rows start at the top.
 function fields(field){
   if(!field)return []
   const {width,height}=field
   if(![width,height].every(n=>Number.isInteger(n)&&n>0&&n<=4096)||width*height>1048576)return []
   const list=[]
   for(const [key,{name,colors,dimensional}] of Object.entries(maps)){
     const values=field[key]
     if(!Array.isArray(values)||values.length!==width*height||!values.every(Number.isFinite))continue
     let low=dimensional?values[0]:0,high=dimensional?values[0]:key==='speed'?0:1
     for(const v of values){low=Math.min(low,v);high=Math.max(high,v)}
     list.push({key,name,colors,values,width,height,low,high})
   }
   return list
 }
 function fieldView({key,name,colors,width,height,low,high},nx,ny){
   const scale=colors.map(c=>`rgb(${c.join(',')})`).join(',')
   // Preview rows and columns can have different sampling strides.
   const ratio=Number.isFinite(nx/ny)&&nx/ny>0?nx/ny:width/height
   return `<figure class="spark rbcField"><figcaption>${name}</figcaption>
    <canvas id="rbc-${key}" width="${width}" height="${height}" style="aspect-ratio:${ratio};max-width:${ratio*260}px" aria-label="${name}分布图" role="img"></canvas>
    <div>${number(low)}${low===high?' · 全场一致':`<i style="background:linear-gradient(90deg,${scale})"></i>${number(high)}`}</div></figure>`
 }
 function preview(field,width,height){
   return fields(field).map(view=>fieldView(view,width,height)).join('')
 }
 function paint(field){
   for(const {key,width,height,colors,values,low,high} of fields(field)){
     const ctx=$('rbc-'+key)?.getContext('2d')
     if(!ctx)continue
     const image=ctx.createImageData(width,height)
     for(let y=0;y<height;y++)for(let x=0;x<width;x++){
       const i=4*((height-1-y)*width+x), t=2*(values[y*width+x]-low)/(high-low||1)
       const k=t>1?1:0
       for(let c=0;c<3;c++)image.data[i+c]=colors[k][c]+(colors[k+1][c]-colors[k][c])*(t-k)
       image.data[i+3]=255
     }
     ctx.putImageData(image,0,0)
   }
 }

 function snapshot(r){
   const v=r.result||{},i=r.inputs,plan=i.plan||{},id=r.plugin.id
   const get=key=>v[key]??plan[key]??i[key]
   const n=get('processes'),height=get('ny')??i.height,width=get('nx')??i.width
   const grid=id==='kelvin-mpi'?`${number(get('size'))}³`:`${number(width)} × ${number(height)}`
   const step=v.step??0,total=v.max_steps??i.max_steps,last=v.history?.at(-1)
   const details=[],metrics=[]
   if(id==='rbc-mpi'){
     const mode=v.mode||i.mode
     const ra=mode==='conduction'||mode==='forced'?0:get('ra')
     if(driven(mode))details.push(`目标 Re = ${number(get('re'))}`)
     details.push(`Ra = ${number(ra)}`,`Pr = ${number(get('pr'))}`)
     if(last)metrics.push(['下板 Nu',last.nu_bottom],['上板 Nu',last.nu_top],['最大格子速度',last.max_speed],['质量相对误差',last.mass_error])
     if(last&&driven(mode))metrics.push(['实测 Re',last.measured_re],['截面平均速度',last.mean_speed])
   }else if(id==='kelvin-mpi'){
     details.push(`周期边长 ${number(get('pitch_mm'))} mm`,`杆径比 ${number(get('ratio'))}`,`${axisLabel(get('axis'))} 向驱动`)
     if(last)metrics.push(['渗透率估算 · m²',last.k_m2],['平均格子速度',last.mean_velocity],['质量相对漂移',last.mass_error],
       ['截面流量偏差',last.flux_spread],['密度偏差',last.density_error],['末窗变化',last.drift],['最大格子速度',last.max_speed])
     if(Number.isFinite(v.porosity))metrics.push(['孔隙率',percent(v.porosity)])
   }else if(id==='poiseuille-mpi'){
     details.push(`ν = ${number(get('nu'))}`,`目标中心速度 ${number(get('umax'))}`,`Re = ${number(get('re'))}`)
     if(last)metrics.push(['剖面相对 L2 误差',percent(last.profile_error)],['质量相对漂移',last.mass_error],['速度场相对残差',last.residual],['平均速度',last.mean_speed])
   }else{
     details.push(`扩散率 ${number(get('diffusivity'))}`)
     if(id==='phase-mpi')details.push(`潜热比 ${number(get('latent'))}`)
     if(last)metrics.push([id==='mass-mpi'?'平均浓度':'平均温度',last.mean],['下板通量',last.lower_flux],['上板通量',last.upper_flux],['收支误差',last.balance_error],
       id==='phase-mpi'?['平均液相率',percent(last.liquid_fraction)]:['线性解误差',last.linear_error])
   }
   const mode=modeName(v.mode||i.mode)||names[id]
   const config=`${i.reference?'独立对照 · ':''}${mode} · ${grid} · ${number(n)} 进程 · 沿 ${partitionAxis(id)} 分区　${details.join('　')}`
   return {config,step,total,metrics,last,width,height,umax:get('umax')}
 }
 const show=x=>typeof x==='string'?esc(x):number(x)
 function summary(r){
   const {config,step,total,metrics,last}=snapshot(r)
   if(last&&r.plugin.id==='poiseuille-mpi')metrics.push(['最大节点速度',last.max_speed],['单位深度流量',last.flow_rate])
   return [config,`实际步数 ${number(step)} / ${number(total)}。`,
     last?`第 ${number(last.step)} 步，`+metrics.map(([name,v])=>name+' '+show(v)).join('，'):''].join(' ')
 }
 function report(r,editable,stopping){
   const v=r.result||{}, running=r.state==='running', views=fields(v.field)
   const {config,step,total,metrics,last,width,height,umax}=snapshot(r)
   const flow=r.plugin.id==='poiseuille-mpi'
   const stop=running&&editable?`<button class="btn" type="button" id="pilotStop" data-act="lab/stop" ${stopping?'disabled':''}>${stopping?'已请求停止':'停止计算'}</button>`:''
   const elapsed=Number.isFinite(v.solve_seconds)?`<small>求解耗时 ${number(v.solve_seconds)} 秒</small>`:''
   const diagrams=[flow?profile(v,height):'',...views.map(view=>fieldView(view,width,height))].filter(Boolean)
   return `<div class="pilotProgress rbcRun">
     <div class="between"><strong>${number(step)} / ${number(total)} 步</strong>${elapsed}${stop}</div>
     <progress value="${number(step)}" max="${number(total)}" aria-label="计算进度"></progress>
     <b>${esc(config)}</b><p>${esc(v.detail||(running?'已登记，等待求解器启动。':''))}</p>
     ${r.inputs.reference?'<p class="msg">独立对照仅用于核查基准，不能代替项目实际工况。</p>':''}
     ${running?'<small>关闭面板后仍会继续计算，可从实验记录查看进度。</small>':''}</div>
     ${last?`<small>第 ${number(last.step)} 步监测值</small><div class="rbcMetrics">${metrics.map(([name,x])=>`<div><small>${name}</small><b>${show(x)}</b></div>`).join('')}</div>`:''}
     ${curve(v.history||[],r.plugin.id)}
     ${diagrams.length?`<div class="sparkGrid">${diagrams.join('')}</div>`:''}
     ${r.plugin.id==='kelvin-mpi'?`<small>${views.length?'速度图为垂直于 Z 轴的中截面，固体速度设为 0。':''}单次驱动的渗透率估算仍需复核线性与网格误差。</small>`:''}
     ${flow?flowTable(last,height,umax):''}
     ${v.folder?`<small class="mpiFolder">本机运行目录</small><code>${esc(v.folder)}</code>`:''}
     <details><summary>输入与运行依据</summary><small>插件 SHA-256</small><code>${esc(r.plugin.fingerprint)}</code>
     ${v.source_sha256?`<small>求解源码 SHA-256</small><code>${esc(v.source_sha256)}</code>`:''}
     <small>提交参数与项目设置</small>
     <code>${esc(JSON.stringify(r.inputs,null,2))}</code></details>`
 }
 return {supports,binding,names,modeName,form,setup,read,report,preview,paint,summary}
})()
if(typeof module!=='undefined')module.exports=rbcUI
