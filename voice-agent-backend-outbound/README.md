# Outbound Voice Agent Backend

An outbound calling platform: campaigns dial a list of contacts using a per-campaign
Twilio number, run a live Gemini voice conversation, then extract structured lead data.
**Completely separate** from the inbound system.

## Stack
- Python 3.11+ / FastAPI
- Supabase REST (PostgREST) over HTTP — same integration style as the inbound system
- Twilio Programmable Voice (Media Streams)
- Gemini Live (bidirectional audio) + Gemini REST (lead extraction)
- Fernet-encrypted Twilio auth tokens

## Architecture

```
Campaign (agent + phone number + contacts)
   └── worker dials contacts (≤ MAX_CONCURRENT_CALLS)
         └── Twilio places call ──> POST /twilio/outbound/{contact_id}  (TwiML)
               └── <Connect><Stream> ──> WS /ws/outbound-media/{contact_id}
                     └── Twilio audio <─bridge─> Gemini Live
                           └── on hangup: transcript → lead extraction → DB
```

Each campaign is bound to one `outbound_phone_number` (its own Twilio account/number),
so different campaigns dial from different numbers.

## Setup

```bash
python -m venv .venv && . .venv/Scripts/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                                # then fill in the values

# Generate the Fernet encryption key:
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

uvicorn app:app --host 0.0.0.0 --port 10000 --reload
```

**Create the schema once** by pasting `database/migrations.sql` into the Supabase
SQL editor and running it (PostgREST cannot run DDL, so the app does not create
tables itself). Set `SUPABASE_URL` + `SUPABASE_API_KEY` (service-role key recommended
server-side) in `.env`.

Twilio must be able to reach `PUBLIC_BASE_URL` over HTTPS (use a tunnel like ngrok in dev).

## Test UI
Open `test-ui/index.html` in a browser, set the API base URL + a User-Id, and walk
through the steps to place real calls. CORS is open on the backend.

## Auth (V1)
Every REST endpoint expects an `X-User-Id: <uuid>` header identifying the caller.
The Twilio webhook and media WebSocket are unauthenticated (Twilio calls them).

## Core flow
1. `POST /agents` — create the speaking persona.
2. `POST /phone-numbers` — register a Twilio number (auth token encrypted at rest).
3. `POST /campaigns` — bind an agent + a phone number.
4. `POST /campaigns/{id}/csv-upload` — import contacts (`name,phone_number`).
5. `POST /campaigns/{id}/start` — the worker begins dialing.
6. `GET /campaigns/{id}/leads` and `GET /campaigns/{id}/stats` — results.

## Notes / V1 scope
- No scheduling, retry logic, or CRM integrations (intentionally out of scope).
- The campaign worker runs **in-process**. For multi-instance deployments, move it
  to a dedicated worker process or task queue (Celery/APScheduler).
