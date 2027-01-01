import frappe


def _get_bom_doc(bom_no):
    """Return the BOM document if it exists, is active and submitted."""
    if not bom_no:
        return None
    if not frappe.db.exists("BOM", bom_no):
        return None
    bom = frappe.get_doc("BOM", bom_no)
    if not bom.is_active or bom.docstatus != 1:
        return None
    return bom


def bom_has_sub_assemblies(bom_no):
    """Return True when the BOM contains Sub-Assemblies (direct or nested).

    Uses ERPNext's BOM tree traversal (tabBOM Item.bom_no references) rather
    than a custom explosion algorithm. Ordinary components without a child
    BOM are not counted. Missing, inactive or unsubmitted BOM references are
    not treated as Sub-Assemblies.
    """
    bom = _get_bom_doc(bom_no)
    if not bom:
        return False

    # traverse_tree() returns the root BOM plus every descendant BOM found
    # recursively via tabBOM Item.bom_no != ''.
    descendants = bom.traverse_tree() or []
    if len(descendants) <= 1:
        # Only the root BOM itself; no Sub-Assemblies.
        return False

    # Confirm at least one descendant is an active, submitted BOM (not an
    # inactive or invalid child reference).
    active_descendants = frappe.get_all(
        "BOM",
        filters={
            "name": ("in", descendants[1:]),
            "is_active": 1,
            "docstatus": 1,
        },
        pluck="name",
    )
    return bool(active_descendants)


def enable_multi_level_bom_for_work_order(doc, method=None):
    """Enable use_multi_level_bom on a Work Order whose BOM has Sub-Assemblies.

    Runs on Work Order.before_validate, before ERPNext's WorkOrder.validate()
    calls reset_use_multi_level_bom() and generates operations. Never calls
    save() and never modifies existing operations directly.

    User choice preservation:
    - New Work Order (no prior saved state): safe to auto-enable.
    - Existing Work Order whose BOM changed: the prior flag belonged to the
      old BOM, so auto-enabling for the new BOM is safe.
    - Existing Work Order with unchanged BOM: a stored 0 cannot be reliably
      distinguished from the field default, so the existing value is left
      untouched to avoid overwriting an explicit user choice.
    """
    if not doc.bom_no:
        return

    if not bom_has_sub_assemblies(doc.bom_no):
        # BOM has no Sub-Assemblies: preserve normal single-BOM behavior.
        return

    previous = doc.get_doc_before_save()

    if previous is None:
        # New Work Order: no prior user choice to preserve.
        doc.use_multi_level_bom = 1
        return

    if previous.bom_no != doc.bom_no:
        # BOM changed since last save: prior checkbox value referred to the
        # old BOM. Enable for the new BOM only when not already enabled.
        if not doc.use_multi_level_bom:
            doc.use_multi_level_bom = 1
        return

    # BOM unchanged: cannot distinguish an explicit user choice of 0 from the
    # field default. Leave the existing value untouched.


def enable_multi_level_bom_for_production_plan(doc, method=None):
    """Prepare include_exploded_items on finished-good Production Plan Items.

    Runs on Production Plan validation and before_submit (before the user
    invokes Make Work Order). Sets include_exploded_items = 1 only when:

    - the finished-good BOM contains Sub-Assemblies, and
    - no separately planned Sub-Assembly items exist in the Production Plan, and
    - the row's Disable Automatic Multi-Level BOM opt-out is not checked.

    When separately planned Sub-Assembly items exist, ERPNext's standard
    separate-manufacturing behavior is preserved and this handler does
    nothing.

    User choice preservation: an explicitly stored 0 cannot be reliably
    distinguished from the field default, so only currently falsy values are
    set when no opt-out is present; an already-enabled value is left as-is.
    """
    if doc.get("sub_assembly_items"):
        # Separately planned Sub-Assembly items exist: preserve ERPNext's
        # standard behavior (make_work_order_for_finished_goods forces
        # use_multi_level_bom = 0 in that scenario).
        return

    for row in doc.get("po_items") or []:
        if not row.bom_no:
            continue

        # Honor the user's explicit opt-out for this item.
        if row.get("disable_automatic_multi_level_bom"):
            continue

        if row.get("include_exploded_items"):
            # Already enabled (explicit user choice or prior auto-set).
            continue
        if bom_has_sub_assemblies(row.bom_no):
            row.include_exploded_items = 1
