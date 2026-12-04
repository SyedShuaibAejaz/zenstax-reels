// Renders the transparent headline + end-card frames for the day's plan at 24 fps into <dir>/ov. node overlay3d.mjs <dir>
import { createRequire } from "node:module"; import fs from "node:fs"; import path from "node:path";
const require = createRequire(import.meta.url); let pw; try { pw = require("playwright"); } catch { pw = createRequire(process.cwd() + "/")("playwright"); }
const dir = process.argv[2], here = path.dirname(new URL(import.meta.url).pathname), plan = JSON.parse(fs.readFileSync(path.join(dir, "plan.json")));
const web = path.join(dir, "web"); fs.mkdirSync(path.join(web, "fonts"), { recursive: true }); fs.mkdirSync(path.join(dir, "ov"), { recursive: true });
fs.copyFileSync(path.join(here, "assets/overlay.html"), path.join(web, "overlay.html"));
for (const f of fs.readdirSync(path.join(here, "assets/fonts"))) fs.copyFileSync(path.join(here, "assets/fonts", f), path.join(web, "fonts", f));
let html = fs.readFileSync(path.join(web, "overlay.html"), "utf8").replace(/Comment “[A-Z]+”/, `Comment “${plan.keyword || "SMART"}”`);
fs.writeFileSync(path.join(web, "overlay.html"), html); fs.writeFileSync(path.join(web, "plan.js"), "window.PLAN = " + JSON.stringify(plan) + ";");
const b = await pw.chromium.launch(); const p = await b.newPage({ viewport: { width: 1080, height: 1920 } });
await p.goto("file://" + path.join(web, "overlay.html")); await p.evaluate(() => document.fonts.ready);
const N = Math.round(plan.length * 24);
for (let f = 0; f < N; f++) { await p.evaluate((t) => window.setTime(t), f / 24); await p.screenshot({ path: path.join(dir, "ov", String(f).padStart(5, "0") + ".png"), omitBackground: true }); }
await b.close(); console.log("overlay frames", N);
