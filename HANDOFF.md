# Handoff — Multimodal AI Tutor

Contexto para retomar el trabajo en un chat nuevo, abierto desde
`D:\Hackaton Kiro\hackaton-kiro` (importante: la sesión anterior se abrió desde
otro proyecto y arrastraba su repo y su memoria).

Fecha del handoff: 2026-07-27. Deadline del proyecto: ese mismo día, 11pm.

---

## Qué es el proyecto

Tutor educativo multimodal: el alumno habla, el tutor le responde con voz y
además puede analizar una captura de su pantalla. Generado con el flujo
spec-driven de Kiro (`.kiro/specs/multimodal-ai-tutor/`): 15 requisitos EARS →
`design.md` → 19 grupos de tareas.

- **Frontend**: Next.js 16 + React 19 + Tailwind 4 + TypeScript. La lógica de
  cliente vive en `frontend/lib/` (audio-input, audio-output, screen-capture,
  websocket-client).
- **Backend**: FastAPI + Redis, un único WebSocket `/ws/{session_id}`.
- **APIs**: Whisper (STT) → GPT-4o (respuestas y visión) → ElevenLabs (TTS).
  Claude 3.5 Sonnet solo para el dominio *Design*.
- **Rutas**: `/` redirige a `/tutor` (la app real). `/capture-demo` es un demo
  de captura heredado de una tarea temprana.

---

## Estado actual

Rama **`fix/demo-blockers`**, 3 commits, **sin pushear todavía** (el push ya
funciona: la invitación de colaborador fue aceptada).

```
99ac6e0 feat(language): let the user pick the practice language and CEFR level
e4f08aa chore(frontend): name the app in the page metadata
c19f7ce fix: unblock the demo path and wire the cost/vision features that were dead
```

**304 tests de backend + 171 de frontend pasan.** Build de producción limpio.
Los 6 tests saltados son los marcados `live_api`, que requieren claves reales.

---

## Lo que se arregló y por qué

El repo tenía módulos terminados y testeados que **nunca se ejecutaban en
runtime**, más un bug que rompía la demo principal.

| Problema | Por qué importaba |
|---|---|
| Los frames binarios se enrutaban por **tamaño** (>10 KB = imagen) | El cliente codifica a 32 kbps, así que toda frase de más de ~2.5 s se mandaba al pipeline de visión. Push-to-talk estaba roto para cualquier oración real. Ahora se clasifica por cabecera de contenedor. |
| La **caché de TTS** existía y estaba testeada, pero nadie la llamaba | El ahorro de ~40% que asume el presupuesto de $5/día nunca ocurría |
| `analyze_with_claude()` implementada pero nunca invocada | El dominio *Design* siempre iba a GPT-4V |
| `handle_transcription_message` era un eco con `TODO` | Respondía "You said: ..." en vez de usar el agente |
| `image_capture` en JSON se rechazaba como tipo desconocido | Una de las dos UIs no podía mandar capturas |
| Costo de visión registrado **antes** de la llamada con 500 tokens fijos | La contabilidad del presupuesto era ficticia |
| Redis era dependencia dura pese a que el arranque decía lo contrario | Toda conexión moría al crear la sesión. Ahora degrada a memoria y `/health` lo reporta como `in-memory-fallback` |
| WebSocket **sin autenticación** | Una URL pública dejaba que cualquiera gastara el presupuesto de API. Ahora `ACCESS_TOKEN` opcional (vacío en local) |
| `target_language` se leía en 5 sitios y **no se escribía en ninguno** | El dominio de idiomas (uno de los dos del MVP) siempre respondía en inglés y su prompt conservaba el literal *"the target language"*. Se agregó acción `set_language` + selector de idioma y nivel CEFR |
| Modelo de voz `eleven_turbo_v2` | Es **solo inglés**, y el spec pide inglés, español, francés y mandarín. Ahora `eleven_turbo_v2_5` con el idioma fijado por request |
| `asyncio==3.4.3` en requirements | Paquete fósil de PyPI que ensombrece el módulo de la stdlib |
| `/` renderizaba un demo mudo | Ahora redirige a `/tutor` |

Menores: título "Create Next App" → "Multimodal AI Tutor", `LICENSE` MIT que el
README ya prometía, `frontend/.env.local.template` que el README ya
referenciaba, `backend/pytest.ini`.

---

## Lo que falta

1. **Las 3 API keys** (bloqueante para cualquier prueba real de punta a punta).
   Editar `backend/.env`, que ya existe con placeholders y está en `.gitignore`:
   ```
   OPENAI_API_KEY=sk-proj-...
   ELEVENLABS_API_KEY=...
   ANTHROPIC_API_KEY=sk-ant-...   # opcional: solo dominio Design
   ```
2. **Prueba de voz real** end-to-end (hablar → transcribir → responder → oír).
3. **Pushear** la rama y decidir merge a `main`.
4. **Desplegar** (ver sección de servicios).
5. Checkpoints pendientes en `tasks.md`: **5, 8, 13** y todo el bloque **18–19**
   (fiabilidad de 10 min, escenarios de demo, verificación de costos). Todos
   requieren claves reales.

---

## Cómo correr en local

```bash
# Backend (venv ya creado con Python 3.10)
cd backend
./venv/Scripts/python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

```bash
# Frontend
cd frontend
npm run dev
```

Abrir <http://localhost:3000> (redirige a `/tutor`). Verificar el backend con:

```bash
curl http://127.0.0.1:8000/health
```

Tests:

```bash
cd backend && ./venv/Scripts/python.exe -m pytest -q
```

```bash
cd frontend && npx jest
```

---

## Gotchas descubiertos

- **El micrófono no funciona en el panel de navegador de Claude Code** (permiso
  bloqueado). Para probar voz hay que usar Chrome/Edge normal.
- Los clics por coordenadas en ese panel no llegan si el panel no está visible;
  usar el `javascript_tool` o `ref` en su lugar.
- Sin Redis instalado el backend arranca igual y reporta
  `"redis": "in-memory-fallback"`. Las sesiones no sobreviven un reinicio.
- Una clave de API inválida hace que Whisper reintente 5 veces con backoff
  (1+2+4+8+16 = **31 s**) antes de fallar. El watchdog avisa al usuario a los
  10 s, pero el socket queda ocupado ese tiempo. Es lo que pide el requisito
  10.2, no es un bug.
- Python local es **3.10**; el proyecto apunta a 3.11 y Render lo fija en 3.11.
- Los tests que patchean TTS lo hacen sobre
  `audio_output_processor.get_audio_output_processor`; la caché resuelve el
  procesador en cada llamada justamente para que eso siga funcionando.
- `main.py` importa casi todo **dentro** de las funciones, así que
  `patch("main.tutor_agent...")` falla: hay que patchear el módulo origen
  (`tutor_agent.tutor_agent...`).

---

## Servicios para desplegar

| Servicio | Para qué | Plan | Costo | Cuidado |
|---|---|---|---|---|
| **OpenAI** | Whisper + GPT-4o | Prepago | mín. **$5** | Obligatorio. Sin créditos cargados da 429 aunque la key sea válida |
| **ElevenLabs** | Voz del tutor | Free 10k car./mes | $0 | ≈20-30 respuestas. Entre pruebas y demo se queda corto; Starter $5 = 30k |
| **Anthropic** | Solo dominio *Design* | Prepago | mín. $5 | Opcional |
| **Render** | Backend | Free o Starter | $0 / $7 | El plan Free **duerme a los 15 min** y despierta en ~50 s: letal en demo en vivo |
| **Render Key Value** | Redis de sesiones | Free 25 MB | $0 | Opcional desde el fallback a memoria |
| **Vercel** | Frontend | Hobby | $0 | CLI ya autenticada como `josegradosbv-1558` |

Mínimo viable: **$5**. Recomendado para demo sin sustos: **~$12**.

El blueprint del backend está en `backend/render.yaml`. Los detalles paso a
paso están en `DEPLOYMENT.md`. Generar el token compartido con:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Va como `ACCESS_TOKEN` en Render y como `NEXT_PUBLIC_ACCESS_TOKEN` en Vercel;
tienen que coincidir. **Las claves las carga el dueño de las cuentas**, no el
agente.

**Ruta rápida si el reloj aprieta:** la demo local ya funciona y solo necesita
las 3 keys. Sin cuentas de hosting y sin cold starts, es lo más confiable para
presentar. El código local y el desplegado son el mismo.
