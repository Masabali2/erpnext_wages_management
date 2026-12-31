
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
frappe.throw = lambda message: (_ for _ in ()).throw(
    ValueError(message)
)

if not hasattr(frappe, "db"):
    frappe.db = SimpleNamespace(get_value=None)

frappe_utils = types.ModuleType("frappe.utils")
frappe_utils.flt = lambda value: float(value or 0)
sys.modules["frappe.utils"] = frappe_utils


from erpnext_wages_management.manufacturing.job_card import (
    capture_wage_configuration,
    update_job_card_labour_wage,
    calculate_wage_before_save,
    calculate_wage_before_submit,
    validate_existing_snapshot,
)


# ---------------------------------------------------------
# Test helpers
# ---------------------------------------------------------

class FakeDoc:
    def __init__(self, **kwargs):
        self.previous_doc = kwargs.pop("previous_doc", None)
        self.__dict__.update(kwargs)

    def get(self, fieldname):
        return getattr(self, fieldname, None)

    def set(self, fieldname, value):
        setattr(self, fieldname, value)

    def append(self, fieldname, value):
        rows = getattr(self, fieldname, [])
        rows.append(SimpleNamespace(**value))
        setattr(self, fieldname, rows)

    def get_doc_before_save(self):
        return self.previous_doc

    def __bool__(self):
        return True


def make_snapshot(
    component="Stitching",
    name="Stitching Wages",
    expense_account="Wages Payable - B",
    rate=35,
    source="Workstation",
    source_document="WS-001",
    wage_type="Component",
):
    return SimpleNamespace(
        wage_type=wage_type,
        operating_component=component,
        component_name=name,
        expense_account=expense_account,
        wage_rate=rate,
        configuration_source=source,
        source_document=source_document,
    )


def make_previous_doc(snapshot=None):
    return FakeDoc(
        wage_configuration_captured=1,
        wage_calculation_enabled=True,
        wage_configuration_source="Workstation",
        wage_component_snapshot=[snapshot or make_snapshot()],
    )


# ---------------------------------------------------------
# Capture tests
# ---------------------------------------------------------

class TestJobCardWageCapture(unittest.TestCase):

    @patch(
        "erpnext_wages_management.manufacturing.job_card.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.manufacturing.job_card.get_wage_configuration"
    )
    def test_capture_multiple_components(
        self, mock_get_config, mock_get_value
    ):
        mock_get_config.return_value = {
            "enabled": True,
            "components": [
                {
                    "operating_component": "Stitching",
                    "wage_rate": 35,
                    "expense_account": "Wages Payable - B",
                },
                {
                    "operating_component": "Cutting",
                    "wage_rate": 15,
                    "expense_account": "Contract Labour - B",
                },
            ],
            "source": "Workstation",
            "source_document": "WS-001",
        }

        mock_get_value.side_effect = [
            "Stitching Wages",
            "Cutting Wages",
        ]

        doc = FakeDoc(
            wage_configuration_captured=0,
            workstation="Cutting Machine",
            company="Brimrix",
            work_order=None,
            operation=None,
            operation_id=None,
            wage_component_snapshot=[],
        )

        capture_wage_configuration(doc)

        self.assertEqual(doc.wage_configuration_captured, 1)
        self.assertTrue(doc.wage_calculation_enabled)
        self.assertEqual(len(doc.wage_component_snapshot), 2)

        self.assertEqual(
            doc.wage_component_snapshot[0].wage_rate, 35
        )
        self.assertEqual(
            doc.wage_component_snapshot[1].wage_rate, 15
        )
        self.assertEqual(
            doc.wage_component_snapshot[0].component_name,
            "Stitching Wages",
        )
        self.assertEqual(
            doc.wage_component_snapshot[0].expense_account,
            "Wages Payable - B",
        )
        self.assertEqual(
            doc.wage_component_snapshot[1].expense_account,
            "Contract Labour - B",
        )
        self.assertEqual(
            doc.wage_component_snapshot[0].wage_type,
            "Component",
        )
        self.assertEqual(
            doc.wage_configuration_source,
            "Workstation",
        )

        mock_get_config.assert_called_once_with(
            workstation="Cutting Machine",
            work_order_operation=None,
            company="Brimrix",
        )

    @patch(
        "erpnext_wages_management.manufacturing.job_card.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.manufacturing.job_card.get_wage_configuration"
    )
    def test_capture_uses_captured_component_name_not_live(
        self, mock_get_config, mock_get_value
    ):
        """Job Card snapshot must use the captured component name, not the
        live component name. A later change to the original component's name
        must not alter an existing Work Order's captured snapshot."""

        # The Work Order Operation snapshot captured this component with its
        # original name "Original Stitching Name".
        mock_get_config.return_value = {
            "enabled": True,
            "components": [
                {
                    "operating_component": "Stitching",
                    "wage_rate": 35,
                    "expense_account": "Wages Payable - B",
                    "component_name": "Original Stitching Name",
                },
            ],
            "source": "Workstation",
            "source_document": "WS-001",
        }

        # The live component name has been changed to "New Stitching Name".
        # The Job Card capture must NOT use this live name.
        mock_get_value.return_value = "New Stitching Name"

        doc = FakeDoc(
            wage_configuration_captured=0,
            workstation="Cutting Machine",
            company="Brimrix",
            work_order=None,
            operation=None,
            operation_id=None,
            wage_component_snapshot=[],
        )

        capture_wage_configuration(doc)

        self.assertEqual(doc.wage_configuration_captured, 1)
        self.assertEqual(len(doc.wage_component_snapshot), 1)

        snapshot = doc.wage_component_snapshot[0]
        self.assertEqual(snapshot.component_name, "Original Stitching Name")
        self.assertNotEqual(snapshot.component_name, "New Stitching Name")

        # get_value must NOT be called when component_name is already captured.
        mock_get_value.assert_not_called()

    @patch(
        "erpnext_wages_management.manufacturing.job_card.get_wage_configuration"
    )
    def test_capture_waits_for_operation_id(self, mock_get_config):
        doc = FakeDoc(
            wage_configuration_captured=0,
            workstation="Cutting Machine",
            company="Brimrix",
            work_order="WO-001",
            operation="Cutting",
            operation_id=None,
            wage_component_snapshot=[],
        )

        capture_wage_configuration(doc)

        mock_get_config.assert_not_called()
        self.assertEqual(doc.wage_configuration_captured, 0)

    @patch(
        "erpnext_wages_management.manufacturing.job_card.get_wage_configuration"
    )
    def test_capture_passes_work_order_parent_document(self, mock_get_config):
        """Job Card must read captured Work Order configuration from the
        parent-level snapshot table, not from live Workstation defaults."""

        mock_get_config.return_value = {
            "enabled": True,
            "wage_type": "Direct",
            "direct_wage_rate": 70,
            "operating_component": "Stitching",
            "component_name": "Stitching Wages",
            "expense_account": "Wages Payable - B",
            "components": [],
            "source": "Work Order Operation",
            "source_document": "WO-OP-001",
        }

        doc = FakeDoc(
            wage_configuration_captured=0,
            workstation="Cutting Machine",
            company="Brimrix",
            work_order="WO-001",
            operation="Cutting",
            operation_id="WO-OP-001",
            wage_component_snapshot=[],
        )

        work_order_doc = FakeDoc(
            name="WO-001",
            company="Brimrix",
        )

        with patch(
            "erpnext_wages_management.manufacturing.job_card.frappe.get_doc",
            return_value=work_order_doc,
        ):
            capture_wage_configuration(doc)

        mock_get_config.assert_called_once_with(
            workstation="Cutting Machine",
            work_order_operation="WO-OP-001",
            company="Brimrix",
            work_order_doc=work_order_doc,
        )

    @patch(
        "erpnext_wages_management.manufacturing.job_card.get_wage_configuration"
    )
    def test_disabled_configuration_is_captured(self, mock_get_config):
        mock_get_config.return_value = {
            "enabled": False,
            "components": [],
            "source": None,
            "source_document": None,
        }

        doc = FakeDoc(
            wage_configuration_captured=0,
            workstation=None,
            company="Brimrix",
            work_order=None,
            operation=None,
            operation_id=None,
            wage_component_snapshot=[],
        )

        capture_wage_configuration(doc)

        self.assertEqual(doc.wage_configuration_captured, 1)
        self.assertFalse(doc.wage_calculation_enabled)
        self.assertEqual(doc.wage_component_snapshot, [])

        mock_get_config.assert_called_once_with(
            workstation=None,
            work_order_operation=None,
            company="Brimrix",
        )

    @patch(
        "erpnext_wages_management.manufacturing.job_card.get_wage_configuration"
    )
    def test_capture_direct_wage_with_component(self, mock_get_config):
        mock_get_config.return_value = {
            "enabled": True,
            "wage_type": "Direct",
            "direct_wage_rate": 70,
            "operating_component": "Stitching",
            "component_name": "Stitching Wages",
            "expense_account": "Wages Payable - B",
            "components": [],
            "source": "BOM Operation",
            "source_document": "BOM-OP-001",
        }

        doc = FakeDoc(
            wage_configuration_captured=0,
            workstation="Stitching Machine",
            company="Brimrix",
            work_order="WO-001",
            operation="Stitching",
            operation_id="WO-OP-001",
            wage_component_snapshot=[],
        )

        capture_wage_configuration(doc)

        self.assertEqual(doc.wage_configuration_captured, 1)
        self.assertTrue(doc.wage_calculation_enabled)
        self.assertEqual(
            doc.wage_configuration_source,
            "BOM Operation",
        )

        self.assertEqual(len(doc.wage_component_snapshot), 1)

        snapshot = doc.wage_component_snapshot[0]

        self.assertEqual(snapshot.wage_type, "Direct")
        self.assertEqual(snapshot.operating_component, "Stitching")
        self.assertEqual(snapshot.component_name, "Stitching Wages")
        self.assertEqual(snapshot.expense_account, "Wages Payable - B")
        self.assertEqual(snapshot.wage_rate, 70)
        self.assertEqual(
            snapshot.configuration_source,
            "BOM Operation",
        )
        self.assertEqual(
            snapshot.source_document,
            "BOM-OP-001",
        )

        mock_get_config.assert_called_once_with(
            workstation="Stitching Machine",
            work_order_operation="WO-OP-001",
            company="Brimrix",
        )

    @patch(
        "erpnext_wages_management.manufacturing.job_card.get_wage_configuration"
    )
    def test_capture_direct_wage_without_component(self, mock_get_config):
        mock_get_config.return_value = {
            "enabled": True,
            "wage_type": "Direct",
            "direct_wage_rate": 80,
            "operating_component": None,
            "component_name": None,
            "expense_account": "Default Wages Expense - B",
            "components": [],
            "source": "BOM Operation",
            "source_document": "BOM-OP-002",
        }

        doc = FakeDoc(
            wage_configuration_captured=0,
            workstation="Cutting Machine",
            company="Brimrix",
            work_order="WO-002",
            operation="Cutting",
            operation_id="WO-OP-002",
            wage_component_snapshot=[],
        )

        capture_wage_configuration(doc)

        self.assertEqual(doc.wage_configuration_captured, 1)
        self.assertEqual(len(doc.wage_component_snapshot), 1)

        snapshot = doc.wage_component_snapshot[0]

        self.assertEqual(snapshot.wage_type, "Direct")
        self.assertIsNone(snapshot.operating_component)
        self.assertEqual(snapshot.component_name, "Direct BOM Wage")
        self.assertEqual(
            snapshot.expense_account,
            "Default Wages Expense - B",
        )
        self.assertEqual(snapshot.wage_rate, 80)

    @patch(
        "erpnext_wages_management.manufacturing.job_card.get_wage_configuration"
    )
    def test_existing_snapshot_is_not_overwritten(self, mock_get_config):
        previous = make_previous_doc()

        doc = FakeDoc(
            previous_doc=previous,
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        capture_wage_configuration(doc)

        mock_get_config.assert_not_called()

    @patch(
        "erpnext_wages_management.manufacturing.job_card.get_wage_configuration"
    )
    def test_existing_direct_snapshot_is_not_overwritten(
        self, mock_get_config
    ):
        snapshot = make_snapshot(
            component=None,
            name="Direct BOM Wage",
            expense_account="Default Wages Expense - B",
            rate=80,
            source="BOM Operation",
            source_document="BOM-OP-002",
            wage_type="Direct",
        )

        previous = make_previous_doc(snapshot)

        doc = FakeDoc(
            previous_doc=previous,
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[snapshot],
        )

        capture_wage_configuration(doc)

        mock_get_config.assert_not_called()


# ---------------------------------------------------------
# Snapshot immutability tests
# ---------------------------------------------------------

class TestJobCardSnapshotImmutability(unittest.TestCase):

    def assert_snapshot_change_rejected(self, previous_snapshot, current_snapshot):
        previous = make_previous_doc(previous_snapshot)

        current = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[current_snapshot],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_snapshot_rate_modification_is_rejected(self):
        self.assert_snapshot_change_rejected(
            make_snapshot(rate=35),
            make_snapshot(rate=20),
        )

    def test_snapshot_component_modification_is_rejected(self):
        self.assert_snapshot_change_rejected(
            make_snapshot(),
            make_snapshot(component="Cutting"),
        )

    def test_snapshot_component_name_modification_is_rejected(self):
        self.assert_snapshot_change_rejected(
            make_snapshot(),
            make_snapshot(name="Changed Name"),
        )

    def test_snapshot_expense_account_modification_is_rejected(self):
        self.assert_snapshot_change_rejected(
            make_snapshot(),
            make_snapshot(
                expense_account="Contract Labour - B"
            ),
        )

    def test_snapshot_source_modification_is_rejected(self):
        self.assert_snapshot_change_rejected(
            make_snapshot(),
            make_snapshot(source="Work Order Operation"),
        )

    def test_snapshot_source_document_modification_is_rejected(self):
        self.assert_snapshot_change_rejected(
            make_snapshot(),
            make_snapshot(source_document="WS-002"),
        )

    def test_snapshot_wage_type_modification_is_rejected(self):
        self.assert_snapshot_change_rejected(
            make_snapshot(wage_type="Component"),
            make_snapshot(wage_type="Direct"),
        )

    def test_snapshot_removal_is_rejected(self):
        previous = make_previous_doc()

        current = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_snapshot_addition_is_rejected(self):
        previous = make_previous_doc()

        current = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[
                make_snapshot(),
                make_snapshot(
                    component="Cutting",
                    name="Cutting Wages",
                    expense_account="Contract Labour - B",
                    rate=15,
                ),
            ],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_captured_flag_modification_is_rejected(self):
        previous = make_previous_doc()

        current = FakeDoc(
            wage_configuration_captured=0,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_enabled_flag_modification_is_rejected(self):
        previous = make_previous_doc()

        current = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=False,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_configuration_source_modification_is_rejected(self):
        previous = make_previous_doc()

        current = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Work Order Operation",
            wage_component_snapshot=[make_snapshot()],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_direct_snapshot_modification_is_rejected(self):
        previous_snapshot = make_snapshot(
            component=None,
            name="Direct BOM Wage",
            expense_account="Default Wages Expense - B",
            rate=80,
            source="BOM Operation",
            source_document="BOM-OP-002",
            wage_type="Direct",
        )

        current_snapshot = make_snapshot(
            component=None,
            name="Direct BOM Wage",
            expense_account="Default Wages Expense - B",
            rate=90,
            source="BOM Operation",
            source_document="BOM-OP-002",
            wage_type="Direct",
        )

        self.assert_snapshot_change_rejected(
            previous_snapshot,
            current_snapshot,
        )


# ---------------------------------------------------------
# Wage calculation tests
# ---------------------------------------------------------

class TestJobCardWageCalculation(unittest.TestCase):

    def test_calculate_multiple_component_wages(self):
        doc = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_component_snapshot=[
                SimpleNamespace(
                    wage_type="Component",
                    operating_component="Stitching",
                    wage_rate=35,
                ),
                SimpleNamespace(
                    wage_type="Component",
                    operating_component="Cutting",
                    wage_rate=15,
                ),
                SimpleNamespace(
                    wage_type="Component",
                    operating_component="QC",
                    wage_rate=10,
                ),
            ],
            total_completed_qty=500,
        )

        update_job_card_labour_wage(doc)

        self.assertEqual(doc.wage_quantity, 500)
        self.assertEqual(doc.total_labour_wage, 30000)

    def test_calculate_direct_wage_with_component(self):
        doc = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_component_snapshot=[
                SimpleNamespace(
                    wage_type="Direct",
                    operating_component="Stitching",
                    wage_rate=70,
                ),
            ],
            total_completed_qty=500,
        )

        update_job_card_labour_wage(doc)

        self.assertEqual(doc.wage_quantity, 500)
        self.assertEqual(doc.total_labour_wage, 35000)

    def test_calculate_direct_wage_without_component(self):
        doc = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_component_snapshot=[
                SimpleNamespace(
                    wage_type="Direct",
                    operating_component=None,
                    wage_rate=80,
                ),
            ],
            total_completed_qty=250,
        )

        update_job_card_labour_wage(doc)

        self.assertEqual(doc.wage_quantity, 250)
        self.assertEqual(doc.total_labour_wage, 20000)

    def test_direct_wage_does_not_add_component_wages(self):
        doc = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_component_snapshot=[
                SimpleNamespace(
                    wage_type="Direct",
                    operating_component=None,
                    wage_rate=70,
                ),
                SimpleNamespace(
                    wage_type="Component",
                    operating_component="Stitching",
                    wage_rate=35,
                ),
            ],
            total_completed_qty=100,
        )

        update_job_card_labour_wage(doc)

        # Direct wage takes precedence; component wages are not combined.
        self.assertEqual(doc.total_labour_wage, 7000)

    def test_before_save_uses_completed_quantity(self):
        doc = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_component_snapshot=[
                SimpleNamespace(
                    wage_type="Component",
                    operating_component="Stitching",
                    wage_rate=35,
                ),
            ],
            total_completed_qty=200,
        )

        calculate_wage_before_save(doc)

        self.assertEqual(doc.wage_quantity, 200)
        self.assertEqual(doc.total_labour_wage, 7000)

    def test_before_submit_recalculates_wages(self):
        doc = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_component_snapshot=[
                SimpleNamespace(
                    wage_type="Direct",
                    operating_component=None,
                    wage_rate=60,
                ),
            ],
            total_completed_qty=150,
        )

        calculate_wage_before_submit(doc)

        self.assertEqual(doc.wage_quantity, 150)
        self.assertEqual(doc.total_labour_wage, 9000)

    def test_uncaptured_configuration_does_not_calculate(self):
        doc = FakeDoc(
            wage_configuration_captured=0,
            total_completed_qty=200,
        )

        update_job_card_labour_wage(doc)

        self.assertFalse(hasattr(doc, "wage_quantity"))
        self.assertFalse(hasattr(doc, "total_labour_wage"))


if __name__ == "__main__":
    unittest.main()
