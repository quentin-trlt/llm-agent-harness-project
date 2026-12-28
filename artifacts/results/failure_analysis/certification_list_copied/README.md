# Failure: the model copied the whole certification list

Ollama run of 2026-12-27 with `qwen3:4b-instruct`, 25 scenarios, before the fix. Harness task success was
46 % on dev and 92 % on test.

The extraction prompt listed the catalogue's certification names so that the model would write « AB (bio) »
rather than « bio ». In many scenarios the model copied the five names into `certifications` although the buyer
asked for none (dev-01: `["AB (bio)", "AOP Charentes-Poitou", "BRCGS", "IFS Food", "Rainforest Alliance"]`). No
supplier holds all five, so `source_suppliers` kept an empty shortlist and the task abstained (trace events
`skill` / `qualify_request`, then `transition` source -> abstain "no compliant supplier"). The harness failed
safely: nothing was sent, but valid requests were not served.

Fix: `qualify_request` keeps a certification only when the request names it (`certification_in_request`), and
records every dropped one as a `validation_dropped` event. The buyer's default certification is always kept.
