const copperUI=(function(){
  const defaults={area:50,thickness:50,fraction:.5,eps_a:.85,eps_b:.97,k_a:15,k_b:5,
    density:800,latent:200,utilization:.8,delta:8,source:'演示假设，填充态参数未经实测'}
  const labels={area:'单侧总传热截面积',thickness:'总厚度',fraction:'A 层厚度占比',
    eps_a:'A 层孔隙率',eps_b:'B 层孔隙率',k_a:'A 层填充态厚向导热率',k_b:'B 层填充态厚向导热率',
    density:'PCM 密度',latent:'PCM 潜热',utilization:'负荷侧可用比例',delta:'板内允许温差',source:'参数来源或假设'}
  const proportions=['eps_a','eps_b','fraction']
  const fraction=x=>Number.isFinite(x)&&x>=0&&x<=1
  const fmt=x=>Math.abs(x)>=1e6||(x!==0&&Math.abs(x)<.01)?String(Number(x.toPrecision(3))):String(Number(x.toFixed(2)))
  const pct=x=>fmt(x*100)+'%'
  const missingText=keys=>'待补充　'+keys.map(k=>Object.hasOwn(labels,k)?labels[k]:k).join('、')
  const active=item=>item?.result?.status==='insufficient'&&(!item.spec?.kind||item.spec.kind==='storage')

  function input(key,unit=''){
    const max=proportions.includes(key)||key==='utilization'?' max="1"':''
    const control=`<input name="${key}" type="number" step="any" min="0"${max} value="${defaults[key]}"
      aria-label="${labels[key]}${unit?' '+unit:''}" placeholder="待补充">`
    if(key.startsWith('eps_')||key.startsWith('k_'))return control
    return `<label>${labels[key]}${unit?` <span>${unit}</span>`:''}${control}</label>`
  }
  function form(item){
    const r=item?.result||{}
    if(item?.spec?.kind&&item.spec.kind!=='storage')return '<p>请先选择储热站项目，核算供需时序。</p>'
    const goals=(r.requirements||[]).slice(0,3).map(m=>
      `<div>${esc(m.name)}<strong>${esc(m.value)}</strong></div>`).join('')
    const head=goals?`<div class="cuGoals">${goals}</div>`:''
    if(!active(item)){
      const title=r.status==='feasible'?'当前方案无需继续选板':
        r.status==='infeasible'?'先解决系统供需缺口':'请先核算储热站供需'
      return `<section class="cuPanel">${head}<b>${title}</b><p>${esc(r.summary||'')}</p>
        <div class="cuDim">${esc(r.next||'')}</div></section>`
    }
    return `<section class="cuPanel">${head}
      <div class="cuNotice"><b>假设试算</b>　默认参数未经实测。请核对填充状态、温区及来源，缺项可留空。</div>
      <div class="cuInputs">${input('area','m²')}${input('thickness','mm')}${input('fraction')}${input('delta','K')}</div>
      <div class="cuLayers">
        <div class="cuBoard">
          <div id="cuSketch">${sketch(defaults)}</div>
          <input type="range" id="cuSlider" aria-label="调整 A 层厚度占比" step="0.001" min="0.001" max="0.999" value="0.5">
        </div>
        <div class="cuMatrix">
          <span>层</span><span>孔隙率<br>0 到 1 之间</span><span>填充态厚向导热率<br>W/(m·K)</span>
          <b>A</b>${input('eps_a')}${input('k_a','W/(m·K)')}
          <b>B</b>${input('eps_b')}${input('k_b','W/(m·K)')}
        </div>
      </div>
      <div class="cuInputs cuPcm">${input('density','kg/m³')}${input('latent','kJ/kg')}${input('utilization')}</div>
      <label class="cuSource">${labels.source}<input name="source" type="text" maxlength="200" value="${esc(defaults.source)}" placeholder="样品、温区、数据出处或假设说明"></label>
      <div class="cuAlert" id="cuMissing" role="status"></div>
    </section>`
  }

  // A schematic section. Only widths encode physical dimensions.
  function sketch({fraction:f,thickness}){
    if(!fraction(f)||f===0||f===1)return '<div class="cuEmpty">填写 A 层厚度占比后显示分层示意。</div>'
    const length=x=>Number.isFinite(thickness)&&thickness>0?fmt(thickness*x)+' mm':pct(x)
    const split=360*f
    return `<div class="cuKey"><b>A　${length(f)}</b><span>厚向示意</span><b>B　${length(1-f)}</b></div>
      <svg viewBox="0 0 360 68" preserveAspectRatio="none" role="img" aria-label="填充 PCM 的泡沫铜示意，A 层占 ${pct(f)}，孔形仅示意">
        <defs>
          <pattern id="cuFoam" width="78" height="56" patternUnits="userSpaceOnUse">
            <path d="M0 6L10 9 15 23 8 35 0 33M10 9L16 0M15 23L30 20 35 7 29 0M30 20L40 31 34 45 20 49 8 35M20 49L16 56M34 45L29 56M35 7L52 10 57 25 40 31M52 10L58 0M57 25L70 19 78 22M70 19L68 8 78 6M68 8L71 0M0 22L15 23M57 25L62 39 78 33M62 39L53 50 58 56M53 50L34 45M62 39L71 56"
              stroke-linejoin="round" stroke-linecap="round" stroke="var(--accent)" stroke-width="2.7" fill="none"/>
          </pattern>
        </defs>
        <rect width="360" height="68" fill="var(--cool)"/>
        <rect width="${split}" height="68" fill="var(--soft)"/>
        <rect width="360" height="68" fill="url(#cuFoam)"/>
        <path d="M${split} 0V68" stroke="var(--bg)" stroke-width="5"/>
        <path d="M${split} 0V68" stroke="var(--accent)" stroke-width="2"/>
      </svg>`
  }
  function setup(item){
    if(!active(item)||!$('cuSketch'))return
    const fields=$('labForm').elements, slider=$('cuSlider')
    function update(){
      const missing=[]
      for(const key of Object.keys(defaults)){
        const field=fields[key], raw=field.value.trim()
        if(!raw)missing.push(key)
        if(key==='source')continue
        const x=Number(raw)
        const issue=x<=0?'须大于 0':proportions.includes(key)&&x>=1?'须小于 1':
          key==='utilization'&&x>1?'不能超过 1':''
        field.setCustomValidity(raw&&issue?labels[key]+issue:'')
      }
      const f=Number(fields.fraction.value)
      if(fraction(f)&&f>0&&f<1)slider.value=String(f)
      $('cuSketch').innerHTML=sketch({fraction:f,thickness:Number(fields.thickness.value)})
      $('cuMissing').textContent=missing.length?missingText(missing):''
    }
    slider.oninput=()=>{fields.fraction.value=slider.value;update()}
    for(const key of Object.keys(defaults))fields[key].oninput=update
    update()
  }

  function metric(value,margin,target,ceiling){
    const diff=Number.isFinite(margin)?margin:value-target
    const text=diff===0?'刚好达标':(diff>0?'+':'−')+fmt(Math.abs(diff))
    const mark=target/ceiling*100
    return `<div class="cuMeasure ${diff<0?'cuShort':'cuMet'}">
      <div>${fmt(value)} <b>${text}</b></div>
      <svg width="100%" height="14" aria-hidden="true">
        <rect class="cuTrack" y="4" width="100%" height="6" rx="3"/>
        <rect y="4" width="${value/ceiling*100}%" height="6" rx="3"/>
        <line x1="${mark}%" x2="${mark}%" y1="0" y2="14"/>
      </svg></div>`
  }
  function range(bounds,mix){
    if(bounds===null)return '<div class="cuAlert">仅调整 A 层占比，无法同时满足两项要求。</div>'
    if(!Array.isArray(bounds)||bounds.length!==2||!bounds.every(fraction)||bounds[0]>bounds[1])return ''
    const [lo,hi]=bounds, f=mix.fraction
    const interval=lo!==hi?`约 ${pct(lo)} 至 ${pct(hi)}`:lo===0?'仅均匀 B':lo===1?'仅均匀 A':`仅约 ${pct(lo)}`
    const selection=fraction(f)?`<span>当前 ${pct(f)}</span>`:''
    const marker=fraction(f)?`<line class="${mix.candidate?'cuMet':'cuShort'}" x1="${100*f}%" x2="${100*f}%" y1="0" y2="18"/>`:''
    return `<div class="cuRange"><div class="between"><b>A 层可选占比　${interval}</b>${selection}</div>
      <svg width="100%" height="18" aria-hidden="true">
        <rect class="cuTrack" width="100%" y="5" height="8" rx="4"/>
        <line class="cuBand" x1="${100*lo}%" x2="${100*hi}%" y1="9" y2="9"/>${marker}
      </svg><div class="between cuDim"><span>0% · 均匀 B</span><span>100% · 均匀 A</span></div></div>`
  }
  function report(v){
    if(v?.missing?.length)return `<div class="cuPanel"><div class="cuAlert">${esc(missingText(v.missing))}</div></div>`
    const t=v?.targets, cases=v?.cases
    if(!t||!cases?.layered)return ''
    const rows=[cases.uniform_a,cases.uniform_b,cases.layered]
    const names=['均匀 A','均匀 B','分层 A+B']
    const energy=t.capacity_kwh, power=t.peak_kw
    if(![energy,power].every(x=>Number.isFinite(x)&&x>0)||
      !rows.every(c=>c&&[c.capacity_kwh,c.power_kw].every(x=>Number.isFinite(x)&&x>=0)))return ''
    const eMax=Math.max(energy,...rows.map(c=>c.capacity_kwh))
    const pMax=Math.max(power,...rows.map(c=>c.power_kw))
    return `<section class="cuPanel cuReport">
      <div class="between"><h3>储热板初筛</h3><span class="cuDim">竖线为目标，正负值为余量</span></div>
      <div class="cuCompare">
        <span></span><b>可用容量 · ${fmt(energy)} kWh</b><b>稳态导热 · ${fmt(power)} kW</b>
        ${rows.map((c,i)=>`<div>${names[i]}${c.candidate?'<small>候选</small>':''}</div>
          ${metric(c.capacity_kwh,c.capacity_margin_kwh,energy,eMax)}
          ${metric(c.power_kw,c.power_margin_kw,power,pMax)}`).join('')}
      </div>${range(v.fraction_range,cases.layered)}
    </section>`
  }
  return {form,setup,report}
})()
if(typeof module!=='undefined')module.exports=copperUI
