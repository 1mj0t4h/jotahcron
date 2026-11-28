export const FULLSCREEN_VERT =  `
varying vec2 vUv;
void main() {
  vUv = uv;
  gl_Position = vec4(position.xy, 0.0, 1.0);
}`;

const COMMON =  `
uniform vec3 uTintLow;
uniform vec3 uTintHigh;
uniform float uNatural;
uniform float uError;
uniform float uPhoto;

float hash12(vec2 p) {
  vec3 p3 = fract(vec3(p.xyx) * 0.1031);
  p3 += dot(p3, p3.yzx + 33.33);
  return fract((p3.x + p3.y) * p3.z);
}

vec3 holoColor(vec3 lin, float coverage) {
  vec3 c = pow(max(lin, 0.0), vec3(1.0 / 2.2));
  float l = dot(c, vec3(0.299, 0.587, 0.114));
  float lift = l * 0.9 + coverage * 0.04;
  vec3 low = mix(uTintLow, vec3(1.0, 0.1, 0.06), uError);
  vec3 high = mix(uTintHigh, vec3(1.0, 0.5, 0.4), uError);
  vec3 tinted = mix(low, high, smoothstep(0.1, 0.85, lift)) * lift * 1.15 + smoothstep(0.75, 1.0, lift) * 0.25;
  vec3 natural = (mix(c, vec3(l), 0.35) * vec3(0.84, 0.96, 1.1) + coverage * 0.015) * 0.85;
  natural = mix(natural, mix(c, vec3(l), 0.1) * vec3(0.94, 0.98, 1.03) * 0.97, uPhoto);
  vec3 col = mix(tinted, mix(natural, tinted, uError), uNatural);
  float alpha = 0.25 * coverage + 0.75 * smoothstep(0.02, 0.45, l);
  alpha = mix(alpha, 0.84 + 0.16 * smoothstep(0.03, 0.35, l), uPhoto);
  return col * alpha;
}`;

export const FADE_FRAG =  `
uniform vec2 uFade;
uniform float uDither;
varying vec2 vUv;
float hash12(vec2 p) {
  vec3 p3 = fract(vec3(p.xyx) * 0.1031);
  p3 += dot(p3, p3.yzx + 33.33);
  return fract((p3.x + p3.y) * p3.z);
}
void main() {
  float f = smoothstep(uFade.x, uFade.y, vUv.y + (hash12(gl_FragCoord.xy) - 0.5) * uDither);
  gl_FragColor = vec4(f);
}`;

export const BRIGHT_FRAG =  `
${COMMON}
uniform sampler2D tScene;
varying vec2 vUv;
void main() {
  vec4 s = texture2D(tScene, vUv);
  vec3 col = holoColor(s.rgb, s.a);
  float peak = max(col.r, max(col.g, col.b));
  gl_FragColor = vec4(col * smoothstep(mix(0.5, 0.8, uPhoto), mix(0.95, 1.0, uPhoto), peak), 1.0);
}`;

export const BLUR_FRAG =  `
uniform sampler2D tInput;
uniform vec2 uDir;
varying vec2 vUv;
void main() {
  vec3 c = texture2D(tInput, vUv).rgb * 0.2270270270;
  c += texture2D(tInput, vUv + uDir * 1.3846153846).rgb * 0.3162162162;
  c += texture2D(tInput, vUv - uDir * 1.3846153846).rgb * 0.3162162162;
  c += texture2D(tInput, vUv + uDir * 3.2307692308).rgb * 0.0702702703;
  c += texture2D(tInput, vUv - uDir * 3.2307692308).rgb * 0.0702702703;
  gl_FragColor = vec4(c, 1.0);
}`;

export const FINAL_FRAG =  `
${COMMON}
uniform sampler2D tScene;
uniform sampler2D tGlow;
uniform vec2 uRes;
uniform vec2 uSrc;
uniform int uMode;
uniform float uPyrInner;
uniform float uTime;
uniform float uGain;
uniform float uScan;
uniform float uRim;
uniform vec3 uRimColor;
uniform float uGlitch;
uniform float uGlitchSeed;
uniform float uGlow;
uniform float uThink;
uniform float uSweep;
uniform float uWake;
uniform float uReal;
uniform float uShadows;
uniform vec4 uTone;
uniform float uMaskView;
varying vec2 vUv;

vec2 layoutUv(vec2 p, out float mask) {
  mask = 1.0;
  vec2 c = uRes * 0.5;
  if (uMode == 1) return vec2(1.0 - p.x / uRes.x, p.y / uRes.y);
  if (uMode == 2) {
    float side = min(uRes.x, uRes.y);
    vec2 d = (p - c) / side;
    vec2 n = abs(d.y) >= abs(d.x) ? vec2(0.0, sign(d.y)) : vec2(sign(d.x), 0.0);
    vec2 t = vec2(n.y, -n.x);
    float len = 0.5 - uPyrInner;
    vec2 uv = vec2(dot(d, t) / len + 0.5, (dot(d, n) - uPyrInner) / len);
    mask = step(0.0, uv.x) * step(uv.x, 1.0) * step(0.0, uv.y) * step(uv.y, 1.0);
    return uv;
  }
  if (uMode == 3) {
    float diameter = min(uRes.x, uRes.y);
    vec2 uv = (p - c) / diameter + 0.5;
    mask = 1.0 - smoothstep(0.5 - 1.5 / diameter, 0.5, length(uv - 0.5));
    return uv;
  }
  return p / uRes;
}

float shoulder(float m) {
  float t = m - uTone.y;
  return t <= 0.0 || uTone.z <= 0.0 ? m : uTone.y + uTone.z * log(1.0 + t / uTone.z) * uTone.w;
}
vec3 realLook(vec2 uv) {
  vec4 s = texture2D(tScene, uv);
  float a = s.a;
  if (a < 0.002) return vec3(0.0);
  vec3 c = pow(max(s.rgb / a, 0.0), vec3(1.0 / 2.2));
  float l = dot(c, vec3(0.299, 0.587, 0.114));
  float lift = uShadows * (0.1 + 0.9 * l) * (1.0 - smoothstep(0.0, 0.5, l)) * smoothstep(0.55, 1.0, a);
  c += lift;
  vec3 col = c * a;
  vec2 o = max(2.0, uSrc.y / 300.0) / uSrc;
  float aMin = min(min(texture2D(tScene, uv + vec2(o.x, 0.0)).a, texture2D(tScene, uv - vec2(o.x, 0.0)).a),
                   min(texture2D(tScene, uv + vec2(0.0, o.y)).a, texture2D(tScene, uv - vec2(0.0, o.y)).a));
  col += uRimColor * clamp(a - aMin, 0.0, 1.0) * uRim * (1.0 - 0.5 * l);
  col *= uTone.x;
  float m = max(col.r, max(col.g, col.b));
  vec3 hue = col * (shoulder(m) / max(m, 1e-5));
  col = 0.5 * hue + 0.5 * vec3(shoulder(col.r), shoulder(col.g), shoulder(col.b));
  return col * smoothstep(0.0, 1.0, uWake);
}

void main() {
  float mask;
  vec2 uv = layoutUv(gl_FragCoord.xy, mask);
  if (mask <= 0.0) {
    gl_FragColor = vec4(0.0, 0.0, 0.0, 1.0);
    return;
  }
  if (uMaskView > 0.5) {
    gl_FragColor = vec4(vec3(step(0.002, texture2D(tScene, uv).a) * step(0.5, mask)), 1.0);
    return;
  }
  if (uReal > 0.5) {
    gl_FragColor = vec4(min(realLook(uv), 1.0) * uGain * mask, 1.0);
    return;
  }
  vec2 texel = 1.0 / uSrc;

  float row = floor(uv.y * 34.0 + uGlitchSeed * 17.0);
  float slice = step(1.0 - 0.45 * uGlitch, hash12(vec2(row, uGlitchSeed)));
  uv.x += slice * (hash12(vec2(uGlitchSeed, row)) - 0.5) * 0.12 * uGlitch;

  float split = (0.8 + 9.0 * uGlitch) * texel.x;
  vec4 s = texture2D(tScene, uv);
  float r = texture2D(tScene, uv + vec2(split, 0.0)).r;
  float b = texture2D(tScene, uv - vec2(split, 0.0)).b;
  float a = s.a;
  vec3 col = holoColor(vec3(r, s.g, b), a);

  vec2 o = texel * 2.0;
  float aMin = min(min(texture2D(tScene, uv + vec2(o.x, 0.0)).a, texture2D(tScene, uv - vec2(o.x, 0.0)).a),
                   min(texture2D(tScene, uv + vec2(0.0, o.y)).a, texture2D(tScene, uv - vec2(0.0, o.y)).a));
  col += uRimColor * clamp(a - aMin, 0.0, 1.0) * uRim * (1.0 - 0.8 * uPhoto);

  float column = floor(uv.x * uSrc.x / 7.0);
  float speed = 0.35 + hash12(vec2(column, 3.0)) * 0.9;
  float stream = pow(fract(uv.y * 2.5 + uTime * speed + hash12(vec2(column, 7.0))), 16.0);
  col += uRimColor * stream * step(0.55, hash12(vec2(column, 11.0))) * a * uThink * 0.5;

  col *= 1.0 + (hash12(gl_FragCoord.xy + fract(uTime * 7.0) * 97.0) - 0.5) * 0.18 * a;

  float line = 0.5 + 0.5 * cos(uv.y * uSrc.y * 6.2831853 / max(3.0, uSrc.y / 360.0));
  col *= 1.0 - uScan * 0.7 * (1.0 - line);
  float band = uv.y - fract(uTime * 0.06);
  col *= 1.0 + uScan * 0.6 * (1.0 - 0.6 * uPhoto) * exp(-band * band * 1600.0);

  float sweep = uv.y - (1.15 - uSweep * 1.3);
  float inBand = step(abs(sweep), 0.07) * step(0.001, uSweep);
  float noise = hash12(gl_FragCoord.xy * 0.5 + floor(uTime * 40.0));
  col = mix(col, col * step(0.55, noise) + uRimColor * a * noise * 0.7, inBand);

  col += max(texture2D(tGlow, uv).rgb - 0.02, 0.0) * uGlow;

  float front = mix(-0.05, 1.08, uWake);
  col *= step(uv.y, front + (hash12(vec2(floor(uv.x * 160.0), floor(uTime * 30.0))) - 0.5) * 0.02);
  float edge = uv.y - front;
  col += uRimColor * a * exp(-edge * edge * 5000.0) * 1.6 * step(uWake, 0.999);

  gl_FragColor = vec4(col * uGain * mask, 1.0);
}`;
