import React, { useEffect, useState } from "react";
import { AbsoluteFill, continueRender, delayRender, Easing, Img, interpolate, staticFile, useCurrentFrame } from "remotion";
import { ARCHIVO_B64, INTER_TIGHT_B64, MONO_B64, SERIF_B64, SERIF_ITALIC_B64 } from "./fonts.generated";

// ── design system: black & white editorial, colour only on stickers ─────────
const PAPER = "#ECEAE5";
const INK = "#111111";
const SOFT = "rgba(17,17,17,0.68)";
const MINT = "#6EE7B7";
const SKY = "#7CC4FF";
const LILAC = "#B9A6FF";
const PINK = "#FF8FC7";
const STICKERS = [MINT, SKY, LILAC, PINK];

const DISPLAY = "Archivo X"; // huge numerals
const SERIF = "Instrument Serif"; // headlines
const SANS = "Inter Tight"; // body copy
const MONO = "JB Mono"; // labels

if (typeof document !== "undefined" && !document.getElementById("ed-fonts")) {
  const st = document.createElement("style");
  st.id = "ed-fonts";
  st.textContent = `
@font-face{font-family:"${DISPLAY}";src:url(data:font/woff2;base64,${ARCHIVO_B64}) format("woff2");font-weight:100 900;font-stretch:62% 125%;font-display:block}
@font-face{font-family:"${SERIF}";src:url(data:font/woff2;base64,${SERIF_B64}) format("woff2");font-style:normal;font-display:block}
@font-face{font-family:"${SERIF}";src:url(data:font/woff2;base64,${SERIF_ITALIC_B64}) format("woff2");font-style:italic;font-display:block}
@font-face{font-family:"${SANS}";src:url(data:font/woff2;base64,${INTER_TIGHT_B64}) format("woff2");font-weight:100 900;font-display:block}
@font-face{font-family:"${MONO}";src:url(data:font/woff2;base64,${MONO_B64}) format("woff2");font-weight:100 800;font-display:block}
.lite img{filter:none!important}`;
  document.head.appendChild(st);
}
const useFonts = () => {
  const [h] = useState(() => delayRender("fonts", { timeoutInMilliseconds: 60000 }));
  useEffect(() => {
    Promise.all([
      document.fonts.load(`900 100px "${DISPLAY}"`),
      document.fonts.load(`400 100px "${SERIF}"`),
      document.fonts.load(`italic 400 100px "${SERIF}"`),
      document.fonts.load(`500 30px "${SANS}"`),
      document.fonts.load(`500 20px "${MONO}"`),
    ])
      .catch(() => undefined)
      .then(() => continueRender(h));
  }, [h]);
};

const OUT = Easing.bezier(0.16, 1, 0.3, 1);
const p = (f: number, a: number, b: number, e: (t: number) => number = (t) => t) =>
  interpolate(f, [a, b], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: e });

// ── timeline: six pages, each slides in over the last like a magazine stack ─
// Page lengths are set by reading time (≥1.5× the time to read each page).
const DUR = [78, 90, 150, 150, 96, 96]; // 2.6s · 3.0s · 5.0s · 5.0s · 3.2s · 3.2s = 22s
const PAGES = DUR.map((_, i) => DUR.slice(0, i).reduce((a, b) => a + b, 0));
export const TOTAL = DUR.reduce((a, b) => a + b, 0);

// Every page change is a different, motivated camera move (at = the cut). Transition speeds are fixed;
// only the reading holds grew.
type Kind = "hole" | "whip" | "scroll" | "photo" | "flip";
const KINDS: [Kind, number, number][] = [
  ["hole", 15, 12], // dive through the hole of the middle "0" of 400
  ["whip", 8, 8], // whip pan across the spread
  ["scroll", 11, 11], // tilt down: the list keeps going
  ["photo", 11, 13], // into the plank photo, out of the stretch photo
  ["flip", 11, 13], // 3D page turn
];
const TR = KINDS.map(([kind, before, after], i) => ({ kind, at: PAGES[i + 1], a: PAGES[i + 1] - before, b: PAGES[i + 1] + after }));
// content clock offset per page, so pages that arrive "already printed" are fully in
const OFF = [9, 9, 9, 52, 28, 34];
const HOLE = { x: 551, y: 664 }; // counter of the middle 0 (measured)
const PLANK_C = { x: 957, y: 500 };
const HAM_C = { x: 710, y: 699 };
const EIO = Easing.bezier(0.65, 0, 0.35, 1);
const EI = Easing.bezier(0.6, 0, 1, 0.5);
const TABLE = "#C9C4BA"; // what you see between pages during pans

// ── primitives ───────────────────────────────────────────────────────────────
const Mask: React.FC<{ t: number; delay?: number; children: React.ReactNode; style?: React.CSSProperties }> = ({
  t,
  delay = 0,
  children,
  style,
}) => {
  const a = p(t, delay, delay + 14, OUT);
  return (
    <div style={{ overflow: "hidden", paddingBottom: "0.08em", ...style }}>
      <div style={{ transform: `translateY(${(1 - a) * 105}%)` }}>{children}</div>
    </div>
  );
};

const Fade: React.FC<{ t: number; delay?: number; children: React.ReactNode; style?: React.CSSProperties }> = ({
  t,
  delay = 0,
  children,
  style,
}) => {
  const a = p(t, delay, delay + 12, OUT);
  return <div style={{ opacity: a, transform: `translateY(${(1 - a) * 16}px)`, ...style }}>{children}</div>;
};

const Sticker: React.FC<{ t: number; delay?: number; color: string; children: React.ReactNode; rot?: number; size?: number; style?: React.CSSProperties }> = ({
  t,
  delay = 0,
  color,
  children,
  rot = -3,
  size = 22,
  style,
}) => {
  const a = p(t, delay, delay + 9, OUT);
  return (
    <div
      style={{
        display: "inline-block",
        background: color,
        color: INK,
        fontFamily: MONO,
        fontWeight: 700,
        fontSize: size,
        letterSpacing: "0.12em",
        padding: `${size * 0.42}px ${size * 0.8}px`,
        borderRadius: 999,
        boxShadow: "0 6px 14px rgba(0,0,0,0.12)",
        opacity: a,
        transform: `rotate(${rot + (1 - a) * -6}deg) scale(${1.25 - 0.25 * a})`,
        whiteSpace: "nowrap",
        ...style,
      }}
    >
      {children}
    </div>
  );
};

// A photo element "placed" on the page: white sticker border + soft paper shadow, gentle float.
const Cutout: React.FC<{ src: string; t: number; delay?: number; x: number; y: number; w: number; rot?: number; f: number; z?: number; drift?: number }> = ({
  src,
  t,
  delay = 0,
  x,
  y,
  w,
  rot = 0,
  f,
  z,
  drift,
}) => {
  const a = p(t, delay, delay + 13, OUT);
  // cutouts sit on a layer above the paper: they float and drift a little faster than the page
  const float = Math.sin((f + delay * 7) / 38) * 5 + (drift ?? -Math.max(0, t) * 0.35);
  return (
    <Img
      src={staticFile(`cut/${src}_bw.png`)}
      style={{
        position: "absolute",
        left: x,
        top: y + (1 - a) * 46 + float,
        width: w,
        zIndex: z,
        opacity: a,
        transform: `rotate(${rot + (1 - a) * 4}deg) scale(${1.06 - 0.06 * a})`,
        filter:
          "drop-shadow(0 0 1.5px #fff) drop-shadow(0 0 1.5px #fff) drop-shadow(0 0 2px #fff) drop-shadow(0 18px 22px rgba(0,0,0,0.22))",
      }}
    />
  );
};

const PageNo: React.FC<{ n: number; t: number }> = ({ n, t }) => (
  <Fade t={t} delay={6} style={{ position: "absolute", left: 84, top: 1436, fontFamily: MONO, fontSize: 22, letterSpacing: "0.24em", color: SOFT }}>
    {`0${n} / 06`}
  </Fade>
);

// ── pages ────────────────────────────────────────────────────────────────────
const Hook: React.FC<{ t: number; f: number }> = ({ t, f }) => {
  // frame 0 is fully composed (thumbnail + hook): every element is already "in"
  const tt = t + 40;
  return (
    <>
      <Mask t={tt} style={{ position: "absolute", left: 84, top: 300 }}>
        <div style={{ fontFamily: SERIF, fontStyle: "italic", fontSize: 112, color: INK, lineHeight: 1 }}>how to burn</div>
      </Mask>
      {/* the athlete stands BEHIND the numerals: legs above, hands below (cover-style depth) */}
      <Cutout src="handstand" t={tt} x={600} y={300} w={300} rot={2} f={f} drift={-Math.max(0, f) * 0.6} />
      <div
        style={{
          position: "absolute",
          left: 0,
          right: 0,
          top: 470,
          textAlign: "center",
          fontFamily: DISPLAY,
          fontWeight: 900,
          fontStretch: "125%",
          fontSize: 400,
          letterSpacing: "-0.05em",
          lineHeight: 1,
          color: INK,
          transform: `translateY(${Math.max(0, f) * 0.18}px)`,
        }}
      >
        400
      </div>
      <Mask t={tt} style={{ position: "absolute", left: 84, top: 950 }}>
        <div style={{ fontFamily: SERIF, fontSize: 150, color: INK, lineHeight: 1, letterSpacing: "-0.01em" }}>calories,</div>
      </Mask>
      <Mask t={tt} style={{ position: "absolute", left: 84, top: 1090 }}>
        <div style={{ fontFamily: SERIF, fontStyle: "italic", fontSize: 150, color: INK, lineHeight: 1, letterSpacing: "-0.01em" }}>at home.</div>
      </Mask>
      <Fade t={tt} style={{ position: "absolute", left: 88, top: 1268, width: 560, fontFamily: SANS, fontWeight: 450, fontSize: 31, lineHeight: 1.35, color: SOFT }}>
        No gym. No equipment. One mat, 45 minutes and the 8 moves on the next pages.
      </Fade>
      <Sticker t={tt} color={MINT} rot={-6} style={{ position: "absolute", left: 96, top: 486 }}>
        ≈400 KCAL*
      </Sticker>
      <Sticker t={tt} color={SKY} rot={4} style={{ position: "absolute", left: 700, top: 1300 }}>
        45 MIN
      </Sticker>
      <PageNo n={1} t={tt} />
    </>
  );
};

const RULES: [string, string, string, string][] = [
  ["45s", "WORK", "all-out effort, clean form", MINT],
  ["15s", "REST", "breathe, shake it out", SKY],
  ["×5", "ROUNDS", "8 moves = 1 round", PINK],
];
const Rules: React.FC<{ t: number; f: number }> = ({ t, f }) => (
  <>
    <Fade t={t} style={{ position: "absolute", left: 84, top: 270, fontFamily: MONO, fontSize: 24, letterSpacing: "0.26em", color: SOFT }}>
      THE FORMAT
    </Fade>
    <Mask t={t} delay={2} style={{ position: "absolute", left: 84, top: 310 }}>
      <div style={{ fontFamily: SERIF, fontStyle: "italic", fontSize: 132, color: INK, lineHeight: 1 }}>the rules.</div>
    </Mask>
    {RULES.map(([big, tag, line, col], i) => (
      <div key={i} style={{ position: "absolute", left: 84, top: 500 + i * 225, display: "flex", alignItems: "center", gap: 34 }}>
        <Mask t={t} delay={6 + i * 4}>
          <div style={{ fontFamily: DISPLAY, fontWeight: 900, fontStretch: "125%", fontSize: 170, letterSpacing: "-0.04em", color: INK, lineHeight: 1, width: 390 }}>{big}</div>
        </Mask>
        <div>
          <Sticker t={t} delay={10 + i * 4} color={col} rot={-2}>
            {tag}
          </Sticker>
          <Fade t={t} delay={12 + i * 4} style={{ fontFamily: SANS, fontWeight: 450, fontSize: 30, color: SOFT, marginTop: 14 }}>
            {line}
          </Fade>
        </div>
      </div>
    ))}
    <Cutout src="bottle" t={t} delay={16} x={820} y={1100} w={96} rot={4} f={f} />
    <Cutout src="sneakers" t={t} delay={19} x={560} y={1250} w={250} rot={-7} f={f} />
    <Fade t={t} delay={22} style={{ position: "absolute", left: 88, top: 1290, width: 430, fontFamily: SANS, fontWeight: 450, fontSize: 28, lineHeight: 1.35, color: SOFT }}>
      +5 min easy warm-up first. Keep water close.
    </Fade>
    <PageNo n={2} t={t} />
  </>
);

type MoveRow = [string, string, string];
const PAGE_A: MoveRow[] = [
  ["Jumping jacks", "Light on your feet, arms all the way up.", "FULL BODY · CARDIO"],
  ["High knees", "Knees to hip height, quick arms.", "CORE · CARDIO"],
  ["Squat jumps", "Sit back, explode up, land soft.", "QUADS · GLUTES"],
  ["Skater jumps", "Side to side, stick every landing.", "GLUTES · BALANCE"],
];
const PAGE_B: MoveRow[] = [
  ["Push-ups", "Body in one line. Knees down is fine.", "CHEST · ARMS · CORE"],
  ["Mountain climbers", "Hips level, drive the knees fast.", "CORE · CARDIO"],
  ["Plank jacks", "Core tight, jump the feet wide and back.", "CORE · SHOULDERS"],
  ["Burpees", "Chest down, jump up, reach high.", "FULL BODY"],
];

const Moves: React.FC<{ t: number; f: number; rows: MoveRow[]; first: number; title: string; page: number; dur: number; children?: React.ReactNode }> = ({
  t,
  rows,
  first,
  title,
  page,
  dur,
  children,
}) => (
  <>
    <Fade t={t} style={{ position: "absolute", left: 84, top: 270, fontFamily: MONO, fontSize: 24, letterSpacing: "0.26em", color: SOFT }}>
      {`MOVES 0${first}—0${first + 3}`}
    </Fade>
    <Mask t={t} delay={2} style={{ position: "absolute", left: 84, top: 310 }}>
      <div style={{ fontFamily: SERIF, fontStyle: "italic", fontSize: 124, color: INK, lineHeight: 1 }}>{title}</div>
    </Mask>
    {children}
    {/* reading guide: a soft highlight glides row to row while people read */}
    {(() => {
      const start = 34;
      const step = Math.max(18, (dur - start - 10) / rows.length);
      const pos = Math.min(rows.length - 1, Math.max(0, (t - start) / step));
      const k = Math.floor(pos);
      const frac = pos - k;
      const glide = k < rows.length - 1 ? Easing.bezier(0.65, 0, 0.35, 1)(Math.min(1, Math.max(0, (frac - 0.78) / 0.22))) : 0;
      const y = 490 + (k + glide) * 228;
      const col = STICKERS[(first - 1 + Math.round(k + glide)) % 4];
      const a = p(t, start - 4, start + 6, OUT);
      return (
        <div
          style={{
            position: "absolute",
            left: 60,
            right: 60,
            top: y + 8,
            height: 204,
            borderRadius: 18,
            background: col,
            opacity: 0.2 * a,
          }}
        />
      );
    })()}
    {rows.map(([name, tip, tags], i) => {
      const n = first + i;
      const d = 7 + i * 5;
      return (
        <div key={i} style={{ position: "absolute", left: 84, right: 84, top: 490 + i * 228, borderTop: `1.5px solid rgba(17,17,17,${0.16 * p(t, d, d + 10)})`, paddingTop: 22 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 22 }}>
            <Sticker t={t} delay={d} color={STICKERS[(n - 1) % 4]} rot={-4} size={22}>{`0${n}`}</Sticker>
            <Mask t={t} delay={d + 1}>
              <div style={{ fontFamily: SERIF, fontSize: 84, color: INK, lineHeight: 1 }}>{name}</div>
            </Mask>
          </div>
          <Fade t={t} delay={d + 5} style={{ fontFamily: SANS, fontWeight: 450, fontSize: 31, color: SOFT, marginTop: 12, marginLeft: 4, width: 640 }}>
            {tip}
          </Fade>
          <Fade t={t} delay={d + 7} style={{ display: "flex", gap: 22, marginTop: 10, marginLeft: 4, fontFamily: MONO, fontSize: 20, letterSpacing: "0.2em", color: SOFT }}>
            <span>{tags}</span>
            <span style={{ color: INK }}>≈50 KCAL</span>
          </Fade>
        </div>
      );
    })}
    <PageNo n={page} t={t} />
  </>
);

const Cool: React.FC<{ t: number; f: number }> = ({ t, f }) => (
  <>
    <Fade t={t} style={{ position: "absolute", left: 84, top: 270, fontFamily: MONO, fontSize: 24, letterSpacing: "0.26em", color: SOFT }}>
      COOL-DOWN · 5 MIN
    </Fade>
    <Mask t={t} delay={2} style={{ position: "absolute", left: 84, top: 310 }}>
      <div style={{ fontFamily: SERIF, fontStyle: "italic", fontSize: 132, color: INK, lineHeight: 1 }}>then stretch.</div>
    </Mask>
    <Cutout src="hamstring" t={t} delay={6} x={430} y={500} w={560} rot={-2} f={f} />
    <Sticker t={t} delay={12} color={MINT} rot={-5} style={{ position: "absolute", left: 470, top: 880 }}>
      HAMSTRING REACH · 30S
    </Sticker>
    <Cutout src="childpose" t={t} delay={10} x={70} y={900} w={470} rot={2} f={f} />
    <Sticker t={t} delay={16} color={LILAC} rot={3} style={{ position: "absolute", left: 96, top: 1390 }}>
      CHILD'S POSE · 30S
    </Sticker>
    <Cutout src="forwardfold" t={t} delay={14} x={560} y={950} w={420} rot={-1} f={f} />
    <Sticker t={t} delay={20} color={PINK} rot={-3} style={{ position: "absolute", left: 600, top: 1420 }}>
      FORWARD FOLD · 30S
    </Sticker>
    <Fade t={t} delay={8} style={{ position: "absolute", left: 88, top: 520, width: 320, fontFamily: SANS, fontWeight: 450, fontSize: 29, lineHeight: 1.35, color: SOFT }}>
      Slow breaths. Hold each stretch, both sides. Your body adapts while you rest.
    </Fade>
    <PageNo n={5} t={t} />
  </>
);

const End: React.FC<{ t: number; f: number }> = ({ t, f }) => (
  <>
    <Mask t={t} style={{ position: "absolute", left: 84, top: 380 }}>
      <div style={{ fontFamily: SERIF, fontStyle: "italic", fontSize: 210, color: INK, lineHeight: 1 }}>save this.</div>
    </Mask>
    <Mask t={t} delay={4} style={{ position: "absolute", left: 84, top: 640 }}>
      <div style={{ fontFamily: DISPLAY, fontWeight: 900, fontStretch: "125%", fontSize: 130, letterSpacing: "-0.04em", color: INK, lineHeight: 1 }}>≈400 KCAL</div>
    </Mask>
    <div style={{ position: "absolute", left: 84, top: 810, display: "flex", gap: 16 }}>
      <Sticker t={t} delay={8} color={MINT} rot={-3}>45 MIN</Sticker>
      <Sticker t={t} delay={10} color={SKY} rot={2}>8 MOVES</Sticker>
      <Sticker t={t} delay={12} color={PINK} rot={-2}>5 ROUNDS</Sticker>
    </div>
    <Fade t={t} delay={10} style={{ position: "absolute", left: 88, top: 930, width: 600, fontFamily: SANS, fontWeight: 450, fontSize: 31, lineHeight: 1.35, color: SOFT }}>
      Do it 3× a week. Rest days count too. Send it to the friend who says they have no time.
    </Fade>
    <Cutout src="roller" t={t} delay={6} x={800} y={940} w={120} rot={6} f={f} />
    <Fade t={t} delay={14} style={{ position: "absolute", left: 88, top: 1380, width: 760, fontFamily: MONO, fontSize: 19, letterSpacing: "0.08em", lineHeight: 1.5, color: SOFT }}>
      *estimate for ~75 kg at high effort. Your burn will vary with body size and intensity.
    </Fade>
  </>
);

// ── film ─────────────────────────────────────────────────────────────────────
export const Editorial: React.FC = () => {
  useFonts();
  const f = useCurrentFrame();

  const renderPage = (i: number, t: number) => {
    switch (i) {
      case 0:
        return <Hook t={t} f={f} />;
      case 1:
        return <Rules t={t} f={f} />;
      case 2:
        return (
          <Moves t={t} f={f} rows={PAGE_A} first={1} title="legs & lungs." page={3} dur={DUR[2]}>
            <Cutout src="sneakers" t={t} delay={24} x={770} y={300} w={230} rot={-9} f={f} drift={Math.max(0, t) * 0.25} />
          </Moves>
        );
      case 3:
        return (
          <Moves t={t} f={f} rows={PAGE_B} first={5} title="full body." page={4} dur={DUR[3]}>
            <Cutout src="plank" t={t} delay={26} x={812} y={262} w={290} rot={3} f={f} drift={Math.max(0, t) * 0.25} />
          </Moves>
        );
      case 4:
        return <Cool t={t} f={f} />;
      default:
        return <End t={t} f={f} />;
    }
  };

  // window light: soft diagonal shadows drifting across the paper (the reference's light)
  const shade = (k: number) => (
    <div
      key={k}
      style={{
        position: "absolute",
        left: -600 + k * 520 + ((f * 0.6) % 520),
        top: -400,
        width: 160,
        height: 2900,
        background: "rgba(40,36,30,0.07)",
        transform: "rotate(28deg)",
        filter: "blur(38px)",
      }}
    />
  );

  // base camera inside each page: never fully still, and each move leads into its exit
  const camera = (i: number, L: number): React.CSSProperties => {
    switch (i) {
      case 0:
        return { transform: `scale(${1 + 0.06 * L})`, transformOrigin: `${HOLE.x}px ${HOLE.y}px` };
      case 1:
        return { transform: `translateX(${40 - 80 * L}px) scale(1.03)` };
      case 2:
        return { transform: `translateY(${-24 * L}px)` };
      case 3:
        return { transform: `scale(${1 + 0.07 * L})`, transformOrigin: `${PLANK_C.x}px ${PLANK_C.y}px` };
      case 4:
        return { transform: `scale(${1.08 - 0.08 * L})`, transformOrigin: `${HAM_C.x}px ${HAM_C.y}px` };
      default:
        return { transform: `scale(${1 + 0.05 * L}) rotate(${-0.8 * L}deg)`, transformOrigin: "50% 45%" };
    }
  };

  // motion blur amount for the pans (pixels per frame of travel → blur)
  let blurX = 0;
  let blurY = 0;
  TR.forEach((tr) => {
    if (f < tr.a || f > tr.b) return;
    const v = Math.abs(p(f + 0.5, tr.a, tr.b, EIO) - p(f - 0.5, tr.a, tr.b, EIO));
    if (tr.kind === "whip") blurX = Math.min(48, v * 1180 * 0.11);
    if (tr.kind === "scroll") blurY = Math.min(48, v * 1960 * 0.11);
  });

  const pages = PAGES.map((start, i) => {
    const vis0 = i === 0 ? 0 : TR[i - 1].a;
    const vis1 = i === PAGES.length - 1 ? TOTAL : TR[i].b;
    if (f < vis0 || f > vis1) return null;
    const L = p(f, vis0, vis1);
    let outer: React.CSSProperties = {};
    let z = i;
    let shadeTop = 0;
    let blur = 0;
    let useMB = false;
    let hidden = false;
    let heavy = false; // big zooms: drop per-cutout shadow filters (hidden by motion blur anyway)

    // leaving this page
    const ex = TR[i];
    if (ex && f >= ex.a) {
      switch (ex.kind) {
        case "hole": {
          const u = p(f, ex.a, ex.at + 1, EI);
          outer = { transform: `scale(${Math.pow(30, u)})`, transformOrigin: `${HOLE.x}px ${HOLE.y}px` };
          heavy = Math.pow(30, u) > 1.6;
          blur = 7 * u * u;
          hidden = f > ex.at + 1;
          break;
        }
        case "whip": {
          const e = p(f, ex.a, ex.b, EIO);
          outer = { transform: `translateX(${-1180 * e}px) rotate(${-1.2 * Math.sin(Math.PI * e)}deg)` };
          useMB = true;
          break;
        }
        case "scroll": {
          const e = p(f, ex.a, ex.b, EIO);
          outer = { transform: `translateY(${-1960 * e}px)` };
          useMB = true;
          break;
        }
        case "photo": {
          const u = p(f, ex.a, ex.at, EI);
          outer = { transform: `scale(${Math.pow(10, u)})`, transformOrigin: `${PLANK_C.x}px ${PLANK_C.y}px` };
          heavy = Math.pow(10, u) > 1.6;
          blur = 9 * u * u;
          hidden = f > ex.at;
          break;
        }
        case "flip": {
          const e = p(f, ex.a, ex.b, EIO);
          outer = {
            transform: `perspective(2600px) rotateY(${-112 * e}deg)`,
            transformOrigin: "0% 50%",
            backfaceVisibility: "hidden",
          };
          shadeTop = 0.45 * Math.sin(Math.PI * Math.min(1, e * 1.1));
          z = 20; // the turning page stays on top of the next one
          break;
        }
      }
    }
    // arriving on this page
    const en = TR[i - 1];
    if (en && f <= en.b) {
      switch (en.kind) {
        case "hole": {
          if (f < en.at - 1) hidden = true;
          const v = p(f, en.at - 1, en.b, OUT);
          outer = { transform: `scale(${1.22 - 0.22 * v})`, transformOrigin: `${HOLE.x}px ${HOLE.y}px`, opacity: p(f, en.at - 1, en.at + 3) };
          blur = (1 - v) * 10;
          z = 30;
          break;
        }
        case "whip": {
          const e = p(f, en.a, en.b, EIO);
          outer = { transform: `translateX(${1180 * (1 - e)}px) rotate(${1.2 * Math.sin(Math.PI * e)}deg)` };
          useMB = true;
          break;
        }
        case "scroll": {
          const e = p(f, en.a, en.b, EIO);
          outer = { transform: `translateY(${1960 * (1 - e)}px)` };
          useMB = true;
          break;
        }
        case "photo": {
          if (f < en.at) hidden = true;
          const v = p(f, en.at, en.b, OUT);
          outer = { transform: `scale(${Math.pow(10, 1 - v)})`, transformOrigin: `${HAM_C.x}px ${HAM_C.y}px` };
          heavy = Math.pow(10, 1 - v) > 1.6;
          blur = 9 * (1 - v) * (1 - v);
          z = 30;
          break;
        }
        case "flip": {
          const e = p(f, en.a, en.b, EIO);
          outer = { transform: `scale(${0.95 + 0.05 * e})` };
          shadeTop = 0.32 * (1 - e);
          break;
        }
      }
    }
    if (hidden) return null;
    return (
      <AbsoluteFill
        key={i}
        className={heavy ? "lite" : undefined}
        style={{
          backgroundColor: PAPER,
          overflow: "hidden",
          zIndex: z,
          boxShadow: "0 0 60px rgba(0,0,0,0.28)",
          filter: useMB && (blurX > 0.5 || blurY > 0.5) ? "url(#mb)" : blur > 0.3 ? `blur(${blur}px)` : undefined,
          ...outer,
        }}
      >
        {[0, 1, 2, 3, 4].map(shade)}
        <AbsoluteFill style={camera(i, L)}>{renderPage(i, f - start + OFF[i])}</AbsoluteFill>
        {shadeTop > 0.005 && <AbsoluteFill style={{ background: `linear-gradient(90deg, rgba(0,0,0,${shadeTop * 0.6}) 0%, rgba(0,0,0,${shadeTop}) 100%)` }} />}
      </AbsoluteFill>
    );
  });

  return (
    <AbsoluteFill style={{ backgroundColor: TABLE }}>
      <svg width={0} height={0} style={{ position: "absolute" }}>
        <filter id="mb" x="-10%" y="-10%" width="120%" height="120%">
          <feGaussianBlur stdDeviation={`${blurX} ${blurY}`} />
        </filter>
      </svg>
      {pages}
      {/* fixed masthead */}
      <div style={{ position: "absolute", top: 196, left: 84, right: 84, display: "flex", justifyContent: "space-between", alignItems: "center", zIndex: 100 }}>
        <span style={{ fontFamily: MONO, fontSize: 22, letterSpacing: "0.3em", color: INK }}>HOME SERIES</span>
        <span style={{ fontFamily: MONO, fontSize: 22, letterSpacing: "0.3em", color: SOFT }}>VOL. 03</span>
      </div>
      <AbsoluteFill style={{ background: "radial-gradient(ellipse 95% 85% at 50% 45%, rgba(0,0,0,0) 60%, rgba(40,34,26,0.16) 100%)", zIndex: 101 }} />
      <AbsoluteFill style={{ mixBlendMode: "multiply", opacity: 0.16, zIndex: 102 }}>
        <Img src={staticFile(`grain${f % 8}.png`)} style={{ width: 1080, height: 1920 }} />
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
