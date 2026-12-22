# Deploying the site (Cloudflare Pages, free)

The site is static (`web/dist`), so hosting costs nothing. No server, database or API key is needed.
Routing uses `#/` URLs, so no redirect rules are required either.

## Option A: connect the GitHub repo (recommended, redeploys on every push)

1. Sign in at dash.cloudflare.com (free account) and open **Workers & Pages**.
2. **Create** > **Pages** > **Connect to Git**, then authorise GitHub and pick `AgentScope`.
   Cloudflare can build private repositories, so the repo can stay private until launch.
3. Build settings:
   - Framework preset: **None**
   - Root directory: `web`
   - Build command: `npm run build`
   - Build output directory: `dist`
4. Under **Environment variables** add `NODE_VERSION` = `22`.
5. **Save and Deploy**. You get a free `https://<project>.pages.dev` address within a minute or two.

## Option B: one-off upload from your machine

```bash
cd web
npm ci && npm run build
npx wrangler login
npx wrangler pages deploy dist --project-name agentscope
```

## After the first deploy

1. Open the `.pages.dev` URL and check the Leaderboard, Arena and a Run page.
2. Add an absolute social image so link previews work. In `web/index.html` add inside `<head>`:
   ```html
   <meta property="og:image" content="https://<your-project>.pages.dev/og.png" />
   <meta property="og:url" content="https://<your-project>.pages.dev/" />
   ```
   Social sites ignore relative image URLs. Push, and Pages redeploys.
3. Put the live URL in the README and the repo's About box.
4. Updating results: run a benchmark, `agentscope bench-export --benchmark <name>`, commit
   `web/public/data`, push. Pages rebuilds automatically.

## Custom domain (optional, not free)

A `.pages.dev` address is free forever. A custom domain costs the domain registration only;
Pages itself stays free.

## Before making the repository public

- Check history for secrets (`gitleaks` already runs in CI) and that `.env` was never committed.
- Review `data/` is ignored and no personal paths or addresses are in committed files.
- Confirm dataset licences in the Methodology page are accurate.
