// The account form follows Sales Pipeline Settings; the board is the main place to work on accounts.
frappe.ui.form.on('Sales Pipeline Account', {
	setup(frm) {
		frm.set_query('account_owner', () => ({ query: 'cannabis_management.sales_ops.active_owner_query' }));
	},
	refresh(frm) {
		sob_private_notes(frm);
		frm.add_custom_button(__('Open in Board'), () => frappe.set_route('sales-operation-board', { account: frm.is_new() ? undefined : frm.doc.name }));
		if (!frm.is_new()) {
			frm.add_custom_button(__('Deals'), () => frappe.set_route('List', 'Sales Pipeline Deal', { pipeline_account: frm.doc.name }));
		}
	},
});

// Sales Operation Board private notes on the desk forms: the comment menu's Publish / Unpublish becomes
// "Make public" / "Make private" (Comment.published is the public flag; server hides private ones from others).
function sob_private_notes(frm) {
	const t = frm.timeline;
	if (!t || t._sob_private) return;
	t._sob_private = true;
	const PRIVATE = ['matt@motleyterpz.com'];
	const orig = t.setup_comment_actions.bind(t);
	t.setup_comment_actions = function (wrapper, doc) {
		orig(wrapper, doc);
		if (!PRIVATE.includes(doc.owner)) return;
		const mine = frappe.session.user === doc.owner || frappe.session.user === 'Administrator';
		wrapper.find('.more-actions .dropdown-item').each(function () {
			const txt = $(this).text().trim();
			if (txt !== __('Publish') && txt !== __('Unpublish')) return;
			if (mine) $(this).text(doc.published ? __('Make private') : __('Make public'));
			else $(this).remove();
		});
		if (!doc.published) wrapper.find('.timeline-message-box > span > span.text-color').first()
			.append(` <span class="indicator-pill orange" title="${__('Only the author and Administrator see this note')}">${__('Private')}</span>`);
	};
	t.update_comment_publicity = function (name, publish) {
		frappe.confirm(publish ? __('Make this note public? Everyone who can open this record will see it.')
			: __('Make this note private? Only you and Administrator will see it.'), () =>
			frappe.xcall('cannabis_management.cannabis_management.page.sales_operation_board.sales_operation_board.set_note_public',
				{ comment: name, public: publish ? 1 : 0 }).then(() => {
				const c = frm.get_docinfo().comments.find(x => x.name === name);
				if (c) c.published = publish ? 1 : 0;
				t.refresh();
			}));
	};
	t.refresh();
}
