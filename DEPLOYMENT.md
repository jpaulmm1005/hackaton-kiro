# Deployment Guide

Frontend on Vercel, backend on Render, Redis as a managed instance.
Covers tasks 17.1, 17.2 and 17.3.

## 1. Redis (task 17.3)

Two options, both configured the same way from the backend's point of view.

### Option A — Render Redis (recommended)

`backend/render.yaml` already declares it:

```yaml
- type: redis
  name: ai-tutor-redis
  plan: starter
  maxmemoryPolicy: allkeys-lru
```

`REDIS_URL` is injected into the web service automatically, and the instance is
only reachable from inside Render's private network (`ipAllowList: []`).

### Option B — Redis Cloud

1. Create a free database at <https://redis.com/try-free/> with **256 MB** memory.
2. Under *Configuration → Data eviction policy*, choose **allkeys-lru**.
   Session keys already carry a 30-minute TTL, so LRU only matters if the
   instance fills up.
3. Copy the connection string into the backend's `REDIS_URL`, and the password
   into `REDIS_PASSWORD` if the URL does not already include it.

Verify with:

```bash
redis-cli -u "$REDIS_URL" ping
```

## 2. Backend on Render (task 17.2)

The blueprint lives at `backend/render.yaml`.

```bash
render blueprint launch
```

Or connect the repository in the Render dashboard and point it at that file.

Set these secrets in the dashboard (they are marked `sync: false`, so they are
never committed):

| Variable | Where to get it |
| --- | --- |
| `OPENAI_API_KEY` | <https://platform.openai.com/api-keys> |
| `ELEVENLABS_API_KEY` | <https://elevenlabs.io/app/settings/api-keys> |
| `ANTHROPIC_API_KEY` | <https://console.anthropic.com/settings/keys> |

Also set `ALLOWED_ORIGINS` to the deployed frontend URL, otherwise the browser
will block the API calls.

**Health checks.** Render polls `/health`, which reports Redis connectivity and
the rolling 24-hour spend:

```json
{
  "status": "healthy",
  "redis": "connected",
  "daily_cost_usd": 0.42,
  "over_budget": false
}
```

It returns `"status": "degraded"` when Redis is unreachable, so a restart loop
is visible in the dashboard instead of silently losing sessions.

**Worker count.** Keep `--workers 1`. WebSocket sessions are held per process,
so a second worker would split a conversation across processes. Scale with
instances instead.

## 3. Frontend on Vercel (task 17.1)

`frontend/vercel.json` sets the build, the region and the security headers,
including a `Permissions-Policy` that keeps microphone and screen capture
available to the app itself while denying camera and geolocation.

```bash
cd frontend
vercel --prod
```

Set one environment variable in the Vercel project:

| Variable | Value |
| --- | --- |
| `NEXT_PUBLIC_WS_URL` | `wss://<your-render-service>.onrender.com` |

Note the `wss://` scheme: a page served over HTTPS cannot open a `ws://` socket.

Test the production build locally before deploying:

```bash
cd frontend
npm run build
npm run start
```

## 4. Post-deploy checklist

```bash
curl https://<your-render-service>.onrender.com/health
```

- [ ] `/health` returns `"status": "healthy"` and `"redis": "connected"`
- [ ] The frontend loads and shows *Connected* in the header
- [ ] Push-to-talk produces a spoken answer
- [ ] "Show This" shows the privacy notice on the first use
- [ ] `daily_cost_usd` grows as expected and stays under the limit
