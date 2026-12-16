import MarkdownIt from 'markdown-it'
import katex from 'katex'

const md = new MarkdownIt({ html:false, breaks:true })
md.inline.ruler.before('escape', 'formula', (state, silent) => {
  const { src, pos } = state
  if (src[pos] !== '$') return false
  const delimiter = src[pos + 1] === '$' ? '$$' : '$'
  const start = pos + delimiter.length
  let end = src.indexOf(delimiter, start)
  while (end !== -1 && src[end - 1] === '\\') end = src.indexOf(delimiter, end + 1)
  if (end <= start) return false
  const content = src.slice(start, end)
  if (delimiter === '$' && content.includes('\n')) return false
  if (!silent) {
    const token = state.push('formula', '', 0)
    token.markup = delimiter
    token.content = content
  }
  state.pos = end + delimiter.length
  return true
})
md.renderer.rules.formula = (tokens, index) => {
  const { markup, content } = tokens[index]
  try {
    return katex.renderToString(content, { displayMode:markup === '$$', trust:false, throwOnError:true })
  } catch {
    return md.utils.escapeHtml(markup + content + markup)
  }
}

// 只渲染本题已鉴权的对象 URL，忽略外链及材料中未授权的图片。
md.renderer.rules.image = (tokens, index, options, urls) => {
  const asset = tokens[index].attrGet('src').split('/').pop()
  const url = urls.get(asset)
  return url ? '<img alt="试题配图" src="' + md.utils.escapeHtml(url) + '">' : ''
}

export const renderQuizText = (text, urls = new Map()) => md.render(text || '', urls)
