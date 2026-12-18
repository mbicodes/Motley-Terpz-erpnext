// Old address of Finish Good Packaging: sends bookmarks and old links to /app/finish-good-packaging.
frappe.pages['vrr-manufacturing'].on_page_show = function () {
	frappe.set_route('finish-good-packaging');
};
