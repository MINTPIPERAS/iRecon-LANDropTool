import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

async function importStore() {
  vi.resetModules()
  return import('../../src/frontend/store/transfer')
}

describe('edition gates', () => {
  beforeEach(() => {
    localStorage.clear()
  })

  afterEach(() => {
    vi.unstubAllEnvs()
  })

  it('ignores a stored usb_import destination in the standard edition', async () => {
    vi.stubEnv('VITE_IRECON_EDITION', 'standard')
    localStorage.setItem('irecon-destination', 'usb_import')

    const store = await importStore()

    expect(store.destinationTarget.value).toBe('sftp')
    store.setDestinationTarget('usb_import')
    expect(store.destinationTarget.value).toBe('sftp')
  })

  it('restores the usb_import destination in the lab edition', async () => {
    vi.stubEnv('VITE_IRECON_EDITION', 'lab')
    localStorage.setItem('irecon-destination', 'usb_import')

    const store = await importStore()

    expect(store.destinationTarget.value).toBe('usb_import')
  })
})
