// Renders a ZenStax Reel's visuals: node scripts/reels/render.mjs <reel.json> <out.mp4>
// The JSON is { scenes: [{ type, dur(ms), kicker?, title, body?, number?, items?, button? }] }.
// Every frame is set by seeking the paused animations, so the output is exact and repeatable.
import { createRequire } from "node:module";
import { spawn } from "node:child_process";
import { existsSync, readFileSync, writeFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir, cpus } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

// Playwright may be installed globally rather than in the repo, so resolve it the CommonJS way.
const { chromium } = createRequire(import.meta.url)("playwright");
const here = dirname(fileURLToPath(import.meta.url));
const root = join(here, "../..");
// Optional third argument: folder of pre-cut clip frames, laid out as <scene index>/<00001>.jpg.
// Optional fourth argument: folder of flat scene frames (pass 1 of the 3D "space" style), served at /panel/.
const [reelPath, out, clipsDir, panelsDir] = process.argv.slice(2);

const b64 = (p) => readFileSync(join(root, p)).toString("base64");
const fonts = `
@font-face{font-family:Montserrat;font-weight:700;src:url(data:font/ttf;base64,${b64("assets/billing/fonts/Montserrat-Bold.ttf")})}
@font-face{font-family:Montserrat;font-weight:600;src:url(data:font/ttf;base64,${b64("assets/billing/fonts/Montserrat-SemiBold.ttf")})}
@font-face{font-family:Inter;font-weight:400;src:url(data:font/otf;base64,${b64("assets/social/fonts/Inter-Regular.otf")})}
@font-face{font-family:Inter;font-weight:500 600;src:url(data:font/otf;base64,${b64("assets/social/fonts/Inter-Medium.otf")})}`
  // Plus Jakarta Sans (OFL, @fontsource) for the director style.
  + `@font-face{font-family:Grotesk;font-weight:400 600;src:url(data:font/woff2;base64,${b64("assets/social/fonts/space-grotesk-latin-500-normal.woff2")})}`
  + `@font-face{font-family:Grotesk;font-weight:700 900;src:url(data:font/woff2;base64,${b64("assets/social/fonts/space-grotesk-latin-700-normal.woff2")})}`
  + `@font-face{font-family:Mono;font-weight:400 700;src:url(data:font/woff2;base64,${b64("assets/social/fonts/jetbrains-mono-latin-500-normal.woff2")})}`
  + ["500", "700", "800"].map((w) => `@font-face{font-family:Jakarta;font-weight:${w === "500" ? "400 500" : w === "700" ? "600 700" : "800 900"};src:url(data:font/woff2;base64,${b64(`assets/social/fonts/plus-jakarta-sans-latin-${w}-normal.woff2`)})}`).join("");
const reel = JSON.parse(readFileSync(reelPath, "utf8"));
const FPS = +(reel.fps || process.env.REEL_FPS || 30);  // director Reels render at 60
reel.logo = `data:image/png;base64,${b64("public/brand/zenstax-logo.png")}`;
// Baked 3D (scripts/reels/bake3d.sh): director hero scenes play pre-rendered frames from footage/3d/<kind>.mp4 and lay
// sharp HTML text onto the glass using the per-frame corners in <kind>.json. Falls back to live WebGL if a bake is missing.
const bakeDirs = {};
if (reel.style === "director" && !reel.bakeMode && !process.env.REEL_NO_BAKE) {
  reel.baked = {};
  for (const k of new Set(reel.scenes.map((sc) => sc.ui?.kind).filter((k) => ["core", "rack", "shield"].includes(k)))) {
    const mp4 = join(here, "footage/3d", `${k}.mp4`), js = join(here, "footage/3d", `${k}.json`);
    if (!existsSync(mp4) || !existsSync(js)) continue;
    const dir = mkdtempSync(join(tmpdir(), `bake-${k}-`));
    await new Promise((ok, no) => spawn("ffmpeg", ["-loglevel", "error", "-i", mp4, "-q:v", "2", join(dir, "%06d.jpg")]).on("close", (c) => (c ? no(new Error("bake extract")) : ok())));
    const meta = JSON.parse(readFileSync(js, "utf8"));
    reel.baked[k] = { frames: meta.corners.length, corners: meta.corners };
    bakeDirs[k] = dir;
  }
}

const template = reel.style === "film" ? "film.html" : reel.style === "director" ? "director.html" : reel.style === "motion" ? "template.html" : reel.style === "real" ? "real.html" : reel.style === "space3d" ? "space.html" : "ad.html";
const html = readFileSync(join(here, template), "utf8")
  .replace("</style>", `${fonts}</style>`)
  .replace("<script>", `<script>window.REEL=${JSON.stringify(reel)};</script><script>`);

const browser = await chromium.launch(process.env.REEL_CHROME ? { executablePath: process.env.REEL_CHROME } : {}); // REEL_CHROME: use an installed Chrome
// One page per worker. Every page builds the same Reel; frames are a pure function of time, so workers can draw
// different frames in any order (motion3js playbook: parallel browsers, ~3x faster on 4 cores).
async function openPage() {
  const page = await browser.newPage({ viewport: { width: 1080, height: 1920 } });
  // Serve the page and the clip frames from a fake origin, so <img src="/clip/..."> works.
  await page.route("http://reel.local/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/") return route.fulfill({ contentType: "text/html", body: html });
    // three.js (MIT) for the 3D scenes, served from scripts/reels/vendor.
    if (path.startsWith("/bake/")) { const [, , k, f] = path.split("/"); const file = bakeDirs[k] && join(bakeDirs[k], f); if (file && existsSync(file)) return route.fulfill({ contentType: "image/jpeg", body: readFileSync(file) }); }
    if (path.startsWith("/vendor/")) { const f = join(here, path.slice(1)); if (existsSync(f)) return route.fulfill({ contentType: "text/javascript", body: readFileSync(f) }); }
    // Real CRM screens for the "real" style (scripts/reels/screens).
    if (path.startsWith("/shot/")) { const f = join(here, "screens", path.slice(6)); if (existsSync(f)) return route.fulfill({ contentType: "image/png", body: readFileSync(f) }); }
    // Flat scene frames for the 3D "space" style (pass 2 maps them onto panels).
    if (panelsDir && path.startsWith("/panel/")) { const f = join(panelsDir, path.slice(7)); if (existsSync(f)) return route.fulfill({ contentType: "image/jpeg", body: readFileSync(f) }); }
    const file = clipsDir && path.startsWith("/clip/") ? join(clipsDir, path.slice(6)) : null;
    if (file && existsSync(file)) return route.fulfill({ contentType: "image/jpeg", body: readFileSync(file) });
    return route.fulfill({ status: 404, body: "" });
  });
  await page.goto("http://reel.local/", { waitUntil: "load" });
  await page.evaluate(() => document.fonts.ready);
  // ad.html builds after its fonts load and exposes READY; the older template builds straight away.
  const total = await page.evaluate(() => window.READY ?? window.TOTAL);
  return { page, total };
}
const { page, total } = await openPage();

const frames = Math.ceil((total / 1000) * FPS);
// Stills-first QA (director style): text that doesn't fit is caught before any frame is rendered.
const qa = await page.evaluate(() => (window.QA ? window.QA() : []));
if (qa.length) {
  console.error("  QA: " + qa.join(" | "));
  if (process.env.REEL_QA_OUT) writeFileSync(process.env.REEL_QA_OUT, qa.join("\n"));
  if (process.env.REEL_QA_STRICT) { await browser.close(); process.exit(3); }
} else if (reel.style === "director" || reel.style === "film") console.error("  QA: all text fits");
// Stills only (REEL_STILLS="0.5,2,4.25" seconds, REEL_STILLS_DIR=folder): look at chosen moments without a full render.
if (process.env.REEL_STILLS) {
  const { mkdirSync } = await import("node:fs");
  const dir = process.env.REEL_STILLS_DIR || "stills"; mkdirSync(dir, { recursive: true });
  for (const s of process.env.REEL_STILLS.split(",").map(Number)) {
    await page.evaluate((ms) => window.setTime(ms), s * 1000);
    writeFileSync(join(dir, `${s.toFixed(2).padStart(6, "0")}.jpg`), await page.screenshot({ type: "jpeg", quality: 85 }));
  }
  await browser.close();
  console.log(JSON.stringify({ stills: dir, seconds: total / 1000 }));
  process.exit(0);
}
// Sound cues (whooshes on cuts, pops on UI landings) for make.py to mix, director style.
if (process.env.REEL_CUES_OUT) writeFileSync(process.env.REEL_CUES_OUT, JSON.stringify(await page.evaluate(() => (window.CUES ? window.CUES() : []))));

// Motion blur (motion-physics.md, section 7.3): each frame is the average of SUB snapshots taken inside a real camera's
// exposure window (SHUTTER degrees, 180 = cinema standard, trailing: [f - exposure, f]). Fast moves smear along their
// path, anything at rest stays sharp. The old version blended 2 snapshots across the whole frame (360 degrees), which
// left double images on fast moves.
// space.html blurs inside the page (8 sub-frames per frame in WebGL), and pass 1 of the space style is a flat source:
// both render one snapshot per frame here.
const SUB = reel.style === "space3d" || process.env.REEL_FRAMES_OUT ? 1 : Math.max(1, +(process.env.REEL_SUBFRAMES ?? (reel.style === "director" || reel.style === "film" ? 2 : 4)));  // director: 2 snapshots per 60fps frame (=120 samples/s over a 180-degree shutter) is real blur without ghosting; 4 took 40 min
const SHUTTER = +(process.env.REEL_SHUTTER ?? 180);
// Frames go to numbered files, then ffmpeg encodes them: piping JPEGs straight into ffmpeg dropped about 7% of
// frames (the video came out shorter than the voice, and -shortest then cut the CTA line).
const tmp = mkdtempSync(join(tmpdir(), "reel-frames-"));
const exposure = SUB > 1 ? SHUTTER / 360 : 0;
const WORKERS = Math.max(1, Math.min(+(process.env.REEL_WORKERS || 0) || cpus().length || 1, 6));
const pages = [page];
for (let w = 1; w < WORKERS; w++) pages.push((await openPage()).page);
let done = 0;
const corners = [];
await Promise.all(pages.map(async (pg, w) => {
  for (let f = w; f < frames * SUB; f += WORKERS) {
    const frame = Math.floor(f / SUB), s = f % SUB;
    const at = Math.max(0, frame - (exposure * (s + 0.5)) / SUB);  // sub-frame time, in frames
    const t0 = Date.now();
    await pg.evaluate((ms) => window.setTime(ms), (at * 1000) / FPS);
    writeFileSync(join(tmp, `${String(f).padStart(6, "0")}.jpg`), await pg.screenshot({ type: "jpeg", quality: 92 }));
    if (reel.bakeMode && s === SUB - 1) corners[frame] = await pg.evaluate(() => window.__corners || []);
    const took = Date.now() - t0;
    if (took > 6000) console.error(`  slow frame ${f} (${(at / FPS).toFixed(2)}s): ${(took / 1000).toFixed(1)}s, worker ${w}`);
    if (++done % 300 === 0) console.error(`  frame ${done} / ${frames * SUB} (${WORKERS} workers)`);
  }
}));
if (process.env.REEL_FRAMES_OUT) {
  // Pass 1 of the space style: keep the numbered frames (000000.jpg ...) for pass 2, no video.
  const { renameSync } = await import("node:fs");
  renameSync(tmp, process.env.REEL_FRAMES_OUT);
  await browser.close();
  console.log(JSON.stringify({ frames, seconds: total / 1000, dir: process.env.REEL_FRAMES_OUT }));
  process.exit(0);
}
await new Promise((res, rej) => {
  const ff = spawn("ffmpeg", ["-y", "-loglevel", "error", "-framerate", String(FPS * SUB), "-i", join(tmp, "%06d.jpg"),
    ...(SUB > 1 ? ["-vf", `tmix=frames=${SUB},select='eq(mod(n\\,${SUB})\\,${SUB - 1})',setpts=N/${FPS}/TB`, "-r", String(FPS)] : []),
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-maxrate", "9M", "-bufsize", "18M", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out], { stdio: ["ignore", "inherit", "inherit"] });
  ff.on("close", (c) => (c === 0 ? res() : rej(new Error(`ffmpeg exited ${c}`))));
});
rmSync(tmp, { recursive: true, force: true });
if (reel.bakeMode && process.env.REEL_BAKE_JSON) writeFileSync(process.env.REEL_BAKE_JSON, JSON.stringify({ fps: FPS, corners }));
for (const d of Object.values(bakeDirs)) rmSync(d, { recursive: true, force: true });
await browser.close();
console.log(JSON.stringify({ frames, seconds: total / 1000 }));
