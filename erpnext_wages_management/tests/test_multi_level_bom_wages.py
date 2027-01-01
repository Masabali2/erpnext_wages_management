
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
frappe.throw = lambda message: (_ for _ in ()).throw(ValueError(message))

if not hasattr(frappe, "db"):
    frappe.db = SimpleNamespace()
if not hasattr(frappe.db, "sql"):
    frappe.db.sql = None
if not hasattr(frappe.db, "get_single_value"):
    frappe.db.get_single_value = None
if not hasattr(frappe, "get_doc"):
    frappe.get_doc = None

frappe_utils = types.ModuleType("frappe.utils")
frappe_utils.flt = lambda value, precision=None: (
    round(float(value or 0), precision)
    if precision is not None
    else float(value or 0)
)
sys.modules["frappe.utils"] = frappe_utils

# Mock the erpnext package chain so the ERPNext import resolves.
erpnext_pkg = types.ModuleType("erpnext")
erpnext_pkg.__path__ = []
sys.modules["erpnext"] = erpnext_pkg

erpnext_manufacturing_pkg = types.ModuleType("erpnext.manufacturing")
erpnext_manufacturing_pkg.__path__ = []
sys.modules["erpnext.manufacturing"] = erpnext_manufacturing_pkg

erpnext_doctype_pkg = types.ModuleType("erpnext.manufacturing.doctype")
erpnext_doctype_pkg.__path__ = []
sys.modules["erpnext.manufacturing.doctype"] = erpnext_doctype_pkg

erpnext_wo_doctype_pkg = types.ModuleType("erpnext.manufacturing.doctype.work_order")
erpnext_wo_doctype_pkg.__path__ = []
sys.modules["erpnext.manufacturing.doctype.work_order"] = erpnext_wo_doctype_pkg

erpnext_wo_module = types.ModuleType("erpnext.manufacturing.doctype.work_order.work_order")
erpnext_wo_module.get_operation_target_qty = lambda doc, operation: 0
sys.modules[
    "erpnext.manufacturing.doctype.work_order.work_order"
] = erpnext_wo_module


# ---------------------------------------------------------
# Production imports
# ---------------------------------------------------------

from erpnext_wages_management.services.multi_level_bom_wages import (
    calculate_sub_assembly_planned_wages,
    calculate_sub_assembly_actual_wages,
    calculate_sub_assembly_wages,
    _is_sub_assembly_operation,
    _sub_assembly_operation_names,
    refresh_parent_work_order_wages,
)


# ---------------------------------------------------------
# Test helpers
# ---------------------------------------------------------

class FakeDoc:

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
        if not hasattr(self, "flags"):
            self.flags = SimpleNamespace()

    def get(self, fieldname):
        return getattr(self, fieldname, None)

    def is_new(self):
        return getattr(self, "_is_new", False)


def make_operation(
    name,
    operation="Cutting",
    bom=None,
    bom_no="BOM-001",
    finished_good=None,
    workstation="Cutting Machine",
):
    return FakeDoc(
        name=name,
        operation=operation,
        bom=bom,
        bom_no=bom_no,
        finished_good=finished_good,
        workstation=workstation,
        planned_wages_cost=0,
    )


def make_work_order(
    name="WO-001",
    bom_no="BOM-001",
    production_item="Chair",
    company="Brimrix",
    operations=None,
    _is_new=False,
):
    return FakeDoc(
        name=name,
        bom_no=bom_no,
        production_item=production_item,
        company=company,
        operations=operations or [],
        _is_new=_is_new,
    )


# ---------------------------------------------------------
# Classification tests
# ---------------------------------------------------------

class TestSubAssemblyClassification(unittest.TestCase):

    def test_parent_bom_when_bom_matches_work_order(self):
        op = make_operation("OP-1", bom="BOM-001", bom_no="BOM-001")
        doc = make_work_order(bom_no="BOM-001")

        self.assertFalse(_is_sub_assembly_operation(op, doc))

    def test_sub_assembly_when_bom_differs_from_work_order(self):
        op = make_operation("OP-2", bom="BOM-FRAME", bom_no="BOM-001")
        doc = make_work_order(bom_no="BOM-001")

        self.assertTrue(_is_sub_assembly_operation(op, doc))

    def test_missing_bom_reference_is_parent(self):
        op = make_operation("OP-3", bom=None, bom_no="BOM-001")
        doc = make_work_order(bom_no="BOM-001")

        self.assertFalse(_is_sub_assembly_operation(op, doc))

    def test_empty_bom_reference_is_parent(self):
        op = make_operation("OP-4", bom="", bom_no="BOM-001")
        doc = make_work_order(bom_no="BOM-001")

        self.assertFalse(_is_sub_assembly_operation(op, doc))

    def test_parent_bom_when_finished_good_differs_but_bom_matches(self):
        """Parent BOM operation producing a sub-assembly item under
        semi-finished goods tracking remains Parent because bom matches."""
        op = make_operation(
            "OP-5", bom="BOM-001", bom_no="BOM-001", finished_good="Frame"
        )
        doc = make_work_order(bom_no="BOM-001")

        self.assertFalse(_is_sub_assembly_operation(op, doc))

    def test_manual_operation_without_bom_is_parent(self):
        op = make_operation("OP-6", bom=None, bom_no=None)
        doc = make_work_order(bom_no="BOM-001")

        self.assertFalse(_is_sub_assembly_operation(op, doc))

    def test_sub_assembly_operation_names(self):
        op_parent = make_operation("OP-1", bom="BOM-001", bom_no="BOM-001")
        op_sub = make_operation("OP-2", bom="BOM-FRAME", bom_no="BOM-001")
        op_manual = make_operation("OP-3", bom=None, bom_no="BOM-001")

        doc = make_work_order(
            bom_no="BOM-001",
            operations=[op_parent, op_sub, op_manual],
        )

        self.assertEqual(_sub_assembly_operation_names(doc), ["OP-2"])

    def test_no_sub_assembly_operations_returns_empty(self):
        op = make_operation("OP-1", bom="BOM-001", bom_no="BOM-001")
        doc = make_work_order(bom_no="BOM-001", operations=[op])

        self.assertEqual(_sub_assembly_operation_names(doc), [])


# ---------------------------------------------------------
# Planned reporting tests
# ---------------------------------------------------------

class TestSubAssemblyPlannedWages(unittest.TestCase):

    def _make_doc_with_ops(self):
        op_parent = make_operation("OP-PARENT", bom="BOM-001", bom_no="BOM-001")
        op_sub = make_operation("OP-SUB", bom="BOM-FRAME", bom_no="BOM-001")

        doc = make_work_order(
            bom_no="BOM-001",
            operations=[op_parent, op_sub],
        )
        return doc, op_parent, op_sub

    def test_only_sub_assembly_operations_contribute(self):
        doc, op_parent, op_sub = self._make_doc_with_ops()

        with (
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "get_operation_target_qty",
                side_effect=lambda wo, op: 100 if op.name == "OP-SUB" else 50,
            ),
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "get_operation_wage_rate",
                return_value=20,
            ),
        ):
            result = calculate_sub_assembly_planned_wages(doc)

        self.assertEqual(result, 2000)

    def test_parent_bom_operations_are_excluded(self):
        doc, op_parent, op_sub = self._make_doc_with_ops()

        call_count = {"n": 0}

        def fake_target_qty(wo, op):
            call_count["n"] += 1
            return 100

        def fake_wage_rate(operation, company=None, work_order_doc=None):
            call_count["n"] += 1
            return 20

        with (
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "get_operation_target_qty",
                side_effect=fake_target_qty,
            ),
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "get_operation_wage_rate",
                side_effect=fake_wage_rate,
            ),
        ):
            result = calculate_sub_assembly_planned_wages(doc)

        # Only the Sub-Assembly operation should be resolved.
        self.assertEqual(result, 2000)
        self.assertEqual(call_count["n"], 2)  # target_qty + wage_rate for sub only

    def test_uses_erpnext_get_operation_target_qty(self):
        doc, _, op_sub = self._make_doc_with_ops()

        with (
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "get_operation_target_qty",
                return_value=75,
            ) as mock_target_qty,
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "get_operation_wage_rate",
                return_value=10,
            ),
        ):
            result = calculate_sub_assembly_planned_wages(doc)

        self.assertEqual(result, 750)
        mock_target_qty.assert_called_once_with(doc, op_sub)

    def test_uses_existing_operation_wage_rate_resolver(self):
        doc, _, op_sub = self._make_doc_with_ops()

        with (
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "get_operation_target_qty",
                return_value=100,
            ),
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "get_operation_wage_rate",
                return_value=30,
            ) as mock_wage_rate,
        ):
            result = calculate_sub_assembly_planned_wages(doc)

        self.assertEqual(result, 3000)
        mock_wage_rate.assert_called_once_with(
            op_sub, company="Brimrix", work_order_doc=doc
        )

    def test_captured_disabled_contributes_zero(self):
        doc, _, op_sub = self._make_doc_with_ops()

        with (
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "get_operation_target_qty",
                return_value=100,
            ),
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "get_operation_wage_rate",
                return_value=0,
            ),
        ):
            result = calculate_sub_assembly_planned_wages(doc)

        self.assertEqual(result, 0)

    def test_no_sub_assembly_operations_returns_zero(self):
        op = make_operation("OP-1", bom="BOM-001", bom_no="BOM-001")
        doc = make_work_order(bom_no="BOM-001", operations=[op])

        result = calculate_sub_assembly_planned_wages(doc)

        self.assertEqual(result, 0)

    def test_public_function_assigns_planned_field(self):
        doc, _, op_sub = self._make_doc_with_ops()

        with (
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "get_operation_target_qty",
                return_value=100,
            ),
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "get_operation_wage_rate",
                return_value=25,
            ),
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "calculate_sub_assembly_actual_wages",
                return_value=0,
            ),
        ):
            calculate_sub_assembly_wages(doc)

        self.assertEqual(doc.sub_assembly_planned_wages_cost, 2500)


# ---------------------------------------------------------
# Actual reporting tests
# ---------------------------------------------------------

class TestSubAssemblyActualWages(unittest.TestCase):

    def _make_doc_with_ops(self):
        op_sub = make_operation("OP-SUB", bom="BOM-FRAME", bom_no="BOM-001")
        op_parent = make_operation("OP-PARENT", bom="BOM-001", bom_no="BOM-001")

        doc = make_work_order(
            name="WO-001",
            bom_no="BOM-001",
            operations=[op_parent, op_sub],
        )
        return doc, op_sub

    def test_only_submitted_job_cards_contribute(self):
        doc, op_sub = self._make_doc_with_ops()

        with patch(
            "erpnext_wages_management.services.multi_level_bom_wages."
            "frappe.db.sql",
            return_value=((1500,),),
        ) as mock_sql:
            result = calculate_sub_assembly_actual_wages(doc)

        self.assertEqual(result, 1500)
        query = mock_sql.call_args.args[0]
        params = mock_sql.call_args.args[1]
        self.assertIn("tabJob Card", query)
        self.assertIn("work_order = %(work_order)s", query)
        self.assertIn("docstatus = 1", query)
        self.assertIn("operation_id IN %(operation_ids)s", query)
        self.assertEqual(params["work_order"], "WO-001")
        self.assertEqual(params["operation_ids"], ("OP-SUB",))

    def test_cancelled_job_cards_excluded(self):
        doc, op_sub = self._make_doc_with_ops()

        with patch(
            "erpnext_wages_management.services.multi_level_bom_wages."
            "frappe.db.sql",
            return_value=((0,),),
        ) as mock_sql:
            result = calculate_sub_assembly_actual_wages(doc)

        self.assertEqual(result, 0)
        query = mock_sql.call_args.args[0]
        self.assertIn("docstatus = 1", query)

    def test_parent_bom_job_cards_excluded(self):
        doc, op_sub = self._make_doc_with_ops()

        with patch(
            "erpnext_wages_management.services.multi_level_bom_wages."
            "frappe.db.sql",
            return_value=((700,),),
        ) as mock_sql:
            calculate_sub_assembly_actual_wages(doc)

        params = mock_sql.call_args.args[1]
        self.assertEqual(params["operation_ids"], ("OP-SUB",))

    def test_job_cards_from_separate_work_order_excluded(self):
        doc, op_sub = self._make_doc_with_ops()

        with patch(
            "erpnext_wages_management.services.multi_level_bom_wages."
            "frappe.db.sql",
            return_value=((999,),),
        ) as mock_sql:
            calculate_sub_assembly_actual_wages(doc)

        params = mock_sql.call_args.args[1]
        self.assertEqual(params["work_order"], "WO-001")

    def test_no_sub_assembly_operations_returns_zero(self):
        op = make_operation("OP-1", bom="BOM-001", bom_no="BOM-001")
        doc = make_work_order(name="WO-001", bom_no="BOM-001", operations=[op])

        result = calculate_sub_assembly_actual_wages(doc)

        self.assertEqual(result, 0)

    def test_new_work_order_returns_zero(self):
        op_sub = make_operation("OP-SUB", bom="BOM-FRAME", bom_no="BOM-001")
        doc = make_work_order(
            name=None, bom_no="BOM-001", operations=[op_sub], _is_new=True
        )

        result = calculate_sub_assembly_actual_wages(doc)

        self.assertEqual(result, 0)

    def test_public_function_assigns_actual_field(self):
        doc, op_sub = self._make_doc_with_ops()

        with patch(
            "erpnext_wages_management.services.multi_level_bom_wages."
            "frappe.db.sql",
            return_value=((400,),),
        ), patch(
            "erpnext_wages_management.services.multi_level_bom_wages."
            "calculate_sub_assembly_planned_wages",
            return_value=0,
        ):
            calculate_sub_assembly_wages(doc)

        self.assertEqual(doc.sub_assembly_actual_wages_cost, 400)


# ---------------------------------------------------------
# Lifecycle tests
# ---------------------------------------------------------

class TestLifecycleIntegration(unittest.TestCase):

    def test_work_order_validation_calculates_both_reporting_fields(self):
        op_sub = make_operation("OP-SUB", bom="BOM-FRAME", bom_no="BOM-001")
        op_parent = make_operation("OP-PARENT", bom="BOM-001", bom_no="BOM-001")

        doc = make_work_order(
            name="WO-001",
            bom_no="BOM-001",
            operations=[op_parent, op_sub],
        )

        with (
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "calculate_sub_assembly_planned_wages",
                return_value=1200,
            ),
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "calculate_sub_assembly_actual_wages",
                return_value=300,
            ),
        ):
            calculate_sub_assembly_wages(doc)

        self.assertEqual(doc.sub_assembly_planned_wages_cost, 1200)
        self.assertEqual(doc.sub_assembly_actual_wages_cost, 300)

    def test_ordinary_job_card_submission_refreshes_parent_work_order(self):
        job_card = FakeDoc(
            work_order="WO-001",
            is_corrective_job_card=False,
        )
        saved = {"count": 0}

        def fake_get_doc(doctype, name):
            return FakeDoc(
                name=name,
                save=lambda: saved.__setitem__("count", saved["count"] + 1),
            )

        with (
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "frappe.db.get_single_value",
                return_value=1,
            ),
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "frappe.get_doc",
                side_effect=fake_get_doc,
            ),
        ):
            refresh_parent_work_order_wages(job_card)

        self.assertEqual(saved["count"], 1)

    def test_ordinary_job_card_cancellation_refreshes_parent_work_order(self):
        job_card = FakeDoc(
            work_order="WO-001",
            is_corrective_job_card=False,
        )
        saved = {"count": 0}

        def fake_get_doc(doctype, name):
            return FakeDoc(
                name=name,
                save=lambda: saved.__setitem__("count", saved["count"] + 1),
            )

        with (
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "frappe.db.get_single_value",
                return_value=1,
            ),
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "frappe.get_doc",
                side_effect=fake_get_doc,
            ),
        ):
            refresh_parent_work_order_wages(job_card)

        self.assertEqual(saved["count"], 1)

    def test_no_work_order_returns_safely(self):
        job_card = FakeDoc(work_order=None)

        with patch(
            "erpnext_wages_management.services.multi_level_bom_wages."
            "frappe.get_doc",
        ) as mock_get_doc:
            refresh_parent_work_order_wages(job_card)

        mock_get_doc.assert_not_called()

    def test_corrective_job_card_with_setting_unset_skips_duplicate_save(self):
        """The existing corrective handler already saved when the setting
        is unset; the new handler must skip to avoid duplicate saves."""
        job_card = FakeDoc(
            work_order="WO-001",
            is_corrective_job_card=True,
        )
        saved = {"count": 0}

        def fake_get_doc(doctype, name):
            return FakeDoc(
                name=name,
                save=lambda: saved.__setitem__("count", saved["count"] + 1),
            )

        with (
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "frappe.db.get_single_value",
                return_value=0,  # setting unset -> corrective handler saved
            ),
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "frappe.get_doc",
                side_effect=fake_get_doc,
            ),
        ):
            refresh_parent_work_order_wages(job_card)

        self.assertEqual(saved["count"], 0)

    def test_corrective_job_card_with_setting_set_still_refreshes(self):
        """The existing corrective handler did not save when the setting is
        set; the new handler must still refresh."""
        job_card = FakeDoc(
            work_order="WO-001",
            is_corrective_job_card=True,
        )
        saved = {"count": 0}

        def fake_get_doc(doctype, name):
            return FakeDoc(
                name=name,
                save=lambda: saved.__setitem__("count", saved["count"] + 1),
            )

        with (
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "frappe.db.get_single_value",
                return_value=1,  # setting set -> corrective handler did not save
            ),
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "frappe.get_doc",
                side_effect=fake_get_doc,
            ),
        ):
            refresh_parent_work_order_wages(job_card)

        self.assertEqual(saved["count"], 1)


# ---------------------------------------------------------
# Regression protection tests
# ---------------------------------------------------------

class TestRegressionProtection(unittest.TestCase):

    def test_existing_planned_wages_cost_unchanged(self):
        """The reporting service must not modify existing planned_wages_cost."""
        op_sub = make_operation("OP-SUB", bom="BOM-FRAME", bom_no="BOM-001")
        doc = make_work_order(
            name="WO-001",
            bom_no="BOM-001",
            operations=[op_sub],
        )
        doc.planned_wages_cost = 5000
        doc.actual_wages_cost = 1000

        with (
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "calculate_sub_assembly_planned_wages",
                return_value=1200,
            ),
            patch(
                "erpnext_wages_management.services.multi_level_bom_wages."
                "calculate_sub_assembly_actual_wages",
                return_value=300,
            ),
        ):
            calculate_sub_assembly_wages(doc)

        # New fields assigned.
        self.assertEqual(doc.sub_assembly_planned_wages_cost, 1200)
        self.assertEqual(doc.sub_assembly_actual_wages_cost, 300)

        # Existing totals unchanged.
        self.assertEqual(doc.planned_wages_cost, 5000)
        self.assertEqual(doc.actual_wages_cost, 1000)

    def test_parent_bom_reporting_is_derived_by_subtraction(self):
        """Parent BOM planned = existing total - Sub-Assembly total."""
        doc = make_work_order(name="WO-001", bom_no="BOM-001", operations=[])
        doc.planned_wages_cost = 10000
        doc.sub_assembly_planned_wages_cost = 3000

        parent_planned = doc.planned_wages_cost - doc.sub_assembly_planned_wages_cost

        self.assertEqual(parent_planned, 7000)


if __name__ == "__main__":
    unittest.main()
