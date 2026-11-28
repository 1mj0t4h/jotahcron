import * as THREE from '../../vendor/holo-deps.js';
import { GLTFLoader, VRMLoaderPlugin, VRMUtils } from '../../vendor/holo-deps.js';
import { EMOTIONS } from './motion.js';
import { VISEMES } from './lipsync.js';

const LEFT_POSE = {
  leftShoulder: [0, 0, -0.05],
  leftUpperArm: [-0.08, 0.05, -1.22],
  leftLowerArm: [0, -0.32, 0],
  leftHand: [0, -0.1, -0.08],
  leftThumbMetacarpal: [0, -0.25, 0.1],
  leftThumbProximal: [0, -0.2, 0],
  leftIndexProximal: [0, 0, -0.18],
  leftIndexIntermediate: [0, 0, -0.25],
  leftMiddleProximal: [0, 0, -0.25],
  leftMiddleIntermediate: [0, 0, -0.3],
  leftRingProximal: [0, 0, -0.3],
  leftRingIntermediate: [0, 0, -0.35],
  leftLittleProximal: [0, 0, -0.38],
  leftLittleIntermediate: [0, 0, -0.4],
};

const POSE = { ...LEFT_POSE };
for (const [bone, [x, y, z]] of Object.entries(LEFT_POSE)) POSE[bone.replace('left', 'right')] = [x, -y, -z];

const SETTLE_STEPS = 45;

function loadGltf(url) {
  const loader = new GLTFLoader();
  loader.register((parser) => new VRMLoaderPlugin(parser));
  return loader.loadAsync(url);
}

export async function loadVrmAvatar(source) {
  const isFile = typeof File !== 'undefined' && source instanceof File;
  const url = isFile ? URL.createObjectURL(source) : source;
  const name = isFile ? source.name : decodeURIComponent(String(source).split(/[?#]/)[0].split('/').pop());
  let gltf;
  try {
    gltf = await loadGltf(url);
  } catch (error) {
    throw new Error(`No pude cargar el avatar ${name}`, { cause: error });
  } finally {
    if (isFile) URL.revokeObjectURL(url);
  }
  const vrm = gltf.userData.vrm;
  if (!vrm) {
    VRMUtils.deepDispose(gltf.scene);
    throw new Error('El archivo no contiene un avatar VRM');
  }
  VRMUtils.removeUnnecessaryVertices(gltf.scene);
  VRMUtils.combineSkeletons(gltf.scene);
  VRMUtils.rotateVRM0(vrm);
  const label = isFile ? source.name : decodeURIComponent(String(source).split('/').pop());
  return new VrmAvatar(vrm, label);
}

export class VrmAvatar {
  constructor(vrm, label) {
    this.vrm = vrm;
    this.label = label;
    this.object3d = vrm.scene;
    this.flip = vrm.meta?.metaVersion === '0' ? -1 : 1;
    this.bones = {};
    for (const name of [...Object.keys(POSE), 'hips', 'spine', 'chest', 'upperChest', 'neck', 'head']) {
      const node = vrm.humanoid.getNormalizedBoneNode(name);
      if (node) this.bones[name] = node;
    }
    this.hipsRest = this.bones.hips ? this.bones.hips.position.clone() : null;
    this.expressionNames = new Map();
    for (const expression of vrm.expressionManager?.expressions ?? []) {
      this.expressionNames.set(expression.expressionName.toLowerCase(), expression.expressionName);
    }
    if (vrm.lookAt) {
      vrm.lookAt.target = null;
      vrm.lookAt.autoUpdate = false;
    }
    vrm.scene.traverse((obj) => {
      obj.frustumCulled = false;
      for (const m of [obj.material].flat()) if (m?.isMToonMaterial) this.#tuneRim(m);
    });
    this.time = 0;
    this.#applyPose(null);
    vrm.update(0);
    vrm.springBoneManager?.reset();
    for (let i = 0; i < SETTLE_STEPS; i++) vrm.update(1 / 60);
    this.anchors = this.#measure();
  }

  #tuneRim(material) {
    material.parametricRimColorFactor.setRGB(0.32, 0.36, 0.42);
    material.parametricRimFresnelPowerFactor = 3.0;
    material.parametricRimLiftFactor = 0.0;
  }

  #set(name, x, y, z) {
    const node = this.bones[name];
    if (node) node.rotation.set(x * this.flip, y, z * this.flip);
  }

  #applyPose(pose) {
    const breath = pose ? pose.breath : 0;
    const lean = pose ? pose.lean : 0;
    const sway = pose ? pose.sway : 0;
    const t = this.time;
    for (const [name, [x, y, z]] of Object.entries(POSE)) {
      const side = name.startsWith('left') ? 1 : -1;
      let dz = 0;
      if (name.endsWith('Shoulder')) dz = side * breath * 0.012;
      if (name.endsWith('UpperArm')) dz = side * (Math.sin(t * 0.5 + side) * 0.012 - breath * 0.01);
      this.#set(name, x, y, z + dz);
    }
    if (this.hipsRest) {
      this.bones.hips.position.set(this.hipsRest.x + sway * 0.012, this.hipsRest.y, this.hipsRest.z);
      this.#set('hips', 0, sway * 0.03, sway * 0.02);
    }
    this.#set('spine', lean * 0.3 + breath * 0.004, -sway * 0.02, -sway * 0.025);
    this.#set('chest', lean * 0.35 - breath * 0.012, 0, 0);
    this.#set('upperChest', lean * 0.35 - breath * 0.008, 0, 0);
    const head = pose ? pose.head : { pitch: 0, yaw: 0, roll: 0 };
    this.#set('neck', head.pitch * 0.4, head.yaw * 0.4, head.roll * 0.4 + sway * 0.01);
    this.#set('head', head.pitch * 0.6, head.yaw * 0.6, head.roll * 0.6);
  }

  #expression(name, value) {
    const resolved = this.expressionNames.get(name);
    if (resolved) this.vrm.expressionManager.setValue(resolved, value);
  }

  #measure() {
    this.object3d.updateMatrixWorld(true);
    const pos = (name) => this.bones[name]?.getWorldPosition(new THREE.Vector3());
    const box = new THREE.Box3().setFromObject(this.object3d);
    const head = pos('head') ?? new THREE.Vector3(0, box.max.y - 0.15, 0);
    const neck = pos('neck') ?? head;
    const hips = pos('hips') ?? new THREE.Vector3(0, box.min.y + (box.max.y - box.min.y) * 0.5, 0);
    const leftArm = pos('leftUpperArm');
    const rightArm = pos('rightUpperArm');
    const eyeBone = this.vrm.humanoid.getNormalizedBoneNode('leftEye');
    const eyeY = eyeBone ? eyeBone.getWorldPosition(new THREE.Vector3()).y : head.y + (box.max.y - head.y) * 0.35;
    return {
      top: box.max.y,
      eye: eyeY,
      neck: neck.y,
      hips: hips.y,
      feet: box.min.y,
      shoulder: leftArm && rightArm ? leftArm.distanceTo(rightArm) / 2 + 0.06 : 0.2,
      depth: head.z,
    };
  }

  update(dt, pose, lips) {
    this.time += dt;
    this.#applyPose(pose);
    const happy = pose.emotion.happy;
    this.#expression('blink', pose.blink * (1 - Math.min(1, happy * 1.2)));
    for (const e of EMOTIONS) this.#expression(e, pose.emotion[e]);
    for (const v of VISEMES) this.#expression(v, lips.visemes[v]);
    if (this.vrm.lookAt) {
      this.vrm.lookAt.yaw = pose.gaze.yaw;
      this.vrm.lookAt.pitch = pose.gaze.pitch;
    }
    this.vrm.update(dt);
  }

  dispose() {
    this.object3d.removeFromParent();
    VRMUtils.deepDispose(this.object3d);
  }
}
