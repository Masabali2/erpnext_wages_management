
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import patch


# Allow standalone testing without Frappe installed.
try:
    import frappe
except ModuleNotFoundError:
    frappe = types.ModuleType("frappe")
    sys.modules["frappe"] = frappe


# Provide the Frappe functions used by the production service.
if not hasattr(frappe, "_"):
    frappe._ = lambda message: message

if not hasattr(frappe, "bold"):
    frappe.bold = lambda value: value

if not hasattr(frappe, "throw"):
    def frappe_throw(message):
        raise ValueError(message)

    frappe.throw = frappe_throw

if not hasattr(frappe, "get_doc"):
    frappe.get_doc = lambda doctype, name: None

if not hasattr(frappe, "db"):
    frappe.db = SimpleNamespace()

if not hasattr(frappe.db, "get_value"):
    frappe.db.get_value = lambda *args, **kwargs: None


from erpnext_wages_management.services.wage_configuration import (
    get_wage_configuration,
)


class FakeDoc(SimpleNamespace):

    def get(self, fieldname):
        return getattr(self, fieldname, None)


class TestWageConfiguration(unittest.TestCase):

    def configure_account_mock(self, mock_get_value):
        """Mock company-specific component Expense Account lookups."""

        def get_value(doctype, name, fieldname=None, **kwargs):
            if doctype == "Workstation Operating Component Account":
                component = name["parent"]
                return f"{component} Expense - B"

            if doctype == "Account":
                return SimpleNamespace(
                    company="Brimrix",
                    is_group=0,
                    root_type="Expense",
                )

            return None

        mock_get_value.side_effect = get_value

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_operation_override_takes_priority(
        self,
        mock_get_doc,
        mock_get_value,
    ):
        self.configure_account_mock(mock_get_value)

        operation = FakeDoc(
            name="WO-OP-001",
            workstation="Cutting Machine",
            override_workstation_wage_settings=1,
            operation_labour_components=[
                FakeDoc(
                    operating_component="Cutting Labour",
                    wage_rate=15,
                ),
                FakeDoc(
                    operating_component="Quality Inspection",
                    wage_rate=10,
                ),
            ],
        )

        mock_get_doc.return_value = operation

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation="WO-OP-001",
            company="Brimrix",
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(len(result["components"]), 2)

        self.assertEqual(
            result["components"][0]["operating_component"],
            "Cutting Labour",
        )
        self.assertEqual(result["components"][0]["wage_rate"], 15)
        self.assertEqual(
            result["components"][0]["expense_account"],
            "Cutting Labour Expense - B",
        )

        self.assertEqual(
            result["components"][1]["operating_component"],
            "Quality Inspection",
        )
        self.assertEqual(result["components"][1]["wage_rate"], 10)
        self.assertEqual(
            result["components"][1]["expense_account"],
            "Quality Inspection Expense - B",
        )

        self.assertEqual(result["source"], "Work Order Operation")
        self.assertEqual(result["source_document"], "WO-OP-001")

        mock_get_doc.assert_called_once_with(
            "Work Order Operation",
            "WO-OP-001",
        )
        self.assertEqual(mock_get_value.call_count, 4)

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_disabled_operation_override_uses_workstation(
        self,
        mock_get_doc,
        mock_get_value,
    ):
        self.configure_account_mock(mock_get_value)

        operation = FakeDoc(
            name="WO-OP-001",
            workstation="Cutting Machine",
            override_workstation_wage_settings=0,
            operation_labour_components=[],
        )

        workstation = FakeDoc(
            name="Cutting Machine",
            labour_wage_components=[
                FakeDoc(
                    operating_component="Stitching Labour",
                    wage_rate=35,
                ),
                FakeDoc(
                    operating_component="Cutting Labour",
                    wage_rate=15,
                ),
            ],
        )

        mock_get_doc.side_effect = [
            operation,
            workstation,
        ]

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation="WO-OP-001",
            company="Brimrix",
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(len(result["components"]), 2)
        self.assertEqual(result["source"], "Workstation")
        self.assertEqual(
            result["source_document"],
            "Cutting Machine",
        )

        self.assertEqual(
            result["components"][0]["expense_account"],
            "Stitching Labour Expense - B",
        )
        self.assertEqual(
            result["components"][1]["expense_account"],
            "Cutting Labour Expense - B",
        )

        mock_get_doc.assert_any_call(
            "Work Order Operation",
            "WO-OP-001",
        )
        mock_get_doc.assert_any_call(
            "Workstation",
            "Cutting Machine",
        )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_different_workstation_override_is_ignored(
        self,
        mock_get_doc,
        mock_get_value,
    ):
        self.configure_account_mock(mock_get_value)

        operation = FakeDoc(
            name="WO-OP-001",
            workstation="Stitching Machine",
            override_workstation_wage_settings=1,
            operation_labour_components=[
                FakeDoc(
                    operating_component="Stitching Labour",
                    wage_rate=50,
                ),
            ],
        )

        workstation = FakeDoc(
            name="Cutting Machine",
            labour_wage_components=[
                FakeDoc(
                    operating_component="Cutting Labour",
                    wage_rate=15,
                ),
            ],
        )

        mock_get_doc.side_effect = [
            operation,
            workstation,
        ]

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation="WO-OP-001",
            company="Brimrix",
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(len(result["components"]), 1)

        self.assertEqual(
            result["components"][0]["operating_component"],
            "Cutting Labour",
        )
        self.assertEqual(result["components"][0]["wage_rate"], 15)
        self.assertEqual(
            result["components"][0]["expense_account"],
            "Cutting Labour Expense - B",
        )

        self.assertEqual(result["source"], "Workstation")

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_empty_workstation_configuration_is_disabled(
        self,
        mock_get_doc,
        mock_get_value,
    ):
        workstation = FakeDoc(
            name="Cutting Machine",
            labour_wage_components=[],
        )

        mock_get_doc.return_value = workstation

        result = get_wage_configuration(
            workstation="Cutting Machine",
            company="Brimrix",
        )

        self.assertFalse(result["enabled"])
        self.assertEqual(result["components"], [])
        self.assertIsNone(result["source"])
        self.assertIsNone(result["source_document"])

        mock_get_value.assert_not_called()

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_missing_workstation_returns_disabled(
        self,
        mock_get_doc,
    ):
        result = get_wage_configuration(
            workstation=None,
            company="Brimrix",
        )

        self.assertFalse(result["enabled"])
        self.assertEqual(result["components"], [])
        self.assertIsNone(result["source"])

        mock_get_doc.assert_not_called()

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_captured_bom_configuration_takes_priority(
        self,
        mock_get_doc,
    ):
        operation = FakeDoc(
            name="WO-OP-001",
            workstation="Cutting Machine",
            override_workstation_wage_settings=0,
            bom_wage_configuration_captured=1,
            bom_wage_configuration_enabled=1,
            bom_operation="BOM-OP-001",
            bom_labour_wage_components=[
                FakeDoc(
                    operating_component="BOM Cutting Labour",
                    wage_rate=25,
                ),
            ],
        )

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(result["source"], "BOM Operation")
        self.assertEqual(result["source_document"], "BOM-OP-001")
        self.assertEqual(len(result["components"]), 1)
        self.assertEqual(
            result["components"][0]["operating_component"],
            "BOM Cutting Labour",
        )
        self.assertEqual(result["components"][0]["wage_rate"], 25)

        mock_get_doc.assert_not_called()

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_disabled_captured_bom_uses_workstation_defaults(
        self,
        mock_get_doc,
    ):
        operation = FakeDoc(
            name="WO-OP-001",
            workstation="Cutting Machine",
            override_workstation_wage_settings=0,
            bom_wage_configuration_captured=1,
            bom_wage_configuration_enabled=0,
            bom_operation="BOM-OP-001",
            bom_labour_wage_components=[],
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
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(result["source"], "Workstation")
        self.assertEqual(
            result["components"][0]["operating_component"],
            "Workstation Cutting Labour",
        )
        self.assertEqual(result["components"][0]["wage_rate"], 15)

        mock_get_doc.assert_called_once_with(
            "Workstation",
            "Cutting Machine",
        )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_enabled_bom_with_empty_snapshot_is_rejected(
        self,
        mock_get_doc,
    ):
        operation = FakeDoc(
            name="WO-OP-001",
            workstation="Cutting Machine",
            override_workstation_wage_settings=0,
            bom_wage_configuration_captured=1,
            bom_wage_configuration_enabled=1,
            bom_operation="BOM-OP-001",
            bom_labour_wage_components=[],
        )

        with self.assertRaises(ValueError):
            get_wage_configuration(
                workstation="Cutting Machine",
                work_order_operation=operation,
            )

        mock_get_doc.assert_not_called()

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_operation_override_takes_priority_over_bom(
        self,
        mock_get_doc,
    ):
        operation = FakeDoc(
            name="WO-OP-001",
            workstation="Cutting Machine",
            override_workstation_wage_settings=1,
            operation_labour_components=[
                FakeDoc(
                    operating_component="Operation Override Labour",
                    wage_rate=40,
                ),
            ],
            bom_wage_configuration_captured=1,
            bom_wage_configuration_enabled=1,
            bom_operation="BOM-OP-001",
            bom_labour_wage_components=[
                FakeDoc(
                    operating_component="BOM Cutting Labour",
                    wage_rate=25,
                ),
            ],
        )

        result = get_wage_configuration(
            workstation="Cutting Machine",
            work_order_operation=operation,
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(result["source"], "Work Order Operation")
        self.assertEqual(
            result["components"][0]["operating_component"],
            "Operation Override Labour",
        )
        self.assertEqual(result["components"][0]["wage_rate"], 40)

        mock_get_doc.assert_not_called()


if __name__ == "__main__":
    unittest.main()
