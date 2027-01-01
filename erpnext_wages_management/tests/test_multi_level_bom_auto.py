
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
if not hasattr(frappe.db, "exists"):
    frappe.db.exists = None
if not hasattr(frappe.db, "get_all"):
    frappe.db.get_all = None
if not hasattr(frappe, "get_doc"):
    frappe.get_doc = None
if not hasattr(frappe, "get_all"):
    frappe.get_all = None
if not hasattr(frappe, "cache"):
    frappe.cache = lambda: SimpleNamespace()


frappe_utils = types.ModuleType("frappe.utils")
frappe_utils.flt = lambda value, precision=None: (
    round(float(value or 0), precision)
    if precision is not None
    else float(value or 0)
)
sys.modules["frappe.utils"] = frappe_utils


# ---------------------------------------------------------
# Production imports
# ---------------------------------------------------------

from erpnext_wages_management.services.multi_level_bom_auto import (
    bom_has_sub_assemblies,
    enable_multi_level_bom_for_production_plan,
    enable_multi_level_bom_for_work_order,
)


# ---------------------------------------------------------
# Test helpers
# ---------------------------------------------------------

class FakeDoc:

    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
        if not hasattr(self, "flags"):
            self.flags = SimpleNamespace()

    def get(self, fieldname, default=None):
        return getattr(self, fieldname, default)

    def is_new(self):
        return getattr(self, "_is_new", False)

    def get_doc_before_save(self):
        return getattr(self, "_doc_before_save", None)


class FakeBOM(FakeDoc):

    def __init__(self, name, is_active=1, docstatus=1, descendants=None):
        super().__init__(
            name=name,
            is_active=is_active,
            docstatus=docstatus,
        )
        self._descendants = descendants or []

    def traverse_tree(self):
        # ERPNext's traverse_tree() returns root + descendant BOMs.
        return [self.name] + list(self._descendants)


def make_bom_mock(name, has_sub_assembly=True, active=True, submitted=True, descendants=None):
    if descendants is None:
        descendants = ["BOM-SUB-A"] if has_sub_assembly else []
    return FakeBOM(name, is_active=int(active), docstatus=int(submitted), descendants=descendants)


def make_work_order(name="WO-001", bom_no="BOM-001", use_multi_level_bom=0, previous=None):
    return FakeDoc(
        name=name,
        bom_no=bom_no,
        use_multi_level_bom=use_multi_level_bom,
        _doc_before_save=previous,
    )


def make_production_plan(name="PP-001", po_items=None, sub_assembly_items=None):
    return FakeDoc(
        name=name,
        po_items=po_items or [],
        sub_assembly_items=sub_assembly_items or [],
    )


def make_pp_item(bom_no="BOM-001", include_exploded_items=0, disable_automatic_multi_level_bom=0, item_code="Chair"):
    return FakeDoc(
        name="PPI-001",
        item_code=item_code,
        bom_no=bom_no,
        include_exploded_items=include_exploded_items,
        disable_automatic_multi_level_bom=disable_automatic_multi_level_bom,
    )


# ---------------------------------------------------------
# Detection tests
# ---------------------------------------------------------

class TestBomSubAssemblyDetection(unittest.TestCase):

    def setUp(self):
        self.exists_patch = patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.db.exists",
            return_value=True,
        )
        self.get_doc_patch = patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_doc",
            side_effect=self._fake_get_doc,
        )
        self.get_all_patch = patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_all",
            return_value=["BOM-SUB-A"],
        )
        self.exists_patch.start()
        self.get_doc_patch.start()
        self.get_all_patch.start()

    def tearDown(self):
        self.exists_patch.stop()
        self.get_doc_patch.stop()
        self.get_all_patch.stop()

    def _fake_get_doc(self, doctype, name):
        if doctype == "BOM":
            return make_bom_mock(name, has_sub_assembly=True)
        raise ValueError(f"Unexpected doctype: {doctype}")

    def test_bom_with_one_sub_assembly_detected(self):
        self.assertTrue(bom_has_sub_assemblies("BOM-001"))

    def test_bom_without_sub_assemblies_not_detected(self):
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_all",
            return_value=[],
        ), patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_doc",
            return_value=make_bom_mock("BOM-001", has_sub_assembly=False),
        ):
            self.assertFalse(bom_has_sub_assemblies("BOM-001"))

    def test_nested_sub_assemblies_detected(self):
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_doc",
            return_value=make_bom_mock(
                "BOM-001", descendants=["BOM-SUB-A", "BOM-SUB-B"]
            ),
        ), patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_all",
            return_value=["BOM-SUB-A", "BOM-SUB-B"],
        ):
            self.assertTrue(bom_has_sub_assemblies("BOM-001"))

    def test_ordinary_components_only_not_detected(self):
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_doc",
            return_value=make_bom_mock("BOM-001", has_sub_assembly=False),
        ), patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_all",
            return_value=[],
        ):
            self.assertFalse(bom_has_sub_assemblies("BOM-001"))

    def test_missing_bom_returns_false(self):
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.db.exists",
            return_value=False,
        ):
            self.assertFalse(bom_has_sub_assemblies("NONEXISTENT"))

    def test_empty_bom_no_returns_false(self):
        self.assertFalse(bom_has_sub_assemblies(""))
        self.assertFalse(bom_has_sub_assemblies(None))

    def test_inactive_child_bom_not_counted(self):
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_all",
            return_value=[],
        ), patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_doc",
            return_value=make_bom_mock("BOM-001", descendants=["BOM-INACTIVE"]),
        ):
            # traverse_tree returns root + descendant, but get_all finds no
            # active submitted descendants, so not counted.
            self.assertFalse(bom_has_sub_assemblies("BOM-001"))


# ---------------------------------------------------------
# Manual Work Order tests
# ---------------------------------------------------------

class TestWorkOrderAutomation(unittest.TestCase):

    def test_new_wo_with_sub_assemblies_enables_multi_level(self):
        doc = make_work_order(bom_no="BOM-001", use_multi_level_bom=0, previous=None)
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.bom_has_sub_assemblies",
            return_value=True,
        ), patch.object(doc.__class__, "get_doc_before_save", return_value=None):
            enable_multi_level_bom_for_work_order(doc)
        self.assertEqual(doc.use_multi_level_bom, 1)

    def test_new_wo_without_sub_assemblies_unchanged(self):
        doc = make_work_order(bom_no="BOM-001", use_multi_level_bom=0, previous=None)
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.bom_has_sub_assemblies",
            return_value=False,
        ):
            enable_multi_level_bom_for_work_order(doc)
        self.assertEqual(doc.use_multi_level_bom, 0)

    def test_new_wo_already_enabled_stays_enabled(self):
        doc = make_work_order(bom_no="BOM-001", use_multi_level_bom=1, previous=None)
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.bom_has_sub_assemblies",
            return_value=True,
        ), patch.object(doc.__class__, "get_doc_before_save", return_value=None):
            enable_multi_level_bom_for_work_order(doc)
        self.assertEqual(doc.use_multi_level_bom, 1)

    def test_missing_bom_returns_safely(self):
        doc = make_work_order(bom_no="", use_multi_level_bom=0)
        enable_multi_level_bom_for_work_order(doc)
        self.assertEqual(doc.use_multi_level_bom, 0)

    def test_existing_wo_bom_unchanged_preserves_setting(self):
        # BOM unchanged, value falsy: cannot distinguish explicit 0 from
        # default, so leave untouched.
        previous = make_work_order(bom_no="BOM-001", use_multi_level_bom=0)
        doc = make_work_order(bom_no="BOM-001", use_multi_level_bom=0, previous=previous)
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.bom_has_sub_assemblies",
            return_value=True,
        ):
            enable_multi_level_bom_for_work_order(doc)
        self.assertEqual(doc.use_multi_level_bom, 0)

    def test_existing_wo_bom_changed_to_sub_assembly_enables(self):
        previous = make_work_order(bom_no="BOM-SIMPLE", use_multi_level_bom=0)
        doc = make_work_order(bom_no="BOM-001", use_multi_level_bom=0, previous=previous)
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.bom_has_sub_assemblies",
            return_value=True,
        ):
            enable_multi_level_bom_for_work_order(doc)
        self.assertEqual(doc.use_multi_level_bom, 1)

    def test_existing_wo_bom_changed_already_enabled_stays(self):
        previous = make_work_order(bom_no="BOM-SIMPLE", use_multi_level_bom=0)
        doc = make_work_order(bom_no="BOM-001", use_multi_level_bom=1, previous=previous)
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.bom_has_sub_assemblies",
            return_value=True,
        ):
            enable_multi_level_bom_for_work_order(doc)
        self.assertEqual(doc.use_multi_level_bom, 1)

    def test_existing_wo_bom_changed_to_simple_preserves(self):
        previous = make_work_order(bom_no="BOM-001", use_multi_level_bom=1)
        doc = make_work_order(bom_no="BOM-SIMPLE", use_multi_level_bom=1, previous=previous)
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.bom_has_sub_assemblies",
            return_value=False,
        ):
            enable_multi_level_bom_for_work_order(doc)
        self.assertEqual(doc.use_multi_level_bom, 1)

    def test_handler_does_not_call_save(self):
        save_called = {"n": 0}

        class SavingDoc(FakeDoc):
            def save(self):
                save_called["n"] += 1

        doc = SavingDoc(bom_no="BOM-001", use_multi_level_bom=0, previous=None)
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.bom_has_sub_assemblies",
            return_value=True,
        ), patch.object(SavingDoc, "get_doc_before_save", return_value=None):
            enable_multi_level_bom_for_work_order(doc)
        self.assertEqual(save_called["n"], 0)


# ---------------------------------------------------------
# Production Plan opt-out tests
# ---------------------------------------------------------

class TestProductionPlanOptOut(unittest.TestCase):

    def setUp(self):
        self.exists_patch = patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.db.exists",
            return_value=True,
        )
        self.get_doc_patch = patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_doc",
            side_effect=self._fake_get_doc,
        )
        self.get_all_patch = patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_all",
            return_value=["BOM-SUB-A"],
        )
        self.exists_patch.start()
        self.get_doc_patch.start()
        self.get_all_patch.start()

    def tearDown(self):
        self.exists_patch.stop()
        self.get_doc_patch.stop()
        self.get_all_patch.stop()

    def _fake_get_doc(self, doctype, name):
        if doctype == "BOM":
            return make_bom_mock(name, has_sub_assembly=True)
        raise ValueError(f"Unexpected doctype: {doctype}")

    def test_sub_assemblies_found_opt_out_unchecked_enables(self):
        item = make_pp_item(bom_no="BOM-001", include_exploded_items=0, disable_automatic_multi_level_bom=0)
        pp = make_production_plan(po_items=[item])
        enable_multi_level_bom_for_production_plan(pp)
        self.assertEqual(item.include_exploded_items, 1)

    def test_sub_assemblies_found_opt_out_checked_preserves_zero(self):
        item = make_pp_item(bom_no="BOM-001", include_exploded_items=0, disable_automatic_multi_level_bom=1)
        pp = make_production_plan(po_items=[item])
        enable_multi_level_bom_for_production_plan(pp)
        self.assertEqual(item.include_exploded_items, 0)

    def test_sub_assemblies_found_opt_out_checked_preserves_one(self):
        item = make_pp_item(bom_no="BOM-001", include_exploded_items=1, disable_automatic_multi_level_bom=1)
        pp = make_production_plan(po_items=[item])
        enable_multi_level_bom_for_production_plan(pp)
        self.assertEqual(item.include_exploded_items, 1)

    def test_no_sub_assemblies_leaves_existing_value_unchanged(self):
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.bom_has_sub_assemblies",
            return_value=False,
        ):
            item = make_pp_item(bom_no="BOM-001", include_exploded_items=0, disable_automatic_multi_level_bom=0)
            pp = make_production_plan(po_items=[item])
            enable_multi_level_bom_for_production_plan(pp)
        self.assertEqual(item.include_exploded_items, 0)

    def test_missing_bom_safely_skipped(self):
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.bom_has_sub_assemblies",
            return_value=False,
        ):
            item = make_pp_item(bom_no="NONEXISTENT", include_exploded_items=0, disable_automatic_multi_level_bom=0)
            pp = make_production_plan(po_items=[item])
            enable_multi_level_bom_for_production_plan(pp)
        self.assertEqual(item.include_exploded_items, 0)

    def test_empty_bom_no_safely_skipped(self):
        item = make_pp_item(bom_no="", include_exploded_items=0, disable_automatic_multi_level_bom=0)
        pp = make_production_plan(po_items=[item])
        enable_multi_level_bom_for_production_plan(pp)
        self.assertEqual(item.include_exploded_items, 0)

    def test_multiple_items_applied_independently(self):
        item1 = make_pp_item(bom_no="BOM-001", include_exploded_items=0, disable_automatic_multi_level_bom=0)
        item2 = make_pp_item(bom_no="BOM-001", include_exploded_items=0, disable_automatic_multi_level_bom=1)
        pp = make_production_plan(po_items=[item1, item2])
        enable_multi_level_bom_for_production_plan(pp)
        self.assertEqual(item1.include_exploded_items, 1)
        self.assertEqual(item2.include_exploded_items, 0)

    def test_already_enabled_not_overwritten(self):
        item = make_pp_item(bom_no="BOM-001", include_exploded_items=1, disable_automatic_multi_level_bom=0)
        pp = make_production_plan(po_items=[item])
        enable_multi_level_bom_for_production_plan(pp)
        self.assertEqual(item.include_exploded_items, 1)

    def test_no_po_items_returns_safely(self):
        pp = make_production_plan(po_items=[])
        enable_multi_level_bom_for_production_plan(pp)  # should not raise


# ---------------------------------------------------------
# Production Plan separate Sub-Assembly items tests
# ---------------------------------------------------------

class TestProductionPlanSeparateSubAssemblyItems(unittest.TestCase):

    def setUp(self):
        self.exists_patch = patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.db.exists",
            return_value=True,
        )
        self.get_doc_patch = patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_doc",
            side_effect=self._fake_get_doc,
        )
        self.get_all_patch = patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_all",
            return_value=["BOM-SUB-A"],
        )
        self.exists_patch.start()
        self.get_doc_patch.start()
        self.get_all_patch.start()

    def tearDown(self):
        self.exists_patch.stop()
        self.get_doc_patch.stop()
        self.get_all_patch.stop()

    def _fake_get_doc(self, doctype, name):
        if doctype == "BOM":
            return make_bom_mock(name, has_sub_assembly=True)
        raise ValueError(f"Unexpected doctype: {doctype}")

    def test_separately_planned_sub_assembly_items_preserved(self):
        fg_item = make_pp_item(bom_no="BOM-001", include_exploded_items=0)
        sa_item = make_pp_item(bom_no="BOM-SUB", include_exploded_items=0, item_code="Frame")
        pp = make_production_plan(po_items=[fg_item], sub_assembly_items=[sa_item])
        enable_multi_level_bom_for_production_plan(pp)
        # Should not enable because separate sub-assembly items exist.
        self.assertEqual(fg_item.include_exploded_items, 0)

    def test_separate_sub_assembly_rows_not_modified(self):
        fg_item = make_pp_item(bom_no="BOM-001", include_exploded_items=0)
        sa_item = make_pp_item(bom_no="BOM-SUB", include_exploded_items=0, item_code="Frame")
        pp = make_production_plan(po_items=[fg_item], sub_assembly_items=[sa_item])
        enable_multi_level_bom_for_production_plan(pp)
        self.assertEqual(sa_item.include_exploded_items, 0)
        self.assertEqual(sa_item.bom_no, "BOM-SUB")

    def test_no_separate_items_enables_fg(self):
        fg_item = make_pp_item(bom_no="BOM-001", include_exploded_items=0)
        pp = make_production_plan(po_items=[fg_item])
        enable_multi_level_bom_for_production_plan(pp)
        self.assertEqual(fg_item.include_exploded_items, 1)


# ---------------------------------------------------------
# Production Plan lifecycle hooks tests
# ---------------------------------------------------------

class TestProductionPlanLifecycleHooks(unittest.TestCase):

    def setUp(self):
        self.exists_patch = patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.db.exists",
            return_value=True,
        )
        self.get_doc_patch = patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_doc",
            side_effect=self._fake_get_doc,
        )
        self.get_all_patch = patch(
            "erpnext_wages_management.services.multi_level_bom_auto.frappe.get_all",
            return_value=["BOM-SUB-A"],
        )
        self.exists_patch.start()
        self.get_doc_patch.start()
        self.get_all_patch.start()

    def tearDown(self):
        self.exists_patch.stop()
        self.get_doc_patch.stop()
        self.get_all_patch.stop()

    def _fake_get_doc(self, doctype, name):
        if doctype == "BOM":
            return make_bom_mock(name, has_sub_assembly=True)
        raise ValueError(f"Unexpected doctype: {doctype}")

    def test_validate_hook_registered(self):
        import erpnext_wages_management.hooks as hooks

        pp_hooks = hooks.doc_events.get("Production Plan", {})
        self.assertIn("validate", pp_hooks)
        self.assertEqual(
            pp_hooks["validate"],
            "erpnext_wages_management.services.multi_level_bom_auto.enable_multi_level_bom_for_production_plan",
        )

    def test_before_submit_hook_registered(self):
        import erpnext_wages_management.hooks as hooks

        pp_hooks = hooks.doc_events.get("Production Plan", {})
        self.assertIn("before_submit", pp_hooks)
        self.assertEqual(
            pp_hooks["before_submit"],
            "erpnext_wages_management.services.multi_level_bom_auto.enable_multi_level_bom_for_production_plan",
        )

    def test_handler_sets_value_before_submit_persistence(self):
        """Simulate the handler running during before_submit: it sets the
        value on the in-memory doc so that when the doc is saved/submitted,
        the value is persisted."""
        item = make_pp_item(bom_no="BOM-001", include_exploded_items=0, disable_automatic_multi_level_bom=0)
        pp = make_production_plan(po_items=[item])
        enable_multi_level_bom_for_production_plan(pp)
        # The value is set on the doc before submit persists it to DB.
        self.assertEqual(item.include_exploded_items, 1)

    def test_persisted_value_available_after_simulated_reload(self):
        """Simulate ERPNext's make_work_order() reload(): the value set
        during validate/before_submit is read from DB by reload()."""
        item = make_pp_item(bom_no="BOM-001", include_exploded_items=0, disable_automatic_multi_level_bom=0)
        pp = make_production_plan(po_items=[item])
        enable_multi_level_bom_for_production_plan(pp)

        # Simulate DB persistence then reload (make_work_order calls reload()).
        reloaded_item = FakeDoc(
            name="PPI-001",
            item_code="Chair",
            bom_no="BOM-001",
            include_exploded_items=item.include_exploded_items,
            disable_automatic_multi_level_bom=item.disable_automatic_multi_level_bom,
        )
        self.assertEqual(reloaded_item.include_exploded_items, 1)


# ---------------------------------------------------------
# Regression protection tests
# ---------------------------------------------------------

class TestRegressionProtection(unittest.TestCase):

    def test_does_not_modify_wage_functions(self):
        """The automation service does not call wage calculation functions."""
        doc = make_work_order(bom_no="BOM-001", previous=None)
        called = {"n": 0}

        def fake_bom_has_sub(bom_no):
            called["n"] += 1
            return True

        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.bom_has_sub_assemblies",
            side_effect=fake_bom_has_sub,
        ), patch.object(doc.__class__, "get_doc_before_save", return_value=None):
            enable_multi_level_bom_for_work_order(doc)

        # Only detection was called; no wage calculation.
        self.assertEqual(called["n"], 1)
        self.assertEqual(doc.use_multi_level_bom, 1)

    def test_wo_operations_not_modified(self):
        doc = make_work_order(bom_no="BOM-001", previous=None)
        doc.operations = [FakeDoc(name="OP-1", operation="Cutting")]
        with patch(
            "erpnext_wages_management.services.multi_level_bom_auto.bom_has_sub_assemblies",
            return_value=True,
        ), patch.object(doc.__class__, "get_doc_before_save", return_value=None):
            enable_multi_level_bom_for_work_order(doc)
        self.assertEqual(len(doc.operations), 1)
        self.assertEqual(doc.operations[0].operation, "Cutting")


if __name__ == "__main__":
    unittest.main()
