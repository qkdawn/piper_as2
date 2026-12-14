// Shared by classic control pages and the navigation module. Each page owns its input state.
globalThis.as2Input = {
  bind(press, release, clear, resume) {
    window.addEventListener('keydown', press)
    window.addEventListener('keyup', event => release(event.code))
    window.addEventListener('blur', clear)
    if (resume) window.addEventListener('pagehide', clear)
    document.addEventListener('visibilitychange', () => {
      if (document.hidden) clear()
      else resume?.()
    })
  },

  // A conflict stops live motion. Simulation neutralizes just the opposing axis.
  axes(held, pairs, rejectConflict = false) {
    const values = []
    for (const [positive, negative] of pairs) {
      const a = held.has(positive), b = held.has(negative)
      if (rejectConflict && a && b) return null
      values.push(Number(a) - Number(b))
    }
    return values
  },
}
