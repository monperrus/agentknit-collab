import { HocuspocusProvider } from '@hocuspocus/provider'
import WebSocket from 'ws'
import * as Y from 'yjs'
const doc = new Y.Doc()
const p = new HocuspocusProvider({ url: 'ws://127.0.0.1:4599/tok/x.md', name: 'tok/x.md', document: doc, WebSocketPolyfill: WebSocket,
  onSynced: () => console.log('SYNCED'), onStatus: s => console.log('status', s.status), onClose: e=>console.log('close', e?.event?.code, e?.event?.reason) })
doc.getText('content').insert(0, 'hello')
setTimeout(()=>{console.log('text:', doc.getText('content').toString(), 'synced', p.isSynced); process.exit(0)}, 3000)
