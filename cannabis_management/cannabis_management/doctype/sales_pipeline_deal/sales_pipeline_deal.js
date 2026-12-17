// Form rules follow Sales Pipeline Settings (stages, owners); the server enforces the same rules on save.
frappe.ui.form.on('Sales Pipeline Deal', {
	setup(frm) {
		frm.set_query('deal_owner', () => ({ query: 'cannabis_management.sales_ops.active_owner_query' }));
		frm.set_query('co_owners', () => ({ query: 'cannabis_management.sales_ops.active_owner_query' }));
	},
	onload(frm) {
		frappe.xcall('cannabis_management.cannabis_management.page.sales_operation_board.sales_operation_board.get_form_settings')
			.then(s => { frm.spb_settings = s; frm.trigger('apply_stage_rules'); });
	},
	refresh(frm) {
		sob_private_notes(frm);
		frm.spb_saved_stage = frm.is_new() ? null : frm.doc.stage;
		frm.trigger('apply_stage_rules');
		frm.add_custom_button(__('Open in Board'), () => frappe.set_route('sales-operation-board', { deal: frm.is_new() ? undefined : frm.doc.name }));
		if (!frm.is_new() && frappe.model.can_create('Quotation')) {
			frm.add_custom_button(__('Quotation'), () => {
				frappe.xcall('cannabis_management.cannabis_management.page.sales_operation_board.sales_operation_board.make_quotation', { name: frm.doc.name })
					.then(r => {
						if (r.message) frappe.show_alert({ message: r.message, indicator: 'orange' });
						frappe.model.sync(r.doc);
						frappe.set_route('Form', r.doc.doctype, r.doc.name);
					});
			}, __('Create'));
		}
	},
	stage(frm) {
		frm.trigger('apply_stage_rules');
	},
	apply_stage_rules(frm) {
		const s = frm.spb_settings;
		if (!s) return;
		const st = (s.stages || []).find(x => x.name === frm.doc.stage) || {};
		const lost = !!(st.is_closed && !st.is_won);
		const moved = frm.is_new() || frm.doc.stage !== frm.spb_saved_stage;
		frm.toggle_reqd('next_step_due', moved && !!st.name && !st.is_closed && st.name !== s.first_stage);
		frm.toggle_reqd('customer', !!(st.is_closed && st.is_won));
		frm.toggle_display('lost_reason', lost || !!frm.doc.lost_reason);
		frm.toggle_reqd('lost_reason', lost);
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
