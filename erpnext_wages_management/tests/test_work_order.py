
import sys
import types
import unittest
from types import SimpleNamespace
from unittest.mock import patch


# ---------------------------------------------------------
# Minimal ERPNext mocks for standalone testing
# ---------------------------------------------------------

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

if not hasattr(frappe.db, "get_value"):
    frappe.db.get_value = None

if not hasattr(frappe.db, "sql"):
    frappe.db.sql = None

if not hasattr(frappe, "get_doc"):
    frappe.get_doc = None

if not hasattr(frappe, "get_all"):
    frappe.get_all = None

frappe_utils = types.ModuleType("frappe.utils")
frappe_utils.flt = lambda value: float(value or 0)
sys.modules["frappe.utils"] = frappe_utils


# ---------------------------------------------------------
# Production imports
# ---------------------------------------------------------

from erpnext_wages_management.manufacturing.work_order import (
    calculate_actual_work_order_wages,
    calculate_work_order_wages,
    capture_bom_wage_configuration,
)


# ---------------------------------------------------------
# Test helpers
# ---------------------------------------------------------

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


# =========================================================
# BOM wage configuration capture tests
# =========================================================

class TestWorkOrderBOMWageCapture(unittest.TestCase):

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.build_wage_components"
    )
    def test_workstation_configuration_is_captured(
        self,
        mock_build,
        mock_get_value,
        mock_get_doc,
    ):
        operation = make_operation()

        mock_get_value.return_value = SimpleNamespace(
            parent="BOM-001",
            operation="Cutting",
            use_direct_bom_wage_cost=0,
            bom_wage_rate=0,
            workstation="Cutting Machine",
        )

        mock_build.return_value = [
            {
                "operating_component": "Stitching",
                "wage_rate": 20,
                "expense_account": "Stitching Expense - B",
            },
            {
                "operating_component": "Cutting",
                "wage_rate": 15,
                "expense_account": "Cutting Expense - B",
            },
        ]

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
            operations=[operation],
        )

        capture_bom_wage_configuration(doc)

        self.assertEqual(
            operation.bom_wage_configuration_captured,
            1,
        )
        self.assertEqual(
            operation.bom_wage_configuration_type,
            "Workstation",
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
            "Stitching",
        )
        self.assertEqual(
            operation.bom_labour_wage_components[0].wage_rate,
            20,
        )
        self.assertEqual(
            operation.bom_labour_wage_components[0].expense_account,
            "Stitching Expense - B",
        )
        self.assertEqual(
            operation.bom_labour_wage_components[1].operating_component,
            "Cutting",
        )
        self.assertEqual(
            operation.bom_labour_wage_components[1].wage_rate,
            15,
        )
        self.assertEqual(
            operation.bom_labour_wage_components[1].expense_account,
            "Cutting Expense - B",
        )

        mock_get_doc.assert_called_once_with("Workstation", "Cutting Machine")
        mock_build.assert_called_once()

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.build_wage_components"
    )
    def test_workstation_capture_without_components_is_disabled(
        self,
        mock_build,
        mock_get_value,
        mock_get_doc,
    ):
        operation = make_operation()

        mock_get_value.return_value = SimpleNamespace(
            parent="BOM-001",
            operation="Cutting",
            use_direct_bom_wage_cost=0,
            bom_wage_rate=0,
            workstation="Cutting Machine",
        )

        mock_build.return_value = []

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
            operations=[operation],
        )

        capture_bom_wage_configuration(doc)

        self.assertEqual(
            operation.bom_wage_configuration_captured,
            1,
        )
        self.assertEqual(
            operation.bom_wage_configuration_type,
            "Disabled",
        )
        self.assertEqual(
            operation.bom_wage_configuration_enabled,
            0,
        )
        self.assertEqual(
            operation.bom_labour_wage_components,
            [],
        )

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.build_wage_components"
    )
    def test_workstation_capture_without_workstation_is_disabled(
        self,
        mock_build,
        mock_get_value,
        mock_get_doc,
    ):
        operation = make_operation()
        operation.workstation = None

        mock_get_value.return_value = SimpleNamespace(
            parent="BOM-001",
            operation="Cutting",
            use_direct_bom_wage_cost=0,
            bom_wage_rate=0,
            workstation=None,
        )

        mock_build.return_value = []

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
            operations=[operation],
        )

        capture_bom_wage_configuration(doc)

        self.assertEqual(
            operation.bom_wage_configuration_captured,
            1,
        )
        self.assertEqual(
            operation.bom_wage_configuration_type,
            "Disabled",
        )
        self.assertEqual(
            operation.bom_wage_configuration_enabled,
            0,
        )

        mock_get_doc.assert_not_called()
        mock_build.assert_not_called()

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.build_wage_components"
    )
    def test_workstation_configuration_is_not_overwritten(
        self,
        mock_build,
        mock_get_value,
        mock_get_doc,
    ):
        operation = make_operation(captured=1)
        operation.bom_wage_configuration_type = "Workstation"
        operation.bom_wage_configuration_enabled = 1
        operation.bom_labour_wage_components = [
            SimpleNamespace(
                operating_component="Original Labour",
                wage_rate=25,
                expense_account="Original Expense - B",
            )
        ]

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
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
        self.assertEqual(
            operation.bom_labour_wage_components[0].expense_account,
            "Original Expense - B",
        )

        mock_get_value.assert_not_called()
        mock_get_doc.assert_not_called()
        mock_build.assert_not_called()

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.build_wage_components"
    )
    def test_repeated_workstation_operations_keep_separate_snapshots(
        self,
        mock_build,
        mock_get_value,
        mock_get_doc,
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
                use_direct_bom_wage_cost=0,
                bom_wage_rate=0,
                workstation="Cutting Machine",
            ),
            "Stitching Labour Name",
            SimpleNamespace(
                parent="BOM-001",
                operation="Stitching",
                use_direct_bom_wage_cost=0,
                bom_wage_rate=0,
                workstation="Stitching Machine",
            ),
            "Stitching Labour Name",
        ]

        mock_build.side_effect = [
            [
                {
                    "operating_component": "Stitching Labour",
                    "wage_rate": 20,
                    "expense_account": "Stitching Expense - B",
                }
            ],
            [
                {
                    "operating_component": "Stitching Labour",
                    "wage_rate": 35,
                    "expense_account": "Stitching Expense - B",
                }
            ],
        ]

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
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

        self.assertEqual(mock_build.call_count, 2)

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.build_wage_components"
    )
    def test_workstation_capture_includes_component_name(
        self,
        mock_build,
        mock_get_value,
        mock_get_doc,
    ):
        operation = make_operation()

        mock_get_value.return_value = SimpleNamespace(
            parent="BOM-001",
            operation="Cutting",
            use_direct_bom_wage_cost=0,
            bom_wage_rate=0,
            workstation="Cutting Machine",
        )

        mock_build.return_value = [
            {
                "operating_component": "Stitching",
                "wage_rate": 20,
                "expense_account": "Stitching Expense - B",
            },
        ]

        mock_get_value.side_effect = [
            SimpleNamespace(
                parent="BOM-001",
                operation="Cutting",
                use_direct_bom_wage_cost=0,
                bom_wage_rate=0,
                workstation="Cutting Machine",
            ),
            "Stitching Component Name",
        ]

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
            operations=[operation],
        )

        capture_bom_wage_configuration(doc)

        self.assertEqual(
            operation.bom_labour_wage_components[0].component_name,
            "Stitching Component Name",
        )

    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.get_doc"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.frappe.db.get_value"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order.build_wage_components"
    )
    def test_workstation_component_name_change_does_not_affect_captured_wo(
        self,
        mock_build,
        mock_get_value,
        mock_get_doc,
    ):
        operation = make_operation(captured=1)
        operation.bom_wage_configuration_type = "Workstation"
        operation.bom_wage_configuration_enabled = 1
        operation.bom_labour_wage_components = [
            SimpleNamespace(
                operating_component="Stitching",
                component_name="Original Stitching Name",
                wage_rate=20,
                expense_account="Stitching Expense - B",
            )
        ]

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
            operations=[operation],
        )

        capture_bom_wage_configuration(doc)

        self.assertEqual(
            operation.bom_labour_wage_components[0].component_name,
            "Original Stitching Name",
        )

        mock_get_value.assert_not_called()
        mock_get_doc.assert_not_called()
        mock_build.assert_not_called()

    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "get_direct_wage_expense_account",
        return_value="General Expense - B",
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "frappe.db.get_value"
    )
    def test_direct_bom_wage_without_component_uses_company_default(
        self,
        mock_get_value,
        mock_get_expense_account,
    ):
        operation = make_operation()

        mock_get_value.return_value = SimpleNamespace(
            parent="BOM-001",
            operation="Cutting",
            use_direct_bom_wage_cost=1,
            bom_wage_rate=70,
            bom_wage_component=None,
            use_bom_labour_wage_configuration=0,
        )

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
            operations=[operation],
        )

        capture_bom_wage_configuration(doc)

        self.assertEqual(
            operation.bom_wage_configuration_type,
            "Direct",
        )
        self.assertEqual(
            operation.bom_wage_configuration_enabled,
            1,
        )
        self.assertEqual(
            operation.bom_wage_configuration_captured,
            1,
        )
        self.assertEqual(operation.bom_direct_wage_rate, 70)
        self.assertIsNone(operation.bom_direct_wage_component)
        self.assertIsNone(operation.bom_direct_component_name)
        self.assertEqual(
            operation.bom_direct_expense_account,
            "General Expense - B",
        )
        self.assertEqual(operation.bom_labour_wage_components, [])

        mock_get_expense_account.assert_called_once_with(
            operating_component=None,
            company="Brimrix",
        )

    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "get_direct_wage_expense_account",
        return_value="Stitching Expense - B",
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "frappe.db.get_value"
    )
    def test_direct_bom_wage_captures_labour_component_and_account(
        self,
        mock_get_value,
        mock_get_expense_account,
    ):
        operation = make_operation()

        source = SimpleNamespace(
            parent="BOM-001",
            operation="Cutting",
            use_direct_bom_wage_cost=1,
            bom_wage_rate=45,
            bom_wage_component="Stitching Labour",
            use_bom_labour_wage_configuration=0,
        )

        mock_get_value.side_effect = [
            source,
            "Stitching Labour",
        ]

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
            operations=[operation],
        )

        capture_bom_wage_configuration(doc)

        self.assertEqual(
            operation.bom_wage_configuration_type,
            "Direct",
        )
        self.assertEqual(operation.bom_direct_wage_rate, 45)
        self.assertEqual(
            operation.bom_direct_wage_component,
            "Stitching Labour",
        )
        self.assertEqual(
            operation.bom_direct_component_name,
            "Stitching Labour",
        )
        self.assertEqual(
            operation.bom_direct_expense_account,
            "Stitching Expense - B",
        )
        self.assertEqual(operation.bom_labour_wage_components, [])

        mock_get_expense_account.assert_called_once_with(
            operating_component="Stitching Labour",
            company="Brimrix",
        )

        self.assertEqual(mock_get_value.call_count, 2)
        self.assertEqual(
            mock_get_value.call_args_list[1].args,
            (
                "Workstation Operating Component",
                "Stitching Labour",
                "component_name",
            ),
        )

    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "get_direct_wage_expense_account",
        return_value="Stitching Expense - B",
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "frappe.db.get_value"
    )
    def test_direct_bom_wage_rejects_missing_component_name(
        self,
        mock_get_value,
        mock_get_expense_account,
    ):
        mock_get_value.side_effect = [
            SimpleNamespace(
                parent="BOM-001",
                operation="Cutting",
                use_direct_bom_wage_cost=1,
                bom_wage_rate=45,
                bom_wage_component="Stitching Labour",
                use_bom_labour_wage_configuration=0,
            ),
            None,
        ]

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
            operations=[make_operation()],
        )

        with self.assertRaisesRegex(
            ValueError,
            "has no Component Name",
        ):
            capture_bom_wage_configuration(doc)

        mock_get_expense_account.assert_called_once()

    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "get_direct_wage_expense_account"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "frappe.db.get_value"
    )
    def test_direct_bom_wage_rejects_component_account_wrong_company(
        self,
        mock_get_value,
        mock_get_expense_account,
    ):
        mock_get_value.return_value = SimpleNamespace(
            parent="BOM-001",
            operation="Cutting",
            use_direct_bom_wage_cost=1,
            bom_wage_rate=45,
            bom_wage_component="Stitching Labour",
            use_bom_labour_wage_configuration=0,
        )

        mock_get_expense_account.side_effect = ValueError(
            "Account Stitching Expense - B does not belong to company Brimrix."
        )

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
            operations=[make_operation()],
        )

        with self.assertRaisesRegex(
            ValueError,
            "does not belong to company Brimrix",
        ):
            capture_bom_wage_configuration(doc)

        mock_get_expense_account.assert_called_once_with(
            operating_component="Stitching Labour",
            company="Brimrix",
        )

    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "get_direct_wage_expense_account"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "frappe.db.get_value"
    )
    def test_direct_bom_wage_rejects_missing_company_default_account(
        self,
        mock_get_value,
        mock_get_expense_account,
    ):
        mock_get_value.return_value = SimpleNamespace(
            parent="BOM-001",
            operation="Cutting",
            use_direct_bom_wage_cost=1,
            bom_wage_rate=45,
            bom_wage_component=None,
            use_bom_labour_wage_configuration=0,
        )

        mock_get_expense_account.side_effect = ValueError(
            "No Expense Account is configured."
        )

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
            operations=[make_operation()],
        )

        with self.assertRaisesRegex(
            ValueError,
            "No Expense Account is configured",
        ):
            capture_bom_wage_configuration(doc)

        mock_get_expense_account.assert_called_once_with(
            operating_component=None,
            company="Brimrix",
        )

    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "get_direct_wage_expense_account"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "frappe.db.get_value"
    )
    def test_direct_bom_wage_rejects_invalid_company_default_account(
        self,
        mock_get_value,
        mock_get_expense_account,
    ):
        mock_get_value.return_value = SimpleNamespace(
            parent="BOM-001",
            operation="Cutting",
            use_direct_bom_wage_cost=1,
            bom_wage_rate=45,
            bom_wage_component=None,
            use_bom_labour_wage_configuration=0,
        )

        mock_get_expense_account.side_effect = ValueError(
            "Account Bank Account must be a non-group Expense account."
        )

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
            operations=[make_operation()],
        )

        with self.assertRaisesRegex(
            ValueError,
            "non-group Expense account",
        ):
            capture_bom_wage_configuration(doc)

        mock_get_expense_account.assert_called_once_with(
            operating_component=None,
            company="Brimrix",
        )

    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "frappe.db.get_value"
    )
    def test_direct_bom_wage_rejects_zero_rate(
        self,
        mock_get_value,
    ):
        mock_get_value.return_value = SimpleNamespace(
            parent="BOM-001",
            operation="Cutting",
            use_direct_bom_wage_cost=1,
            bom_wage_rate=0,
            bom_wage_component=None,
            use_bom_labour_wage_configuration=0,
        )

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
            operations=[make_operation()],
        )

        with self.assertRaisesRegex(
            ValueError,
            "must be greater than zero",
        ):
            capture_bom_wage_configuration(doc)

    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "get_direct_wage_expense_account"
    )
    @patch(
        "erpnext_wages_management.manufacturing.work_order."
        "frappe.db.get_value"
    )
    def test_direct_takes_priority_when_legacy_flag_also_set(
        self,
        mock_get_value,
        mock_get_expense_account,
    ):
        mock_get_expense_account.return_value = "Wages Expense - B"
        mock_get_value.return_value = SimpleNamespace(
            parent="BOM-001",
            operation="Cutting",
            use_direct_bom_wage_cost=1,
            bom_wage_rate=45,
            bom_wage_component=None,
            use_bom_labour_wage_configuration=1,
            workstation="Cutting Machine",
        )

        doc = FakeDoc(
            bom_no="BOM-001",
            company="Brimrix",
            operations=[make_operation()],
        )

        capture_bom_wage_configuration(doc)

        operation = doc.operations[0]

        # Direct takes priority; legacy flag is ignored.
        self.assertEqual(
            operation.bom_wage_configuration_type,
            "Direct",
        )
        self.assertEqual(
            operation.bom_direct_wage_rate,
            45,
        )
        self.assertEqual(
            operation.bom_direct_expense_account,
            "Wages Expense - B",
        )

        mock_get_expense_account.assert_called_once_with(
            operating_component=None,
            company="Brimrix",
        )
        mock_get_value.assert_called_once()


# =========================================================
# Work Order wage calculation tests
# =========================================================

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

    def test_planned_wages_use_direct_bom_rate(self):
        operation = FakeDoc(
            name="WO-OP-DIRECT",
            operation="Cutting",
            workstation="Cutting Machine",
            bom_wage_configuration_captured=1,
            bom_wage_configuration_type="Direct",
            bom_wage_configuration_enabled=1,
            bom_direct_wage_rate=70,
            bom_direct_wage_component=None,
            bom_direct_component_name=None,
            bom_direct_expense_account="General Expense - B",
            bom_operation="BOM-OP-001",
            planned_wages_cost=0,
        )

        doc = FakeDoc(
            name="WO-001",
            bom_no="BOM-001",
            company="Brimrix",
            operations=[operation],
        )

        with (
            patch(
                "erpnext_wages_management.manufacturing.work_order."
                "get_operation_target_qty",
                return_value=100,
            ),
            patch(
                "erpnext_wages_management.manufacturing.work_order."
                "get_wage_configuration",
                return_value={
                    "enabled": True,
                    "wage_type": "Direct",
                    "direct_wage_rate": 70,
                    "expense_account": "General Expense - B",
                    "components": [],
                },
            ) as mock_configuration,
            patch(
                "erpnext_wages_management.manufacturing.work_order."
                "calculate_actual_work_order_wages",
                return_value=0,
            ),
        ):
            calculate_work_order_wages(doc)

        self.assertEqual(operation.planned_wages_cost, 7000)
        self.assertEqual(doc.planned_wages_cost, 7000)

        mock_configuration.assert_called_once_with(
            workstation="Cutting Machine",
            work_order_operation=operation,
            company="Brimrix",
        )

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
