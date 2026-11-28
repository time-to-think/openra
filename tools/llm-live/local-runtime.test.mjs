import test from 'node:test';
import assert from 'node:assert/strict';
import http from 'node:http';
import { localEndpoint, localModelName, checkModelMetadata, verifyLocalModel } from './local-runtime.mjs';
import { configuration } from './config.mjs';
import { askModel } from './ollama.mjs';

test('only loopback base URLs and non-cloud tags are accepted', () => {
  assert.equal(localEndpoint('http://127.0.0.1:11435'), 'http://127.0.0.1:11435');
  assert.equal(localEndpoint('http://[::1]:11435'), 'http://[::1]:11435');
  for (const url of ['https://ollama.com', 'http://192.168.1.2:11434',
    'http://127.0.0.1:11435/api', 'http://user:password@localhost:11435',
    'http://localhost:11435/?remote=true', 'file:///tmp/ollama'])
    assert.throws(() => localEndpoint(url), /loopback/);
  assert.equal(localModelName('qwen3.5:4b'), 'qwen3.5:4b');
  for (const name of ['glm-5.3:cloud', 'CLOUD-model', ''])
    assert.throws(() => localModelName(name), /cloud/);
});

test('metadata rejects remote aliases even when their name looks local', () => {
  const details = { format: 'gguf', parameter_size: '4B', quantization_level: 'Q4_K_M' };
  assert.equal(checkModelMetadata('local', { details }).format, 'gguf');
  for (const metadata of [{ details: {} }, { details, remote_host: 'ollama.com' },
    { details, remote_model: 'remote' }, { details: { ...details, remote_host: 'remote' } }])
    assert.throws(() => checkModelMetadata('local', metadata), /local-weight/);
});

test('all four default roles are local and duplicate role models are rejected', () => {
  const previous = process.env.OLLAMA_LOCAL_URL;
  try {
    delete process.env.OLLAMA_LOCAL_URL;
    const config = configuration([]);
    assert.equal(config.execution_mode, 'local_only');
    assert.equal(new Set(Object.values(config.roles).map(role => role.model)).size, 4);
    assert.ok(Object.values(config.roles).every(role => role.url === 'http://127.0.0.1:11435'));
    assert.throws(() => configuration(['--combat', 'glm-5.3:cloud']), /cloud/);
    assert.throws(() => configuration(['--combat', 'qwen3:1.7b']), /four different/);
  } finally {
    if (previous === undefined) delete process.env.OLLAMA_LOCAL_URL;
    else process.env.OLLAMA_LOCAL_URL = previous;
  }
});

test('chat validates local weights, sends no credential, and cannot follow a redirect', async () => {
  const requests = [];
  const server = http.createServer(async (request, response) => {
    let raw = '';
    for await (const chunk of request) raw += chunk;
    const body = JSON.parse(raw);
    requests.push({ path: request.url, body, authorization: request.headers.authorization });
    if (body.model === 'redirect-test') {
      response.writeHead(302, { location: 'https://example.invalid/never-follow' });
      response.end(); return;
    }
    response.setHeader('Content-Type', 'application/json');
    if (request.url === '/api/show') {
      response.end(JSON.stringify(body.model === 'alias-test' ?
        { remote_host: 'ollama.com', details: {} } : { details: { format: 'gguf' } }));
    } else response.end(JSON.stringify({
      model: body.model, done_reason: 'stop', prompt_eval_count: 100, eval_count: 20,
      message: { content: '{"choices":["p1"],"summary":"Choose valid production."}' },
    }));
  });
  await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
  const url = 'http://127.0.0.1:' + server.address().port;
  const previousKey = process.env.OLLAMA_API_KEY;
  process.env.OLLAMA_API_KEY = 'public-test-sentinel';
  try {
    const schema = { type: 'object', required: ['choices', 'summary'] };
    const result = await askModel({ url, model: 'local-test', think: false }, 'role', 'state', 3, schema);
    assert.equal(result.execution_mode, 'local_only');
    assert.deepEqual(result.answer.choices, ['p1']);
    assert.equal(requests.length, 2);
    assert.ok(requests.every(request => request.authorization === undefined));
    assert.deepEqual(requests[1].body.format, schema);
    assert.equal(requests[1].body.options.num_ctx, 4096);
    assert.equal(requests[1].body.think, false);
    await assert.rejects(askModel({ url, model: 'alias-test' }, 'role', 'state'), /local-weight/);
    assert.equal(requests.filter(request => request.path === '/api/chat').length, 1);
    await assert.rejects(verifyLocalModel({ url, model: 'redirect-test' }));
    assert.equal(requests.at(-1).body.model, 'redirect-test');
  } finally {
    if (previousKey === undefined) delete process.env.OLLAMA_API_KEY;
    else process.env.OLLAMA_API_KEY = previousKey;
    await new Promise(resolve => server.close(resolve));
  }
});
