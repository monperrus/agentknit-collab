#!/usr/bin/env node
// Run collab's own test relay as a standalone process, so the tests and the
// demo of this prototype can bring up a whole session offline.
//
// The relay is collab's business: this is a two-line wrapper around
// `test/mock-relay.js` in a checkout of https://github.com/monperrus/collab
// (../collab, or $COLLAB_REPO). It prints {"port":N} once it listens.

import { existsSync } from 'node:fs'
import { resolve } from 'node:path'
import { pathToFileURL } from 'node:url'

const repo = resolve(process.env.COLLAB_REPO || new URL('../../../collab', import.meta.url).pathname)
const relay = resolve(repo, 'test/mock-relay.js')

if (!existsSync(relay)) {
  console.error(`mock-relay: ${relay} not found; set COLLAB_REPO to a checkout of the collab repository`)
  process.exit(1)
}

const { startRelay } = await import(pathToFileURL(relay).href)
const { port } = await startRelay()
process.stdout.write(JSON.stringify({ port }) + '\n')
