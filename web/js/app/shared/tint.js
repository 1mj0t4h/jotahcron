const ACCENTS = {
  natural: '#a7b4ff',
  cyan: '#40e0ff',
  magenta: '#ff5fd2',
  green: '#4cf59b',
  amber: '#ffb547',
};

export const isTint = (tint) => typeof tint === 'string' && Object.hasOwn(ACCENTS, tint);
export const accentOf = (tint) => ACCENTS[tint] || ACCENTS.natural;

export function applyAccent(tint) {
  document.documentElement.style.setProperty('--accent', accentOf(tint));
}
