// Real-time intelligence core. Loaded lazily, owns one WebGL context and one render loop.
import {
  AdditiveBlending, BufferAttribute, BufferGeometry, CanvasTexture, Color, Euler, Group, IcosahedronGeometry,
  LineSegments, Mesh, PerspectiveCamera, Points, Scene, ShaderMaterial, Sprite, SpriteMaterial, Vector2,
  Vector3, WebGLRenderer,
} from "three";
import { EffectComposer } from "three/examples/jsm/postprocessing/EffectComposer.js";
import { RenderPass } from "three/examples/jsm/postprocessing/RenderPass.js";
import { UnrealBloomPass } from "three/examples/jsm/postprocessing/UnrealBloomPass.js";
import { OutputPass } from "three/examples/jsm/postprocessing/OutputPass.js";
import type { CoreState } from "../app/coreState.ts";
import { SETTLE_MS, type RenderProfile } from "../app/settings.ts";
import { LOOKS, type Look } from "./looks.ts";
import * as glsl from "./shaders.ts";

export interface EngineEvents {
  /** Frames kept missing their budget. The owner may lower quality. */
  onSlow(): void;
  /** The GPU dropped the context. The owner should show the static fallback. */
  onLost(): void;
}

interface Live { a: Color; b: Color; glow: number; speed: number; amp: number; pulse: number; rate: number; orbit: number; spread: number }

const BACKGROUND = 0x050810;

function live(look: Look): Live {
  return { ...look, a: new Color(look.a), b: new Color(look.b) };
}

function uniformsFor(l: Live) {
  // One set shared by every material, so each frame updates the values once.
  return {
    uTime: { value: 0 }, uA: { value: l.a.clone() }, uB: { value: l.b.clone() }, uGlow: { value: l.glow },
    uAmp: { value: l.amp }, uPulse: { value: 0 }, uPixel: { value: 1 }, uSpread: { value: l.spread },
  };
}

/** Seeded generator so the core looks the same on every start. */
function random(seed: number): () => number {
  let s = seed >>> 0;
  return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 4294967296);
}

function glowTexture(): CanvasTexture {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d")!;
  const grad = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grad.addColorStop(0, "rgba(255,255,255,1)");
  grad.addColorStop(0.18, "rgba(255,255,255,.55)");
  grad.addColorStop(0.5, "rgba(255,255,255,.12)");
  grad.addColorStop(1, "rgba(255,255,255,0)");
  g.fillStyle = grad;
  g.fillRect(0, 0, 128, 128);
  return new CanvasTexture(c);
}

export class CoreEngine {
  private readonly renderer: WebGLRenderer;
  private readonly scene = new Scene();
  private readonly camera = new PerspectiveCamera(34, 1, 0.1, 50);
  private readonly root = new Group();
  private readonly rings = new Group();
  private readonly owned: { dispose(): void }[] = [];
  private readonly glow: Sprite;
  private particles: ShaderMaterial | null = null;
  private readonly uniforms: ReturnType<typeof uniformsFor>;
  private readonly orbitTime = { value: 0 };
  private composer: EffectComposer | null = null;
  private current: Live;
  private target: Live;
  private clock = 0;
  private orbitClock = 0;
  private pulseClock = 0;
  private raf = 0;
  private wait = 0;
  private fps: number;
  private calm = false;
  private changedAt = 0;
  /** Settled with a rest cap of 0: the last frame is held and no loop is scheduled. */
  private resting = false;
  private last = 0;
  private slowFrames = 0;
  private sampled = 0;
  private running = false;
  private disposed = false;

  constructor(private readonly canvas: HTMLCanvasElement, private readonly profile: RenderProfile,
    state: CoreState, private readonly events: EngineEvents) {
    this.current = live(LOOKS[state]);
    this.target = live(LOOKS[state]);
    this.fps = this.capFor(state);
    this.calm = this.fps === profile.calmFps;
    this.uniforms = uniformsFor(this.current);
    this.renderer = new WebGLRenderer({
      canvas, antialias: profile.antialias, alpha: false,
      powerPreference: profile.bloom ? "high-performance" : "low-power",
    });
    this.renderer.setClearColor(BACKGROUND, 1);
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, profile.pixelRatio));
    canvas.addEventListener("webglcontextlost", this.lost);
    // Frames the outer ring (radius 1.85) inside the canvas, with room for the edge fade.
    this.camera.position.set(0, 0, 6.6);
    this.scene.add(this.root);
    this.root.add(this.rings);
    this.buildShell();
    this.buildFilaments();
    this.buildRings();
    this.buildParticles();
    this.glow = this.buildGlow();
    if (profile.bloom) this.buildBloom();
  }

  private material(vertexShader: string, fragmentShader: string): ShaderMaterial {
    const m = new ShaderMaterial({
      vertexShader, fragmentShader, uniforms: this.uniforms,
      transparent: true, depthWrite: false, blending: AdditiveBlending,
    });
    this.owned.push(m);
    return m;
  }

  private own<T extends { dispose(): void }>(item: T): T {
    this.owned.push(item);
    return item;
  }

  private buildShell() {
    const geometry = this.own(new IcosahedronGeometry(1, this.profile.detail));
    this.root.add(new Mesh(geometry, this.material(glsl.shellVertex, glsl.shellFragment)));
  }

  /** Many closed loops in one geometry, drawn as line segments in a single draw call. */
  private loops(loops: { points: Vector3[]; seed: number }[]): BufferGeometry {
    const count = loops.reduce((n, l) => n + l.points.length, 0);
    const pos = new Float32Array(count * 3), t = new Float32Array(count), seed = new Float32Array(count);
    const index: number[] = [];
    let base = 0;
    for (const loop of loops) {
      const n = loop.points.length;
      loop.points.forEach((p, i) => {
        pos.set([p.x, p.y, p.z], (base + i) * 3);
        t[base + i] = i / n;
        seed[base + i] = loop.seed;
        index.push(base + i, base + ((i + 1) % n));
      });
      base += n;
    }
    const g = this.own(new BufferGeometry());
    g.setAttribute("position", new BufferAttribute(pos, 3));
    g.setAttribute("aT", new BufferAttribute(t, 1));
    g.setAttribute("aSeed", new BufferAttribute(seed, 1));
    g.setIndex(index);
    return g;
  }

  private buildFilaments() {
    const rand = random(7), points = 160, loops: { points: Vector3[]; seed: number }[] = [];
    for (let f = 0; f < this.profile.filaments; f++) {
      const axis = new Vector3(rand() - 0.5, rand() - 0.5, rand() - 0.5).normalize();
      const u = new Vector3(1, 0, 0).cross(axis).normalize();
      if (u.lengthSq() < 0.01) u.set(0, 1, 0);
      const v = axis.clone().cross(u).normalize();
      const radius = 1.04 + rand() * 0.22;
      const seed = rand();
      loops.push({ seed, points: Array.from({ length: points }, (_, i) => {
        const a = (i / points) * Math.PI * 2;
        return u.clone().multiplyScalar(Math.cos(a)).add(v.clone().multiplyScalar(Math.sin(a))).multiplyScalar(radius);
      }) });
    }
    this.root.add(new LineSegments(this.loops(loops), this.material(glsl.filamentVertex, glsl.lineFragment)));
  }

  private buildRings() {
    const specs = [[1.55, 0.42, 0.3], [1.7, 0.62, -0.5], [1.85, 0.25, 1.1]] as const, n = 220;
    const loops = specs.map(([radius, squash, tilt]) => {
      const tiltEuler = new Euler(1.2, 0, tilt);
      return { seed: 0, points: Array.from({ length: n }, (_, i) => {
        const a = (i / n) * Math.PI * 2;
        return new Vector3(Math.cos(a) * radius, Math.sin(a) * radius * squash, 0).applyEuler(tiltEuler);
      }) };
    });
    this.rings.add(new LineSegments(this.loops(loops), this.material(glsl.ringVertex, glsl.lineFragment)));
  }

  private buildParticles() {
    const rand = random(11), n = this.profile.particles;
    const attrs: Record<string, Float32Array> = {
      aRadius: new Float32Array(n), aAngle: new Float32Array(n), aIncl: new Float32Array(n),
      aNode: new Float32Array(n), aSpeed: new Float32Array(n), aSize: new Float32Array(n),
    };
    for (let i = 0; i < n; i++) {
      attrs.aRadius[i] = 1.12 + Math.pow(rand(), 1.6) * 0.75;
      attrs.aAngle[i] = rand() * Math.PI * 2;
      attrs.aIncl[i] = (rand() - 0.5) * 1.4;
      attrs.aNode[i] = rand() * Math.PI * 2;
      attrs.aSpeed[i] = (0.15 + rand() * 0.5) * (rand() < 0.5 ? -1 : 1);
      attrs.aSize[i] = 1.2 + rand() * 2.6;
    }
    const g = this.own(new BufferGeometry());
    // Positions are computed in the shader. A zero buffer keeps three's draw range correct.
    g.setAttribute("position", new BufferAttribute(new Float32Array(n * 3), 3));
    for (const [name, data] of Object.entries(attrs)) g.setAttribute(name, new BufferAttribute(data, 1));
    this.particles = this.material(glsl.particleVertex, glsl.particleFragment);
    // Particles keep their own clock, so orbit speed eases independently of the shell.
    this.particles.uniforms = { ...this.uniforms, uTime: this.orbitTime };
    const points = new Points(g, this.particles);
    points.frustumCulled = false;
    this.root.add(points);
  }

  private buildGlow(): Sprite {
    const texture = this.own(glowTexture());
    const material = this.own(new SpriteMaterial({
      map: texture, color: this.current.a.clone(), transparent: true, depthWrite: false, blending: AdditiveBlending,
    }));
    const sprite = new Sprite(material);
    sprite.scale.setScalar(1.6);
    this.scene.add(sprite);
    return sprite;
  }

  private buildBloom() {
    const composer = new EffectComposer(this.renderer);
    composer.addPass(new RenderPass(this.scene, this.camera));
    // Strength, radius and threshold are kept low: controlled emission, not a haze.
    composer.addPass(new UnrealBloomPass(this.renderer.getSize(new Vector2()), 0.45, 0.4, 0.2));
    composer.addPass(new OutputPass());
    this.composer = composer;
  }

  private static isCalm(state: CoreState): boolean {
    return state === "idle" || state === "awaiting_approval" || state === "error" || state === "disconnected";
  }

  private capFor(state: CoreState): number {
    return CoreEngine.isCalm(state) ? this.profile.calmFps : this.profile.fps;
  }

  setState(state: CoreState) {
    this.target = live(LOOKS[state]);
    this.fps = this.capFor(state);
    this.calm = CoreEngine.isCalm(state);
    this.changedAt = performance.now();
    this.slowFrames = this.sampled = 0;
    if (this.running && this.resting) {
      this.resting = false;
      this.last = performance.now();
      this.raf = requestAnimationFrame(this.loop);
    }
  }

  resize(width: number, height: number) {
    if (this.disposed || width < 1 || height < 1) return;
    this.renderer.setSize(width, height, false);
    this.composer?.setSize(width, height);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    const pixel = this.renderer.getPixelRatio();
    this.uniforms.uPixel.value = pixel;
    if (!this.running || this.resting) this.frame(0);
  }

  start() {
    if (this.running || this.disposed) return;
    this.running = true;
    this.resting = false;
    this.last = this.changedAt = performance.now();
    this.slowFrames = this.sampled = 0;
    this.raf = requestAnimationFrame(this.loop);
  }

  stop() {
    this.running = false;
    cancelAnimationFrame(this.raf);
    clearTimeout(this.wait);
  }

  /**
   * Sleeps on a timer until the next frame is due, so a capped loop does not wake at display rate.
   * A settled calm state drops to the rest cap; at 0 the last frame is held until the state changes.
   */
  private loop = (now: number) => {
    if (!this.running) return;
    const settled = this.calm && now - this.changedAt > SETTLE_MS;
    const fps = settled ? this.profile.restFps : this.fps;
    if (fps === 0) {
      this.resting = true;
      return;
    }
    const budget = 1000 / fps;
    const elapsed = now - this.last;
    if (elapsed >= budget - 4) {
      this.last = now;
      if (!settled) this.watch(elapsed, budget);
      this.frame(Math.min(elapsed / 1000, 0.1));
    }
    const remaining = budget - (performance.now() - this.last);
    const next = () => { this.raf = requestAnimationFrame(this.loop); };
    if (remaining > 12) this.wait = window.setTimeout(next, remaining - 8);
    else next();
  };

  /** Two seconds of frames slower than 1.6 × budget ask the owner to lower quality, once. */
  private watch(elapsed: number, budget: number) {
    this.sampled++;
    if (elapsed > budget * 1.6) this.slowFrames++;
    const window = this.fps * 2;
    if (this.sampled < window) return;
    if (this.slowFrames > window * 0.6) this.events.onSlow();
    this.sampled = this.slowFrames = 0;
  }

  private ease(dt: number) {
    const k = 1 - Math.exp(-dt * 3.2), c = this.current, t = this.target;
    c.a.lerp(t.a, k);
    c.b.lerp(t.b, k);
    for (const key of ["glow", "speed", "amp", "pulse", "rate", "orbit", "spread"] as const) c[key] += (t[key] - c[key]) * k;
  }

  private frame(dt: number) {
    if (this.disposed) return;
    this.ease(dt);
    const c = this.current;
    this.clock += dt * (0.4 + c.speed);
    this.orbitClock += dt * c.orbit;
    this.pulseClock += dt * c.rate * Math.PI * 2;
    const pulse = Math.sin(this.pulseClock) * c.pulse;
    const u = this.uniforms;
    u.uTime.value = this.clock;
    this.orbitTime.value = this.orbitClock * 3;
    u.uA.value.copy(c.a);
    u.uB.value.copy(c.b);
    u.uGlow.value = c.glow;
    u.uAmp.value = c.amp;
    u.uPulse.value = pulse;
    u.uSpread.value = c.spread;
    this.root.rotation.y += dt * 0.18 * c.speed;
    this.root.rotation.x = Math.sin(this.clock * 0.15) * 0.18;
    this.rings.rotation.z += dt * 0.25 * c.speed;
    (this.glow.material as SpriteMaterial).color.copy(c.a).multiplyScalar(0.35 + c.glow * 0.65);
    this.glow.scale.setScalar(1.5 + pulse * 4);
    if (this.composer) this.composer.render(dt);
    else this.renderer.render(this.scene, this.camera);
  }

  private lost = (event: Event) => {
    event.preventDefault();
    this.stop();
    this.events.onLost();
  };

  dispose() {
    if (this.disposed) return;
    this.stop();
    this.disposed = true;
    this.canvas.removeEventListener("webglcontextlost", this.lost);
    for (const item of this.owned) item.dispose();
    this.composer?.dispose();
    this.scene.clear();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
  }
}

