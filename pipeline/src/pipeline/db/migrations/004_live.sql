-- Phase 4: the reply agent's tables, read by the public /live page (written by the agent, read by /api/live).
-- Types: dashboard/src/lib/live/types.ts. Needs 003 (email_sends). All times are timestamptz, shown in IST.
-- Apply with: uv run python -m pipeline migrate      (or --upto 003 to apply only Phase 3)

create table threads (
  id                       uuid primary key default gen_random_uuid(),
  company_id               uuid not null references companies(id),
  contact_id               uuid not null references contacts(id),
  draft_id                 uuid references drafts(id),
  first_message_id         text not null unique,     -- our first email's Message-ID (email_sends.message_id)
  first_subject            text not null,
  status                   text not null default 'active'
                           check (status in ('active', 'waiting', 'meeting_booked', 'escalated', 'closed', 'unsubscribed')),
  -- the agent's state object (docs/phase4-prompt.md, decision 2); every node reads it first and writes back after
  reply_status             text not null default 'no_reply'
                           check (reply_status in ('no_reply', 'interested', 'question', 'not_interested', 'ambiguous',
                                                   'unsubscribe', 'auto_reply')),
  calendar_checked         boolean not null default false,
  times_proposed           jsonb not null default '[]',      -- ISO timestamps offered (IST)
  times_rejected           jsonb not null default '[]',      -- declined by the prospect; never offered again
  reply_round              int not null default 0 check (reply_round >= 0),
  meeting_status           text not null default 'unscheduled'
                           check (meeting_status in ('unscheduled', 'pending_confirmation', 'confirmed')),
  confirmed_time           timestamptz,
  prospect_timezone        text,                             -- IANA name if they stated one; otherwise IST is assumed
  crm_logged               boolean not null default false,
  crm_outcome              text check (crm_outcome in ('meeting_booked', 'not_interested', 'unsubscribed', 'handed_off', 'closed')),
  follow_up_due_at         timestamptz,                      -- when silence turns into a hand-off
  escalated                boolean not null default false,
  escalation_reason        text,
  last_inbound_message_id  text,
  thread_message_ids       jsonb not null default '[]',      -- every Message-ID in the thread, for References
  cost_inr                 numeric(10, 4) not null default 0,
  created_at               timestamptz not null default now(),
  updated_at               timestamptz not null default now()
);
create index threads_contact_idx on threads (contact_id);
create index threads_follow_up_idx on threads (follow_up_due_at) where follow_up_due_at is not null;

create table messages (
  id                     uuid primary key default gen_random_uuid(),
  thread_id              uuid not null references threads(id) on delete cascade,
  direction              text not null check (direction in ('outbound', 'inbound')),
  author                 text not null default 'agent' check (author in ('agent', 'human', 'prospect')),
  subject                text not null,
  body                   text not null,
  sent_at                timestamptz not null,             -- sent (outbound) or received (inbound)
  message_id             text not null unique,             -- an inbound reply is stored once, so handled once
  in_reply_to            text,
  processing_started_at  timestamptz,                      -- claimed by the agent (exactly once, across restarts)
  processed_at           timestamptz,
  created_at             timestamptz not null default now()
);
create index messages_thread_idx on messages (thread_id, sent_at);

create table agent_readings (
  id          uuid primary key default gen_random_uuid(),
  message_id  uuid not null unique references messages(id) on delete cascade,   -- the inbound message
  label       text not null check (label in ('interested', 'question', 'not_interested', 'unsubscribe', 'auto_reply',
                                             'ambiguous', 'referral', 'adversarial', 'confirms', 'counter_proposes',
                                             'vague_time')),
  reason      text not null,
  quote       text not null,                       -- the exact words relied on, copied from the message
  confidence  numeric(4, 3) check (confidence between 0 and 1),
  source      text not null default 'model' check (source in ('model', 'rule')),
  created_at  timestamptz not null default now()
);

create table agent_actions (
  id         uuid primary key default gen_random_uuid(),
  thread_id  uuid references threads(id) on delete cascade,
  at         timestamptz not null default now(),
  step       text not null,                         -- tool or step
  result     text not null,
  kind       text not null default 'step' check (kind in ('step', 'silent', 'escalated', 'blocked', 'human')),
  cost_inr   numeric(10, 4) not null default 0,      -- Gemini tokens + calls, for the evidence slide
  detail     jsonb not null default '{}'
);
create index agent_actions_at_idx on agent_actions (at desc);

create table meetings (
  id                 uuid primary key default gen_random_uuid(),
  thread_id          uuid not null unique references threads(id) on delete cascade,   -- one booking per thread
  starts_at          timestamptz not null,
  invite_sent        boolean not null default false,
  calendar_event_id  text,
  calendar_status    text not null default 'tentative' check (calendar_status in ('tentative', 'confirmed', 'cancelled')),
  created_at         timestamptz not null default now()
);

-- Unsubscribe and "not interested" are final (rule 2). Checked before every send.
create table do_not_contact (
  email      text primary key,                      -- lower-cased intended recipient (the real contact)
  contact_id uuid references contacts(id),
  reason     text not null check (reason in ('unsubscribe', 'not_interested')),
  thread_id  uuid references threads(id),
  added_at   timestamptz not null default now()
);

-- One row: the worker's heartbeat and lock holder. /live shows "Agent: online · last check Xs ago".
create table agent_heartbeat (
  id          int primary key default 1 check (id = 1),
  host        text not null,
  started_at  timestamptz not null,
  beat_at     timestamptz not null,
  last_check_at timestamptz
);

alter table threads enable row level security;
alter table messages enable row level security;
alter table agent_readings enable row level security;
alter table agent_actions enable row level security;
alter table meetings enable row level security;
alter table do_not_contact enable row level security;
alter table agent_heartbeat enable row level security;
