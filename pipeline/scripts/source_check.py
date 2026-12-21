"""Temporary: which last30days sources answer from a GitHub runner? (Phase 2, Step 1)

Actions logs are public, so this prints only source names, states, counts and timings.
Raw results are not saved.
"""
import os
import sys
from pathlib import Path

import httpx
import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from pipeline.research.last30days import (KEYLESS_SOURCES, build_plan, company_args, person_args,  # noqa: E402
                                          run_tool)

PERSON_SOURCES = tuple(s for s in KEYLESS_SOURCES if s != "jobs")
conn = psycopg.connect(os.environ["DATABASE_URL"], prepare_threshold=None)
conn.read_only = True
rows = conn.execute(
    "select c.name, c.domain, ct.first_name, ct.last_name from contacts ct join companies c on c.id = ct.company_id "
    "where c.domain in ('kira-learning.com', 'hercules.app') order by c.domain").fetchall()
for n, (name, domain, first, last) in enumerate(rows, 1):
    person = f"{first} {last}"
    runs = [
        run_tool("company", company_args(name, domain), timeout_s=240,
                 plan=build_plan("company", f"{name} {domain}", f"What did {name} do in the last 30 days?",
                                 KEYLESS_SOURCES)),
        run_tool("person", person_args(person, name, domain), timeout_s=240, sources=PERSON_SOURCES,
                 plan=build_plan("person", f"{person} {name}", f"What has {person} published in the last 30 days?",
                                 PERSON_SOURCES)),
    ]
    for r in runs:
        print(f"company {n} {r.kind}: ok={r.ok} {r.seconds:.0f}s {r.error or ''}")
        for src, st in r.source_status.items():
            print(f"    {src}: {st.get('state')} ({st.get('items_returned')})")
    g = httpx.get("https://news.google.com/rss/search", timeout=20, follow_redirects=True,
                  params={"q": f'"{person}" when:30d', "hl": "en-US", "gl": "US", "ceid": "US:en"})
    print(f"company {n} google_news: {g.status_code} ({g.text.count('<item>')})")
