frappe.ui.form.on('Loan Tracking', {
	setup(frm) {
		frm.set_query('safe_person', () => ({ filters: { allow_for_safe: 1, is_active: 1 } }));
		frm.set_query('cash_tracker_person', () => ({ filters: { is_active: 1 } }));
	},
	refresh(frm) {
		if (frm.doc.docstatus === 1 && flt(frm.doc.outstanding_amount) > 0) {
			const label = frm.doc.loan_type === 'Loan Given' ? __('Request Recovery') : __('Request Repayment');
			frm.add_custom_button(label, () => request_loan_repayment(frm.doc, () => frm.reload_doc()));
		}
		frm.add_custom_button(__('Loan Dashboard'), () => {
			frappe.route_options = { tracker: 'loan' };
			frappe.set_route('cash-tracking-dashboard');
		});
	},
	cash_tracker_person(frm) {
		if (frm.doc.cash_tracker_person && !frm.doc.party_name) {
			frappe.db.get_value('Cash Tracker Person', frm.doc.cash_tracker_person, 'full_name')
				.then(r => frm.set_value('party_name', (r.message || {}).full_name));
		}
	},
	principal_amount: set_schedule,
	monthly_principal: set_schedule,
	monthly_interest: set_schedule,
});

function set_schedule(frm) {
	const amt = flt(frm.doc.principal_amount, 2), mp = flt(frm.doc.monthly_principal, 2), mi = flt(frm.doc.monthly_interest);
	const months = mp > 0 ? Math.ceil(+(amt / mp).toFixed(6)) : 0;
	frm.set_value('months_to_pay', months);
	frm.set_value('monthly_payment', mp + mi);
	frm.set_value('interest_amount', mi * months);
	frm.set_value('total_amount', amt + mi * months);
}

window.request_loan_repayment = function (loan, done) {
	const left = flt(loan.outstanding_amount) - flt(loan.pending_amount);
	const d = new frappe.ui.Dialog({
		title: (loan.loan_type === 'Loan Given' ? __('Request Recovery') : __('Request Repayment')) + ' — ' + loan.name,
		fields: [
			{ fieldtype: 'HTML', options: `<p class="text-muted">${frappe.utils.escape_html(loan.party_name || '')} · ${__('Left to request')}: <b>${format_currency(left)}</b></p>` },
			{ fieldname: 'amount', fieldtype: 'Currency', label: __('Amount'), reqd: 1, default: Math.max(0, Math.min(left, flt(loan.monthly_payment) || left)) },
			{ fieldname: 'repay_from', fieldtype: 'Select', label: loan.loan_type === 'Loan Given' ? __('Receive Into') : __('Repay From'), reqd: 1,
				options: ['Safe', 'Bank', 'Motley Cash', 'TSBC Cash', 'Personal', 'Other'], default: loan.repay_from || 'Safe' },
			{ fieldname: 'repay_from_details', fieldtype: 'Data', label: __('Details (bank / account / person)'), default: loan.repay_from_details || '', depends_on: "eval:doc.repay_from!='Safe'" },
			{ fieldname: 'notes', fieldtype: 'Small Text', label: __('Notes') },
		],
		primary_action_label: __('Send for Approval'),
		primary_action(v) {
			frappe.call({
				method: 'cannabis_management.cash_management.doctype.loan_repayment.loan_repayment.request_repayment',
				type: 'POST',
				args: { loan: loan.name, amount: v.amount, notes: v.notes, repay_from: v.repay_from, repay_from_details: v.repay_from_details },
				freeze: true,
				callback(r) {
					d.hide();
					frappe.show_alert({ message: (r.message || {}).message, indicator: 'green' }, 5);
					done && done();
				},
			});
		},
	});
	d.show();
};
