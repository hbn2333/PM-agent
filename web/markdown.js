// Local libraries only. Treat answers as untrusted text, including links and TeX.
const renderMarkdown=(()=>{
  const md=markdownit({html:false,breaks:true})
  md.validateLink=url=>/^https?:\/\//i.test(url)
  const rules=md.renderer.rules
  rules.image=(tokens,i)=>md.utils.escapeHtml(tokens[i].content)
  rules.link_open=(tokens,i,options,env,renderer)=>{
    tokens[i].attrSet('target','_blank')
    tokens[i].attrSet('rel','noopener noreferrer')
    return renderer.renderToken(tokens,i,options)
  }
  rules.table_open=()=>'<div class="mdTable"><table>'
  rules.table_close=()=>'</table></div>\n'

  // A sign at the beginning of a line in a display equation is not a list marker.
  md.block.ruler.before('fence','math',(state,start,limit,silent)=>{
    const line=i=>state.src.slice(state.bMarks[i]+state.tShift[i],state.eMarks[i]).trimEnd()
    const open=line(start)
    if(open!=='$$'&&open!=='\\[')return false
    const close=open==='$$'?'$$':'\\]'
    let end=start+1
    while(end<limit&&line(end)!==close){
      if(!state.isEmpty(end)&&state.sCount[end]<state.blkIndent)return false
      end++
    }
    if(end===limit||end===start+1)return false
    if(!silent){
      const token=state.push('math','math',0)
      token.markup=open
      token.content=state.getLines(start+1,end,state.blkIndent,false)
      state.line=end+1
    }
    return true
  },{alt:['paragraph']})

  // Parse delimiters before Markdown consumes backslashes or underscores.
  // Inline code and fenced code are already separate tokens.
  const delimiters=[['$$','$$'],['$','$'],['\\(','\\)'],['\\[','\\]']]
  md.inline.ruler.before('escape','math',(state,silent)=>{
    const {src,pos,posMax}=state
    const pair=delimiters.find(([open])=>src.startsWith(open,pos))
    if(!pair)return false
    const [open,close]=pair
    const start=pos+open.length
    let end=start
    while(end<posMax&&!src.startsWith(close,end))end+=src[end]==='\\'?2:1
    if(end+close.length>posMax)return false
    const content=src.slice(start,end)
    if(!content.trim())return false
    // Match both $Ra$ and $ Ra $ without pairing a price with the next formula.
    if(open==='$'&&(content.includes('\n')||/\d/.test(src[end+1])||
       /^\s/.test(content)!==/\s$/.test(content)))return false
    if(!silent){
      const token=state.push('math','math',0)
      token.content=content
      token.markup=open
    }
    state.pos=end+close.length
    return true
  })
  rules.math=(tokens,i)=>{
    const {content,markup}=tokens[i]
    const displayMode=markup==='$$'||markup==='\\['
    try{
      const math=katex.renderToString(content,{displayMode,output:'mathml',trust:false,
        throwOnError:true,strict:'ignore',maxExpand:500,maxSize:10})
      return displayMode?`<span class="mdEquation">${math}</span>`:math
    }catch{
      // A typo in one expression must not hide the rest of the answer.
      return `<code>${md.utils.escapeHtml(content)}</code>`
    }
  }
  return text=>`<div class="markdown">${md.render(text)}</div>`
})()
