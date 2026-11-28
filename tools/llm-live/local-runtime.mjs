const verifiedModels = new Map();

export function localEndpoint(value) {
  const url = new URL(value);
  if (!['http:', 'https:'].includes(url.protocol) ||
      !['127.0.0.1', 'localhost', '[::1]'].includes(url.hostname) ||
      url.username || url.password || url.search || url.hash || url.pathname !== '/')
    throw new Error('Local-only mode requires a loopback Ollama base URL.');
  return url.origin;
}

export function localModelName(value) {
  if (typeof value !== 'string' || !value.trim() || /cloud/i.test(value))
    throw new Error('Local-only mode rejects cloud model tags.');
  return value;
}

export function checkModelMetadata(name, metadata) {
  if (metadata.remote_host || metadata.remote_model || metadata.details?.remote_host ||
      !['gguf', 'safetensors'].includes(metadata.details?.format))
    throw new Error(name + ' is not an installed local-weight model; remote aliases are forbidden.');
  return {
    model: name, format: metadata.details.format,
    parameter_size: metadata.details.parameter_size,
    quantization: metadata.details.quantization_level,
  };
}

export async function verifyLocalModel(spec, request = fetch) {
  const base = localEndpoint(spec.url);
  const name = localModelName(spec.model);
  const key = base + '/' + name;
  if (!verifiedModels.has(key)) {
    const verification = (async () => {
      const response = await request(base + '/api/show', {
        method: 'POST', redirect: 'error', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ model: name }), signal: AbortSignal.timeout(15000),
      });
      if (!response.ok) throw new Error('Local model check failed for ' + name + ': HTTP ' + response.status);
      return { ...checkModelMetadata(name, await response.json()), endpoint: base, execution_mode: 'local_only' };
    })();
    verifiedModels.set(key, verification);
    verification.catch(() => verifiedModels.delete(key));
  }
  return verifiedModels.get(key);
}
