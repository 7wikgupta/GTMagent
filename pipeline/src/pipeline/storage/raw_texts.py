"""Raw page texts for the fetcher comparison, gzipped in Supabase Storage (D33)."""
from __future__ import annotations

import gzip
import hashlib

import httpx

from ..log import log


class RawTextStore:
    def __init__(self, supabase_url: str, service_key: str, bucket: str, client: httpx.Client | None = None):
        self.base = supabase_url.rstrip("/") + "/storage/v1"
        self.bucket = bucket
        self.h = {"Authorization": f"Bearer {service_key}", "apikey": service_key}
        self.http = client or httpx.Client(timeout=30)

    def ensure_bucket(self) -> None:
        r = self.http.post(f"{self.base}/bucket", headers=self.h,
                           json={"id": self.bucket, "name": self.bucket, "public": False})
        if r.status_code not in (200, 201, 400, 409):  # 400/409 = already exists
            r.raise_for_status()

    def put(self, run_id: str, company_id: str, url: str, fetcher: str, text: str) -> str | None:
        if not text:
            return None
        key = hashlib.sha1(url.encode()).hexdigest()[:16]
        path = f"{run_id}/{company_id}/{key}.{fetcher}.txt.gz"
        try:
            r = self.http.post(f"{self.base}/object/{self.bucket}/{path}",
                               headers={**self.h, "Content-Type": "application/gzip", "x-upsert": "true"},
                               content=gzip.compress(text.encode("utf-8")))
            r.raise_for_status()
            return path
        except httpx.HTTPError as e:
            log.warn("raw_text_upload_failed", url=url, fetcher=fetcher, error=str(e)[:200])
            return None

    def put_object(self, path: str, text: str) -> bool:
        """Research output (D43). Logs no path or content: Actions logs are public."""
        try:
            r = self.http.post(f"{self.base}/object/{self.bucket}/{path}",
                               headers={**self.h, "Content-Type": "application/gzip", "x-upsert": "true"},
                               content=gzip.compress(text.encode("utf-8")))
            r.raise_for_status()
            return True
        except httpx.HTTPError as e:
            log.warn("research_raw_upload_failed", error=type(e).__name__)
            return False

    def delete(self, paths: list[str]) -> None:
        if not paths:
            return
        r = self.http.request("DELETE", f"{self.base}/object/{self.bucket}", headers=self.h,
                              json={"prefixes": paths})
        r.raise_for_status()
