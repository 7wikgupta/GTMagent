-- Sprinto Lead Discovery: Phase 1 schema.
-- Applied by `python -m pipeline migrate`. The dashboard reads these tables
-- from the server only (RLS is on with no anon policies).


-- ── Access ─────────────────────────────────────────────────────────────────
create table organizations (
  id          uuid primary key default gen_random_uuid(),
  slug        text unique not null,
  name        text not null,
  kind        text not null default 'client' check (kind in ('client', 'internal')),
  plan        text not null default 'free' check (plan in ('free', 'paid')),
  created_at  timestamptz not null default now()
);

-- D32: email domain → organization + role; first sign-in auto-provisions.
create table allowed_domains (
  domain      text primary key,
  org_id      uuid not null references organizations(id) on delete cascade,
  role        text not null check (role in ('client', 'team')),
  created_at  timestamptz not null default now()
);

create table users (
  id             uuid primary key default gen_random_uuid(),
  clerk_user_id  text unique,
  email          text unique not null,
  name           text,
  role           text not null check (role in ('client', 'team')),
  org_id         uuid not null references organizations(id),
  disabled       boolean not null default false,
  created_at     timestamptz not null default now(),
  last_seen_at   timestamptz
);

-- ── Runs ───────────────────────────────────────────────────────────────────
create table runs (
  id                       uuid primary key default gen_random_uuid(),
  run_date                 date not null,
  trigger                  text not null default 'schedule',   -- schedule | manual | local
  status                   text not null default 'running'
                             check (status in ('running', 'completed', 'failed', 'stopped_no_credits')),
  started_at               timestamptz not null default now(),
  finished_at              timestamptz,
  stopped_at               timestamptz,
  github_run_url           text,
  credits_before           integer,
  credits_after            integer,
  credits_used             integer not null default 0,
  hunter_remaining_before  numeric,
  hunter_remaining_after   numeric,
  hunter_used              integer not null default 0,
  found                    integer not null default 0,   -- news items that passed Stage 1
  shortlisted              integer not null default 0,
  qualified                integer not null default 0,
  flagged                  integer not null default 0,
  dropped                  integer not null default 0,
  waiting                  integer not null default 0,
  contact_pending          integer not null default 0,
  errors                   jsonb not null default '[]',
  summary                  jsonb not null default '{}',
  heartbeat_at             timestamptz not null default now()
);
create index runs_started_idx on runs (started_at desc);

-- ── Companies ──────────────────────────────────────────────────────────────
-- status: queued (shortlisted, not yet assessed) | qualified | flagged | dropped | waiting_for_credits
-- contact_status: none | pending | found | not_found
-- The dashboard shows "Contact pending" for qualified + contact_status = pending.
create table companies (
  id                 uuid primary key default gen_random_uuid(),
  org_id             uuid references organizations(id),
  name               text not null,
  domain             text unique not null,
  status             text not null default 'queued'
                       check (status in ('queued', 'qualified', 'flagged', 'dropped', 'waiting_for_credits')),
  rank               smallint,
  flags              jsonb not null default '[]',
  status_reason      text,
  status_set_by      text not null default 'system' check (status_set_by in ('system', 'user')),
  status_updated_at  timestamptz not null default now(),
  contact_status     text not null default 'none' check (contact_status in ('none', 'pending', 'found', 'not_found')),
  funding_stage      text,
  funding_amount     text,
  source_url         text,
  domain_method      text,
  first_seen_at      timestamptz not null default now(),
  queued_at          timestamptz,
  last_processed_at  timestamptz,
  last_run_id        uuid references runs(id),
  attempts           integer not null default 0,
  last_error         text
);
create index companies_status_idx on companies (status);
create index companies_last_run_idx on companies (last_run_id);

create table funding_events (
  id            uuid primary key default gen_random_uuid(),
  company_id    uuid not null references companies(id) on delete cascade,
  round         text,
  amount        text,
  article_url   text unique not null,
  article_title text,
  published_at  timestamptz,
  source        text,
  quote         text,
  created_at    timestamptz not null default now()
);

-- The daily record: one row per company per run (unique per day → idempotent).
create table run_companies (
  id             uuid primary key default gen_random_uuid(),
  run_id         uuid not null references runs(id) on delete cascade,
  company_id     uuid not null references companies(id) on delete cascade,
  run_date       date not null,
  system_status  text not null,
  rank           smallint,
  flags          jsonb not null default '[]',
  reason         text,
  pages_fetched  integer not null default 0,
  credits_used   integer not null default 0,
  error          text,
  created_at     timestamptz not null default now(),
  unique (company_id, run_date)
);
create index run_companies_run_idx on run_companies (run_id);

-- Evidence trail: one row per Evidence Map question per assessment.
create table evidence (
  id             uuid primary key default gen_random_uuid(),
  company_id     uuid not null references companies(id) on delete cascade,
  run_id         uuid not null references runs(id) on delete cascade,
  question_id    text not null,
  question       text not null,
  result         text not null check (result in ('answered', 'not_answered', 'short_circuit')),
  answer         jsonb not null default '{}',
  note           text,
  outcome        text,
  fetches_used   integer not null default 0,
  created_at     timestamptz not null default now(),
  unique (company_id, run_id, question_id)
);

create table evidence_facts (
  id            uuid primary key default gen_random_uuid(),
  evidence_id   uuid not null references evidence(id) on delete cascade,
  field         text not null,
  value         jsonb,
  quote         text,
  source_url    text,
  provenance    text not null check (provenance in ('page', 'api', 'discovery', 'absence'))
);

-- Every page attempt (ok or skipped, with the reason) for the evidence trail.
create table page_fetches (
  id             uuid primary key default gen_random_uuid(),
  company_id     uuid not null references companies(id) on delete cascade,
  run_id         uuid not null references runs(id) on delete cascade,
  url            text not null,
  label          text not null,
  for_questions  jsonb not null default '[]',
  ok             boolean not null,
  status         integer,
  error          text,
  error_detail   text,
  credits        integer not null default 0,
  created_at     timestamptz not null default now()
);

-- ── Contacts ───────────────────────────────────────────────────────────────
create table contacts (
  id               uuid primary key default gen_random_uuid(),
  company_id       uuid not null references companies(id) on delete cascade,
  first_name       text,
  last_name        text,
  position         text,
  email            text not null,
  confidence       integer,
  seniority        text,
  department       text,
  match_type       text not null check (match_type in ('hierarchy', 'fallback')),
  matched_tier     text,
  source           text not null default 'hunter',
  found_at         timestamptz not null default now(),
  outreach_status  text not null default 'not_started',   -- reserved for Phase 2
  unique (company_id, email)
);

-- ── Audit ──────────────────────────────────────────────────────────────────
create table status_changes (
  id               uuid primary key default gen_random_uuid(),
  company_id       uuid not null references companies(id) on delete cascade,
  from_status      text,
  to_status        text not null,
  changed_by       text not null,          -- 'system' or the user's email
  user_id          uuid references users(id),
  run_id           uuid references runs(id),
  note             text,
  created_at       timestamptz not null default now()
);
create index status_changes_company_idx on status_changes (company_id, created_at desc);

-- ── Fetcher comparison (internal) ──────────────────────────────────────────
create table fetch_comparisons (
  id               uuid primary key default gen_random_uuid(),
  run_id           uuid not null references runs(id) on delete cascade,
  company_id       uuid not null references companies(id) on delete cascade,
  url              text not null,
  label            text,
  bf               jsonb not null,   -- {ok,status,error,ms,chars,footer_present,links,credits}
  ours             jsonb not null,
  questions        jsonb not null,   -- {qid: {betterfetch:{answer,quotes,rule}, ours:{...}, agree}}
  disagreement     boolean not null,
  bf_raw_path      text,             -- Supabase Storage object (gzip)
  ours_raw_path    text,
  created_at       timestamptz not null default now(),
  unique (run_id, company_id, url)
);
create index fetch_comparisons_run_idx on fetch_comparisons (run_id);

create table company_comparisons (
  run_id           uuid not null references runs(id) on delete cascade,
  company_id       uuid not null references companies(id) on delete cascade,
  bf_status        text not null,    -- real
  ours_status      text not null,    -- hypothetical, comparison only
  agree            boolean not null,
  created_at       timestamptz not null default now(),
  primary key (run_id, company_id)
);

create table comparison_labels (
  id               uuid primary key default gen_random_uuid(),
  comparison_id    uuid not null references fetch_comparisons(id) on delete cascade,
  question_id      text not null,
  verdict          text not null check (verdict in ('betterfetch', 'ours', 'both_wrong')),
  labeled_by       text not null,
  created_at       timestamptz not null default now(),
  unique (comparison_id, question_id)
);

-- ── Ops ────────────────────────────────────────────────────────────────────
create table credit_checks (
  id          bigserial primary key,
  provider    text not null check (provider in ('betterfetch', 'hunter')),
  balance     numeric,
  detail      jsonb not null default '{}',
  checked_at  timestamptz not null default now()
);
create index credit_checks_idx on credit_checks (provider, checked_at desc);

create table alerts_sent (
  id        bigserial primary key,
  kind      text not null,
  day       date not null,
  channel   text not null,
  ok        boolean not null,
  error     text,
  sent_at   timestamptz not null default now()
);
create index alerts_sent_idx on alerts_sent (kind, day, channel);

-- ── Lock everything down: only the server (service connection) reads/writes ──
alter table organizations enable row level security;
alter table allowed_domains enable row level security;
alter table users enable row level security;
alter table runs enable row level security;
alter table companies enable row level security;
alter table funding_events enable row level security;
alter table run_companies enable row level security;
alter table evidence enable row level security;
alter table evidence_facts enable row level security;
alter table page_fetches enable row level security;
alter table contacts enable row level security;
alter table status_changes enable row level security;
alter table fetch_comparisons enable row level security;
alter table company_comparisons enable row level security;
alter table comparison_labels enable row level security;
alter table credit_checks enable row level security;
alter table alerts_sent enable row level security;
