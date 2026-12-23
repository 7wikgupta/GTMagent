-- Phase 3: review, test-inbox sending, capture, lessons and retrieval.
-- The locked Phase 2 draft *is* the raw draft: feedback records point at it and never copy it (D55).

create extension if not exists vector;

-- ── Drafts: review status, and one linked redraft after a reject (D74) ──────
alter table drafts drop constraint drafts_contact_id_key;
alter table drafts add constraint drafts_status_check check (status in
  ('pending', 'sent_approved', 'sent_edited', 'rejected', 'send_failed'));
-- Set only when the draft is created, so the Phase 2 lock (only `status` may change) still holds.
alter table drafts add column replaces_draft_id uuid references drafts(id);
create unique index drafts_one_redraft on drafts (replaces_draft_id) where replaces_draft_id is not null;
create index drafts_contact_idx on drafts (contact_id, created_at);
create index drafts_status_idx on drafts (status, created_at);

alter table draft_jobs add column replaces_draft_id uuid references drafts(id);

create function drafts_limit() returns trigger language plpgsql as $$
begin
  if (select count(*) from drafts where contact_id = new.contact_id) >= 2 then
    raise exception 'at most 2 drafts per contact';
  end if;
  if new.replaces_draft_id is not null and not exists (
       select 1 from drafts where id = new.replaces_draft_id and contact_id = new.contact_id and status = 'rejected') then
    raise exception 'a redraft must replace a rejected draft for the same contact';
  end if;
  if new.replaces_draft_id is null and exists (select 1 from drafts where contact_id = new.contact_id) then
    raise exception 'this contact already has a draft';
  end if;
  return new;
end $$;
create trigger drafts_limit before insert on drafts for each row execute function drafts_limit();

-- When a reviewer first opened a draft (review time = submitted - opened).
create table review_opens (
  draft_id   uuid not null references drafts(id) on delete cascade,
  user_id    uuid not null references users(id),
  opened_at  timestamptz not null default now(),
  primary key (draft_id, user_id)
);

-- ── Capture: one row per reviewed draft ──────────────────────────────────────
create table feedback_records (
  id                   uuid primary key default gen_random_uuid(),
  draft_id             uuid not null unique references drafts(id),
  company_id           uuid not null references companies(id),
  contact_id           uuid not null references contacts(id),
  draft_job_id         uuid not null references draft_jobs(id),
  research_run_id      uuid references research_runs(id),
  run_id               uuid references runs(id),          -- the Phase 1 run that last assessed the company
  -- after (the raw subject and body are the draft's own, read through feedback_records_v)
  final_subject        text,
  final_body           text,
  action               text not null check (action in ('approved', 'edited', 'rejected')),
  reason               text check (reason in ('too_generic', 'wrong_tone', 'factually_wrong', 'too_long',
                                              'wrong_angle', 'wrong_person', 'typo_formatting', 'other')),
  note                 text,
  -- DP5: is it a real signal?
  cosmetic             boolean not null default false,
  cosmetic_source      text check (cosmetic_source in ('reviewer', 'rule')),
  gemini_cosmetic      boolean,                            -- Gemini's suggestion, logged for the eval
  change_labels        jsonb not null default '[]',
  sentence_changes     jsonb not null default '[]',
  diff                 jsonb not null,
  scored_words_raw     integer not null,
  scored_words_final   integer not null,
  words_changed_share  numeric(5, 4) not null check (words_changed_share between 0 and 1),
  disagreement_score   numeric(5, 2) not null check (disagreement_score between 0 and 100),
  -- recipient (a lesson about who to contact, not about the writing; never in the score)
  original_recipient   jsonb not null,
  final_recipient      jsonb not null,
  recipient_change     text not null default 'none' check (recipient_change in ('none', 'address_only', 'different_person')),
  -- context for matching later, copied from the draft and trace at review time
  contact_level        text not null,                      -- 'fallback' when the contact matched no level
  stage                text not null,
  angle                text not null,
  context              jsonb not null,
  edit_checks          jsonb not null default '{}',
  -- lesson (filled in after the send by the feedback job)
  lesson_status        text not null check (lesson_status in ('pending', 'done', 'none', 'flagged', 'failed')),
  lesson               text,
  lesson_source        text not null default 'inferred' check (lesson_source in ('inferred', 'team')),
  lesson_edited_by     text,
  lesson_flag          text,
  lesson_meta          jsonb not null default '{}',
  embedding            vector(768),
  search_text          tsvector,
  -- reviewer
  reviewer_id          uuid not null references users(id),
  reviewer_role        text not null check (reviewer_role in ('client', 'team')),
  review_opened_at     timestamptz,
  review_submitted_at  timestamptz not null default now(),
  check ((action = 'rejected') = (final_subject is null and final_body is null)),
  check (action = 'approved' and recipient_change = 'none' or (reason is not null and note is not null)),
  check (action <> 'approved' or disagreement_score = 0),
  check (action <> 'rejected' or disagreement_score = 100)
);
create index feedback_retrieval_idx on feedback_records (contact_level, review_submitted_at)
  where action in ('edited', 'rejected') and not cosmetic and lesson is not null;
create index feedback_embedding_idx on feedback_records using hnsw (embedding vector_cosine_ops);
create index feedback_search_idx on feedback_records using gin (search_text);

-- What the reviewer saw and decided can never change. Only the lesson step's columns may be filled in later,
-- and Gemini may only turn `cosmetic` on for a small edit, never off.
create function feedback_locked() returns trigger language plpgsql as $$
declare
  free text[] := array['lesson_status', 'lesson', 'lesson_source', 'lesson_edited_by', 'lesson_flag', 'lesson_meta',
                       'embedding', 'search_text', 'change_labels', 'gemini_cosmetic', 'cosmetic', 'cosmetic_source'];
begin
  if (to_jsonb(new) - free) <> (to_jsonb(old) - free) then
    raise exception 'feedback records are locked once saved';
  end if;
  if old.cosmetic and not new.cosmetic then
    raise exception 'a cosmetic edit stays cosmetic';
  end if;
  return new;
end $$;
create trigger feedback_records_locked before update on feedback_records
  for each row execute function feedback_locked();

-- The before-and-after, with the raw side read from the locked draft (no copy to drift).
create view feedback_records_v as
  select f.*, d.subject as raw_subject, d.body as raw_body
  from feedback_records f join drafts d on d.id = f.draft_id;

-- The combination that produced each email, so a reply can be credited to it later.
create table email_variants (
  id               uuid primary key default gen_random_uuid(),
  draft_id         uuid not null unique references drafts(id),
  feedback_id      uuid not null unique references feedback_records(id),
  prompt_version   text not null,
  model            text not null,
  angle            text not null,
  signal_id        text,
  hook_type        text not null,          -- person | company | evidence_only
  value_point_id   text not null,
  proof_point_id   text,
  stage            text not null,
  contact_level    text not null,
  lessons_used     jsonb not null default '[]',
  redraft_of       uuid references drafts(id),
  edited           boolean not null,
  created_at       timestamptz not null default now()
);

-- ── Sending (test inbox only, D54) ───────────────────────────────────────────
create table email_sends (
  id                   uuid primary key default gen_random_uuid(),
  draft_id             uuid not null unique references drafts(id),     -- one send per draft
  feedback_id          uuid not null unique references feedback_records(id),
  intended_recipient   text not null,          -- the real address: stored here, never put in the email
  intended_name        text not null,
  sent_to              text not null,          -- always the test inbox
  from_address         text not null,
  reply_to             text not null,
  message_id           text not null unique,   -- our own, reused on a retry
  subject              text not null,
  body                 text not null,
  state                text not null default 'sending' check (state in ('sending', 'sent', 'failed')),
  attempts             integer not null default 1,
  error                text,
  provider_response    text,
  sent_at              timestamptz,
  created_at           timestamptz not null default now(),
  updated_at           timestamptz not null default now()
);

-- ── Test inbox setting (D60) ─────────────────────────────────────────────────
create table app_settings (
  key         text primary key,
  value       text not null,
  updated_by  text not null,
  updated_at  timestamptz not null default now()
);
create table test_inbox_changes (
  id           bigserial primary key,
  old_address  text,
  new_address  text not null,
  changed_by   text not null,
  changed_at   timestamptz not null default now()
);
create table test_inbox_checks (
  id          bigserial primary key,
  address     text not null,
  sent_by     text not null,
  ok          boolean not null,
  error       text,
  message_id  text,
  sent_at     timestamptz not null default now()
);

-- ── Evals: DP4 retrieval logs and judgments, DP5 labels ─────────────────────
create table retrieval_logs (
  id           uuid primary key default gen_random_uuid(),
  draft_id     uuid not null references drafts(id) on delete cascade,
  trigger      text not null check (trigger in ('draft_job', 'debug')),
  query_text   text not null,
  params       jsonb not null,
  candidates   jsonb not null,      -- every record that passed the filter, with both ranks and scores
  results      jsonb not null,      -- the final top k
  applied      boolean not null default false,   -- true only once Apply exists (D75)
  created_at   timestamptz not null default now()
);
create index retrieval_logs_draft_idx on retrieval_logs (draft_id, created_at desc);

create table retrieval_judgments (
  retrieval_log_id  uuid not null references retrieval_logs(id) on delete cascade,
  feedback_id       uuid not null references feedback_records(id),
  relevant          boolean not null,
  judged_by         text not null,
  judged_at         timestamptz not null default now(),
  primary key (retrieval_log_id, feedback_id)
);

create table edit_labels (
  feedback_id     uuid primary key references feedback_records(id),
  label           text not null check (label in ('meaningful', 'noise')),
  labels_correct  boolean,          -- does the team agree with the change labels?
  labelled_by     text not null,
  labelled_at     timestamptz not null default now()
);

alter table review_opens enable row level security;
alter table feedback_records enable row level security;
alter table email_variants enable row level security;
alter table email_sends enable row level security;
alter table app_settings enable row level security;
alter table test_inbox_changes enable row level security;
alter table test_inbox_checks enable row level security;
alter table retrieval_logs enable row level security;
alter table retrieval_judgments enable row level security;
alter table edit_labels enable row level security;
