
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

# Ensure patch() can replace this attribute during tests.
frappe.get_doc = lambda doctype, name: None

from erpnext_wages_management.services.wage_configuration import (
    get_wage_configuration,
)


class FakeDoc(SimpleNamespace):

    def get(self, fieldname):
        return getattr(self, fieldname, None)


class TestWageConfiguration(unittest.TestCase):

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_operation_override_takes_priority(self, mock_get_doc):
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
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(len(result["components"]), 2)

        self.assertEqual(
            result["components"][0]["operating_component"],
            "Cutting Labour",
        )
        self.assertEqual(
            result["components"][0]["wage_rate"],
            15,
        )
        self.assertEqual(
            result["components"][1]["operating_component"],
            "Quality Inspection",
        )
        self.assertEqual(
            result["components"][1]["wage_rate"],
            10,
        )

        self.assertEqual(
            result["source"],
            "Work Order Operation",
        )
        self.assertEqual(
            result["source_document"],
            "WO-OP-001",
        )

        mock_get_doc.assert_called_once_with(
            "Work Order Operation",
            "WO-OP-001",
        )

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_disabled_operation_override_uses_workstation(
        self, mock_get_doc
    ):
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
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(len(result["components"]), 2)
        self.assertEqual(result["source"], "Workstation")
        self.assertEqual(
            result["source_document"],
            "Cutting Machine",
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
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_different_workstation_override_is_ignored(
        self, mock_get_doc
    ):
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
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(len(result["components"]), 1)
        self.assertEqual(
            result["components"][0]["operating_component"],
            "Cutting Labour",
        )
        self.assertEqual(
            result["components"][0]["wage_rate"],
            15,
        )
        self.assertEqual(result["source"], "Workstation")

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_empty_workstation_configuration_is_disabled(
        self, mock_get_doc
    ):
        workstation = FakeDoc(
            name="Cutting Machine",
            labour_wage_components=[],
        )

        mock_get_doc.return_value = workstation

        result = get_wage_configuration(
            workstation="Cutting Machine",
        )

        self.assertFalse(result["enabled"])
        self.assertEqual(result["components"], [])
        self.assertIsNone(result["source"])
        self.assertIsNone(result["source_document"])

    @patch(
        "erpnext_wages_management.services.wage_configuration.frappe.get_doc"
    )
    def test_missing_workstation_returns_disabled(
        self, mock_get_doc
    ):
        result = get_wage_configuration(
            workstation=None,
        )

        self.assertFalse(result["enabled"])
        self.assertEqual(result["components"], [])
        self.assertIsNone(result["source"])

        mock_get_doc.assert_not_called()


if __name__ == "__main__":
    unittest.main()
