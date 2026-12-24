// the list views of the four bank doctypes and Inter Bank Transaction (doctype_list_js in hooks.py)
['7008', '1115', '0521', '6502', ''].forEach(function (bank) {
	frappe.listview_settings[bank ? 'Bank ' + bank + ' Tracking' : 'Inter Bank Transaction'] = {
		onload: function (listview) {
			listview.page.add_inner_button(__('Bank Tracking'), function () {
				frappe.route_options = { bank: bank };
				frappe.set_route('bank-ledger');
			});
		}
	};
});
