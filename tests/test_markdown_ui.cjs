const {test}=require('node:test')
const assert=require('node:assert/strict')
const {readFileSync}=require('node:fs')
const {join}=require('node:path')
const vm=require('node:vm')

// Load the offline scripts in page order, without CommonJS or access to a CDN.
const read=file=>readFileSync(join(__dirname,'../web',file),'utf8')
const context=vm.createContext({})
for(const [,file] of read('index.html').matchAll(/src="\/(vendor\/[^"]+\.js|markdown\.js)"/g))
  vm.runInContext(read(file),context,{filename:file})
const render=vm.runInContext('typeof renderMarkdown==="function" && renderMarkdown',context)

test('LBM answers show aligned tables, inline math in cells and a display fraction',()=>{
  assert.equal(typeof render,'function','index.html must load a Markdown renderer')
  const html=render(String.raw`## 基准参数

| 参数 | 符号 | 建议值 |
|---|---|---:|
| 流体 | — | 空气类流体 |
| 瑞利数 | \(Ra\) | $10^4$ |

根据**建议值**计算
\[
Ra=\frac{g\beta\Delta T H^3}{\nu\alpha}=10000
\]`)
  assert.match(html,/<h2>基准参数<\/h2>/)
  assert.match(html,/<strong>建议值<\/strong>/)
  assert.match(html,/<table>[\s\S]*<th>参数<\/th>[\s\S]*<td style="text-align:right">空气类流体<\/td>/)
  assert.equal(html.match(/<math /g)?.length,3)
  assert.match(html,/<td>.*<math .*<\/math>.*<\/td>/)
  assert.match(html,/<msup>/)
  assert.match(html,/<math [^>]*display="block".*<mfrac>/)
})

test('dollar blocks, code, escaped delimiters and invalid TeX stay independent',()=>{
  const html=render('$$\\sqrt{x}$$\n\n`$x$` 与 \\$5\n\n```python\nprint("\\(x\\)")\n```\n\n$\\badCommand{<img>}$ 后文 $y$')
  assert.match(html,/<math [^>]*display="block".*<msqrt>/)
  assert.match(html,/<code>\$x\$<\/code> 与 \$5/)
  assert.match(html,/<pre><code class="language-python">print\(.*\\\(x\\\)/)
  assert.match(html,/\\badCommand\{&lt;img&gt;\}.*后文/)
  assert.equal(html.match(/<math /g)?.length,2)
})

test('multiline equations preserve leading signs and coexist with lists and prices',()=>{
  const html=render(String.raw`系数 $ a + b $ 和标价 $5 到 $10 以及 $Ra$
$$
U = x \times y
- \alpha z
$$
\[
V = U
+ \beta
\]

- 说明`)
  assert.match(html,/<math .*<mo>\+<\/mo>.*标价 \$5 到 \$10 以及 <span class="katex">/)
  assert.equal(html.match(/display="block"/g)?.length,2)
  assert.equal(html.match(/<li>/g)?.length,1)
  assert.match(html,/<mi>α<\/mi>/)
  assert.match(html,/<mi>β<\/mi>/)
})

test('untrusted answers cannot inject markup, trigger image requests or create unsafe links',()=>{
  const html=render(String.raw`<script>alert(1)</script> <button data-act="edit">编辑</button>
![远程图片](https://example.org/track.png) [站内](/api/tools) [恶意](javascript:alert(1))
$\href{javascript:alert(1)}{x}$ $\includegraphics{https://example.org/track.png}$
[参考资料](https://example.org/guide)`)
  assert.match(html,/&lt;script&gt;/)
  assert.doesNotMatch(html,/<(?:script|button|img|image)\b|href="(?:\/|javascript:)/)
  assert.match(html,/<a [^>]*href="https:\/\/example.org\/guide"[^>]*rel="noopener noreferrer"/)
})
