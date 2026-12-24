// the forms of the four bank doctypes and Inter Bank Transaction (doctype_js in hooks.py). Loaded once per doctype, bound once.
(function () {
	if (window.__bank_tracking_forms) return;
	window.__bank_tracking_forms = true;
	var BANKS = ['Bank 7008 Tracking', 'Bank 1115 Tracking', 'Bank 0521 Tracking', 'Bank 6502 Tracking'];

	function receipt_preview(frm) {
		var url = frm.doc.receipt, html;
		if (!url) {
			html = '<div style="border:1.5px dashed var(--border-color);border-radius:10px;padding:26px 12px;text-align:center;' +
				'color:var(--text-muted);font-size:12px;">' + __('Receipt preview appears here once attached') + '</div>';
		} else {
			var href = frappe.utils.escape_html(encodeURI(url));
			html = '<a href="' + href + '" target="_blank" rel="noopener">' + (/\.(png|jpe?g|gif|webp|bmp|svg)$/i.test(url.split('?')[0])
				? '<img src="' + href + '" alt="' + __('Receipt') + '" style="max-width:100%;max-height:320px;border-radius:10px;border:1px solid var(--border-color);">'
				: __('Open attached receipt')) + '</a>';
		}
		frm.get_field('receipt_preview').$wrapper.html(html);
	}

	function toggle_money(frm) {
		frm.set_df_property('money_out', 'read_only', flt(frm.doc.money_in) ? 1 : 0);
		frm.set_df_property('money_in', 'read_only', flt(frm.doc.money_out) ? 1 : 0);
	}

	BANKS.forEach(function (doctype) {
		frappe.ui.form.on(doctype, {
			setup: function (frm) { cannabis.cash_tracking.setup(frm); }, // Sales Order search, as in cash
			onload: function (frm) {
				if (frm.is_new()) frm.doc.entered_by = frappe.session.user;
				frm.ignore_doctypes_on_cancel_all = ['Inter Bank Transaction'];
			},
			refresh: function (frm) {
				var field = frm.get_field('transaction_type');
				if (!frm.doc.bank_transfer) {
					frm.set_df_property('transaction_type', 'options', String(field.df.options).split('\n').filter(function (o) { return o !== 'Inter Bank Transaction'; }).join('\n'));
				} else {
					frm.set_df_property('transaction_type', 'options', '\nInter Bank Transaction');
					// the transfer cancels and amends both of its entries
					frm.page.clear_secondary_action();
					if (frm.doc.docstatus === 2) frm.page.clear_primary_action();
					frm.set_intro(__('Created by Inter Bank Transaction {0}. To reverse it, cancel the transfer.',
						['<a href="/app/inter-bank-transaction/' + encodeURIComponent(frm.doc.bank_transfer) + '">' + frappe.utils.escape_html(frm.doc.bank_transfer) + '</a>']), 'blue');
				}
				if (frm.is_new()) frm.set_intro(__('Fill <b>Money In</b> or <b>Money Out</b>, never both.'), 'blue');
				toggle_money(frm);
				receipt_preview(frm);
				cannabis.cash_tracking.invoice_number(frm); // only the Open Sales Order button, no accounting actions
			},
			receipt: receipt_preview,
			invoice_number: function (frm) { cannabis.cash_tracking.invoice_number(frm); },
			money_in: toggle_money,
			money_out: toggle_money
		});
	});

	frappe.ui.form.on('Inter Bank Transaction', {
		onload: function (frm) {
			frm.ignore_doctypes_on_cancel_all = BANKS;
			if (frm.is_new()) { // an amended transfer makes its own two entries
				['from_doctype', 'from_entry', 'to_doctype', 'to_entry'].forEach(function (f) { frm.doc[f] = null; });
			}
		},
		refresh: function (frm) {
			if (frm.is_new()) frm.set_intro(__('On submit, this adds a Money Out entry in From Bank and a Money In entry in To Bank.'), 'blue');
			receipt_preview(frm);
		},
		receipt: receipt_preview
	});
})();
