import { createStubHologram } from './holo-stub.js';

const METHODS = ['setState', 'setAnalyser', 'setMouth', 'setMicLevel', 'setExpression', 'pulse', 'setCaption',
  'setDisplayConfig', 'getDisplayConfig', 'setCalibrating', 'loadAvatar', 'dispose'];
const OPTIONAL = ['swapAvatar', 'setCast', 'setLayout', 'setSpeaker', 'castScreen', 'showVisual', 'clearVisual',
  'showScene', 'clearScene', 'setTitle'];

export async function loadHologram(container, options) {
  try {
    const { createHologram } = await import('/js/holo/index.js');
    return guard(await createHologram(container, options), 'renderer');
  } catch (error) {
    console.warn('Hologram renderer unavailable, using the built-in stub.', error);
    container.replaceChildren();
    return guard(createStubHologram(container, options), 'stub');
  }
}

function guard(holo, kind) {
  const reported = new Set();
  const safe = {
    kind,
    get info() {
      try {
        return holo.info || {};
      } catch {
        return {};
      }
    },
    get scene() {
      try {
        return holo.scene ?? null;
      } catch {
        return null;
      }
    },
  };
  for (const name of [...METHODS, ...OPTIONAL.filter((n) => typeof holo[n] === 'function')]) {
    safe[name] = (...args) => {
      try {
        return holo[name](...args);
      } catch (error) {
        if (!reported.has(name)) {
          reported.add(name);
          console.error(`holo.${name} failed`, error);
        }
        return undefined;
      }
    };
  }
  return safe;
}
