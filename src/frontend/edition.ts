/**
 * Build-edition switch for UI that only ships in the lab build.
 *
 * The standard build is the default. `VITE_IRECON_EDITION` is set by the
 * packaging script for each artifact; the fallback is only used by dev/tests.
 */
export type Edition = 'standard' | 'lab'

const DEFAULT_EDITION: Edition = 'standard'

function configuredEdition(): Edition {
  const value = import.meta.env.VITE_IRECON_EDITION
  return value === 'lab' || value === 'standard' ? value : DEFAULT_EDITION
}

export const EDITION = configuredEdition()
export const IS_LAB = EDITION === 'lab'
