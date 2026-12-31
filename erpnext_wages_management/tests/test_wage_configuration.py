
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import patch


# ---------------------------------------------------------
# Minimal Frappe mock for standalone testing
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

if not hasattr(frappe, "get_doc"):
    frappe.get_doc = lambda doctype, name: None

if not hasattr(frappe, "db"):
    frappe.db = SimpleNamespace()

if not hasattr(frappe.db, "get_value"):
    frappe.db.get_value = lambda *args, **kwargs: None


# frappe.utils must be registered before importing production code.
frappe_utils = types.ModuleType("frappe.utils")
frappe_utils.flt = lambda value, precision=None: round(
    float(value or 0),
    precision if precision is not None else 2,
)
sys.modules["frappe.utils"] = frappe_utils


# ---------------------------------------------------------
# Application import
# ---------------------------------------------------------

from erpnext_wages_management.services.wage_configuration import (
    build_wage_components,
    get_wage_configuration,
    get_direct_wage_expense_account,
    validate_expense_account,
)


class FakeDoc(SimpleNamespace):

    def get(self, fieldname, default=None):
        return getattr(self, fieldname, default)


# ---------------------------------------------------------
# Wage configuration tests
# ---------------------------------------------------------

class TestWageConfiguration(unittest.TestCase):

    def configure_account_mock(self, mock_get_value):
        """Mock component type, company-specific account and Account."""

        def get_value(doctype, name, fieldname=None, **kwargs):

            if doctype == "Workstation Operating Component":
                if fieldname == "cost_type":
                    return "Labour"

            if doctype == "Workstation Operating Component Account":
                component = name["parent"]
                return f"{component} Expense - B"

            if doctype == "Account":
                return SimpleNamespace(
                    company="Brimrix",
                    is_group=0,
                    root_type="Expense",
                )

            if doctype == "Company":
                if fieldname == "default_expense_account":
                    return "General Expense - B"

            return None

        mock_get_value.side_effect = get_value

    def make_operation(self, name="WO-OP-001", workstation="Cutting Machine",
                       captured=0, configuration_type="Disabled",
                       bom_operation="BOM-OP-001", **overrides):
        operation = FakeDoc(
            name=name,
            workstation=workstation,
            bom_wage_configuration_captured=captured,
            bom_wage_configuration_type=configuration_type,
            bom_operation=bom_operation,
            bom_wage_configuration_enabled=1 if captured and configuration_type in ("Direct", "Workstation") else 0,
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
    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_operation_override_takes_priority(
        self, mock_get_doc, mock_get_value
    ):
        self.configure_account_mock(mock_get_value)

        operation = self.make_operation(
            name="WO-OP-001",
            workstation="Cutting Machine",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            overrides=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    operating_component="Cutting Labour",
                    wage_rate=15,
                ),
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    operating_component="Quality Inspection",
                    wage_rate=10,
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
        self.assertEqual(len(result["components"]), 2)
        self.assertEqual(result["source"], "Work Order Operation")
        self.assertEqual(result["source_document"], "WO-OP-001")

        self.assertEqual(
            result["components"][0]["expense_account"],
            "Cutting Labour Expense - B",
        )
        self.assertEqual(
            result["components"][1]["expense_account"],
            "Quality Inspection Expense - B",
        )

        mock_get_doc.assert_not_called()

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_operation_override_applies_regardless_of_workstation(
        self, mock_get_doc, mock_get_value
    ):
        """A Work Order Operation override replaces the inherited configuration
        even when the operation's workstation differs from the requested
        workstation. The override is bound to the operation, not the workstation."""

        self.configure_account_mock(mock_get_value)

        operation = self.make_operation(
            name="WO-OP-001",
            workstation="Stitching Machine",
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

        # The override takes priority regardless of workstation mismatch.
        self.assertTrue(result["enabled"])
        self.assertEqual(result["source"], "Work Order Operation")
        self.assertEqual(result["source_document"], "WO-OP-001")
        self.assertEqual(len(result["components"]), 1)
        self.assertEqual(result["components"][0]["wage_rate"], 50)
        self.assertEqual(
            result["components"][0]["operating_component"],
            "Stitching Labour",
        )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_empty_workstation_configuration_is_disabled(
        self, mock_get_doc, mock_get_value
    ):
        mock_get_doc.return_value = FakeDoc(
            name="Cutting Machine",
            labour_wage_components=[],
        )

        result = get_wage_configuration(
            workstation="Cutting Machine",
            company="Brimrix",
        )

        self.assertFalse(result["enabled"])
        self.assertEqual(result["components"], [])
        self.assertIsNone(result["source"])
        mock_get_value.assert_not_called()

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_missing_workstation_returns_disabled(self, mock_get_doc):

        result = get_wage_configuration(
            workstation=None,
            company="Brimrix",
        )

        self.assertFalse(result["enabled"])
        self.assertEqual(result["components"], [])
        mock_get_doc.assert_not_called()

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_captured_bom_configuration_takes_priority(
        self, mock_get_doc, mock_get_value
    ):
        self.configure_account_mock(mock_get_value)

        operation = self.make_operation(
            name="WO-OP-001",
            workstation="Cutting Machine",
            captured=1,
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
                    operating_component="BOM Cutting Labour",
                    component_name="BOM Cutting Labour",
                    wage_rate=25,
                    expense_account="BOM Cutting Expense - B",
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
        self.assertEqual(result["source"], "BOM Operation")
        self.assertEqual(result["source_document"], "BOM-OP-001")
        self.assertEqual(result["components"][0]["wage_rate"], 25)

        mock_get_doc.assert_not_called()

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_disabled_captured_bom_returns_empty_configuration(
        self, mock_get_doc
    ):
        """Captured Disabled must NOT fall through to live Workstation defaults."""

        operation = self.make_operation(
            name="WO-OP-001",
            workstation="Cutting Machine",
            captured=1,
            configuration_type="Disabled",
            bom_operation=None,
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[],
        )

        workstation = FakeDoc(
            name="Cutting Machine",
            labour_wage_components=[
                FakeDoc(
                    operating_component="Workstation Cutting Labour",
                    wage_rate=15,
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

        self.assertFalse(result["enabled"])
        self.assertIsNone(result["source"])
        self.assertEqual(result["components"], [])

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_enabled_bom_with_empty_snapshot_is_rejected(
        self, mock_get_doc
    ):

        operation = self.make_operation(
            name="WO-OP-001",
            workstation="Cutting Machine",
            captured=1,
            configuration_type="Components",
            bom_operation="BOM-OP-001",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[],
        )

        with self.assertRaises(ValueError):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )

        mock_get_doc.assert_not_called()

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_operation_override_takes_priority_over_bom(
        self, mock_get_doc, mock_get_value
    ):
        self.configure_account_mock(mock_get_value)

        operation = self.make_operation(
            name="WO-OP-001",
            workstation="Cutting Machine",
            captured=0,  # Uncaptured: override takes priority over inherited BOM config
            configuration_type="Components",
            bom_operation="BOM-OP-001",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            overrides=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    operating_component="Operation Override Labour",
                    wage_rate=40,
                ),
            ],
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Component",
                    operating_component="BOM Cutting Labour",
                    component_name="BOM Cutting Labour",
                    wage_rate=25,
                    expense_account="BOM Cutting Expense - B",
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

        self.assertEqual(result["source"], "Work Order Operation")
        self.assertEqual(
            result["components"][0]["wage_rate"],
            40,
        )

        mock_get_doc.assert_not_called()

    # -----------------------------------------------------
    # Direct BOM wage account resolution tests
    # -----------------------------------------------------

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_direct_wage_without_component_uses_company_default(
        self, mock_get_value
    ):
        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Company":
                return "General Expense - B"

            if doctype == "Account":
                return SimpleNamespace(
                    company="Brimrix",
                    is_group=0,
                    root_type="Expense",
                )

            return None

        mock_get_value.side_effect = get_value

        result = get_direct_wage_expense_account(
            operating_component=None,
            company="Brimrix",
        )

        self.assertEqual(result, "General Expense - B")

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_direct_wage_with_labour_component_uses_component_account(
        self, mock_get_value
    ):
        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Workstation Operating Component":
                return "Labour"

            if doctype == "Workstation Operating Component Account":
                return "Stitching Expense - B"

            if doctype == "Account":
                return SimpleNamespace(
                    company="Brimrix",
                    is_group=0,
                    root_type="Expense",
                )

            return None

        mock_get_value.side_effect = get_value

        result = get_direct_wage_expense_account(
            operating_component="Stitching Labour",
            company="Brimrix",
        )

        self.assertEqual(result, "Stitching Expense - B")

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_direct_wage_rejects_machine_component(
        self, mock_get_value
    ):
        mock_get_value.return_value = "Machine"

        with self.assertRaisesRegex(ValueError, "must be classified as Labour"):
            get_direct_wage_expense_account(
                operating_component="Cutting Machine",
                company="Brimrix",
            )

        # It must reject the component before looking up its account.
        self.assertEqual(mock_get_value.call_count, 1)

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_direct_wage_rejects_labour_component_without_company_account(
        self, mock_get_value
    ):
        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Workstation Operating Component":
                return "Labour"

            if doctype == "Workstation Operating Component Account":
                return None

            return None

        mock_get_value.side_effect = get_value

        with self.assertRaisesRegex(
            ValueError,
            "No Expense Account is configured",
        ):
            get_direct_wage_expense_account(
                operating_component="Stitching Labour",
                company="Brimrix",
            )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_direct_bom_wage_does_not_combine_workstation_components(
        self, mock_get_doc
    ):
        operation = self.make_operation(
            name="WO-OP-DIRECT",
            workstation="Stitching Machine",
            captured=1,
            configuration_type="Direct",
            bom_operation="BOM-OP-001",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[
                FakeDoc(
                    work_order_operation="WO-OP-DIRECT",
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
            workstation="Stitching Machine",
            work_order_operation=operation,
            company="Brimrix",
            work_order_doc=work_order_doc,
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(result["wage_type"], "Direct")
        self.assertEqual(result["direct_wage_rate"], 70)
        self.assertEqual(
            result["expense_account"],
            "General Expense - B",
        )
        self.assertEqual(result["components"], [])
        self.assertEqual(result["source"], "BOM Operation")
        self.assertEqual(result["source_document"], "BOM-OP-001")

        # Direct BOM configuration must return immediately.
        # Workstation components must not be loaded or combined.
        mock_get_doc.assert_not_called()


class TestCapturedExpenseAccountValidation(unittest.TestCase):
    """Test that captured expense accounts are validated, not silently used."""

    def test_valid_captured_expense_account_passes(self):
        """A valid captured expense account is accepted."""

        components = [
            {
                "operating_component": "Stitching",
                "wage_rate": 20,
                "expense_account": "Stitching Expense - B",
                "component_name": "Stitching Labour",
            }
        ]

        # Patch frappe.db.get_value to return a valid Expense account.
        with patch(
            "erpnext_wages_management.services.wage_configuration."
            "frappe.db.get_value"
        ) as mock_get_value:
            mock_get_value.return_value = SimpleNamespace(
                company="Brimrix",
                is_group=0,
                root_type="Expense",
            )

            result = build_wage_components(components, company="Brimrix")

            self.assertEqual(len(result), 1)
            self.assertEqual(
                result[0]["expense_account"], "Stitching Expense - B"
            )

    def test_captured_expense_account_wrong_company_is_rejected(self):
        """A captured expense account belonging to another company is rejected."""

        components = [
            {
                "operating_component": "Stitching",
                "wage_rate": 20,
                "expense_account": "Other Company Expense - B",
                "component_name": "Stitching Labour",
            }
        ]

        with patch(
            "erpnext_wages_management.services.wage_configuration."
            "frappe.db.get_value"
        ) as mock_get_value:
            mock_get_value.return_value = SimpleNamespace(
                company="Other Company",
                is_group=0,
                root_type="Expense",
            )

            with self.assertRaises(ValueError):
                build_wage_components(components, company="Brimrix")

    def test_captured_group_account_is_rejected(self):
        """A captured group account is rejected."""

        components = [
            {
                "operating_component": "Stitching",
                "wage_rate": 20,
                "expense_account": "Group Expense Account",
                "component_name": "Stitching Labour",
            }
        ]

        with patch(
            "erpnext_wages_management.services.wage_configuration."
            "frappe.db.get_value"
        ) as mock_get_value:
            mock_get_value.return_value = SimpleNamespace(
                company="Brimrix",
                is_group=1,
                root_type="Expense",
            )

            with self.assertRaises(ValueError):
                build_wage_components(components, company="Brimrix")

    def test_captured_non_expense_account_is_rejected(self):
        """A captured non-Expense account is rejected."""

        components = [
            {
                "operating_component": "Stitching",
                "wage_rate": 20,
                "expense_account": "Bank Account",
                "component_name": "Stitching Labour",
            }
        ]

        with patch(
            "erpnext_wages_management.services.wage_configuration."
            "frappe.db.get_value"
        ) as mock_get_value:
            mock_get_value.return_value = SimpleNamespace(
                company="Brimrix",
                is_group=0,
                root_type="Asset",
            )

            with self.assertRaises(ValueError):
                build_wage_components(components, company="Brimrix")

    def test_captured_account_without_company_is_stored(self):
        """When company is unknown, captured account is stored without validation."""

        components = [
            {
                "operating_component": "Stitching",
                "wage_rate": 20,
                "expense_account": "Some Expense Account",
                "component_name": "Stitching Labour",
            }
        ]

        result = build_wage_components(components, company=None)

        self.assertEqual(len(result), 1)
        self.assertEqual(
            result[0]["expense_account"], "Some Expense Account"
        )

    def test_historical_snapshot_without_account_uses_live_resolution(self):
        """A historical snapshot without expense_account falls back to live resolution."""

        with patch(
            "erpnext_wages_management.services.wage_configuration."
            "frappe.db.get_value"
        ) as mock_get_value:
            # Component account lookup returns a valid Expense account object.
            mock_get_value.return_value = SimpleNamespace(
                company="Brimrix",
                is_group=0,
                root_type="Expense",
            )

            components = [
                {
                    "operating_component": "Stitching",
                    "wage_rate": 20,
                    # No expense_account - historical snapshot
                }
            ]

            result = build_wage_components(components, company="Brimrix")

            self.assertEqual(len(result), 1)
            self.assertTrue(result[0]["expense_account"])


# ---------------------------------------------------------
# Work Order Operation captured configuration tests
# ---------------------------------------------------------

class TestWorkOrderOperationConfiguration(unittest.TestCase):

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
    def test_resolves_captured_override_from_snapshot_rows(
        self, mock_get_value
    ):
        """A captured Work Order Operation configuration resolves from
        its snapshot rows using captured expense accounts."""

        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Account":
                return SimpleNamespace(
                    company="Brimrix", is_group=0, root_type="Expense",
                )
            return None

        mock_get_value.side_effect = get_value

        operation = self.make_operation(
            name="WO-OP-001",
            workstation="Cutting Machine",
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
        self.assertEqual(result["components"][0]["wage_rate"], 35)
        self.assertEqual(
            result["components"][0]["expense_account"],
            "Stitching Expense - B",
        )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    def test_captured_override_rejects_missing_snapshot_rows(
        self, mock_get_value
    ):
        """A captured Work Order Operation configuration with no snapshot
        rows raises a validation error."""

        mock_get_value.return_value = None

        operation = self.make_operation(
            name="WO-OP-001",
            workstation="Cutting Machine",
            configuration_type="Work Order Operation",
            bom_operation=None,
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[],
        )

        with self.assertRaisesRegex(
            ValueError, "captured component list is empty"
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
    def test_captured_override_rejects_duplicate_components(
        self, mock_get_value
    ):
        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Account":
                return SimpleNamespace(
                    company="Brimrix", is_group=0, root_type="Expense",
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
    def test_captured_override_rejects_missing_expense_account(
        self, mock_get_value
    ):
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
                    # Missing expense_account
                    configuration_source="Work Order Operation",
                    source_document="WO-OP-001",
                ),
            ],
        )

        with self.assertRaisesRegex(
            ValueError, "missing a captured Expense Account"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )


# ---------------------------------------------------------
# Direct configuration validation tests
# ---------------------------------------------------------

class TestDirectConfigurationValidation(unittest.TestCase):

    def make_operation(self, name="WO-OP-001", workstation="Cutting Machine",
                       captured=1, configuration_type="Direct",
                       bom_operation="BOM-OP-001", **overrides):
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
    def test_direct_rejects_zero_direct_rows(self, mock_get_value):
        """A captured Direct configuration with zero Direct snapshot rows
        raises a validation error."""

        mock_get_value.return_value = None

        operation = self.make_operation(
            name="WO-OP-001",
            configuration_type="Direct",
        )

        work_order_doc = self.make_work_order_doc(
            operation,
            snapshot=[],  # No Direct rows
        )

        with self.assertRaisesRegex(
            ValueError, "snapshot is missing"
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
    def test_direct_rejects_multiple_direct_rows(self, mock_get_value):
        """A captured Direct configuration with multiple Direct snapshot
        rows raises a validation error."""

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
                    component_name="Direct BOM Wage 1",
                    wage_rate=70,
                    expense_account="General Expense - B",
                    configuration_source="BOM Operation",
                    source_document="BOM-OP-001",
                ),
                FakeDoc(
                    work_order_operation="WO-OP-001",
                    bom_operation="BOM-OP-001",
                    wage_type="Direct",
                    operating_component=None,
                    component_name="Direct BOM Wage 2",
                    wage_rate=80,
                    expense_account="General Expense - B",
                    configuration_source="BOM Operation",
                    source_document="BOM-OP-001",
                ),  # Multiple Direct rows
            ],
        )

        with self.assertRaisesRegex(
            ValueError, "multiple captured Direct"
        ):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
                company="Brimrix",
                work_order_doc=work_order_doc,
            )


if __name__ == "__main__":
    unittest.main()
