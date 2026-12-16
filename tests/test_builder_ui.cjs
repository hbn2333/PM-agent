const test=require('node:test')
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {runInNewContext}=require('node:vm')
const read=name=>readFileSync(require.resolve('../web/'+name+'.js'),'utf8')
const run='f'.repeat(32),second='b'.repeat(32),plugin='comsol-model'
const cap={plugin,model:'COMSOL 自主建模',scope:'有限元',defaults:{rounds:2,cores:0}}
const project={id:'a'.repeat(32),revision:1,latest:1,spec:{kind:'research',topic:plugin,question:'开孔板导热'},result:{compute:cap},messages:[]}
const record={plugin:{id:plugin,mode:'pilot',fingerprint:'sha'},state:'finished',run,
   inputs:{dimension:2,physics:'heat',mesh_mm:.25,coefficient:12,source:500,advection:[0,0,0],plan:{cores:3,bounds_mm:[0,12,0,6,0,0]},
     shapes:[{op:'add',kind:'box',x:0,y:0,dx:12,dy:6},{op:'subtract',kind:'ball',x:6,y:3,r:1}],
     boundaries:[{kind:'value',value:22,box:[0,0,0,6,0,0]}],regions:[]},
   result:{verified:true,ok:true,detail:'完成',metrics:{min:22,max:36,mean:30,measure:22e-6,balance_error:.005},
     field:{nx:3,ny:3,values:[22,31,36,22,null,35,22,29,30],bounds_mm:[0,12,0,6,0,0]},cores:3,elements:10342}}
function moduleUI(extra={}){
 return runInNewContext(read('builder')+'\n;builderUI',{esc:s=>String(s).replaceAll('<','&lt;'),...extra})
}
test('COMSOL general model records distinguish geometry, solved fields and failures',()=>{
 const ui=moduleUI()
 const html=ui.report(record,true,false)
 for(const expected of ['圆','0.25','36','°C','<canvas','result.mph','field.csv','model.json'])assert.ok(html.includes(expected),expected)
 for(const state of ['running','failed','interrupted']){
   const content=ui.report({...record,state,result:{...record.result,detail:'<script>'}},true,false)
   assert.doesNotMatch(content,/result\.mph|field\.csv|<script>|<canvas/)
   assert.equal(content.includes('lab/stop'),state==='running')
 }
 assert.doesNotMatch(ui.report({...record,run:'<img>'},true,false),/comsol-file|<img>/)
})
test('fields outside a model stay transparent and coordinates are lower-left oriented',()=>{
 let frame
 const context={createImageData:(w,h)=>({data:new Uint8ClampedArray(4*w*h)}),putImageData:img=>{frame=img.data}}
 const canvas={getContext:()=>context}
 const ui=moduleUI({$:id=>id==='builderField'?canvas:{}})
 ui.paint(record)
 assert.equal(frame.length,36)
 assert.equal(frame[19],0)
 assert.equal(frame[3],255)
 assert.notDeepEqual(frame.slice(8,12),frame.slice(32,36))
})
test('3D records label a slice and preserve physical field units',()=>{
 const ui=moduleUI()
 for(const [physics,unit] of Object.entries({electric:'V',diffusion:'mol/m³',darcy:'Pa'})){
   const html=ui.report({...record,inputs:{...record.inputs,physics,dimension:3},
      result:{...record.result,field:{...record.result.field,z_mm:2.5}}},true,false)
   assert.ok(html.includes(unit))
   assert.match(html,/2\.5 mm/)
 }
})
async function workspace({active=false}={}){
 const requests=[],el={app:{classList:{remove(){}}},shade:{},modal:{addEventListener(){}},toast:{},
   left:{},codexConnection:{},right:{},header:{},feed:{scrollHeight:750,clientHeight:500},sending:{},view:{},
   answered:{querySelector:()=>({scrollIntoView(){}})},dock:{set innerHTML(html){
     el.question={value:'',dataset:{},focus(){}}
     el.allowCompute={checked:true}
     el.askForm={querySelector:()=>({})}
     el.builderRounds={value:'2'}
   }}}
 const response=data=>({ok:true,json:async()=>data})
 let finish
 const fetch=async(path,options)=>{
   if(path==='/api/list')return response([project])
   if(path.startsWith('/api/project'))return response({...project})
   if(path.startsWith('/api/ask-status'))return response(active?
     {builder:true,rounds:3,phase:'solving',detail:'求解中',run}:{phase:'idle'})
   if(path==='/api/codex')return response({available:true})
   const body=JSON.parse(options.body)
   requests.push([path,body])
   if(path==='/api/stop-compute')return response({requested:true})
   assert.equal(path,'/api/ask')
   return new Promise(ok=>{finish=()=>ok(response({...project,messages:[{question:body.question,answer:'完成',run:second,runs:[run,second]}]}))})
 }
 const app=runInNewContext(read('builder')+'\n;'+read('app')+'\n;({act,send})',{
   document:{getElementById:id=>el[id],addEventListener(){},documentElement:{dataset:{}}},location:{search:''},
   clearTimeout(){},setTimeout(){},URLSearchParams,fetch,crypto:{randomUUID:()=>run},
   projectUI:{main:()=>'',facts:()=>'',recent:async()=>{}}, renderMarkdown:String
 })
 await new Promise(resolve=>setImmediate(resolve))
 assert.ok(el.question,el.toast.textContent)
 return {el,requests,app,finish:()=>finish()}
}
test('reloading during a solve restores stopping and progress without replaying the request',async()=>{
 const {el,requests,app}=await workspace({active:true})
 assert.match(el.sending.innerHTML,/stopCompute/)
 assert.match(el.sending.innerHTML,new RegExp('lab/record:'+run))
 assert.equal(el.builderRounds.value,'3')
 assert.equal(el.builderRounds.disabled,true)
 await app.act('stopCompute')
 assert.deepEqual(requests,[['/api/stop-compute',{id:project.id,revision:project.revision}]])
})
test('builder may iterate within a user-chosen limit, stops whole turn and links every record',async()=>{
 const {el,requests,app,finish}=await workspace()
 el.builderRounds.value='4'
 await app.act('prompt')
 assert.match(el.question.value,/COMSOL/)
 assert.doesNotMatch(el.question.value,/MPI/)
 assert.equal(requests.length,0)
 const pending=app.send()
 assert.equal(requests[0][1].rounds,4)
 assert.match(el.sending.innerHTML,/stopCompute/)
 await app.act('stopCompute')
 assert.equal(requests[1][0],'/api/stop-compute')
 assert.deepEqual(requests[1][1],{id:project.id,revision:project.revision})
 finish()
 await pending
 for(const id of [run,second])assert.equal(el.answered.innerHTML.split('lab/record:'+id).length,2)
})
test('unchecking local execution and preserving a draft never authorize solver iterations',async()=>{
 const {el,requests,app,finish}=await workspace()
 el.question.value='只分析'
 await app.act('builderRun')
 assert.equal(requests.length,0)
 assert.equal(el.question.value,'只分析')
 el.allowCompute.checked=false
 const pending=app.send()
 assert.equal(requests[0][1].rounds,undefined)
 assert.equal(requests[0][1].compute,undefined)
 finish()
 await pending
})
