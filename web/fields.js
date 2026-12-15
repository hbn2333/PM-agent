function numeric(v,label) {
  if (v==null || !String(v).trim() || !Number.isFinite(Number(v))) throw Error(`请填写有效的${label}`)
  return Number(v)
}
function parseRows(raw,kind) {
  const storage=kind==='storage'
  const lines=raw.trim().split(/\r?\n/).filter(s=>s.trim())
  if (/^(hours|时长|name|名称|冷板名称)[,，\t ]/i.test(lines[0]?.trim()||'')) lines.shift()
  if (storage && !lines.length) throw Error('至少输入一个时段')
  if (lines.length>168) throw Error('最多 168 行')
  return lines.map((line,i)=>{
    const cells=line.split(/[,，\t]/).map(v=>v.trim())
    const n=j=>numeric(cells[j],`第 ${i+1} 行第 ${j+1} 列`)
    if(cells.length!==3 || !cells[0]) throw Error(`第 ${i+1} 行需要 3 列，以英文逗号或制表符分隔`)
    return storage?{hours:n(0),supply:n(1),demand:n(2)}:{name:cells[0],resistance:n(1),drop:n(2)}
  })
}
function designInput(raw) {
  const {kind,evidence}=raw, out={kind,evidence}
  const fields=kind==='storage'?(evidence==='none'?[]:['capacity','limit']):kind==='cooling'?
    ['flow','inlet','pump','load','max_temp','other']:['load','hot_area','limit',...(evidence==='filled'?['kx','ky','kz']:[])]
  for (const key of fields)out[key]=numeric(raw[key],'数值')
  if (kind==='storage'){
    out.efficiency=numeric(raw.efficiency,'效率')/100
    out.periods=parseRows(raw.rows,kind)
  }
  if(kind==='cooling')out.candidates=parseRows(raw.rows,kind)
  return out
}
function plot(periods,width=670) {
  const total=periods.reduce((v,r)=>v+r.hours,0)
  const top=Math.max(1,...periods.flatMap(r=>[r.supply,r.demand]))
  const right=width-29
  const x=h=>55+(right-55)*h/total, y=n=>163-138*n/top
  const num=v=>Number(v.toPrecision(4))
  let time=0, bands='',supply='',demand='',tick='',hits=''
  const marks=periods.length<=5?[0]:Array.from({length:5},(_,i)=>i*total/4)
  for(const [i,p] of periods.entries()){
    const from=x(time),to=x(time+=p.hours),a=y(p.supply),b=y(p.demand)
    const height=Math.abs(a-b),delta=p.supply-p.demand
    if(periods.length<=5)marks.push(time)
    const tone=delta>0?'var(--blue)':'var(--accent)'
    const area=`x="${from}" y="${Math.min(a,b)}" width="${to-from}" height="${height}"`
    bands+=`<rect ${area} fill="${tone}" opacity=".10"/>`
    if(delta<0)bands+=`<rect ${area} fill="url(#gapLines)"/>`
    if(to-from>126&&height>25)bands+=`<text x="${(from+to)/2}" y="${(a+b)/2+4}" text-anchor="middle" font-size="12" fill="${tone}" font-weight="600">${delta>0?'富余':'缺口'} ${num(Math.abs(delta)*p.hours)} kWh</text>`
    const info=`第 ${i+1} 段　${num(time-p.hours)}–${num(time)} h　供热 ${num(p.supply)} kW　负荷 ${num(p.demand)} kW`
    hits+=`<rect class="plotHit" tabindex="0" role="img" aria-label="${info}" x="${from}" y="23" width="${to-from}" height="141"/>`
    supply+=`${supply?'L':'M'}${from} ${a}H${to}`
    demand+=`${demand?'L':'M'}${from} ${b}H${to}`
  }
  let prev=-60
  for(const h of marks)if(x(h)-prev>=55&&(total===h||right-x(h)>=55)){
    prev=x(h)
    tick+=`<text x="${x(h)}" y="184" text-anchor="middle">${num(h)} h</text>`
  }
  for(const f of [0,.25,.5,.75,1])tick+=`<path stroke="var(--line)" stroke-dasharray="3 4" d="M55 ${y(f*top)}H${right}"/><text x="44" y="${y(f*top)+4}" text-anchor="end">${num(f*top)}</text>`
  return `<svg class="graph" role="group" aria-label="按时段的供热及需求功率对比" viewBox="0 0 ${width} 196">
   <defs><pattern id="gapLines" width="7" height="7" patternUnits="userSpaceOnUse"><path d="M0 7L7 0" stroke="var(--accent)" stroke-opacity=".17"/></pattern></defs>
   <g fill="var(--muted)"><text x="44" y="11" text-anchor="end">kW</text>${tick}</g>${bands}
   <g fill="none" stroke-linejoin="round"><path d="${supply}" stroke="var(--blue)" stroke-width="2.3"/><path d="${demand}" stroke="var(--accent)" stroke-width="1.9" stroke-dasharray="6 4"/></g>${hits}</svg>`
}
// A proposed study is separate from the fixed, local solver checks.
function researchTask(s,d) {
  const task=(goal,inputs,comparison,tools=[],plugin)=>({goal,inputs,comparison,tools,plugin})
  if(d.status==='feasible')return task('停止新增求解，复核适用范围',
    '保留现有数据的来源、测试条件及允许误差。','若误差可能耗尽余量，再补与该项约束相关的证据。')
  if(d.status==='infeasible')return task('先复核系统边界或替换候选',
    d.next,'改变约束后重新进行系统核算。不要用更精细的材料模型替代缺少的热量或泵压。')
  if(s.kind==='storage')return task('按初选要求查找储热部件',
    '给出供回水温区、逐段功率、初末储热状态和可用容量。','先比较现有模块的完整周期曲线。如果没有匹配的整件，可按已有填充态物性初筛泡沫铜板。',[],
    {id:'copper-pcm',name:'泡沫铜相变储热板初筛'})
  if(s.kind==='carbon'){
    if(s.evidence==='filled')return task('准备两个安装方向的部件工况',
      '补齐板厚、局部热源范围与时间曲线、初始相态、冷却边界、接触热阻、体积焓和相态依赖。每组采用明细所列坐标映射。',
      '共用填充率、质量与边界，比较热点、首次达温限时间和液相率。用各向同性输入核对两组结果能否重合。',['COMSOL'])
    if(s.evidence==='micro')return task('先确认局部物性是否会改变选型',
      '附上敏感性结果、装配误差排除依据及无法直接补测复合件的原因。之后补韧带方向性测量或独立标定。',
      '仅在前提成立后，更新受影响的孔尺度方向和相态。把更新后的张量传回安装朝向比较。',['导热','COMSOL'],
      {id:'axis-projection',name:'核对韧带方向投影'})
    return task('查找填充态物性','按样品、温区、相态、填充率和坐标寻找等效张量。','裸泡沫的轴向数据不能确定填充态主值。先检索或补测，暂不启动孔尺度任务。')
  }
  if(!s.candidates.length)return task('先查找整件冷板','收集目标流量下的冷板热阻和压降，附流体、温度与装配条件。','将候选按优先级录入，从首个满足供液和热点要求的方案开始复核。')
  if(s.evidence==='layers')return task('用已有等效参数比较梯度泡沫铜',
    '固定外形、铜用量、热源、流量和装配。准备均匀件及两种反向层序，给出分层方向、厚度、孔隙率、热导率和阻力曲线。',
    '已知渗透率且符合线性 Darcy 区时，先估算串联总压降，再比较热点。只有局部场影响判断时才使用部件仿真。无需重算已有分层物性。',['COMSOL'],
    {id:'foam-pressure',name:'用分层渗透率初筛压降'})
  return task('定位分层冷板的关键缺口',
    '先查整件曲线和同工况分层物性。若缺层间压降，优先测叠层件。仅当这些数据能改变决策且无实测时，准备孔结构、流体、流向和边界。',
    '流阻可按流量点补算。需要局部换热时才建对流模型。回代整件热阻和压降，再核对工作点。',['流动','对流','导热'])
}
function compareNumeric(a,b){
  if(a.state!=='finished'||b.state!=='finished'||a.plugin.mode!=='numeric'||b.plugin.mode!=='numeric'||
     a.plugin.id!==b.plugin.id||a.plugin.fingerprint!==b.plugin.fingerprint||
     a.project!==b.project||a.revision!==b.revision)throw Error('这两条实验记录的设计或插件版本不一致。')
  const diff=(ports,left,right)=>ports.map(p=>{
    const x=left[p.key], y=right[p.key], delta=y-x
    return [p.label,p.unit,x,y,Number.isFinite(delta)?Number(delta.toPrecision(9)):'超出范围']
  })
  const changed=diff(a.plugin.inputs,a.inputs,b.inputs).filter(r=>r[2]!==r[3])
  const outputs=diff(a.plugin.outputs,a.result.values,b.result.values)
  return {changed,outputs}
}
if(typeof module!=='undefined')module.exports={designInput,parseRows,plot,researchTask,compareNumeric}
