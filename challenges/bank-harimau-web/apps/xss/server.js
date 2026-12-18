const express = require('express');
const crypto = require('crypto');
const Database = require('better-sqlite3');
const path = require('path');
const cookieParser = require('cookie-parser');

const app = express();
const db = new Database('/app/data/pinnacle.db');

const FLAG = process.env.USER_FLAG || process.env.FLAG || '';
const ADMIN_TOKEN = crypto.randomBytes(32).toString('hex');

db.exec(`
    CREATE TABLE IF NOT EXISTS posts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT NOT NULL,
        excerpt TEXT NOT NULL,
        content TEXT NOT NULL,
        author TEXT NOT NULL,
        date TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS comments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        post_id INTEGER NOT NULL,
        author TEXT NOT NULL,
        body TEXT NOT NULL,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (post_id) REFERENCES posts(id)
    );
`);

const count = db.prepare('SELECT COUNT(*) as c FROM posts').get();
if (count.c === 0) {
    const insert = db.prepare('INSERT INTO posts (title, excerpt, content, author, date) VALUES (?, ?, ?, ?, ?)');
    insert.run(
        'The Rise of Server-Side Rendering in 2024',
        'SSR is making a comeback with modern frameworks pushing the boundaries of what\'s possible on the server.',
        `<p>Server-side rendering has seen a massive resurgence in the past year. With frameworks like Next.js, Remix, and Astro leading the charge, developers are rethinking how they build web applications.</p>
<p>The key insight? Not everything needs to be a single-page application. By moving rendering back to the server, we get faster initial loads, better SEO, and a simpler mental model for data fetching.</p>
<p>But it's not without tradeoffs. Server costs increase, and developers need to think carefully about caching strategies. The sweet spot seems to be a hybrid approach — server-render the critical path and hydrate interactive components on the client.</p>
<p>What's your take? Drop a comment below and let us know how your team is approaching this.</p>`,
        'Alex Rivera',
        'November 10, 2024'
    );
    insert.run(
        'Docker Best Practices for Production Deployments',
        'Common mistakes teams make when deploying containers to production and how to avoid them.',
        `<p>After helping dozens of teams move to containerized deployments, I've seen the same mistakes come up again and again. Here are the most critical ones to avoid.</p>
<h5>1. Running as Root</h5>
<p>Your containers should never run as root in production. Create a dedicated user in your Dockerfile and use the USER directive. It's a simple change that dramatically reduces your attack surface.</p>
<h5>2. Using :latest Tags</h5>
<p>Pin your image versions. Using :latest means your builds aren't reproducible, and a bad upstream push can break your entire deployment pipeline overnight.</p>
<h5>3. Ignoring Health Checks</h5>
<p>Always define a HEALTHCHECK in your Dockerfile or orchestrator config. Without it, your load balancer might send traffic to containers that have crashed or are stuck in a bad state.</p>
<p>Share your Docker war stories in the comments!</p>`,
        'Jordan Park',
        'November 5, 2024'
    );
    insert.run(
        'Understanding WebSocket Security',
        'WebSockets open persistent connections — make sure you\'re not opening persistent vulnerabilities.',
        `<p>WebSockets are incredibly powerful for real-time applications, but they come with security considerations that many developers overlook.</p>
<h5>Authentication</h5>
<p>Unlike HTTP requests, WebSocket connections don't automatically include cookies or auth headers after the initial handshake. You need to implement your own authentication mechanism, usually during the connection upgrade.</p>
<h5>Input Validation</h5>
<p>Every message received over a WebSocket should be treated as untrusted input. Validate and sanitize everything — message format, content length, and especially any data that will be rendered in the DOM.</p>
<h5>Rate Limiting</h5>
<p>Without rate limiting, a single malicious client can flood your server with messages. Implement per-connection rate limits and consider connection limits per IP.</p>
<p>Have you run into WebSocket security issues? Let us know below.</p>`,
        'Sam Chen',
        'October 28, 2024'
    );
}

app.set('view engine', 'ejs');
app.set('views', path.join(__dirname, 'views'));
app.use(express.static(path.join(__dirname, 'public')));
app.use(express.urlencoded({ extended: false }));
app.use(cookieParser());

app.get('/', (req, res) => {
    const posts = db.prepare('SELECT id, title, excerpt, author, date FROM posts ORDER BY id DESC').all();
    res.render('index', { posts });
});

app.get('/post/:id', (req, res) => {
    const post = db.prepare('SELECT * FROM posts WHERE id = ?').get(req.params.id);
    if (!post) return res.status(404).send('Post not found');
    const comments = db.prepare('SELECT * FROM comments WHERE post_id = ? ORDER BY created_at DESC').all(req.params.id);
    res.render('post', { post, comments });
});

app.post('/post/:id/comment', (req, res) => {
    const { author, body } = req.body;
    if (!author || !body) return res.redirect(`/post/${req.params.id}`);
    db.prepare('INSERT INTO comments (post_id, author, body) VALUES (?, ?, ?)').run(req.params.id, author, body);
    res.redirect(`/post/${req.params.id}`);
});

app.get('/admin', (req, res) => {
    const token = req.cookies.admin_session;
    if (!token || token !== ADMIN_TOKEN) {
        return res.status(403).render('admin', { authed: false, flag: null });
    }
    res.render('admin', { authed: true, flag: FLAG });
});

app.post('/report', (req, res) => {
    const { post_id } = req.body;
    if (!post_id) return res.status(400).json({ error: 'Missing post_id' });

    const { visitPost } = require('./bot');
    visitPost(parseInt(post_id), ADMIN_TOKEN).then(() => {
        res.json({ success: true, message: 'An admin will review this post shortly.' });
    }).catch(() => {
        res.json({ success: true, message: 'Report submitted. An admin will review soon.' });
    });
});

app.get('/about', (req, res) => { res.render('about'); });
app.get('/contact', (req, res) => { res.render('contact'); });

const PORT = process.env.PORT || 3000;
app.listen(PORT, '0.0.0.0', () => {
    console.log(`Pinnacle Press running on port ${PORT}`);
});
