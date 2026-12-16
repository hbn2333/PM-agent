// COMSOL model drafts are owned by the project. The chat only sets a turn budget.
const builderUI=(()=>{
 const valid=id=>typeof id==='string'&&/^[0-9a-f]{32}$/.test(id)
 const binding=p=>p?.result?.compute?.plugin==='comsol-model'?p.result.compute:null
 const choices=new Map()
 const limit=n=>Number.isInteger(+n)&&+n>=1&&+n<=5?+n:2
 const number=n=>Number.isFinite(n)?String(+n.toPrecision(7)):'—'
 const units=(n,u)=>number(n)+(u?' '+u:'')
 const coord=(v,d)=>'('+v.slice(0,d).map(number).join(', ')+')'
 function controls(cap,key){
   const rounds=choices.get(key)??limit(cap.defaults.rounds)
   return `<label class="builderLimit" title="每次发送可启动的 COMSOL 求解次数上限，达到目标可提前停止">最多
    <select id="builderRounds" aria-label="本次求解轮数上限">${[1,2,3,4,5].map(n=>
      `<option value="${n}"${n===rounds?' selected':''}>${n} 轮</option>`).join('')}</select></label>`
 }
 function remember(key){choices.set(key,limit($('builderRounds').value))}
 function request(iterate){
   return iterate?
     '请根据本版研究问题，用本机 COMSOL 自主建模并求解。根据工况选择几何、材料、物理场、边界和网格，未知参数请代拟并说明假设。读取求解结果，按需要调整模型或网格继续迭代，比较各轮结果并说明误差与局限。':
     '请根据本版研究问题，用本机 COMSOL 自主建模并求解一次。请选择几何、物理场、边界与网格，说明材料假设。读取结果并分析误差、适用范围与下一步。'
 }
 // All physical labels here correspond to the scalar equation used by PmBuilder.
 const models={
   heat:['稳态传热','温度','°C','导热系数','W/(m·K)','W/m³','W/m²','W/(m²·K)','W/m','W'],
   diffusion:['组分输运','浓度','mol/m³','扩散系数','m²/s','mol/(m³·s)','mol/(m²·s)','m/s','mol/(m·s)','mol/s'],
   electric:['稳态导电','电势','V','电导率','S/m','A/m³','A/m²','S/m²','A/m','A'],
   darcy:['达西渗流','压力','Pa','渗透率 / 动力黏度','m²/(Pa·s)','1/s','m/s','m/(Pa·s)','m²/s','m³/s'],
   duct:['充分发展管流','轴向速度','m/s','动力黏度','Pa·s','Pa/m','Pa','Pa·s/m','N/m','N']
 }
 const phys=i=>Object.hasOwn(models,i.physics)?models[i.physics]:['标量场','场值']
 const config=r=>`${r.inputs.dimension===3?'三维':'二维'}${phys(r.inputs)[0]} · 最大单元尺寸 ${units(r.inputs.mesh_mm,'mm')} · ${number(r.result?.cores??r.inputs.plan?.cores)} 核`
 const bounds=r=>r.result?.field?.bounds_mm||r.inputs.plan?.bounds_mm
 const zLevel=r=>r.result?.field?.z_mm??((bounds(r)?.[4]+bounds(r)?.[5])/2)
 const section=r=>r.inputs.dimension===3?`z = ${units(zLevel(r),'mm')} 截面`:'xy 平面'
 function ranges(box,d){
   if(!Array.isArray(box))return '—'
   return ['x','y','z'].slice(0,d).map((axis,j)=>{
     const [lo,hi]=box.slice(j*2,j*2+2)
     return axis+' '+number(lo)+(lo===hi?'':' 至 '+number(hi))
   }).join('，')
 }
 function shapeText(s,d){
   const dy=d===3
   const name=s.kind==='ball'?(dy?'球体':'圆形'):s.kind==='cylinder'?'圆柱':dy?'长方体':'矩形'
   const position=s.kind==='ball'?'中心':s.kind==='cylinder'?'底面圆心':'起点'
   const size=s.kind==='box'?'尺寸 '+[s.dx,s.dy,s.dz].slice(0,d).map(number).join(' × '):
             '半径 '+number(s.r)+(s.kind==='cylinder'?'，高度 '+number(s.dz):'')
   return (s.op==='subtract'?'减去':'加入')+name+'，'+position+' '+coord([s.x,s.y,s.z],d)+'，'+size
 }
 function equation(i){
   const [,,unit,k,ku,src,flux,transfer]=phys(i)
   const source=i.physics==='duct'?'驱动压强梯度':'源项'
   const b=i.advection||[]
   const adv=b.some(Boolean)?(i.physics==='heat'?'热对流系数 ':'输运速度 ')+coord(b,i.dimension)+(i.physics==='heat'?' W/(m²·K)':' m/s'):''
   const lines=[k+' '+units(i.coefficient,ku)+'，'+source+' '+units(i.source,src),adv].filter(Boolean)
   for(const r of i.regions||[]){
     lines.push(`材料区域（mm）${ranges(r.box,i.dimension)}，${k} ${units(r.coefficient,ku)}，${source} ${units(r.source,src)}`)
   }
   const boundaries=(i.boundaries||[]).map(b=>{
     const label=b.kind==='value'?`定值 ${units(b.value,unit)}`:b.kind==='flux'?`向内通量 ${units(b.value,flux)}`:
         `交换系数 ${units(b.transfer,transfer)}，参考值 ${units(b.value,unit)}`
     return `${label} · ${ranges(b.box,i.dimension)}`
   })
   return {lines,boundaries}
 }
 // The ordered Boolean operations are replayed in a mask, so holes and later additions remain distinct.
 function geometry(r){
   const {dimension:d,shapes=[]}=r.inputs
   const [x,X,y,Y]=bounds(r)||[]
   if(!(X>x&&Y>y)||!shapes.length)return ''
   const width=X-x,height=Y-y,z=zLevel(r)
   const mask=shapes.map(s=>{
     const fill=s.op==='subtract'?'black':'white'
     if(d===3&&s.kind!=='ball'&&(z<s.z||z>s.z+s.dz))return ''
     if(s.kind==='box')return `<rect x="${number(s.x-x)}" y="${number(Y-s.y-s.dy)}" width="${number(s.dx)}" height="${number(s.dy)}" fill="${fill}"/>`
     const r2=s.r**2-(d===3&&s.kind==='ball'?(s.z-z)**2:0)
     return r2>0?`<circle cx="${number(s.x-x)}" cy="${number(Y-s.y)}" r="${number(Math.sqrt(r2))}" fill="${fill}"/>`:''
   }).join('')
   return `<figure class="builderShape"><svg viewBox="0 0 ${number(width)} ${number(height)}" role="img" aria-label="几何示意">
    <defs><mask id="modelSection">${mask}</mask></defs>
    <rect width="100%" height="100%" fill="var(--blue)" mask="url(#modelSection)"/></svg>
    <figcaption>几何示意 · ${section(r)} · ${number(width)} × ${number(height)} mm</figcaption></figure>`
 }
 function metrics(r){
   const i=r.inputs,m=r.result?.metrics||{},[,,u]=phys(i)
   const is3=i.dimension===3,measure=is3?'m³':'m²',flux=phys(i)[is3?9:8]
   const labels={
     min:['最小值',u],max:['最大值',u],mean:['平均值',u],measure:[is3?'体积':'面积',measure],
     integral:['场积分',u+'·'+measure],source_total:['源项积分',flux],
     boundary_flux_out:['外向扩散通量积分（估算）',flux],balance_error:['收支相对偏差（估算）','%']
   }
   return Object.entries(labels).filter(([k])=>Number.isFinite(m[k])).map(([k,[name,unit]])=>
     [name,unit==='%'?number(m[k]*100)+'%':units(m[k],unit)])
 }
 function summary(r){
   const {lines,boundaries}=equation(r.inputs)
   return [config(r),'几何（mm）',...(r.inputs.shapes||[]).map(s=>shapeText(s,r.inputs.dimension)),
     ...lines,'边界选择框（mm）',...boundaries,...metrics(r).map(pair=>pair.join(' '))].join('\n')
 }
 const palette=[[34,75,150],[38,154,177],[160,220,188],[254,221,120],[222,94,51]]
 function fieldPlot(r){
   const f=r.result?.field
   if(!f||!Array.isArray(f.values)||f.nx<2||f.ny<2||f.nx*f.ny!==f.values.length)return
   const values=f.values.filter(Number.isFinite)
   if(!values.length)return
   const lo=Math.min(...values),hi=Math.max(...values)
   const [x,X,y,Y]=bounds(r)||[]
   const ratio=X>x&&Y>y?(X-x)/(Y-y):f.nx/f.ny
   return {f,lo,hi,ratio,x,X,y,Y}
 }
 function field(r){
   const plot=fieldPlot(r)
   if(!plot)return ''
   const {lo,hi,ratio,f}=plot,[,label,unit]=phys(r.inputs)
   const ramp=palette.map(rgb=>'rgb('+rgb.join(',')+')').join(',')
   return `<figure class="builderPlot"><div class="between"><strong>${label} · ${unit}</strong>
     <small>${section(r)} · ${number(f.nx)} × ${number(f.ny)} 采样点</small></div>
     <canvas id="builderField" tabindex="0" aria-label="${label}采样场，使用方向键查看各点数值"
       style="aspect-ratio:${number(ratio)};width:min(100%, ${number(270*ratio)}px)"></canvas>
     <div class="builderScale"><span>${number(lo)}</span><i style="background:${lo===hi?'rgb('+palette[2].join(',')+')':'linear-gradient(to right,'+ramp+')'}"></i><span>${number(hi)}</span></div>
     <output id="builderSample">移动指针或按方向键读取采样值。空白处无有效采样。</output></figure>`
 }
 function paint(r){
   const canvas=$('builderField'),plot=fieldPlot(r)
   if(!canvas||!plot)return
   const {f,lo,hi,x,X,y,Y}=plot,ctx=canvas.getContext('2d')
   const w=canvas.width=f.nx,h=canvas.height=f.ny
   const image=ctx.createImageData(w,h)
   for(let j=0;j<h;j++)for(let i=0;i<w;i++){
     const v=f.values[j*w+i]
     if(!Number.isFinite(v))continue
     const s=(lo===hi?.5:(v-lo)/(hi-lo))*(palette.length-1)
     const n=Math.min(palette.length-2,Math.floor(s)),base=4*((h-1-j)*w+i)
     for(let k=0;k<3;k++)image.data[base+k]=palette[n][k]+(palette[n+1][k]-palette[n][k])*(s-n)
     image.data[base+3]=255
   }
   ctx.putImageData(image,0,0)
   let i=Math.floor(w/2),j=Math.floor(h/2)
   const clamp=(k,n)=>Math.min(n-1,Math.max(0,k))
   function read(){
     const v=f.values[j*w+i],out=$('builderSample')
     if(out)out.textContent=`x ${units(x+(X-x)*i/(w-1),'mm')}　y ${units(y+(Y-y)*j/(h-1),'mm')}　${Number.isFinite(v)?units(v,phys(r.inputs)[2]):'无有效采样'}`
   }
   canvas.onpointermove=canvas.onpointerdown=e=>{
     const b=canvas.getBoundingClientRect()
     i=clamp(Math.floor((e.clientX-b.left)/b.width*w),w)
     j=clamp(h-1-Math.floor((e.clientY-b.top)/b.height*h),h)
     read()
   }
   canvas.onfocus=read
   canvas.onkeydown=e=>{
     const dir={ArrowUp:[0,1],ArrowDown:[0,-1],ArrowLeft:[-1,0],ArrowRight:[1,0]}[e.key]
     if(!dir)return
     e.preventDefault()
     i=clamp(i+dir[0],w);j=clamp(j+dir[1],h);read()
   }
 }
 function downloads(id){
   if(!valid(id))return ''
   const link=(file,title)=>`<a href="/api/comsol-file?run=${id}&amp;file=${file}" download>${title}</a>`
   return `<div class="row comsolDownloads">${link('result.mph','下载模型 .mph')}${link('field.csv','采样场 .csv')}${link('model.json','建模方案 .json')}</div>`
 }
 function report(r,editable,stopping){
   const v=r.result||{},i=r.inputs,running=r.state==='running',done=r.state==='finished'&&v.ok
   const rows=done?metrics(r):[],{lines,boundaries}=equation(i)
   const list=items=>`<ul>${items.map(s=>`<li>${esc(s)}</li>`).join('')}</ul>`
   const stop=running&&editable?`<button type="button" class="btn" id="pilotStop" data-act="lab/stop" ${stopping?'disabled':''}>${stopping?'已请求停止':'停止计算'}</button>`:''
   const stats=[v.elements?number(v.elements)+' 个单元':'',v.domains?number(v.domains)+' 个域':'',v.solve_seconds?units(v.solve_seconds,'s'):''].filter(Boolean)
   return `<div class="pilotProgress builderProgress">
     <div class="between"><b>${config(r)}</b>${stop}<small>${stats.join(' · ')}</small></div>
     ${running?`<progress aria-label="正在运行"></progress> ${esc(v.stage||'准备模型')}`:''}
     <p>${esc(v.detail||'')}</p>
     ${(v.warnings||[]).map(s=>`<p class="msg">${esc(s)}</p>`).join('')}
   </div>
   ${done?field(r)+downloads(r.run):''}
   <details class="builderModel"${done?'':' open'}><summary>几何、物性与边界条件</summary>
    <div class="builderGeometry">${geometry(r)}<div><b>几何操作（mm）</b>${list((i.shapes||[]).map(s=>shapeText(s,i.dimension)))}</div></div>
    <b>${phys(i)[0]} · ${i.dimension===3?'自由四面体':'自由三角形'}网格</b>${list(lines)}
    <b>边界选择框（mm）</b>${list(boundaries)}
   </details>
   ${rows.length?`<div class="scrollTable"><table class="comsolMetrics"><thead><tr><th>检查项</th><th>计算值</th></tr></thead><tbody>
    ${rows.map(([name,value])=>`<tr><td>${esc(name)}</td><td>${esc(value)}</td></tr>`).join('')}</tbody></table></div>
    <small>积分基于整个计算域。边界扩散通量按梯度估算，不含对流输运。单轮结果不能证明网格无关性。</small>`:''}
   <details><summary>输入与运行依据</summary><small>插件 SHA-256</small><code>${esc(r.plugin.fingerprint)}</code>
    <small>本机运行目录</small><code>.runtime/comsol-model/${esc(r.run)}</code>
    <code>${esc(JSON.stringify(r.inputs,null,2))}</code></details>`
 }
 return {binding,controls,remember,limit,request,summary,report,paint}
})()
