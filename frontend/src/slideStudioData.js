export function hasSvgCover(pages) {
  return pages[0]?.layout === 'cover' && Boolean(pages[0].svg?.trim())
}

export function blankSlide(title = '空白页') {
  return { id: crypto.randomUUID(), title, layout: 'concept', points: [], tasks: [], notes: '' }
}

export function deckMarkdown(pages) {
  return pages.map(page => [
    '## ' + page.title,
    page.focus,
    ...(page.cards || []).map(card => '- ' + card.heading + '：' + card.body),
    ...(page.points || []).map(text => '- ' + text),
    ...(page.tasks || []).map(text => '- ' + text),
    page.source && '参考 · ' + page.source,
  ].filter(Boolean).join('\n')).join('\n\n')
}

export function outlineFromPages(title, pages) {
  return ['# ' + title, ...pages.filter(page => page.layout !== 'cover').map(page => [
    '## ' + page.title + ' [' + (page.layout || 'concept') + ']',
    page.focus && '- ' + page.focus,
    ...(page.cards || []).map(card => '- ' + card.heading + '：' + card.body),
    ...(page.points || []).map(text => '- ' + text),
    page.interaction && '> 互动：' + page.interaction,
    page.imagePrompt && '> 配图：' + page.imagePrompt,
  ].filter(Boolean).join('\n'))].join('\n\n')
}

export function textDraftPages(content) {
  return (content || '').split(/\n{2,}/).filter(block => block.trim() && !/^# [^\n]+\s*$/.test(block.trim()))
    .slice(0, 30).map(block => {
      const lines = block.split('\n').map(line => line.replace(/^#+\s*|^-\s*/, '').trim()).filter(Boolean)
      return { ...blankSlide(lines[0]?.slice(0, 120) || '正文'), points: lines.slice(1, 11) }
    })
}
