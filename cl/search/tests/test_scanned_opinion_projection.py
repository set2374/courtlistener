from datetime import date
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase

from cl.lib.es_signal_processor import (
    refresh_scanned_opinion_text,
    update_es_documents,
)
from cl.search.documents import OpinionDocument
from cl.search.models import Docket, Opinion, OpinionCluster
from cl.search.signals import o_field_mapping


class ScannedOpinionProjectionTest(SimpleTestCase):
    """The native keyword index should conserve the public scan text stream."""

    def setUp(self) -> None:
        self.docket = Docket(blocked=False)
        self.cluster = OpinionCluster(docket=self.docket, blocked=False)
        self.opinion = Opinion(
            cluster=self.cluster,
            xml_scan=(
                '<opinion\n type="dissent"><p>Smith &amp; Co.\x00</p>\n'
                "<footnote><p>Final note.</p></footnote></opinion>"
            ),
        )
        self.document = OpinionDocument()

    def test_public_scan_text_uses_native_markup_decoder(self) -> None:
        self.assertEqual(
            self.document.prepare_text(self.opinion), "Smith & Co.\nFinal note."
        )

    def test_existing_text_priority_is_preserved(self) -> None:
        self.opinion.plain_text = "Existing & complete"
        self.assertEqual(
            self.document.prepare_text(self.opinion), "Existing &amp; complete"
        )
        self.opinion.xml_harvard = "<opinion><p>Preferred XML.</p></opinion>"
        self.assertEqual(self.document.prepare_text(self.opinion), "Preferred XML.")

    def test_a_parent_hold_excludes_the_scan(self) -> None:
        for parent in (self.cluster, self.docket):
            with self.subTest(parent=type(parent).__name__):
                parent.blocked = True
                self.assertEqual(self.document.prepare_text(self.opinion), "")
                parent.blocked = False
                parent.date_blocked = date(2026, 11, 29)
                self.assertEqual(self.document.prepare_text(self.opinion), "")
                parent.date_blocked = None
        self.assertIn("Smith", self.document.prepare_text(self.opinion))

    def test_missing_parent_and_non_opinion_xml_are_excluded(self) -> None:
        self.assertEqual(
            self.document.prepare_text(Opinion(xml_scan=self.opinion.xml_scan)), ""
        )
        self.opinion.xml_scan = "<document><p>Outside the opinion.</p></document>"
        self.assertEqual(self.document.prepare_text(self.opinion), "")

    def test_xml_scan_updates_the_native_keyword_text(self) -> None:
        self.assertIn("xml_scan", Opinion.es_o_field_tracker.fields)
        self.assertEqual(
            o_field_mapping["save"][Opinion]["self"]["xml_scan"], ["text"]
        )

    def test_restriction_changes_select_scans_under_the_affected_parent(self) -> None:
        self.docket.pk = 41
        self.cluster.pk = 32
        for record, changed_field, lookup in (
            (self.docket, "blocked", {"cluster__docket_id": 41}),
            (self.cluster, "date_blocked", {"cluster_id": 32}),
            (self.cluster, "docket_id", {"cluster_id": 32}),
        ):
            with (
                self.subTest(changed_field=changed_field),
                patch(
                    "cl.lib.es_signal_processor.updated_fields",
                    return_value=[changed_field],
                ),
                patch("cl.lib.es_signal_processor.Opinion.objects.filter") as find,
                patch("cl.lib.es_signal_processor.refresh_scanned_opinion_text") as refresh,
            ):
                self.assertIn(changed_field, record.es_o_field_tracker.fields)
                update_es_documents(Opinion, OpinionDocument, record, False, {})
                find.assert_called_once_with(**lookup)
                refresh.assert_called_once_with(find.return_value)

    def test_policy_refresh_only_schedules_native_text_updates(self) -> None:
        opinions = MagicMock()
        ids = opinions.exclude.return_value.values_list.return_value
        ids.iterator.return_value = iter([57])
        with (
            patch("cl.lib.es_signal_processor.transaction.on_commit") as on_commit,
            patch("cl.lib.es_signal_processor.update_es_document.delay") as enqueue,
        ):
            refresh_scanned_opinion_text(opinions)
            opinions.exclude.assert_called_once_with(xml_scan="")
            enqueue.assert_not_called()
            on_commit.call_args.args[0]()
            enqueue.assert_called_once_with(
                "OpinionDocument",
                ["xml_scan"],
                ("search.Opinion", 57),
                ("search.Opinion", 57),
                {"xml_scan": ["text"]},
                skip_percolator_request=True,
            )
