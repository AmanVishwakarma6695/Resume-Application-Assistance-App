import axios from 'axios';

const api = axios.create({
  baseURL: '/api',
  headers: { 'Content-Type': 'application/json' },
  withCredentials: true,
});

export function writeHeaders() {
  const h = { 'Content-Type': 'application/json' };
  try {
    const k = localStorage.getItem('jobnavigator_api_key');
    if (k) h['X-API-Key'] = k;
  } catch { /* ignore */ }
  return h;
}

export const PIN_FAILURES = [];
export function authFailure(error) {
  const r = error?.response;
  if (!r) return null;
  if (r.status === 401) return { kind: 'login' };
  return null;
}

api.interceptors.request.use((config) => {
  const apiKey = localStorage.getItem('jobnavigator_api_key') || '';
  if (apiKey) {
    config.headers['X-API-Key'] = apiKey;
  }
  return config;
});

api.interceptors.response.use(
  (response) => response,
  (error) => {
    const f = authFailure(error);
    if (f?.kind === 'login') {
      window.dispatchEvent(new CustomEvent('jn:unauthorized'));
    }
    return Promise.reject(error);
  }
);

export default api;
