// "Sales Team" button in the form header (next to Actions) on Sales Order and Sales Invoice:
// view / add / edit the Sales Contributions and Incentives table, also after submit.
(function () {
	const M = 'cannabis_management.overrides.sales_order_utils.';

	function add_button(frm) {
		if (frm.is_new() || frm.doc.docstatus === 2) return;
		frm.add_custom_button(__('Sales Team'), () => open_dialog(frm));
	}

	function open_dialog(frm) {
		frappe.call({
			method: M + 'get_sales_team',
			args: { doctype: frm.doctype, name: frm.doc.name },
			callback(r) {
				const data = r.message || {};
				const base = flt(data.base);
				const can_edit = !!data.can_edit;
				const d = new frappe.ui.Dialog({
					title: __('Sales Contributions and Incentives') + ' — ' + frm.doc.name,
					size: 'large',
					fields: [
						{ fieldname: 'info', fieldtype: 'HTML' },
						{
							fieldname: 'team', fieldtype: 'Table', label: __('Sales Team'), cannot_add_rows: !can_edit,
							cannot_delete_rows: !can_edit, in_place_edit: true, data: (data.rows || []).map(x => Object.assign({}, x)),
							fields: [
								{ fieldname: 'sales_person', fieldtype: 'Link', options: 'Sales Person', label: __('Sales Person'),
									in_list_view: 1, reqd: 1, read_only: !can_edit, columns: 4,
									get_query: () => ({ filters: { enabled: 1, is_group: 0 } }) },
								{ fieldname: 'allocated_percentage', fieldtype: 'Float', label: __('Contribution (%)'),
									in_list_view: 1, reqd: 1, read_only: !can_edit, columns: 2,
									onchange: () => setTimeout(show_total, 50) },
								{ fieldname: 'allocated_amount', fieldtype: 'Currency', label: __('Contribution to Net Total'),
									in_list_view: 1, read_only: 1, columns: 2 },
								{ fieldname: 'incentives', fieldtype: 'Currency', label: __('Incentives'), in_list_view: 1, read_only: 1, columns: 2 },
							],
						},
					],
					primary_action_label: can_edit ? __('Save Sales Team') : __('Close'),
					primary_action() {
						if (!can_edit) { d.hide(); return; }
						const rows = (d.fields_dict.team.grid.get_data() || [])
							.filter(x => x.sales_person || flt(x.allocated_percentage))
							.map(x => ({ sales_person: x.sales_person, allocated_percentage: flt(x.allocated_percentage) }));
						const total = rows.reduce((s, x) => s + x.allocated_percentage, 0);
						if (rows.length && Math.abs(total - 100) > 0.01) {
							frappe.msgprint(__('Total Contribution (%) must be 100. It is {0}.', [total]));
							return;
						}
						frappe.call({
							method: M + 'update_sales_team', type: 'POST', freeze: true,
							args: { doctype: frm.doctype, name: frm.doc.name, rows: rows },
							callback(res) {
								d.hide();
								frappe.show_alert({ message: (res.message || {}).message, indicator: 'green' }, 5);
								frm.reload_doc();
							},
						});
					},
				});
				function show_total() {
					const rows = d.fields_dict.team.grid.get_data() || [];
					let total = 0;
					rows.forEach(x => {
						total += flt(x.allocated_percentage);
						x.allocated_amount = flt(base * flt(x.allocated_percentage) / 100, 2);
					});
					d.fields_dict.team.grid.refresh();
					const ok = !rows.length || Math.abs(total - 100) <= 0.01;
					d.fields_dict.info.$wrapper.html(
						`<div style="display:flex;gap:18px;flex-wrap:wrap;margin-bottom:6px;font-size:13px">
							<span>${__('Amount eligible for commission')}: <b>${format_currency(base, frm.doc.company_currency || frm.doc.currency)}</b></span>
							<span>${__('Total Contribution')}: <b style="color:${ok ? 'var(--green-600,#16a34a)' : 'var(--red-600,#dc2626)'}">${total.toFixed(2)}%</b></span>
							${frm.doc.docstatus === 1 ? '<span class="text-muted">' + __('Submitted — changes are saved without amending the document.') + '</span>' : ''}
							${!can_edit ? '<span class="text-muted">' + __('Read only — you do not have permission to change it.') + '</span>' : ''}
						</div>`);
				}
				d.show();
				show_total();
				d.fields_dict.team.grid.wrapper.on('change', 'input', () => setTimeout(show_total, 50));
			},
		});
	}

	['Sales Order', 'Sales Invoice'].forEach(dt => frappe.ui.form.on(dt, { refresh: add_button }));
})();
