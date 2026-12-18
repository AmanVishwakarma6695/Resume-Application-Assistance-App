// Node 24+ exposes an experimental, undefined localStorage global.  It masks
// jsdom's origin-backed storage in direct Vitest runs, so provide the same
// small Web Storage contract the browser supplies.
function storage() {
  const data = new Map()
  return {
    get length() { return data.size },
    key: (i) => Array.from(data.keys())[i] ?? null,
    getItem: (k) => data.has(String(k)) ? data.get(String(k)) : null,
    setItem: (k, v) => data.set(String(k), String(v)),
    removeItem: (k) => data.delete(String(k)),
    clear: () => data.clear(),
  }
}
if (!globalThis.localStorage) globalThis.localStorage = storage()
if (!globalThis.sessionStorage) globalThis.sessionStorage = storage()
