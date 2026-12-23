-- Phase 4 data contract for the public /live page (written by the meeting-booking agent, read by /api/live).
-- Types: dashboard/src/lib/live/types.ts. Needs 003 (email_sends). All times are timestamptz, shown in IST.
-- Apply with: uv run python -m pipeline migrate      (or --upto 003 to apply only Phase 3)

create table threads (
  id                uuid primary key default gen_random_uuid(),
  company_id        uuid not null references companies(id),
  contact_id        uuid not null references contacts(id),
  draft_id          uuid references drafts(id),
  first_message_id  text not null unique,           -- our first email's Message-ID (email_sends.message_id)
  status            text not null default 'active'
                    check (status in ('active', 'waiting', 'meeting_booked', 'escalated', 'closed', 'unsubscribed')),
  -- the agent's state object
  reply_status      text not null default 'none'
                    check (reply_status in ('none', 'interested', 'not_interested', 'ambiguous', 'confirms',
                                            'counter_proposes', 'unsubscribe')),
  calendar_checked  boolean not null default false,
  times_proposed    jsonb not null default '[]',      -- ISO timestamps offered
  reply_round       int not null default 0 check (reply_round >= 0),
  meeting_status    text not null default 'none' check (meeting_status in ('none', 'proposed', 'booked', 'cancelled')),
  crm_logged        boolean not null default false,
  created_at        timestamptz not null default now(),
  updated_at        timestamptz not null default now()
);
create index threads_contact_idx on threads (contact_id);

create table messages (
  id           uuid primary key default gen_random_uuid(),
  thread_id    uuid not null references threads(id) on delete cascade,
  direction    text not null check (direction in ('outbound', 'inbound')),
  subject      text not null,
  body         text not null,
  sent_at      timestamptz not null,                -- sent (outbound) or received (inbound)
  message_id   text not null unique,
  in_reply_to  text,
  created_at   timestamptz not null default now()
);
create index messages_thread_idx on messages (thread_id, sent_at);

create table agent_readings (
  id          uuid primary key default gen_random_uuid(),
  message_id  uuid not null unique references messages(id) on delete cascade,   -- the inbound message
  label       text not null check (label in ('interested', 'not_interested', 'ambiguous', 'confirms',
                                             'counter_proposes', 'unsubscribe')),
  reason      text not null,
  quote       text not null,                        -- the exact words relied on
  confidence  numeric(4, 3) check (confidence between 0 and 1),
  created_at  timestamptz not null default now()
);

create table agent_actions (
  id         uuid primary key default gen_random_uuid(),
  thread_id  uuid references threads(id) on delete cascade,
  at         timestamptz not null default now(),
  step       text not null,                         -- tool or step
  result     text not null,
  kind       text not null default 'step' check (kind in ('step', 'silent', 'escalated'))
);
create index agent_actions_at_idx on agent_actions (at desc);

create table meetings (
  id                 uuid primary key default gen_random_uuid(),
  thread_id          uuid not null references threads(id) on delete cascade,
  starts_at          timestamptz not null,
  invite_sent        boolean not null default false,
  calendar_event_id  text,
  calendar_status    text not null default 'tentative' check (calendar_status in ('tentative', 'confirmed', 'cancelled')),
  created_at         timestamptz not null default now()
);
create index meetings_thread_idx on meetings (thread_id);

-- Same rule as the other tables: no access through Supabase's public API; the server connects directly.
alter table threads enable row level security;
alter table messages enable row level security;
alter table agent_readings enable row level security;
alter table agent_actions enable row level security;
alter table meetings enable row level security;
