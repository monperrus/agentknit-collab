#!/usr/bin/env node
// A minimal, local, compatible collab relay — enough of collab.gakoy.com to
// run the whole thing offline in tests:
//
//   ws   /__watcher__?token=   the watcher's control channel (filetree in,
//                              "open <name>" out when a peer joins a document)
//   ws   /<token>/<path>       the per-file Yjs document (Hocuspocus)
//   GET  /api/watch?token=     server-sent events carrying the file tree
//
// Usage: mock-relay.js [--port 0]

import http from 'http'
import { WebSocketServer } from 'ws'
import { Hocuspocus } from '@hocuspocus/server'

const portArg = process.argv.indexOf('--port')
const PORT = portArg !== -1 ? Number(process.argv[portArg + 1]) : 0

// token -> { watcher: ws, tree: [], listeners: Set<res> }
const sessions = new Map()

function session(token) {
  let s = sessions.get(token)
  if (!s) { s = { watcher: null, tree: [], listeners: new Set() }; sessions.set(token, s) }
  return s
}

const hocuspocus = new Hocuspocus({
  quiet: true,
  onConnect({ documentName }) {
    // Tell the watcher to start sharing this file, like the real relay does
    // when the browser editor opens one.
    if (process.env.MOCK_RELAY_DEBUG) console.error('[relay] connect', documentName)
    const slash = documentName.indexOf('/')
    if (slash === -1) return Promise.resolve()
    const token = documentName.slice(0, slash)
    const name = documentName.slice(slash + 1)
    const s = sessions.get(token)
    if (s?.watcher?.readyState === 1) s.watcher.send(JSON.stringify({ type: 'open', name }))
    return Promise.resolve()
  },
})

const server = http.createServer((req, res) => {
  const url = new URL(req.url, 'http://localhost')
  if (url.pathname === '/api/watch') {
    const s = session(url.searchParams.get('token') || '')
    res.writeHead(200, {
      'content-type': 'text/event-stream',
      'cache-control': 'no-cache',
      connection: 'keep-alive',
    })
    res.write(`data: ${JSON.stringify(s.tree)}\n\n`)
    s.listeners.add(res)
    req.on('close', () => s.listeners.delete(res))
    return
  }
  res.writeHead(404).end('not found')
})

const wss = new WebSocketServer({ noServer: true })

server.on('upgrade', (req, socket, head) => {
  const url = new URL(req.url, 'http://localhost')

  if (url.pathname === '/__watcher__') {
    const token = url.searchParams.get('token') || ''
    wss.handleUpgrade(req, socket, head, ws => {
      const s = session(token)
      s.watcher = ws
      ws.on('message', raw => {
        try {
          const msg = JSON.parse(raw)
          if (msg.type !== 'filetree') return
          s.tree = msg.tree
          const data = `data: ${JSON.stringify(s.tree)}\n\n`
          for (const res of s.listeners) res.write(data)
        } catch {}
      })
      ws.on('close', () => { if (s.watcher === ws) s.watcher = null })
    })
    return
  }

  // Everything else is a document connection: the document name travels in
  // the Hocuspocus protocol itself ("<token>/<path>"), not in the URL.
  wss.handleUpgrade(req, socket, head, ws => {
    hocuspocus.handleConnection(ws, req)
  })
})

server.listen(PORT, '127.0.0.1', () => {
  process.stdout.write(JSON.stringify({ port: server.address().port }) + '\n')
})
