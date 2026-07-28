# Deploying Tino

Frontend on Vercel, backend on Render, both on free plans.

Currently live at:

| | |
| --- | --- |
| App | <https://tino-lemon.vercel.app/tutor> |
| API | <https://tino-backend-kyo4.onrender.com> |

Deploy in this order — each step needs a URL the previous one produces.

## 1. Frontend on Vercel, first pass

The backend does not exist yet, so the app will load and report *Sin conexión*.
That is fine: what this step is for is the URL.

```bash
cd frontend
vercel --prod
```

Keep the URL it prints. It is what the backend will be told to trust.

## 2. Backend on Render

The blueprint is at `backend/render.yaml`: a single free web service, no Redis.

1. In the Render dashboard, **New → Blueprint**, connect
   `github.com/jpaulmm1005/hackaton-kiro`, and select `backend/render.yaml`.
2. Set these, all marked `sync: false` so they are never committed:

| Variable | Where to get it |
| --- | --- |
| `GROQ_API_KEY` | <https://console.groq.com/keys> |
| `GEMINI_API_KEY` | <https://aistudio.google.com/apikey> |
| `ELEVENLABS_API_KEY` | <https://elevenlabs.io/app/settings/api-keys> |
| `ANTHROPIC_API_KEY` | Optional, design domain only |
| `ACCESS_TOKEN` | Generate one: `python -c "import secrets; print(secrets.token_urlsafe(32))"` |
| `ALLOWED_ORIGINS` | The Vercel URL from step 1 |

**`ACCESS_TOKEN` is not optional in production.** The WebSocket is otherwise open
to anyone who finds the URL, and every message they send eats the free-tier quota
the demo depends on. The same value goes into Vercel as
`NEXT_PUBLIC_ACCESS_TOKEN`. It is a shared secret visible in the browser bundle,
so it deters casual abuse rather than a determined attacker — rotate it after a
public demo.

**The free plan sleeps.** After 15 minutes without traffic the service is spun
down and the next request takes about a minute while it wakes. Before showing
this to anyone, wake it and wait for the answer:

```bash
curl https://tino-backend-kyo4.onrender.com/health
```

**No Redis, on purpose.** Without `REDIS_URL` the backend keeps sessions in
process (`InMemoryBackend` in `redis_client.py`). Conversations behave the same;
what is lost is persistence across a restart. `/health` therefore reports
`"status": "degraded"` and `"redis": "in-memory-fallback"` — that is the expected
reading for this configuration, not a fault.

**Keep `--workers 1`.** WebSocket sessions are held per process, so a second
worker would split a conversation across two of them.

## 3. Frontend on Vercel, second pass

Set these in the Vercel project (Settings → Environment Variables), then redeploy:

| Variable | Value |
| --- | --- |
| `NEXT_PUBLIC_WS_URL` | `wss://tino-backend-kyo4.onrender.com` |
| `NEXT_PUBLIC_ACCESS_TOKEN` | The same value as `ACCESS_TOKEN` on Render |

Note the `wss://` scheme: a page served over HTTPS cannot open a `ws://` socket.

```bash
cd frontend
vercel --prod
```

`frontend/vercel.json` pins the region and the security headers, including a
`Permissions-Policy` that keeps the microphone and screen capture available to
the app while denying camera and geolocation. The app lives at `/tutor`; `/`
redirects there.

## 4. Check it

```bash
curl https://tino-backend-kyo4.onrender.com/health
```

- [ ] `/health` answers, with `"redis": "in-memory-fallback"`
- [ ] The frontend loads and shows *En vivo* in the header
- [ ] "Empezar la sesión" opens the microphone, and talking produces a spoken answer
- [ ] Talking over an answer cuts it off mid-sentence
- [ ] "Compartir" shows the privacy notice the first time, and a question asked
      while sharing is answered about what is actually on screen
- [ ] Stopping the share makes it say it can no longer see the screen
- [ ] `daily_cost_usd` grows as expected and stays under the limit
