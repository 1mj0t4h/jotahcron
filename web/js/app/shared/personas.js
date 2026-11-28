import { isTint } from './tint.js';

export function activeOf(config) {
  const list = config?.personas?.list || [];
  return list.find((p) => p.id === config.personas.active) || list[0] || null;
}

export const ending = (persona) => (persona?.gender === 'm' ? 'o' : 'a');
const PRONOUNS = new Map([['m', 'lo'], ['n', 'le']]);
export const pronoun = (persona) => PRONOUNS.get(persona?.gender) ?? 'la';

const STAND_INS = new Map([['m', 'procedural-m'], ['n', 'orb']]);
export const proceduralOf = (persona) => STAND_INS.get(persona?.gender) ?? 'procedural-f';

export function tintOf(persona, display) {
  return isTint(persona?.tint) ? persona.tint : display?.tint;
}

const PORTRAIT = /\.(jpe?g|png|webp)$/i;

export const isPortrait = (which) => (which instanceof File ? /^image\//.test(which.type) || PORTRAIT.test(which.name)
  : PORTRAIT.test(String(which ?? '').split(/[?#]/)[0]));

export function avatarUrl(value) {
  const text = String(value ?? '');
  return /^[^/:]+\/[^/]+$/.test(text) && PORTRAIT.test(text) ? `/characters/${text}` : text;
}

export function portraitOf(persona, avatars) {
  return (avatars || []).find((a) => a.kind === 'photo' && a.persona === persona?.id && a.url) || null;
}

export function vrmOf(persona, avatars) {
  if (!persona) return null;
  const file = `${persona.id}.vrm`.toLowerCase();
  const listed = (avatars || []).find((a) => String(a.id).toLowerCase() === file
    || String(a.url).toLowerCase() === `/avatars/${file}`);
  return listed ? listed.url || `/avatars/${file}` : null;
}

export function avatarOf(persona, display, avatars) {
  if (!persona) return avatarUrl(display?.avatar || 'auto');
  if (persona.avatar && persona.avatar !== 'auto') return avatarUrl(persona.avatar);
  if (display?.avatar && display.avatar !== 'auto') return avatarUrl(display.avatar);
  return portraitOf(persona, avatars)?.url || vrmOf(persona, avatars) || proceduralOf(persona);
}

export function fallbackOf(persona, avatar, avatars) {
  const bust = proceduralOf(persona);
  const vrm = isPortrait(avatar) ? vrmOf(persona, avatars) : null;
  return vrm && vrm !== avatar ? [vrm, bust] : bust;
}
