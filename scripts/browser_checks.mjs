import assert from 'node:assert/strict';
import { createServer } from 'node:http';
import { readFile, readdir, stat } from 'node:fs/promises';
import path from 'node:path';

const publicDir = path.resolve(process.argv[2] || 'public');
const { chromium } = await import(process.env.BLOG_PLAYWRIGHT_MODULE || 'playwright');
const mime = {
    '.html': 'text/html; charset=utf-8', '.js': 'text/javascript', '.css': 'text/css',
    '.json': 'application/json', '.png': 'image/png', '.svg': 'image/svg+xml'
};
const server = createServer(async (request, response) => {
    try {
        const pathname = decodeURIComponent(new URL(request.url, 'http://127.0.0.1').pathname);
        let file = path.resolve(publicDir, '.' + pathname);
        if (file !== publicDir && !file.startsWith(publicDir + path.sep)) throw new Error('Outside build');
        if ((await stat(file)).isDirectory()) file = path.join(file, 'index.html');
        const body = await readFile(file);
        response.writeHead(200, { 'Content-Type': mime[path.extname(file)] || 'application/octet-stream' });
        response.end(body);
    } catch {
        response.writeHead(404).end();
    }
});

async function verifySearch(browser, origin) {
    const page = await browser.newPage();
    try {
        await page.clock.install();
        for (const [prefix, query, pendingQuery] of [
            ['', '熵坍缩', '组大小'], ['/en', 'entropy collapse', 'group size']
        ]) {
            const index = origin + prefix + '/index.json';
            await Promise.all([page.waitForResponse(index), page.goto(origin + prefix + '/search/')]);
            const input = page.locator('#searchInput');
            await input.fill(query);
            await page.clock.runFor(200);
            await page.locator('#searchResults a').first().waitFor();
            const result = await page.locator('#searchResults a').first().getAttribute('href');
            const url = new URL(result);
            assert.ok(url.pathname.includes('/posts/'));
            await input.fill(pendingQuery);
            await input.press('Escape');
            await page.clock.runFor(200);
            assert.equal(await page.locator('#searchResults a').count(), 0, `${prefix}: Escape cancels queued search`);

            await page.route(index, route => route.fulfill({ status: 503, body: 'Unavailable' }), { times: 1 });
            await page.goto(origin + prefix + '/search/');
            const status = page.getByRole('status');
            await status.waitFor();
            await page.waitForFunction(() => document.querySelector('#searchInput').disabled);
            assert.equal(await status.textContent(), await page.locator('#searchbox').getAttribute('data-load-error'));
            assert.equal((await page.goto(origin + url.pathname + url.hash)).status(), 200);
            if (url.hash) {
                const id = decodeURIComponent(url.hash.slice(1));
                assert.equal(await page.evaluate(anchor => !!document.getElementById(anchor), id), true);
            }
        }
    } finally {
        await page.close();
    }
}

async function verifyEscapeWhileLoading(browser, origin) {
    const page = await browser.newPage();
    try {
        let releaseIndex;
        const indexReady = new Promise(resolve => { releaseIndex = resolve; });
        const index = origin + '/index.json';
        await page.route(index, async route => {
            await indexReady;
            await route.continue();
        });
        await page.goto(origin + '/search/');
        const input = page.locator('#searchInput');
        await input.fill('熵坍缩');
        await input.press('Escape');
        assert.equal(await input.evaluate(node => document.activeElement === node), false);
        const served = page.waitForResponse(index);
        releaseIndex();
        await served;
        await page.waitForLoadState('networkidle');
        assert.equal(await page.locator('#searchResults a').count(), 0);
        await input.fill('组大小');
        await page.locator('#searchResults a').first().waitFor();
    } finally {
        await page.close();
    }
}

async function verifyReports(browser, origin) {
    const entries = await readdir(path.join(publicDir, 'reports'), { withFileTypes: true });
    const slugs = entries.filter(entry => entry.isDirectory()).map(entry => entry.name).sort();
    assert.ok(slugs.length, 'Expected built report pages');
    const profiles = [{ width: 1440, theme: 'light' }, { width: 390, theme: 'dark' }];
    for (const { width, theme } of profiles) {
        const page = await browser.newPage({
            viewport: { width, height: 900 }, colorScheme: theme, reducedMotion: 'reduce'
        });
        const failures = [];
        page.on('pageerror', error => failures.push(error.message));
        page.on('response', response => {
            if (response.url().startsWith(origin + '/') && response.status() >= 400) {
                failures.push(`${response.status()} ${new URL(response.url()).pathname}`);
            }
        });
        try {
            for (const prefix of ['', '/en']) {
                await page.goto(origin + prefix + '/reports/');
                const urls = await page.locator('main a.entry-link').evaluateAll(nodes => nodes.map(node => new URL(node.href).pathname));
                assert.deepEqual(urls.sort(), slugs.map(slug => `/reports/${slug}/`));
            }
            for (const slug of slugs) {
                const url = origin + `/reports/${slug}/`;
                assert.equal((await page.goto(url + '#sec-exec')).status(), 200);
                assert.equal(await page.locator('html').getAttribute('data-theme'), theme);
                assert.equal(await page.evaluate(() => !!document.querySelector(location.hash)), true);
                const toggle = page.locator('#njx-bar .theme-toggle');
                const nextTheme = theme === 'light' ? 'dark' : 'light';
                await Promise.all([
                    page.waitForResponse(response => response.url() === url && response.request().isNavigationRequest()),
                    toggle.click()
                ]);
                await page.waitForFunction(expected => document.documentElement.dataset.theme === expected, nextTheme);
                assert.equal(await page.locator('html').getAttribute('data-theme'), nextTheme);
                assert.equal(new URL(page.url()).hash, '#sec-exec');
                await page.evaluate(() => localStorage.removeItem('pref-theme'));
            }
            assert.deepEqual(failures, [], `${width}px ${theme}: report console and request errors`);
        } finally {
            await page.close();
        }
    }
    console.log(`OK   both report lists, ${slugs.length} report routes and theme switching across ${profiles.length} browser profiles`);
}

await new Promise(resolve => server.listen(0, '127.0.0.1', resolve));
const origin = `http://127.0.0.1:${server.address().port}`;
let browser;
try {
    browser = await chromium.launch({ executablePath: process.env.BLOG_CHROME_PATH });
    await verifySearch(browser, origin);
    await verifyEscapeWhileLoading(browser, origin);
    console.log('OK   bilingual search results, anchors, Escape and index outage');
    await verifyReports(browser, origin);
} finally {
    await browser?.close();
    await new Promise(resolve => server.close(resolve));
}
