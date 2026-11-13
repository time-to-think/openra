export function parseObject(text) {
  const cleaned = String(text).replace(/<think>[\s\S]*?<\/think>/g, '').trim();
  try { return JSON.parse(cleaned); } catch {}
  const start = cleaned.indexOf('{');
  if (start < 0) throw new Error('Model returned no JSON object.');
  let depth = 0, quoted = false, escaped = false;
  for (let i = start; i < cleaned.length; i++) {
    const char = cleaned[i];
    if (escaped) { escaped = false; continue; }
    if (char === '\\' && quoted) { escaped = true; continue; }
    if (char === '"') { quoted = !quoted; continue; }
    if (quoted) continue;
    if (char === '{') depth++;
    if (char === '}' && --depth === 0) return JSON.parse(cleaned.slice(start, i + 1));
  }
  throw new Error('Model JSON is incomplete.');
}

export async function askModel(spec, system, user, timeoutSeconds = 90, responseSchema) {
  const url = new URL('/api/chat', spec.url);
  const cloud = url.hostname === 'ollama.com';
  if (!cloud && !['localhost', '127.0.0.1', '::1'].includes(url.hostname))
    throw new Error('Only local Ollama or the official Ollama cloud endpoint is allowed.');
  const headers = { 'Content-Type': 'application/json' };
  if (cloud && url.origin !== 'https://ollama.com') throw new Error('Cloud authentication requires the official HTTPS origin.');
  if (cloud) {
    if (!process.env.OLLAMA_API_KEY) throw new Error('OLLAMA_API_KEY is missing.');
    headers.Authorization = 'Bearer ' + process.env.OLLAMA_API_KEY;
  }
  const body = {
    model: spec.model, stream: false,
    messages: [{ role: 'system', content: system }, { role: 'user', content: user }],
    options: { temperature: 0, num_predict: 512, num_ctx: 4096 },
  };
  if (!cloud) { body.format = responseSchema || 'json'; body.keep_alive = '15m'; }
  if (spec.think !== undefined) body.think = spec.think;
  const started = Date.now();
  const response = await fetch(url, {
    method: 'POST', headers, body: JSON.stringify(body),
    signal: AbortSignal.timeout(timeoutSeconds * 1000),
  });
  if (!response.ok)
    throw new Error(spec.model + ' HTTP ' + response.status + ': ' + (await response.text()).slice(0, 500));
  const result = await response.json();
  const raw = result.message?.content || '';
  return {
    model: result.model || spec.model, milliseconds: Date.now() - started,
    output_tokens: result.eval_count, raw, answer: parseObject(raw),
  };
}
