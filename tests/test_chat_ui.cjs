const test=require('node:test')
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {runInNewContext}=require('node:vm')
const source=readFileSync(require.resolve('../web/app.js'),'utf8')
const project=(id='a',revision=1)=>({id,revision,latest:revision,name:id,
  spec:{kind:'research'},result:{},messages:[]})

async function workspace(renderMarkdown=s=>'<div class="markdown">'+s+'</div>',{probe=()=>({available:true,detail:'已连接'}),progress}={}){
  const requests=[],button={},hint={}
  const timers=new Map()
  function schedule(fn,delay){timers.set(fn,delay);return fn}
  async function tick(delay){
    const task=[...timers].find(([,ms])=>ms===delay)
    assert.ok(task,'missing timer '+delay)
    timers.delete(task[0])
    task[0]()
    await new Promise(resolve=>setImmediate(resolve))
  }
  const el={app:{classList:{remove(){}}},shade:{},modal:{addEventListener(){}},toast:{},
    left:{},codexConnection:{},right:{},header:{},feed:{scrollHeight:750,clientHeight:500},sending:{},view:{},
    answered:{querySelector:()=>({scrollIntoView(){el.answered.scrolled=true}})},
    dock:{set innerHTML(html){
      el.question=html?{value:'',dataset:{},focus(){}}:null
      el.askForm=html?{querySelector:s=>s==='.send'?button:hint}:null
    }}}
  const fetch=async(path,options)=>{
    const url=new URL(path,'http://localhost')
    const response=data=>({ok:true,json:async()=>data})
    if(path==='/api/list')return response([project(),project('b')])
    if(path==='/api/codex')return response(await probe())
    if(url.pathname==='/api/ask-status')return response(await progress(url))
    if(url.pathname==='/api/project')return response(project(url.searchParams.get('id'),Number(url.searchParams.get('revision'))||1))
    assert.equal(path,'/api/ask')
    const {id,revision,question}=JSON.parse(options.body)
    return new Promise((resolve,reject)=>requests.push({question,
      finish:()=>resolve(response({...project(id,revision),messages:[{question,answer:'已答复'}]})),
      offline:()=>resolve({ok:false,status:502,json:async()=>({error:'连接中断，问题可能已提交，未自动重发。',connection:true})}),
      fail:()=>reject(Error('连接中断'))}))
  }
  const app=runInNewContext(source+'\n;({openItem,act})',{
    document:{getElementById:id=>el[id],addEventListener(){},documentElement:{dataset:{}}},location:{search:''},
    clearTimeout:fn=>timers.delete(fn),setTimeout:schedule,URLSearchParams,fetch,
    projectUI:{main:()=>'',facts:()=>'',recent:async()=>{}},
    renderMarkdown
  })
  await new Promise(resolve=>setImmediate(resolve))
  assert.ok(el.question,el.toast.textContent)
  return {el,app,requests,button,hint,tick,timers,submit:()=>el.askForm.onsubmit({preventDefault(){}})}
}

test('提交即清空输入框，在对话末尾安全显示问题，禁止重复发送并保留下一条草稿',async()=>{
  const {el,requests,submit,button}=await workspace()
  el.question.value='  请帮我拟定参数\n<img src=x>  '
  const sent=submit()
  assert.equal(el.question.value,'')
  assert.match(el.sending.innerHTML,/请帮我拟定参数\n&lt;img src=x&gt;/)
  assert.match(el.sending.innerHTML,/正在连接/)
  assert.equal(el.feed.scrollTop,el.feed.scrollHeight)
  assert.ok(button.disabled)
  el.question.value='下一条草稿'
  await submit()
  assert.equal(requests.length,1)
  assert.equal(requests[0].question,'请帮我拟定参数\n<img src=x>')
  requests[0].finish()
  await sent
  assert.equal(el.question.value,'下一条草稿')
  assert.equal(el.sending.innerHTML,'')
  assert.equal(el.answered.innerHTML.match(/请帮我拟定参数/g).length,1)
  assert.match(el.answered.innerHTML,/class="markdown">已答复/)
  assert.ok(el.answered.scrolled)
  assert.equal(button.disabled,false)
})

test('仅瞬时连接错误退避重试两次；手动检测不重复发送问题',async()=>{
  let probes=0
  const {el,app,requests,tick,timers}=await workspace(undefined,{probe(){
    if(++probes<=3)return {available:false,retryable:true,detail:'工作区连接超时'}
    return {available:true,detail:'已连接'}
  }})
  await tick(1000)
  await tick(3000)
  assert.equal(probes,3)
  assert.equal(timers.size,0)
  assert.match(el.codexConnection.innerHTML,/工作区连接超时/)
  assert.match(el.codexConnection.innerHTML,/重连/)
  await Promise.all([app.act('reconnect'),app.act('reconnect')])
  assert.equal(probes,4)
  assert.match(el.codexConnection.innerHTML,/已连接/)
  assert.equal(requests.length,0)
  const offline=await workspace(undefined,{probe:()=>({available:false,detail:'请登录'})})
  assert.equal(offline.timers.size,0)
})

test('连接期间只读轮询，收到正在分析后停止，初始检测结果不得覆盖新状态',async()=>{
  let done,polls=0
  const {el,app,requests,tick,timers,submit}=await workspace(undefined,{
    probe:()=>new Promise(resolve=>{done=resolve}),
    progress(url){
      assert.equal(url.search,'?id=a&revision=1')
      return ++polls===1?{phase:'reconnecting',attempt:2,max_attempts:3,detail:'超时<script>'}:{phase:'answering'}
    }
  })
  el.question.value='咨询'
  const sent=submit()
  await tick(1000)
  assert.match(el.sending.innerHTML,/超时&lt;script&gt;.*重连.*1.*2/)
  await app.act('reconnect')
  await tick(1000)
  assert.match(el.sending.innerHTML,/正在分析/)
  assert.equal(timers.size,0)
  requests[0].finish()
  await sent
  done({available:false,detail:'超时',retryable:true})
  await new Promise(resolve=>setImmediate(resolve))
  assert.match(el.codexConnection.innerHTML,/已连接/)
  assert.equal(requests.length,1)
  assert.equal(timers.size,0)
})

test('咨询连接失败时保留原问题，重连只检测连接，迟到的进度无权更新状态',async()=>{
  let done
  const {el,app,requests,tick,submit}=await workspace(undefined,{progress:()=>new Promise(resolve=>{done=resolve})})
  el.question.value='超时问题'
  const sent=submit()
  await tick(1000)
  requests[0].offline()
  await sent
  done({phase:'answering'})
  await new Promise(resolve=>setImmediate(resolve))
  assert.match(el.codexConnection.innerHTML,/重连/)
  assert.match(el.toast.textContent,/未自动重发/)
  await app.act('reconnect')
  assert.equal(el.question.value,'超时问题')
  assert.equal(requests.length,1)
  assert.match(el.codexConnection.innerHTML,/已连接/)
})

test('渲染器故障时仍显示已收到的回答，不误报咨询失败或中断查阅上文',async()=>{
  const {el,requests,submit}=await workspace(()=>{throw Error('解析失败')})
  el.question.value='上次的建议'
  const sent=submit()
  el.feed.scrollTop=0
  requests[0].finish()
  await sent
  assert.match(el.answered.innerHTML,/已答复/)
  assert.equal(el.question.value,'')
  assert.equal(el.sending.innerHTML,'')
  assert.ok(!el.answered.scrolled)
})

test('咨询失败后恢复输入框，若有新草稿则保留草稿并支持重试原问题',async()=>{
  const {el,app,requests,submit,button}=await workspace()
  el.question.value='请拟定一套参数'
  let sent=submit()
  requests[0].fail()
  await sent
  assert.match(el.toast.textContent,/连接中断/)
  assert.equal(el.question.value,'请拟定一套参数')
  assert.equal(button.disabled,false)
  sent=submit()
  el.question.value='新草稿'
  requests[1].fail()
  await sent
  assert.equal(el.question.value,'新草稿')
  assert.match(el.sending.innerHTML,/请拟定一套参数.*重试/s)
  const retry=app.act('retryAsk/0')
  assert.equal(requests[2].question,'请拟定一套参数')
  requests[2].finish()
  await retry
  assert.equal(el.question.value,'新草稿')
  assert.equal(el.sending.innerHTML,'')
})

test('正在分析的消息与失败的输入按研究和版本隔离',async()=>{
  const {el,app,requests,submit,button,hint}=await workspace()
  el.question.value='版本一'
  const sent=submit()
  await app.openItem('b')
  assert.equal(el.sending.innerHTML,'')
  assert.match(hint.textContent,/其他会话/)
  assert.ok(button.disabled)
  await app.openItem('a')
  assert.match(el.sending.innerHTML,/版本一/)
  await app.openItem('a',2)
  assert.equal(el.sending.innerHTML,'')
  el.question.value='版本二'
  requests[0].fail()
  await sent
  assert.equal(el.question.value,'版本二')
  assert.equal(button.disabled,false)
  await app.openItem('a')
  assert.equal(el.question.value,'版本一')
  await app.openItem('a',2)
  assert.equal(el.question.value,'版本二')
})
