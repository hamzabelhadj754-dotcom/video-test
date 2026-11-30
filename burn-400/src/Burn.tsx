import React, { useEffect, useState } from "react";
import { AbsoluteFill, continueRender, delayRender, Easing, Img, interpolate, staticFile, useCurrentFrame } from "remotion";
import { INTER_TIGHT_B64, MONO_B64, PLAYFAIR_ITALIC_B64 } from "./fonts.generated";

// ── tokens ───────────────────────────────────────────────────────────────────
const BG = "#090909"; // black
const INK = "#F2F2F0"; // white
const LIGHT = "#FFFFFF"; // the light: ring, spark, hero glow
const SILVER = "#A9B0B6"; // quiet secondary: labels
// Accents sit on top of black & white: one colour per move (cycles mint → sky → lilac → pink).
const ACCENTS = ["#6EE7B7", "#7CC4FF", "#B9A6FF", "#FF8FC7"];
const colorOf = (i: number) => ACCENTS[i % ACCENTS.length];
const rgba = (hex: string, a: number) => {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
};
const MUTED = "#8A8A88";
const DISPLAY = "Playfair Italic";
const SANS = "Inter Tight";
const MONO = "JB Mono";

if (typeof document !== "undefined" && !document.getElementById("b4-fonts")) {
  const st = document.createElement("style");
  st.id = "b4-fonts";
  st.textContent = `
@font-face{font-family:"${DISPLAY}";src:url(data:font/woff2;base64,${PLAYFAIR_ITALIC_B64}) format("woff2");font-style:italic;font-weight:400 900;font-display:block}
@font-face{font-family:"${SANS}";src:url(data:font/woff2;base64,${INTER_TIGHT_B64}) format("woff2");font-weight:100 900;font-display:block}
@font-face{font-family:"${MONO}";src:url(data:font/woff2;base64,${MONO_B64}) format("woff2");font-weight:100 800;font-display:block}`;
  document.head.appendChild(st);
}
const useFonts = () => {
  const [h] = useState(() => delayRender("fonts", { timeoutInMilliseconds: 60000 }));
  useEffect(() => {
    Promise.all([
      document.fonts.load(`italic 800 100px "${DISPLAY}"`),
      document.fonts.load(`500 40px "${SANS}"`),
      document.fonts.load(`500 20px "${MONO}"`),
    ])
      .catch(() => undefined)
      .then(() => continueRender(h));
  }, [h]);
};

const OUT = Easing.bezier(0.16, 1, 0.3, 1);
const IN = Easing.bezier(0.55, 0, 0.9, 0.4);
const p = (f: number, a: number, b: number, e: (t: number) => number = (t) => t) =>
  interpolate(f, [a, b], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: e });

// ── content (estimates kept honest) ──────────────────────────────────────────
const MOVES: [string, string][] = [
  ["Jumping jacks", "light on your feet"],
  ["Squat jumps", "sit back, land soft"],
  ["Push-ups", "knees down is fine"],
  ["Mountain climbers", "hips level, drive fast"],
  ["Burpees", "chest down, jump up"],
  ["Skater jumps", "side to side, stick it"],
  ["High knees", "knees to hip height"],
  ["Plank jacks", "core tight, feet wide"],
];

// ── timeline (30 fps, 15 s) ──────────────────────────────────────────────────
const EX0 = 54; // first move
const EXD = 36; // 1.2 s per move
const SUM = EX0 + EXD * MOVES.length; // 342: the save-this list
export const TOTAL = 450;

const C = { x: 540, y: 900, r: 440 }; // the burn ring

// kcal climbs 50 per move, ticking in as each move lands
const kcalAt = (f: number) => {
  let k = 0;
  for (let i = 0; i < MOVES.length; i++) k += 50 * p(f, EX0 + i * EXD + 6, EX0 + i * EXD + 18, OUT);
  return k;
};

// ── pieces ───────────────────────────────────────────────────────────────────
// Letters rise out of a blur, one after another (the reference reveal).
const BlurRise: React.FC<{ children: string; t: number; out?: number; style: React.CSSProperties; stagger?: number; dur?: number }> = ({
  children: text,
  t,
  out,
  style,
  stagger = 0.9,
  dur = 11,
}) => (
  <div style={{ display: "flex", justifyContent: "center", whiteSpace: "pre", ...style }}>
    {text.split("").map((ch, i) => {
      const a = p(t, i * stagger, i * stagger + dur, OUT);
      const o = out === undefined ? 0 : p(t, out + i * stagger * 0.35, out + i * stagger * 0.35 + 7, IN);
      return (
        <span
          key={i}
          style={{
            display: "inline-block",
            opacity: a * (1 - o),
            transform: `translateY(${(1 - a) * 0.35 - o * 0.3}em)`,
            filter: `blur(${(1 - a) * 14 + o * 12}px)`,
          }}
        >
          {ch}
        </span>
      );
    })}
  </div>
);

const Line: React.FC<{ t: number; out?: number; style: React.CSSProperties; children: React.ReactNode; delay?: number }> = ({
  t,
  out,
  style,
  children,
  delay = 0,
}) => {
  const a = p(t, delay, delay + 10, OUT);
  const o = out === undefined ? 0 : p(t, out, out + 7, IN);
  return (
    <div
      style={{
        textAlign: "center",
        opacity: a * (1 - o),
        transform: `translateY(${(1 - a) * 18 - o * 22}px)`,
        filter: `blur(${(1 - a) * 8 + o * 10}px)`,
        ...style,
      }}
    >
      {children}
    </div>
  );
};

const Spark: React.FC<{ x: number; y: number; s: number; rot: number; glow?: number; color: string }> = ({ x, y, s, rot, glow = 1, color }) => {
  const d = `M0,${-s} Q0,0 ${s},0 Q0,0 0,${s} Q0,0 ${-s},0 Q0,0 0,${-s} Z`;
  return (
    <g transform={`translate(${x} ${y}) rotate(${rot})`}>
      <path d={d} fill={color} opacity={0.75 * glow} filter="url(#sparkGlow)" transform="scale(2)" />
      <path d={d} fill={LIGHT} />
    </g>
  );
};

// One coloured segment per move: the finished ring shows what each move contributed.
const SEG = 1 / MOVES.length;
const segFill = (f: number, i: number) => p(f, EX0 + i * EXD + 6, EX0 + i * EXD + 18, OUT);

const Ring: React.FC<{ f: number; kcal: number }> = ({ f, kcal }) => {
  const done = kcal / 400;
  const a = -Math.PI / 2 + done * Math.PI * 2;
  const hx = C.x + C.r * Math.cos(a);
  const hy = C.y + C.r * Math.sin(a);
  const circ = 2 * Math.PI * C.r;
  const gap = 5; // px between segments
  const flash = p(f, SUM - 2, SUM + 4, OUT) * (1 - p(f, SUM + 4, SUM + 26, IN));
  let head = 0;
  for (let i = 0; i < MOVES.length; i++) if (segFill(f, i) > 0) head = i;
  return (
    <svg width={1080} height={1920} style={{ position: "absolute", inset: 0 }}>
      <defs>
        <filter id="sparkGlow" x="-200%" y="-200%" width="500%" height="500%">
          <feGaussianBlur stdDeviation={9} />
        </filter>
        <filter id="arcGlow" x="-20%" y="-20%" width="140%" height="140%">
          <feGaussianBlur stdDeviation={10 + flash * 14} />
        </filter>
      </defs>
      <circle cx={C.x} cy={C.y} r={C.r} fill="none" stroke={INK} strokeOpacity={0.09} strokeWidth={2} />
      {MOVES.map((_, i) => {
        const fill = segFill(f, i);
        if (fill <= 0.001) return null;
        const len = Math.max(0, circ * SEG * fill - gap);
        const rot = -90 + i * SEG * 360 + (gap / 2 / circ) * 360;
        const col = colorOf(i);
        return (
          <g key={i} transform={`rotate(${rot} ${C.x} ${C.y})`}>
            <circle cx={C.x} cy={C.y} r={C.r} fill="none" stroke={col} strokeOpacity={0.45 + flash * 0.4} strokeWidth={7 + flash * 6} strokeDasharray={`${len} ${circ}`} filter="url(#arcGlow)" />
            <circle cx={C.x} cy={C.y} r={C.r} fill="none" stroke={col} strokeWidth={3.5} strokeLinecap="round" strokeDasharray={`${len} ${circ}`} />
          </g>
        );
      })}
      <Spark x={hx} y={hy} s={17 + 3 * Math.sin(f / 4)} rot={f * 2.2} glow={1 + flash} color={done > 0.001 ? colorOf(head) : LIGHT} />
    </svg>
  );
};

const Counter: React.FC<{ kcal: number; a: number }> = ({ kcal, a }) => (
  <div style={{ position: "absolute", left: 0, right: 0, top: 1384, display: "flex", justifyContent: "center", alignItems: "baseline", gap: 14, opacity: a }}>
    <span style={{ fontFamily: MONO, fontWeight: 700, fontSize: 46, color: INK, letterSpacing: "0.04em" }}>
      {String(Math.round(kcal)).padStart(3, "0")}
    </span>
    <span style={{ fontFamily: MONO, fontWeight: 500, fontSize: 26, color: MUTED, letterSpacing: "0.2em" }}>/ 400 KCAL</span>
  </div>
);

const fitSize = (s: string) => Math.min(140, 760 / (s.length * 0.5)); // stays inside the ring

// ── scenes ───────────────────────────────────────────────────────────────────
const Hook: React.FC<{ f: number }> = ({ f }) => {
  const out = 44;
  return (
    <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", paddingBottom: 1920 - C.y * 2 }}>
      {/* frame 0 is fully composed: it is the thumbnail and the hook */}
      <Line t={f + 99} out={out + 99} style={{ fontFamily: SANS, fontWeight: 500, fontSize: 46, color: INK, opacity: 0.9, letterSpacing: "0.01em" }}>
        how to burn
      </Line>
      <BlurRise
        t={f + 99}
        out={out + 2 + 99}
        style={{
          fontFamily: DISPLAY,
          fontStyle: "italic",
          fontWeight: 800,
          fontSize: 138,
          color: LIGHT,
          lineHeight: 1.08,
          margin: "6px 0 14px",
          textShadow: `0 0 ${34 + 10 * Math.sin(f / 6)}px rgba(255,255,255,0.42)`,
        }}
      >
        400 calories
      </BlurRise>
      <Line t={f + 99} out={out + 4 + 99} style={{ fontFamily: SANS, fontWeight: 400, fontSize: 36, color: MUTED, letterSpacing: "0.02em" }}>
        at home · 45 min · no equipment
      </Line>
    </AbsoluteFill>
  );
};

const Move: React.FC<{ i: number; t: number }> = ({ i, t }) => {
  const [name, cue] = MOVES[i];
  const out = 24; // everything gone by t≈34, before the next move arrives at t=36
  return (
    <AbsoluteFill style={{ justifyContent: "center", alignItems: "center", paddingBottom: 1920 - C.y * 2 }}>
      <Line t={t} out={out} style={{ fontFamily: MONO, fontWeight: 600, fontSize: 28, letterSpacing: "0.24em", marginBottom: 10 }}>
        <span style={{ color: colorOf(i) }}>{`0${i + 1}`}</span>
        <span style={{ color: MUTED }}>{" / 08 · 45 SEC"}</span>
      </Line>
      <BlurRise
        t={t - 2}
        out={out + 1}
        style={{
          fontFamily: DISPLAY,
          fontStyle: "italic",
          fontWeight: 800,
          fontSize: fitSize(name),
          color: INK,
          lineHeight: 1.12,
          textShadow: `0 0 34px ${rgba(colorOf(i), 0.35)}`,
        }}
      >
        {name}
      </BlurRise>
      <Line t={t} out={out + 2} delay={8} style={{ fontFamily: SANS, fontWeight: 400, fontSize: 38, color: MUTED, marginTop: 8 }}>
        {cue}
      </Line>
    </AbsoluteFill>
  );
};

const Summary: React.FC<{ u: number }> = ({ u }) => {
  const rowH = 74;
  const top = 610;
  return (
    <AbsoluteFill>
      <div style={{ position: "absolute", left: 0, right: 0, top: 388 }}>
        <Line t={u} style={{ fontFamily: MONO, fontWeight: 600, fontSize: 26, letterSpacing: "0.26em", color: SILVER }}>
          THE ≈400 KCAL HOME CIRCUIT
        </Line>
        <BlurRise
          t={u - 3}
          style={{ fontFamily: DISPLAY, fontStyle: "italic", fontWeight: 800, fontSize: 104, color: INK, lineHeight: 1.15, textShadow: "0 0 30px rgba(255,255,255,0.25)" }}
        >
          save this.
        </BlurRise>
      </div>
      {MOVES.map(([name], k) => {
        const a = p(u, 8 + k * 2.4, 20 + k * 2.4, OUT);
        return (
          <div
            key={k}
            style={{
              position: "absolute",
              left: 150,
              right: 176,
              top: top + k * rowH,
              height: rowH,
              display: "flex",
              alignItems: "center",
              borderTop: `1px solid rgba(237,235,230,${0.1 * a})`,
              opacity: a,
              transform: `translateY(${(1 - a) * 16}px)`,
              filter: `blur(${(1 - a) * 8}px)`,
            }}
          >
            <span style={{ fontFamily: MONO, fontWeight: 600, fontSize: 24, color: colorOf(k), width: 72, letterSpacing: "0.1em" }}>{`0${k + 1}`}</span>
            <span style={{ fontFamily: DISPLAY, fontStyle: "italic", fontWeight: 600, fontSize: 50, color: INK, flex: 1 }}>{name}</span>
            <span style={{ fontFamily: MONO, fontWeight: 500, fontSize: 24, color: MUTED, letterSpacing: "0.1em" }}>45s</span>
          </div>
        );
      })}
      <div style={{ position: "absolute", left: 0, right: 0, top: top + MOVES.length * rowH + 22 }}>
        <Line t={u} delay={30} style={{ fontFamily: SANS, fontWeight: 500, fontSize: 32, color: INK, opacity: 0.85 }}>
          45s on · 15s off · 5 rounds · +5 min warm-up
        </Line>
        <Line t={u} delay={36} style={{ fontFamily: SANS, fontWeight: 400, fontSize: 23, color: MUTED, marginTop: 14 }}>
          *estimate for ~75 kg at high effort. yours will vary.
        </Line>
      </div>
    </AbsoluteFill>
  );
};

// ── film ─────────────────────────────────────────────────────────────────────
export const Burn: React.FC = () => {
  useFonts();
  const f = useCurrentFrame();
  const kcal = kcalAt(f);
  const s = f - SUM;
  const ringOut = p(f, SUM, SUM + 18, OUT); // the ring opens out past the frame to make room for the list
  const tick = Array.from({ length: MOVES.length }).reduce<number>(
    (m, _, i) => Math.max(m, p(f, EX0 + i * EXD + 6, EX0 + i * EXD + 9) * (1 - p(f, EX0 + i * EXD + 9, EX0 + i * EXD + 24))),
    0,
  );
  const idx = Math.min(MOVES.length - 1, Math.max(0, Math.floor((f - EX0) / EXD)));
  const inMoves = f >= EX0 - 4 && f < SUM;
  const pool = inMoves ? colorOf(idx) : "#FFFFFF"; // light pool takes the current move's colour

  return (
    <AbsoluteFill style={{ backgroundColor: BG }}>
      {/* ember light that breathes and flares as each move lands */}
      <AbsoluteFill
        style={{
          background: `radial-gradient(circle at ${C.x}px ${C.y}px, ${rgba(pool, 0.09 + 0.06 * tick)} 0%, ${rgba(pool, 0.025)} 32%, rgba(9,9,9,0) 62%)`,
        }}
      />
      {/* far layer: ghost numeral */}
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          top: 430 - f * 0.12,
          textAlign: "center",
          fontFamily: DISPLAY,
          fontStyle: "italic",
          fontWeight: 900,
          fontSize: 760,
          lineHeight: 1,
          color: "transparent",
          WebkitTextStroke: `1.5px rgba(237,235,230,${0.06 * (1 - 0.7 * ringOut)})`,
        }}
      >
        400
      </div>
      <AbsoluteFill style={{ transform: `scale(${1 + 0.75 * ringOut})`, transformOrigin: `${C.x}px ${C.y}px`, opacity: 1 - 0.82 * ringOut }}>
        <Ring f={f} kcal={kcal} />
      </AbsoluteFill>
      {/* near layer: out-of-focus numeral of the current move drifting past the lens */}
      {inMoves && (
        <div
          style={{
            position: "absolute",
            left: -80,
            top: 1180 - ((f - EX0) % EXD) * 1.6,
            fontFamily: DISPLAY,
            fontStyle: "italic",
            fontWeight: 900,
            fontSize: 640,
            lineHeight: 1,
            color: colorOf(idx),
            opacity: 0.11 * p(f - EX0 - idx * EXD, -2, 8) * (1 - p(f - EX0 - idx * EXD, 28, 36)),
            filter: "blur(16px)",
          }}
        >
          {`0${idx + 1}`}
        </div>
      )}
      {/* content: slow push */}
      <AbsoluteFill style={{ transform: `scale(${1 + 0.02 * Math.sin(f / 70)})`, transformOrigin: `${C.x}px ${C.y}px` }}>
        {f < EX0 + 2 && <Hook f={f} />}
        {MOVES.map((_, i) => {
          const t = f - (EX0 + i * EXD);
          if (t < -4 || t > EXD + 4) return null;
          return <Move key={i} i={i} t={t} />;
        })}
        {s >= 0 && <Summary u={s} />}
      </AbsoluteFill>
      <Counter kcal={kcal} a={1} />
      {/* series label */}
      <div style={{ position: "absolute", top: 244, left: 96, right: 96, display: "flex", justifyContent: "space-between", fontFamily: MONO, fontSize: 24, letterSpacing: "0.3em", color: MUTED }}>
        <span>HOME SERIES</span>
        <span style={{ opacity: 0.7 }}>VOL. 03</span>
      </div>
      <AbsoluteFill style={{ background: "radial-gradient(ellipse 90% 80% at 50% 48%, rgba(0,0,0,0) 55%, rgba(0,0,0,0.6) 100%)" }} />
      <AbsoluteFill style={{ mixBlendMode: "soft-light", opacity: 0.4 }}>
        <Img src={staticFile(`grain${f % 8}.png`)} style={{ width: 1080, height: 1920 }} />
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
