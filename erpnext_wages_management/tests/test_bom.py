
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import patch


# Provide minimal Frappe modules for standalone testing.
try:
    import frappe
except ModuleNotFoundError:
    frappe = types.ModuleType("frappe")
    frappe.__path__ = []
    sys.modules["frappe"] = frappe

frappe._ = lambda message: message
frappe.bold = lambda value: value
frappe.throw = lambda message: (_ for _ in ()).throw(
    ValueError(message)
)

if not hasattr(frappe, "db"):
    frappe.db = SimpleNamespace()

frappe_utils = types.ModuleType("frappe.utils")
frappe_utils.flt = lambda value, precision=None: float(value or 0)
sys.modules["frappe.utils"] = frappe_utils


from erpnext_wages_management.manufacturing.bom import (
    calculate_bom_wages,
    get_bom_operation_wage_quantity,
)


class FakeOperation:

    def __init__(
        self,
        workstation="WS-001",
        enabled=False,
        components=None,
        finished_good_qty=0,
        is_final_finished_good=0,
    ):
        self.workstation = workstation
        self.use_bom_labour_wage_configuration = enabled
        self.bom_labour_wage_components = components or []
        self.finished_good_qty = finished_good_qty
        self.is_final_finished_good = is_final_finished_good
        self.planned_wages_cost = 0

    def get(self, fieldname):
        return getattr(self, fieldname, None)

    def precision(self, fieldname):
        return 2


class FakeBOM:

    def __init__(
        self,
        quantity=100,
        track_semi_finished_goods=0,
        operations=None,
    ):
        self.quantity = quantity
        self.track_semi_finished_goods = track_semi_finished_goods
        self.operations = operations or []
        self.planned_wages_cost = 0

    def get(self, fieldname):
        return getattr(self, fieldname, None)

    def precision(self, fieldname):
        return 2


class TestBOMOperationWageQuantity(unittest.TestCase):

    def test_standard_bom_uses_bom_quantity(self):
        bom = FakeBOM(quantity=100)
        operation = FakeOperation(finished_good_qty=40)

        self.assertEqual(
            get_bom_operation_wage_quantity(bom, operation),
            100,
        )

    def test_intermediate_operation_uses_finished_good_quantity(self):
        bom = FakeBOM(
            quantity=100,
            track_semi_finished_goods=1,
        )
        operation = FakeOperation(finished_good_qty=60)

        self.assertEqual(
            get_bom_operation_wage_quantity(bom, operation),
            60,
        )

    def test_final_operation_uses_bom_quantity(self):
        bom = FakeBOM(
            quantity=100,
            track_semi_finished_goods=1,
        )
        operation = FakeOperation(
            finished_good_qty=60,
            is_final_finished_good=1,
        )

        self.assertEqual(
            get_bom_operation_wage_quantity(bom, operation),
            100,
        )


class TestBOMWageCalculation(unittest.TestCase):

    @patch(
        "erpnext_wages_management.manufacturing.bom.validate_labour_components"
    )
    def test_enabled_bom_configuration_calculates_wages(self, validate):
        operation = FakeOperation(
            enabled=True,
            components=[
                SimpleNamespace(
                    wage_rate=20,
                    operating_component="Stitching",
                ),
                SimpleNamespace(
                    wage_rate=15,
                    operating_component="Cutting",
                ),
            ],
        )
        bom = FakeBOM(quantity=100, operations=[operation])

        calculate_bom_wages(bom)

        validate.assert_called_once_with(
            operation.bom_labour_wage_components,
            require_components=True,
        )
        self.assertEqual(operation.planned_wages_cost, 3500)
        self.assertEqual(bom.planned_wages_cost, 3500)

    @patch(
        "erpnext_wages_management.manufacturing.bom.get_wage_configuration"
    )
    def test_disabled_bom_configuration_uses_workstation_defaults(
        self,
        get_configuration,
    ):
        get_configuration.return_value = {
            "enabled": True,
            "components": [
                {"operating_component": "Stitching", "wage_rate": 20},
                {"operating_component": "Cutting", "wage_rate": 15},
            ],
        }

        operation = FakeOperation(
            workstation="WS-001",
            enabled=False,
        )
        bom = FakeBOM(quantity=100, operations=[operation])

        calculate_bom_wages(bom)

        get_configuration.assert_called_once_with(
            workstation="WS-001",
        )
        self.assertEqual(operation.planned_wages_cost, 3500)
        self.assertEqual(bom.planned_wages_cost, 3500)

    @patch(
        "erpnext_wages_management.manufacturing.bom.get_wage_configuration"
    )
    def test_missing_workstation_defaults_produce_zero_wages(
        self,
        get_configuration,
    ):
        get_configuration.return_value = {
            "enabled": False,
            "components": [],
        }

        operation = FakeOperation(workstation=None)
        bom = FakeBOM(quantity=100, operations=[operation])

        calculate_bom_wages(bom)

        self.assertEqual(operation.planned_wages_cost, 0)
        self.assertEqual(bom.planned_wages_cost, 0)

    @patch(
        "erpnext_wages_management.manufacturing.bom.get_wage_configuration"
    )
    @patch(
        "erpnext_wages_management.manufacturing.bom.validate_labour_components"
    )
    def test_semi_finished_bom_calculates_each_operation_quantity(
        self,
        validate,
        get_configuration,
    ):
        intermediate = FakeOperation(
            enabled=True,
            components=[
                SimpleNamespace(
                    wage_rate=20,
                    operating_component="Stitching",
                ),
            ],
            finished_good_qty=60,
        )
        final = FakeOperation(
            enabled=True,
            components=[
                SimpleNamespace(
                    wage_rate=30,
                    operating_component="Packing",
                ),
            ],
            finished_good_qty=60,
            is_final_finished_good=1,
        )

        bom = FakeBOM(
            quantity=100,
            track_semi_finished_goods=1,
            operations=[intermediate, final],
        )

        calculate_bom_wages(bom)

        self.assertEqual(intermediate.planned_wages_cost, 1200)
        self.assertEqual(final.planned_wages_cost, 3000)
        self.assertEqual(bom.planned_wages_cost, 4200)

    @patch(
        "erpnext_wages_management.manufacturing.bom.get_wage_configuration"
    )
    def test_parent_total_sums_all_operation_wages(self, get_configuration):
        get_configuration.return_value = {
            "enabled": True,
            "components": [
                {"operating_component": "Stitching", "wage_rate": 20},
            ],
        }

        operations = [
            FakeOperation(workstation="WS-001"),
            FakeOperation(workstation="WS-002"),
        ]
        bom = FakeBOM(quantity=50, operations=operations)

        calculate_bom_wages(bom)

        self.assertEqual(operations[0].planned_wages_cost, 1000)
        self.assertEqual(operations[1].planned_wages_cost, 1000)
        self.assertEqual(bom.planned_wages_cost, 2000)


if __name__ == "__main__":
    unittest.main()
