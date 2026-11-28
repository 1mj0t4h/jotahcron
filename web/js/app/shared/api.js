export async function api(method, path, body) {
  const init = { method, headers: {} };
  if (body !== undefined) {
    init.headers['Content-Type'] = 'application/json';
    init.body = JSON.stringify(body);
  }
  let response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new Error('Sin conexión con el servidor');
  }
  let data = null;
  try {
    data = await response.json();
  } catch {
  }
  if (!response.ok) throw new Error(data?.error || `El servidor respondió ${response.status}`);
  return data;
}

export const personPath = (id, rest = '') => `/api/people/${encodeURIComponent(id)}${rest}`;
