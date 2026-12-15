import {inject, onScopeDispose} from 'vue'

// The lease belongs to the active control surface, never to the application shell.
export function useControlHeader(live, controls) {
  const header = inject('controlHeader', null)
  if (!header) return
  const owner = {live, controls}
  header.value = owner
  onScopeDispose(() => {
    if (header.value === owner) header.value = null
  })
}
