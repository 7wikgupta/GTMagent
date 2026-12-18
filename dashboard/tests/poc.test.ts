import { test } from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { pickContact } from "../src/lib/poc.ts";

const cfg = JSON.parse(readFileSync(new URL("../src/generated/config.json", import.meta.url), "utf8"));
const cases = JSON.parse(readFileSync(new URL("../../pipeline/tests/fixtures/hunter_cases.json", import.meta.url), "utf8"));

for (const c of cases) {
  test(`POC picker: ${c.name}`, () => {
    const got = pickContact(c.emails, cfg);
    if (c.expect === null) assert.equal(got, null);
    else {
      assert.equal(got?.email, c.expect.email);
      assert.equal(got?.match_type, c.expect.match_type);
    }
  });
}
