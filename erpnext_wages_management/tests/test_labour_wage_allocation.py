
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
frappe.throw = lambda message: (_ for _ in ()).throw(ValueError(message))

if not hasattr(frappe, "db"):
    frappe.db = SimpleNamespace()

if not hasattr(frappe.db, "get_value"):
    frappe.db.get_value = None

if not hasattr(frappe.db, "sql"):
    frappe.db.sql = lambda *args, **kwargs: []

if not hasattr(frappe, "get_all"):
    frappe.get_all = lambda *args, **kwargs: []

if not hasattr(frappe, "get_cached_value"):
    frappe.get_cached_value = lambda *args, **kwargs: None

if not hasattr(frappe, "get_precision"):
    frappe.get_precision = lambda *args, **kwargs: 2

frappe_utils = types.ModuleType("frappe.utils")
frappe_utils.flt = lambda value, precision=None: round(
    float(value or 0),
    precision if precision is not None else 2,
)
sys.modules["frappe.utils"] = frappe_utils


# ---------------------------------------------------------
# Minimal ERPNext mocks
# ---------------------------------------------------------

try:
    import erpnext
except ModuleNotFoundError:
    erpnext = types.ModuleType("erpnext")
    erpnext.__path__ = []
    sys.modules["erpnext"] = erpnext

erpnext.get_company_currency = lambda company: "PKR"

module_names = [
    "erpnext.accounts",
    "erpnext.accounts.doctype",
    "erpnext.accounts.doctype.journal_entry",
    "erpnext.accounts.doctype.journal_entry.journal_entry",
]

for module_name in module_names:
    if module_name not in sys.modules:
        module = types.ModuleType(module_name)
        module.__path__ = []
        sys.modules[module_name] = module

journal_entry = sys.modules[
    "erpnext.accounts.doctype.journal_entry.journal_entry"
]

journal_entry.get_exchange_rate = (
    lambda posting_date, account=None,
    account_currency=None, company=None: 1
)


# ---------------------------------------------------------
# Application imports
# ---------------------------------------------------------

from erpnext_wages_management.services.labour_wage_allocation import (
    get_job_card_wage_totals,
    get_allocated_wage_totals,
    get_remaining_labour_wage_allocation,
)

from erpnext_wages_management.manufacturing.stock_entry import (
    add_labour_wage_costs,
)


# ---------------------------------------------------------
# Fake documents and Frappe dictionary
# ---------------------------------------------------------

class FakeStockEntry:

    def __init__(
        self,
        purpose="Manufacture",
        work_order="WO-001",
        company="Brimrix",
        posting_date="2026-12-29",
        docstatus=0,
        additional_costs=None,
    ):
        self.doctype = "Stock Entry"
        self.name = "MAT-STE-001"
        self.purpose = purpose
        self.work_order = work_order
        self.company = company
        self.posting_date = posting_date
        self.docstatus = docstatus
        self.additional_costs = list(additional_costs or [])

    def get(self, fieldname):
        return getattr(self, fieldname)

    def set(self, fieldname, value):
        setattr(self, fieldname, value)

    def append(self, fieldname, value):
        getattr(self, fieldname).append(value)


class FakeFrappeDict(SimpleNamespace):

    def get(self, key, default=None):
        return getattr(self, key, default)


# ---------------------------------------------------------
# Wage allocation service tests
# ---------------------------------------------------------

class TestLabourWageAllocation(unittest.TestCase):

    def setUp(self):
        self.job_cards = []
        self.snapshots = {}
        self.allocated_rows = []

    def mock_get_all(self, doctype, filters=None, fields=None, **kwargs):
        if doctype == "Job Card":
            return self.job_cards

        if doctype == "Job Card Wage Component Snapshot":
            return self.snapshots.get(filters.get("parent"), [])

        return []

    def mock_sql(self, query, values=None, as_dict=False):
        return self.allocated_rows

    def add_job_card(
        self,
        name,
        operation,
        quantity,
        total_wage,
        components,
    ):
        self.job_cards.append(
            SimpleNamespace(
                name=name,
                operation_id=operation,
                wage_quantity=quantity,
                total_labour_wage=total_wage,
            )
        )

        self.snapshots[name] = [
            FakeFrappeDict(
                wage_type=wage_type,
                operating_component=component,
                expense_account=account,
                wage_rate=rate,
            )
            for wage_type, component, account, rate in components
        ]

    def add_allocated_row(self, operation, account, amount):
        self.allocated_rows.append(
            SimpleNamespace(
                operation_id=operation,
                expense_account=account,
                allocated_amount=amount,
            )
        )

    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.get_all"
    )
    def test_multiple_components_same_account(self, mock_get_all):
        self.add_job_card(
            "JC-001",
            "Cutting",
            10,
            150,
            [
                ("Component", "Labour A", "Wages Payable - B", 10),
                ("Component", "Labour B", "Wages Payable - B", 5),
            ],
        )

        mock_get_all.side_effect = self.mock_get_all

        result = get_job_card_wage_totals("WO-001")

        self.assertEqual(
            result,
            {
                ("Cutting", "Wages Payable - B"): 150,
            },
        )

    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.get_all"
    )
    def test_multiple_accounts_same_operation(self, mock_get_all):
        self.add_job_card(
            "JC-002",
            "Stitching",
            10,
            150,
            [
                ("Component", "Labour A", "Wages Payable - B", 10),
                ("Component", "Labour B", "Contract Labour - B", 5),
            ],
        )

        mock_get_all.side_effect = self.mock_get_all

        result = get_job_card_wage_totals("WO-001")

        self.assertEqual(
            result,
            {
                ("Stitching", "Wages Payable - B"): 100,
                ("Stitching", "Contract Labour - B"): 50,
            },
        )

    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.get_all"
    )
    def test_direct_wage_without_component(self, mock_get_all):
        self.add_job_card(
            "JC-DIRECT-001",
            "Cutting",
            10,
            500,
            [
                ("Direct", None, "Wages Payable - B", 50),
            ],
        )

        mock_get_all.side_effect = self.mock_get_all

        result = get_job_card_wage_totals("WO-001")

        self.assertEqual(
            result,
            {
                ("Cutting", "Wages Payable - B"): 500,
            },
        )

    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.get_all"
    )
    def test_direct_wage_with_optional_component(self, mock_get_all):
        self.add_job_card(
            "JC-DIRECT-002",
            "Stitching",
            10,
            700,
            [
                ("Direct", "Stitching Labour", "Wages Payable - B", 70),
            ],
        )

        mock_get_all.side_effect = self.mock_get_all

        result = get_job_card_wage_totals("WO-001")

        self.assertEqual(
            result,
            {
                ("Stitching", "Wages Payable - B"): 700,
            },
        )

    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.get_all"
    )
    def test_negative_wage_quantity_raises_error(self, mock_get_all):
        self.add_job_card(
            "JC-NEGATIVE",
            "Stitching",
            -10,
            0,
            [
                ("Component", "Stitching Labour", "Wages Payable - B", 100),
            ],
        )

        mock_get_all.side_effect = self.mock_get_all

        with self.assertRaisesRegex(
            ValueError,
            "negative labour wage quantity",
        ):
            get_job_card_wage_totals("WO-001")

    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.get_all"
    )
    def test_non_positive_snapshot_rate_raises_error(self, mock_get_all):
        self.add_job_card(
            "JC-ZERO-RATE",
            "Stitching",
            10,
            0,
            [
                ("Direct", None, "Wages Payable - B", 0),
            ],
        )

        mock_get_all.side_effect = self.mock_get_all

        with self.assertRaisesRegex(ValueError, "non-positive wage rate"):
            get_job_card_wage_totals("WO-001")

    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.db.sql"
    )
    def test_allocated_wages_use_base_amount(self, mock_sql):
        self.add_allocated_row(
            "Stitching",
            "Wages Payable - B",
            1250,
        )

        mock_sql.side_effect = self.mock_sql

        result = get_allocated_wage_totals("WO-001")

        self.assertEqual(
            result,
            {
                ("Stitching", "Wages Payable - B"): 1250,
            },
        )

        query = mock_sql.call_args.args[0]
        self.assertIn("SUM(lct.base_amount)", query)
        self.assertIn("lct.has_labour_wage_cost = 1", query)
        self.assertIn("se.docstatus = 1", query)

    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.db.sql"
    )
    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.get_all"
    )
    def test_partial_allocation(self, mock_get_all, mock_sql):
        self.add_job_card(
            "JC-003",
            "Stitching",
            10,
            1000,
            [
                ("Component", "Stitching Labour", "Wages Payable - B", 100),
            ],
        )

        self.add_allocated_row(
            "Stitching",
            "Wages Payable - B",
            400,
        )

        mock_get_all.side_effect = self.mock_get_all
        mock_sql.side_effect = self.mock_sql

        result = get_remaining_labour_wage_allocation("WO-001")

        self.assertEqual(
            result,
            [
                {
                    "operation_id": "Stitching",
                    "expense_account": "Wages Payable - B",
                    "amount": 600,
                },
            ],
        )

    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.db.sql"
    )
    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.get_all"
    )
    def test_fully_allocated_wages(self, mock_get_all, mock_sql):
        self.add_job_card(
            "JC-004",
            "Stitching",
            10,
            1000,
            [
                ("Component", "Stitching Labour", "Wages Payable - B", 100),
            ],
        )

        self.add_allocated_row(
            "Stitching",
            "Wages Payable - B",
            1000,
        )

        mock_get_all.side_effect = self.mock_get_all
        mock_sql.side_effect = self.mock_sql

        result = get_remaining_labour_wage_allocation("WO-001")

        self.assertEqual(result, [])

    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.db.sql"
    )
    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.get_all"
    )
    def test_cancelled_stock_entries_excluded(self, mock_get_all, mock_sql):
        self.add_job_card(
            "JC-005",
            "Cutting",
            10,
            1000,
            [
                ("Component", "Cutting Labour", "Wages Payable - B", 100),
            ],
        )

        self.add_allocated_row(
            "Cutting",
            "Wages Payable - B",
            300,
        )

        mock_get_all.side_effect = self.mock_get_all
        mock_sql.side_effect = self.mock_sql

        result = get_remaining_labour_wage_allocation("WO-001")

        self.assertEqual(
            result,
            [
                {
                    "operation_id": "Cutting",
                    "expense_account": "Wages Payable - B",
                    "amount": 700,
                },
            ],
        )

        query = mock_sql.call_args.args[0]
        self.assertIn("se.docstatus = 1", query)

    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.db.sql"
    )
    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.get_all"
    )
    def test_over_allocation_raises_error(self, mock_get_all, mock_sql):
        self.add_job_card(
            "JC-006",
            "Stitching",
            10,
            1000,
            [
                ("Component", "Stitching Labour", "Wages Payable - B", 100),
            ],
        )

        self.add_allocated_row(
            "Stitching",
            "Wages Payable - B",
            1200,
        )

        mock_get_all.side_effect = self.mock_get_all
        mock_sql.side_effect = self.mock_sql

        with self.assertRaisesRegex(ValueError, "over-allocation"):
            get_remaining_labour_wage_allocation("WO-001")

    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.db.sql"
    )
    @patch(
        "erpnext_wages_management.services.labour_wage_allocation.frappe.get_all"
    )
    def test_orphaned_allocation_raises_error(self, mock_get_all, mock_sql):
        self.add_allocated_row(
            "Cutting",
            "Wages Payable - B",
            500,
        )

        mock_get_all.side_effect = self.mock_get_all
        mock_sql.side_effect = self.mock_sql

        with self.assertRaisesRegex(ValueError, "over-allocation"):
            get_remaining_labour_wage_allocation("WO-001")


# ---------------------------------------------------------
# Stock Entry wage allocation handler tests
# ---------------------------------------------------------

class TestStockEntryLabourWageCosts(unittest.TestCase):

    def setUp(self):
        self.doc = FakeStockEntry()
        self.allocations = []

        self.account_currencies = {
            "Wages Payable - B": "PKR",
            "Foreign Wages - B": "USD",
        }

        self.operation_names = {
            "WOO-CUT": "Cutting",
            "WOO-STITCH": "Stitching",
        }

        self.get_cached_value_patcher = patch(
            "erpnext_wages_management.manufacturing.stock_entry.frappe.get_cached_value",
            side_effect=self.mock_get_cached_value,
        )
        self.get_cached_value_patcher.start()
        self.addCleanup(self.get_cached_value_patcher.stop)

        self.db_get_value_patcher = patch(
            "erpnext_wages_management.manufacturing.stock_entry.frappe.db.get_value",
            side_effect=self.mock_db_get_value,
        )
        self.db_get_value_patcher.start()
        self.addCleanup(self.db_get_value_patcher.stop)

        self.precision_patcher = patch(
            "erpnext_wages_management.manufacturing.stock_entry.frappe.get_precision",
            return_value=2,
        )
        self.precision_patcher.start()
        self.addCleanup(self.precision_patcher.stop)

        self.company_currency_patcher = patch(
            "erpnext_wages_management.manufacturing.stock_entry.erpnext.get_company_currency",
            return_value="PKR",
        )
        self.company_currency_patcher.start()
        self.addCleanup(self.company_currency_patcher.stop)

        self.exchange_rate_patcher = patch(
            "erpnext_wages_management.manufacturing.stock_entry.get_exchange_rate",
            side_effect=self.mock_exchange_rate,
        )
        self.exchange_rate_patcher.start()
        self.addCleanup(self.exchange_rate_patcher.stop)

        self.allocation_patcher = patch(
            "erpnext_wages_management.manufacturing.stock_entry.get_remaining_labour_wage_allocation",
            side_effect=lambda work_order: self.allocations,
        )
        self.allocation_patcher.start()
        self.addCleanup(self.allocation_patcher.stop)

    def mock_get_cached_value(self, doctype, name, fieldname):
        if doctype == "Account" and fieldname == "account_currency":
            return self.account_currencies.get(name)

        return None

    def mock_db_get_value(self, doctype, name, fieldname):
        if doctype == "Work Order Operation" and fieldname == "operation":
            return self.operation_names.get(name)

        return None

    def mock_exchange_rate(
        self,
        posting_date,
        account=None,
        account_currency=None,
        company=None,
    ):
        if account_currency == "USD":
            return 2

        return 1

    def add_allocation(self, operation, account, amount):
        self.allocations.append(
            {
                "operation_id": operation,
                "expense_account": account,
                "amount": amount,
            }
        )

    def get_labour_rows(self):
        return [
            row
            for row in self.doc.additional_costs
            if row.get("has_labour_wage_cost")
        ]

    def test_preserves_native_operating_cost_rows(self):
        native_row = {
            "expense_account": "Operating Cost - B",
            "description": "Machine Operating Cost",
            "amount": 500,
            "has_operating_cost": 1,
            "has_labour_wage_cost": 0,
        }

        self.doc.additional_costs.append(native_row)

        self.add_allocation(
            "WOO-CUT",
            "Wages Payable - B",
            1000,
        )

        add_labour_wage_costs(self.doc)

        self.assertIn(native_row, self.doc.additional_costs)
        self.assertEqual(len(self.doc.additional_costs), 2)

        wage_row = self.get_labour_rows()[0]

        self.assertEqual(wage_row["amount"], 1000)
        self.assertEqual(wage_row["operation_id"], "WOO-CUT")
        self.assertEqual(wage_row["has_labour_wage_cost"], 1)
        self.assertEqual(wage_row["has_operating_cost"], 0)

    def test_creates_separate_rows_per_operation_and_account(self):
        self.add_allocation("WOO-CUT", "Wages Payable - B", 1000)
        self.add_allocation("WOO-STITCH", "Wages Payable - B", 1500)
        self.add_allocation("WOO-STITCH", "Foreign Wages - B", 2000)

        add_labour_wage_costs(self.doc)

        rows = self.get_labour_rows()

        self.assertEqual(len(rows), 3)

        self.assertEqual(
            {
                (row["operation_id"], row["expense_account"])
                for row in rows
            },
            {
                ("WOO-CUT", "Wages Payable - B"),
                ("WOO-STITCH", "Wages Payable - B"),
                ("WOO-STITCH", "Foreign Wages - B"),
            },
        )

        descriptions = {row["description"] for row in rows}

        self.assertIn("Labour Wages for operation Cutting", descriptions)
        self.assertIn("Labour Wages for operation Stitching", descriptions)

    def test_converts_company_currency_to_foreign_account_currency(self):
        self.add_allocation(
            "WOO-STITCH",
            "Foreign Wages - B",
            1000,
        )

        add_labour_wage_costs(self.doc)

        wage_row = self.get_labour_rows()[0]

        self.assertEqual(wage_row["account_currency"], "USD")
        self.assertEqual(wage_row["exchange_rate"], 2)
        self.assertEqual(wage_row["amount"], 500)

        self.assertEqual(
            wage_row["amount"] * wage_row["exchange_rate"],
            1000,
        )

    def test_repeated_validation_does_not_duplicate_wage_rows(self):
        native_row = {
            "expense_account": "Operating Cost - B",
            "description": "Machine Operating Cost",
            "amount": 500,
            "has_operating_cost": 1,
            "has_labour_wage_cost": 0,
        }

        self.doc.additional_costs.append(native_row)

        self.add_allocation("WOO-CUT", "Wages Payable - B", 1000)

        add_labour_wage_costs(self.doc)
        add_labour_wage_costs(self.doc)

        self.assertEqual(len(self.doc.additional_costs), 2)
        self.assertIn(native_row, self.doc.additional_costs)
        self.assertEqual(len(self.get_labour_rows()), 1)

    def test_ignores_non_manufacture_stock_entry(self):
        self.doc.purpose = "Material Issue"

        self.add_allocation("WOO-CUT", "Wages Payable - B", 1000)

        add_labour_wage_costs(self.doc)

        self.assertEqual(self.doc.additional_costs, [])

    def test_ignores_submitted_stock_entry(self):
        self.doc.docstatus = 1

        self.add_allocation("WOO-CUT", "Wages Payable - B", 1000)

        add_labour_wage_costs(self.doc)

        self.assertEqual(self.doc.additional_costs, [])


if __name__ == "__main__":
    unittest.main()
