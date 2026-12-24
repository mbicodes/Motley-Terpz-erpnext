app_name = "cannabis_management"
app_title = "Cannabis Management"
app_publisher = "alltechvirtual.com"
app_description = "Comprehensive ERPNext module for cannabis cultivation, inventory, compliance, and seed-to-sale management."
app_email = "mbi@alltechvirtual.com"
app_license = "mit"

csrf_exempt = [
    "/api/method/cannabis_management.api.slack_inventory.handle_inventory_command"
]

web_include_js = ["/assets/cannabis_management/js/login_location.js?v=5"]

app_include_js = [
    "/assets/cannabis_management/js/desk_health.js?v=3",
    "/assets/cannabis_management/js/motley_glass_auto.js?v=15",
    "/assets/cannabis_management/js/stock_balance_custom.js",
    "/assets/cannabis_management/js/payment_calendar.js",
    "/assets/cannabis_management/js/sidebar_nav.js",
    "/assets/cannabis_management/js/financial_statements_child_accounts_link.js?v=2",
    "/assets/cannabis_management/js/pnl_gl_export.js",
    "/assets/cannabis_management/js/company_filter.js",
    "/assets/cannabis_management/js/cash_tracking_actions.js",
    "/assets/cannabis_management/js/data_export_presets.js?v=2",
    "/assets/cannabis_management/js/connection_tool_menu.js?v=1",
    # Renders My Dashboard and adds the pin button to every desk page.
    "/assets/cannabis_management/js/my_dashboard.js?v=9",
    "/assets/cannabis_management/js/login_location.js?v=5",
    "/assets/cannabis_management/js/idle_logout.js?v=2",
    "/assets/cannabis_management/js/about_branding.js?v=2",
    "/assets/cannabis_management/js/mlt_scene.js?v=2",
    "/assets/cannabis_management/js/mlt_greeting.js?v=2",
    # Duplicate keeps the source's dates and remarks on transactions.
    "/assets/cannabis_management/js/duplicate_keep_dates.js?v=1",
]

update_website_context = ["cannabis_management.branding.welcome.add_welcome_splash"]

app_include_css = [
    "/assets/cannabis_management/css/payment_calendar.css",
    # Motley Glass: the Sales Operation Board look on every Desk page (bump ?v= after edits: /assets is cached a year)
    "/assets/cannabis_management/css/motley_glass.css?v=9",
    "/assets/cannabis_management/css/motley_glass_auto.css?v=18",
]
doctype_js = {
    "Cash Ledger Entry": "cash_management/doctype/cash_ledger_entry/cash_ledger_entry.js",
    "Expense Tracker Entry": "cash_management/doctype/expense_tracker_entry/expense_tracker_entry.js",
    "Stock Entry": "public/js/stock_entry.js",
    "Purchase Order": "public/js/purchase_order.js",
    "Purchase Receipt": "public/js/purchase_receipt.js",
    "Purchase Invoice": "public/js/purchase_invoice.js",
    "Delivery Note": "public/js/delivery_note.js",
    "Sales Invoice": ["public/js/sales_invoice.js", "public/js/sales_team_button.js"],
    "Sales Order": ["public/js/sales_order.js", "public/js/credit_and_ar/sales_order_credit.js", "public/js/sales_team_button.js"],
    "Payment Entry": [
        "public/js/credit_and_ar/payment_entry_credit.js",
        "public/js/cash_tracking_post.js",
    ],
    "Journal Entry": "public/js/cash_tracking_post.js",
    "Customer": "public/js/credit_and_ar/customer_credit.js",
    "Material Request": "public/js/material_request.js",
    "Item Group": "public/js/item_group_custom.js",
    "Job Card": "public/js/job_card.js",
    "Quotation": "public/js/quotation.js",
    "Warehouse": "public/js/warehouse.js",
    "Bank 7008 Tracking": "public/js/bank_tracking.js",
    "Bank 1115 Tracking": "public/js/bank_tracking.js",
    "Bank 0521 Tracking": "public/js/bank_tracking.js",
    "Bank 6502 Tracking": "public/js/bank_tracking.js",
    "Inter Bank Transaction": "public/js/bank_tracking.js",
}
doctype_list_js = {
    "Sales Invoice": "public/js/sales_invoice_list.js",
    "Sales Order": "public/js/sales_order_list.js",
    "Material Request": "public/js/material_request_list.js",
    "Bank 7008 Tracking": "public/js/bank_tracking_list.js",
    "Bank 1115 Tracking": "public/js/bank_tracking_list.js",
    "Bank 0521 Tracking": "public/js/bank_tracking_list.js",
    "Bank 6502 Tracking": "public/js/bank_tracking_list.js",
    "Inter Bank Transaction": "public/js/bank_tracking_list.js",
}

jinja = {
	"methods": [
		"cannabis_management.api.manufacturing_process.run_production_log",
		"cannabis_management.mt_dispatch.fulfillment_board.lab_pull_sheet",
	],
}

boot_session = [
    "cannabis_management.wash_plan_install.boot_session",
    "cannabis_management.press_plan_install.boot_session",
    "cannabis_management.glass.boot_session",
    "cannabis_management.idle_logout.boot_session",
]

before_migrate = ["cannabis_management.compat.install_frappe_shims"]

after_migrate = [
    "cannabis_management.idle_logout.install",
    "cannabis_management.cannabis_management.page.commission_dashboard.commission_dashboard.install",
    "cannabis_management.api.quotation_builder.install",
    "cannabis_management.crm_bridge.install",
    "cannabis_management.workspace_cleanup.remove_unwanted_workspaces",
    "cannabis_management.workspace_cleanup.ensure_ar_weekly_review_stub",
    "cannabis_management.workspace_cleanup.ensure_renamed_workspace_stubs",
    "cannabis_management.workspace_cleanup.ensure_default_workspace_script",
    "cannabis_management.manufacturing_portal.custom_fields.install",
    "cannabis_management.manufacturing_timesheet_kiosk.custom_fields.install",
    "cannabis_management.cannabis_management.page.ar_dashboard.ar_dashboard.seed_recon_statuses",
    "cannabis_management.cannabis_management.page.ar_legacy.ar_legacy.seed_segments",
    "cannabis_management.cannabis_management.page.ar_legacy.ar_legacy.install_reach_out_field",
    "cannabis_management.credit_and_ar.customer_layout.enforce",
    "cannabis_management.credit_and_ar.notifications.install_notifications",
    "cannabis_management.credit_and_ar.dashboard_button.install",
    "cannabis_management.overrides.material_request_dashboard.install",
    "cannabis_management.wash_plan_install.install",
    "cannabis_management.press_plan_install.install",
    "cannabis_management.toll.install.install",
    "cannabis_management.project_tracker_hooks.install",
    "cannabis_management.production_flow_board.install",
    "cannabis_management.doc_hooks.job_card.install_custom_fields",
    "cannabis_management.api.manufacturing_process.install_custom_fields",
    "cannabis_management.api.vrr_manufacturing.install",
    "cannabis_management.api.batch_report.install",
    "cannabis_management.doc_hooks.stock_reconciliation.install_custom_fields",
    "cannabis_management.mt_dispatch.install.install",
    "cannabis_management.overrides.reports.install",
    "cannabis_management.overrides.si_cogs_alignment.install_custom_fields",
    "cannabis_management.api.undelivered_cogs.install_custom_fields",
    "cannabis_management.overrides.mr_run_status.install",
    "cannabis_management.farm_reports.install.install",
    "cannabis_management.time_clock.time_off_install.install",
    # My Dashboard workspace + its block (created on the site, not a fixture).
    "cannabis_management.api.my_dashboard.install",
    "cannabis_management.branding.ensure_branding",
    "cannabis_management.branding.queue_translation_sync",
]

permission_query_conditions = {
    "Customer":      "cannabis_management.permissions.customer_query_conditions",
    "Sales Invoice": "cannabis_management.permissions.sales_invoice_query_conditions",
    "Cash Ledger Entry":      "cannabis_management.cash_management.permissions.cash_ledger_entry_query",
    "Expense Tracker Entry":  "cannabis_management.cash_management.permissions.expense_tracker_entry_query",
    "Personal Cash Tracking": "cannabis_management.cash_management.permissions.personal_cash_tracking_query",
    "Motley Cash Tracking":   "cannabis_management.cash_management.permissions.motley_cash_tracking_query",
    "TSBC Cash Tracking":     "cannabis_management.cash_management.permissions.tsbc_cash_tracking_query",
    "Safe Cash Tracking":     "cannabis_management.cash_management.permissions.safe_cash_tracking_query",
    "Loan Tracking":          "cannabis_management.cash_management.permissions.loan_tracking_query",
    "Loan Repayment":         "cannabis_management.cash_management.permissions.loan_repayment_query",
    "Loan Expense":           "cannabis_management.cash_management.permissions.loan_expense_query",
    "Sales Commission Entry": "cannabis_management.cannabis_management.page.commission_dashboard.commission_dashboard.entry_query_conditions",
    "Sales Pipeline Deal":    "cannabis_management.sales_ops.deal_query_conditions",
    "Sales Pipeline Account": "cannabis_management.sales_ops.account_query_conditions",
}

has_permission = {
    "Sales Commission Entry": "cannabis_management.cannabis_management.page.commission_dashboard.commission_dashboard.entry_has_permission",
    "Cash Tracker Person": "cannabis_management.cash_management.permissions.cash_tracker_person_has_permission",
    "Customer":      "cannabis_management.permissions.customer_has_permission",
    "Sales Invoice": "cannabis_management.permissions.sales_invoice_has_permission",
    "Personal Cash Tracking": "cannabis_management.cash_management.permissions.personal_cash_tracking_has_permission",
    "Motley Cash Tracking":   "cannabis_management.cash_management.permissions.motley_cash_tracking_has_permission",
    "TSBC Cash Tracking":     "cannabis_management.cash_management.permissions.tsbc_cash_tracking_has_permission",
    "Safe Cash Tracking":     "cannabis_management.cash_management.permissions.safe_cash_tracking_has_permission",
    "Loan Tracking":          "cannabis_management.cash_management.permissions.loan_tracking_has_permission",
    "Loan Repayment":         "cannabis_management.cash_management.permissions.loan_repayment_has_permission",
    "Loan Expense":           "cannabis_management.cash_management.permissions.loan_expense_has_permission",
    "Sales Pipeline Deal":     "cannabis_management.sales_ops.deal_has_permission",
    "Sales Pipeline Account":  "cannabis_management.sales_ops.account_has_permission",
    "Sales Pipeline Settings": "cannabis_management.sales_ops.settings_has_permission",
}

override_doctype_class = {
    "Stock Entry":          "cannabis_management.overrides.stock_entry_gl.CMStockEntry",
    "Purchase Receipt":     "cannabis_management.overrides.purchase_receipt_gl.CMPurchaseReceipt",
    "Delivery Note":        "cannabis_management.overrides.delivery_note_gl.CMDeliveryNote",
    "Stock Reconciliation": "cannabis_management.overrides.stock_reconciliation_gl.CMStockReconciliation",
    "Sales Invoice":        "cannabis_management.overrides.sales_invoice_gl.CMSalesInvoice",
    "Material Request":     "cannabis_management.overrides.mr_run_status.CMMaterialRequest",
    "Job Card":             "cannabis_management.overrides.job_card_qty.CMJobCard",
    "CRM Lead":             "cannabis_management.overrides.crm_lead_no_gravatar.CMCRMLead",
}

on_session_creation = [
    "cannabis_management.time_clock.login_location.on_session_creation",
    "cannabis_management.idle_logout.on_session_creation",
]

doc_events = {
    # Matt's text in note boxes becomes a private note (Sales Operation Board private notes)
    "Sales Pipeline Deal": {"validate": "cannabis_management.cannabis_management.page.sales_operation_board.sales_operation_board.form_divert_notes", "on_update": "cannabis_management.cannabis_management.page.sales_operation_board.sales_operation_board.form_post_notes"},
    "Sales Pipeline Account": {"validate": "cannabis_management.cannabis_management.page.sales_operation_board.sales_operation_board.form_divert_notes", "on_update": "cannabis_management.cannabis_management.page.sales_operation_board.sales_operation_board.form_post_notes"},
    "Rosin Recording": {
        "on_update": "cannabis_management.doc_hooks.ff_wash_classify.rosin_recording_on_change",
        "on_submit": "cannabis_management.doc_hooks.ff_wash_classify.rosin_recording_on_change",
        "on_cancel": "cannabis_management.doc_hooks.ff_wash_classify.rosin_recording_on_change",
        "on_update_after_submit": "cannabis_management.doc_hooks.ff_wash_classify.rosin_recording_on_change",
        "after_delete": "cannabis_management.doc_hooks.ff_wash_classify.rosin_recording_on_change",
    },
    "Customer Yield Feedback": {
        "on_submit": "cannabis_management.doc_hooks.ff_wash_classify.customer_yield_feedback_on_change",
        "on_cancel": "cannabis_management.doc_hooks.ff_wash_classify.customer_yield_feedback_on_change",
    },
    "Item": {
        "before_insert": "cannabis_management.doc_hooks.ff_wash_classify.item_before_insert",
    },
    "Journal Entry": {
        "on_submit": [
            "cannabis_management.api.undelivered_cogs.journal_entry_on_submit",
            "cannabis_management.credit_and_ar.collections_engine.realtime_on_change",
        ],
        "before_cancel": "cannabis_management.api.undelivered_cogs.journal_entry_before_cancel",
        "on_cancel": "cannabis_management.credit_and_ar.collections_engine.realtime_on_change",
    },
    "Repost Accounting Ledger": {
        "validate": "cannabis_management.api.undelivered_cogs.repost_ledger_validate",
    },
    "User": {
        "validate": "cannabis_management.manufacturing_portal.user_hooks.validate",
    },

    "Employee": {
        "validate": "cannabis_management.manufacturing_timesheet_kiosk.employee_hooks.validate",
    },

    "Workstation": {
        "validate": "cannabis_management.cannabis_management.doctype.operating_component.operating_component.validate_workstation",
    },

    "Credit Application": {
        "before_insert": "cannabis_management.credit_and_ar.web_form_intake.before_insert",
    },
    "DocShare": {
        "validate": "cannabis_management.cash_management.permissions.docshare_validate",
    },
    "Cash Ledger Entry": {
        "before_save": [
            "cannabis_management.cash_management.utils.cash_utils.auto_fill_month",
            "cannabis_management.cash_management.utils.cash_utils.auto_fill_employee",
        ],
        "on_submit": [
            "cannabis_management.cash_management.utils.cash_utils.update_running_balance",
            "cannabis_management.cash_management.utils.cash_utils.check_form_8300_trigger",
            "cannabis_management.cash_management.utils.cash_utils.update_cash_balance_ledger",
            "cannabis_management.cash_management.utils.cash_utils.publish_realtime_balance",
        ],
        "on_cancel": [
            "cannabis_management.cash_management.utils.cash_utils.update_cash_balance_ledger",
            "cannabis_management.cash_management.utils.cash_utils.publish_realtime_balance",
        ],
    },
    "Expense Tracker Entry": {
        "before_save": [
            "cannabis_management.cash_management.utils.cash_utils.auto_fill_month",
            "cannabis_management.cash_management.utils.cash_utils.auto_fill_employee",
        ],
        "on_submit": [
            "cannabis_management.cash_management.utils.cash_utils.update_expense_balance",
            "cannabis_management.cash_management.utils.cash_utils.publish_realtime_balance",
        ],
        "on_cancel": [
            "cannabis_management.cash_management.utils.cash_utils.update_expense_balance",
            "cannabis_management.cash_management.utils.cash_utils.publish_realtime_balance",
        ],
    },
    "Motley Cash Tracking": {
        "before_cancel": "cannabis_management.cash_management.utils.cash_utils.restrict_cancel",
    },
    "TSBC Cash Tracking": {
        "before_cancel": "cannabis_management.cash_management.utils.cash_utils.restrict_cancel",
    },
    "Safe Cash Tracking": {
        "before_cancel": "cannabis_management.cash_management.utils.cash_utils.restrict_cancel",
    },
    "Loan Tracking": {
        "before_cancel": "cannabis_management.cash_management.utils.cash_utils.restrict_cancel",
    },
    "Loan Repayment": {
        "before_cancel": "cannabis_management.cash_management.utils.cash_utils.restrict_cancel",
    },
    "Loan Expense": {
        "before_cancel": "cannabis_management.cash_management.utils.cash_utils.restrict_cancel",
    },
    "Personal Cash Tracking": {
        "before_cancel": "cannabis_management.cash_management.utils.cash_utils.restrict_cancel",
    },
    "CRM Lead": {
        "before_insert": "cannabis_management.api.crm_account_enhancements.check_lead_duplicate",
        "validate": "cannabis_management.crm_bridge.lead_validate",
        "on_update": "cannabis_management.crm_bridge.lead_on_update",
    },
    "CRM Organization": {
        "before_insert": "cannabis_management.api.crm_account_enhancements.check_organization_duplicate",
    },
    "CRM Deal": {
        "on_update": "cannabis_management.api.crm_account_enhancements.create_won_deal_followups",
    },
    "Sales Invoice": {
        "before_validate": "cannabis_management.doc_hooks.sales_invoice.before_validate",
        "before_save": "cannabis_management.overrides.sales_order_utils.refill_sales_team",
        "validate": [
            "cannabis_management.credit_and_ar.payment_entry_hooks.stamp_invoice_ledger",
            "cannabis_management.overrides.delivery_note_hooks.set_expense_head",
        ],
        "before_submit": [
            "cannabis_management.doc_hooks.sales_invoice.before_submit",
            "cannabis_management.credit_and_ar.sales_invoice_hooks.before_submit",
        ],
        "on_submit": [
            "cannabis_management.doc_hooks.sales_invoice.on_submit",
            "cannabis_management.credit_and_ar.hold_engine.on_sales_invoice_submit",
            "cannabis_management.credit_and_ar.sales_invoice_hooks.on_submit",
            "cannabis_management.credit_and_ar.collections_engine.realtime_on_change",
            "cannabis_management.cannabis_management.page.commission_dashboard.commission_dashboard.on_invoice_submit",
        ],
        "on_cancel": [
            "cannabis_management.credit_and_ar.sales_invoice_hooks.on_cancel",
            "cannabis_management.credit_and_ar.collections_engine.realtime_on_change",
            "cannabis_management.cannabis_management.page.commission_dashboard.commission_dashboard.on_invoice_cancel",
        ],
        "on_update_after_submit": "cannabis_management.cannabis_management.page.commission_dashboard.commission_dashboard.on_invoice_update_after_submit",
    },
    "Item Group": {
        "after_insert": "cannabis_management.doc_hooks.item_group_accounts.after_insert",
    },
    "Quotation": {
        "validate": [
            "cannabis_management.overrides.quotation_approval.validate",
            "cannabis_management.overrides.license_compliance.check_license",
        ],
        "on_update":     "cannabis_management.overrides.quotation_approval.on_update",
        "before_submit": "cannabis_management.overrides.quotation_approval.before_submit",
    },
    "Material Request": {
        "on_cancel": "cannabis_management.doc_hooks.wash_plan_sync.material_request_unlink",
        "on_trash": "cannabis_management.doc_hooks.wash_plan_sync.material_request_unlink",
        "validate": "cannabis_management.doc_hooks.material_request.validate",
        "on_submit": "cannabis_management.doc_hooks.material_request.on_submit",
    },
    "Stock Entry": {
        "before_validate": "cannabis_management.cannabis_management.custom.stock_entry.before_validate",
        "validate": [
            "cannabis_management.cannabis_management.custom.stock_entry.validate",
            "cannabis_management.doc_hooks.stock_entry.sync_row_uom_with_item",
            "cannabis_management.doc_hooks.stock_entry.populate_micron_finished_goods",
            "cannabis_management.doc_hooks.stock_entry.block_rosin_above_hash",
            "cannabis_management.doc_hooks.stock_entry.set_operating_cost_accounts",
            "cannabis_management.doc_hooks.stock_entry.set_vrr_difference_account",
        ],
        "before_submit": [
            "cannabis_management.credit_and_ar.hold_engine.enforce_hold",
            "cannabis_management.overrides.warehouse_account_utils.validate_item_group_mapping",
        ],
        "on_submit": [
            "cannabis_management.doc_hooks.stock_entry.carry_produced_qty_to_sibling_work_order",
            "cannabis_management.doc_hooks.wash_plan_sync.stock_entry_sync",
            "cannabis_management.overrides.mr_run_status.on_stock_entry_change",
            "cannabis_management.doc_hooks.press_plan_sync.stock_entry_sync",
            "cannabis_management.doc_hooks.ff_wash_classify.stock_entry_on_change",
        ],
        "on_cancel": [
            "cannabis_management.overrides.mr_run_status.on_stock_entry_change",
            "cannabis_management.doc_hooks.wash_plan_sync.stock_entry_sync",
            "cannabis_management.doc_hooks.press_plan_sync.stock_entry_sync",
            "cannabis_management.doc_hooks.ff_wash_classify.stock_entry_on_change",
        ],
    },
    "Sales Order": {
        "before_validate": "cannabis_management.doc_hooks.sales_invoice.before_validate",
        "before_save": "cannabis_management.overrides.sales_order_utils.refill_sales_team",
        "validate": [
            "cannabis_management.credit_and_ar.sales_order_hooks.validate",
        ],
        "on_update": "cannabis_management.credit_and_ar.sales_order_hooks.on_update",
        "before_submit": [
            "cannabis_management.credit_and_ar.sales_order_hooks.before_submit",
            "cannabis_management.credit_and_ar.hold_engine.enforce_hold",
        ],
        "on_submit": [
            "cannabis_management.overrides.sales_order_restrictions.on_submit",
            "cannabis_management.credit_and_ar.sales_order_hooks.on_submit",
        ],
        "on_cancel": "cannabis_management.credit_and_ar.sales_order_hooks.on_cancel",
    },
    "Delivery Note": {
        "before_submit": [
            "cannabis_management.credit_and_ar.hold_engine.enforce_hold",
            "cannabis_management.overrides.warehouse_account_utils.validate_item_group_mapping",
        ],
        "on_update": [
            "cannabis_management.overrides.delivery_note_hooks.update_sales_invoice_delivery_status",
            "cannabis_management.overrides.delivery_note_hooks.update_sales_order_delivery_status",
        ],
        "on_submit": [
            "cannabis_management.overrides.delivery_note_hooks.update_sales_invoice_delivery_status",
            "cannabis_management.overrides.delivery_note_hooks.update_sales_order_delivery_status",
        ],
        "on_cancel": [
            "cannabis_management.overrides.delivery_note_hooks.update_sales_invoice_delivery_status",
            "cannabis_management.overrides.delivery_note_hooks.update_sales_order_delivery_status",
        ],
        "validate": "cannabis_management.overrides.delivery_note_hooks.set_expense_head",
    },
    "Purchase Order": {
        "before_validate": "cannabis_management.inter_company.drop_foreign_contact",
        "validate": "cannabis_management.cannabis_management.page.quick_purchase_order.quick_purchase_order.quick_po_validate",
        "before_submit": "cannabis_management.cannabis_management.page.quick_purchase_order.quick_purchase_order.quick_po_before_submit",
    },
    "Purchase Invoice": {
        "before_validate": "cannabis_management.inter_company.drop_foreign_contact",
    },
    "Purchase Receipt": {
        "before_validate": "cannabis_management.inter_company.drop_foreign_contact",
        "validate": "cannabis_management.cannabis_management.page.quick_purchase_order.quick_purchase_order.quick_po_receipt_validate",
        "before_submit": [
            "cannabis_management.cannabis_management.page.quick_purchase_order.quick_purchase_order.quick_po_receipt_before_submit",
            "cannabis_management.overrides.warehouse_account_utils.validate_item_group_mapping",
        ],
    },
    "Stock Reconciliation": {
        "before_submit": [
            "cannabis_management.overrides.warehouse_account_utils.validate_item_group_mapping",
        ],
    },
    "Work Order": {
        "after_insert": "cannabis_management.doc_hooks.wash_plan_sync.work_order_after_insert",
        "before_submit": "cannabis_management.credit_and_ar.hold_engine.enforce_hold",
        "on_submit": "cannabis_management.overrides.mr_run_status.on_work_order_change",
        "on_cancel": [
            "cannabis_management.overrides.mr_run_status.on_work_order_change",
            "cannabis_management.doc_hooks.press_plan_sync.work_order_sync",
        ],
    },
    "Timesheet": {
        "after_insert": "cannabis_management.overrides.timesheet_hooks.auto_submit_timesheet",
        "on_trash": "cannabis_management.manufacturing_timesheet_kiosk.timesheet_hooks.on_trash",
    },
    "File": {
        "on_trash": "cannabis_management.manufacturing_timesheet_kiosk.timesheet_hooks.on_trash_file",
    },
    "Customer": {
        "validate": "cannabis_management.credit_and_ar.customer_hooks.validate",
        "on_update": "cannabis_management.credit_and_ar.customer_hooks.on_update",
    },
    "Workspace": {
        "on_update": "cannabis_management.home_hub_block.on_workspace_update",
        "on_trash": "cannabis_management.home_hub_block.on_trash",
    },
    "Report": {
        "after_insert": "cannabis_management.home_hub_block.on_report_change",
        "on_update": "cannabis_management.home_hub_block.on_report_change",
        "on_trash": "cannabis_management.home_hub_block.on_trash",
        "after_rename": "cannabis_management.home_hub_block.after_rename",
    },
    "Page": {
        "after_insert": "cannabis_management.home_hub_block.on_page_change",
        "on_trash": "cannabis_management.home_hub_block.on_trash",
        "after_rename": "cannabis_management.home_hub_block.after_rename",
    },
    "Payment Entry": {
        "validate": "cannabis_management.credit_and_ar.payment_entry_hooks.validate",
        "on_submit": [
            "cannabis_management.cannabis_management.utils.irs_8300.check_cash_threshold",
            "cannabis_management.credit_and_ar.payment_entry_hooks.on_submit",
            "cannabis_management.credit_and_ar.collections_engine.payment_entry_on_change",
        ],
        "on_cancel": [
            "cannabis_management.credit_and_ar.hold_engine.on_payment_entry_cancel",
            "cannabis_management.credit_and_ar.payment_entry_hooks.on_cancel",
            "cannabis_management.credit_and_ar.collections_engine.payment_entry_on_change",
        ],
    },
    # AR Collections: auto-CC the collections person on emails sent from an AR Collection only,
    # and log customer replies (strict reference_doctype / type / direction checks inside).
    "Communication": {
        "before_insert": "cannabis_management.credit_and_ar.collections_engine.communication_before_insert",
        "after_insert": "cannabis_management.credit_and_ar.collections_engine.communication_after_insert",
    },
    "Job Card": {
        "before_validate": "cannabis_management.doc_hooks.job_card.sync_micron_total_to_time_log",
        "validate": [
            "cannabis_management.doc_hooks.job_card.calculate_sub_op_costs",
            "cannabis_management.doc_hooks.job_card.validate",
        ],
        "on_submit": [
            "cannabis_management.doc_hooks.job_card.calculate_sub_op_costs",
            "cannabis_management.doc_hooks.job_card.validate",
        ],
        # after every save, submit, cancel and db_set (sub-op notes): rosin actuals back to the press plan
        "on_change": "cannabis_management.doc_hooks.press_plan_sync.job_card_sync",
    },
    "Conversion Entry": {
        "before_submit": "cannabis_management.api.manufacturing_process.guard_duplicate_conversion",
        "on_submit": [
            "cannabis_management.api.manufacturing_process.submit_tiering_stock_entries",
        ],
    },
}

from cannabis_management.mt_dispatch import hooks_wiring as _mt_dispatch_hooks

_mt_dispatch_hooks.extend_doc_events(doc_events)

# Project Tracker: cache bust on submit/cancel, dispatch / return dates on Project (appends, never replaces)
from cannabis_management import project_tracker_hooks as _project_tracker_hooks

_project_tracker_hooks.extend_doc_events(doc_events)

# Toll processing (customer-owned material): validations 1-9 and the Toll Job refresh (appends, never replaces)
from cannabis_management.toll import events as _toll_events

_toll_events.extend_doc_events(doc_events)

scheduler_events = {
    "hourly": [
        "cannabis_management.credit_and_ar.customer_layout.enforce",
        "cannabis_management.credit_and_ar.notifications.install_notifications",
        "cannabis_management.credit_and_ar.dashboard_button.install",
        "cannabis_management.branding.ensure_branding",
        "cannabis_management.farm_reports.api.send_reminders",
    ],
    "cron": {
        "5 8,16 * * *": [
            "cannabis_management.drive_backup.upload_every_8_hours",
        ],
        "* * * * *": [
            "cannabis_management.manufacturing_timesheet_kiosk.api.auto_end_overtime_sessions",
            "cannabis_management.manufacturing_timesheet_kiosk.api.send_upcoming_cutoff_warnings",
        ],
        "0 7 * * *": [
            "cannabis_management.time_clock.time_off.send_confirmations",
            "cannabis_management.api.ar_reminders.send_ar_reminders",
            "cannabis_management.api.overdue_owner_reminder.send_overdue_owner_reminders",
            "cannabis_management.api.sales_daily_sync.snapshot_unreconciled",
            "cannabis_management.credit_and_ar.hold_engine.evaluate_customer_credit_status",
            "cannabis_management.credit_and_ar.hold_engine.check_broken_promises",
            "cannabis_management.credit_and_ar.hold_engine.check_license_expiry",
            "cannabis_management.credit_and_ar.plan_workout.check_plan_installments",
            "cannabis_management.credit_and_ar.plan_workout.review_workouts",
            "cannabis_management.credit_and_ar.metrics.evaluate_company_metrics",
            "cannabis_management.credit_and_ar.scoring.update_customer_payment_scores",
        ],
        "0 0 * * 1-5": [
            "cannabis_management.api.crm_sync.sync_crm_ar_data",
            "cannabis_management.cannabis_management.utils.irs_8300.check_overdue_filings",
            "cannabis_management.cannabis_management.utils.irs_8300.send_january_notices",
            "cannabis_management.cash_management.utils.cash_utils.check_overdue_form_8300",
            "cannabis_management.overrides.payment_schedule_reminder.send_payment_schedule_reminders",
        ],
        "0 14 * * 1-5": [
            "cannabis_management.overrides.sales_order_delivery_reminder.send_delivery_date_reminders",
        ],
        "0 8 * * 5": [
            "cannabis_management.credit_and_ar.weekly_report.send_weekly_report",
        ],
        "0 8 * * *": [
            "cannabis_management.sales_ops.send_daily_digest",
        ],
        "*/10 * * * *": [
            "cannabis_management.sales_ops_calendar.sync_all",
        ],
        "0 14 * * 5": [
        ],
        "0 * * * 5,6": [
            "cannabis_management.manufacturing_timesheet_kiosk.weekly_hours.send_weekly_hours_emails",
        ],
        "0 6 1 * *": [
            "cannabis_management.credit_and_ar.finance_charge.apply_finance_charges",
        ],
        "0 8 * * 1": [
            "cannabis_management.cannabis_management.overrides.weekly_signoff.generate_weekly_signoff",
        ],
        "0 8 * * 2": [
            "cannabis_management.cannabis_management.overrides.weekly_signoff.send_acknowledgment_reminder",
        ],
        "0 1 * * 1-5": [
            "cannabis_management.api.daily_report.send_daily_report",
        ],
        "0 4 * * *": [
            "cannabis_management.cannabis_management.page.employee_timesheet.employee_timesheet.send_daily_report",
        ],
        "0 3 * * *": [
            "cannabis_management.api.dn_gap_report.send_dn_gap_report",
        ],
        "0 11 * * *": [
            "cannabis_management.api.ar_dashboard_email.send_scheduled_ar_report",
        ],
        "0 3 * * 5": [
            "cannabis_management.api.ar_report.send_ar_report",
        ],
        "0 6 * * *": [
            "cannabis_management.credit_and_ar.collections_engine.ar_collections_daily",
        ],
    },
    "monthly": [
    ],
}

override_whitelisted_methods = {
    "frappe.utils.change_log.get_versions": "cannabis_management.branding.get_versions",

    # Sales Operation Board private notes (Matt): filtered out of the deal / account form timeline too
    "frappe.desk.form.load.getdoc":
        "cannabis_management.cannabis_management.page.sales_operation_board.sales_operation_board.getdoc",
    "frappe.desk.form.load.get_docinfo":
        "cannabis_management.cannabis_management.page.sales_operation_board.sales_operation_board.get_docinfo",

    "erpnext.selling.doctype.quotation.quotation.make_sales_order":
        "cannabis_management.overrides.quote_to_order.make_sales_order",

    "cannabis_management.cash_management.utils.cash_utils.create_payment_entry":
        "cannabis_management.api.cash_payment_override.create_payment_entry",

    "frappe.www.printview.get_html_and_style":
        "cannabis_management.credit_and_ar.print_guard.get_html_and_style",
    "frappe.utils.print_format.download_pdf":
        "cannabis_management.credit_and_ar.print_guard.download_pdf",
    "frappe.utils.weasyprint.download_pdf":
        "cannabis_management.credit_and_ar.print_guard.weasyprint_download_pdf",
    "frappe.core.doctype.communication.email.make":
        "cannabis_management.credit_and_ar.print_guard.make",

    "frappe.desk.desktop.get_desktop_page":
        "cannabis_management.api.workspace_guard.get_desktop_page",
    "frappe.desk.desktop.get_workspace_sidebar_items":
        "cannabis_management.api.workspace_guard.get_workspace_sidebar_items",

    "frappe.desk.query_report.run":
        "cannabis_management.api.report_filters.run",
    "frappe.desk.query_report.export_query":
        "cannabis_management.api.report_filters.export_query",
}
override_doctype_dashboards = {
	"Sales Order": "cannabis_management.overrides.sales_order_dashboard.get_data",
	"Customer": "cannabis_management.overrides.customer_dashboard.get_data",
	"Material Request": "cannabis_management.overrides.material_request_dashboard.get_data",
}

ignore_links_on_delete = ["Connection Tool", "Connection Tool Link"]

before_request = [
	"cannabis_management.manufacturing_portal.cookie_scheme_fix.fix_scheme_for_unproxied_requests",
	"cannabis_management.manufacturing_timesheet_kiosk.routing.route_kiosk_api",
	"cannabis_management.desk_health.reject_undefined_route",
	"cannabis_management.overrides.stock_balance_dimensions.apply",
]

before_job = ["cannabis_management.overrides.stock_balance_dimensions.apply"]

fixtures = [
    {
        "dt": "Custom Field",
        "filters": [
            [
                "fieldname",
                "not in",
                [
                    "tier",
                    "to_tier",
                    "from_tier",
                    "rejected_tier",
                ],
            ]
        ],
    },
    "Client Script",
    "Server Script",
    "Property Setter",
    "Workflow",
    "Workflow State",
    "Workflow Action",
    {"dt": "DocType", "filters": [["name", "=", "Warehouse Item Group Account Mapping"]]},
    {"dt": "DocType", "filters": [["name", "=", "Weekly Sales Report"]]},
    {"dt": "DocType", "filters": [["name", "=", "Cash Tracker Person"]]},
    {"dt": "DocType", "filters": [["name", "=", "Cash Balance Ledger"]]},
    {"dt": "DocType", "filters": [["name", "=", "Cash Account Mapping"]]},
    {"dt": "DocType", "filters": [["name", "=", "Cash Ledger Entry"]]},
    {"dt": "DocType", "filters": [["name", "=", "Expense Tracker Entry"]]},
    {"dt": "Payment Terms Template", "filters": [["name", "in", [
        "COD",
        "NET7",
        "NET15",
        "NET21",
        "NET30",
        "50% down NET7",
        "50% down NET15",
        "50% down NET21",
        "50% down NET30",
    ]]]},
    {"dt": "Workflow Action Master", "filters": [["name", "in", [
        "Submit for Review", "Approve", "Reject", "Lock",
        "Activate", "Mark Expired", "Terminate",
        "Recommend", "Revoke",
    ]]]},
    {"dt": "DocType", "filters": [["name", "=", "AR Recon Snapshot"]]},
    {"dt": "Custom HTML Block", "filters": [["name", "in", [
        "Home Hub",
        "Sales Daily Sync Dashboard Block",
        "Lab Daily Sync Dashboard Block",
        "Sales Target and Inventory Dashboard",
        "Distribution Hub",
        "Company Records Hub",
        "Nikki",
        "Jamie",
    ]]]},
    {"dt": "Web Page", "filters": [["name", "in", ["live-menu-2", "mtm-inventory-dashboard"]]]},
    {"dt": "Number Card", "filters": [["name", "like", "Credit \u2014 %"]]},
    {"dt": "Notification", "filters": [["module", "=", "Credit and AR"]]},
]

_mt_dispatch_hooks.extend_scheduler_events(scheduler_events)

_mt_dispatch_hooks.extend_doctype_js(doctype_js)

# infix_theme: the desk breadcrumb names the sidebar group a page belongs to.
# These pages are not linked from a workspace, so declare their home here.
infix_route_groups = {
    "sales-operation-board": ["Sales & CRM", "Selling"],
    "wash-plan-board": ["Manufacturing & Lab", "Manufacturing"],
    "toll-processing-board": ["Manufacturing & Lab", "Manufacturing"],
    "production-flow-board": ["Manufacturing & Lab", "Manufacturing"],
}

assistant_tools = [
    "cannabis_management.assistant_tools.document_admin.AdminCancelDocument",
    "cannabis_management.assistant_tools.document_admin.AdminDeleteSubmittedDocument",
    "cannabis_management.assistant_tools.erp_pages.ReadErpPage",
]
