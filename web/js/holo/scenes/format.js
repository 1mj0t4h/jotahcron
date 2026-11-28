const NBSP = ' ';

export function formatNumber(value, decimals = null) {
  const n = Number(value);
  if (!Number.isFinite(n)) return '–';
  let d = decimals;
  if (d == null) d = Math.abs(n) >= 100 || Number.isInteger(n) ? 0 : 1;
  const fixed = Math.abs(n).toFixed(d);
  let [int, frac = ''] = fixed.split('.');
  if (decimals == null && /^0+$/.test(frac)) frac = '';
  int = int.replace(/\B(?=(\d{3})+(?!\d))/g, '.');
  const sign = n < 0 && Number(fixed) !== 0 ? '-' : '';
  return sign + int + (frac ? ',' + frac : '');
}

export function formatUnit(value, unit = '', decimals = null) {
  const text = formatNumber(value, decimals);
  return unit ? text + NBSP + unit : text;
}

export function formatMoney(value, symbol = 'US$', decimals = null) {
  return formatUnit(value, symbol || 'US$', decimals);
}

export function formatDelta(value, unit = '', decimals = null) {
  const n = Number(value);
  const text = formatUnit(n, unit, decimals);
  return Number.isFinite(n) && n > 0 ? '+' + text : text;
}

export function isExample(data, part) {
  if (data?.ejemplo === true) return true;
  const parts = Array.isArray(data?.de_ejemplo) ? data.de_ejemplo : [];
  return parts.includes(part) || parts.includes(String(part).split('.')[0]);
}

export function exampleMark(data, part) {
  return data?.ejemplo !== true && isExample(data, part) ? ' · ejemplo' : '';
}

const SCENE_PART = {
  lote: 'lote', tarjeta: 'lote', satelite: 'monitoreo', sanidad: 'monitoreo.zonas', clima: 'clima', campana: 'campana',
  trazabilidad: 'trazabilidad', cosecha: 'logistica', flete: 'logistica', acopio: 'logistica', puerto: 'logistica',
  caminos: 'logistica', margen: 'finanzas', precio: 'finanzas', seguro: 'finanzas', credito: 'finanzas',
  compras: 'finanzas',
};

export function originNote(data, type) {
  const part = SCENE_PART[type];
  if (data?.ejemplo === true || (part && isExample(data, part))) return 'datos de ejemplo';
  const note = data?.fuente?.nota;
  return typeof note === 'string' && note.trim() ? note.trim().slice(0, 40) : null;
}

const MONTHS = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
export function formatDate(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso ?? ''));
  if (!m) return String(iso ?? '');
  return `${Number(m[3])}${NBSP}${MONTHS[Number(m[2]) - 1] ?? ''}`;
}
