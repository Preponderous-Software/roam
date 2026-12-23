#!/usr/bin/env node
// Integration test: the opt-in 3D view's camera, camera-relative movement and
// 3D picking (Preponderous RFC 0021), driven by simulated keys and pointer
// events in /play?view=3d.
//
//   Movement: for each camera quadrant (turned with E), pressing W must make
//             the player face the grid direction "away from the camera"
//             (read back from the worldview messages).
//   Picking:  the page's raycast at each tile within 3 of the player, at its projected centre
//             returns that tile (or, when hidden, the wall/trunk/rock or
//             higher ground in front of it), and hovering a tile makes the game itself (the
//             2D status line in its frames) name what is on it, which is only
//             possible if the pointed tile reached WorldScreen.
//   Fallback: under CI's software WebGL the "switch to 2D?" prompt appears
//             after 10 slow seconds; it is recorded and dismissed (Keep 3D).
//
// Usage: node tests/integration/test_view3d_controls.js [URL]
// Defaults to http://localhost:8080. ROAM_SHOTS=<dir> saves screenshots.

"use strict";

const path = require("path");
const { chromium } = require("playwright");
const { BASE, waitForStatus, pressKey, waitFor, attachConsole } = require("./roamBrowser");

const SHOTS = process.env.ROAM_SHOTS || "";
const OVERALL_TIMEOUT_MS = 12 * 60 * 1000;
let browser;
async function fail(msg) {
    process.stderr.write(`FAIL: ${msg}\n`);
    if (browser) await browser.close();
    process.exit(1);
}
// Screenshots are evidence, not assertions: a slow software renderer must
// not fail the test by timing one out.
async function shot(page, name) {
    if (!SHOTS) return;
    try { await page.screenshot({ path: path.join(SHOTS, name), timeout: 60000 }); }
    catch (e) { process.stderr.write(`  [screenshot ${name} skipped: ${e.message.split("\n")[0]}]\n`); }
}
setTimeout(() => fail(`timed out after ${OVERALL_TIMEOUT_MS / 60000} minutes`), OVERALL_TIMEOUT_MS).unref();

// Records the 2D frame strings the Worker posts, so the test can read what
// the game itself drew (its status line) without touching the page's code.
function recordFrames() {
    window.__frames = [];
    const NativeWorker = window.Worker;
    window.Worker = class extends NativeWorker {
        constructor(...args) {
            super(...args);
            this.addEventListener("message", (e) => {
                if (typeof e.data === "string") {
                    window.__frames.push(e.data);
                    if (window.__frames.length > 40) window.__frames.shift();
                }
            });
        }
    };
}

// Camera quadrant q (E turns it one step) -> facing after pressing W.
const FACING_AFTER_W = ["up", "left", "down", "right"];

(async () => {
    browser = await chromium.launch({
        headless: true,
        executablePath: process.env.ROAM_CHROMIUM || undefined,
        args: ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"],
    });
    // Low graphics (no shadow maps) and a small viewport: CI renders WebGL in
    // software, and this test is about input, not looks.
    const ctx = await browser.newContext({ viewport: { width: 640, height: 480 } });
    const page = await ctx.newPage();
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    attachConsole(page);
    await page.addInitScript(recordFrames);
    await page.goto(BASE + "/play?view=3d&gfx=low", { waitUntil: "domcontentloaded", timeout: 30000 });
    if (!await waitForStatus(page, "Starting game…", 180000)) await fail("game did not start");
    await page.waitForTimeout(3000);
    await pressKey(page, "Enter", 3, 600);
    await pressKey(page, "ArrowDown", 1, 400);
    await pressKey(page, "Enter", 3, 800);
    if (!await waitFor(page, () => page.evaluate(() => window.__roam3dView && window.__roam3dView.applies >= 3), 90000)) {
        await fail("no worldview reached the 3D scene");
    }

    const step = (msg) => process.stderr.write(`  [step] ${msg}\n`);
    // --- fallback prompt ------------------------------------------------------
    // The page offers 2D only after fps has stayed under 12 for 10 seconds in
    // a row; one reading of 12 or more restarts that window. CI's software
    // WebGL runs anywhere from 2 to 22 fps, so a real run cannot be relied on
    // to stay under 12 for 10 seconds, and a single fps reading after the wait
    // says nothing about the window. So the test sets the fps itself: drawing
    // is paused (the scene then stops writing hooks.fps), and the page's own
    // detector reads the value the test wrote.
    //
    // The hold at 30 starts before the prompt is first read (#651). A slow
    // real run (6 fps on PR #650) can complete the page's 10-second window
    // just before the test takes over; reading the prompt first left a gap in
    // which the detector could still fire on the real rate, and the prompt was
    // then blamed on the 30 fps hold. Once setFps has returned, every later
    // detector tick reads 30, so a prompt seen now was earned by the real
    // rate, and one that appears during the hold was caused by it.
    const promptShown = () => page.evaluate(() => !!document.getElementById("view3d-slow"));
    const setFps = (fps) => page.evaluate((f) => {
        window.__roam3dScene.setRenderingPaused(true);
        window.__roam3dView.fps = f;
    }, fps);
    const realFps = await page.evaluate(() => window.__roam3dView.fps);
    await setFps(30);
    let prompted = await promptShown();
    console.log(`fallback: measured ${realFps} fps; prompt ${prompted ? "already shown" : "not shown yet"}`);
    if (!prompted) {
        step("fallback: holding fps at 30 for 12 s (must not prompt)");
        await page.waitForTimeout(12000);
        if (await promptShown()) await fail("3D at 30 fps offered the 2D view");
        step("fallback: holding fps at 5 (must prompt within ~10 s)");
        await setFps(5);
        prompted = await waitFor(page, promptShown, 20000, 500);
        console.log(`fallback: prompt ${prompted ? "shown" : "not shown"} within 20 s at 5 fps`);
        if (!prompted) await fail("slow 3D (5 fps for 20 s) did not offer the 2D view");
    }
    if (prompted) {
        await shot(page, "view3d-slow-prompt.png");
        // A DOM click, not page.click: under a starved software renderer
        // Playwright's actionability waits can time out.
        await page.evaluate(() => [...document.querySelectorAll("#view3d-slow button")]
            .find(b => b.textContent === "Keep 3D").click());
        if (await page.evaluate(() => !!document.getElementById("view3d-slow"))) await fail("Keep 3D did not close the prompt");
    }

    // Rendering is covered by test_view3d_flag.js; from here on the test is
    // about input, so drawing is paused to keep CI's software renderer from
    // starving the page (camera, picking and messages keep working).
    await page.evaluate(() => window.__roam3dScene.setRenderingPaused(true));

    // --- camera-relative movement -------------------------------------------
    for (let q = 0; q < 4; q++) {
        step(`quadrant ${q}: reading camera`);
        const cam = await page.evaluate(() => window.__roam3dScene.getCamera());
        step(`quadrant ${q}: camera ${JSON.stringify(cam)}; pressing W`);
        if (cam.quadrant !== q) await fail(`camera quadrant ${cam.quadrant}, expected ${q}`);
        await page.keyboard.down("w");
        await page.waitForTimeout(250);
        await page.keyboard.up("w");
        const facing = await waitFor(page, () => page.evaluate(want => {
            const s = window.__roam3dView.snapshot;
            return s && s.player.direction === want ? s.player.direction : null;
        }, FACING_AFTER_W[q]), 45000, 500);
        const now = await page.evaluate(() => window.__roam3dView.snapshot.player);
        console.log(`quadrant ${q}: W -> facing ${now.direction} (expected ${FACING_AFTER_W[q]}), tile ${JSON.stringify(now)}`);
        if (!facing) await fail(`quadrant ${q}: W made the player face ${now.direction}, expected ${FACING_AFTER_W[q]}`);
        if (q === 1) await shot(page, "view3d-quadrant1.png");
        await page.keyboard.press("e");  // next quadrant (consumed by the page)
        await page.waitForTimeout(600);
    }
    const back = await page.evaluate(() => window.__roam3dScene.getCamera().quadrant);
    if (back !== 0) await fail(`four E presses should return to quadrant 0, got ${back}`);

    // --- canopy fade (#652) ---------------------------------------------------
    // Only canopy within 3 tiles of the player is faded. The scene's lists come
    // from the quads it draws; the expected ones from the snapshot. The starting
    // terrain is unseeded and often has no leaves near the player, so the
    // snapshot is applied with the player moved under the nearest canopy. The
    // game's own messages are not applied meanwhile, so the frames drawn next
    // show the fade.
    step("canopy fade");
    const canopy = await page.evaluate(() => {
        const scene = window.__roam3dScene, s = window.__roam3dView.snapshot, G = s.gridSize, P = s.player;
        const at = p => [p.room[0] * G + p.x, p.room[1] * G + p.y];
        const far = (a, b) => Math.max(Math.abs(a[0] - b[0]), Math.abs(a[1] - b[1]));
        const leaves = [];
        for (const r of s.rooms) if (r.z === 0) r.tiles.forEach((stack, i) => {
            const names = stack.map(k => s.classes[k]);
            if (!names.includes("Leaves") || names.includes("OakWood") || names.includes("JungleWood")) return;
            const x = i % G, y = Math.floor(i / G);
            leaves.push({ room: [r.x, r.y, r.z], x, y });
        });
        if (!leaves.length) return null;
        leaves.sort((p, q) => far(at(p), at(P)) - far(at(q), at(P)));
        const player = Object.assign({}, P, leaves[0]);
        window.__apply = scene.apply;
        scene.apply = () => {};
        window.__apply(Object.assign({}, s, { player }));
        const want = { solid: [], faded: [] };
        for (const p of leaves) want[far(at(p), at(player)) <= 3 ? "faded" : "solid"].push(at(p));
        const got = scene.getCanopy();
        const key = o => ["solid", "faded"].map(k => o[k].map(t => t.join(":")).sort().join(" ")).join("|");
        scene.setRenderingPaused(false);
        return { same: key(got) === key(want), wantSolid: want.solid.length, wantFaded: want.faded.length,
                 gotSolid: got.solid.length, gotFaded: got.faded.length, frames: window.__roam3dView.frames };
    });
    console.log(`canopy: ${canopy ? JSON.stringify(canopy) : "no leaves in the rooms in view; not checked"}`);
    if (canopy) {
        if (!canopy.same || !canopy.gotFaded) await fail(`the faded canopy is not the canopy within 3 tiles: ${JSON.stringify(canopy)}`);
        const drawn = await waitFor(page, () => page.evaluate(n => window.__roam3dView.frames > n, canopy.frames), 60000, 250);
        if (!drawn) await fail("no frame was drawn with part of the canopy faded");
        await shot(page, "view3d-canopy-fade.png");
        const glError = await page.evaluate(() => {
            const c = document.getElementById("world3d"), gl = c.getContext("webgl2") || c.getContext("webgl");
            window.__roam3dScene.setRenderingPaused(true);
            window.__roam3dScene.apply = window.__apply;
            window.__roam3dScene.apply(window.__roam3dView.snapshot);
            return gl.getError();
        });
        if (glError) await fail(`WebGL error ${glError} after drawing the faded canopy`);
        console.log("canopy: drawn part solid, part faded, without WebGL errors");
    }

    // --- resync on an unknown class (#652) ------------------------------------
    // Such a delta must not be drawn and must make the page ask once for
    // everything; the game's full answer then restores the view. Messages to
    // the game are read back from the input ring buffer.
    step("resync on an unknown class");
    const resync = await page.evaluate(() => {
        const s = window.__roam3dView.snapshot;
        const room = Object.assign({}, s.rooms[0], { x: 999, tiles: [[9999]] });
        const bad = Object.assign({}, s, { full: false, rooms: [room], dropped: [] });
        const from = Atomics.load(sabMeta, 0);
        onWorldView(bad);
        onWorldView(bad);
        const bytes = [];
        for (let i = from; i < Atomics.load(sabMeta, 0); i++) bytes.push(sabData[i % SAB_RING_SIZE]);
        const sent = new TextDecoder().decode(new Uint8Array(bytes));
        return { asked: sent.split("worldview_resync").length - 1, stored: [..._view3d.rooms.values()].some(r => r.x === 999) };
    });
    if (resync.asked !== 1 || resync.stored) await fail(`a delta with an unknown class: ${JSON.stringify(resync)}`);
    if (!await waitFor(page, () => page.evaluate(() => !_view3d.resyncAsked && _view3d.rooms.size > 0 &&
        window.__roam3dView.snapshot.rooms.length === _view3d.rooms.size), 45000, 500)) {
        await fail("the game did not answer the resync with a full view");
    }
    console.log("resync: asked once, bad room not stored, full view restored");

    // --- picking -------------------------------------------------------------
    // For every tile around the player, pick at its projected centre. A tile
    // whose top is visible must pick back to itself; one hidden behind a wall,
    // trunk or rock legitimately picks the occluder, and so does one hidden
    // behind higher ground (#638): the camera looks down from the south, so a
    // hillside rising towards it covers the tile behind it. A hit on a tile
    // with neither fails, so a side face resolved to the tile in front of it
    // on level ground still shows up.
    const NAMES = { Grass: "Grass", WoodFloor: "Wood Floor", Stone: "Stone", OakWood: "Oak Wood",
                    Bed: "Bed", Torch: "Torch", Leaves: "Leaves", Apple: "Apple", CaveFloor: "Cave Floor" };
    const TALL = new Set(["OakWood", "JungleWood", "Stone", "CoalOre", "IronOre", "GoldOre", "Leaves"]);
    // In small batches: each raycast tests every triangle of the rooms in
    // view, and one long evaluate would starve the page under software GL.
    // Rings of tiles around the player, nearest first: radius 3, then out to
    // 8 only if no tile within 3 picked back. tileToClient aims at a tile's
    // ground, and a leaf canopy floats above the ground, so a start deep in a
    // wood can hide every ground tile within 3 (#619 saw 47 of 48 hidden; a
    // later run saw 48 of 48, every one behind an occluder).
    const ring = (lo, hi) => page.evaluate(([lo, hi]) => {
        const s = window.__roam3dView.snapshot, G = s.gridSize, P = s.player;
        const px = P.room[0] * G + P.x, py = P.room[1] * G + P.y, out = [];
        for (let dy = -hi; dy <= hi; dy++) for (let dx = -hi; dx <= hi; dx++) {
            const d = Math.max(Math.abs(dx), Math.abs(dy));
            if (d >= lo && d <= hi) out.push({ x: px + dx, y: py + dy });
        }
        return out;
    }, [lo, hi]);
    const surveyTiles = async (tiles) => {
        const out = [];
        for (let i = 0; i < tiles.length; i += 8) {
            out.push(...await page.evaluate(batch => batch.map(t => {
                const c = window.__roam3dScene.tileToClient(t.x, t.y);
                if (!c) return null;
                const hit = window.__roam3dScene.pick(c.x, c.y);
                return { t, c, hit: hit ? { world: hit.world, entities: hit.entities, ground: hit.ground } : null };
            }).filter(Boolean), tiles.slice(i, i + 8)));
        }
        return out;
    };
    const isMatch = r => r.hit && r.hit.world[0] === r.t.x && r.hit.world[1] === r.t.y;
    const report = (label, survey) => {
        const matches = survey.filter(isMatch);
        const misses = survey.filter(r => !isMatch(r));
        const isTall = r => r.hit.entities.some(e => TALL.has(e));
        const isHigherGround = r => r.hit.ground > r.c.ground;
        const unexplained = misses.filter(r => !(r.hit && (isTall(r) || isHigherGround(r))));
        const occluders = {};
        for (const r of misses) if (r.hit) {
            for (const e of r.hit.entities.filter(e => TALL.has(e))) occluders[e] = (occluders[e] || 0) + 1;
            if (!isTall(r) && isHigherGround(r)) occluders["higher ground"] = (occluders["higher ground"] || 0) + 1;
        }
        console.log(`pick (${label}): ${matches.length}/${survey.length} tiles pick back to themselves; ` +
            `${misses.length - unexplained.length} hidden behind a wall/trunk/rock/canopy/hillside ${JSON.stringify(occluders)}; ` +
            `unexplained: ${JSON.stringify(unexplained.slice(0, 5))}`);
        return { matches, unexplained };
    };
    step("picking survey (within 3 tiles)");
    let res = report("within 3", await surveyTiles(await ring(1, 3)));
    if (res.unexplained.length) await fail(`picks that missed with no occluder: ${JSON.stringify(res.unexplained.slice(0, 5))}`);
    if (res.matches.length < 1) {
        step("picking survey (4 to 8 tiles): nothing within 3 was visible");
        res = report("4 to 8", await surveyTiles(await ring(4, 8)));
        if (res.unexplained.length) await fail(`picks that missed with no occluder: ${JSON.stringify(res.unexplained.slice(0, 5))}`);
    }
    // How many tiles are visible depends on the unseeded starting terrain
    // (#600), so the count is only required to be non-zero; a raycast that
    // disagrees with the scene shows up as an unexplained miss above.
    if (res.matches.length < 1) await fail("no tile within 8 of the player picked back to itself");

    // The game must act on the picked tile: hover visible tiles until the
    // game's own status line (WorldScreen.handleMouseOver -> pointed tile)
    // shows a name that was not on screen before. Candidates: the player's
    // tile ("Player"), tiles with a creature (its class name), then tiles
    // whose first entity has a known name (almost every tile's first entity
    // is Grass, so those rarely differ).
    const onScreen = await page.evaluate(() => [...new Set(window.__frames.flatMap(f => {
        try { return JSON.parse(f).calls.filter(c => c.text).map(c => String(c.text)); } catch (e) { return []; }
    }))]);
    const shown = prefix => onScreen.some(t => t.startsWith(prefix));
    const candidates = await page.evaluate(([names, living]) => {
        const s = window.__roam3dView.snapshot, G = s.gridSize, P = s.player;
        const px = P.room[0] * G + P.x, py = P.room[1] * G + P.y, out = [{ x: px, y: py, d: 0, name: "Player" }];
        for (const r of s.rooms) {
            if (r.z !== P.room[2]) continue;
            r.tiles.forEach((stack, i) => {
                const x = r.x * G + (i % G), y = r.y * G + Math.floor(i / G);
                const d = Math.max(Math.abs(x - px), Math.abs(y - py));
                if (d < 1 || d > 8) return;
                const classes = stack.map(k => s.classes[k]);
                const creature = classes.find(c => living.includes(c));
                if (creature) out.push({ x, y, d, name: creature });
                else if (classes.length && names[classes[0]]) out.push({ x, y, d: d + 100, name: names[classes[0]] });
            });
        }
        return out.sort((a, b) => a.d - b.d);
    }, [NAMES, ["Chicken", "Rabbit", "Deer", "Bear", "Wolf", "Snake"]]);
    // Visibility is checked for every candidate (in batches, as in the
    // survey) before the 12-hover cap: in a wood the nearest candidates are
    // all under the canopy, and capping first left the few visible tiles
    // untried (#631: 2 of 48 visible within 3, no hover attempted).
    step("hovering: finding visible candidates");
    const unshown = candidates.filter(c => !shown(c.name));
    const visible = [];
    for (let i = 0; i < unshown.length; i += 8) {
        visible.push(...await page.evaluate(batch => batch.map(t => {
            const c = window.__roam3dScene.tileToClient(t.x, t.y);
            const hit = c && window.__roam3dScene.pick(c.x, c.y);
            return hit && hit.world[0] === t.x && hit.world[1] === t.y ? { cand: t, at: c } : null;
        }).filter(Boolean), unshown.slice(i, i + 8)));
    }
    console.log(`hover candidates: ${candidates.length}, ${unshown.length} not already on screen, ${visible.length} visible`);
    step("hovering");
    let hovered = null;
    for (const { cand, at } of visible.slice(0, 12)) {
        await page.evaluate(() => { window.__frames.length = 0; });
        await page.mouse.move(at.x, at.y, { steps: 3 });
        const said = await waitFor(page, () => page.evaluate(w =>
            window.__frames.some(f => f.includes(`"text":"${w}`)), cand.name), 10000, 500);
        if (said) { hovered = cand; break; }
        process.stderr.write(`  [hover ${JSON.stringify(cand)}: no status yet (a creature may have moved)]\n`);
    }
    const pointed = await page.evaluate(() => window.__roam3dView.pointed);
    console.log(`hover: ${hovered ? `tile (${hovered.x}, ${hovered.y}) "${hovered.name}"` : "none"}; page sent ${JSON.stringify(pointed)}; ` +
        `game status named it: ${!!hovered}`);
    if (!hovered) await fail("hovering visible tiles in 3D never made the game name what was on them");
    await shot(page, "view3d-hover.png");

    if (errors.length) await fail(`page errors: ${errors.join("; ")}`);
    await browser.close();
    console.log("PASS: camera-relative movement and 3D picking work in ?view=3d");
})().catch(e => fail(e.stack || String(e)));
