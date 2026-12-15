// Export a local study with its matching raw batch. No browser dependencies or network.
const fs=require('node:fs')
const path=require('node:path')
const {createHash}=require('node:crypto')
const {report}=require('../web/ltne.js')
const read=file=>fs.readFileSync(file,'utf8')

function exportReport(studyFile,sampleFile,output){
 const s=JSON.parse(read(studyFile)),r=s.ltne?.result
 const source=fs.readFileSync(sampleFile)
 if(s.investigation!=='ltne'||s.status!=='tested'||r?.audit?.ok!==true||
    createHash('sha256').update(source).digest('hex')!==r.raw_digest)
   throw Error('需要通过审查的双温研究和与之匹配的样本文件。')
 const p=s.ltne.plan.inputs
 const samples=JSON.parse(source)
 const css=read(path.join(__dirname,'../web/ltne.css'))
 const csv=[['case','model','flow_L_min','duration_s','N','ratio','g_W_m3K','probe_W','steady_C','pulse_C',
             'max_gap_steady_K','max_gap_pulse_K','outlet_C','stored_J','exported_J','balance','time_error_C']]
 const bounds=[r,r.challenge].map((entry,index)=>entry.baseline.map(a=>[a.limit_w]))
 for(const {task,arm,conditions:c,values:v} of samples){
   const mode=c.g==null?'LTE':p.g_values.includes(c.g)?'LTNE':'strong'
   const numeric=[c.flow*60000,c.pulse,c.n,p.ratios[arm],c.g??'',c.power,v.steady_c,v.pulse_c,
     v.delta_steady_k??'',v.delta_pulse_k??'',v.outlet_c,v.stored_j,v.exported_j,v.balance,v.time_error_c]
   if(!['main','challenge'].includes(task)||!numeric.every(value=>value===''||Number.isFinite(value)))
      throw Error('条件或样本数据不完整。')
   csv.push([task,mode,...numeric])
   if(mode==='LTNE')bounds[Number(task==='challenge')][arm].push((p.limit-c.inlet)*c.power/(v.steady_c-c.inlet))
 }
 const limits=bounds.map(pair=>pair.map(values=>[Math.min(...values),Math.max(...values)]))
 if(!limits.flat(2).every(Number.isFinite)||![p.flow,p.challenge.flow,p.limit,p.power,p.probe_power,p.challenge.power].every(Number.isFinite))
    throw Error('研究输入无效。')
 const html=`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>PM-Agent 1.0 · 泡沫铜冷板双温试验</title><style>
*{box-sizing:border-box}body{margin:0;background:#edf2ef;color:#142f2e;font:15px/1.7 "Microsoft YaHei",sans-serif}
main{max-width:850px;background:white;margin:auto;padding:clamp(15px,4vw,48px)}header{color:#087463;letter-spacing:.12em;font-weight:700}
h1{font-size:clamp(25px,4vw,35px);line-height:1.3;margin:16px 0}h3,p{margin:.55em 0}h2{font-size:18px}
.between,.row{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
#explore{background:#123936;color:#fff;padding:18px;border-radius:12px;margin:24px 0}
#explore h2{margin:0}#explore small{display:block;color:#cee1db}input{width:100%;accent-color:#9dedc9}
output{font-size:24px;font-weight:bold}button,select{background:#edf6f0;color:#184940;border:none;font:inherit;
border-radius:6px;padding:4px 12px;cursor:pointer}button:hover{background:#b7f4d8}
summary{cursor:pointer}table{border-collapse:collapse;width:100%;text-align:left}th,td{border-bottom:1px solid #ddd}
footer{overflow-wrap:anywhere;font:12px/1.6 monospace;color:#45685f}
${css}
.lnPanel,.lnPanel .lnDecision p,.lnPanel .lnReasons p,.lnPanel .lnChart article{font-size:14px}
.lnPanel summary{color:#086956}#decision{min-height:2em}
@media print{body,main{background:white;padding:0}#explore{background:white;color:black;border:1px solid}#explore small{color:#333}
input,button{display:none}.lnChart,.lnDecision,article,tr{break-inside:avoid}*{print-color-adjust:exact}}
</style><main>
<header>PM-AGENT &nbsp; / &nbsp; 01　冷板选型</header>
<h1>分开计算铜和水的温度后，<br>冷板还能承担多少热负荷？</h1>
<p>两种杆径比，四档假设相间换热系数。直接计算 ${p.probe_power} W 热点温升，再按恒物性线性关系推算达到 ${p.limit} ℃ 的持续负载。</p>
<section id="explore"><div class="row"><h2>改变负载，查看研究建议</h2><select aria-label="流量" id="flow">
<option value="0">${+(p.flow*60000).toFixed(4)} L/min　原工况</option>
<option value="1">${+(p.challenge.flow*60000).toFixed(4)} L/min　变流量</option></select></div>
<div class="row"><output for="load" id="watts"></output><div>
${[...new Set([p.probe_power,p.challenge.power,750,p.power])].sort((a,b)=>a-b).map(v=>'<button value="'+v+'">'+v+' W</button>').join(' ')}
</div></div><input id="load" type="range" min="0" max="${Math.max(2000,p.power)}" value="${p.power}" step="any" aria-label="持续负载 W">
<p id="decision" aria-live="polite"></p><small id="interval"></small>
<small>复用两档网格及单温基准，允许两种材料的相间换热系数不同。以下为原研究快照，不随滑块变化。</small></section>
${report(s)}<footer>SHA-256 · samples.json<br>${r.raw_digest}</footer></main>
<script>
const ranges=${JSON.stringify(limits)}
const el=id=>document.getElementById(id)
function update(){
 const w=+el('load').value
 const current=ranges[+el('flow').value]
 const answer=current.map(([lo,hi])=>w<=lo?'通过':w>hi?'超限':'待定')
 const action=answer.includes('待定')?'先补相间换热或热点实测。':answer.every(x=>x==='超限')?'回到部件或系统调整设计。':'复核通过方案的泵压与实物边界。'
 el('watts').textContent=+w.toFixed(2)+' W'
 el('interval').textContent='温限负载　'+current.map(([lo,hi],i)=>'AB'[i]+' '+lo.toFixed(1)+'–'+hi.toFixed(1)+' W').join('　·　')
 el('decision').textContent='A '+answer[0]+'　·　B '+answer[1]+'　'+action
}
el('load').oninput=el('flow').onchange=update
for(const button of document.querySelectorAll('button'))button.onclick=()=>{el('load').value=button.value;update()}
update()
</script></html>`
 fs.mkdirSync(output,{recursive:true})
 fs.writeFileSync(path.join(output,'index.html'),html)
 fs.writeFileSync(path.join(output,'samples.csv'),csv.map(row=>row.join(',')).join('\r\n')+'\r\n')
}

if(require.main===module){
 if(process.argv.length!==5)throw Error('node tools/ltne_report.cjs study.json samples.json output-dir')
 exportReport(...process.argv.slice(2))
}
module.exports={exportReport}
