// the list views of the four bank doctypes and Bank Transfer (doctype_list_js in hooks.py)
['7008', '1115', '0521', '6502', ''].forEach(function (bank) {
	frappe.listview_settings[bank ? 'Bank ' + bank + ' Tracking' : 'Bank Transfer'] = {
		onload: function (listview) {
			listview.page.add_inner_button(__('Bank Tracking'), function () {
				frappe.route_options = { bank: bank };
				frappe.set_route('bank-ledger');
			});
		}
	};
});
