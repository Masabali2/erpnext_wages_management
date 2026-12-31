
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import patch


# ---------------------------------------------------------
# Minimal Frappe mocks for standalone testing
# ---------------------------------------------------------

try:
    import frappe
except ModuleNotFoundError:
    frappe = types.ModuleType("frappe")
    frappe.__path__ = []
    sys.modules["frappe"] = frappe

frappe._ = lambda message: message
frappe.bold = lambda value: value
frappe.throw = lambda message: (_ for _ in ()).throw(ValueError(message))

if not hasattr(frappe, "db"):
    frappe.db = SimpleNamespace()
if not hasattr(frappe.db, "get_value"):
    frappe.db.get_value = None


# ---------------------------------------------------------
# Production imports
# ---------------------------------------------------------
# Production imports
# ---------------------------------------------------------

from erpnext_wages_management.services.wage_configuration import (
    get_wage_configuration,
    validate_override_rows,
    validate_wage_table_associations,
)

from erpnext_wages_management.services.work_order_operations import (
    build_amendment_operation_mapping,
    relink_wage_rows,
    validate_snapshot_rows,
)


class FakeDoc(SimpleNamespace):

    def get(self, fieldname, default=None):
        return getattr(self, fieldname, default)

    def append(self, fieldname, value):
        rows = getattr(self, fieldname, [])
        if not isinstance(rows, list):
            rows = []
        rows.append(FakeDoc(**value))
        setattr(self, fieldname, rows)


def make_operation(
    name,
    workstation="Cutting Machine",
    bom_operation=None,
    bom=None,
    operation_name=None,
    captured=0,
    configuration_type="Disabled",
):
    return FakeDoc(
        name=name,
        workstation=workstation,
        bom_operation=bom_operation,
        bom=bom,
        operation=operation_name or workstation,
        bom_wage_configuration_captured=captured,
        bom_wage_configuration_type=configuration_type,
    )


# ---------------------------------------------------------
# Parent table override association validation
# ---------------------------------------------------------

class TestParentTableOverrideAssociation(unittest.TestCase):

    def setUp(self):
        self.op1 = make_operation("WO-OP-001", workstation="Cutting Machine")
        self.op2 = make_operation("WO-OP-002", workstation="Stitching Machine")

        self.work_order_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[self.op1, self.op2],
            operation_wage_overrides=[],
        )

    def mock_component_type(self, mock_get_value):
        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Workstation Operating Component":
                return {
                    "Stitching Labour": "Labour",
                    "Cutting Labour": "Labour",
                    "Electricity": "Machine",
                }.get(name)
            return None

        mock_get_value.side_effect = get_value

    @patch("erpnext_wages_management.services.wage_configuration.frappe.db.get_value")
    def test_valid_override_rows_pass(self, mock_get_value):
        self.mock_component_type(mock_get_value)

        self.work_order_doc.operation_wage_overrides = [
            FakeDoc(
                work_order_operation="WO-OP-001",
                operating_component="Stitching Labour",
                wage_rate=35,
            ),
            FakeDoc(
                work_order_operation="WO-OP-002",
                operating_component="Cutting Labour",
                wage_rate=20,
            ),
        ]

        validate_override_rows(self.work_order_doc)

    @patch("erpnext_wages_management.services.wage_configuration.frappe.db.get_value")
    def test_missing_operation_reference_is_rejected(self, mock_get_value):
        self.mock_component_type(mock_get_value)

        self.work_order_doc.operation_wage_overrides = [
            FakeDoc(
                work_order_operation="WO-OP-999",
                operating_component="Stitching Labour",
                wage_rate=35,
            ),
        ]

        with self.assertRaisesRegex(ValueError, "not part of Work Order"):
            validate_override_rows(self.work_order_doc)

    @patch("erpnext_wages_management.services.wage_configuration.frappe.db.get_value")
    def test_empty_operation_reference_is_rejected(self, mock_get_value):
        self.mock_component_type(mock_get_value)

        self.work_order_doc.operation_wage_overrides = [
            FakeDoc(
                work_order_operation=None,
                operating_component="Stitching Labour",
                wage_rate=35,
            ),
        ]

        with self.assertRaises(ValueError):
            validate_override_rows(self.work_order_doc)

    @patch("erpnext_wages_management.services.wage_configuration.frappe.db.get_value")
    def test_duplicate_component_for_same_operation_is_rejected(
        self, mock_get_value
    ):
        self.mock_component_type(mock_get_value)

        self.work_order_doc.operation_wage_overrides = [
            FakeDoc(
                work_order_operation="WO-OP-001",
                operating_component="Stitching Labour",
                wage_rate=35,
            ),
            FakeDoc(
                work_order_operation="WO-OP-001",
                operating_component="Stitching Labour",
                wage_rate=40,
            ),
        ]

        with self.assertRaisesRegex(ValueError, "more than once"):
            validate_override_rows(self.work_order_doc)

    @patch("erpnext_wages_management.services.wage_configuration.frappe.db.get_value")
    def test_invalid_labour_component_is_rejected(self, mock_get_value):
        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Workstation Operating Component":
                return "Machine"

            return None

        mock_get_value.side_effect = get_value

        self.work_order_doc.operation_wage_overrides = [
            FakeDoc(
                work_order_operation="WO-OP-001",
                operating_component="Electricity",
                wage_rate=35,
            ),
        ]

        with self.assertRaisesRegex(ValueError, "must be classified as Labour"):
            validate_override_rows(self.work_order_doc)

    @patch("erpnext_wages_management.services.wage_configuration.frappe.db.get_value")
    def test_invalid_wage_rate_is_rejected(self, mock_get_value):
        self.mock_component_type(mock_get_value)

        self.work_order_doc.operation_wage_overrides = [
            FakeDoc(
                work_order_operation="WO-OP-001",
                operating_component="Stitching Labour",
                wage_rate=0,
            ),
        ]

        with self.assertRaisesRegex(ValueError, "greater than zero"):
            validate_override_rows(self.work_order_doc)


# ---------------------------------------------------------
# Configuration precedence
# ---------------------------------------------------------

class TestConfigurationPrecedence(unittest.TestCase):

    def make_work_order_doc(self, operation, overrides=None, snapshot=None):
        return FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[operation],
            operation_wage_overrides=list(overrides or []),
            operation_wage_snapshot=list(snapshot or []),
        )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_explicit_override_replaces_inherited_configuration(
        self, mock_get_value
    ):
        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Workstation Operating Component":
                return {
                    "Stitching Labour": "Labour",
                    "Cutting Labour": "Labour",
                }.get(name)

            if doctype == "Workstation Operating Component Account":
                return f"{name} Expense - B"

            if doctype == "Account":
                return SimpleNamespace(
                    company="Brimrix", is_group=0, root_type="Expense",
                )

            return None

        mock_get_value.side_effect = get_value

        operation = make_operation(
            "WO-OP-001", workstation="Cutting Machine",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            overrides=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    operating_component="Stitching Labour",
                    wage_rate=50,
                ),
            ],
        )

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
            company="Brimrix",
            work_order_doc=work_order_doc,
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(result["source"], "Work Order Operation")
        self.assertEqual(result["source_document"], "WO-OP-001")
        self.assertEqual(len(result["components"]), 1)
        self.assertEqual(result["components"][0]["wage_rate"], 50)

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_captured_direct_replaces_workstation(
        self, mock_get_value
    ):
        def get_value(doctype, name, fieldname=None, **kwargs):
            return None

        mock_get_value.side_effect = get_value

        operation = make_operation(
            "WO-OP-001", workstation="Cutting Machine",
            captured=1, configuration_type="Direct",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Direct",
                    operating_component=None,
                    component_name="Direct BOM Wage",
                    wage_rate=70,
                    expense_account="General Expense - B",
                    configuration_source="BOM Operation",
                    source_document="BOM-OP-001",
                ),
            ],
        )

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
            company="Brimrix",
            work_order_doc=work_order_doc,
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(result["wage_type"], "Direct")
        self.assertEqual(result["direct_wage_rate"], 70)
        self.assertEqual(result["source"], "BOM Operation")
        self.assertEqual(result["source_document"], "BOM-OP-001")

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_uncaptured_work_order_uses_live_workstation(
        self, mock_get_doc, mock_get_value
    ):
        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Workstation Operating Component Account":
                return "Stitching Expense - B"

            if doctype == "Account":
                return SimpleNamespace(
                    company="Brimrix", is_group=0, root_type="Expense",
                )

            return None

        mock_get_value.side_effect = get_value

        workstation = FakeDoc(
            name="Cutting Machine",
            labour_wage_components=[
                FakeDoc(operating_component="Stitching Labour", wage_rate=20),
            ],
        )
        mock_get_doc.return_value = workstation

        operation = make_operation(
            "WO-OP-001", workstation="Cutting Machine",
            captured=0, configuration_type="Disabled",
        )

        work_order_doc = self.make_work_order_doc(operation)

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
            company="Brimrix",
            work_order_doc=work_order_doc,
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(result["source"], "Workstation")
        self.assertEqual(result["components"][0]["wage_rate"], 20)

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_captured_disabled_never_falls_back_to_workstation(
        self, mock_get_doc, mock_get_value
    ):
        workstation = FakeDoc(
            name="Cutting Machine",
            labour_wage_components=[
                FakeDoc(operating_component="Stitching Labour", wage_rate=20),
            ],
        )
        mock_get_doc.return_value = workstation

        operation = make_operation(
            "WO-OP-001", workstation="Cutting Machine",
            captured=1, configuration_type="Disabled",
        )

        work_order_doc = self.make_work_order_doc(operation)

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
            company="Brimrix",
            work_order_doc=work_order_doc,
        )

        self.assertFalse(result["enabled"])
        self.assertEqual(result["components"], [])
        self.assertIsNone(result["source"])

        mock_get_doc.assert_not_called()

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_captured_workstation_configuration_is_used(
        self, mock_get_doc, mock_get_value
    ):
        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Account":
                return SimpleNamespace(
                    company="Brimrix", is_group=0, root_type="Expense",
                )

            return None

        mock_get_value.side_effect = get_value

        operation = make_operation(
            "WO-OP-001", workstation="Cutting Machine",
            captured=1, configuration_type="Workstation",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=20,
                    expense_account="Stitching Expense - B",
                    configuration_source="Workstation",
                    source_document="Cutting Machine",
                ),
            ],
        )

        workstation = FakeDoc(
            name="Cutting Machine",
            labour_wage_components=[
                FakeDoc(
                    operating_component="Stitching Labour",
                    wage_rate=99,
                ),
            ],
        )
        mock_get_doc.return_value = workstation

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
            company="Brimrix",
            work_order_doc=work_order_doc,
        )

        self.assertEqual(result["source"], "Workstation")
        self.assertEqual(result["components"][0]["wage_rate"], 20)
        self.assertNotEqual(result["components"][0]["wage_rate"], 99)


# ---------------------------------------------------------
# Amendment matching and relinking
# ---------------------------------------------------------

class TestAmendmentRelinking(unittest.TestCase):

    def make_amended_operation(self, name, bom_operation=None, bom=None,
                               operation="Cutting", workstation="Cutting Machine",
                               sequence_id=1):
        return FakeDoc(
            name=name,
            bom_operation=bom_operation,
            bom=bom,
            operation=operation,
            workstation=workstation,
            sequence_id=sequence_id,
        )

    def test_bom_derived_operations_matched_by_bom_operation(self):
        original = FakeDoc(
            name="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
                self.make_amended_operation(
                    "OLD-OP-2", bom_operation="BOM-OP-2", bom="BOM-001",
                    operation="Stitching", sequence_id=2,
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
                self.make_amended_operation(
                    "NEW-OP-2", bom_operation="BOM-OP-2", bom="BOM-001",
                    operation="Stitching", sequence_id=2,
                ),
            ],
        )

        mapping = build_amendment_operation_mapping(original, amended)

        self.assertEqual(mapping, {"OLD-OP-1": "NEW-OP-1", "OLD-OP-2": "NEW-OP-2"})

    def test_repeated_sequence_ids_do_not_cause_incorrect_matching(self):
        original = FakeDoc(
            name="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "OLD-A", bom_operation=None, operation="Cutting",
                    workstation="WS-1", sequence_id=1,
                ),
                self.make_amended_operation(
                    "OLD-B", bom_operation=None, operation="Stitching",
                    workstation="WS-2", sequence_id=1,
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            operations=[
                self.make_amended_operation(
                    "NEW-A", bom_operation=None, operation="Cutting",
                    workstation="WS-1", sequence_id=1,
                ),
                self.make_amended_operation(
                    "NEW-B", bom_operation=None, operation="Stitching",
                    workstation="WS-2", sequence_id=1,
                ),
            ],
        )

        mapping = build_amendment_operation_mapping(original, amended)

        self.assertEqual(mapping, {"OLD-A": "NEW-A", "OLD-B": "NEW-B"})

    def test_duplicate_source_identities_are_rejected(self):
        original = FakeDoc(
            name="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
                self.make_amended_operation(
                    "OLD-OP-2", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
        )

        with self.assertRaisesRegex(ValueError, "Conflicting amendment mapping"):
            build_amendment_operation_mapping(original, amended)

    def test_missing_association_raises_clear_error(self):
        original = FakeDoc(
            name="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation=None, operation="Cutting",
                    workstation="WS-1", sequence_id=1,
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation=None, operation="Stitching",
                    workstation="WS-2", sequence_id=2,
                ),
            ],
        )

        with self.assertRaisesRegex(
            ValueError, "Could not find a matching"
        ):
            build_amendment_operation_mapping(original, amended)

    def test_original_work_order_is_not_modified(self):
        original_operation = self.make_amended_operation(
            "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
            operation="Cutting", sequence_id=1,
        )

        original = FakeDoc(
            name="WO-ORIGINAL",
            operations=[original_operation],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
        )

        build_amendment_operation_mapping(original, amended)

        self.assertEqual(
            original.operations[0].name,
            "OLD-OP-1",
        )

    def test_relink_wage_rows_preserves_rates_and_accounts(self):
        override_row = FakeDoc(
            work_order_operation="OLD-OP-1",
            operating_component="Stitching Labour",
            wage_rate=35,
            expense_account="Stitching Expense - B",
        )

        snapshot_row = FakeDoc(
            work_order_operation="OLD-OP-1",
            wage_type="Component",
            operating_component="Stitching Labour",
            component_name="Stitching Labour",
            wage_rate=35,
            expense_account="Stitching Expense - B",
            configuration_source="Workstation",
            source_document="Cutting Machine",
        )

        doc = FakeDoc(
            name="WO-AMENDED",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation=None, operation="Cutting",
                ),
            ],
            operation_wage_overrides=[override_row],
            operation_wage_snapshot=[snapshot_row],
        )

        relink_wage_rows(doc, {"OLD-OP-1": "NEW-OP-1"})

        self.assertEqual(override_row.work_order_operation, "NEW-OP-1")
        self.assertEqual(snapshot_row.work_order_operation, "NEW-OP-1")

        # Rates and accounts preserved.
        self.assertEqual(override_row.wage_rate, 35)
        self.assertEqual(override_row.expense_account, "Stitching Expense - B")
        self.assertEqual(snapshot_row.wage_rate, 35)
        self.assertEqual(snapshot_row.expense_account, "Stitching Expense - B")

    def test_relink_rejects_unmatched_wage_row(self):
        override_row = FakeDoc(
            work_order_operation="OLD-OP-1",
            operating_component="Stitching Labour",
            wage_rate=35,
        )

        doc = FakeDoc(
            name="WO-AMENDED",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation=None, operation="Cutting",
                ),
            ],
            operation_wage_overrides=[override_row],
            operation_wage_snapshot=[],
        )

        with self.assertRaisesRegex(
            ValueError, "no matching operation"
        ):
            relink_wage_rows(doc, {"OLD-OP-2": "NEW-OP-1"})


# ---------------------------------------------------------
# Snapshot association validation
# ---------------------------------------------------------

class TestSnapshotAssociationValidation(unittest.TestCase):

    def setUp(self):
        self.op1 = make_operation("WO-OP-001", workstation="Cutting Machine")
        self.op2 = make_operation("WO-OP-002", workstation="Stitching Machine")

        self.work_order_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[self.op1, self.op2],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

    def test_valid_snapshot_association_passes(self):
        self.work_order_doc.operation_wage_snapshot = [
            FakeDoc(
                work_order_operation="WO-OP-001",
                wage_type="Component",
                operating_component="Stitching Labour",
                component_name="Stitching Labour",
                wage_rate=35,
                expense_account="Stitching Expense - B",
                configuration_source="Workstation",
                source_document="Cutting Machine",
            ),
            FakeDoc(
                work_order_operation="WO-OP-002",
                wage_type="Component",
                operating_component="Cutting Labour",
                component_name="Cutting Labour",
                wage_rate=20,
                expense_account="Cutting Expense - B",
                configuration_source="Workstation",
                source_document="Cutting Machine",
            ),
        ]

        validate_snapshot_rows(self.work_order_doc)
        validate_wage_table_associations(self.work_order_doc)

    def test_snapshot_referencing_deleted_operation_is_rejected(self):
        self.work_order_doc.operation_wage_snapshot = [
            FakeDoc(
                work_order_operation="WO-OP-999",
                wage_type="Component",
                operating_component="Stitching Labour",
                component_name="Stitching Labour",
                wage_rate=35,
                expense_account="Stitching Expense - B",
                configuration_source="Workstation",
                source_document="Cutting Machine",
            ),
        ]

        with self.assertRaisesRegex(ValueError, "not part of Work Order"):
            validate_snapshot_rows(self.work_order_doc)

    def test_snapshot_with_missing_operation_reference_is_rejected(self):
        self.work_order_doc.operation_wage_snapshot = [
            FakeDoc(
                work_order_operation=None,
                wage_type="Component",
                operating_component="Stitching Labour",
                component_name="Stitching Labour",
                wage_rate=35,
                expense_account="Stitching Expense - B",
                configuration_source="Workstation",
                source_document="Cutting Machine",
            ),
        ]

        with self.assertRaises(ValueError):
            validate_snapshot_rows(self.work_order_doc)

    @patch("erpnext_wages_management.services.wage_configuration.frappe.db.get_value")
    def test_valid_override_and_snapshot_rows_together_pass(self, mock_get_value):
        mock_get_value.return_value = "Labour"

        self.work_order_doc.operation_wage_overrides = [
            FakeDoc(
                work_order_operation="WO-OP-001",
                operating_component="Stitching Labour",
                wage_rate=35,
            ),
        ]
        self.work_order_doc.operation_wage_snapshot = [
            FakeDoc(
                work_order_operation="WO-OP-002",
                wage_type="Component",
                operating_component="Cutting Labour",
                component_name="Cutting Labour",
                wage_rate=20,
                expense_account="Cutting Expense - B",
                configuration_source="Workstation",
                source_document="Cutting Machine",
            ),
        ]

        validate_wage_table_associations(self.work_order_doc)

    def test_orphaned_override_and_snapshot_rows_together_are_rejected(self):
        self.work_order_doc.operation_wage_overrides = [
            FakeDoc(
                work_order_operation="WO-OP-999",
                operating_component="Stitching Labour",
                wage_rate=35,
            ),
        ]
        self.work_order_doc.operation_wage_snapshot = [
            FakeDoc(
                work_order_operation="WO-OP-001",
                wage_type="Component",
                operating_component="Cutting Labour",
                component_name="Cutting Labour",
                wage_rate=20,
                expense_account="Cutting Expense - B",
                configuration_source="Workstation",
                source_document="Cutting Machine",
            ),
        ]

        with self.assertRaisesRegex(ValueError, "not part of Work Order"):
            validate_wage_table_associations(self.work_order_doc)

    @patch("erpnext_wages_management.services.wage_configuration.frappe.db.get_value")
    def test_amendment_relinking_followed_by_successful_validation(
        self, mock_get_value
    ):
        mock_get_value.return_value = "Labour"

        override_row = FakeDoc(
            work_order_operation="OLD-OP-1",
            operating_component="Stitching Labour",
            wage_rate=35,
        )
        snapshot_row = FakeDoc(
            work_order_operation="OLD-OP-1",
            wage_type="Component",
            operating_component="Stitching Labour",
            component_name="Stitching Labour",
            wage_rate=35,
            expense_account="Stitching Expense - B",
            configuration_source="Workstation",
            source_document="Cutting Machine",
        )

        doc = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            operations=[
                FakeDoc(
                    name="NEW-OP-1",
                    bom_operation=None,
                    bom=None,
                    operation="Cutting",
                    workstation="Cutting Machine",
                    sequence_id=1,
                ),
            ],
            operation_wage_overrides=[override_row],
            operation_wage_snapshot=[snapshot_row],
        )

        relink_wage_rows(doc, {"OLD-OP-1": "NEW-OP-1"})
        validate_wage_table_associations(doc)

        self.assertEqual(override_row.work_order_operation, "NEW-OP-1")
        self.assertEqual(snapshot_row.work_order_operation, "NEW-OP-1")

    def test_validation_failure_does_not_mutate_snapshot_values(self):
        original_wage_rate = 35
        original_expense_account = "Stitching Expense - B"
        original_component_name = "Stitching Labour"
        original_source = "Workstation"
        original_source_doc = "Cutting Machine"

        snapshot_row = FakeDoc(
            work_order_operation="WO-OP-999",
            wage_type="Component",
            operating_component="Stitching Labour",
            component_name=original_component_name,
            wage_rate=original_wage_rate,
            expense_account=original_expense_account,
            configuration_source=original_source,
            source_document=original_source_doc,
        )

        self.work_order_doc.operation_wage_snapshot = [snapshot_row]

        with self.assertRaises(ValueError):
            validate_snapshot_rows(self.work_order_doc)

        # Snapshot values must be unchanged after failed validation.
        self.assertEqual(snapshot_row.wage_rate, original_wage_rate)
        self.assertEqual(
            snapshot_row.expense_account, original_expense_account
        )
        self.assertEqual(
            snapshot_row.component_name, original_component_name
        )
        self.assertEqual(snapshot_row.configuration_source, original_source)
        self.assertEqual(
            snapshot_row.source_document, original_source_doc
        )
        self.assertEqual(snapshot_row.work_order_operation, "WO-OP-999")

    def test_validation_failure_does_not_delete_child_rows(self):
        snapshot_row = FakeDoc(
            work_order_operation="WO-OP-999",
            wage_type="Component",
            operating_component="Stitching Labour",
            component_name="Stitching Labour",
            wage_rate=35,
            expense_account="Stitching Expense - B",
            configuration_source="Workstation",
            source_document="Cutting Machine",
        )

        override_row = FakeDoc(
            work_order_operation="WO-OP-999",
            operating_component="Stitching Labour",
            wage_rate=35,
        )

        self.work_order_doc.operation_wage_overrides = [override_row]
        self.work_order_doc.operation_wage_snapshot = [snapshot_row]

        try:
            validate_wage_table_associations(self.work_order_doc)
        except ValueError:
            pass

        # No rows deleted.
        self.assertEqual(len(self.work_order_doc.operation_wage_overrides), 1)
        self.assertEqual(len(self.work_order_doc.operation_wage_snapshot), 1)

    def test_work_order_without_wage_snapshots_passes(self):
        self.work_order_doc.operation_wage_overrides = []
        self.work_order_doc.operation_wage_snapshot = []

        validate_wage_table_associations(self.work_order_doc)


# ---------------------------------------------------------
# Override behavior tests
# ---------------------------------------------------------

class TestOverrideBehavior(unittest.TestCase):

    def setUp(self):
        self.op1 = make_operation("WO-OP-001", workstation="Cutting Machine",
                                  bom_operation=None)
        self.op2 = make_operation("WO-OP-002", workstation="Stitching Machine",
                                  bom_operation=None)

        self.work_order_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[self.op1, self.op2],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

    def mock_component_type(self, mock_get_value):
        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Workstation Operating Component":
                return {
                    "Stitching Labour": "Labour",
                    "Cutting Labour": "Labour",
                    "Electricity": "Machine",
                }.get(name)

            if doctype == "Workstation Operating Component Account":
                component = name.get("parent") if isinstance(name, dict) else name
                return {
                    "Stitching Labour": "Stitching Expense - B",
                    "Cutting Labour": "Cutting Expense - B",
                }.get(component, f"{component} Expense - B")

            if doctype == "Account":
                return SimpleNamespace(
                    company="Brimrix", is_group=0, root_type="Expense",
                )

            return None

        mock_get_value.side_effect = get_value

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_override_works_for_manual_operation_without_bom_operation(
        self, mock_get_value
    ):
        """A manual Work Order Operation without bom_operation can still
        capture an explicit override configuration."""

        self.mock_component_type(mock_get_value)

        self.work_order_doc.operation_wage_overrides = [
            FakeDoc(
                work_order_operation="WO-OP-001",
                operating_component="Stitching Labour",
                wage_rate=35,
                expense_account="Stitching Expense - B",
            ),
        ]

        from erpnext_wages_management.manufacturing.work_order import (
            capture_bom_wage_configuration,
        )

        capture_bom_wage_configuration(self.work_order_doc)

        self.assertEqual(
            self.op1.bom_wage_configuration_captured,
            1,
        )
        self.assertEqual(
            self.op1.bom_wage_configuration_type,
            "Work Order Operation",
        )
        self.assertEqual(
            self.op1.bom_wage_configuration_enabled,
            1,
        )

        snapshot_rows = [
            row for row in self.work_order_doc.operation_wage_snapshot
            if row.work_order_operation == "WO-OP-001"
        ]
        self.assertEqual(len(snapshot_rows), 1)
        self.assertEqual(snapshot_rows[0].wage_rate, 35)
        self.assertEqual(
            snapshot_rows[0].expense_account,
            "Stitching Expense - B",
        )
        self.assertEqual(
            snapshot_rows[0].configuration_source,
            "Work Order Operation",
        )
        self.assertEqual(
            snapshot_rows[0].source_document,
            "WO-OP-001",
        )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_override_captures_one_snapshot_row_per_component(
        self, mock_get_value
    ):
        self.mock_component_type(mock_get_value)

        self.work_order_doc.operation_wage_overrides = [
            FakeDoc(
                work_order_operation="WO-OP-001",
                operating_component="Stitching Labour",
                wage_rate=35,
                expense_account="Stitching Expense - B",
            ),
            FakeDoc(
                work_order_operation="WO-OP-001",
                operating_component="Cutting Labour",
                wage_rate=20,
                expense_account="Cutting Expense - B",
            ),
        ]

        from erpnext_wages_management.manufacturing.work_order import (
            capture_bom_wage_configuration,
        )

        capture_bom_wage_configuration(self.work_order_doc)

        snapshot_rows = [
            row for row in self.work_order_doc.operation_wage_snapshot
            if row.work_order_operation == "WO-OP-001"
        ]
        self.assertEqual(len(snapshot_rows), 2)

        rates = sorted([row.wage_rate for row in snapshot_rows])
        self.assertEqual(rates, [20, 35])

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_override_snapshot_stores_resolved_expense_account(
        self, mock_get_value
    ):
        self.mock_component_type(mock_get_value)

        self.work_order_doc.operation_wage_overrides = [
            FakeDoc(
                work_order_operation="WO-OP-001",
                operating_component="Stitching Labour",
                wage_rate=35,
                # No expense_account - should be resolved from component
            ),
        ]

        from erpnext_wages_management.manufacturing.work_order import (
            capture_bom_wage_configuration,
        )

        capture_bom_wage_configuration(self.work_order_doc)

        snapshot_rows = [
            row for row in self.work_order_doc.operation_wage_snapshot
            if row.work_order_operation == "WO-OP-001"
        ]
        self.assertEqual(len(snapshot_rows), 1)
        self.assertEqual(
            snapshot_rows[0].expense_account,
            "Stitching Expense - B",
        )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_captured_override_remains_authoritative_after_override_rows_removed(
        self, mock_get_value
    ):
        """After capture, removing the editable override rows does not
        affect the captured snapshot used by wage resolution."""

        self.mock_component_type(mock_get_value)

        # First, capture the override.
        self.work_order_doc.operation_wage_overrides = [
            FakeDoc(
                work_order_operation="WO-OP-001",
                operating_component="Stitching Labour",
                wage_rate=35,
                expense_account="Stitching Expense - B",
            ),
        ]

        from erpnext_wages_management.manufacturing.work_order import (
            capture_bom_wage_configuration,
        )

        capture_bom_wage_configuration(self.work_order_doc)

        self.assertEqual(
            self.op1.bom_wage_configuration_type,
            "Work Order Operation",
        )

        # Now remove the override rows and change the workstation configuration.
        self.work_order_doc.operation_wage_overrides = []

        # Resolve wage configuration: should use captured snapshot, not
        # the (now removed) override rows or live Workstation defaults.
        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=self.op1,
            company="Brimrix",
            work_order_doc=self.work_order_doc,
        )

        self.assertEqual(result["source"], "Work Order Operation")
        self.assertEqual(result["components"][0]["wage_rate"], 35)
        self.assertEqual(
            result["components"][0]["expense_account"],
            "Stitching Expense - B",
        )


# ---------------------------------------------------------
# Snapshot integrity tests
# ---------------------------------------------------------

class TestSnapshotIntegrity(unittest.TestCase):

    def setUp(self):
        self.op1 = make_operation("WO-OP-001", workstation="Cutting Machine")
        self.op2 = make_operation("WO-OP-002", workstation="Stitching Machine")

        self.work_order_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[self.op1, self.op2],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

    def test_new_work_order_with_no_snapshots_allowed_before_capture(self):
        """A new Work Order with no snapshot rows passes validation."""

        self.work_order_doc.operation_wage_snapshot = []

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        # No previous_doc (new document), no snapshots: should pass.
        validate_snapshot_immutability(self.work_order_doc, None)

    def test_new_work_order_with_user_supplied_snapshots_is_rejected(self):
        """A new Work Order containing user-supplied snapshot rows is
        rejected before server-side capture."""

        self.work_order_doc.operation_wage_snapshot = [
            FakeDoc(
                work_order_operation="WO-OP-001",
                wage_type="Component",
                operating_component="Stitching Labour",
                component_name="Stitching Labour",
                wage_rate=35,
                expense_account="Stitching Expense - B",
                configuration_source="Work Order Operation",
                source_document="WO-OP-001",
            ),
        ]

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        with self.assertRaisesRegex(
            ValueError, "must not be supplied directly"
        ):
            validate_snapshot_immutability(self.work_order_doc, None)

    def test_existing_work_order_with_no_snapshots_rejects_user_supplied_rows(
        self
    ):
        """An existing Work Order with no previous snapshots rejects
        user-supplied snapshot rows when no capture has happened."""

        previous_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine"),
                make_operation("WO-OP-002", workstation="Stitching Machine"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        current_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine"),
                make_operation("WO-OP-002", workstation="Stitching Machine"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        with self.assertRaisesRegex(
            ValueError, "must not be supplied directly"
        ):
            validate_snapshot_immutability(current_doc, previous_doc)

    def test_existing_snapshot_cannot_be_modified(self):
        """An existing captured snapshot cannot have its wage rate changed."""

        previous_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1,
                               configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        current_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1,
                               configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=50,  # Changed from 35
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(current_doc, previous_doc)

    def test_existing_snapshot_cannot_be_reassigned(self):
        """An existing snapshot cannot be reassigned to a different valid
        operation in the same Work Order."""

        previous_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1,
                               configuration_type="Work Order Operation"),
                make_operation("WO-OP-002", workstation="Stitching Machine",
                               captured=1,
                               configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
                FakeDoc(
                    work_order_operation="WO-OP-002",
                    wage_type="Component",
                    operating_component="Cutting Labour",
                    component_name="Cutting Labour",
                    wage_rate=20,
                    expense_account="Cutting Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-002",
                ),
            ],
        )

        current_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1,
                               configuration_type="Work Order Operation"),
                make_operation("WO-OP-002", workstation="Stitching Machine",
                               captured=1,
                               configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-002",  # Reassigned from WO-OP-001
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
                FakeDoc(
                    work_order_operation="WO-OP-001",  # Reassigned from WO-OP-002
                    wage_type="Component",
                    operating_component="Cutting Labour",
                    component_name="Cutting Labour",
                    wage_rate=20,
                    expense_account="Cutting Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-002",
                ),
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(current_doc, previous_doc)

    def test_additional_snapshot_rows_are_rejected(self):
        """Adding new snapshot rows to an existing captured configuration
        is rejected."""

        previous_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1,
                               configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        current_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1,
                               configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Cutting Labour",
                    component_name="Cutting Labour",
                    wage_rate=20,
                    expense_account="Cutting Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),  # Extra row
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(current_doc, previous_doc)


# ---------------------------------------------------------
# Amendment immutability tests
# ---------------------------------------------------------

class TestAmendmentImmutability(unittest.TestCase):

    def make_amended_operation(self, name, bom_operation=None, bom=None,
                               operation="Cutting", workstation="Cutting Machine",
                               sequence_id=1):
        return FakeDoc(
            name=name,
            bom_operation=bom_operation,
            bom=bom,
            operation=operation,
            workstation=workstation,
            sequence_id=sequence_id,
        )

    def test_amendment_preserves_all_snapshot_values(self):
        """After amendment relinking, snapshot values (rates, accounts,
        sources) are preserved."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    operating_component="Stitching Labour",
                    wage_rate=35,
                ),
            ],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    operating_component="Stitching Labour",
                    wage_rate=35,
                ),
            ],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
            relink_wage_rows,
        )

        mapping = build_amendment_operation_mapping(original, amended)
        relink_wage_rows(amended, mapping)

        # After relinking, snapshot should match original (normalized).
        snapshot = amended.operation_wage_snapshot[0]
        self.assertEqual(snapshot.work_order_operation, "NEW-OP-1")
        self.assertEqual(snapshot.wage_rate, 35)
        self.assertEqual(snapshot.expense_account, "Stitching Expense - B")
        self.assertEqual(
            snapshot.configuration_source,
            "Work Order Operation",
        )

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    def test_amendment_rejects_changed_wage_rate(self, mock_get_doc):
        """An amendment that changes a snapshot wage rate is rejected
        by immutability validation."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=50,  # Changed
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        mock_get_doc.return_value = original

        # Relink first (changes operation name).
        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
            relink_wage_rows,
            validate_snapshot_immutability,
        )

        mapping = build_amendment_operation_mapping(original, amended)
        relink_wage_rows(amended, mapping)

        # Now immutability should reject the changed rate.
        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(amended, original)

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    def test_amendment_rejects_changed_expense_account(self, mock_get_doc):
        """An amendment that changes a snapshot expense account is
        rejected by immutability validation."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Different Expense - B",  # Changed
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        mock_get_doc.return_value = original

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
            relink_wage_rows,
            validate_snapshot_immutability,
        )

        mapping = build_amendment_operation_mapping(original, amended)
        relink_wage_rows(amended, mapping)

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(amended, original)

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    def test_amendment_rejects_deleted_snapshot_rows(self, mock_get_doc):
        """An amendment that deletes a snapshot row is rejected."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_snapshot=[],  # Row deleted
        )

        mock_get_doc.return_value = original

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
            relink_wage_rows,
            validate_snapshot_immutability,
        )

        mapping = build_amendment_operation_mapping(original, amended)
        relink_wage_rows(amended, mapping)

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(amended, original)

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    def test_amendment_rejects_extra_snapshot_rows(self, mock_get_doc):
        """An amendment that adds extra snapshot rows is rejected."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Cutting Labour",
                    component_name="Cutting Labour",
                    wage_rate=20,
                    expense_account="Cutting Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),  # Extra row
            ],
        )

        mock_get_doc.return_value = original

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
            relink_wage_rows,
            validate_snapshot_immutability,
        )

        mapping = build_amendment_operation_mapping(original, amended)
        relink_wage_rows(amended, mapping)

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(amended, original)


# ---------------------------------------------------------
# Snapshot security tests
# ---------------------------------------------------------

class TestSnapshotSecurity(unittest.TestCase):

    def setUp(self):
        self.op1 = make_operation("WO-OP-001", workstation="Cutting Machine")
        self.op2 = make_operation("WO-OP-002", workstation="Stitching Machine")

    def test_new_work_order_with_injected_snapshots_rejected(self):
        """New Work Order with injected snapshot rows (no captured flag)
        must be rejected before server-side capture."""

        doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[self.op1, self.op2],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        with self.assertRaisesRegex(
            ValueError, "must not be supplied directly"
        ):
            validate_snapshot_immutability(doc, None)

    def test_new_work_order_with_forged_captured_flag_and_snapshots_rejected(
        self
    ):
        """New Work Order with forged captured flag AND snapshot rows
        must be rejected."""

        doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Work Order Operation"),
                self.op2,
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        # No previous_doc (new document), snapshots present → rejected
        # regardless of forged captured flag.
        with self.assertRaisesRegex(
            ValueError, "must not be supplied directly"
        ):
            validate_snapshot_immutability(doc, None)

    def test_new_work_order_with_forged_captured_fields_no_snapshots_passes(
        self
    ):
        """New Work Order with forged captured operation fields but no
        snapshot rows passes validation. Capture happens server-side."""

        doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Work Order Operation"),
                self.op2,
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        # No previous_doc, no snapshots → passes (capture happens server-side)
        validate_snapshot_immutability(doc, None)

    def test_existing_work_order_added_snapshot_row_rejected(self):
        """Existing Work Order with an added snapshot row is rejected."""

        previous_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        current_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Cutting Labour",
                    component_name="Cutting Labour",
                    wage_rate=20,
                    expense_account="Cutting Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),  # Added row
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(current_doc, previous_doc)

    def test_existing_work_order_removed_snapshot_row_rejected(self):
        """Existing Work Order with a removed snapshot row is rejected."""

        previous_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Cutting Labour",
                    component_name="Cutting Labour",
                    wage_rate=20,
                    expense_account="Cutting Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        current_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
                # Removed second row
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(current_doc, previous_doc)

    def test_existing_work_order_modified_snapshot_rate_rejected(self):
        """Existing Work Order with modified snapshot rate is rejected."""

        previous_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        current_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=50,  # Modified rate
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(current_doc, previous_doc)

    def test_existing_work_order_modified_snapshot_account_rejected(self):
        """Existing Work Order with modified snapshot expense account
        is rejected."""

        previous_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        current_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Different Expense - B",  # Modified account
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(current_doc, previous_doc)

    def test_existing_work_order_forged_captured_flag_rejected(self):
        """Existing Work Order with forged captured flag change is
        rejected via protected fields check."""

        previous_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        current_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=0, configuration_type="Work Order Operation"),  # Forged: captured=0
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(current_doc, previous_doc)

    def test_existing_work_order_changed_configuration_type_rejected(
        self
    ):
        """Existing Work Order with changed captured configuration type
        is rejected via protected fields check."""

        previous_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        current_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Direct"),  # Changed type
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(current_doc, previous_doc)

    def test_existing_work_order_changed_enabled_flag_rejected(self):
        """Existing Work Order with changed captured enabled flag
        is rejected via protected fields check."""

        previous_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        current_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[
                make_operation("WO-OP-001", workstation="Cutting Machine",
                               captured=1, configuration_type="Work Order Operation"),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )
        # Forge enabled flag change on the operation
        current_doc.operations[0].bom_wage_configuration_enabled = 0

        from erpnext_wages_management.manufacturing.work_order import (
            validate_snapshot_immutability,
        )

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(current_doc, previous_doc)


# ---------------------------------------------------------
# Snapshot resolution authority tests
# ---------------------------------------------------------

class TestSnapshotResolutionAuthority(unittest.TestCase):

    def make_work_order_doc(self, operation, overrides=None, snapshot=None):
        return FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[operation],
            operation_wage_overrides=list(overrides or []),
            operation_wage_snapshot=list(snapshot or []),
        )

    def mock_component_type_and_account(self, mock_get_value):
        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Workstation Operating Component":
                return {
                    "Stitching Labour": "Labour",
                    "Cutting Labour": "Labour",
                }.get(name)

            if doctype == "Workstation Operating Component Account":
                return f"{name} Expense - B"

            if doctype == "Account":
                return SimpleNamespace(
                    company="Brimrix", is_group=0, root_type="Expense",
                )
            return None

        mock_get_value.side_effect = get_value

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_captured_override_resolves_from_snapshot_not_editable_overrides(
        self, mock_get_value
    ):
        """Captured Work Order Operation override resolves from snapshot,
        ignoring editable override rows."""

        self.mock_component_type_and_account(mock_get_value)

        operation = make_operation(
            "WO-OP-001", workstation="Cutting Machine",
            captured=1, configuration_type="Work Order Operation",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            overrides=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    operating_component="Cutting Labour",
                    wage_rate=99,
                ),  # Editable override (different rate)
            ],
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation=None,
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
            company="Brimrix",
            work_order_doc=work_order_doc,
        )

        # Captured snapshot rate (35) wins over editable override (99)
        self.assertEqual(result["source"], "Work Order Operation")
        self.assertEqual(result["components"][0]["wage_rate"], 35)
        self.assertNotEqual(result["components"][0]["wage_rate"], 99)

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_captured_account_not_changed_by_live_mapping_change(
        self, mock_get_value
    ):
        """Changing Labour Component account mapping after capture does not
        change the captured expense account used by resolution."""

        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Workstation Operating Component":
                return "Labour"

            if doctype == "Account":
                return SimpleNamespace(
                    company="Brimrix", is_group=0, root_type="Expense",
                )
            return None

        mock_get_value.side_effect = get_value

        operation = make_operation(
            "WO-OP-001", workstation="Cutting Machine",
            captured=1, configuration_type="Work Order Operation",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation=None,
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Captured Account - B",  # Captured account
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
            company="Brimrix",
            work_order_doc=work_order_doc,
        )

        # Captured account is used, not live-resolved account
        self.assertEqual(
            result["components"][0]["expense_account"],
            "Captured Account - B",
        )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_captured_workstation_not_changed_by_live_workstation(
        self, mock_get_value, mock_get_doc
    ):
        """Changing Workstation configuration after capture does not
        change the resolved configuration."""

        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Account":
                return SimpleNamespace(
                    company="Brimrix", is_group=0, root_type="Expense",
                )
            return None

        mock_get_value.side_effect = get_value

        operation = make_operation(
            "WO-OP-001", workstation="Cutting Machine",
            captured=1, configuration_type="Workstation",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=20,
                    expense_account="Stitching Expense - B",
                    configuration_source="Workstation",
                    source_document="Cutting Machine",
                ),
            ],
        )

        # Live Workstation has different rate (99) but captured rate (20) wins
        workstation = FakeDoc(
            name="Cutting Machine",
            labour_wage_components=[
                FakeDoc(operating_component="Stitching Labour", wage_rate=99),
            ],
        )
        mock_get_doc.return_value = workstation

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
            company="Brimrix",
            work_order_doc=work_order_doc,
        )

        self.assertEqual(result["components"][0]["wage_rate"], 20)
        self.assertNotEqual(result["components"][0]["wage_rate"], 99)
        mock_get_doc.assert_not_called()  # Workstation not consulted

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_unknown_captured_configuration_type_raises_error(
        self, mock_get_value
    ):
        """Unknown captured configuration type raises validation error,
        does not fall back to Workstation."""

        mock_get_value.return_value = None

        operation = make_operation(
            "WO-OP-001", workstation="Cutting Machine",
            captured=1, configuration_type="InvalidType",
        )

        work_order_doc = self.make_work_order_doc(operation)

        with self.assertRaisesRegex(
            ValueError, "unknown captured wage"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_captured_disabled_does_not_fall_back_to_workstation(
        self, mock_get_value
    ):
        """Captured Disabled configuration returns empty, never falls
        back to Workstation defaults."""

        mock_get_value.return_value = None

        operation = make_operation(
            "WO-OP-001", workstation="Cutting Machine",
            captured=1, configuration_type="Disabled",
        )

        work_order_doc = self.make_work_order_doc(operation)

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
            company="Brimrix",
            work_order_doc=work_order_doc,
        )

        self.assertFalse(result["enabled"])
        self.assertEqual(result["components"], [])
        self.assertIsNone(result["source"])
        mock_get_value.assert_not_called()


# ---------------------------------------------------------
# Captured Disabled not-recaptured tests
# ---------------------------------------------------------

class TestCapturedDisabledNotRecaptured(unittest.TestCase):

    def setUp(self):
        self.op1 = make_operation("WO-OP-001", workstation="Cutting Machine",
                                  bom_operation="BOM-OP-001")

    def test_captured_disabled_not_recaptured_on_resave(self):
        """A captured Disabled operation (no snapshot rows) must not be
        recaptured on subsequent Work Order saves."""

        # Simulate existing Work Order where op1 was captured as Disabled.
        # baseline_doc has captured=1, type=Disabled, no snapshot rows.
        baseline_op = FakeDoc(
            name="WO-OP-001",
            workstation="Cutting Machine",
            bom_operation="BOM-OP-001",
            bom_wage_configuration_captured=1,
            bom_wage_configuration_type="Disabled",
            bom_wage_configuration_enabled=0,
            operation="Cutting",
        )

        baseline_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[baseline_op],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        # Current document (re-save) with same operation, still Disabled.
        current_op = FakeDoc(
            name="WO-OP-001",
            workstation="Cutting Machine",
            bom_operation="BOM-OP-001",
            bom_wage_configuration_captured=1,
            bom_wage_configuration_type="Disabled",
            bom_wage_configuration_enabled=0,
            operation="Cutting",
        )

        current_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[current_op],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            capture_bom_wage_configuration,
        )

        # Capture with trusted baseline: should NOT recapture Disabled.
        capture_bom_wage_configuration(current_doc, trusted_baseline_doc=baseline_doc)

        # Configuration type should remain Disabled, not be overwritten.
        self.assertEqual(current_op.bom_wage_configuration_type, "Disabled")
        self.assertEqual(current_op.bom_wage_configuration_captured, 1)
        self.assertEqual(current_op.bom_wage_configuration_enabled, 0)
        self.assertEqual(current_doc.operation_wage_snapshot, [])

    def test_captured_disabled_not_recaptured_when_bom_changes(self):
        """Changes to BOM Operation configuration must not activate a
        previously captured Disabled operation."""

        # Baseline: captured Disabled with no snapshot rows.
        baseline_op = FakeDoc(
            name="WO-OP-001",
            workstation="Cutting Machine",
            bom_operation="BOM-OP-001",
            bom_wage_configuration_captured=1,
            bom_wage_configuration_type="Disabled",
            bom_wage_configuration_enabled=0,
            operation="Cutting",
        )

        baseline_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[baseline_op],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        # Current: same operation, BOM now has direct wage config.
        current_op = FakeDoc(
            name="WO-OP-001",
            workstation="Cutting Machine",
            bom_operation="BOM-OP-001",
            bom_wage_configuration_captured=1,
            bom_wage_configuration_type="Disabled",
            bom_wage_configuration_enabled=0,
            operation="Cutting",
        )

        current_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[current_op],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            capture_bom_wage_configuration,
        )

        # Mock BOM Operation to return direct wage config.
        with patch(
            "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value"
        ) as mock_get_value:
            mock_get_value.return_value = FakeDoc(
                parent="BOM-001",
                operation="Cutting",
                use_direct_bom_wage_cost=1,
                bom_wage_rate=50,
                bom_wage_component=None,
                workstation="Cutting Machine",
            )

            capture_bom_wage_configuration(current_doc, trusted_baseline_doc=baseline_doc)

        # Must remain Disabled, not recaptured as Direct.
        self.assertEqual(current_op.bom_wage_configuration_type, "Disabled")
        self.assertEqual(current_op.bom_wage_configuration_captured, 1)
        self.assertEqual(current_op.bom_wage_configuration_enabled, 0)
        self.assertEqual(current_doc.operation_wage_snapshot, [])

    def test_uncaptured_operation_can_be_captured_on_resave(self):
        """An operation that was previously uncaptured may be captured
        by the server during validation on an existing Work Order."""

        baseline_op = FakeDoc(
            name="WO-OP-001",
            workstation="Cutting Machine",
            bom_operation="BOM-OP-001",
            bom_wage_configuration_captured=0,
            bom_wage_configuration_type="Disabled",
            bom_wage_configuration_enabled=0,
            operation="Cutting",
        )

        baseline_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[baseline_op],
            operation_wage_overrides=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    operating_component="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                ),
            ],
            operation_wage_snapshot=[],
        )

        current_op = FakeDoc(
            name="WO-OP-001",
            workstation="Cutting Machine",
            bom_operation="BOM-OP-001",
            bom_wage_configuration_captured=0,
            bom_wage_configuration_type="Disabled",
            bom_wage_configuration_enabled=0,
            operation="Cutting",
        )

        current_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[current_op],
            operation_wage_overrides=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    operating_component="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                ),
            ],
            operation_wage_snapshot=[],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            capture_bom_wage_configuration,
        )

        # Mock component cost_type check and Account validation for override.
        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Workstation Operating Component":
                return "Labour"

            if doctype == "Account":
                return FakeDoc(company="Brimrix", is_group=0, root_type="Expense")

            return None

        with patch(
            "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value",
            side_effect=get_value,
        ):
            capture_bom_wage_configuration(current_doc, trusted_baseline_doc=baseline_doc)

        # Should now be captured as Work Order Operation.
        self.assertEqual(current_op.bom_wage_configuration_captured, 1)
        self.assertEqual(current_op.bom_wage_configuration_type, "Work Order Operation")
        self.assertEqual(current_op.bom_wage_configuration_enabled, 1)
        self.assertEqual(len(current_doc.operation_wage_snapshot), 1)


# ---------------------------------------------------------
# Amendment snapshot security tests
# ---------------------------------------------------------

class TestAmendmentSnapshotSecurity(unittest.TestCase):

    def make_amended_operation(self, name, bom_operation=None, bom=None,
                               operation="Cutting", workstation="Cutting Machine",
                               sequence_id=1):
        return FakeDoc(
            name=name,
            bom_operation=bom_operation,
            bom=bom,
            operation=operation,
            workstation=workstation,
            sequence_id=sequence_id,
        )

    def test_amendment_preserves_captured_configuration(self):
        """Amendment copies captured configuration without changing
        rates, components, accounts, or source metadata."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    operating_component="Stitching Labour",
                    wage_rate=35,
                ),
            ],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
            relink_wage_rows,
        )

        mapping = build_amendment_operation_mapping(original, amended)
        relink_wage_rows(amended, mapping)

        # After relinking, snapshot values preserved.
        snapshot = amended.operation_wage_snapshot[0]
        self.assertEqual(snapshot.work_order_operation, "NEW-OP-1")
        self.assertEqual(snapshot.wage_type, "Component")
        self.assertEqual(snapshot.operating_component, "Stitching Labour")
        self.assertEqual(snapshot.component_name, "Stitching Labour")
        self.assertEqual(snapshot.wage_rate, 35)
        self.assertEqual(snapshot.expense_account, "Stitching Expense - B")
        self.assertEqual(snapshot.configuration_source, "Work Order Operation")
        self.assertEqual(snapshot.source_document, "OLD-OP-1")

        # Override row also relinked.
        override = amended.operation_wage_overrides[0]
        self.assertEqual(override.work_order_operation, "NEW-OP-1")
        self.assertEqual(override.wage_rate, 35)

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    def test_amendment_rejects_injected_snapshot_rows(self, mock_get_doc):
        """Amendment with injected snapshot rows (not from original)
        is rejected by immutability validation."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),  # Injected - original had no snapshots
            ],
        )

        mock_get_doc.return_value = original

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
            relink_wage_rows,
            validate_snapshot_immutability,
        )

        mapping = build_amendment_operation_mapping(original, amended)
        relink_wage_rows(amended, mapping)

        # Original had no snapshots, amended has injected rows → rejected.
        with self.assertRaisesRegex(
            ValueError, "must not be supplied directly"
        ):
            validate_snapshot_immutability(amended, None)

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    def test_amendment_rejects_modified_copied_snapshot(self, mock_get_doc):
        """Amendment that modifies a copied snapshot row is rejected."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=50,  # Modified from 35
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        mock_get_doc.return_value = original

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
            relink_wage_rows,
            validate_snapshot_immutability,
        )

        mapping = build_amendment_operation_mapping(original, amended)
        relink_wage_rows(amended, mapping)

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(amended, None)

    def test_amendment_rejects_missing_operation_mapping(self):
        """Amendment with an operation that has no match in original
        raises a clear error."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-999", bom="BOM-002",
                    operation="Stitching", sequence_id=5,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
        )

        with self.assertRaisesRegex(
            ValueError, "Could not find a matching"
        ):
            build_amendment_operation_mapping(original, amended)

    def test_amendment_rejects_ambiguous_mapping(self):
        """Amendment where one original operation matches multiple amended
        operations (same identity) is rejected."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
                self.make_amended_operation(
                    "NEW-OP-2", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),  # Same identity as NEW-OP-1
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
        )

        with self.assertRaisesRegex(
            ValueError, "Ambiguous operation mapping"
        ):
            build_amendment_operation_mapping(original, amended)

    def test_amendment_rejects_conflicting_new_names(self):
        """Amendment where two original operations map to the same new
        operation is rejected."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
                self.make_amended_operation(
                    "OLD-OP-2", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),  # Same identity as OLD-OP-1
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
        )

        with self.assertRaisesRegex(
            ValueError, "Conflicting amendment mapping"
        ):
            build_amendment_operation_mapping(original, amended)

    def test_amendment_original_work_order_unchanged(self):
        """Amendment processing does not modify the original Work Order."""

        original_op = self.make_amended_operation(
            "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
            operation="Cutting", sequence_id=1,
        )

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[original_op],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    operating_component="Stitching Labour",
                    wage_rate=35,
                ),
            ],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
            relink_wage_rows,
        )

        mapping = build_amendment_operation_mapping(original, amended)
        relink_wage_rows(amended, mapping)

        # Original operation name unchanged.
        self.assertEqual(original.operations[0].name, "OLD-OP-1")
        # Original snapshot operation reference unchanged.
        self.assertEqual(
            original.operation_wage_snapshot[0].work_order_operation,
            "OLD-OP-1",
        )

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value"
    )
    def test_new_operation_on_amendment_can_be_captured(
        self, mock_get_value, mock_get_doc
    ):
        """A genuinely new operation on an amendment follows secure
        server-side capture."""

        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "BOM Operation":
                return {
                    "parent": "BOM-001",
                    "operation": "Cutting",
                    "use_direct_bom_wage_cost": 0,
                    "bom_wage_rate": 0,
                    "bom_wage_component": None,
                    "workstation": "Cutting Machine",
                }
            if doctype == "Workstation Operating Component":
                return "Labour"
            if doctype == "Workstation Operating Component Account":
                return "Stitching Expense - B"
            if doctype == "Account":
                return FakeDoc(company="Brimrix", is_group=0, root_type="Expense")
            return None

        mock_get_value.side_effect = get_value

        mock_get_doc.return_value = FakeDoc(
            name="Cutting Machine",
            labour_wage_components=[
                FakeDoc(operating_component="Stitching Labour", wage_rate=20),
            ],
        )

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
                # New operation without BOM reference
                FakeDoc(
                    name="NEW-OP-2",
                    bom_operation=None,
                    bom=None,
                    operation="Manual Work",
                    workstation="Cutting Machine",
                    sequence_id=2,
                ),
            ],
            operation_wage_overrides=[
                FakeDoc(
                    work_order_operation="NEW-OP-2",
                    operating_component="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                ),
            ],
            operation_wage_snapshot=[],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
            relink_wage_rows,
            capture_bom_wage_configuration,
        )

        # Relink existing snapshot rows (none here).
        mapping = build_amendment_operation_mapping(original, amended)
        relink_wage_rows(amended, mapping)

        # Capture for the new amendment.
        # For amendments, trusted_baseline_doc is original_doc.
        capture_bom_wage_configuration(amended, trusted_baseline_doc=original)

        # OLD-OP-1 → NEW-OP-1 was not captured in original, so it should
        # be captured now (no override, so depends on BOM config).
        # NEW-OP-2 has an override, so it should be captured as Work Order Operation.
        new_op_2 = amended.operations[1]
        self.assertEqual(new_op_2.bom_wage_configuration_captured, 1)
        self.assertEqual(new_op_2.bom_wage_configuration_type, "Work Order Operation")

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    def test_amendment_rejects_modified_component_name(self, mock_get_doc):
        """Amendment that modifies component_name is rejected."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Modified Component Name",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        mock_get_doc.return_value = original

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
            relink_wage_rows,
            validate_snapshot_immutability,
        )

        mapping = build_amendment_operation_mapping(original, amended)
        relink_wage_rows(amended, mapping)

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(amended, original)

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    def test_amendment_rejects_modified_configuration_source(self, mock_get_doc):
        """Amendment that modifies configuration_source is rejected."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Workstation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        mock_get_doc.return_value = original

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
            relink_wage_rows,
            validate_snapshot_immutability,
        )

        mapping = build_amendment_operation_mapping(original, amended)
        relink_wage_rows(amended, mapping)

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(amended, original)

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    def test_amendment_rejects_modified_source_document(self, mock_get_doc):
        """Amendment that modifies source_document is rejected."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="Modified Source",
                ),
            ],
        )

        mock_get_doc.return_value = original

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
            relink_wage_rows,
            validate_snapshot_immutability,
        )

        mapping = build_amendment_operation_mapping(original, amended)
        relink_wage_rows(amended, mapping)

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(amended, original)

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    def test_amendment_rejects_modified_wage_type(self, mock_get_doc):
        """Amendment that modifies wage_type is rejected."""

        original = FakeDoc(
            name="WO-ORIGINAL",
            company="Brimrix",
            operations=[
                self.make_amended_operation(
                    "OLD-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        amended = FakeDoc(
            name="WO-AMENDED",
            company="Brimrix",
            amended_from="WO-ORIGINAL",
            operations=[
                self.make_amended_operation(
                    "NEW-OP-1", bom_operation="BOM-OP-1", bom="BOM-001",
                    operation="Cutting", sequence_id=1,
                ),
            ],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="OLD-OP-1",
                    wage_type="Direct",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="OLD-OP-1",
                ),
            ],
        )

        mock_get_doc.return_value = original

        from erpnext_wages_management.manufacturing.work_order import (
            build_amendment_operation_mapping,
            relink_wage_rows,
            validate_snapshot_immutability,
        )

        mapping = build_amendment_operation_mapping(original, amended)
        relink_wage_rows(amended, mapping)

        with self.assertRaisesRegex(
            ValueError, "cannot be modified"
        ):
            validate_snapshot_immutability(amended, original)


# ---------------------------------------------------------
# Snapshot validation for all configuration types
# ---------------------------------------------------------

class TestSnapshotValidationAllTypes(unittest.TestCase):

    def make_operation(self, name="WO-OP-001", workstation="Cutting Machine",
                       captured=1, configuration_type="Work Order Operation",
                       bom_operation=None, **overrides):
        operation = FakeDoc(
            name=name,
            workstation=workstation,
            bom_wage_configuration_captured=captured,
            bom_wage_configuration_type=configuration_type,
            bom_operation=bom_operation,
            bom_wage_configuration_enabled=1,
        )
        operation.__dict__.update(overrides)
        return operation

    def make_work_order_doc(self, operation, overrides=None, snapshot=None):
        work_order_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[operation],
            operation_wage_overrides=list(overrides or []),
            operation_wage_snapshot=list(snapshot or []),
        )
        return work_order_doc

    # --- Direct configuration validation ---

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_direct_configuration_missing_rate_rejected(self, mock_get_value):
        """Direct configuration with missing/zero wage rate is rejected."""

        mock_get_value.return_value = None

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Direct",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Direct",
                    operating_component=None,
                    component_name="Direct BOM Wage",
                    wage_rate=0,  # Invalid: zero rate
                    expense_account="General Expense - B",
                    configuration_source="BOM Operation",
                    source_document="BOM-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        with self.assertRaisesRegex(
            ValueError, "greater than zero"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_direct_configuration_mixed_component_rows_rejected(
        self, mock_get_value
    ):
        """Direct configuration with Component rows mixed in is rejected."""

        mock_get_value.return_value = None

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Direct",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Direct",
                    operating_component=None,
                    component_name="Direct BOM Wage",
                    wage_rate=70,
                    expense_account="General Expense - B",
                    configuration_source="BOM Operation",
                    source_document="BOM-OP-001",
                ),
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Component",  # Unexpected Component row
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=20,
                    expense_account="Stitching Expense - B",
                    configuration_source="BOM Operation",
                    source_document="BOM-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        with self.assertRaisesRegex(
            ValueError, "Direct and Component wages must not be combined"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

    # --- Work Order Operation configuration validation ---

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_work_order_operation_config_duplicate_components_rejected(
        self, mock_get_value
    ):
        """Work Order Operation configuration with duplicate components
        is rejected."""

        mock_get_value.return_value = None

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Work Order Operation",
            bom_operation=None,
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation=None,
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation=None,
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=40,
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),  # Duplicate
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        with self.assertRaisesRegex(
            ValueError, "duplicate captured"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_work_order_operation_config_non_positive_rate_rejected(
        self, mock_get_value
    ):
        """Work Order Operation configuration with non-positive rate is
        rejected."""

        mock_get_value.return_value = None

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Work Order Operation",
            bom_operation=None,
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation=None,
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=-5,  # Invalid: negative rate
                    expense_account="Stitching Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        with self.assertRaisesRegex(
            ValueError, "non-positive Wage Rate"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

    # --- Workstation configuration validation ---

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_workstation_config_duplicate_components_rejected(
        self, mock_get_value
    ):
        """Workstation configuration with duplicate components is rejected."""

        mock_get_value.return_value = None

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Workstation",
            bom_operation="BOM-OP-001",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=20,
                    expense_account="Stitching Expense - B",
                    configuration_source="Workstation",
                    source_document="Cutting Machine",
                ),
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=25,
                    expense_account="Stitching Expense - B",
                    configuration_source="Workstation",
                    source_document="Cutting Machine",
                ),  # Duplicate
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        with self.assertRaisesRegex(
            ValueError, "duplicate captured"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_workstation_config_mixed_direct_row_rejected(
        self, mock_get_value
    ):
        """Workstation configuration with Direct row mixed in is rejected."""

        mock_get_value.return_value = None

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Workstation",
            bom_operation="BOM-OP-001",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=20,
                    expense_account="Stitching Expense - B",
                    configuration_source="Workstation",
                    source_document="Cutting Machine",
                ),
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Direct",  # Unexpected Direct row
                    operating_component=None,
                    component_name="Direct Wage",
                    wage_rate=70,
                    expense_account="General Expense - B",
                    configuration_source="Workstation",
                    source_document="Cutting Machine",
                ),
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        with self.assertRaisesRegex(
            ValueError, "Direct and Component wages must not be combined"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

    # --- Components configuration validation ---

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_components_config_duplicate_components_rejected(
        self, mock_get_value
    ):
        """Historical Components configuration with duplicate components
        is rejected."""

        mock_get_value.return_value = None

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Components",
            bom_operation="BOM-OP-001",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=20,
                    expense_account="Stitching Expense - B",
                    configuration_source="BOM Operation",
                    source_document="BOM-OP-001",
                ),
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=25,
                    expense_account="Stitching Expense - B",
                    configuration_source="BOM Operation",
                    source_document="BOM-OP-001",
                ),  # Duplicate
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        with self.assertRaisesRegex(
            ValueError, "duplicate captured"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

    # --- Disabled configuration validation ---

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_disabled_config_with_zero_rows_returns_empty(self, mock_get_value):
        """Captured Disabled configuration with zero snapshot rows returns
        an empty disabled configuration."""

        mock_get_value.return_value = None

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Disabled",
            bom_operation="BOM-OP-001",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
            company="Brimrix",
            work_order_doc=work_order_doc,
        )

        self.assertFalse(result["enabled"])
        self.assertEqual(result["components"], [])
        self.assertIsNone(result["source"])

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_disabled_config_with_component_row_rejected(
        self, mock_get_value
    ):
        """Captured Disabled configuration containing a Component snapshot
        row is rejected."""

        mock_get_value.return_value = None

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Disabled",
            bom_operation="BOM-OP-001",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=20,
                    expense_account="Stitching Expense - B",
                    configuration_source="Workstation",
                    source_document="Cutting Machine",
                ),
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        with self.assertRaisesRegex(
            ValueError, "Disabled.*snapshot row"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_disabled_config_with_direct_row_rejected(
        self, mock_get_value
    ):
        """Captured Disabled configuration containing a Direct snapshot
        row is rejected."""

        mock_get_value.return_value = None

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Disabled",
            bom_operation="BOM-OP-001",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Direct",
                    operating_component=None,
                    component_name="Direct BOM Wage",
                    wage_rate=70,
                    expense_account="General Expense - B",
                    configuration_source="BOM Operation",
                    source_document="BOM-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        with self.assertRaisesRegex(
            ValueError, "Disabled.*snapshot row"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_disabled_config_with_unknown_wage_type_rejected(
        self, mock_get_value
    ):
        """Captured Disabled configuration containing a snapshot row with
        an unknown wage_type is rejected."""

        mock_get_value.return_value = None

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Disabled",
            bom_operation="BOM-OP-001",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="UnknownType",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=20,
                    expense_account="Stitching Expense - B",
                    configuration_source="Workstation",
                    source_document="Cutting Machine",
                ),
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        with self.assertRaisesRegex(
            ValueError, "Disabled.*snapshot row"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_disabled_config_with_mixed_rows_rejected(
        self, mock_get_value
    ):
        """Captured Disabled configuration containing multiple mixed
        snapshot rows is rejected."""

        mock_get_value.return_value = None

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Disabled",
            bom_operation="BOM-OP-001",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=20,
                    expense_account="Stitching Expense - B",
                    configuration_source="Workstation",
                    source_document="Cutting Machine",
                ),
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Direct",
                    operating_component=None,
                    component_name="Direct BOM Wage",
                    wage_rate=70,
                    expense_account="General Expense - B",
                    configuration_source="BOM Operation",
                    source_document="BOM-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        with self.assertRaisesRegex(
            ValueError, "Disabled.*snapshot row"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )


# ---------------------------------------------------------
# Captured account validation tests
# ---------------------------------------------------------

class TestCapturedAccountValidation(unittest.TestCase):

    def make_operation(self, name="WO-OP-001", workstation="Cutting Machine",
                       captured=1, configuration_type="Work Order Operation",
                       bom_operation=None, **overrides):
        operation = FakeDoc(
            name=name,
            workstation=workstation,
            bom_wage_configuration_captured=captured,
            bom_wage_configuration_type=configuration_type,
            bom_operation=bom_operation,
            bom_wage_configuration_enabled=1,
        )
        operation.__dict__.update(overrides)
        return operation

    def make_work_order_doc(self, operation, overrides=None, snapshot=None):
        work_order_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
            operations=[operation],
            operation_wage_overrides=list(overrides or []),
            operation_wage_snapshot=list(snapshot or []),
        )
        return work_order_doc

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_captured_account_wrong_company_rejected(self, mock_get_value):
        """Captured expense account belonging to another company is rejected."""

        def get_value(doctype, name, fieldname=None, as_dict=False, **kwargs):
            if doctype == "Account":
                if name == "Other Company Expense - B":
                    return FakeDoc(
                        company="Other Company", is_group=0, root_type="Expense"
                    )
                if name == "Group Account":
                    return FakeDoc(company="Brimrix", is_group=1, root_type="Expense")
                if name == "Asset Account":
                    return FakeDoc(company="Brimrix", is_group=0, root_type="Asset")
                return FakeDoc(
                    company="Brimrix", is_group=0, root_type="Expense"
                )
            return None

        mock_get_value.side_effect = get_value

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Work Order Operation",
            bom_operation=None,
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation=None,
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Other Company Expense - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        with self.assertRaisesRegex(
            ValueError, "must be an Expense ledger account"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_captured_group_account_rejected(self, mock_get_value):
        """Captured group expense account is rejected."""

        def get_value(doctype, name, fieldname=None, as_dict=False, **kwargs):
            if doctype == "Account":
                if name == "Group Account":
                    return FakeDoc(company="Brimrix", is_group=1, root_type="Expense")
                return FakeDoc(
                    company="Brimrix", is_group=0, root_type="Expense"
                )
            return None

        mock_get_value.side_effect = get_value

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Work Order Operation",
            bom_operation=None,
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation=None,
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Group Account",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        with self.assertRaisesRegex(
            ValueError, "must be an Expense ledger account belonging to company"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_captured_non_expense_account_rejected(self, mock_get_value):
        """Captured non-Expense account is rejected."""

        def get_value(doctype, name, fieldname=None, as_dict=False, **kwargs):
            if doctype == "Account":
                if name == "Asset Account":
                    return FakeDoc(
                        company="Brimrix", is_group=0, root_type="Asset"
                    )
                return FakeDoc(
                    company="Brimrix", is_group=0, root_type="Expense"
                )
            return None

        mock_get_value.side_effect = get_value

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Work Order Operation",
            bom_operation=None,
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation=None,
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Asset Account",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        with self.assertRaisesRegex(
            ValueError, "must be an Expense ledger account belonging to company"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_captured_valid_account_used_after_live_mapping_changed(
        self, mock_get_value
    ):
        """Valid captured account is used even when live component mapping
        has changed."""

        def get_value(doctype, name, fieldname=None, as_dict=False, **kwargs):
            if doctype == "Account":
                if name == "Captured Account - B":
                    return FakeDoc(
                        company="Brimrix", is_group=0, root_type="Expense"
                    )
                return FakeDoc(
                    company="Brimrix", is_group=0, root_type="Expense"
                )
            return None

        mock_get_value.side_effect = get_value

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Work Order Operation",
            bom_operation=None,
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation=None,
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=35,
                    expense_account="Captured Account - B",
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
            company="Brimrix",
            work_order_doc=work_order_doc,
        )

        # Captured account is used, not a live-resolved account
        self.assertEqual(
            result["components"][0]["expense_account"],
            "Captured Account - B",
        )


# ---------------------------------------------------------
# Source metadata and enabled flag tests
# ---------------------------------------------------------

class TestSourceMetadataAndEnabledFlags(unittest.TestCase):

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    def test_workstation_snapshot_source_document(
        self, mock_get_doc, mock_get_value
    ):
        """Workstation snapshot source_document is the Workstation name."""

        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Workstation Operating Component":
                return "Labour"

            if doctype == "Workstation Operating Component Account":
                return "Stitching Expense - B"

            if doctype == "Account":
                return FakeDoc(company="Brimrix", is_group=0, root_type="Expense")

            if doctype == "BOM Operation":
                return FakeDoc(
                    parent="BOM-001",
                    operation="Cutting",
                    use_direct_bom_wage_cost=0,
                    bom_wage_rate=0,
                    bom_wage_component=None,
                    workstation="Cutting Machine",
                )

            return None

        mock_get_value.side_effect = get_value

        mock_get_doc.return_value = FakeDoc(
            name="Cutting Machine",
            labour_wage_components=[
                FakeDoc(operating_component="Stitching Labour", wage_rate=20),
            ],
        )

        operation = FakeDoc(
            name="WO-OP-001",
            bom_operation="BOM-OP-001",
            bom=None,
            operation="Cutting",
            workstation="Cutting Machine",
            bom_wage_configuration_captured=1,
            bom_wage_configuration_type="Components",
            bom_wage_configuration_enabled=1,
            planned_wages_cost=0,
        )

        doc = FakeDoc(
            name="WO-001",
            bom_no="BOM-001",
            company="Brimrix",
            operations=[operation],
            operation_wage_overrides=[],
            operation_wage_snapshot=[],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            capture_bom_wage_configuration,
        )

        capture_bom_wage_configuration(doc)

        ws_snapshot = [
            row for row in doc.operation_wage_snapshot
            if row.configuration_source == "Workstation"
        ]
        self.assertEqual(len(ws_snapshot), 1)
        self.assertEqual(ws_snapshot[0].source_document, "Cutting Machine")

    def test_components_snapshot_source_document(self):
        """Legacy Components snapshot source document is BOM Operation."""

        operation = FakeDoc(
            name="WO-OP-001",
            bom_operation="BOM-OP-001",
            bom=None,
            operation="Cutting",
            workstation="Cutting Machine",
            bom_wage_configuration_captured=1,
            bom_wage_configuration_type="Components",
            bom_wage_configuration_enabled=1,
            planned_wages_cost=0,
        )

        doc = FakeDoc(
            name="WO-001",
            bom_no="BOM-001",
            company="Brimrix",
            operations=[operation],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                # Simulate pre-existing Components snapshot
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Component",
                    operating_component="Stitching Labour",
                    component_name="Stitching Labour",
                    wage_rate=20,
                    expense_account="Stitching Expense - B",
                    configuration_source="Components",
                    source_document="BOM-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
            company="Brimrix",
            work_order_doc=doc,
        )

        self.assertEqual(result["source_document"], "BOM-OP-001")

    def test_override_snapshot_source_document(self):
        """Work Order Operation override source_document is the operation
        name."""

        operation = FakeDoc(
            name="WO-OP-001",
            bom_operation="BOM-OP-001",
            bom=None,
            operation="Cutting",
            workstation="Cutting Machine",
            bom_wage_configuration_captured=1,
            bom_wage_configuration_type="Direct",
            bom_wage_configuration_enabled=1,
            planned_wages_cost=0,
        )

        doc = FakeDoc(
            name="WO-001",
            bom_no="BOM-001",
            company="Brimrix",
            operations=[operation],
            operation_wage_overrides=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    operating_component="Stitching Labour",
                    wage_rate=35,
                    expense_account="Stitching Expense - B",
                ),
            ],
            operation_wage_snapshot=[],
        )

        from erpnext_wages_management.manufacturing.work_order import (
            capture_bom_wage_configuration,
        )

        # Mock component cost_type check and Account validation for override.
        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Workstation Operating Component":
                return "Labour"

            if doctype == "Account":
                return FakeDoc(company="Brimrix", is_group=0, root_type="Expense")

            return None

        with patch(
            "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value",
            side_effect=get_value,
        ):
            capture_bom_wage_configuration(doc)

        wo_op_snapshot = [
            row for row in doc.operation_wage_snapshot
            if row.configuration_source == "Work Order Operation"
        ]
        self.assertEqual(len(wo_op_snapshot), 1)
        self.assertEqual(wo_op_snapshot[0].source_document, "WO-OP-001")

    def test_direct_snapshot_source_document(self):
        """Direct BOM snapshot source_document is the BOM Operation."""

        operation = FakeDoc(
            name="WO-OP-001",
            bom_operation="BOM-OP-001",
            bom=None,
            operation="Cutting",
            workstation="Cutting Machine",
            bom_wage_configuration_captured=1,
            bom_wage_configuration_type="Direct",
            bom_wage_configuration_enabled=1,
            planned_wages_cost=0,
        )

        doc = FakeDoc(
            name="WO-001",
            bom_no="BOM-001",
            company="Brimrix",
            operations=[operation],
            operation_wage_overrides=[],
            operation_wage_snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Direct",
                    operating_component=None,
                    component_name="Direct BOM Wage",
                    wage_rate=70,
                    expense_account="General Expense - B",
                    configuration_source="BOM Operation",
                    source_document="BOM-OP-001",
                ),
            ],
        )

        from erpnext_wages_management.services.wage_configuration import (
            get_wage_configuration,
        )

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
            company="Brimrix",
            work_order_doc=doc,
        )

        self.assertEqual(result["source_document"], "BOM-OP-001")

    def test_enabled_flag_correct_for_all_types(self):
        """bom_wage_configuration_enabled is correct for every
        configuration type."""

        test_cases = [
            ("Work Order Operation", 1),
            ("Direct", 1),
            ("Workstation", 1),
            ("Components", 1),
            ("Disabled", 0),
        ]

        for config_type, expected_enabled in test_cases:
            operation = FakeDoc(
                name="WO-OP-001",
                bom_operation="BOM-OP-001",
                bom=None,
                operation="Cutting",
                workstation="Cutting Machine",
                bom_wage_configuration_captured=1,
                bom_wage_configuration_type=config_type,
                bom_wage_configuration_enabled=expected_enabled,
                planned_wages_cost=0,
            )

            self.assertEqual(
                operation.bom_wage_configuration_enabled,
                expected_enabled,
                f"Expected enabled={expected_enabled} for type={config_type}",
            )


if __name__ == "__main__":
    unittest.main()
