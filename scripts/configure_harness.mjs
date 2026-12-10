#!/usr/bin/env node
// Owner-side configuration. Parse Cordis as YAML data; preserve unrelated bytes, tags and comments.
import fs from 'node:fs'
import { spawnSync } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { createRequire } from 'node:module'
import path from 'node:path'
import { parseArgs } from 'node:util'

const pluginId = 'synapsys-memory-harness'
const engramId = 'memory-engram'
const mcpPlugin = '@deepseek-ai/dsh-mcp-client'
const usage = `Uso: node configure_harness.mjs enable --profile DIR --harness-app DIR --module FILE --command FILE --registry FILE [--general-memory off|engram] [--read-only-preset ID]...
     node configure_harness.mjs disable --profile DIR --harness-app DIR
Con synapsys-memory-harness-client, --registry indica el socket Unix del puente del propietario.
Todas las rutas deben ser absolutas. Requiere Linux, flock y el paquete yaml del Harness.`

function fail(message) { throw new Error(message) }
function absolute(value, label) {
  if (!value || !path.isAbsolute(value)) fail(`Se requiere una ruta absoluta para ${label}.`)
  return path.normalize(value)
}
function readOwned(file) {
  if (!fs.lstatSync(file, { throwIfNoEntry: false })) return null
  const fd = fs.openSync(file, fs.constants.O_RDONLY | fs.constants.O_NOFOLLOW | fs.constants.O_NONBLOCK)
  try {
    const st = fs.fstatSync(fd)
    if (!st.isFile() || st.uid !== process.geteuid() || (st.mode & 0o022) || st.nlink !== 1 || st.size > 8 * 1024 * 1024) {
      fail('Se requiere un archivo de perfil ordinario, del propietario y sin escritura de grupo ni de otros usuarios.')
    }
    return fs.readFileSync(fd, 'utf8')
  } finally { fs.closeSync(fd) }
}
function parseReceipt(raw) {
  let state
  try { state = JSON.parse(raw) } catch { fail('El respaldo del perfil contiene JSON inválido.') }
  if (state?.version !== 1 || typeof state.change?.added !== 'string' || !state.change.added ||
      typeof state.change?.removed !== 'string' || (state.before !== null && typeof state.before !== 'string') ||
      !state.options || typeof state.options !== 'object') fail('El respaldo del perfil es incompatible.')
  return state
}
function atomicWrite(file, text, exclusive = false) {
  const tmp = `${file}.${randomUUID()}.tmp`
  const fd = fs.openSync(tmp, 'wx', 0o600)
  try {
    try { fs.writeFileSync(fd, text); fs.fsyncSync(fd) } finally { fs.closeSync(fd) }
    if (exclusive) fs.linkSync(tmp, file)
    else fs.renameSync(tmp, file)
  } finally { fs.rmSync(tmp, { force: true }) }
}
function parse(yaml, text) {
  const doc = yaml.parseDocument(text ?? '', { keepSourceTokens: true, prettyErrors: false, logLevel: 'silent' })
  if (doc.errors.length || (doc.contents && !yaml.isSeq(doc.contents))) {
    fail('El archivo Cordis debe ser un documento YAML válido con una lista de entradas.')
  }
  return doc
}
function entries(yaml, doc) {
  const found = { memory: [], engram: [] }
  function walk(node, inserted = false) {
    if (yaml.isSeq(node)) { for (const item of node.items) walk(item, inserted); return }
    if (yaml.isAlias(node)) fail('Declare explícitamente las entradas de plugin para que se pueda verificar su ámbito.')
    if (!yaml.isMap(node)) return
    if (node.has('<<') || ['id', 'name', 'config', 'insert'].some(k => yaml.isAlias(node.get(k, true)))) {
      fail('La identidad y la configuración del proveedor deben ser explícitas en las entradas Cordis.')
    }
    const id = node.get('id'); const name = node.get('name'); const cfg = node.get('config', true)
    if (id === pluginId || (typeof name === 'string' && /\/synapsys_memory\/integrations\/harness\/index\.mjs$/.test(name))) found.memory.push(node)
    const server = yaml.isMap(cfg) ? cfg.get('serverName') : undefined
    const command = yaml.isMap(cfg) ? cfg.get('command') : undefined
    if (id === engramId || (name === mcpPlugin && (server === 'engram' || (typeof command === 'string' && path.basename(command) === 'engram')))) {
      found.engram.push({ node, inserted })
    }
    // Cordis may nest plugin entries in groups. Inspect these too, without traversing plugin configuration as new entries.
    for (const p of node.items) {
      if (['insert', 'group', 'children'].includes(p.key?.value)) walk(p.value, p.key.value === 'insert')
      if (p.key?.value === 'config' && yaml.isSeq(p.value)) walk(p.value)
    }
  }
  walk(doc.contents)
  return found
}
function render(yaml, doc, { module, command, registry, readOnlyPresets }, general) {
  const cfg = doc.createNode({ command, registry })
  if (readOnlyPresets) cfg.set('readOnlyPresets', doc.createNode(readOnlyPresets))
  if (general) cfg.set('generalMemory', general.clone())
  const item = doc.createNode({ id: pluginId, name: module }); item.set('config', cfg)
  return yaml.stringify([item], { lineWidth: 0 }).trimEnd()
}
function engramConfig(yaml, entry) {
  if (!entry || entry.node.get('disabled') === true) fail('No se encontró un Engram activo para los chats generales.')
  if (entry.node.items.some(p => !['id', 'name', 'config', 'disabled'].includes(p.key?.value)) ||
      (entry.node.has('disabled') && entry.node.get('disabled') !== false)) {
    fail('La entrada de Engram tiene condiciones adicionales. Revise sus restricciones antes de activar la memoria general.')
  }
  const cfg = entry.node.get('config', true)
  if (entry.node.get('name') !== mcpPlugin || !yaml.isMap(cfg) || cfg.get('serverName') !== 'engram' ||
      cfg.get('transport') !== 'stdio' || !path.isAbsolute(String(cfg.get('command') ?? ''))) {
    fail('Revisa la configuración Engram: se necesita el cliente MCP stdio con un ejecutable absoluto.')
  }
  return cfg
}
function plan(yaml, doc, before, options) {
  const known = entries(yaml, doc)
  if (known.memory.length || known.engram.length > 1) fail('Hay entradas de memoria duplicadas o una integración administrada por otro instalador.')
  const prior = known.engram[0]
  if (prior && !prior.inserted) fail('La entrada de Engram no está en un bloque insert editable del perfil.')
  const general = options.mode === 'engram' ? engramConfig(yaml, prior) : null
  const row = render(yaml, doc, options, general)
  const src = before ?? ''
  const eol = src.includes('\r\n') ? '\r\n' : '\n'
  const indent = (s, n) => s.split('\n').map(l => ' '.repeat(n) + l).join(eol)
  if (prior) {
    const [start, end] = prior.node.range
    const line = src.lastIndexOf('\n', start - 1) + 1
    const bullet = /^( *)- +$/.exec(src.slice(line, start))
    if (!bullet) fail('La fila Engram debe ser una entrada YAML de bloque independiente.')
    const old = src.slice(line, end)
    return { at: line, removed: old, added: indent(row, bullet[1].length) + (old.endsWith('\n') ? eol : '') }
  }
  const block = `- insert:${eol}${indent(row, 4)}${eol}`
  if (doc.contents?.flow) {
    if (doc.contents.items.length) fail('La lista Cordis en formato inline debe convertirse a formato de bloques antes de instalar.')
    const [start, end] = doc.contents.range
    return { at: start, removed: src.slice(start, end), added: block }
  }
  // Insert after the YAML directives/comments but before the first existing patch, including document-end markers.
  const at = doc.contents?.range[0] ?? (src.match(/^\.\.\.[ \t]*(?:\r?\n|$)/m)?.index ?? src.length)
  const lead = at > 0 && src[at - 1] !== '\n' ? eol : ''
  return { at, removed: '', added: lead + block }
}
function applyChange(text, at, removed, added) {
  if (text.slice(at, at + removed.length) !== removed) fail('La configuración cambió durante la operación.')
  return text.slice(0, at) + added + text.slice(at + removed.length)
}
function main() {
  const options = Object.fromEntries(['profile', 'harness-app', 'command', 'registry', 'module', 'general-memory'].map(k => [k, { type: 'string' }]))
  options['read-only-preset'] = { type: 'string', multiple: true }
  const { values, positionals } = parseArgs({ options: { ...options, help: { type: 'boolean', short: 'h' } }, allowPositionals: true })
  if (values.help) { console.log(usage); return }
  const [action] = positionals
  if (positionals.length !== 1 || !['enable', 'disable'].includes(action)) fail(usage)
  const readOnlyPresets = values['read-only-preset'] ?? []
  if (readOnlyPresets.some(id => !id.trim()) || (action === 'disable' && readOnlyPresets.length)) {
    fail('--read-only-preset requiere enable y un identificador de preset.')
  }
  const profile = absolute(values.profile, '--profile')
  const app = absolute(values['harness-app'], '--harness-app')
  const yaml = createRequire(path.join(app, 'package.json'))('yaml')
  const config = path.join(profile, 'cordis.patch.yml')
  const receipt = path.join(profile, '.synapsys-memory-harness.rollback.json')
  const dir = fs.openSync(profile, fs.constants.O_RDONLY | fs.constants.O_DIRECTORY | fs.constants.O_NOFOLLOW)
  try {
    const st = fs.fstatSync(dir)
    if (st.uid !== process.geteuid() || (st.mode & 0o022)) fail('El perfil debe pertenecer al propietario y no admitir escritura de otros usuarios.')
    const lock = spawnSync('flock', ['-n', '3'], { stdio: ['ignore', 'ignore', 'ignore', dir] })
    if (lock.status !== 0) fail('No se pudo bloquear el perfil. Compruebe flock y las operaciones de configuración en curso.')
    const before = readOwned(config); const rec = readOwned(receipt); const src = before ?? ''
    const patch = parse(yaml, src)
    if (action === 'disable') {
      if (!rec) {
        if (entries(yaml, patch).memory.length) fail('Existe un plugin configurado sin su respaldo. Revise la configuración manualmente.')
        console.log('La integración ya está desactivada.'); return
      }
      const state = parseReceipt(rec)
      const { added, removed } = state.change
      const at = src.indexOf(added)
      if (at < 0 && before !== state.before) fail('La fila administrada ha cambiado. Se conserva el respaldo privado para revisión.')
      const restored = at < 0 ? src : applyChange(src, at, added, removed)
      if (src.indexOf(added, at + 1) !== -1 || entries(yaml, parse(yaml, restored)).memory.length) fail('No se puede identificar de forma inequívoca la fila administrada.')
      if (readOwned(config) !== before) fail('El perfil fue modificado simultáneamente.')
      if (!restored && state.before === null) fs.rmSync(config, { force: true })
      else if (restored !== src) atomicWrite(config, restored)
      fs.fsyncSync(dir); fs.unlinkSync(receipt); fs.fsyncSync(dir)
      console.log('Integración desactivada. Configuración anterior de memoria restituida.'); return
    }
    const opts = { module: absolute(values.module, '--module'), command: absolute(values.command, '--command'), registry: absolute(values.registry, '--registry'), mode: values['general-memory'] ?? 'off' }
    // Keep existing receipts and their serialized options valid when no extra restrictions were selected.
    const additional = [...new Set(readOnlyPresets)].filter(id => id !== 'auditor-senior').sort()
    if (additional.length) opts.readOnlyPresets = ['auditor-senior', ...additional]
    if (!['off', 'engram'].includes(opts.mode)) fail('--general-memory debe ser off o engram.')
    if (!fs.statSync(opts.module).isFile() || !fs.statSync(opts.command).isFile()) fail('El módulo y el ejecutable deben ser archivos.')
    fs.accessSync(opts.command, fs.constants.X_OK)
    const registry = fs.lstatSync(opts.registry)
    if (!registry.isFile() && !registry.isSocket()) fail('Se necesita el registro del propietario o el socket Unix de su puente.')
    if (path.basename(opts.command) === 'synapsys-memory-harness-client' && !registry.isSocket()) {
      fail('--registry debe apuntar al socket Unix de synapsys-memory-harness-gateway al usar synapsys-memory-harness-client.')
    }
    if (path.basename(opts.command) === 'synapsys-memory-harness' && !registry.isFile()) {
      fail('--registry debe apuntar al archivo de registro del propietario al usar synapsys-memory-harness.')
    }
    const baseline = entries(yaml, parse(yaml, readOwned(path.join(profile, 'cordis.yml'))))
    if (baseline.memory.length || baseline.engram.length) fail('El perfil base ya contiene un proveedor de memoria. Retírelo de cordis.yml antes de activar la integración por proyecto.')
    // Harness applies the shared home patch after the named profile's patch.
    // Removing Engram in just this profile cannot override that shared layer.
    const profiles = path.dirname(profile)
    if (path.basename(profiles) === 'profiles') {
      const globalPatch = path.join(path.dirname(profiles), 'cordis.patch.yml')
      const shared = entries(yaml, parse(yaml, readOwned(globalPatch)))
      if (shared.memory.length || shared.engram.length) fail('DSH_HOME/cordis.patch.yml contiene una entrada de memoria compartida. Utiliza un DSH_HOME independiente o gestiona esa entrada en el perfil elegido.')
    }
    if (rec) {
      const state = parseReceipt(rec); const known = entries(yaml, patch)
      if (JSON.stringify(opts) === JSON.stringify(state.options) && known.memory.length === 1 && !known.engram.length && src.includes(state.change.added)) {
        console.log('La integración ya está configurada.'); return
      }
      fail('Existe un respaldo para otra configuración o una operación incompleta. Ejecute disable antes de reconfigurar.')
    }
    const change = plan(yaml, patch, before, opts)
    const next = applyChange(src, change.at, change.removed, change.added)
    const known = entries(yaml, parse(yaml, next))
    if (known.memory.length !== 1 || known.engram.length) fail('La verificación del perfil integrado ha fallado.')
    const backup = JSON.stringify({ version: 1, before, change, options: opts })
    if (Buffer.byteLength(backup) > 8 * 1024 * 1024) fail('La configuración supera el tamaño permitido para un respaldo reversible.')
    atomicWrite(receipt, backup, true); fs.fsyncSync(dir)
    if (readOwned(config) !== before) fail('El perfil cambió. Se conserva el respaldo privado.')
    atomicWrite(config, next); fs.fsyncSync(dir)
    console.log('Integración configurada. Respaldo privado en .synapsys-memory-harness.rollback.json.')
  } finally { fs.closeSync(dir) }
}
try { main() } catch (error) { console.error(error.message); process.exitCode = 1 }
