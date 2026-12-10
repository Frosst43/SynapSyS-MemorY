import { createHmac, createSecretKey, randomBytes } from 'node:crypto'
import { closeSync, readSync } from 'node:fs'

// Separate ESM module: reloading the Cordis entry reuses this process-private
// key object. No persistent credential provider, tool or environment stores it.
let hostKey

export function hostSigner() {
  if (!hostKey) {
    if (process.env.SYMEM_HARNESS_BOOTSTRAP !== 'stdin') {
      throw new Error('El cliente del puente requiere el arranque privado del Host de Harness.')
    }
    const raw = Buffer.alloc(32)
    try {
      let offset = 0
      while (offset < raw.length) {
        const n = readSync(0, raw, offset, raw.length - offset, null)
        if (n === 0) throw new Error()
        offset += n
      }
      hostKey = createSecretKey(raw)
    } catch {
      throw new Error('No se pudo inicializar la identidad privada del Host de Harness.')
    } finally {
      raw.fill(0)
      closeSync(0)
      delete process.env.SYMEM_HARNESS_BOOTSTRAP
    }
  }
  return (operation, workspace, session = '', readOnly = false) => {
    const timestamp = String(Math.floor(Date.now() / 1000))
    const nonce = randomBytes(16).toString('hex')
    const fields = [operation, workspace, session, readOnly ? '1' : '0', timestamp, nonce]
    const mac = createHmac('sha256', hostKey).update(fields.join('\0'), 'utf8').digest('hex')
    return [timestamp, nonce, mac].join('.')
  }
}
