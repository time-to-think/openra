import { verifyLocalModel } from './local-runtime.mjs';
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
  const local = await verifyLocalModel(spec);
  const body = {
    model: spec.model, stream: false, format: responseSchema || 'json', keep_alive: '15m',
    messages: [{ role: 'system', content: system }, { role: 'user', content: user }],
    options: { temperature: 0, num_predict: 512, num_ctx: 4096, presence_penalty: 0, repeat_penalty: 1 },
  };
  if (spec.think !== undefined) body.think = spec.think;
  const started = Date.now();
  const response = await fetch(local.endpoint + '/api/chat', {
    method: 'POST', redirect: 'error', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body), signal: AbortSignal.timeout(timeoutSeconds * 1000),
  });
  if (!response.ok)
    throw new Error(spec.model + ' HTTP ' + response.status + ': ' + (await response.text()).slice(0, 500));
  const result = await response.json();
  if (result.done_reason === 'length') throw new Error(spec.model + ' response exceeded the output limit.');
  const raw = result.message?.content || '';
  return {
    model: result.model || spec.model, milliseconds: Date.now() - started,
    endpoint: local.endpoint, execution_mode: 'local_only',
    input_tokens: result.prompt_eval_count, output_tokens: result.eval_count,
    load_milliseconds: Math.round((result.load_duration || 0) / 1e6),
    raw, answer: parseObject(raw),
  };
}
