<!-- Parsec Cloud (https://parsec.cloud) Copyright (c) AGPL-3.0-only 2016-present Scille SAS -->

<template>
  <canvas
    ref="canvas"
    class="festive-overlay"
  />
</template>

<script setup lang="ts">
import { onMounted, onUnmounted, useTemplateRef } from 'vue';

interface Flake {
  x: number;
  y: number;
  r: number;
  speed: number; // px/s
  swayPhase: number;
  swayFreq: number;
  swayAmp: number;
  alpha: number;
  // Wind-induced velocity, on top of the natural fall (px/s)
  vx: number;
  vy: number;
  // Flakes with rank < the current storm fraction are in play, others are parked off-screen
  rank: number;
  parked: boolean;
}

interface Sparkle {
  x: number;
  y: number;
  vx: number;
  vy: number;
  size: number;
  hue: number;
  rot: number;
  spin: number;
  life: number; // 1 -> 0
  decay: number; // per second
}

const SPARKLE_SPACING = 6; // px between spawned sparkles along the cursor path
const MAX_SPARKLES = 600;
const FLAKES_PER_MEGAPIXEL = 120;
const WIND_RADIUS = 140; // px around the cursor where flakes feel the wind
const WIND_STRENGTH = 5; // how strongly flakes pick up the cursor's velocity
const WIND_PUSH = 1.5; // outward push, so flakes part around the cursor
const WIND_DRAG = 2.5; // how fast flakes calm down (per second)
const WIND_MAX_SPEED = 700; // px/s

// Storm: the flake pool is sized for the storm, calm weather only uses 1/STORM_DENSITY of it
const STORM_DENSITY = 4;
const STORM_FALL_BOOST = 1.2; // fall speed x(1 + boost) at full storm
const STORM_SWAY_BOOST = 1; // sway amplitude x(1 + boost) at full storm
const STORM_WIND = 140; // px/s sideways at full storm

type StormPhase = 'calm' | 'rising' | 'storm' | 'falling';
const PHASE_DURATIONS: Record<StormPhase, [number, number]> = {
  calm: [60, 180],
  rising: [8, 12],
  storm: [20, 40],
  falling: [12, 18],
};
const NEXT_PHASE: Record<StormPhase, StormPhase> = {
  calm: 'rising',
  rising: 'storm',
  storm: 'falling',
  falling: 'calm',
};

const canvasRef = useTemplateRef<HTMLCanvasElement>('canvas');

let ctx: CanvasRenderingContext2D | null = null;
let width = 0;
let height = 0;
const flakes: Flake[] = [];
const sparkles: Sparkle[] = [];
let rafId = 0;
let lastTime = 0;
let hueCursor = Math.random() * 360;

const mouse = { x: 0, y: 0, known: false };
const lastMouse = { x: 0, y: 0 };
// Smoothed cursor velocity (px/s), sampled once per frame
const cursorVel = { x: 0, y: 0 };
const windPrevMouse = { x: 0, y: 0, known: false };

const storm = {
  phase: 'calm' as StormPhase,
  elapsed: 0,
  // Shorter first calm, so you don't wait minutes to see one
  duration: 20 + Math.random() * 20,
  windDir: 1,
  intensity: 0, // 0 = calm, 1 = full storm
};

function rand(min: number, max: number): number {
  return min + Math.random() * (max - min);
}

function makeFlake(anywhere: boolean): Flake {
  const r = rand(1, 3.5);
  return {
    x: rand(0, width),
    y: anywhere ? rand(0, height) : rand(-60, -5),
    r,
    // Bigger flakes are "closer", so they fall faster
    speed: 20 + r * 18 + rand(0, 15),
    swayPhase: rand(0, Math.PI * 2),
    swayFreq: rand(0.5, 1.5),
    swayAmp: rand(10, 30),
    alpha: rand(0.5, 0.95),
    vx: 0,
    vy: 0,
    rank: Math.random(),
    parked: false,
  };
}

function smoothstep(x: number): number {
  const c = Math.min(Math.max(x, 0), 1);
  return c * c * (3 - 2 * c);
}

function enterStormPhase(phase: StormPhase, progress = 0): void {
  const [min, max] = PHASE_DURATIONS[phase];
  storm.phase = phase;
  storm.duration = rand(min, max);
  storm.elapsed = progress * storm.duration;
  if (phase === 'rising') {
    storm.windDir = Math.random() < 0.5 ? -1 : 1;
  }
}

function updateStorm(dt: number, t: number): void {
  storm.elapsed += dt;
  if (storm.elapsed >= storm.duration) {
    enterStormPhase(NEXT_PHASE[storm.phase]);
  }
  const p = storm.elapsed / storm.duration;
  let envelope: number;
  switch (storm.phase) {
    case 'calm':
      envelope = 0;
      break;
    case 'rising':
      envelope = smoothstep(p);
      break;
    case 'storm':
      envelope = 1;
      break;
    case 'falling':
      envelope = 1 - smoothstep(p);
      break;
  }
  // Slow irregular wobble so the storm comes in waves rather than as a flat plateau
  const wobble = 0.8 + 0.2 * Math.sin(t * 0.37 + 2 * Math.sin(t * 0.11));
  storm.intensity = envelope * wobble;
}

function activeFraction(): number {
  return (1 + (STORM_DENSITY - 1) * storm.intensity) / STORM_DENSITY;
}

function onKeyDown(event: KeyboardEvent): void {
  // Ctrl+Alt+Shift+S: toggles the storm on/off, picking up from the current intensity.
  // smoothstep(1 - p) === 1 - smoothstep(p), so mirroring the progress keeps the envelope continuous.
  if (!(event.ctrlKey && event.altKey && event.shiftKey && event.code === 'KeyS')) {
    return;
  }
  const p = storm.elapsed / storm.duration;
  switch (storm.phase) {
    case 'calm':
      enterStormPhase('rising');
      break;
    case 'falling':
      enterStormPhase('rising', 1 - p);
      break;
    case 'rising':
      enterStormPhase('falling', 1 - p);
      break;
    case 'storm':
      enterStormPhase('falling');
      break;
  }
}

function resize(): void {
  const canvas = canvasRef.value;
  if (!canvas || !ctx) {
    return;
  }
  const dpr = window.devicePixelRatio || 1;
  width = window.innerWidth;
  height = window.innerHeight;
  canvas.width = Math.round(width * dpr);
  canvas.height = Math.round(height * dpr);
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

  const wanted = Math.round(((width * height) / 1_000_000) * FLAKES_PER_MEGAPIXEL * STORM_DENSITY);
  const fraction = activeFraction();
  while (flakes.length < wanted) {
    const f = makeFlake(true);
    f.parked = f.rank >= fraction;
    flakes.push(f);
  }
  flakes.length = wanted;
}

function onPointerMove(event: PointerEvent): void {
  mouse.x = event.clientX;
  mouse.y = event.clientY;
  if (!mouse.known) {
    lastMouse.x = mouse.x;
    lastMouse.y = mouse.y;
    mouse.known = true;
  }
}

function onPointerLeave(): void {
  mouse.known = false;
}

function spawnSparkles(): void {
  if (!mouse.known) {
    return;
  }
  const dx = mouse.x - lastMouse.x;
  const dy = mouse.y - lastMouse.y;
  const dist = Math.hypot(dx, dy);
  const count = Math.min(Math.floor(dist / SPARKLE_SPACING), 40);
  if (count === 0) {
    // Keep accumulating distance until we've moved enough to spawn one
    return;
  }
  // Fast movement -> sparkles fly off a bit faster too
  const energy = Math.min(dist / 30, 3);
  for (let i = 0; i < count; i++) {
    const t = i / count;
    const angle = rand(0, Math.PI * 2);
    const speed = rand(10, 40) * (0.5 + energy);
    hueCursor = (hueCursor + 7) % 360;
    sparkles.push({
      x: lastMouse.x + dx * t + rand(-3, 3),
      y: lastMouse.y + dy * t + rand(-3, 3),
      vx: Math.cos(angle) * speed,
      vy: Math.sin(angle) * speed,
      size: rand(3, 7),
      hue: hueCursor + rand(-20, 20),
      rot: rand(0, Math.PI),
      spin: rand(-6, 6),
      life: 1,
      decay: rand(0.8, 1.6),
    });
  }
  if (sparkles.length > MAX_SPARKLES) {
    sparkles.splice(0, sparkles.length - MAX_SPARKLES);
  }
  lastMouse.x = mouse.x;
  lastMouse.y = mouse.y;
}

function updateCursorVelocity(dt: number): void {
  if (!mouse.known || !windPrevMouse.known || dt <= 0) {
    // No cursor: let the wind die down
    cursorVel.x *= 0.8;
    cursorVel.y *= 0.8;
  } else {
    const instX = (mouse.x - windPrevMouse.x) / dt;
    const instY = (mouse.y - windPrevMouse.y) / dt;
    // Pointer events and frames don't line up, so smooth a bit to avoid jitter
    cursorVel.x += (instX - cursorVel.x) * 0.35;
    cursorVel.y += (instY - cursorVel.y) * 0.35;
  }
  windPrevMouse.x = mouse.x;
  windPrevMouse.y = mouse.y;
  windPrevMouse.known = mouse.known;
}

function applyWind(f: Flake, drawX: number, dt: number): void {
  const cursorSpeed = Math.hypot(cursorVel.x, cursorVel.y);
  if (mouse.known && cursorSpeed > 5) {
    const dx = drawX - mouse.x;
    const dy = f.y - mouse.y;
    const d = Math.hypot(dx, dy);
    if (d < WIND_RADIUS) {
      const falloff = (1 - d / WIND_RADIUS) ** 2;
      // Small flakes are lighter, so the wind moves them more
      const lightness = 2 / f.r;
      const k = falloff * lightness * dt;
      // Drag along with the cursor...
      f.vx += cursorVel.x * WIND_STRENGTH * k;
      f.vy += cursorVel.y * WIND_STRENGTH * k;
      // ...and get blown away from its path
      if (d > 0.001) {
        f.vx += (dx / d) * cursorSpeed * WIND_PUSH * k;
        f.vy += (dy / d) * cursorSpeed * WIND_PUSH * k;
      }
      const v = Math.hypot(f.vx, f.vy);
      if (v > WIND_MAX_SPEED) {
        f.vx *= WIND_MAX_SPEED / v;
        f.vy *= WIND_MAX_SPEED / v;
      }
    }
  }
  const drag = Math.exp(-WIND_DRAG * dt);
  f.vx *= drag;
  f.vy *= drag;
}

function drawStar(c: CanvasRenderingContext2D, x: number, y: number, size: number, rot: number): void {
  // 4-pointed "twinkle" star
  const inner = size * 0.28;
  c.beginPath();
  for (let i = 0; i < 8; i++) {
    const r = i % 2 === 0 ? size : inner;
    const a = rot + (i * Math.PI) / 4;
    c.lineTo(x + Math.cos(a) * r, y + Math.sin(a) * r);
  }
  c.closePath();
  c.fill();
}

function frame(time: number): void {
  rafId = requestAnimationFrame(frame);
  if (!ctx) {
    return;
  }
  // Clamp dt so a backgrounded tab doesn't make everything teleport on return
  const dt = Math.min((time - lastTime) / 1000, 0.05);
  lastTime = time;
  const t = time / 1000;

  ctx.clearRect(0, 0, width, height);

  // Snow. Slightly blue-tinted so it stays visible on white backgrounds.
  ctx.fillStyle = 'rgb(205, 222, 255)';
  ctx.strokeStyle = 'rgba(120, 150, 210, 0.35)';
  ctx.lineWidth = 0.5;
  updateCursorVelocity(dt);
  updateStorm(dt, t);
  const fraction = activeFraction();
  const fallBoost = 1 + STORM_FALL_BOOST * storm.intensity;
  const swayBoost = 1 + STORM_SWAY_BOOST * storm.intensity;
  // Gusty sideways wind, only felt during a storm
  const gust = storm.windDir * STORM_WIND * storm.intensity * (0.6 + 0.4 * Math.sin(t * 0.9) * Math.sin(t * 0.23 + 1));
  for (const f of flakes) {
    if (f.parked) {
      if (f.rank >= fraction) {
        continue;
      }
      // Storm is picking up: bring this one in from the top
      Object.assign(f, makeFlake(false), { rank: f.rank, parked: false });
    }
    const sway = Math.sin(t * f.swayFreq + f.swayPhase) * f.swayAmp * swayBoost;
    applyWind(f, f.x + sway, dt);
    // Small flakes are lighter, so the storm wind carries them more
    f.x += (f.vx + gust * (1.5 / Math.sqrt(f.r))) * dt;
    f.y += (f.speed * fallBoost + f.vy) * dt;
    if (f.y - f.r > height) {
      // Reroll the rank so which flakes get parked when the storm calms down is random
      Object.assign(f, makeFlake(false));
      if (f.rank >= fraction) {
        f.parked = true;
        continue;
      }
    }
    // Flakes blown off the sides come back on the other side
    const margin = f.swayAmp * swayBoost + f.r;
    if (f.x < -margin) {
      f.x += width + 2 * margin;
    } else if (f.x > width + margin) {
      f.x -= width + 2 * margin;
    }
    const x = f.x + sway;
    ctx.globalAlpha = f.alpha;
    ctx.beginPath();
    ctx.arc(x, f.y, f.r, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
  }

  // Sparkles
  spawnSparkles();
  let alive = 0;
  for (const s of sparkles) {
    s.life -= s.decay * dt;
    if (s.life <= 0) {
      continue;
    }
    s.vx *= 1 - 2 * dt; // drag
    s.vy = s.vy * (1 - 2 * dt) + 60 * dt; // drag + a bit of gravity
    s.x += s.vx * dt;
    s.y += s.vy * dt;
    s.rot += s.spin * dt;
    ctx.globalAlpha = s.life;
    ctx.fillStyle = `hsl(${s.hue}, 100%, 60%)`;
    drawStar(ctx, s.x, s.y, s.size * (0.4 + 0.6 * s.life), s.rot);
    sparkles[alive++] = s;
  }
  sparkles.length = alive;
  ctx.globalAlpha = 1;
}

onMounted(() => {
  ctx = canvasRef.value?.getContext('2d') ?? null;
  resize();
  window.addEventListener('resize', resize);
  window.addEventListener('keydown', onKeyDown);
  window.addEventListener('pointermove', onPointerMove, { passive: true });
  document.documentElement.addEventListener('pointerleave', onPointerLeave);
  lastTime = performance.now();
  rafId = requestAnimationFrame(frame);
});

onUnmounted(() => {
  cancelAnimationFrame(rafId);
  window.removeEventListener('resize', resize);
  window.removeEventListener('keydown', onKeyDown);
  window.removeEventListener('pointermove', onPointerMove);
  document.documentElement.removeEventListener('pointerleave', onPointerLeave);
});
</script>

<style scoped>
.festive-overlay {
  position: fixed;
  inset: 0;
  width: 100vw;
  height: 100vh;
  pointer-events: none;
  z-index: 100000;
}
</style>
