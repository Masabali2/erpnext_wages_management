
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
frappe.throw = lambda message: (_ for _ in ()).throw(
    ValueError(message)
)

if not hasattr(frappe, "db"):
    frappe.db = SimpleNamespace()

frappe_utils = types.ModuleType("frappe.utils")
frappe_utils.flt = lambda value, precision=None: (
    round(float(value or 0), precision)
    if precision is not None
    else float(value or 0)
)
sys.modules["frappe.utils"] = frappe_utils


from erpnext_wages_management.manufacturing.bom import (
    calculate_bom_wages,
    get_bom_operation_wage_quantity,
)


# ---------------------------------------------------------
# Test helpers
# ---------------------------------------------------------

class FakeOperation:

    def __init__(
        self,
        workstation="WS-001",
        enabled=False,
        components=None,
        finished_good_qty=0,
        is_final_finished_good=0,
        use_direct_bom_wage_cost=0,
        bom_wage_rate=0,
        use_bom_labour_wage_configuration=None,
        bom_labour_wage_components=None,
    ):
        self.workstation = workstation

        self.use_direct_bom_wage_cost = use_direct_bom_wage_cost
        self.bom_wage_rate = bom_wage_rate

        if use_bom_labour_wage_configuration is None:
            use_bom_labour_wage_configuration = enabled

        self.use_bom_labour_wage_configuration = (
            use_bom_labour_wage_configuration
        )

        self.bom_labour_wage_components = (
            bom_labour_wage_components
            if bom_labour_wage_components is not None
            else components or []
        )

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


def make_component(component, rate):
    return SimpleNamespace(
        operating_component=component,
        wage_rate=rate,
    )


# ---------------------------------------------------------
# Operation quantity tests
# ---------------------------------------------------------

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


# ---------------------------------------------------------
# Direct BOM wage tests
# ---------------------------------------------------------

class TestBOMDirectWageCalculation(unittest.TestCase):

    @patch(
        "erpnext_wages_management.manufacturing.bom.get_wage_configuration"
    )
    @patch(
        "erpnext_wages_management.manufacturing.bom.validate_labour_components"
    )
    def test_direct_bom_wage_calculates_planned_wages(
        self,
        validate,
        get_configuration,
    ):
        operation = FakeOperation(
            use_direct_bom_wage_cost=1,
            bom_wage_rate=70,
            enabled=False,
        )

        bom = FakeBOM(
            quantity=100,
            operations=[operation],
        )

        calculate_bom_wages(bom)

        self.assertEqual(operation.planned_wages_cost, 7000)
        self.assertEqual(bom.planned_wages_cost, 7000)

        get_configuration.assert_not_called()
        validate.assert_not_called()

    @patch(
        "erpnext_wages_management.manufacturing.bom.get_wage_configuration"
    )
    def test_direct_wage_replaces_workstation_components(
        self,
        get_configuration,
    ):
        operation = FakeOperation(
            workstation="WS-001",
            use_direct_bom_wage_cost=1,
            bom_wage_rate=80,
        )

        bom = FakeBOM(
            quantity=100,
            operations=[operation],
        )

        calculate_bom_wages(bom)

        self.assertEqual(operation.planned_wages_cost, 8000)
        get_configuration.assert_not_called()

    def test_direct_wage_uses_semi_finished_quantity(self):
        operation = FakeOperation(
            use_direct_bom_wage_cost=1,
            bom_wage_rate=50,
            finished_good_qty=60,
        )

        bom = FakeBOM(
            quantity=100,
            track_semi_finished_goods=1,
            operations=[operation],
        )

        calculate_bom_wages(bom)

        self.assertEqual(operation.planned_wages_cost, 3000)
        self.assertEqual(bom.planned_wages_cost, 3000)

    def test_direct_wage_final_operation_uses_bom_quantity(self):
        operation = FakeOperation(
            use_direct_bom_wage_cost=1,
            bom_wage_rate=50,
            finished_good_qty=60,
            is_final_finished_good=1,
        )

        bom = FakeBOM(
            quantity=100,
            track_semi_finished_goods=1,
            operations=[operation],
        )

        calculate_bom_wages(bom)

        self.assertEqual(operation.planned_wages_cost, 5000)

    @patch(
        "erpnext_wages_management.manufacturing.bom.get_wage_configuration"
    )
    def test_direct_wage_does_not_use_legacy_configuration(
        self,
        get_configuration,
    ):
        operation = FakeOperation(
            use_direct_bom_wage_cost=1,
            bom_wage_rate=70,
            use_bom_labour_wage_configuration=0,
            components=[make_component("Stitching", 35)],
        )

        bom = FakeBOM(
            quantity=100,
            operations=[operation],
        )

        calculate_bom_wages(bom)

        self.assertEqual(operation.planned_wages_cost, 7000)
        get_configuration.assert_not_called()


# ---------------------------------------------------------
# Legacy BOM component tests
# ---------------------------------------------------------

class TestBOMLegacyWageCalculation(unittest.TestCase):

    @patch(
        "erpnext_wages_management.manufacturing.bom.validate_labour_components"
    )
    def test_enabled_bom_configuration_calculates_wages(
        self,
        validate,
    ):
        operation = FakeOperation(
            enabled=True,
            components=[
                make_component("Stitching", 20),
                make_component("Cutting", 15),
            ],
        )

        bom = FakeBOM(
            quantity=100,
            operations=[operation],
        )

        calculate_bom_wages(bom)

        validate.assert_called_once_with(
            operation.bom_labour_wage_components,
            require_components=True,
        )

        self.assertEqual(operation.planned_wages_cost, 3500)
        self.assertEqual(bom.planned_wages_cost, 3500)

    @patch(
        "erpnext_wages_management.manufacturing.bom.validate_labour_components"
    )
    def test_legacy_configuration_supports_dictionary_rows(
        self,
        validate,
    ):
        operation = FakeOperation(
            enabled=True,
            components=[
                {
                    "operating_component": "Stitching",
                    "wage_rate": 25,
                },
                {
                    "operating_component": "Cutting",
                    "wage_rate": 15,
                },
            ],
        )

        bom = FakeBOM(
            quantity=100,
            operations=[operation],
        )

        calculate_bom_wages(bom)

        self.assertEqual(operation.planned_wages_cost, 4000)
        self.assertEqual(bom.planned_wages_cost, 4000)

    @patch(
        "erpnext_wages_management.manufacturing.bom.validate_labour_components"
    )
    def test_legacy_configuration_uses_intermediate_quantity(
        self,
        validate,
    ):
        operation = FakeOperation(
            enabled=True,
            components=[
                make_component("Stitching", 20),
            ],
            finished_good_qty=60,
        )

        bom = FakeBOM(
            quantity=100,
            track_semi_finished_goods=1,
            operations=[operation],
        )

        calculate_bom_wages(bom)

        self.assertEqual(operation.planned_wages_cost, 1200)
        self.assertEqual(bom.planned_wages_cost, 1200)


# ---------------------------------------------------------
# Workstation default tests
# ---------------------------------------------------------

class TestBOMWorkstationWageCalculation(unittest.TestCase):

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

        bom = FakeBOM(
            quantity=100,
            operations=[operation],
        )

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

        bom = FakeBOM(
            quantity=100,
            operations=[operation],
        )

        calculate_bom_wages(bom)

        self.assertEqual(operation.planned_wages_cost, 0)
        self.assertEqual(bom.planned_wages_cost, 0)

    @patch(
        "erpnext_wages_management.manufacturing.bom.get_wage_configuration"
    )
    def test_workstation_defaults_use_intermediate_quantity(
        self,
        get_configuration,
    ):
        get_configuration.return_value = {
            "enabled": True,
            "components": [
                {"operating_component": "Stitching", "wage_rate": 20},
            ],
        }

        operation = FakeOperation(
            workstation="WS-001",
            finished_good_qty=60,
        )

        bom = FakeBOM(
            quantity=100,
            track_semi_finished_goods=1,
            operations=[operation],
        )

        calculate_bom_wages(bom)

        self.assertEqual(operation.planned_wages_cost, 1200)


# ---------------------------------------------------------
# Parent BOM totals and multiple operations
# ---------------------------------------------------------

class TestBOMTotalWageCalculation(unittest.TestCase):

    @patch(
        "erpnext_wages_management.manufacturing.bom.get_wage_configuration"
    )
    def test_parent_total_sums_all_operation_wages(
        self,
        get_configuration,
    ):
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

        bom = FakeBOM(
            quantity=50,
            operations=operations,
        )

        calculate_bom_wages(bom)

        self.assertEqual(operations[0].planned_wages_cost, 1000)
        self.assertEqual(operations[1].planned_wages_cost, 1000)
        self.assertEqual(bom.planned_wages_cost, 2000)

    @patch(
        "erpnext_wages_management.manufacturing.bom.get_wage_configuration"
    )
    def test_direct_and_workstation_operations_are_calculated_separately(
        self,
        get_configuration,
    ):
        get_configuration.return_value = {
            "enabled": True,
            "components": [
                {"operating_component": "Stitching", "wage_rate": 20},
            ],
        }

        direct_operation = FakeOperation(
            workstation="WS-001",
            use_direct_bom_wage_cost=1,
            bom_wage_rate=70,
        )

        workstation_operation = FakeOperation(
            workstation="WS-002",
            use_direct_bom_wage_cost=0,
            enabled=False,
        )

        bom = FakeBOM(
            quantity=100,
            operations=[
                direct_operation,
                workstation_operation,
            ],
        )

        calculate_bom_wages(bom)

        self.assertEqual(direct_operation.planned_wages_cost, 7000)
        self.assertEqual(workstation_operation.planned_wages_cost, 2000)
        self.assertEqual(bom.planned_wages_cost, 9000)

        get_configuration.assert_called_once_with(
            workstation="WS-002",
        )

    @patch(
        "erpnext_wages_management.manufacturing.bom.get_wage_configuration"
    )
    def test_repeated_workstations_are_calculated_per_operation(
        self,
        get_configuration,
    ):
        get_configuration.return_value = {
            "enabled": True,
            "components": [
                {"operating_component": "Stitching", "wage_rate": 20},
            ],
        }

        operations = [
            FakeOperation(workstation="WS-001"),
            FakeOperation(workstation="WS-001"),
        ]

        bom = FakeBOM(
            quantity=100,
            operations=operations,
        )

        calculate_bom_wages(bom)

        self.assertEqual(operations[0].planned_wages_cost, 2000)
        self.assertEqual(operations[1].planned_wages_cost, 2000)
        self.assertEqual(bom.planned_wages_cost, 4000)
        self.assertEqual(get_configuration.call_count, 2)

    @patch(
        "erpnext_wages_management.manufacturing.bom.get_wage_configuration"
    )
    def test_bom_total_is_reset_when_recalculated(
        self,
        get_configuration,
    ):
        get_configuration.return_value = {
            "enabled": True,
            "components": [
                {"operating_component": "Stitching", "wage_rate": 20},
            ],
        }

        operation = FakeOperation(workstation="WS-001")

        bom = FakeBOM(
            quantity=100,
            operations=[operation],
        )

        bom.planned_wages_cost = 999999

        calculate_bom_wages(bom)

        self.assertEqual(operation.planned_wages_cost, 2000)
        self.assertEqual(bom.planned_wages_cost, 2000)


if __name__ == "__main__":
    unittest.main()
