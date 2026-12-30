
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import patch


# Provide minimal ERPNext modules for standalone testing.
def ensure_package(name):
    if name not in sys.modules:
        module = types.ModuleType(name)
        module.__path__ = []
        sys.modules[name] = module
    return sys.modules[name]


for package_name in [
    "erpnext",
    "erpnext.manufacturing",
    "erpnext.manufacturing.doctype",
    "erpnext.manufacturing.doctype.work_order",
]:
    ensure_package(package_name)


work_order_controller = types.ModuleType(
    "erpnext.manufacturing.doctype.work_order.work_order"
)
work_order_controller.get_operation_target_qty = (
    lambda work_order, operation: 0
)
sys.modules[
    "erpnext.manufacturing.doctype.work_order.work_order"
] = work_order_controller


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

if not hasattr(frappe.db, "get_value"):
    frappe.db.get_value = None

if not hasattr(frappe.db, "sql"):
    frappe.db.sql = None

if not hasattr(frappe, "get_all"):
    frappe.get_all = None

frappe_utils = types.ModuleType("frappe.utils")
frappe_utils.flt = lambda value: float(value or 0)
sys.modules["frappe.utils"] = frappe_utils


from erpnext_wages_management.manufacturing.work_order import (
    calculate_actual_work_order_wages,
    calculate_work_order_wages,
    capture_bom_wage_configuration,
)


class FakeDoc:

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)

    def get(self, fieldname):
        return getattr(self, fieldname, None)

    def set(self, fieldname, value):
        setattr(self, fieldname, value)

    def append(self, fieldname, value):
        rows = getattr(self, fieldname, [])
        rows.append(SimpleNamespace(**value))
        setattr(self, fieldname, rows)

    def is_new(self):
        return False


def make_operation(
    bom_operation="BOM-OP-001",
    operation="Cutting",
    bom="BOM-001",
    captured=0,
):
    return FakeDoc(
        name=f"WO-OP-{bom_operation}",
        bom_operation=bom_operation,
        bom=bom,
        operation=operation,
        workstation="Cutting Machine",
        bom_wage_configuration_captured=captured,
        bom_wage_configuration_enabled=0,
        bom_labour_wage_components=[],
    )


class TestWorkOrderBOMWageCapture(unittest.TestCase):

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_all"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value"
    )
    def test_enabled_bom_configuration_is_captured(
        self,
        mock_get_value,
        mock_get_all,
    ):
        operation = make_operation()

        mock_get_value.return_value = SimpleNamespace(
            parent="BOM-001",
            operation="Cutting",
            use_bom_labour_wage_configuration=1,
        )

        mock_get_all.return_value = [
            SimpleNamespace(
                operating_component="Cutting Labour",
                wage_rate=15,
            ),
            SimpleNamespace(
                operating_component="Quality Labour",
                wage_rate=10,
            ),
        ]

        doc = FakeDoc(
            bom_no="BOM-001",
            operations=[operation],
        )

        capture_bom_wage_configuration(doc)

        self.assertEqual(
            operation.bom_wage_configuration_captured,
            1,
        )
        self.assertEqual(
            operation.bom_wage_configuration_enabled,
            1,
        )
        self.assertEqual(
            len(operation.bom_labour_wage_components),
            2,
        )
        self.assertEqual(
            operation.bom_labour_wage_components[0].operating_component,
            "Cutting Labour",
        )
        self.assertEqual(
            operation.bom_labour_wage_components[0].wage_rate,
            15,
        )
        self.assertEqual(
            operation.bom_labour_wage_components[1].operating_component,
            "Quality Labour",
        )

        mock_get_all.assert_called_once_with(
            "Work Order Operation Wage Component",
            filters={
                "parent": "BOM-OP-001",
                "parenttype": "BOM Operation",
                "parentfield": "bom_labour_wage_components",
            },
            fields=[
                "operating_component",
                "wage_rate",
            ],
            order_by="idx",
        )

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_all"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value"
    )
    def test_disabled_bom_configuration_is_captured(
        self,
        mock_get_value,
        mock_get_all,
    ):
        operation = make_operation()

        mock_get_value.return_value = SimpleNamespace(
            parent="BOM-001",
            operation="Cutting",
            use_bom_labour_wage_configuration=0,
        )

        doc = FakeDoc(
            bom_no="BOM-001",
            operations=[operation],
        )

        capture_bom_wage_configuration(doc)

        self.assertEqual(
            operation.bom_wage_configuration_captured,
            1,
        )
        self.assertEqual(
            operation.bom_wage_configuration_enabled,
            0,
        )
        self.assertEqual(
            operation.bom_labour_wage_components,
            [],
        )

        mock_get_all.assert_not_called()

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_all"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value"
    )
    def test_existing_snapshot_is_not_overwritten(
        self,
        mock_get_value,
        mock_get_all,
    ):
        operation = make_operation(captured=1)

        existing_component = SimpleNamespace(
            operating_component="Original Labour",
            wage_rate=25,
        )
        operation.bom_wage_configuration_enabled = 1
        operation.bom_labour_wage_components = [
            existing_component
        ]

        doc = FakeDoc(
            bom_no="BOM-001",
            operations=[operation],
        )

        capture_bom_wage_configuration(doc)

        self.assertEqual(
            operation.bom_labour_wage_components[0].operating_component,
            "Original Labour",
        )
        self.assertEqual(
            operation.bom_labour_wage_components[0].wage_rate,
            25,
        )

        mock_get_value.assert_not_called()
        mock_get_all.assert_not_called()

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_all"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value"
    )
    def test_repeated_bom_operations_keep_separate_snapshots(
        self,
        mock_get_value,
        mock_get_all,
    ):
        first_operation = make_operation(
            bom_operation="BOM-OP-001",
            operation="Stitching",
        )

        second_operation = make_operation(
            bom_operation="BOM-OP-002",
            operation="Stitching",
        )

        mock_get_value.side_effect = [
            SimpleNamespace(
                parent="BOM-001",
                operation="Stitching",
                use_bom_labour_wage_configuration=1,
            ),
            SimpleNamespace(
                parent="BOM-001",
                operation="Stitching",
                use_bom_labour_wage_configuration=1,
            ),
        ]

        mock_get_all.side_effect = [
            [
                SimpleNamespace(
                    operating_component="Stitching Labour",
                    wage_rate=20,
                )
            ],
            [
                SimpleNamespace(
                    operating_component="Stitching Labour",
                    wage_rate=35,
                )
            ],
        ]

        doc = FakeDoc(
            bom_no="BOM-001",
            operations=[
                first_operation,
                second_operation,
            ],
        )

        capture_bom_wage_configuration(doc)

        self.assertEqual(
            first_operation.bom_labour_wage_components[0].wage_rate,
            20,
        )
        self.assertEqual(
            second_operation.bom_labour_wage_components[0].wage_rate,
            35,
        )

        self.assertEqual(mock_get_all.call_count, 2)

        first_filters = mock_get_all.call_args_list[0].kwargs["filters"]
        second_filters = mock_get_all.call_args_list[1].kwargs["filters"]

        self.assertEqual(first_filters["parent"], "BOM-OP-001")
        self.assertEqual(second_filters["parent"], "BOM-OP-002")


class TestWorkOrderWageCalculation(unittest.TestCase):

    def test_planned_wages_use_operation_target_quantity(self):
        first_operation = FakeDoc(
            name="WO-OP-001",
            operation="Cutting",
            workstation="Cutting Machine",
            planned_wages_cost=0,
        )

        second_operation = FakeDoc(
            name="WO-OP-002",
            operation="Stitching",
            workstation="Stitching Machine",
            planned_wages_cost=0,
        )

        doc = FakeDoc(
            name="WO-001",
            bom_no="BOM-001",
            company="Brimrix",
            operations=[
                first_operation,
                second_operation,
            ],
        )

        with (
            patch(
                "erpnext_wages_management.manufacturing.work_order."
                "get_operation_target_qty",
                side_effect=[100, 50],
            ) as mock_target_qty,
            patch(
                "erpnext_wages_management.manufacturing.work_order."
                "get_wage_configuration",
                side_effect=[
                    {
                        "enabled": True,
                        "components": [
                            {"wage_rate": 20},
                        ],
                    },
                    {
                        "enabled": True,
                        "components": [
                            {"wage_rate": 35},
                        ],
                    },
                ],
            ),
            patch(
                "erpnext_wages_management.manufacturing.work_order."
                "calculate_actual_work_order_wages",
                return_value=1250,
            ),
        ):
            calculate_work_order_wages(doc)

        self.assertEqual(first_operation.planned_wages_cost, 2000)
        self.assertEqual(second_operation.planned_wages_cost, 1750)
        self.assertEqual(doc.planned_wages_cost, 3750)
        self.assertEqual(doc.actual_wages_cost, 1250)

        self.assertEqual(mock_target_qty.call_count, 2)
        mock_target_qty.assert_any_call(doc, first_operation)
        mock_target_qty.assert_any_call(doc, second_operation)

    def test_actual_wages_sum_submitted_job_cards(self):
        doc = FakeDoc(
            name="WO-001",
        )

        with patch(
            "erpnext_wages_management.manufacturing.work_order."
            "frappe.db.sql",
            return_value=((1250,),),
        ) as mock_sql:

            result = calculate_actual_work_order_wages(doc)

        self.assertEqual(result, 1250)

        mock_sql.assert_called_once()

        query = mock_sql.call_args.args[0]
        parameters = mock_sql.call_args.args[1]

        self.assertIn("tabJob Card", query)
        self.assertIn("work_order = %s", query)
        self.assertIn("docstatus = 1", query)
        self.assertIn("SUM(total_labour_wage)", query)

        self.assertEqual(parameters, ("WO-001",))

    def test_new_work_order_has_zero_actual_wages(self):
        doc = FakeDoc(
            name=None,
        )

        with patch(
            "erpnext_wages_management.manufacturing.work_order."
            "frappe.db.sql",
        ) as mock_sql:

            result = calculate_actual_work_order_wages(doc)

        self.assertEqual(result, 0)
        mock_sql.assert_not_called()


if __name__ == "__main__":
    unittest.main()
