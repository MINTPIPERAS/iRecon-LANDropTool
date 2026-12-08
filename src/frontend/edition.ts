/**
 * Build-edition switch for UI that only ships in the lab build.
 *
 * The standard build is the default. The lab branch flips `DEFAULT_EDITION`
 * to `lab`; `VITE_IRECON_EDITION` can override it at build time.
 */
export type Edition = 'standard' | 'lab'

const DEFAULT_EDITION: Edition = 'standard'

function configuredEdition(): Edition {
  const value = import.meta.env.VITE_IRECON_EDITION
  return value === 'lab' || value === 'standard' ? value : DEFAULT_EDITION
}

export const EDITION = configuredEdition()
export const IS_LAB = EDITION === 'lab'
