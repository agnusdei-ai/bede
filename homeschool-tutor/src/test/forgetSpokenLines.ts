// Every test starts with no spoken line kept and the voice read-ahead at its
// full setting, as a new sign-in does (speechCache.ts): what one test made
// the voice say or fail must not decide how the next one behaves.
import { beforeEach } from 'vitest'
import { clearSpeechCache } from '../utils/speechCache'
beforeEach(() => clearSpeechCache())
