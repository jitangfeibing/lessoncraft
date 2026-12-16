export const types = { single:'选择题', multiple:'多选题', judge:'判断题', blank:'填空题', open:'解答题', composite:'复合材料题', essay:'写作题' }
export const levels = ['基础','进阶','挑战']
export const grades = ['七年级上','七年级下','八年级上','八年级下','九年级上','九年级下']

export const scenes = { final:'期末试卷', unit:'单元测验', practice:'随堂练习' }

const chineseScenes = {
  final:[['single',4,3,'积累选择'], ['blank',2,5,'古诗文默写'], ['open',2,4,'综合问答'],
    ['composite',2,13,'现代文阅读'], ['composite',1,14,'古诗文阅读'], ['essay',1,50,'作文']],
  unit:[['single',4,3,'积累选择'], ['blank',2,4,'古诗文默写'], ['open',2,5,'综合问答'],
    ['composite',2,15,'阅读理解'], ['essay',1,40,'作文']],
  practice:[['single',2,3,'积累选择'], ['blank',1,6,'古诗文默写'], ['composite',1,18,'阅读理解']],
}

export function templateSections(scene = 'final', subject = '初中数学') {
  if (subject === '初中语文') return chineseScenes[scene].map(([type, count, score, title]) =>
    ({ type, count, score, title, difficulty:'' }))
  const rows = scene === 'practice' ? [['single', 3, 3], ['blank', 2, 3], ['open', 1, 5]]
    : scene === 'unit' || scene === true ? [['single', 10, 3], ['blank', 5, 4], ['open', 5, 10]]
    : [['single', 10, 3], ['blank', 6, 3], ['open', 9, 8]]
  return rows.map(([type, count, score]) => ({ type, count, score, difficulty:'' }))
}

export function cleanTag(value) {
  return value.replace(/[（(]\s*(?:本专题\s*)?共\s*\d+\s*页\s*[)）]/g, '').trim()
    .replace(/^(?:(?:第\s*[一二三四五六七八九十\d]+\s*(?:章|单元)|[-—–]?\s*\d+(?:[.．]\d+)+)[、\s.．:：]*)+/, '')
}

export function tagIndex(values) {
  const index = new Map()
  for (const raw of new Set(values)) {
    const label = cleanTag(raw)
    if (!label) continue
    if (!index.has(label)) index.set(label, [])
    index.get(label).push(raw)
  }
  return index
}

export const tagLabels = values => [...tagIndex(values).keys()]
export function rawTags(labels, index) {
  return labels.flatMap(label => index.get(label) || [label])
}

export function facetTagIndex(facets, selected) {
  const tags = (facets.knowledgePoints || []).map(tag => tag.value)
  // 统计只列前 120 项，干净的同名标签可能排在榜外。
  if (tags.length === 120) tags.push(...tagLabels(tags))
  return tagIndex([...tags, ...selected])
}

export function defaultTitle(form) {
  return form.grade + form.subject + (form.useMaterial ? '练习' : scenes[form.scene])
}

export function adjustmentForm(form, paper) {
  const copy = JSON.parse(JSON.stringify(form))
  if (copy.title === defaultTitle(form)) copy.title = ''
  if (!copy.useMaterial && copy.mode !== 'paper' && paper.groups.length) {
    copy.sections = paper.groups.map(({ title, type, count, score, difficulty }) => ({ title, type, count, score, difficulty }))
  }
  return copy
}

export function scopeText(form) {
  const tags = tagLabels(form.knowledgePoints)
  return tags.length > 2 ? tags.slice(0, 2).join('、') + ' 等 ' + tags.length + ' 项' : tags.join('、') || '全册综合'
}

export function paperSummary(paper, form) {
  const source = form.mode === 'paper' ? '参考卷仿出' : form.useMaterial ? '按讲义或要求出题'
    : scenes[form.scene] + ' · ' + scopeText(form)
  return [paper.grade, paper.subject, source].filter(Boolean).join(' · ')
}

export function newForm(seed) {
  return {
    scene:'final',
    mode:seed ? 'ai' : 'bank', useMaterial:!!seed, subject:'初中数学', grade:seed?.grade || grades[0],
    strategy:'bank_first', referenceGrade:'',
    title:seed?.title || '', knowledgePoints:[], sections:templateSections(), fillGaps:false, enrichMissing:false,
    difficulty:'基础', notes:'', material:seed?.content || '', referenceLibrary:null,
    counts:{ single:2, multiple:1, judge:1, blank:1, open:1, composite:0, essay:0 },
  }
}

export function referenceSummary(paper) {
  if (!paper?.sourcePaperTitle) return ''
  return '参考原卷：《' + paper.sourcePaperTitle + '》｜题库替换 ' + paper.replacedFromBank + ' 题 · AI 仿写 ' + paper.generatedVariants + ' 题'
}

export function plannedSections(form) {
  if (form.mode === 'paper') return []
  if (form.mode !== 'ai' || !form.useMaterial) return form.sections
  return Object.entries(form.counts).map(([type, count]) => ({ type, count, score:materialScore(type) }))
}

export const materialScore = type => ({ composite:15, essay:40 }[type] || 3)

export function totals(rows) {
  return rows.reduce((sum, row) => {
    const count = Number(row.count ?? 1)
    return { count:sum.count + count, score:sum.score + count * Number(row.score) }
  }, { count:0, score:0 })
}

export function normalizeQuestion(item, defaults = {}) {
  return {
    ...item, subject:item.subject || defaults.subject, grade:item.grade || defaults.grade,
    score:Number(item.score) || 3, difficulty:item.difficulty || defaults.difficulty || '基础',
    options:item.options || [], answers:item.answers || [], knowledgePoints:item.knowledgePoints || [],
    images:[...(item.images || [])], explanationImages:[...(item.explanationImages || [])],
    explanation:item.explanation || '',
    ...(item.type === 'composite' && {
      subQuestions:item.subQuestions.map(part => ({ options:[], explanation:'', ...part })),
      needsExplanation:item.subQuestions.some(part => !part.explanation?.trim()),
    }),
  }
}

// 卷内按大题保存顺序，服务端与 Word 使用扁平题目和各段实际题量。
export function groupQuestions(questions, sections = []) {
  if (sections.length) {
    let offset = 0
    const groups = sections.map(section => {
      const start = offset
      offset += Number(section.actualCount ?? section.count)
      const items = questions.slice(start, offset)
      return { title:section.title || types[section.type], type:section.type, questions:items,
        count:Math.max(Number(section.count) || 0, items.length),
        score:Number(section.score) || items[0]?.score || 3, difficulty:section.difficulty || '' }
    })
    if (offset === questions.length) return groups.filter(group => group.count)
  }
  const groups = []
  for (const question of questions) {
    const type = question.type
    if (groups.at(-1)?.type !== type) groups.push({ title:types[type], type, questions:[], count:0, score:question.score, difficulty:'' })
    groups.at(-1).questions.push(question)
    groups.at(-1).count++
  }
  return groups
}

export function normalizePaper(data, defaults = {}) {
  const questions = data.questions.map(q => normalizeQuestion(q, defaults))
  return {
    title:data.title || defaults.title, subject:data.subject || defaults.subject, grade:data.grade || defaults.grade,
    groups:groupQuestions(questions, data.sections),
    ...(data.sourcePaperTitle && {
      sourcePaperTitle:data.sourcePaperTitle, replacedFromBank:data.replacedFromBank,
      generatedVariants:data.generatedVariants, sourceFingerprints:data.sourceFingerprints,
    }),
  }
}

export function flattenPaper(paper, title) {
  const { groups, ...metadata } = paper
  const questions = groups.flatMap(group => group.questions)
  const sections = groups.map(group => ({
    title:group.title, type:group.type, actualCount:group.questions.length,
    count:group.count, score:group.score, difficulty:group.difficulty, totalScore:totals(group.questions).score,
  }))
  return { ...metadata, title, questions, sections, totalScore:totals(questions).score }
}

export function restoreDraft(draft) {
  const data = draft.data || {}
  if (data.paper) {
    const form = { ...newForm(), ...data.form, title:data.paper.title || draft.title || '' }
    if (form.mode !== 'ai') form.useMaterial = false
    if (form.mode === 'paper' && data.paper.grade) form.grade = data.paper.grade
    if (!data.form?.scene && totals(form.sections).count === 20) form.scene = 'unit'
    return { form, paper:normalizePaper(data.paper, form) }
  }
  const { questions, counts, ...fields } = data
  const form = { ...newForm(), ...fields, title:data.title || draft.title || '', mode:'ai', useMaterial:true }
  if (!Array.isArray(questions)) return { form, paper:null, legacy:draft.content }
  form.counts = Object.fromEntries(Object.keys(types).map(type =>
    [type, counts ? counts[type] || 0 : questions.filter(q => q.type === type).length]))
  return { form, paper:normalizePaper(data, form) }
}

export function editableQuestion(question) {
  // 换题或补解析后，题目内部的数组仍可能是响应式代理。
  return JSON.parse(JSON.stringify(question))
}

export function replaceQuestion(group, index, item) {
  group.questions[index] = normalizeQuestion(item, group.questions[index])
}

export function moveQuestion(group, index, step) {
  const items = group.questions
  const target = index + step
  if (!items[index] || !items[target]) return
  const [item] = items.splice(index, 1)
  items.splice(target, 0, item)
}

function exclusions(paper) {
  const questions = paper.groups.flatMap(group => group.questions)
  return {
    excludeIds:questions.flatMap(q => [q.id, q.parentId]).filter(Boolean),
    excludeFingerprints:[...(paper.sourceFingerprints || []), ...questions.map(q => q.fingerprint).filter(Boolean)],
  }
}

export function swapRequest(paper, question, index = new Map()) {
  const { id, fingerprint, parentId, subject, grade, type, score, difficulty, knowledgePoints } = question
  const points = rawTags(tagLabels(knowledgePoints), index)
  return {
    question:{ id, fingerprint, parentId, subject, grade, type, score, difficulty,
      knowledgePoints:[...new Set([...knowledgePoints, ...points])] },
    ...exclusions(paper),
  }
}

export function sectionRequest(paper, form, group, target, fill = false, index = new Map()) {
  const { title, type, score, difficulty } = group
  const variant = form.mode === 'variant' || (form.mode === 'paper' && form.strategy === 'variant_all')
  const mode = fill || form.mode === 'ai' ? 'ai' : variant ? 'variant' : 'bank'
  const tags = form.mode === 'paper' || form.useMaterial
    ? group.questions.flatMap(q => q.knowledgePoints) : form.knowledgePoints
  const originals = tagIndex(tags)
  const knowledgePoints = [...new Set([...originals.keys()].flatMap(label => [
    ...originals.get(label), ...(index.get(label) || []),
  ]))]
  return {
    subject:paper.subject, grade:paper.grade, paperTitle:form.title, mode,
    knowledgePoints,
    sections:[{ title, type, score, difficulty, count:target - group.questions.length }],
    fillGaps:fill || (form.mode !== 'paper' && form.fillGaps),
    enrichMissing:form.enrichMissing,
    ...exclusions(paper),
  }
}

export function setSectionScore(group, score) {
  group.score = score
  for (const question of group.questions) {
    if (question.type === 'composite') {
      const parts = question.subQuestions
      let remaining = score
      let weight = totals(parts).score
      question.subQuestions = parts.map((part, i) => {
        const share = Math.round(remaining * part.score / weight)
        const points = Math.max(1, Math.min(share, remaining - parts.length + i + 1))
        remaining -= points
        weight -= part.score
        return { ...part, score:points }
      })
    }
    question.score = score
  }
}

// 只对尾部增删。即使服务返回重复或超量题目，也保留卷内原对象与顺序。
export function resizeSection(paper, group, target, additions = []) {
  if (!Number.isInteger(target) || target < 1 ||
      paper.groups.reduce((n, item) => n + (item === group ? target : item.count), 0) > 100)
    throw new Error('请核对题量，全卷最多 100 题')
  const { excludeIds, excludeFingerprints } = exclusions(paper)
  group.count = target
  group.questions.splice(target)
  for (const q of additions) {
    if (group.questions.length >= target) break
    if (q.type !== group.type || excludeIds.includes(q.id) || excludeIds.includes(q.parentId) ||
        excludeFingerprints.includes(q.fingerprint)) continue
    group.questions.push(normalizeQuestion({ ...q, score:group.score }, paper))
    if (q.id) excludeIds.push(q.id)
    if (q.parentId) excludeIds.push(q.parentId)
    if (q.fingerprint) excludeFingerprints.push(q.fingerprint)
  }
}
