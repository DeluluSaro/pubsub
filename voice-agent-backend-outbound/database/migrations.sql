-- ============================================================================
-- Outbound Voice Agent — schema
-- Run once against the target PostgreSQL database (psql -f migrations.sql).
-- Safe to re-run: every statement is IF NOT EXISTS guarded.
-- ============================================================================

CREATE EXTENSION IF NOT EXISTS "pgcrypto";  -- for gen_random_uuid()

-- ── Agents: WHO speaks ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS outbound_agents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL,
    agent_name TEXT NOT NULL,
    voice_name TEXT,
    objective TEXT,
    opening_prompt TEXT,
    qualification_prompt TEXT,
    objection_prompt TEXT,
    closing_prompt TEXT,
    status TEXT DEFAULT 'active',
    created_at TIMESTAMPTZ DEFAULT now()
);

-- ── Phone numbers: WHICH Twilio number/account ──────────────────────────────
CREATE TABLE IF NOT EXISTS outbound_phone_numbers (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL,
    phone_number TEXT NOT NULL UNIQUE,
    provider TEXT NOT NULL DEFAULT 'twilio',
    account_sid TEXT NOT NULL,
    auth_token_encrypted TEXT NOT NULL,
    status TEXT DEFAULT 'active',
    created_at TIMESTAMPTZ DEFAULT now()
);

-- ── Campaigns: bind an agent + a phone number + contacts ────────────────────
CREATE TABLE IF NOT EXISTS outbound_campaigns (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL,
    outbound_agent_id UUID NOT NULL REFERENCES outbound_agents(id),
    outbound_phone_number_id UUID NOT NULL REFERENCES outbound_phone_numbers(id),
    campaign_name TEXT NOT NULL,
    objective TEXT,
    status TEXT DEFAULT 'draft',
    total_contacts INTEGER DEFAULT 0,
    completed_calls INTEGER DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- ── Contacts: the people to call ────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS outbound_contacts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campaign_id UUID NOT NULL REFERENCES outbound_campaigns(id) ON DELETE CASCADE,
    name TEXT,
    phone_number TEXT NOT NULL,
    metadata JSONB DEFAULT '{}',
    status TEXT DEFAULT 'pending',
    created_at TIMESTAMPTZ DEFAULT now()
);

-- ── Call logs: one row per dialed call ──────────────────────────────────────
CREATE TABLE IF NOT EXISTS outbound_call_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    campaign_id UUID NOT NULL REFERENCES outbound_campaigns(id) ON DELETE CASCADE,
    contact_id UUID REFERENCES outbound_contacts(id),
    phone_number TEXT NOT NULL,
    twilio_call_sid TEXT NOT NULL,
    call_status TEXT,
    started_at TIMESTAMPTZ,
    answered_at TIMESTAMPTZ,
    ended_at TIMESTAMPTZ,
    duration_seconds INTEGER,
    transcript TEXT,
    summary TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- ── Lead outcomes: structured extraction per call ───────────────────────────
CREATE TABLE IF NOT EXISTS outbound_lead_outcomes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    outbound_call_log_id UUID NOT NULL REFERENCES outbound_call_logs(id) ON DELETE CASCADE,
    qualified BOOLEAN,
    lead_score INTEGER,
    interest_level TEXT,
    budget INTEGER,
    preferred_brand TEXT,
    appointment_requested BOOLEAN,
    followup_required BOOLEAN,
    extracted_json JSONB,
    created_at TIMESTAMPTZ DEFAULT now()
);

-- ── Indexes for the hot lookups ─────────────────────────────────────────────
CREATE INDEX IF NOT EXISTS idx_contacts_campaign_status
    ON outbound_contacts (campaign_id, status);
CREATE INDEX IF NOT EXISTS idx_call_logs_campaign
    ON outbound_call_logs (campaign_id);
CREATE INDEX IF NOT EXISTS idx_call_logs_twilio_sid
    ON outbound_call_logs (twilio_call_sid);
CREATE INDEX IF NOT EXISTS idx_lead_outcomes_call
    ON outbound_lead_outcomes (outbound_call_log_id);
