// 保留原文偏移，修改一段时不重新拼装其他章节或历史引用。
export function lessonPaper(text) {
  const headings = [...text.matchAll(/^(#{1,4})([ \t]+)([^\r\n]*)(?:\r?\n|$)/gm)]
    .map(({0:line,1:hashes,2:space,3:title,index}) => ({
      offset:index, level:hashes.length, title, start:index + line.length,
      titleStart:index + hashes.length + space.length,
    }))
  if (!headings.length || headings[0].offset) {
    headings.unshift({offset:0,level:0,title:'',start:0,titleStart:0})
  }
  let process = false
  let total = 0
  const stamp = n => String(n).padStart(2,'0')
  const parts = headings.map((heading,i) => {
    const {level,title,start,titleStart} = heading
    if (level <= 2) process = /教学过程/.test(title)
    const step = process && level >= 3
    const body = text.slice(start,headings[i+1]?.offset ?? text.length)
    const time = step && title.match(/[（(]\s*(\d+)\s*分钟\s*[）)]\s*$/)
    // 旧稿把用时写在正文开头，微调时只改原位置的数字。
    const legacy = step && !time && body.match(/^\s*(?:\*\*)?用时[：:\s*]*(\d+)\s*分钟/)
    const match = time || legacy
    const minutes = match ? Number(match[1]) : 0
    const minuteStart = match ? (time ? titleStart : start) + match.index + match[0].indexOf(match[1]) : null
    const from = total
    total += minutes
    return {
      ...heading, body, process:process && level <= 2, step,
      name:time ? title.slice(0,time.index) : title,
      minutes, minuteStart, minuteLength:match ? match[1].length : 0,
      range:match ? stamp(from) + '–' + stamp(total) + "'" : '',
    }
  })
  return {parts,total}
}
