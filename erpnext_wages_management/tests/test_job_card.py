
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import patch


# Provide a minimal Frappe mock for standalone testing.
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

# Mock frappe.utils for standalone testing.
frappe_utils = types.ModuleType("frappe.utils")
frappe_utils.flt = lambda value: float(value or 0)
sys.modules["frappe.utils"] = frappe_utils


from erpnext_wages_management.manufacturing.job_card import (
    capture_wage_configuration,
    update_job_card_labour_wage,
    calculate_wage_before_save,
    validate_existing_snapshot,
)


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
):
    return SimpleNamespace(
        operating_component=component,
        component_name=name,
        expense_account=expense_account,
        wage_rate=rate,
        configuration_source=source,
        source_document=source_document,
    )


class TestJobCardWages(unittest.TestCase):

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
            doc.wage_component_snapshot[0].wage_rate,
            35,
        )
        self.assertEqual(
            doc.wage_component_snapshot[1].wage_rate,
            15,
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
            doc.wage_configuration_source,
            "Workstation",
        )

        mock_get_config.assert_called_once_with(
            workstation="Cutting Machine",
            work_order_operation=None,
            company="Brimrix",
        )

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
        "erpnext_wages_management.manufacturing.job_card.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.manufacturing.job_card.get_wage_configuration"
    )
    def test_existing_snapshot_is_not_overwritten(
        self, mock_get_config, mock_get_value
    ):
        previous = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        doc = FakeDoc(
            previous_doc=previous,
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        capture_wage_configuration(doc)

        mock_get_config.assert_not_called()
        mock_get_value.assert_not_called()

    def test_snapshot_rate_modification_is_rejected(self):
        previous = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot(rate=35)],
        )

        current = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot(rate=20)],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_snapshot_component_modification_is_rejected(self):
        previous = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        current = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[
                make_snapshot(component="Cutting")
            ],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_snapshot_component_name_modification_is_rejected(self):
        previous = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        current = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[
                make_snapshot(name="Changed Name")
            ],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_snapshot_expense_account_modification_is_rejected(self):
        previous = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[
                make_snapshot(
                    expense_account="Wages Payable - B"
                )
            ],
        )

        current = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[
                make_snapshot(
                    expense_account="Contract Labour - B"
                )
            ],
        )

        with self.assertRaisesRegex(
            ValueError,
            "snapshot cannot be modified",
        ):
            validate_existing_snapshot(current, previous)

    def test_snapshot_source_modification_is_rejected(self):
        previous = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        current = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[
                make_snapshot(source="Work Order Operation")
            ],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_snapshot_source_document_modification_is_rejected(self):
        previous = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        current = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[
                make_snapshot(source_document="WS-002")
            ],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_snapshot_removal_is_rejected(self):
        previous = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        current = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_snapshot_addition_is_rejected(self):
        previous = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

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
        previous = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        current = FakeDoc(
            wage_configuration_captured=0,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_enabled_flag_modification_is_rejected(self):
        previous = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        current = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=False,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_configuration_source_modification_is_rejected(self):
        previous = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Workstation",
            wage_component_snapshot=[make_snapshot()],
        )

        current = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_configuration_source="Work Order Operation",
            wage_component_snapshot=[make_snapshot()],
        )

        with self.assertRaises(ValueError):
            validate_existing_snapshot(current, previous)

    def test_calculate_multiple_component_wages(self):
        doc = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_component_snapshot=[
                SimpleNamespace(
                    operating_component="Stitching",
                    wage_rate=35,
                ),
                SimpleNamespace(
                    operating_component="Cutting",
                    wage_rate=15,
                ),
                SimpleNamespace(
                    operating_component="QC",
                    wage_rate=10,
                ),
            ],
            total_completed_qty=500,
        )

        update_job_card_labour_wage(doc)

        self.assertEqual(doc.wage_quantity, 500)
        self.assertEqual(doc.total_labour_wage, 30000)

    def test_before_save_uses_completed_quantity(self):
        doc = FakeDoc(
            wage_configuration_captured=1,
            wage_calculation_enabled=True,
            wage_component_snapshot=[
                SimpleNamespace(
                    operating_component="Stitching",
                    wage_rate=35,
                ),
            ],
            total_completed_qty=200,
        )

        calculate_wage_before_save(doc)

        self.assertEqual(doc.wage_quantity, 200)
        self.assertEqual(doc.total_labour_wage, 7000)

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
