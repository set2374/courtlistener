"""Apply an enumerated set of record changes to Elasticsearch incrementally.

Why this exists
---------------
`cl_index_parent_and_child_docs` is a BACKFILL tool. Its only scoping flag is
`--pk-offset`, which is a starting floor: there is no upper bound and no
id-list option, so every invocation rewrites each document from the offset to
the top of the corpus. Each rewrite is an `_op_type: "index"` full replace
assembled by `prepare()` from PostgreSQL, and no `prepare_embeddings` exists,
so a rewritten document is written complete in every field the indexer knows
about and simply does not carry an `embeddings` value. Nested fields are not
merged on an index operation, so the previous vector goes with the previous
document.

That is correct behaviour for standing up an index from empty. It is the wrong
tool for incremental maintenance, and the difference is invisible when changes
arrive in ascending id order: new records carry the highest ids, so the floor
sits at the top of the corpus and the sweep looks like a delta. A repair pass
that re-applies one old record drops the floor to the bottom and rewrites
everything above it. In one such run this stripped roughly 6.6M vectors and
forced a re-download of 8,638,532 embeddings from S3 to repair a change set of
a few thousand rows.

Deployments that write to PostgreSQL in bulk with raw SQL cannot rely on the
`post_save` signals that normally drive `cl.lib.es_signal_processor`, and the
one non-signal reconciliation mode, `--update-from-event-tables`, covers only
`search.Docket`, `search.DocketEntry` and `search.RECAPDocument`. This command
fills that gap for opinions and clusters without introducing any new indexing
logic:

  * a document already in Elasticsearch takes a partial `Document.update()`
    carrying the prepared field values minus the structural fields. A partial
    update writes only the fields it names, so the nested `embeddings` value is
    left exactly as it was. This is the same call `update_es_document` ends in.
  * a document not yet present takes `es_save_document`, the ordinary create
    path. A new document has no vector to lose.

Blast radius is therefore bounded by the size of the change set, and stripping
is structurally impossible rather than merely unlikely.

Child documents move between parents
------------------------------------

An opinion is a CHILD of its cluster. A child is addressed by `_id` plus the
routing of its parent, so `get_doc_from_es` -- which computes the routing from
the instance's CURRENT `cluster_id` -- performs exactly one lookup, under the
parent the record has now. When upstream recombines a lead opinion and its
concurrence into a single combined opinion it moves the opinion to a different
cluster, and that single lookup misses the copy still filed under the previous
parent. The command then took its create path and wrote a SECOND document with
the same `_id` under the new routing, while the old one stayed where it was --
holding the vector, because `prepare()` cannot populate embeddings and the new
copy therefore has none. Semantic search kept finding the opinion under the
case it no longer belongs to.

So before updating or creating, every copy of a child is addressed regardless of
routing: a search on the index for this relation and this id returns each copy
with its `_routing`. A copy under a routing other than the current one is stale.
Its vector, if it holds one and the current copy does not, is written onto the
current copy -- the one and only place this module names `embeddings` in an
update -- and the stale copy is then deleted by `_id` AND routing, which is the
only way to address a child. Ordering is deliberate: the current copy is written
first and the stale copy deleted last, so an interruption leaves a duplicate
rather than a hole.

A routing label is not an identity. The index resolves a routed GET, update or
delete to a SHARD and then looks the `_id` up within it; the stored routing is
not checked. When the old and new parents land on the same shard there is only
ONE physical document, stored under the old routing: the routed GET under the
new routing finds it, and the search reports it as a copy under the old routing.
Treating it as both "current" and "stale" updated it and then deleted it -- the
only copy. So a GET hit whose STORED routing differs from the current one is
that same document: it is rewritten under the current routing by the ordinary
create path (an index op with the same `_id` on the same shard replaces it in
place and records the new routing), its vector is carried back on, and it is
never deleted. Only a copy on a different shard is a separate document.

`--repair-duplicates` applies the same reconciliation to the index as a whole
rather than to an enumerated change set: it finds every id carrying more than
one document, reconciles each against the corpus's current parent, reindexes
any id from the given file that has no document at all, and reports what it
did. It is idempotent and supports `--dry-run`.

A dry run performs no write of any kind. That holds only because this module
never calls the engine's `get_doc_from_es`, which creates the document it is
asked to look up when it finds none. `lookup_current_copy` addresses the
document the same way and only reads.

Usage
-----
    manage.py cl_sync_incremental_docs \
        --opinion-ids litigus/semantic/sync-<run>-opinion-ids.txt \
        --cluster-ids litigus/semantic/sync-<run>-cluster-ids.txt \
        --report      litigus/semantic/sync-<run>-report.json

    manage.py cl_sync_incremental_docs --repair-duplicates \
        --opinion-ids litigus/semantic/corpus-opinion-ids.txt \
        --report      litigus/semantic/repair-<run>-report.json \
        [--dry-run]

Paths are relative to MEDIA_ROOT, matching how `cl_index_embeddings` addresses
its inventory file. Id files are newline-delimited primary keys. The command
exits non-zero if any document errored, or if the vectored count fell while it
ran -- a backstop against a future change reintroducing a full replace.

That count is an EXACT count of DOCUMENTS holding a vector, by nested-exists.
Counting distinct opinion ids would express coverage more directly, since two
documents for one opinion are one opinion's worth of coverage, but the only
way to count distinct ids at this scale is `cardinality`, which is a
HyperLogLog++ ESTIMATE: its precision threshold caps at 40,000 against roughly
nine million distinct ids, so it carries percent-level error and is not
monotonic as documents arrive. That error is larger than a nightly change set,
which would both hide a genuine loss and fail runs that lost nothing. A guard
built on an estimate is not a guard.

So the count stays exact and the arithmetic absorbs the difference. Deleting a
stale copy that held a vector lowers the count by one; carrying a vector onto a
current copy that had none raises it by one; nothing else on this path moves it,
because an ordinary partial update never names `embeddings` and a created
document has no vector yet. The run therefore asserts

    after >= before - stale_vectored_copies_deleted
                    + vectors_carried_to_unvectored_current

and reports all four numbers. `>=` rather than `==` tolerates another writer
adding vectors concurrently; one unexplained vector fewer still fails the run.
"""

import json
import re
import traceback
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime, timezone
from hashlib import sha256
from itertools import groupby
from pathlib import Path

from django.conf import settings
from django.core.management import CommandError
from django.db.models import Exists, OuterRef
from django.db.models.functions import Substr
from django.test.utils import override_settings
from elasticsearch import ApiError, NotFoundError, TransportError
from elasticsearch.dsl import Document, Q

from cl.lib.command_utils import VerboseCommand, logger
from cl.search.documents import OpinionClusterDocument, OpinionDocument
from cl.search.models import Opinion, OpinionCluster
from cl.search.tasks import es_save_document, get_es_doc_id_and_parent_id

# Fields describing a document's identity or placement rather than its content.
# A partial update must never write these.
#   embeddings    - the provider vectors this command exists to protect.
#                   prepare() cannot populate them, so naming the key at all
#                   would blank them.
#   cluster_child - the parent/child JoinField. Rewriting it breaks the join.
STRUCTURAL_FIELDS = ("embeddings", "cluster_child")

# Targets whose documents are CHILDREN of another document, mapped to the join
# relation name and the instance attribute holding their routing. A child is the
# only kind of document whose address can change without its id changing, which
# is what makes a copy under a previous routing reachable by search and by
# nothing else.
CHILD_TARGETS = {"search.Opinion": ("opinion", "cluster_id")}

# One record should own exactly one document. A reparenting chain of any
# plausible length fits well inside this; a record that somehow exceeded it is
# reported rather than silently truncated.
MAX_COPIES_PER_RECORD = 100

TARGETS = (
    # (label, id option, model, ES document, app label)
    # Parents first: an opinion's create path resolves its cluster, so a
    # freshly-added cluster should already be present when its opinions index.
    ("clusters", "cluster_ids", OpinionCluster, OpinionClusterDocument, "search.OpinionCluster"),
    ("opinions", "opinion_ids", Opinion, OpinionDocument, "search.Opinion"),
)


def read_ids(media_relative_path: str) -> list[int]:
    """Read newline-delimited ids from a MEDIA_ROOT-relative file."""
    path = Path(settings.MEDIA_ROOT) / media_relative_path
    if not path.exists():
        raise CommandError(f"id file does not exist: {path}")
    ids = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                ids.append(int(line))
            except ValueError as exc:
                raise CommandError(
                    f"{path}:{line_number} is not an integer id: {line!r}"
                ) from exc
    # Deterministic: the same input does the same work in the same order, so a
    # rerun is a no-op rather than a different traversal.
    return sorted(set(ids))


def docket_recovery_index():
    """Identify the physical index and every primary's last applied operation."""
    try:
        stats = OpinionDocument._index.stats(
            metric="docs", level="shards",
            filter_path=(
                "_shards.failed,indices.*.uuid,indices.*.shards.*.routing,"
                "indices.*.shards.*.seq_no.max_seq_no"
            ),
        )
        if stats["_shards"]["failed"] != 0:
            return None
        (detail,) = stats["indices"].values()
        primaries = {}
        for shard, copies in detail["shards"].items():
            (primary,) = [copy for copy in copies if copy["routing"]["primary"] is True]
            sequence = primary["seq_no"]["max_seq_no"]
            node = primary["routing"]["node"]
            if type(sequence) is not int or not node:
                return None
            primaries[shard] = {"node": node, "max_seq_no": sequence}
        if primaries and detail["uuid"]:
            return {"uuid": detail["uuid"], "primaries": primaries}
    except (ApiError, TransportError, KeyError, TypeError, ValueError):
        # Report reuse is optional when the index metadata is unavailable.
        logger.info("Docket report recovery metadata unavailable", exc_info=True)
    return None


def vectored_count() -> int:
    """Count documents holding a vector, by nested-exists.

    A count of ALL documents says nothing about vector coverage, because a
    stripped document still counts, so this counts only documents the
    nested-exists query matches. It is an EXACT count, and it has to be: the
    backstop compares before against after, so any error in the count is error
    in the guard. `cardinality` on the opinion id would express coverage
    more directly, but it is a HyperLogLog++ estimate whose precision threshold
    caps at 40,000 against roughly nine million distinct ids -- a few percent of
    noise, not monotonic as documents arrive. That noise is larger than a
    nightly change set, so it would both hide a real loss and invent imaginary
    ones. An exact count of a slightly wrong unit, corrected arithmetically for
    this command's own deletions, is a guard; an approximate count of the right
    unit is not.
    """
    return (
        OpinionDocument.search()
        .query(
            "nested",
            path="embeddings",
            query=Q("exists", field="embeddings.embedding"),
        )
        .count()
    )


def expected_vectored_floor(before: int, deleted: int, carried: int) -> int:
    """The lowest vectored-document count this run can legitimately leave.

    Counting documents means this command's own repairs move the number: every
    stale copy it deletes that held a vector removes one vectored document, and
    every carry onto a current copy that had none adds one back. Nothing else
    on this path changes the number -- an ordinary partial update never names
    `embeddings`, and a created document has no vector yet. So the exact
    expectation is `before - deleted + carried`, and the guard asserts the run
    landed at or above it. `>=` rather than `==` tolerates a concurrent writer
    adding vectors while this runs; a DROP of even one unexplained vector
    still fails.
    """
    return before - deleted + carried


def bump(stats, key: str, amount: int = 1) -> None:
    """Accumulate a counter when the caller asked for one."""
    if stats is not None:
        stats[key] = stats.get(key, 0) + amount


def find_child_copies(es_document, relation: str, pk: int) -> list:
    """Every document for this child, under any routing.

    A routed GET can only ever see the copy under the parent the record has
    now. A search is not routed, so it sees them all, and each hit carries
    the `_routing` needed to address it.
    """
    response = (
        es_document.search()
        .query(Q("term", cluster_child=relation) & Q("term", id=pk))
        .source(["embeddings"])
        .extra(size=MAX_COPIES_PER_RECORD)
        .execute()
    )
    hits = list(response)
    if len(hits) >= MAX_COPIES_PER_RECORD:
        logger.warning(
            "%s %s has at least %s index documents; reconciling the first page "
            "only. Re-run until the count settles.",
            relation,
            pk,
            MAX_COPIES_PER_RECORD,
        )
    return hits


def single_current_copies(es_document, relation, routing_by_id) -> set[int]:
    """Identify ordinary copies using one complete, metadata-only batch search."""
    if not routing_by_id:
        return set()
    try:
        response = (
            es_document.search()
            .filter("term", cluster_child=relation)
            .filter("terms", id=list(routing_by_id))
            .source(["id"])
            .extra(size=len(routing_by_id) * 2, track_total_hits=True)
            .execute()
        )
    except (ApiError, TransportError):
        logger.warning("Could not verify batch routing metadata. Checking records individually.")
        return set()
    if not response.success():
        return set()
    hits = response.hits
    if hits.total.relation != "eq" or hits.total.value != len(hits):
        return set()

    seen, current = set(), set()
    for hit in hits:
        pk = hit.to_dict().get("id")
        if type(pk) is not int or pk not in routing_by_id:
            return set()
        routing = getattr(hit.meta, "routing", None)
        if pk in seen:
            current.discard(pk)
        elif routing is not None and str(routing) == str(routing_by_id[pk]):
            current.add(pk)
        seen.add(pk)
    return current


def hit_embeddings(hit):
    """The nested vector carried by one hit, or None."""
    return hit.to_dict().get("embeddings") or None


def partition_copies(hits, routing) -> tuple:
    """Split copies into (vector rescued from a stale copy, stale copies).

    The rescued vector is discarded when the current copy already holds one:
    the point is to stop a vector being deleted with the document under it,
    never to overwrite a live value.
    """
    current_holds_vector = False
    stale = []
    rescued = None
    for hit in hits:
        hit_routing = getattr(hit.meta, "routing", None)
        if hit_routing is None:
            # A child is written with its parent's routing, so this should not
            # occur. Deleting a document we cannot address is not possible and
            # guessing its routing is worse than leaving it.
            logger.warning("index copy of %s carries no routing; left in place", hit.meta.id)
            continue
        if str(hit_routing) == str(routing):
            current_holds_vector = bool(hit_embeddings(hit))
            continue
        stale.append(hit)
        if rescued is None:
            rescued = hit_embeddings(hit)
    return (None if current_holds_vector else rescued), stale


def lookup_current_copy(es_document, instance):
    """The document under the record's current routing, or None. Never writes.

    The engine's `get_doc_from_es` is not a lookup. On a miss it prepares the
    document and SAVES it before returning None, so any caller that treats
    None as "absent, decide later" has already created the document by the
    time it decides. That made `--dry-run` create every missing document it
    was asked to report on, and made the ordinary create path write each new
    document twice -- once inside the lookup and once through
    `es_save_document`.

    This performs the same addressing the engine does, through the engine's
    own `get_es_doc_id_and_parent_id`, and the same routed GET, and stops
    there. Every write in this module is therefore one this module chose to
    make, which is what lets `dry_run` mean what it says.
    """
    doc_id, parent_id = get_es_doc_id_and_parent_id(es_document, instance)
    try:
        # Keep the real stored routing and optimistic concurrency metadata.
        # Without stored_fields, suppressing _source also suppresses _routing.
        return es_document.get(
            id=doc_id, routing=parent_id, source=False, stored_fields=["_routing"]
        )
    except NotFoundError:
        return None


def stored_routing(es_doc, default):
    """The routing a fetched document is actually stored under.

    A routed GET only picks the shard, so the document it returns may be filed
    under another parent's routing that shares the shard. The response says
    which; a response that does not is taken at the routing asked for.
    """
    routing = getattr(es_doc.meta, "routing", None)
    return default if routing is None else routing


def carry_embeddings(es_document, instance, embeddings) -> None:
    """Write a rescued vector onto the current copy.

    The one place this module names `embeddings` in an update. Every other
    update must not: `prepare()` cannot populate the key, so naming it there
    blanks the vector. Here the value is the one just read off the copy that is
    about to be deleted, so the vector moves with the record instead of dying
    with its old address.
    """
    es_doc = lookup_current_copy(es_document, instance)
    if es_doc is None:
        raise RuntimeError(
            f"{instance.pk}: no document under the current routing after its "
            "write, so the vector rescued from the stale copy has nowhere to "
            "go. Refusing to delete the copy that still holds it."
        )
    Document.update(
        es_doc,
        embeddings=embeddings,
        refresh=settings.ELASTICSEARCH_DSL_AUTO_REFRESH,
    )


def sync_one(
    instance, es_document, app_label: str, stats=None, dry_run: bool = False,
    *, single_current_copy: bool = False,
) -> str:
    """Update an existing document in place, or create it if absent.

    For a child target the record's whole set of copies is read first, so a
    copy left behind under a previous parent is reconciled rather than
    duplicated. The current copy is written before any stale copy is deleted:
    an interruption then leaves a duplicate, which this command can repair,
    rather than no document at all.
    """
    child = CHILD_TARGETS.get(app_label)
    rescued, stale = None, []
    es_doc = lookup_current_copy(es_document, instance) if single_current_copy else None
    if child is not None:
        relation, routing_attr = child
        routing = getattr(instance, routing_attr)
        # A complete batch result can skip vector reads only when a realtime
        # lookup still confirms the current route. All other cases use the
        # original all-routing search and vector rescue path.
        if (
            not single_current_copy
            or es_doc is None
            or str(getattr(es_doc.meta, "routing", None)) != str(routing)
        ):
            rescued, stale = partition_copies(
                find_child_copies(es_document, relation, instance.pk), routing
            )
    if not single_current_copy:
        es_doc = lookup_current_copy(es_document, instance)

    same_shard = False
    if child is not None and es_doc is not None:
        found_routing = stored_routing(es_doc, routing)
        if str(found_routing) != str(routing):
            # The GET under the new routing reached the old document on a
            # shared shard. It is the stale copy AND the current one, so it is
            # rewritten under the current routing and never deleted.
            same_shard = True
            for hit in [h for h in stale if str(h.meta.routing) == str(found_routing)]:
                stale.remove(hit)
                if hit_embeddings(hit):
                    # The rewrite drops this vector (prepare() cannot populate
                    # it), exactly as deleting it would; the carry restores it.
                    bump(stats, "stale_vectored_copies_deleted")
            es_doc = None

    if es_doc is None:
        if not dry_run:
            es_save_document.apply(
                args=[instance.pk, app_label, es_document.__name__],
                kwargs={"skip_percolator_request": True},
            )
            # The create used to happen twice, once as a side effect of the
            # engine's lookup, so a create that silently did nothing here was
            # invisible. `apply()` stores a task's exception on its result
            # rather than raising it, so read the document back: a GET is
            # realtime and needs no refresh.
            if lookup_current_copy(es_document, instance) is None:
                raise RuntimeError(
                    f"{instance.pk}: es_save_document ran but no document "
                    "exists under the current routing"
                )
        status = "created"
    else:
        fields = es_document().prepare(instance)
        for key in STRUCTURAL_FIELDS:
            fields.pop(key, None)
        if not fields:
            status = "skipped"
        else:
            if not dry_run:
                Document.update(
                    es_doc,
                    **fields,
                    refresh=settings.ELASTICSEARCH_DSL_AUTO_REFRESH,
                )
            status = "updated"

    if same_shard:
        bump(stats, "same_shard_reparented")
    if stale or same_shard:
        bump(stats, "reparented")
        if rescued is not None:
            # partition_copies only returns a vector when the current copy has
            # none, so this always adds one vectored document.
            if not dry_run:
                carry_embeddings(es_document, instance, rescued)
            bump(stats, "vectors_carried_to_unvectored_current")
        for hit in stale:
            if not dry_run:
                # A child is addressed by _id AND routing. The id alone names
                # the copy under the current parent, which is the one to keep.
                Document.delete(
                    hit,
                    routing=hit.meta.routing,
                    refresh=settings.ELASTICSEARCH_DSL_AUTO_REFRESH,
                )
            bump(stats, "stale_copies_deleted")
            # Counted separately because the backstop counts DOCUMENTS: this is
            # the one deletion on this path that lowers the vectored count, and
            # the guard has to know how far it may legitimately fall.
            if hit_embeddings(hit):
                bump(stats, "stale_vectored_copies_deleted")

    # Invariant: a child this call processed leaves with its document stored
    # under the current routing. On 2026-09-19 and 2026-09-23 opinions counted
    # "updated" had no document afterwards: a same-shard reparent updated the
    # one document and then deleted it as stale (handled above). The stored
    # routing is checked too, because a GET on a shared shard also finds a
    # document still filed under the old one. sync_batch records a failure
    # here per id.
    if child is not None and not dry_run:
        current = lookup_current_copy(es_document, instance)
        if current is None or str(stored_routing(current, routing)) != str(routing):
            raise RuntimeError(
                f"{instance.pk}: no document under current routing {routing} "
                f"when sync_one returned (path={status}, stale copies "
                f"deleted={len(stale)}, vector carried={rescued is not None})"
            )
    return status


def duplicated_child_ids(es_document, relation: str, page_size: int) -> list[int]:
    """Ids carrying more than one document.

    A composite aggregation because it is the only terms aggregation that
    paginates, so the scan is bounded in memory whatever the corpus size. It
    has no `min_doc_count`, so the "more than one" test is applied to each page
    as it arrives, since the pages have to be fetched either way.
    """
    duplicated: list[int] = []
    after = None
    while True:
        search = (
            es_document.search()
            .query("term", cluster_child=relation)
            .extra(size=0)
        )
        options = {
            "sources": [{"id": {"terms": {"field": "id"}}}],
            "size": page_size,
        }
        if after is not None:
            options["after"] = after
        search.aggs.bucket("copies", "composite", **options)
        page = search.execute().aggregations.copies.to_dict()
        buckets = page.get("buckets") or []
        duplicated.extend(
            int(bucket["key"]["id"]) for bucket in buckets if bucket["doc_count"] > 1
        )
        after = page.get("after_key")
        if not buckets or after is None:
            return duplicated


def missing_child_ids(es_document, relation: str, ids: list[int], batch: int = 1000) -> list[int]:
    """Ids from the corpus that have no document at all.

    One aggregation per batch answers "which of these are present", so the cost
    is a request per `batch` ids rather than a request per id.
    """
    missing: list[int] = []
    for start in range(0, len(ids), batch):
        chunk = ids[start : start + batch]
        search = (
            es_document.search()
            .query(Q("term", cluster_child=relation) & Q("terms", id=chunk))
            .extra(size=0)
        )
        search.aggs.bucket("present", "terms", field="id", size=len(chunk))
        page = search.execute().aggregations.present.to_dict()
        present = {int(bucket["key"]) for bucket in page.get("buckets") or []}
        missing.extend(pk for pk in chunk if pk not in present)
    return missing


def superseded_opinion_ids() -> list[int]:
    """Return DB rows the native indexer intentionally excludes."""
    return list(
        Opinion.objects.filter(main_version_id__isnull=False)
        .order_by("pk")
        .values_list("pk", flat=True)
    )


def prune_superseded_opinions(es_document, ids: list[int]) -> dict:
    """Delete every indexed copy of an opinion that points at a main version."""
    relation = CHILD_TARGETS["search.Opinion"][0]
    counts = {
        "requested": len(ids),
        "documents_found": 0,
        "stale_copies_deleted": 0,
        "stale_vectored_copies_deleted": 0,
        "failed": 0,
    }
    failures = []
    for pk in ids:
        try:
            hits = find_child_copies(es_document, relation, pk)
            counts["documents_found"] += len(hits)
            for hit in hits:
                routing = getattr(hit.meta, "routing", None)
                if routing is None:
                    raise RuntimeError(
                        f"{pk}: superseded opinion copy carries no routing; "
                        "refusing an unaddressed delete"
                    )
                Document.delete(
                    hit,
                    routing=routing,
                    refresh=settings.ELASTICSEARCH_DSL_AUTO_REFRESH,
                )
                counts["stale_copies_deleted"] += 1
                if hit_embeddings(hit):
                    counts["stale_vectored_copies_deleted"] += 1
        except Exception as exc:  # noqa: BLE001 - recorded, then reported
            logger.exception("Failed to prune superseded opinion %s", pk)
            failures.append(
                {
                    "id": pk,
                    "error": f"{type(exc).__name__}: {exc}",
                    "traceback": traceback.format_exc(),
                }
            )
    counts["failed"] = len(failures)
    if failures:
        counts["failures"] = failures[:20]
    return counts


def publication_documents(ids):
    """Read exact index copies without returning opinion text or vectors."""
    copies = {doc_id: [] for doc_id in ids}
    for offset in range(0, len(ids), 250):
        batch = ids[offset : offset + 250]
        result = (
            OpinionDocument.search()
            .filter("ids", values=batch)
            .source(["status", "court_id", "cluster_child"])
            .extra(size=len(batch) * 4, track_total_hits=True)
            .execute()
        )
        if result.hits.total.relation != "eq" or len(result) != result.hits.total.value:
            raise CommandError("Publication status search returned incomplete index copies")
        for hit in result:
            copies[str(hit.meta.id)].append(hit)
    return copies


def publication_identity(hit, routing, court):
    """Require the stored route and join to match the canonical relationship."""
    field = hit.to_dict()
    relation = field.get("cluster_child")
    found_route = getattr(hit.meta, "routing", None)
    if field.get("court_id") != court:
        return False
    if routing is None:
        return relation == "opinion_cluster" and found_route is None
    return (
        str(found_route) == str(routing)
        and isinstance(relation, dict)
        and relation.get("name") == "opinion"
        and str(relation.get("parent")) == str(routing)
    )


HAWAII_COURT_STAMPS = {"haw": "Supreme Court", "hawapp": "Intermediate Court of Appeals"}
HAWAII_PUBLICATION_NOTICE = re.compile(
    r"\A\s*NOT\s+FOR\s+PUBLICATION\s+IN\s+WEST['’]S\s+"
    r"HAWAI[ʻ‘’'#\s]*I\s+REPORTS\s+(?:AND|OR)\s+(?:THE\s+)?PACIFIC\s+REPORTER\b",
    re.IGNORECASE,
)
HAWAII_PUBLISHER_PDF = re.compile(
    r"https://www\.courts\.state\.hi\.us/wp-content/uploads/[0-9]{4}/[0-9]{2}/[A-Za-z0-9_.-]+\.pdf"
)


def hawaii_unpublished_original(header, url, court, docket, filed):
    notice = HAWAII_PUBLICATION_NOTICE.match(header or "")
    if not notice or not HAWAII_PUBLISHER_PDF.fullmatch(url or ""):
        return False
    docket = docket.upper()
    if not re.fullmatch(rf"{re.escape(docket)}(?:[A-Z_.-][A-Z0-9_.-]*)?\.PDF", url.rsplit("/", 1)[-1].upper()):
        return False
    stamp = header[notice.end():].split("\f", 1)[0].split("Dkt.", 1)[0].upper()
    expected = HAWAII_COURT_STAMPS.get(court)
    # The native privacy policy may mask the digits in the extracted stamp.
    # The exact docket is independently bound by the official PDF filename.
    masked = re.sub(r"[0-9]", "X", docket)
    docket_in_stamp = re.search(rf"(?<![\w-])(?:{re.escape(docket)}|{re.escape(masked)})(?![\w-])", stamp)
    return (
        expected is not None and "ELECTRONICALLY FILED" in stamp and expected.upper() in stamp
        and docket_in_stamp is not None and filed.strftime("%d-%b-%Y").upper() in stamp
    )


def reconcile_publisher_publication(opinion_ids, cluster_ids=(), *, dry_run=False):
    """Apply the issuing court's express status to exact, index-private originals."""
    targets = set(cluster_ids)
    court_scope = {"cluster__docket__court_id__in": HAWAII_COURT_STAMPS}
    for start in range(0, len(opinion_ids), 2000):
        ids = opinion_ids[start:start + 2000]
        targets.update(Opinion.objects.filter(pk__in=ids, **court_scope).values_list("cluster_id", flat=True))

    checked, corrected = [], []
    primary_types = ("010combined", "020lead")
    target_ids = sorted(targets)
    for start in range(0, len(target_ids), 2000):
        ids = target_ids[start:start + 2000]
        primary = Opinion.objects.filter(
            cluster_id__in=ids, main_version_id__isnull=True, type__in=primary_types,
            cluster__blocked=True, cluster__date_blocked__isnull=False, cluster__docket__blocked=False,
            cluster__precedential_status__in=("Published", "Unpublished"), **court_scope,
        ).annotate(header=Substr("plain_text", 1, 1000)).order_by("cluster_id", "pk").values_list(
            "cluster_id", "pk", "cluster__precedential_status", "cluster__docket__court_id",
            "cluster__docket__docket_number", "cluster__date_filed", "download_url", "header",
        )
        for cluster_id, members in groupby(primary, key=lambda row: row[0]):
            rows = list(members)
            if len(rows) != 1:
                continue
            _, pk, status, court, docket, filed, url, header = rows[0]
            if not docket or not hawaii_unpublished_original(header, url, court, docket, filed):
                continue
            checked.append(pk)
            if status == "Published":
                if not dry_run:
                    other_primary = Opinion.objects.filter(
                        cluster_id=OuterRef("pk"), main_version_id__isnull=True, type__in=primary_types,
                    ).exclude(pk=pk)
                    changed = OpinionCluster.objects.filter(
                        ~Exists(other_primary), pk=cluster_id, precedential_status=status, date_filed=filed, blocked=True,
                        date_blocked__isnull=False, docket__blocked=False, docket__court_id=court,
                        docket__docket_number=docket, sub_opinions__pk=pk, sub_opinions__main_version__isnull=True,
                        sub_opinions__type__in=primary_types, sub_opinions__download_url=url,
                        sub_opinions__plain_text__startswith=header,
                    ).update(precedential_status="Unpublished")
                    if changed != 1:
                        raise CommandError("Official opinion changed after its publication notice was checked")
                corrected.append(pk)
    return {"verified_opinion_ids": checked, "corrected_opinion_ids": corrected}


def publication_status_parity(opinion_ids, *, dry_run):
    """Repair only publication status for this sweep's canonical search families."""
    family = Opinion.objects.filter(pk__in=opinion_ids).values_list(
        "pk", "cluster_id", "main_version_id", "main_version__cluster_id",
        "main_version__main_version_id",
    )
    qualified, held = set(), set(opinion_ids)
    for pk, cluster, main, main_cluster, next_version in family:
        if next_version is None:
            qualified.add(main_cluster if main else cluster)
            held.remove(pk)
    issues = [{"opinion_id": pk, "reason": "missing_or_chained_version"} for pk in sorted(held)]
    expected = {}
    members = (
        Opinion.objects.filter(cluster_id__in=qualified, main_version__isnull=True)
        .select_related("cluster__docket")
        .only("id", "cluster__precedential_status", "cluster__docket__court")
    )
    checked_families = set()
    for opinion in members:
        checked_families.add(opinion.cluster_id)
        court = opinion.cluster.docket.court_id
        status = opinion.cluster.precedential_status
        for cls, row in ((OpinionClusterDocument, opinion.cluster), (OpinionDocument, opinion)):
            doc_id, routing = get_es_doc_id_and_parent_id(cls, row)
            expected[str(doc_id)] = (cls, routing, court, status)
    for cluster_id in sorted(qualified - checked_families):
        issues.append({"cluster_id": cluster_id, "reason": "no_current_opinions"})
    if expected and not dry_run:
        # Wait for acknowledged writes to become searchable before deciding
        # whether an exact child is absent or its publication status is stale.
        OpinionDocument._index.refresh()
    observed = publication_documents(list(expected))
    changes = {}
    for doc_id, (cls, routing, court, status) in expected.items():
        hits = observed[doc_id]
        if len(hits) != 1 or not publication_identity(hits[0], routing, court):
            issues.append({"document_id": doc_id, "reason": "search_identity_mismatch"})
        elif hits[0].to_dict().get("status") != status:
            changes[doc_id] = (cls, routing, court, status)
    if not dry_run and changes:
        for doc_id, (cls, routing, court, status) in changes.items():
            current = cls.get(id=doc_id, routing=routing, source_includes=["status", "court_id", "cluster_child"])
            if not publication_identity(current, routing, court):
                issues.append({"document_id": doc_id, "reason": "search_identity_changed"})
                continue
            Document.update(current, status=status, refresh=False)
        OpinionDocument._index.refresh()
        fresh = publication_documents(list(changes))
        for doc_id, (_, routing, court, status) in changes.items():
            hits = fresh[doc_id]
            if (len(hits) != 1 or not publication_identity(hits[0], routing, court)
                or hits[0].to_dict().get("status") != status):
                issues.append({"document_id": doc_id, "reason": "status_verification_failed"})
    return {
        "overall": "not_passed" if issues or (dry_run and changes) else "pass",
        "dry_run": dry_run,
        "requested_opinions": len(opinion_ids),
        "checked_documents": len(expected),
        "stale_statuses": len(changes),
        "issues": issues,
    }


class Command(VerboseCommand):
    help = (
        "Incrementally sync an enumerated set of opinions and clusters into "
        "Elasticsearch without disturbing their embeddings."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--opinion-ids",
            required=True,
            help="MEDIA_ROOT-relative path to newline-delimited Opinion ids.",
        )
        parser.add_argument(
            "--cluster-ids",
            help=(
                "MEDIA_ROOT-relative path to newline-delimited OpinionCluster "
                "ids. Required unless --repair-duplicates, which addresses the "
                "index as a whole rather than an enumerated change set."
            ),
        )
        parser.add_argument(
            "--docket-scan-ids",
            help="MEDIA_ROOT-relative opinion ids for an update-only text refresh.",
        )
        parser.add_argument(
            "--docket-scan-workers",
            type=int,
            choices=range(1, 5),
            default=1,
            help="Concurrent text refreshes for docket-only syncs (default: 1).",
        )
        parser.add_argument(
            "--batch-refresh",
            action="store_true",
            help="Refresh search at incremental phase boundaries instead of after each write.",
        )
        parser.add_argument(
            "--report",
            required=True,
            help="MEDIA_ROOT-relative path for the JSON report.",
        )
        parser.add_argument(
            "--repair-duplicates",
            action="store_true",
            help=(
                "Reconcile every opinion whose id carries more than one index "
                "document, and reindex any id in --opinion-ids with none. "
                "Idempotent."
            ),
        )
        parser.add_argument(
            "--publication-status",
            action="store_true",
            help="Verify and repair only publication statuses for --opinion-ids.",
        )
        parser.add_argument(
            "--publisher-publication",
            action="store_true",
            help="Reconcile proved publisher notices within the enumerated opinions and clusters.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Inspect --repair-duplicates or --publication-status without updating the index.",
        )
        parser.add_argument(
            "--page-size",
            type=int,
            default=5000,
            help="Ids per page of the duplicate scan (--repair-duplicates).",
        )

    FETCH_BATCH = 500

    def sync_batch(
        self, ids, model, es_document, app_label: str, dry_run: bool = False, synced=None,
        *, batch_routing: bool = False,
    ) -> dict:
        counts = {
            "requested": len(ids),
            "updated": 0,
            "created": 0,
            "skipped": 0,
            "missing": 0,
            "reparented": 0,
            "same_shard_reparented": 0,
            "stale_copies_deleted": 0,
            "stale_vectored_copies_deleted": 0,
            "vectors_carried_to_unvectored_current": 0,
        }
        failures = []
        id_list = list(ids)
        for start in range(0, len(id_list), self.FETCH_BATCH):
            chunk = id_list[start : start + self.FETCH_BATCH]
            fetched = model.objects.in_bulk(chunk)
            current_copies = set()
            if batch_routing and app_label in CHILD_TARGETS:
                relation, routing_attr = CHILD_TARGETS[app_label]
                current_copies = single_current_copies(
                    es_document, relation,
                    {pk: getattr(instance, routing_attr) for pk, instance in fetched.items()},
                )
            for pk in chunk:
                instance = fetched.get(pk)
                if instance is None:
                    # Named in the change set but absent from the table. Reported
                    # rather than fatal; the caller's plan is the authority on what
                    # should exist.
                    counts["missing"] += 1
                    continue
                try:
                    counts[
                        sync_one(
                            instance,
                            es_document,
                            app_label,
                            stats=counts,
                            dry_run=dry_run,
                            single_current_copy=pk in current_copies,
                        )
                    ] += 1
                    if synced is not None:
                        synced.append(pk)
                except Exception as exc:  # noqa: BLE001 - recorded, then reported
                    logger.exception("Failed to sync %s %s", app_label, pk)
                    failures.append(
                        {
                            "id": pk,
                            "error": f"{type(exc).__name__}: {exc}",
                            "traceback": traceback.format_exc(),
                        }
                    )
        counts["failed"] = len(failures)
        if failures:
            counts["failures"] = failures[:20]
        return counts

    def refresh_docket_scans(self, ids, ordinary_ids, workers=1) -> dict:
        """Refresh native text for docket dependents outside the ordinary apply."""
        from cl.search.tasks import refresh_existing_opinion_text

        ordinary = set(ordinary_ids)
        pending = [pk for pk in ids if pk not in ordinary]
        counts = Counter(requested=len(ids), overlap=len(ids) - len(pending),
                         updated=0, absent=0, failed=0)

        def refresh_chunk(chunk):
            result = Counter()
            for pk in chunk:
                try:
                    updated = refresh_existing_opinion_text.run(pk)
                except Exception:
                    logger.exception("Failed to refresh scanned opinion %s", pk)
                    result["failed"] += 1
                else:
                    result["updated" if updated else "absent"] += 1
            return result

        if workers == 1 or not pending:
            counts.update(refresh_chunk(pending))
            return dict(counts)

        from django.db import connections

        def refresh_in_worker(chunk):
            try:
                return refresh_chunk(chunk)
            finally:
                # Django connections belong to their worker thread.
                connections.close_all()

        chunks = (pending[start : start + self.FETCH_BATCH]
                  for start in range(0, len(pending), self.FETCH_BATCH))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            for result in executor.map(refresh_in_worker, chunks):
                counts.update(result)
        return dict(counts)

    def vector_backstop(self, before: int, after: int, results: list) -> dict:
        """The vectored-document invariant, as reportable fields.

        The count is of documents, so this command's own repairs move it: it
        may fall by the vectored stale copies it deleted, and rises again by
        the carries onto copies that had none. Anything below that is a vector
        this run cannot account for.
        """
        deleted = sum(result.get("stale_vectored_copies_deleted", 0) for result in results)
        carried = sum(
            result.get("vectors_carried_to_unvectored_current", 0) for result in results
        )
        floor = expected_vectored_floor(before, deleted, carried)
        return {
            "vectored_unit": "documents holding a vector",
            "vectored_before": before,
            "vectored_after": after,
            "stale_vectored_copies_deleted": deleted,
            "vectors_carried_to_unvectored_current": carried,
            "vectored_expected_floor": floor,
            "vectors_preserved": after >= floor,
        }

    def vector_loss_message(self, backstop: dict) -> str:
        return (
            "Vectored documents fell from {vectored_before} to {vectored_after}, "
            "below the floor of {vectored_expected_floor} this run can account "
            "for: it deleted {stale_vectored_copies_deleted} stale copy(ies) "
            "holding a vector and carried {vectors_carried_to_unvectored_current} "
            "vector(s) onto a copy that had none. Every other write on this path "
            "is a partial update that cannot name embeddings, so the missing "
            "vectors were removed by something else. Find that writer rather "
            "than re-importing over it.".format(**backstop)
        )

    def repair(self, options) -> None:
        """Reconcile the index as a whole, rather than an enumerated change set.

        Same reconciliation as the nightly, reached through the same `sync_one`:
        the only difference is how the set of records is chosen. The vector
        backstop still applies, so a repair that lost coverage fails.
        """
        dry_run = options["dry_run"]
        report_path = Path(settings.MEDIA_ROOT) / options["report"]
        relation = CHILD_TARGETS["search.Opinion"][0]

        before = vectored_count()
        duplicated = duplicated_child_ids(
            OpinionDocument, relation, options["page_size"]
        )
        corpus_ids = read_ids(options["opinion_ids"])
        absent = missing_child_ids(OpinionDocument, relation, corpus_ids)
        logger.info(
            "repair: %s duplicated id(s), %s corpus id(s) with no document",
            len(duplicated),
            len(absent),
        )

        synced: list[int] = []
        duplicates = self.sync_batch(
            duplicated, Opinion, OpinionDocument, "search.Opinion", dry_run, synced
        )
        reindexed = self.sync_batch(
            absent, Opinion, OpinionDocument, "search.Opinion", dry_run, synced
        )
        # sync_one checks each id as it returns; this catches a document that
        # disappears afterwards, e.g. while a later id is being reconciled.
        # Not checked on a dry run, where nothing was written.
        vanished = (
            None
            if dry_run
            else missing_child_ids(OpinionDocument, relation, sorted(set(synced)))
        )

        after = vectored_count()
        backstop = self.vector_backstop(before, after, [duplicates, reindexed])
        failed = duplicates["failed"] + reindexed["failed"]

        report = {
            "overall": "pass"
            if (backstop["vectors_preserved"] and not failed and not vanished)
            else "fail",
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "method": "repair-duplicates",
            "dry_run": dry_run,
            "native_update_call": "elasticsearch.dsl.Document.update",
            "native_delete_call": "elasticsearch.dsl.Document.delete",
            "native_create_call": "cl.search.tasks.es_save_document",
            "full_replace_performed": False,
            **backstop,
            "duplicated_ids": len(duplicated),
            "duplicated_id_sample": duplicated[:50],
            "stale_copies_deleted": duplicates["stale_copies_deleted"]
            + reindexed["stale_copies_deleted"],
            "corpus_ids_checked": len(corpus_ids),
            "missing_documents": len(absent),
            "missing_reindexed": reindexed["created"],
            "absent_from_corpus": duplicates["missing"] + reindexed["missing"],
            "vanished_after_repair": None if vanished is None else len(vanished),
            "vanished_after_repair_sample": (vanished or [])[:50],
            "duplicates": duplicates,
            "reindexed": reindexed,
        }
        self.write_report(report_path, report)

        if not backstop["vectors_preserved"]:
            raise CommandError(self.vector_loss_message(backstop))
        if failed:
            raise CommandError(f"{failed} document(s) failed to repair; see {report_path}")
        if vanished:
            raise CommandError(
                f"{len(vanished)} repaired id(s) have no document after the repair, "
                f"e.g. {vanished[:10]}; see {report_path}"
            )

    def write_report(self, report_path: Path, report: dict) -> None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        self.stdout.write(json.dumps(report, indent=2, sort_keys=True))

    def refresh_case_indexes(self):
        indexes = {
            document._index._name: document._index for _, _, _, document, _ in TARGETS
        }
        for name, index in indexes.items():
            shards = index.refresh()["_shards"]
            if shards["failed"] or not shards["successful"]:
                raise CommandError(f"Search refresh did not complete for {name}: {shards}")

    def sync_incremental(self, options, id_sets):
        results = {}
        for label, _, model, es_document, app_label in TARGETS:
            results[label] = self.sync_batch(
                id_sets[label], model, es_document, app_label,
                batch_routing=options.get("batch_refresh", False),
            )
            logger.info("%s: %s", label, results[label])

        if options.get("docket_scan_ids"):
            scan_ids = read_ids(options["docket_scan_ids"])
            scan_only = not any(id_sets.values()) and not options.get("batch_refresh") and bool(scan_ids)
            index_before = docket_recovery_index() if scan_only else None
            results["docket_scan_refresh"] = self.refresh_docket_scans(
                scan_ids, id_sets["opinions"], options.get("docket_scan_workers", 1)
            )
            if index_before is not None:
                index_after = docket_recovery_index()
                if index_after is not None and index_after["uuid"] == index_before["uuid"]:
                    # read_ids already normalizes the same sorted unique IDs
                    # that the scheduled docket runner writes to its file.
                    ids_sha256 = sha256("".join(f"{pk}\n" for pk in scan_ids).encode("ascii")).hexdigest()
                    results["docket_scan_refresh"]["recovery"] = {
                        "schema_version": 1,
                        "report_name": Path(options["report"]).name,
                        "input_sha256": ids_sha256,
                        "index": index_after,
                    }
            logger.info("docket scan refresh: %s", results["docket_scan_refresh"])

        if options.get("batch_refresh"):
            # Dedupe within each sync uses distinct IDs and the point checks
            # are realtime. Superseded cleanup uses search and needs all writes.
            self.refresh_case_indexes()
        if any(id_sets.values()) or not options.get("docket_scan_ids"):
            results["superseded_opinions"] = prune_superseded_opinions(
                OpinionDocument, superseded_opinion_ids()
            )
            logger.info("superseded opinions: %s", results["superseded_opinions"])
            if options.get("batch_refresh"):
                # The vector backstop uses search and must see the routed deletes.
                self.refresh_case_indexes()
        return results

    def handle(self, *args, **options):
        super().handle(*args, **options)

        batch_refresh = options.get("batch_refresh", False)
        scan_workers = options.get("docket_scan_workers", 1)
        if scan_workers > 1 and (
            options["repair_duplicates"] or options["dry_run"] or options.get("publication_status")
            or batch_refresh or not options.get("docket_scan_ids")
        ):
            raise CommandError("Concurrent docket text refresh requires docket-only incremental sync")
        if options.get("publisher_publication") and (
            options["repair_duplicates"] or (options["dry_run"] and not options.get("publication_status"))
        ):
            raise CommandError("Publisher publication needs incremental sync or publication parity")
        if options.get("publication_status"):
            if options["repair_duplicates"] or options["cluster_ids"] or options["docket_scan_ids"] or batch_refresh:
                raise CommandError("Publication parity requires opinion IDs and excludes other sync modes")
            opinion_ids = read_ids(options["opinion_ids"])
            publisher = (
                reconcile_publisher_publication(opinion_ids, dry_run=options["dry_run"])
                if options.get("publisher_publication") else None
            )
            report = publication_status_parity(opinion_ids, dry_run=options["dry_run"])
            if publisher is not None:
                report["publisher_publication"] = publisher
                if options["dry_run"] and publisher["corrected_opinion_ids"]:
                    report["overall"] = "not_passed"
            self.write_report(Path(settings.MEDIA_ROOT) / options["report"], report)
            if not options["dry_run"] and report["overall"] != "pass":
                raise CommandError("Native publication status verification incomplete")
            return
        if options["repair_duplicates"]:
            if options.get("docket_scan_ids"):
                raise CommandError("--docket-scan-ids requires incremental sync")
            if batch_refresh:
                raise CommandError("--batch-refresh requires incremental sync")
            return self.repair(options)
        if not options["cluster_ids"]:
            raise CommandError("--cluster-ids is required unless --repair-duplicates")

        id_sets = {label: read_ids(options[option]) for label, option, _, _, _ in TARGETS}
        if scan_workers > 1 and any(id_sets.values()):
            raise CommandError("Concurrent docket text refresh excludes ordinary opinion and cluster changes")
        report_path = Path(settings.MEDIA_ROOT) / options["report"]

        before = vectored_count()
        logger.info("Vectored documents before sync: %s", before)
        # Native task apply() runs synchronously inside this command. The
        # override ends before other commands or the nightly gates run.
        publisher = (
            reconcile_publisher_publication(id_sets["opinions"], id_sets["clusters"])
            if options.get("publisher_publication") else None
        )
        with (
            override_settings(ELASTICSEARCH_DSL_AUTO_REFRESH=False)
            if batch_refresh else nullcontext()
        ):
            results = self.sync_incremental(options, id_sets)
        if publisher is not None:
            verified = publisher["verified_opinion_ids"]
            if verified:
                parity = publication_status_parity(verified, dry_run=False)
                publisher["parity"] = parity
                publisher["failed"] = int(parity["overall"] != "pass")
            results["publisher_publication"] = publisher

        after = vectored_count()
        backstop = self.vector_backstop(before, after, list(results.values()))
        failed = sum(result.get("failed", 0) for result in results.values())
        overall = "pass" if (backstop["vectors_preserved"] and not failed) else "fail"

        report = {
            "overall": overall,
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "method": "incremental",
            "native_update_call": "elasticsearch.dsl.Document.update",
            "native_delete_call": "elasticsearch.dsl.Document.delete",
            "native_create_call": "cl.search.tasks.es_save_document",
            "full_replace_performed": False,
            "batch_refresh": batch_refresh,
            **backstop,
            **results,
        }
        self.write_report(report_path, report)

        if not backstop["vectors_preserved"]:
            raise CommandError(self.vector_loss_message(backstop))
        if failed:
            raise CommandError(f"{failed} document(s) failed to sync; see {report_path}")
