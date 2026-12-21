import test from 'node:test'
import assert from 'node:assert/strict'
import { mkdtempSync, mkdirSync, symlinkSync, rmSync, renameSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { join } from 'node:path'
import { identity } from '../src/synapsys_memory/integrations/harness/workspace.mjs'

test('Workspace is bound by the host, never by title or chat text', t => {
  const root = mkdtempSync(join(tmpdir(), 'memory-workspace-'))
  t.after(() => rmSync(root, { recursive: true, force: true }))
  const cwd = join(root, 'a', 'igual')
  const other = join(root, 'b', 'igual')
  mkdirSync(cwd, { recursive: true })
  mkdirSync(other, { recursive: true })
  const a = identity({ cwd })
  assert.match(a, /^[a-f0-9]{64}$/)
  assert.notEqual(a, identity({ cwd: other }))
  assert.equal(a, identity({ cwd, title: other, prompt: other }))
  const alias = join(root, 'link')
  symlinkSync(cwd, alias)
  assert.equal(a, identity({ cwd: alias }))
  renameSync(cwd, join(root, 'old'))
  assert.equal(identity({ cwd }), null)
  mkdirSync(cwd)
  assert.notEqual(a, identity({ cwd }))
  for (const header of [{}, { cwd: '/' }, { cwd: '.' }, { cwd, origin: 'subagent' }, { cwd, delegationDepth: 1 }])
    assert.equal(identity(header), null)
})
