#!/usr/bin/env node
// The page around the game on the smallest phones: nothing is wider than the
// screen, the page can be magnified with two fingers in 2D, and two fingers
// are never taken for a tap or a drag in the game.
//
// Needs only the served page, not a running game: the Worker is replaced by a
// stand-in. Usage: node tests/integration/test_small_screen_page.js [URL]

"use strict";

const { BASE, launch } = require("./roamBrowser");

function fail(message) {
    process.stderr.write(`FAIL: ${message}\n`);
    process.exit(1);
}

(async () => {
    const browser = await launch();
    for (const width of [320, 360, 390]) {
        const context = await browser.newContext({
            viewport: { width, height: 640 }, hasTouch: true, isMobile: true, deviceScaleFactor: 2,
        });
        await context.addInitScript(() => {
            window.Worker = class extends EventTarget {
                postMessage() {}
                terminate() {}
            };
        });
        const page = await context.newPage();
        await page.goto(`${BASE}/play`);
        const seen = await page.evaluate(() => ({
            page: document.documentElement.scrollWidth,
            screen: document.documentElement.clientWidth,
            outside: [...document.querySelectorAll("#controls .btn")].filter((b) => {
                const r = b.getBoundingClientRect();
                return r.left < 0 || r.right > document.documentElement.clientWidth || r.width < 48 || r.height < 48;
            }).length,
        }));
        if (seen.page > seen.screen) fail(`${width} px: the page is ${seen.page} px wide`);
        if (seen.outside) fail(`${width} px: ${seen.outside} button(s) cut off or smaller than 48 px`);

        // A tap does reach the game, so "no clicks" below means something.
        const clicks = () => page.evaluate(() => 
            // Input reaches the game through a shared ring buffer (send() in the page).
            /* global sabData */
            new TextDecoder().decode(sabData.slice()).split(/"mouse_(?:down|up)"/).length - 1);
        await page.touchscreen.tap(150, 200);
        await page.waitForTimeout(200);
        const tapped = await clicks();
        if (tapped < 2) fail(`${width} px: a tap sent ${tapped} mouse event(s) to the game, expected 2`);

        // A real two-finger spread over the game, sent through the browser's input.
        const touch = await context.newCDPSession(page);
        const fingers = (type, points) => touch.send("Input.dispatchTouchEvent",
            { type, touchPoints: points.map(([x, y], id) => ({ x, y, id })) });
        await fingers("touchStart", [[140, 150]]);
        await fingers("touchStart", [[140, 150], [180, 150]]);
        for (let step = 1; step <= 12; step++) {
            await fingers("touchMove", [[140 - step * 8, 150], [180 + step * 8, 150]]);
            await page.waitForTimeout(16);
        }
        await fingers("touchEnd", []);
        await page.waitForTimeout(600);
        const after = { scale: await page.evaluate(() => window.visualViewport.scale), clicks: await clicks() - tapped };
        if (after.scale <= 1.2) fail(`${width} px: two fingers did not magnify the page (scale ${after.scale})`);
        if (after.clicks) fail(`${width} px: the game was sent ${after.clicks} mouse event(s) by a pinch`);
        console.log(`ok ${width} px: fits, magnifies to ${after.scale.toFixed(2)}, no stray clicks`);
        await context.close();
    }
    await browser.close();
})().catch((error) => fail(error.stack));
