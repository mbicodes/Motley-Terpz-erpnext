frappe.ui.form.on('Loan Repayment', {
	setup(frm) {
		frm.set_query('loan', () => ({ filters: { docstatus: 1, status: ['in', ['Open', 'Partially Repaid']] } }));
		frm.set_query('safe_person', () => ({ filters: { allow_for_safe: 1, is_active: 1 } }));
	},
	refresh(frm) {
		frm.set_intro('');
		if (frm.doc.status === 'Pending Approval' && !frm.is_new()) {
			frm.set_intro(__('Waiting for approval on the Safe panel of the Cash Tracking dashboard.'), 'orange');
		}
		if (frm.doc.status === 'Rejected') frm.disable_save();
	},
});
