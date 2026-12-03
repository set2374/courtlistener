# Verified Supreme Court order intake

The Library qualifies the public order PDF and assembles one exact published
transcript per docket. This engine-side command accepts a bounded JSON batch
of those receipts. Use the deployment's existing verified filing source
overlay, including its model writer and reserved identity checks. This
command uses the existing storage and search paths.

Install cl_import_verified_scotus_orders.py alongside the verified native
filing commands. Enter a reviewed production maintenance window and hold
both the scheduled corpus and native sweep locks before changing the file or
configuration. Verify the deployed command hash. With the public corpus and
production source configuration available, run this read-only replay:

    python manage.py cl_import_verified_scotus_orders --batch verified.json

The batch must come from the Library's archive qualification, including the
source PDF digest, date, docket, original page, and verbatim disposition.
New dockets require the matching official public docket entry or an exact order
from the published attorney discipline list. Records that already match
exactly retain their existing IDs. Different same-day dispositions and
restricted or ambiguous dockets remain held.

After verifying the read-only replay, enable the Library's existing native
sweep with the reviewed source SHA-256. Only the scheduled worker should
invoke the write mode with the inherited corpus lock. It records a
checkpoint before writing and retains it until both the native search and
the authenticated Library reader confirm each publication. The command
does not promote a provider watermark.

To roll back, remove the Supreme Court intake pin under both locks before
removing the command. Preserve the published originals, coverage reports,
and checkpoints for review or replay.
