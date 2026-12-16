const SVG_NS = 'http://www.w3.org/2000/svg'
const XLINK_NS = 'http://www.w3.org/1999/xlink'
const ASSET_NAME = /^[a-zA-Z0-9_-]{4,64}\.(png|jpe?g|webp)$/
const PREVIEW_ELEMENTS = new Set('g defs rect circle ellipse line path polyline polygon text tspan image linearGradient stop clipPath marker title desc'.split(' '))
const PREVIEW_ATTRS = new Set((
  'viewBox preserveAspectRatio transform x y dx dy width height rx ry cx cy r x1 y1 x2 y2 d points ' +
  'stroke-width stroke-linecap stroke-linejoin stroke-dasharray stroke-dashoffset fill-opacity stroke-opacity opacity ' +
  'font-size font-weight font-family text-anchor gradientUnits offset stop-opacity refX refY markerWidth markerHeight orient markerUnits'
).split(' '))
const LOCAL_PAINT = /^url\(#([\w.-]+)\)$/
const COLOR = /^(?:#[\da-f]{3,8}|[a-z]+|rgba?\([\d.,%\s]+\))$/i
const DATA_IMAGE = /^data:image\/(?:png|jpeg|webp);base64,[a-z\d+/]+=*$/i

function readSvg(svg) {
  const root = new DOMParser().parseFromString(svg, 'image/svg+xml').documentElement
  if (root.localName !== 'svg' || root.namespaceURI !== SVG_NS) throw new Error('无法读取本页 SVG')
  return root
}

export function safePreviewSvg(svg) {
  if (/<!\s*(?:DOCTYPE|ENTITY)/i.test(svg)) throw new Error('无法读取本页 SVG')
  const root = readSvg(svg)
  const references = new Map()
  const prefix = 'slide-' + crypto.randomUUID() + '-'
  for (const node of root.querySelectorAll('*')) {
    if (node.namespaceURI !== SVG_NS || !PREVIEW_ELEMENTS.has(node.localName)) node.remove()
    else if (root.contains(node) && ['linearGradient', 'clipPath', 'marker'].includes(node.localName)
             && /^[\w.-]+$/.test(node.id) && !references.has(node.id)) {
      references.set(node.id, node)
    }
  }
  for (const node of [root, ...root.querySelectorAll('*')]) {
    for (const attr of [...node.attributes]) {
      const { name, value } = attr
      let keep = !attr.namespaceURI && PREVIEW_ATTRS.has(name)
      if (!attr.namespaceURI && ['fill', 'stroke', 'stop-color', 'clip-path', 'marker-end'].includes(name)) {
        const id = value.match(LOCAL_PAINT)?.[1]
        const target = references.get(id)
        const tag = { 'clip-path': 'clipPath', 'marker-end': 'marker' }[name]
        if (target?.localName === (tag || 'linearGradient')) {
          node.setAttribute(name, `url(#${prefix}${id})`)
          continue
        }
        keep = tag ? value === 'none' : COLOR.test(value)
      }
      if (node.localName === 'image' && attr.localName === 'href'
          && (!attr.namespaceURI || attr.namespaceURI === XLINK_NS) && DATA_IMAGE.test(value)) {
        if (!attr.namespaceURI) continue
        node.setAttribute('href', value)
      }
      if (name === 'data-text-id' && !attr.namespaceURI && ['text', 'tspan'].includes(node.localName)
          && /^t\d+$/.test(value)) keep = true
      if (!keep) node.removeAttributeNode(attr)
    }
  }
  for (const [id, node] of references) node.id = prefix + id
  return root
}

function imageRef(node) {
  return (node.getAttribute('href') || node.getAttributeNS(XLINK_NS, 'href') || '').replace(/^ASSET:/, '')
}

function imageSlot(node, index, slots) {
  const ref = imageRef(node)
  return node.getAttribute('data-slot') || slots.find(item => item.asset && item.asset === ref)?.slot
    || ref || 'IMAGE_' + (index + 1)
}

export function slideImageSlots(page) {
  if (!page.svg?.trim()) {
    return [{ slot: 'LEGACY', asset: page.imageAsset || '', prompt: page.imagePrompt || '', caption: page.imageCaption || '' }]
  }
  const slots = new Map((page.images || []).map(item => [item.slot, item]))
  const images = readSvg(page.svg).getElementsByTagNameNS(SVG_NS, 'image')
  for (const [index, node] of Array.from(images).entries()) {
    const ref = imageRef(node)
    const slot = imageSlot(node, index, page.images || [])
    const existing = slots.get(slot)
    slots.set(slot, {
      slot,
      prompt: existing?.prompt || '',
      caption: existing?.caption || '',
      asset: ASSET_NAME.test(ref) ? ref : (existing?.asset || ''),
    })
  }
  return [...slots.values()]
}

export function setSlideImage(page, slot, asset, prompt, caption) {
  if (!ASSET_NAME.test(asset)) throw new Error('配图服务返回了无效的资源名')
  if (!page.svg?.trim()) {
    return { ...page, layout: 'visual', imageAsset: asset, imagePrompt: prompt, imageCaption: caption,
      visualKind: 'upload' }
  }
  const svg = readSvg(page.svg)
  const slots = slideImageSlots(page)
  const previous = slots.find(image => image.slot === slot)
  const nodes = Array.from(svg.getElementsByTagNameNS(SVG_NS, 'image'))
  const matching = nodes.filter((node, index) => imageSlot(node, index, page.images || []) === slot)
  if (!matching.length) {
    const node = svg.ownerDocument.createElementNS(SVG_NS, 'image')
    const x = 914
    const y = [487, 273, 59].find(top => nodes.every(other => {
      const left = Number(other.getAttribute('x'))
      const upper = Number(other.getAttribute('y'))
      const right = left + Number(other.getAttribute('width'))
      const lower = upper + Number(other.getAttribute('height'))
      return x >= right || x + 310 <= left || top >= lower || top + 175 <= upper
    })) ?? 487
    for (const [key, value] of Object.entries({ x, y, width: 310, height: 175 })) node.setAttribute(key, value)
    svg.append(node)
    matching.push(node)
  }
  for (const node of matching) {
    node.removeAttributeNS(XLINK_NS, 'href')
    node.setAttribute('data-slot', slot)
    node.setAttribute('href', 'ASSET:' + asset)
    node.setAttribute('preserveAspectRatio', 'xMidYMid slice')
  }
  const image = { slot, prompt, asset, caption }
  return { ...page, svg: new XMLSerializer().serializeToString(svg),
    images: previous ? slots.map(item => item.slot === slot ? image : item) : [...slots, image] }
}

function normalized(text) {
  return text.replace(/\s+/g, '')
}

export function titleTextNodes(nodes, value) {
  const target = normalized(value)
  if (!target) return []
  // 封面可能先显示与标题同名的栏目标签，优先匹配其后的标题。
  for (let index = nodes.length - 1; index >= 0; index--) {
    const node = nodes[index]
    let combined = normalized(node.text)
    const matching = [node]
    for (let next = index + 1; next < nodes.length && combined !== target && target.startsWith(combined); next++) {
      combined += normalized(nodes[next].text)
      matching.push(nodes[next])
    }
    if (combined === target) return matching
  }
  return []
}

export function updateSlideText(page, result, nodes, patches) {
  const replacements = new Map(nodes.filter(node => Object.hasOwn(patches, node.id)).map(node => [node.text.trim(), patches[node.id]]))
  const replace = value => typeof value === 'string' ? (replacements.get(value.trim()) ?? value) : value
  const titleNodes = titleTextNodes(nodes, page.title)
  const patchedTitle = titleNodes.some(node => Object.hasOwn(patches, node.id))
    ? titleNodes.map(node => patches[node.id] ?? node.text).join('').trim()
    : ''
  return {
    ...page,
    svg: result.svg,
    title: (patchedTitle || page.title).slice(0, 120),
    subtitle: (replace(page.subtitle) || '').slice(0, 160),
    focus: (replace(page.focus) || '').slice(0, 300),
    interaction: (replace(page.interaction) || '').slice(0, 240),
    source: (replace(page.source) || '').slice(0, 240),
    points: (page.points || []).map(replace),
    tasks: (page.tasks || []).map(replace),
    labels: (page.labels || []).map(replace),
    cards: (page.cards || []).map(card => ({
      heading: (replace(card.heading) || '').slice(0, 80), body: (replace(card.body) || '').slice(0, 260),
    })),
  }
}
