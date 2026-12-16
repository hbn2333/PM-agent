const {test}=require('node:test')
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {runInNewContext}=require('node:vm')
const source=readFileSync(require.resolve('../web/app.js'),'utf8')
const project=(id,lifecycle='active')=>({id,revision:2,latest:2,name:'研究 <'+id+'>',lifecycle,
  spec:{kind:'research'},result:{},messages:[]})

async function workspace(rows,{legacy=false,beforeDelete}={}){
  const calls=[],asks=[],button={},hint={}
  const el={app:{classList:{remove(){}}},shade:{},toast:{},left:{},right:{},header:{},feed:{},view:{},
    sending:{},answered:{},modal:{addEventListener(){},showModal(){this.open=true},close(){this.open=false}},
    dock:{set innerHTML(html){
      el.question=html?{value:'',dataset:{}}:null
      el.askForm=html?{querySelector:s=>s==='.send'?button:hint}:null
    }}}
  const fetch=async(path,options)=>{
    const url=new URL(path,'http://localhost')
    const reply=data=>({ok:true,json:async()=>structuredClone(data)})
    if(path==='/api/list')return reply(rows.filter(p=>p.lifecycle!=='deleted'))
    if(legacy&&['/api/trash','/api/lifecycle'].includes(path))
      return {ok:false,status:404,json:async()=>({error:'未找到该页面或接口'})}
    if(path==='/api/trash')return reply(rows.filter(p=>p.lifecycle==='deleted'))
    if(path==='/api/codex')return reply({detail:'测试'})
    if(url.pathname==='/api/project'){
      const row=rows.find(p=>p.id===url.searchParams.get('id'))
      assert.ok(row,'must not open an empty project')
      return reply({...row,revision:Number(url.searchParams.get('revision'))||row.latest})
    }
    const body=JSON.parse(options.body)
    const p=rows.find(p=>p.id===body.id)
    if(path==='/api/ask'){
      return new Promise((resolve,reject)=>asks.push({
        finish:()=>resolve(reply({...p,messages:[{question:body.question,answer:'已答复'}]})),
        cancel:()=>resolve(reply({cancelled:true})),
        fail:()=>reject(Error('网络中断'))
      }))
    }
    assert.equal(path,'/api/lifecycle')
    calls.push(body)
    assert.equal(body.revision,p.latest)
    assert.equal(body.expected,p.lifecycle)
    if(body.action==='delete'){
      if(beforeDelete)await beforeDelete()
      p.before=p.lifecycle
    }
    p.lifecycle={complete:'completed',reopen:'active',delete:'deleted',restore:p.before||'active'}[body.action]
    return reply({id:p.id,lifecycle:p.lifecycle})
  }
  const app=runInNewContext(source+'\n;({act,openItem,selected:()=>item?.id})',{
    document:{getElementById:id=>el[id],addEventListener(){},documentElement:{dataset:{}}},
    location:new URL('http://localhost'),URL,URLSearchParams,clearTimeout,setTimeout(){},fetch,
    projectUI:{main:()=>'',facts:()=>'',recent:async()=>{}}
  })
  await new Promise(resolve=>setImmediate(resolve))
  const ask=question=>{
    el.question.value=question
    return el.askForm.onsubmit({preventDefault(){}})
  }
  return {...app,el,calls,ask,asks,button,hint}
}

test('咨询期间可打开删除确认，取消删除或删除失败时继续原咨询',async()=>{
  const {el,act,ask,asks,button,calls}=await workspace([project('a')],{
    beforeDelete(){throw Error('实验正在运行')}
  })
  const pending=ask('保留回复')
  await act('delete/a')
  assert.match(el.modal.innerHTML,/停止.*咨询/)
  assert.match(el.modal.innerHTML,/已保存.*保留/)
  await act('close')
  assert.equal(calls.length,0)
  assert.match(el.sending.innerHTML,/正在连接/)
  await act('delete/a')
  await assert.rejects(act('confirmDelete/a'),/实验正在运行/)
  assert.ok(button.disabled)
  await act('close')
  asks[0].finish()
  await pending
  assert.match(el.answered.innerHTML,/保留回复/)
  assert.equal(button.disabled,false)
})

test('删除咨询中的唯一项目后恢复，旧请求不影响同版本的新问题或草稿',async()=>{
  for(const end of ['finish','fail','cancel']){
    const {el,act,ask,asks,button,selected}=await workspace([project('a')])
    const old=ask('旧问题')
    await act('delete/a')
    await act('confirmDelete/a')
    assert.equal(selected(),undefined)
    assert.match(el.view.innerHTML,/暂无研究/)
    await act('trash')
    await act('restore/a')
    assert.equal(button.disabled,false)
    const current=ask('新问题')
    el.question.value='新草稿'
    asks[0][end]()
    await old
    assert.ok(button.disabled)
    assert.match(el.sending.innerHTML,/新问题.*正在连接/s)
    assert.doesNotMatch(el.sending.innerHTML+el.answered.innerHTML,/旧问题|失败|重试/)
    assert.equal(el.question.value,'新草稿')
    assert.match(el.toast.textContent,/已恢复/)
    asks[1].finish()
    await current
    assert.match(el.answered.innerHTML,/新问题/)
    assert.equal(button.disabled,false)
  }
})

test('从侧栏删除咨询中的项目，只解除对应咨询，保留其他研究的输入',async()=>{
  const {el,openItem,act,ask,asks,button,hint,selected}=await workspace([project('a'),project('b'),project('c')])
  const old=ask('旧问题')
  await openItem('b')
  el.question.value='项目 B 草稿'
  await act('delete/c')
  await act('confirmDelete/c')
  assert.ok(button.disabled)
  await act('delete/a')
  await act('confirmDelete/a')
  assert.equal(selected(),'b')
  assert.equal(button.disabled,false)
  assert.doesNotMatch(hint.textContent,/其他会话/)
  assert.equal(el.question.value,'项目 B 草稿')
  asks[0].fail()
  await old
  assert.match(el.toast.textContent,/已移至回收站/)
})

test('删除应答前先收到旧咨询错误，确认成功后不再提示重试',async()=>{
  let release
  const {el,act,ask,asks,selected}=await workspace([project('a'),project('b')],{
    beforeDelete:()=>new Promise(resolve=>{release=resolve})
  })
  const old=ask('旧问题')
  await act('delete/a')
  const deleting=act('confirmDelete/a')
  asks[0].fail()
  await new Promise(resolve=>setImmediate(resolve))
  assert.ok(!el.toast.textContent)
  release()
  await Promise.all([old,deleting])
  assert.equal(selected(),'b')
  await act('trash')
  await act('restore/a')
  assert.equal(el.question.value,'')
  assert.equal(el.sending.innerHTML,'')
})

test('其他标签页删除研究后，取消应答使页面离开已删除研究并可继续输入',async()=>{
  const rows=[project('a'),project('b')]
  const {el,ask,asks,button,selected}=await workspace(rows)
  const old=ask('旧问题')
  rows[0].lifecycle='deleted'
  asks[0].cancel()
  await old
  assert.equal(selected(),'b')
  assert.equal(button.disabled,false)
  assert.doesNotMatch(el.left.innerHTML,/open\/a/)
  assert.equal(el.question.value,'')
  assert.equal(el.sending.innerHTML,'')
})

test('完成可撤回，分组、当前选择及未发草稿独立于研究结论',async()=>{
  const {el,act,selected,calls}=await workspace([project('a'),project('b')])
  assert.match(el.view.innerHTML,/标记完成/)
  assert.match(el.view.innerHTML,/删除/)
  el.question.value='待发送'
  await act('complete/a')
  assert.equal(el.question.value,'待发送')
  assert.equal(selected(),'a')
  assert.match(el.view.innerHTML,/重新打开/)
  assert.match(el.left.innerHTML,/open\/a/)
  assert.doesNotMatch(el.left.innerHTML,/open\/b/)
  await act('group/active')
  assert.match(el.left.innerHTML,/open\/b/)
  await act('reopen/a')
  assert.deepEqual(calls.map(c=>c.action),['complete','reopen'])
  assert.equal(el.question.value,'待发送')
})

test('删除确认指向选中研究，取消不发请求，非当前项目操作不切走当前研究',async()=>{
  const {el,act,selected,calls}=await workspace([project('a'),project('b')])
  await act('delete/b')
  assert.match(el.modal.innerHTML,/研究 &lt;b&gt;/)
  assert.match(el.modal.innerHTML,/回收站/)
  assert.doesNotMatch(el.modal.innerHTML,/研究 <b>/)
  await act('close')
  assert.equal(calls.length,0)
  await act('delete/b')
  await act('confirmDelete/b')
  assert.equal(calls[0].id,'b')
  assert.equal(selected(),'a')
  assert.doesNotMatch(el.left.innerHTML,/open\/b/)
})

test('删除最后一个项目后可新建或从回收站恢复，保留完成状态',async()=>{
  const {el,act,selected}=await workspace([project('a','completed')])
  await act('delete/a')
  await act('confirmDelete/a')
  assert.equal(selected(),undefined)
  assert.equal(el.question,null)
  assert.match(el.view.innerHTML,/新建研究/)
  assert.match(el.left.innerHTML,/回收站/)
  await act('trash')
  assert.match(el.modal.innerHTML,/restore\/a/)
  await act('restore/a')
  assert.equal(selected(),'a')
  assert.match(el.view.innerHTML,/重新打开/)
})

test('从上游链接打开已删除项目仅供查看，历史版本没有误删整项的按钮',async()=>{
  const {el,openItem}=await workspace([project('a'),project('b','deleted')])
  await openItem('a',1)
  assert.doesNotMatch(el.view.innerHTML,/data-act="(?:delete|complete)\//)
  await openItem('b',1)
  assert.match(el.view.innerHTML,/回收站/)
  assert.match(el.view.innerHTML,/restore\/b/)
  assert.doesNotMatch(el.view.innerHTML,/data-act="(?:edit|review)"/)
  assert.equal(el.question,null)
})

test('工作台尚未重启时提示启动新服务，保留原有项目状态',async()=>{
  const {el,act,selected}=await workspace([project('a')],{legacy:true})
  await assert.rejects(act('complete/a'),err=>/start\.cmd/.test(err.message)&&!/任务结束/.test(err.message))
  await assert.rejects(act('trash'),/start\.cmd/)
  assert.equal(selected(),'a')
  assert.match(el.view.innerHTML,/标记完成/)
})
