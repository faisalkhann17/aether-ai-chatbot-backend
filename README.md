# Aether — AI Chatbot Platform

A production-ready, full-stack AI chatbot platform built with **FastAPI** (backend) and **Next.js 15** (frontend). Supports real-time token-by-token streaming, multiple AI models, Supabase authentication, and two-layer content moderation.

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
2. [Tech Stack](#tech-stack)
3. [Project Structure](#project-structure)
4. [Database Schema](#database-schema)
5. [API Documentation](#api-documentation)
6. [Environment Variables](#environment-variables)
7. [Local Development](#local-development)
8. [Continuous Integration](#continuous-integration)
9. [Deployment](#deployment)
10. [Security Notes](#security-notes)
11. [Design Decisions](#design-decisions)

---

## Architecture Overview

```
┌─────────────────┐    HTTPS/SSE    ┌──────────────────────┐
│  Next.js 15     │◄──────────────►│  FastAPI Backend      │
│  (Vercel)       │                 │  (Render)             │
│                 │                 │                       │
│  - Auth UI      │                 │  ┌────────────────┐   │
│  - Chat UI      │                 │  │  Auth Layer    │   │
│  - SSE client   │                 │  │  (JWT verify)  │   │
└─────────────────┘                 │  └────────┬───────┘   │
        │                           │           │           │
        │ Supabase SDK              │  ┌────────▼───────┐   │
        ▼                           │  │  Service Layer │   │
┌─────────────────┐                 │  │  - Moderation  │   │
│  Supabase       │◄────────────────│  │  - Conversation│   │
│  - Auth         │  service-role   │  │  - Title gen   │   │
│  - PostgreSQL   │  client         │  └────────┬───────┘   │
│  - RLS policies │                 │           │           │
└─────────────────┘                 │  ┌────────▼───────┐   │
                                    │  │  OpenRouter    │   │
                                    │  │  HTTPX client  │   │
                                    │  │  (streaming)   │   │
                                    │  └────────────────┘   │
                                    └──────────────────────┘
```

### Key Architecture Decisions

**Service Layer Pattern** — All business logic lives in `app/services/`. API routes are thin orchestrators that validate input, call services, and return responses. This makes the codebase testable without spinning up HTTP servers.

**Admin client vs Anon client** — The backend uses Supabase's service-role client for privileged DB operations (bypassing RLS) while enforcing data isolation at the application layer. The anon client handles auth flows.

**Stateless request handling** — No server-side session state. Every request carries a JWT in the Authorization header. Safe for horizontal scaling on Render.

**Two-layer moderation** — Pattern-based input scanning (fast, zero-cost) + output scanning after assembly. The system prompt is a third implicit layer at the model level.

**SSE over WebSockets** — SSE is simpler, works over HTTP/1.1, and is supported by standard HTTP infrastructure (Nginx, Render, CDNs) without special configuration. It's sufficient for the one-direction stream needed here.

---

## Tech Stack

### Backend
| Technology | Version | Purpose |
|---|---|---|
| FastAPI | 0.115 | Web framework |
| Python | 3.12+ | Runtime |
| Pydantic v2 | 2.11 | Validation & settings |
| Supabase-py | 2.31 | Auth + database client |
| HTTPX | 0.28 | Async HTTP (OpenRouter) |
| PyJWT | 2.12 | JWT verification |
| Uvicorn | 0.32 | ASGI server |
| Docker | — | Containerisation |

### Frontend
| Technology | Version | Purpose |
|---|---|---|
| Next.js | 15.1 | React framework |
| React | 18.3 | UI library |
| Tailwind CSS | 3.4 | Styling |
| Supabase SSR | 0.5 | Auth session management |
| react-markdown | 9.0 | Markdown rendering |
| Zustand | 5.0 | Global state |
| Framer Motion | 11 | Animations |
| Lucide React | 0.468 | Icons |

---

## Project Structure

```
/
├── backend/
│   ├── app/
│   │   ├── api/
│   │   │   ├── auth.py          # Auth endpoints (signup, login, logout, reset, OAuth)
│   │   │   ├── chat.py          # Chat + SSE streaming endpoints (rate-limited)
│   │   │   ├── conversations.py # CRUD + search for conversations
│   │   │   └── health.py        # System health check
│   │   ├── core/
│   │   │   ├── config.py        # Pydantic Settings (env vars, model registry)
│   │   │   ├── exceptions.py    # Custom exception hierarchy
│   │   │   └── security.py      # JWT verification + auth dependency
│   │   ├── services/
│   │   │   ├── openrouter_service.py   # HTTPX client, streaming, retries
│   │   │   ├── conversation_service.py # All DB operations
│   │   │   ├── moderation_service.py   # Two-layer content safety
│   │   │   ├── title_service.py        # Auto-title generation
│   │   │   └── supabase_service.py     # Auth SDK wrapper
│   │   ├── schemas/
│   │   │   ├── auth.py          # Request/response models for auth
│   │   │   ├── chat.py          # Chat request/response models
│   │   │   ├── conversation.py  # Conversation/message models
│   │   │   └── common.py        # APIResponse envelope, pagination
│   │   ├── middleware/
│   │   │   ├── error_handler.py # Global exception → JSON response mapping
│   │   │   ├── rate_limiter.py  # Per-user sliding-window rate limit dependency
│   │   │   └── request_id.py    # X-Request-ID generation for log correlation
│   │   ├── utils/
│   │   │   └── constants.py     # Safety prompt, enums, limits
│   │   └── main.py              # Application factory + lifespan
│   ├── migrations/
│   │   ├── 001_initial_schema.sql
│   │   └── 002_search_messages_function.sql  # Full-text message search RPC
│   ├── tests/
│   │   ├── test_health.py
│   │   ├── test_auth.py
│   │   ├── test_middleware.py
│   │   └── test_rate_limiter.py
│   ├── .github/workflows/ci.yml # pytest + Docker build on push/PR
│   ├── Dockerfile
│   ├── render.yaml
│   ├── requirements.txt
│   ├── .gitignore
│   └── .env.example
│
└── frontend/
    ├── src/
    │   ├── app/
    │   │   ├── layout.tsx          # Root layout (self-hosted Inter + JetBrains Mono)
    │   │   ├── page.tsx            # Redirect → /chat
    │   │   ├── globals.css         # Tailwind + design system
    │   │   ├── login/page.tsx      # Login/signup/forgot-password
    │   │   ├── chat/page.tsx       # Main protected chat page
    │   │   ├── auth/callback/page.tsx  # OAuth redirect handler
    │   │   └── reset-password/page.tsx
    │   ├── components/
    │   │   ├── auth/
    │   │   │   └── AuthProvider.tsx    # Session bootstrapper
    │   │   ├── chat/
    │   │   │   ├── ChatWindow.tsx      # Main chat orchestrator (+ mobile menu button)
    │   │   │   ├── ChatInput.tsx       # Textarea + send/stop
    │   │   │   ├── MessageBubble.tsx   # User/assistant bubbles + markdown
    │   │   │   └── ModelSelector.tsx   # Model switcher dropdown
    │   │   └── layout/
    │   │       └── Sidebar.tsx         # History panel — mobile overlay + server-side search
    │   └── lib/
    │       ├── api.ts              # Typed API client + SSE stream handler
    │       ├── store.ts            # Zustand auth + conversation state
    │       └── supabase.ts         # Supabase browser client
    ├── .github/workflows/ci.yml    # typecheck + build on push/PR
    ├── package.json
    ├── tailwind.config.js
    ├── tsconfig.json
    ├── .gitignore
    └── .env.example
```

---

## Database Schema

### Tables

**`profiles`** — Extends Supabase `auth.users` with app-level data.
```sql
id UUID PRIMARY KEY REFERENCES auth.users(id)
email TEXT NOT NULL
full_name TEXT
avatar_url TEXT
created_at TIMESTAMPTZ
updated_at TIMESTAMPTZ
```

**`conversations`** — One per chat session.
```sql
id UUID PRIMARY KEY DEFAULT uuid_generate_v4()
user_id UUID NOT NULL REFERENCES profiles(id) ON DELETE CASCADE
title TEXT NOT NULL DEFAULT 'New Conversation'
model_name TEXT NOT NULL DEFAULT 'deepseek'
created_at TIMESTAMPTZ
updated_at TIMESTAMPTZ
```

**`messages`** — Stores every turn (user + assistant).
```sql
id UUID PRIMARY KEY DEFAULT uuid_generate_v4()
conversation_id UUID NOT NULL REFERENCES conversations(id) ON DELETE CASCADE
role TEXT CHECK (role IN ('user', 'assistant', 'system'))
content TEXT NOT NULL
search_vector TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', content)) STORED
created_at TIMESTAMPTZ
```

### Indexes
- `idx_conversations_user_updated` — fast conversation list sorted by activity
- `idx_messages_conversation_created` — fast message history loading
- `idx_conversations_title_trgm` — trigram index for title search
- `idx_messages_search_vector` — GIN index for full-text message search

### Functions
- `search_messages(p_user_id, p_query)` (migration `002`) — `SECURITY DEFINER` RPC that full-text searches a user's own messages via `search_vector` and returns matching conversation IDs, ranked by relevance with a highlighted snippet. `conversation_service.py` calls this alongside a title search to power "search by title/content"; if migration 002 hasn't been applied yet it degrades gracefully to title-only results instead of failing.

### Row Level Security
All tables have RLS enabled. Policies ensure users can only access their own data. The backend uses the service-role client for operations that require bypassing RLS (e.g. reading messages for AI context), but enforces user ownership at the application layer.

---

## API Documentation

Swagger UI is available at `/docs` in development mode.

### Authentication
All endpoints except `/health` and `/api/auth/*` require:
```
Authorization: Bearer <supabase_jwt>
```

### Standard Response Envelope
```json
{
  "success": true,
  "message": "Human-readable status",
  "data": { ... }
}
```
Errors always follow:
```json
{
  "success": false,
  "message": "What went wrong",
  "data": null
}
```

### Endpoints

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| GET | `/health` | No | System health check |
| POST | `/api/auth/signup` | No | Register with email/password |
| POST | `/api/auth/login` | No | Login with email/password |
| POST | `/api/auth/logout` | Yes | Invalidate session |
| POST | `/api/auth/forgot-password` | No | Send reset email |
| POST | `/api/auth/reset-password` | No | Complete reset using the recovery access token |
| GET | `/api/auth/me` | Yes | Get current user profile (joins `profiles` table) |
| GET | `/api/auth/oauth/google` | No | Get Google OAuth URL |
| GET | `/api/conversations` | Yes | List conversations (paginated) |
| POST | `/api/conversations` | Yes | Create conversation |
| GET | `/api/conversations/search?q=` | Yes | Search by title/content |
| GET | `/api/conversations/{id}` | Yes | Get conversation + messages |
| PUT | `/api/conversations/{id}` | Yes | Rename or change model |
| DELETE | `/api/conversations/{id}` | Yes | Delete conversation |
| POST | `/api/chat/stream` | Yes | **SSE streaming chat** (rate-limited) |
| POST | `/api/chat` | Yes | Non-streaming chat (rate-limited) |
| GET | `/api/chat/models` | Yes | List available models |

> `/api/auth/reset-password` is the server-side equivalent of what the frontend already does directly through the Supabase client SDK (`auth.updateUser({password})`) once it detects the recovery token from the reset-password email link. Both paths complete the same flow; the API route exists for non-browser consumers (mobile apps, scripts, tests).

### SSE Streaming Format

`POST /api/chat/stream` returns `text/event-stream`:

```
event: start
data: {"conversation_id": "...", "model": "deepseek", "user_message_id": "..."}

event: token
data: {"token": "Hello"}

event: token
data: {"token": " world"}

event: done
data: {"conversation_id": "...", "assistant_message_id": "...", "content_length": 42}

# On error:
event: error
data: {"message": "The AI service returned an error."}

# On moderation violation:
event: moderation
data: {"message": "Your message contains disallowed content."}
```

### Rate Limiting

`POST /api/chat` and `POST /api/chat/stream` are protected by an in-process, per-user sliding-window limiter (`app/middleware/rate_limiter.py`), configured via `RATE_LIMIT_REQUESTS` / `RATE_LIMIT_WINDOW_SECONDS` (default: 60 requests / 60s). Exceeding it returns:

```json
{ "success": false, "message": "Rate limit exceeded: max 60 requests per 60s. Retry in 4s.", "data": null }
```
with HTTP status `429`.

This is intentionally a single-process, in-memory limiter — correct and zero-dependency for the one-dyno Render free-tier deployment this project targets. If the backend is later scaled to multiple workers/instances, swap the in-memory bucket in `rate_limiter.py` for a Redis `INCR`/`EXPIRE` counter so all instances share one view of each user's count; no other code needs to change since the rest of the app consumes it as a plain FastAPI dependency.

---

## Environment Variables

Full, authoritative lists with comments live in `backend/.env.example` and `frontend/.env.example` — copy each to `.env` / `.env.local` respectively and fill in real values. Summary:

### Backend (`backend/.env`)
```env
ENVIRONMENT=development
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_ANON_KEY=eyJ...
SUPABASE_SERVICE_ROLE_KEY=eyJ...
JWT_SECRET=your-jwt-secret-from-supabase-dashboard
OPENROUTER_API_KEY=sk-or-v1-...
FRONTEND_URL=http://localhost:3000
RATE_LIMIT_REQUESTS=60
RATE_LIMIT_WINDOW_SECONDS=60
BACKEND_ALLOWED_HOSTS=*.onrender.com
```

### Frontend (`frontend/.env.local`)
```env
NEXT_PUBLIC_API_URL=http://localhost:8000
NEXT_PUBLIC_SUPABASE_URL=https://your-project.supabase.co
NEXT_PUBLIC_SUPABASE_ANON_KEY=eyJ...
```

---

## Local Development

### Prerequisites
- Python 3.12+
- Node.js 20+
- Docker (optional, for containerised run)
- A Supabase project
- An OpenRouter API key

### 1. Run the database migrations

In the Supabase SQL editor, run, in order:
```
backend/migrations/001_initial_schema.sql
backend/migrations/002_search_messages_function.sql
```
(002 adds the `search_messages` RPC used for content search; the app still works without it, falling back to title-only search.)

### 2. Backend

```bash
cd backend

# Create virtual environment
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
# Edit .env with your real values

# Start the development server
uvicorn app.main:app --reload --port 8000
```

API is now at `http://localhost:8000`
Swagger docs at `http://localhost:8000/docs`

### 3. Frontend

```bash
cd frontend

# Install dependencies
npm install

# Configure environment
cp .env.example .env.local
# Edit .env.local with your real values

# Start development server
npm run dev
```

Frontend is at `http://localhost:3000`

### 4. Docker (optional)

```bash
cd backend

# Build
docker build -t aether-backend .

# Run
docker run -p 8000:8000 --env-file .env aether-backend
```

### Running Tests

```bash
cd backend
pip install pytest pytest-asyncio
pytest tests/ -v
```

---

## Continuous Integration

Both repos include a GitHub Actions workflow (`.github/workflows/ci.yml`) that runs on every push/PR to `main`:

- **Backend** — installs `requirements.txt`, runs the full `pytest` suite against dummy (non-network) credentials, then builds the Docker image to catch packaging issues early.
- **Frontend** — installs dependencies, runs `tsc --noEmit`, then a full `next build` with placeholder `NEXT_PUBLIC_*` values (these are safe to bake into a CI build since they're public, build-time-only values — never the real project's keys).

---

## Deployment

### Backend → Render

1. Push the `backend/` directory to a GitHub repository.
2. On [render.com](https://render.com), create a new **Web Service**.
3. Connect your GitHub repo. Render will detect `render.yaml` automatically.
4. Under **Environment**, add all variables from `.env.example` with real values.
5. Deploy. The health check at `/health` will confirm it's running.

**Important Render settings:**
- Build command: *(auto-detected from Dockerfile)*
- The `PORT` env var is injected automatically by Render — do not set it manually.
- Free tier spins down after inactivity; first request after sleep may take ~30s.

### Frontend → Vercel

1. Push the `frontend/` directory to a GitHub repository.
2. Import the project on [vercel.com](https://vercel.com).
3. Under **Environment Variables**, add:
   - `NEXT_PUBLIC_API_URL` → your Render backend URL (e.g. `https://aether-backend.onrender.com`)
   - `NEXT_PUBLIC_SUPABASE_URL`
   - `NEXT_PUBLIC_SUPABASE_ANON_KEY`
4. Deploy.

**Supabase Auth configuration:**
- In Supabase → Authentication → URL Configuration:
  - Site URL: your Vercel frontend URL
  - Redirect URLs: `https://your-app.vercel.app/auth/callback`
- For Google OAuth: Supabase → Authentication → Providers → Google → configure OAuth credentials

---

## Security Notes

- **No hardcoded secrets** — all credentials are in environment variables.
- **JWT verification** — every protected endpoint verifies the Supabase JWT signature locally without a network call.
- **RLS + application-layer enforcement** — data isolation at both DB and service layer.
- **Input validation** — Pydantic v2 models validate all request bodies before business logic runs.
- **Content moderation** — two-layer: pattern matching on input + output scan + safety system prompt.
- **CORS** — restricted to the configured frontend URL in production.
- **Rate limiting** — per-user sliding-window limit on chat endpoints (`429` on excess) — see [Rate Limiting](#rate-limiting).
- **Request correlation** — every response carries an `X-Request-ID` header for log tracing.
- **Non-root Docker user** — container runs as `appuser` (uid 1001).
- **No exposed Swagger** — docs endpoints are disabled in production mode.

> **If you're forking this repo:** `backend/.env` is git-ignored and was never committed, but if you've shared a working copy of this project (including with a third party or an AI assistant) with real Supabase/OpenRouter keys already filled in, rotate those keys before making any repository public. The service-role key and JWT secret in particular grant full, RLS-bypassing database access.

---

## Design Decisions

**Why OpenRouter instead of calling OpenAI directly?**  
OpenRouter provides a unified API across DeepSeek, Qwen, and Gemma — all three required models — without managing separate SDKs or API keys per provider.

**Why Supabase for auth instead of rolling our own?**  
Supabase provides email verification, OAuth, JWT issuance, and email templates out of the box. It also gives us a hosted PostgreSQL database with RLS, eliminating the need to manage a separate auth service and database.

**Why SSE instead of WebSockets?**  
SSE is unidirectional (server → client), which is all we need. It works over standard HTTP/1.1, requires no upgrade handshake, and is transparently handled by Render, Nginx, and browser fetch without any special proxy configuration.

**Why pattern-based moderation instead of a classifier API?**  
Pattern matching is zero-latency, zero-cost, and works offline. A separate classifier API call would add 100–300ms to every request and introduce another external dependency. The safety system prompt acts as the primary defence; pattern matching is a fast pre-filter.

**Why Zustand for state management?**  
Zustand is minimal, has no boilerplate, and works naturally with React hooks. Redux would be overkill for the state complexity here (auth + conversation list + active conversation).
