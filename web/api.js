// Talks to the Future Self API. Everything here is a no-op when FS_CONFIG.apiBase is empty.
const CFG = window.FS_CONFIG || {};
export const apiEnabled = !!CFG.apiBase;

const KEY = 'fs_token';
const store = {
  get() { try { return localStorage.getItem(KEY); } catch { return null; } },
  set(v) { try { localStorage.setItem(KEY, v); } catch { /* storage unavailable */ } },
  clear() { try { localStorage.removeItem(KEY); } catch { /* storage unavailable */ } },
};

async function call(path, { method = 'GET', body } = {}) {
  const headers = { 'Content-Type': 'application/json' };
  const token = store.get();
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(CFG.apiBase.replace(/\/$/, '') + path, { method, headers, body: body ? JSON.stringify(body) : undefined });
  if (res.status === 401) { store.clear(); throw Object.assign(new Error('signed out'), { status: 401 }); }
  if (!res.ok) throw Object.assign(new Error(await errorText(res)), { status: res.status });
  if (res.status === 204) return null;                       // "done, nothing to return" (e.g. deletes)
  return res.json();
}

/** FastAPI errors look like {"detail": "..."}: show just the sentence. */
async function errorText(res) {
  const text = await res.text();
  try { const d = JSON.parse(text).detail; return typeof d === 'string' ? d : text; } catch { return text; }
}

export const isSignedIn = () => !!store.get();
export const signOut = () => store.clear();

/** Returns { user, answers } or null when not signed in. */
export async function getMe() {
  if (!apiEnabled || !store.get()) return null;
  try { return await call('/me'); } catch (e) { if (e.status === 401) return null; throw e; }
}

/** Saves all onboarding answers (shape: see AnswersIn in backend/app/schemas.py). */
export async function saveAnswers(body) {
  return call('/me/answers', { method: 'PUT', body });
}

/** Saves screen 4 later, for people who tapped "Skip for now". */
export async function saveDream(dream) {
  return call('/me/dream', { method: 'PUT', body: dream });
}

/** Makes (or reuses) the future-self profile: { story, values, habits, chapters, today_note, ... }. */
export async function getFutureSelf() {
  return call('/me/future-self', { method: 'POST' });
}

/** Past chat, oldest first: [{ role: 'user' | 'future', content }]. Empty if the backend has no history route yet. */
export async function getMessages() {
  try { return await call('/me/messages'); }
  catch (e) { if (e.status === 404 || e.status === 405) return []; throw e; }
}

/**
 * Sends a message and streams the reply.
 * onText(piece) runs for every piece as it arrives; resolves with the final { done, id } event.
 * The server sends SSE: lines "data: {json}" separated by a blank line.
 */
export async function streamChat(message, onText) {
  const headers = { 'Content-Type': 'application/json', Accept: 'text/event-stream' };
  const token = store.get();
  if (token) headers.Authorization = `Bearer ${token}`;
  const res = await fetch(CFG.apiBase.replace(/\/$/, '') + '/me/chat', { method: 'POST', headers, body: JSON.stringify({ message }) });
  if (res.status === 401) { store.clear(); throw Object.assign(new Error('signed out'), { status: 401 }); }
  if (!res.ok) throw Object.assign(new Error(await errorText(res)), { status: res.status });

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut;
    while ((cut = buffer.indexOf('\n\n')) !== -1) {          // one full event is ready
      const event = buffer.slice(0, cut); buffer = buffer.slice(cut + 2);
      const data = event.split('\n').filter((l) => l.startsWith('data:')).map((l) => l.slice(5).trimStart()).join('\n');
      if (!data) continue;
      const msg = JSON.parse(data);
      if (msg.error) throw Object.assign(new Error(msg.error), { stream: true });
      if (msg.text) onText(msg.text);
      if (msg.done) return msg;
    }
  }
  throw Object.assign(new Error('The signal dropped before the reply finished.'), { stream: true });
}

/** The user's own calendar date (YYYY-MM-DD): chapters count days the way the user lives them. */
export function localDate() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

/** The journey: { milestone, roadmap:[{year,title,goal,state}], chapters:[{number,title,state}], current, complete }.
 *  The first call writes it (can take a few seconds). */
export const getJourney = () => call(`/me/journey?today=${localDate()}`);
/** "I showed up today" (done = true) or undo it (false). */
export const checkin = (done = true) => call('/me/journey/checkin', { method: 'POST', body: { today: localDate(), done } });
/** Finish the current chapter (its days must be up) and open the next one. */
export const nextChapter = () => call('/me/journey/next', { method: 'POST', body: { today: localDate() } });
/** 7 more days for the current chapter. */
export const extendChapter = () => call('/me/journey/extend', { method: 'POST', body: { today: localDate() } });

/** What future-you remembers: { summary, facts: [{ id, text, created_at }] }. */
export const getMemories = () => call('/me/memories');
export const forgetFact = (id) => call(`/me/memories/${encodeURIComponent(id)}`, { method: 'DELETE' });
export const forgetAll = () => call('/me/memories', { method: 'DELETE' });

export const sendFeedback = (text, page = '') => call('/me/feedback', { method: 'POST', body: { text, page } });

/** Deletes the account and everything stored about it, then signs out. Cannot be undone. */
export async function deleteAccount() {
  await call('/me', { method: 'DELETE' });
  store.clear();
}

async function finishLogin(path, body) {
  const { token, user } = await call(path, { method: 'POST', body });
  store.set(token);
  return user;
}

export const devLogin = (email, name) => finishLogin('/auth/dev', { email, name });

/** Renders Google's sign-in button into `el`; resolves with the user once signed in. */
export function googleButton(el) {
  return new Promise((resolve, reject) => {
    if (!CFG.googleClientId) return reject(new Error('Google sign-in not configured'));
    const start = () => {
      window.google.accounts.id.initialize({
        client_id: CFG.googleClientId,
        callback: (r) => finishLogin('/auth/google', { credential: r.credential }).then(resolve, reject),
      });
      window.google.accounts.id.renderButton(el, { theme: 'filled_black', size: 'large', shape: 'pill', text: 'continue_with' });
    };
    if (window.google?.accounts?.id) return start();
    const s = document.createElement('script');
    s.src = 'https://accounts.google.com/gsi/client'; s.async = true; s.onload = start; s.onerror = () => reject(new Error('Could not load Google sign-in'));
    document.head.appendChild(s);
  });
}

export const config = CFG;
