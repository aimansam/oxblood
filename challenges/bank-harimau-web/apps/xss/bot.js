const puppeteer = require('puppeteer');

const APP_URL = process.env.APP_URL || 'http://localhost:3000';

let browser = null;

async function getBrowser() {
    if (!browser || !browser.connected) {
        browser = await puppeteer.launch({
            headless: 'new',
            args: [
                '--no-sandbox',
                '--disable-setuid-sandbox',
                '--disable-dev-shm-usage',
                '--disable-gpu'
            ],
            executablePath: '/usr/bin/chromium'
        });
    }
    return browser;
}

async function visitPost(postId, adminToken) {
    const b = await getBrowser();
    const page = await b.newPage();

    try {
        await page.setCookie({
            name: 'admin_session',
            value: adminToken,
            url: APP_URL,
            path: '/',
            httpOnly: false
        });

        await page.goto(`${APP_URL}/post/${postId}`, {
            waitUntil: 'networkidle2',
            timeout: 10000
        });

        await new Promise(r => setTimeout(r, 3000));
    } finally {
        await page.close();
    }
}

module.exports = { visitPost };
