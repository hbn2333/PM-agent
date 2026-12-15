const poreUI = (function(){
  const premise='理想化开孔 Kelvin 泡沫铜示例，几何未标定。'
  const sizes=[24,32,48], axes=['x','y','z']
  const axisName=axis=>String(axis||'').toUpperCase()
  const percent=n=>Number.isFinite(n)?(n*100).toFixed(2)+'%':'—'

  function field(name,label,items,selected){
    const options=Object.entries(items).map(([value,text])=>
      `<option value="${esc(value)}"${value===String(selected)?' selected':''}>${esc(text)}</option>`)
    return `<label>${esc(label)}<select name="${name}">${options.join('')}</select></label>`
  }
  function form(){
    const initial=typeof item!=='undefined'&&item?.spec.kind==='research'?item.spec.inputs:{}
    return `<div class="poreForm">
      <div class="poreIntro">${premise}仅计算周期单元的表观渗透率，不用于实物定型。</div>
      <div class="poreFields">
        ${field('study','计算范围',{single:'单组计算',mesh:'比较三档网格',ratios:'比较三档杆径比'},'mesh')}
        ${field('pitch_mm','周期边长',{1:'1 mm',2:'2 mm',3:'3 mm'},initial.pitch_mm??2)}
        ${field('axis','驱动方向',{x:'X 向',y:'Y 向',z:'Z 向'},initial.axis??'x')}
        ${field('size','每边网格数',{24:'24 格',32:'32 格',48:'48 格'},initial.size??32)}
        ${field('ratio','杆径比',{'0.06':'0.06','0.08':'0.08','0.1':'0.10'},initial.ratio??'0.08')}
        ${field('max_steps','步数上限',{2000:'2 000 步',6000:'6 000 步',12000:'12 000 步'},6000)}
      </div>
      <div class="poreOptions">
        ${field('reuse','已有计算记录',{true:'允许复用匹配结果',false:'全部重新计算'},true)}
        <div class="poreDim">杆径比为韧带直径除以周期边长。<br>固定物理几何比较网格时，体素化仍会改变计算孔隙率。</div>
      </div>
      <div id="poreScope" aria-live="polite"></div>
      <div id="porePreview" aria-busy="true">正在读取几何…</div>
    </div>`
  }
  function parse(key,value){
    if(['size','ratio','pitch_mm','max_steps'].includes(key))return Number(value)
    if(key==='reuse')return value==='true'
    return value
  }
  function setup(){
    const form=$('labForm'), target=$('porePreview')
    if(!target||!form)return
    const fields=form.elements, keys=['size','ratio','pitch_mm','axis']
    const query=()=>Object.fromEntries(keys.map(k=>[k,parse(k,fields[k].value)]))
    let version=0, blocked=''
    function scope(){
      const mode=fields.study.value, g=query()
      const range=mode==='mesh'?'固定物理几何，比较 24³、32³、48³ 网格。':
        mode==='ratios'?`固定 ${g.size}³ 网格，比较 0.06、0.08、0.10 三档杆径比。`:'只运行预览中的这一组。'
      $('poreScope').textContent=`仅预览 ${groupName(g)}。运行时${range}`
      fields.study.setCustomValidity(mode==='single'?blocked:'')
    }
    async function preview(){
      const token=++version, params=query()
      const active=()=>token===version&&$('porePreview')===target
      blocked=''
      scope()
      target.textContent='正在生成周期几何…'
      target.ariaBusy='true'
      try{
        const data=await api('pore-preview',params)
        if(!active())return
        const g=data.geo?{...data,...data.geo}:data
        if(!sizes.includes(g.size)||!axes.includes(g.axis)||typeof g.eligible!=='boolean'||
          keys.some(k=>g[k]!==params[k]))throw Error('返回的几何条件与所选参数不符。')
        if(g.eligible&&!g.bits)throw Error('缺少切片所需的体素数据。')
        blocked=g.eligible?'':g.reason||'当前组未通过几何检查。'
        scope()
        target.innerHTML=geometry(g,blocked)
        if(g.bits)mountSlice(g)
      }catch(error){
        if(!active())return
        target.innerHTML=`<div class="poreWarn" role="alert">预览不可用。${esc(error.message)}
          <button type="button" class="link" id="poreRetry">重试预览</button></div>`
        $('poreRetry').onclick=preview
      }finally{
        if(active())target.ariaBusy='false'
      }
    }
    for(const k of keys)fields[k].onchange=preview
    fields.study.onchange=scope
    return preview()
  }
  function geometry(g,blocked){
    const n=g.size, plane=axes.filter(a=>a!==g.axis).map(axisName)
    const view=g.bits?`<div class="poreSlice">
      <div class="between"><span>${plane[0]} →　${plane[1]} ↓</span><span class="poreLegend"><i></i>固体骨架<i></i>孔隙</span></div>
      <svg viewBox="0 0 ${n} ${n}" shape-rendering="crispEdges" role="img"
        aria-label="垂直于 ${axisName(g.axis)} 轴的切片" aria-describedby="poreCaption"><path id="porePixels"/></svg>
      <input type="range" min="0" max="${n-1}" step="1" value="${n/2}" id="poreDepth" aria-label="沿 ${axisName(g.axis)} 轴选择切片">
      <div id="poreCaption"></div></div>`:''
    const yn=flag=>flag===true?'贯通':flag===false?'不通':'—'
    const facts=[
      ['体素间距',Number.isFinite(g.spacing_um)?g.spacing_um.toFixed(2)+' µm':'—'],
      ['韧带名义直径',`${(g.pitch_mm*g.ratio*1000).toFixed(0)} µm（${(g.ratio*n).toFixed(2)} 格）`],
      ['入口 / 出口开孔',percent(g.inlet_open)+' / '+percent(g.outlet_open)],
      ['两端重叠开孔',percent(g.seam_open)],
      ['非周期 / 单轴周期 / 三轴周期',[g.connected,g.periodic_connected,g.fully_periodic_connected].map(yn).join(' / ')]
    ]
    return `<div class="poreCard poreGeometry">${view}<div class="poreFacts">
        <div class="between"><b>体素孔隙率</b><strong>${percent(g.porosity)}</strong></div>
        ${facts.map(([k,v])=>`<div class="between"><span>${k}</span><b>${v}</b></div>`).join('')}
        ${blocked?`<div class="poreWarn" role="alert">本组拦截 · ${esc(blocked)}</div>`:
          g.flow_enabled===false?'<div class="poreDim">几何检查通过，当前仅支持预览和导出。</div>':'<div class="poreDim">本组可进入求解，收敛性仍需单独检查。</div>'}
      </div></div>`
  }

  // Flattened ZYX mask, packed least-significant bit first. Only the slice changes locally.
  function mountSlice(g){
    const n=g.size, axis=g.axis, stride={x:1,y:n,z:n*n}
    const [horizontal,vertical]=axes.filter(a=>a!==axis)
    const bits=atob(g.bits)
    if(bits.length!==Math.ceil(n**3/8))throw Error('预览数据长度与几何尺寸不符。')
    const slider=$('poreDepth'), pixels=$('porePixels'), caption=$('poreCaption')
    function draw(){
      const layer=Number(slider.value)
      let path='', count=0
      for(let row=0;row<n;row++){
        const offset=layer*stride[axis]+row*stride[vertical]
        let start=-1
        for(let col=0;col<=n;col++){
          const i=offset+col*stride[horizontal]
          const solid=col<n&&(bits.charCodeAt(i>>3)&(1<<(i&7)))
          if(solid){
            count++
            if(start<0)start=col
          }else if(start>=0){
            path+=`M${start} ${row}h${col-start}v1H${start}Z`
            start=-1
          }
        }
      }
      pixels.setAttribute('d',path)
      caption.textContent=`第 ${layer+1} / ${n} 层 · 本层开孔 ${percent(1-count/(n*n))}`
      slider.setAttribute('aria-valuetext',caption.textContent)
    }
    slider.oninput=draw
    draw()
  }

  function report(r){
    const groups=r?.groups
    if(!groups?.length)return ''
    const available=g=>Number.isFinite(g.k_m2)&&g.k_m2>0&&g.geo?.eligible!==false
    const largest=Math.max(0,...groups.filter(available).map(g=>g.k_m2))
    const rows=groups.map((group,i)=>{
      const g=group.geo||{}, valid=available(group)
      const label=group.label||groupName(g)||`第 ${i+1} 组`
      const reuse=group.reused_from?`<small>复用记录 ${esc(group.reused_from)}</small>`:''
      const reason=group.reason||g.reason||(valid?'':'缺少有效的渗透率结果。')
      const value=valid?group.k_m2.toExponential(3)+' m²':'无有效值'
      const chart=valid?`<svg aria-hidden="true" class="poreBar" width="100%" height="8">
        <rect width="${group.k_m2/largest*100}%" height="8" rx="4"/></svg>`:''
      return `<div class="poreLine"><div class="between"><b>${esc(label)}</b>
        <span class="${valid?'poreValue':'poreWarn'}">${value}</span></div>${chart}
        ${reason?`<div class="${valid?'poreDim':'poreWarn'}">${esc(reason)}</div>`:''}${reuse}</div>`
    })
    return `<section class="poreCard"><h3>局部周期单元的表观渗透率对角项</h3>
      <div class="poreDim">${premise}仅反映局部响应，不能代表整件样品。</div>
      ${rows.join('')}</section>`
  }
  function progress(r){
    const current=r.current
    const wait=r.stop_requested||(typeof $==='function'&&$('pilotStop')?.disabled&&
      (!r.run_id||$('recordView')?.dataset.run===r.run_id))
    return `<div class="poreCard">
      <div class="between"><strong>${esc(current?.label||'正在准备局部几何…')}</strong>
      <span>${esc(current?.stage||'')}</span></div>
      <div class="between poreProgress"><small>关闭后可在本版实验记录中查看进度。</small>
      <button class="btn" id="pilotStop" type="button" data-act="lab/stop"${wait?' disabled':''}>${wait?'本次驱动结束后停止':'本次驱动后停止'}</button></div>
    </div>${report(r)}`
  }
  function groupName(g){
    return [g.size?`${g.size}³`:'',Number.isFinite(g.ratio)?'杆径比 '+g.ratio.toFixed(2):'',
      Number.isFinite(g.pitch_mm)?g.pitch_mm+' mm':'',g.axis?axisName(g.axis)+' 向':''].filter(Boolean).join(' · ')
  }
  return {form,setup,parse,report,progress,geometry,mountSlice}
})()
if(typeof module!=='undefined')module.exports=poreUI
