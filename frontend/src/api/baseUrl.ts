const local = import.meta.env.DEV && typeof location !== 'undefined' && location.origin === 'http://127.0.0.1:5173'
const params = new URLSearchParams(local ? location.search : '')
export const boardPreview = local && params.get('mock') === '0' && params.get('maic') === 'local' &&
  ['focus', 'teaching', 'board'].every(key => params.get(key) === '1')
export const baseUrl = boardPreview ? '/__board' : String(import.meta.env.VITE_API_BASE ?? '').replace(/\/+$/, '')
