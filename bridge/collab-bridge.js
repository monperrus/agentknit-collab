#!/usr/bin/env node
// collab-bridge — expose a gakoy-collab session as a small localhost HTTP API.
//
// The coding agent is a Python process; the collab session speaks Yjs over
// Hocuspocus, which lives in JavaScript. This bridge is the thin adapter: it
// joins the session exactly like the browser editor does (same relay, same
// token, same per-file documents) and lets the agent read, write and patch
// those documents over HTTP.
//
// It never touches the filesystem. The file on disk is updated by the
// `gakoy-collab` watcher, which is just another peer of the same session.
//
//   GET    /health                -> {"ok":true,...}
//   GET    /files                 -> {"tree":[...],"paths":[...]}
//   GET    /doc?path=P            -> {"content":"...","exists":true}
//   PUT    /doc?path=P   {content}        -> {"bytes":N,"created":false}
//                                            (a path the session does not share
//                                            yet is created by the watcher)
//   PATCH  /doc?path=P   {old,new,all}    -> {"replacements":N}
//
// Usage: collab-bridge.js --relay wss://collab.gakoy.com --token <hex> [--port 0]

import http from 'http'
import WebSocket from 'ws'
import { HocuspocusProvider } from '@hocuspocus/provider'
import { SecureSession } from './secure.js'
import * as Y from 'yjs'
import { setText } from './merge.js'

// ── Arguments ──────────────────────────────────────────────────────────────

function arg(name, fallback) {
  const i = process.argv.indexOf(`--${name}`)
  return i !== -1 && process.argv[i + 1] !== undefined ? process.argv[i + 1] : fallback
}

if (process.argv.includes('--help') || process.argv.includes('-h')) {
  console.log(`Usage: collab-bridge.js --token <token> [--relay wss://collab.gakoy.com] [--port 0]

Expose a gakoy-collab session as a localhost HTTP API for a coding agent.
For an end-to-end encrypted session, pass its key in COLLAB_KEY.`)
  process.exit(0)
}

const TOKEN = arg('token')
// Key of an end-to-end encrypted session. Read from the environment, because
// other users of the machine can read the arguments of a process.
const KEY = process.env.COLLAB_KEY
const RELAY_WS = arg('relay', 'wss://collab.gakoy.com').replace(/\/$/, '')
const PORT = Number(arg('port', '0'))
const HOST = '127.0.0.1'

if (!TOKEN) {
  console.error('collab-bridge: --token is required')
  process.exit(1)
}

const RELAY_HTTP = RELAY_WS.replace(/^wss:\/\//, 'https://').replace(/^ws:\/\//, 'http://')

// How long a read waits for the watcher to push the file content into a
// document we just joined, and how long a write waits for the relay to
// acknowledge it. Both are generous: an agent turn is seconds, not milliseconds.
const SYNC_TIMEOUT_MS = Number(arg('sync-timeout', '5000'))
const SETTLE_MS = Number(arg('settle', '250'))

const sleep = ms => new Promise(r => setTimeout(r, ms))

// ── File tree, streamed by the relay from the watcher ──────────────────────

let fileTree = null
let treeWaiters = []

function setTree(tree) {
  fileTree = tree
  treeWaiters.splice(0).forEach(resolve => resolve(tree))
}

const secure = KEY && new SecureSession({
  relay: RELAY_WS, token: TOKEN, key: KEY, WebSocketImpl: WebSocket, onTree: setTree,
})

async function watchFileTree() {
  if (secure) return // the tree comes through the encrypted session
  // Same endpoint the browser editor uses to populate its explorer.
  for (;;) {
    try {
      const res = await fetch(`${RELAY_HTTP}/api/watch?token=${encodeURIComponent(TOKEN)}`, {
        headers: { accept: 'text/event-stream' },
      })
      if (!res.ok || !res.body) throw new Error(`HTTP ${res.status}`)
      let buffer = ''
      for await (const chunk of res.body) {
        buffer += Buffer.from(chunk).toString('utf-8')
        let sep
        while ((sep = buffer.indexOf('\n\n')) !== -1) {
          const event = buffer.slice(0, sep)
          buffer = buffer.slice(sep + 2)
          const data = event
            .split('\n')
            .filter(line => line.startsWith('data:'))
            .map(line => line.slice(5).trim())
            .join('\n')
          if (!data) continue
          try { setTree(JSON.parse(data)) } catch {}
        }
      }
    } catch (e) {
      log('filetree stream lost:', e.message)
    }
    await sleep(1000)
  }
}

function waitForTree(timeout = SYNC_TIMEOUT_MS) {
  if (fileTree) return Promise.resolve(fileTree)
  return new Promise(resolve => {
    treeWaiters.push(resolve)
    setTimeout(() => resolve(fileTree), timeout)
  })
}

function flatten(nodes, out = []) {
  for (const node of nodes || []) {
    if (node.type === 'dir') flatten(node.children, out)
    else out.push(node.path)
  }
  return out
}

// ── Per-file documents, joined exactly like the browser editor ─────────────

const docs = new Map()

// The part of HocuspocusProvider this file uses, for an encrypted session.
function secureProvider(path, ydoc) {
  const provider = { isSynced: false, unsyncedChanges: 0, destroy: () => secure.leave(path) }
  secure.join(path, ydoc).synced.then(() => { provider.isSynced = true })
  ydoc.on('update', (update, origin) => {
    if (origin === secure) return
    provider.unsyncedChanges++
    secure.sync(path).then(() => { provider.unsyncedChanges-- })
  })
  return provider
}

function join(path) {
  let entry = docs.get(path)
  if (entry) return entry

  const ydoc = new Y.Doc()
  const ytext = ydoc.getText('content')
  let lastUpdate = 0
  ydoc.on('update', () => { lastUpdate = Date.now() })

  const provider = secure ? secureProvider(path, ydoc) : new HocuspocusProvider({
    url: `${RELAY_WS}/${TOKEN}/${path}`,
    name: `${TOKEN}/${path}`,
    document: ydoc,
    WebSocketPolyfill: WebSocket,
  })

  entry = { ydoc, ytext, provider, path, get lastUpdate() { return lastUpdate } }
  docs.set(path, entry)
  log('joined', path)
  return entry
}

// Joining a document is not enough to have its content: the relay only asks
// the watcher to open the file once a peer shows up, and the watcher then
// pushes what is on disk. So wait for the sync, then for the content to stop
// moving.
async function readDoc(path, { expectContent = true } = {}) {
  const entry = join(path)
  const deadline = Date.now() + SYNC_TIMEOUT_MS
  while (!entry.provider.isSynced && Date.now() < deadline) await sleep(25)
  // A path the session does not share has nothing to wait for: it is about to
  // be created by the very write that asked for it.
  while (expectContent && Date.now() < deadline) {
    const quiet = Date.now() - entry.lastUpdate
    if (entry.lastUpdate && quiet >= SETTLE_MS) break
    if (!entry.lastUpdate && Date.now() > deadline - SYNC_TIMEOUT_MS / 2) {
      // Nothing ever arrived: an empty file, or a path nobody serves.
      break
    }
    await sleep(25)
  }
  return entry
}

// Wait until the relay has taken our update, so a tool call that returns has
// really handed the edit over to the session (and from there to disk).
async function flush(entry) {
  const deadline = Date.now() + SYNC_TIMEOUT_MS
  while (Date.now() < deadline) {
    const pending = entry.provider.unsyncedChanges
    if (entry.provider.isSynced && (pending === undefined || pending === 0)) break
    await sleep(25)
  }
  // Give the watcher its debounce window (300ms) plus the write itself, so a
  // subsequent shell command sees the new file content.
  await sleep(450)
}

// ── HTTP API ───────────────────────────────────────────────────────────────

function log(...args) {
  if (process.env.COLLAB_BRIDGE_QUIET) return
  console.error('[bridge]', ...args)
}

function send(res, status, body) {
  const payload = JSON.stringify(body)
  res.writeHead(status, { 'content-type': 'application/json' })
  res.end(payload)
}

function readBody(req) {
  return new Promise((resolve, reject) => {
    let data = ''
    req.on('data', c => { data += c })
    req.on('end', () => {
      if (!data) return resolve({})
      try { resolve(JSON.parse(data)) } catch (e) { reject(e) }
    })
    req.on('error', reject)
  })
}

// Count and locate occurrences so a replacement can be applied as a CRDT
// operation on the exact region — not as a whole-document overwrite, which
// would fight with whatever the human is typing elsewhere in the file.
function occurrences(haystack, needle) {
  const positions = []
  let i = haystack.indexOf(needle)
  while (i !== -1) {
    positions.push(i)
    i = haystack.indexOf(needle, i + Math.max(needle.length, 1))
  }
  return positions
}

const server = http.createServer(async (req, res) => {
  const url = new URL(req.url, `http://${HOST}`)
  const path = url.searchParams.get('path') || ''

  try {
    if (url.pathname === '/health') {
      return send(res, 200, { ok: true, relay: RELAY_WS, docs: [...docs.keys()] })
    }

    if (url.pathname === '/files' && req.method === 'GET') {
      const tree = await waitForTree()
      if (!tree) return send(res, 504, { error: 'no file tree received from the relay' })
      return send(res, 200, { tree, paths: flatten(tree) })
    }

    if (url.pathname === '/doc') {
      if (!path) return send(res, 400, { error: 'missing path' })
      const tree = await waitForTree(1000)
      const known = tree ? flatten(tree).includes(path) : null

      if (req.method === 'GET') {
        const entry = await readDoc(path, { expectContent: known !== false })
        return send(res, 200, { content: entry.ytext.toString(), exists: known !== false })
      }

      if (req.method === 'PUT') {
        const body = await readBody(req)
        if (typeof body.content !== 'string') return send(res, 400, { error: 'missing content' })
        // Writing into the document of a path the session does not share yet
        // creates the file: the watcher writes it out the moment the document
        // has content. An empty creation would create nothing, so refuse it
        // rather than report a success that never reaches the disk.
        if (known === false && body.content === '') {
          return send(res, 400, { error: `refusing to create ${path} with no content` })
        }
        const entry = await readDoc(path, { expectContent: known !== false })
        setText(entry.ydoc, entry.ytext, body.content)
        await flush(entry)
        return send(res, 200, { bytes: Buffer.byteLength(body.content), path, created: known === false })
      }

      if (req.method === 'PATCH') {
        const body = await readBody(req)
        const oldStr = String(body.old ?? '')
        const newStr = String(body.new ?? '')
        if (!oldStr) return send(res, 400, { error: 'missing old' })
        // Nothing to replace in a file the session does not have.
        if (known === false) return send(res, 404, { error: `${path} is not shared in this collab session` })

        const entry = await readDoc(path)
        const current = entry.ytext.toString()
        const at = occurrences(current, oldStr)
        if (at.length === 0) return send(res, 409, { error: 'old string not found' })
        if (at.length > 1 && !body.all) {
          return send(res, 409, { error: `old string found ${at.length} times, pass all=true or add context` })
        }
        const targets = body.all ? at : [at[0]]
        entry.ydoc.transact(() => {
          // Right to left: earlier offsets stay valid as we edit.
          for (const pos of [...targets].reverse()) {
            entry.ytext.delete(pos, oldStr.length)
            if (newStr) entry.ytext.insert(pos, newStr)
          }
        })
        await flush(entry)
        return send(res, 200, { replacements: targets.length, path })
      }
    }

    send(res, 404, { error: 'no such endpoint' })
  } catch (e) {
    send(res, 500, { error: `${e.name}: ${e.message}` })
  }
})

server.listen(PORT, HOST, () => {
  // The Python side reads this line to learn the port.
  process.stdout.write(JSON.stringify({ port: server.address().port, relay: RELAY_WS }) + '\n')
})

watchFileTree()

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.on(signal, () => {
    for (const { provider } of docs.values()) provider.destroy()
    server.close()
    process.exit(0)
  })
}
