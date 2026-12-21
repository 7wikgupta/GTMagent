-- Phase 2: research and drafting on request. No sending, review or capture here.

create table draft_jobs (
  id               uuid primary key default gen_random_uuid(),
  contact_id       uuid not null references contacts(id) on delete cascade,
  company_id       uuid not null references companies(id) on delete cascade,
  requested_by     text not null,          -- email of the person who clicked
  state            text not null default 'queued'
                     check (state in ('queued', 'researching', 'drafting', 'pending', 'draft_failed')),
  progress         jsonb not null default '{}',   -- shown to clients: counts and labels only
  error            text,                   -- shown to clients: neutral wording
  error_detail     text,                   -- team only
  created_at       timestamptz not null default now(),
  started_at       timestamptz,
  heartbeat_at     timestamptz not null default now(),
  finished_at      timestamptz
);
-- One job at a time per contact.
create unique index draft_jobs_active_idx on draft_jobs (contact_id)
  where state in ('queued', 'researching', 'drafting');
create index draft_jobs_contact_idx on draft_jobs (contact_id, created_at desc);

create table research_runs (
  id               uuid primary key default gen_random_uuid(),
  company_id       uuid not null references companies(id) on delete cascade,
  contact_id       uuid not null references contacts(id) on delete cascade,
  tool_commit      text not null,
  started_at       timestamptz not null default now(),
  finished_at      timestamptz,
  research_status  text not null default 'running'
                     check (research_status in ('running', 'ok', 'partial', 'failed')),
  sources          jsonb not null default '[]',   -- [{source, state, results, seconds}]
  raw_path         text                           -- private Storage object, deleted after 30 days (D43)
);
create index research_runs_contact_idx on research_runs (contact_id, started_at desc);

create table research_facts (
  id                  uuid primary key default gen_random_uuid(),
  research_run_id     uuid not null references research_runs(id) on delete cascade,
  company_id          uuid not null references companies(id) on delete cascade,
  text                text,
  quote               text,
  source_url          text,
  source_type         text not null,
  published_at        date,
  about               text not null check (about in ('company', 'person_professional')),
  authored_by_person  boolean not null default false,
  sensitive_topic     boolean not null default false,
  relevance           smallint not null default 0,
  signals             jsonb not null default '[]',
  kept                boolean not null,
  drop_reason         text,
  created_at          timestamptz not null default now(),
  -- The database itself refuses to hold a sensitive topic's text or link.
  check (not sensitive_topic or (text is null and quote is null and source_url is null and not kept)),
  check (kept or drop_reason is not null)
);
create index research_facts_run_idx on research_facts (research_run_id);

create table drafts (
  id                    uuid primary key default gen_random_uuid(),
  job_id                uuid not null references draft_jobs(id) on delete cascade,
  contact_id            uuid unique not null references contacts(id) on delete cascade,
  company_id            uuid not null references companies(id) on delete cascade,
  research_run_id       uuid references research_runs(id),
  status                text not null default 'pending',   -- Phase 3 moves this on
  subject               text not null,
  body                  text not null,
  word_count            integer not null,
  sign_off              text not null,
  signal_id             text,
  angle                 text not null,
  stage                 text not null,
  contact_level         text,
  value_point_id        text not null,
  proof_point_id        text,
  personalisation       text not null check (personalisation in ('person', 'company', 'evidence_only')),
  personalisation_hook  jsonb not null,
  claims_used           jsonb not null,
  research_fact_ids     jsonb not null default '[]',
  evidence_ids          jsonb not null default '[]',
  prompt_version        text not null,
  model                 text not null,
  created_at            timestamptz not null default now()
);

create table draft_sentences (
  draft_id   uuid not null references drafts(id) on delete cascade,
  position   smallint not null,
  text       text not null,
  role       text not null check (role in ('opener', 'bridge', 'value', 'proof', 'ask', 'opt_out')),
  sources    jsonb not null,
  why        text not null,
  primary key (draft_id, position)
);

-- One per job, so failed attempts can be traced too.
create table draft_traces (
  job_id      uuid primary key references draft_jobs(id) on delete cascade,
  draft_id    uuid unique references drafts(id) on delete cascade,
  decision    jsonb not null,
  research    jsonb not null,
  generation  jsonb not null,
  timings     jsonb not null default '{}',
  created_at  timestamptz not null default now()
);

create table source_usage (
  id       bigserial primary key,
  source   text not null,
  calls    integer not null,
  used_at  timestamptz not null default now()
);
create index source_usage_idx on source_usage (source, used_at);

-- Drafts are locked once saved. Only `status` may change (Phase 3).
create function reject_draft_edit() returns trigger language plpgsql as $$
begin
  if tg_table_name = 'drafts' and (to_jsonb(new) - 'status') = (to_jsonb(old) - 'status') then
    return new;
  end if;
  raise exception 'drafts are locked once saved';
end $$;
create trigger drafts_locked before update on drafts for each row execute function reject_draft_edit();
create trigger draft_sentences_locked before update on draft_sentences for each row execute function reject_draft_edit();

alter table draft_jobs enable row level security;
alter table research_runs enable row level security;
alter table research_facts enable row level security;
alter table drafts enable row level security;
alter table draft_sentences enable row level security;
alter table draft_traces enable row level security;
alter table source_usage enable row level security;
