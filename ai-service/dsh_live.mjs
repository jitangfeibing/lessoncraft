export const name = 'lessoncraft-live'
export const inject = ['agents']

export function apply(ctx) {
  // SDK 的会话通知只包含已提交的消息。将运行时的正文增量转成同一连接上的通知。
  ctx.on('agent/assistant-stream', ({ agent, frame }) => {
    if (frame.type !== 'chunk' || frame.chunk.type !== 'text-delta') return
    process.stdout.write(JSON.stringify({
      jsonrpc: '2.0',
      method: 'lessoncraft.text-delta',
      params: { sessionId: agent.session.id, text: frame.chunk.text },
    }) + '\n')
  })
}
