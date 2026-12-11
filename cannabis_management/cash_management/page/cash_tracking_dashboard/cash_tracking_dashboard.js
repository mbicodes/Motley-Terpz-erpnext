var ctd_vault_seq = 0;
function vault_svg(cls) {
	var id = 'ctdGold' + (++ctd_vault_seq);
	return `<svg class="ctd-vault-logo ${cls || ''}" viewBox="0 0 64 64" aria-hidden="true">
		<defs><linearGradient id="${id}" x1="0" y1="0" x2="1" y2="1">
			<stop offset="0" stop-color="#fde68a"/><stop offset=".5" stop-color="#d4a72c"/><stop offset="1" stop-color="#8a6512"/>
		</linearGradient></defs>
		<rect x="5" y="5" width="54" height="50" rx="9" fill="#1f2430" stroke="url(#${id})" stroke-width="3"/>
		<rect x="11" y="55" width="10" height="5" rx="2" fill="url(#${id})"/>
		<rect x="43" y="55" width="10" height="5" rx="2" fill="url(#${id})"/>
		<circle cx="30" cy="30" r="15" fill="#2b3240" stroke="url(#${id})" stroke-width="2.5"/>
		<g stroke="url(#${id})" stroke-width="2.5" stroke-linecap="round">
			<line x1="30" y1="18" x2="30" y2="42"/><line x1="18" y1="30" x2="42" y2="30"/>
			<line x1="21.5" y1="21.5" x2="38.5" y2="38.5"/><line x1="38.5" y1="21.5" x2="21.5" y2="38.5"/>
		</g>
		<circle cx="30" cy="30" r="4.5" fill="url(#${id})"/>
		<rect x="50" y="19" width="4" height="22" rx="2" fill="url(#${id})"/>
	</svg>`;
}

frappe.pages['cash-tracking-dashboard'].on_page_load = function (wrapper) {
	var page = frappe.ui.make_app_page({
		parent: wrapper,
		title: 'Cash Tracking',
		single_column: true
	});

	wrapper.page = page;
	var state = {
		tracker: 'personal',
		person: '',
		is_admin: false,
		can_mark_processed: false,
		from_date: '',
		to_date: '',
		rows: [],
		col_filters: {},
		shown: []
	};
	page._state = state;

	page.main.html(`
		<div class="ctd-container">
			<div class="ctd-header">
				<div class="ctd-heading">
					<h2 class="ctd-title">Cash Tracking</h2>
					<p class="ctd-subtitle" id="ctd-subtitle">Cash entries</p>
				</div>
				<div class="ctd-safe-title">
					${vault_svg('ctd-safe-title-logo')}
					<div>
						<h2 class="ctd-safe-name">The Safe</h2>
						<p class="ctd-safe-sub">Cash going into and coming out of the safe</p>
					</div>
				</div>
				<div class="ctd-actions">
					<button class="ctd-refresh ctd-new" id="ctd-new-motley" title="New Motley Cash Tracking" style="display:none;">
						<span class="ctd-refresh-icon">&#43;</span> Motley Cash
					</button>
					<button class="ctd-refresh ctd-new" id="ctd-new-tsbc" title="New TSBC Cash Tracking" style="display:none;">
						<span class="ctd-refresh-icon">&#43;</span> TSBC Cash
					</button>
					<button class="ctd-refresh ctd-new ctd-new-safe" id="ctd-new-safe" title="New Safe Cash Tracking" style="display:none;">
						${vault_svg('ctd-btn-logo')} <span class="ctd-refresh-icon">&#43;</span> Safe Cash
					</button>
					<button class="ctd-refresh ctd-new ctd-new-loan" id="ctd-new-loan" title="New Loan" style="display:none;">
						<span class="ctd-refresh-icon">&#43;</span> Loan
					</button>
					<button class="ctd-refresh ctd-new" id="ctd-new-personal" title="New Personal Cash Tracking">
						<span class="ctd-refresh-icon">&#43;</span> Personal Cash
					</button>
					<button class="ctd-refresh" id="ctd-export" title="Export the rows shown to CSV (receipts not included)">
						<span class="ctd-refresh-icon">&#8615;</span> Export CSV
					</button>
					<button class="ctd-refresh" id="ctd-refresh" title="Refresh">
						<span class="ctd-refresh-icon">&#8635;</span> Refresh
					</button>
				</div>
			</div>

			<div class="ctd-filter-bar">
				<div class="ctd-filter-group">
					<label class="ctd-label">Tracker</label>
					<div class="ctd-toggle" id="ctd-tracker-toggle">
						<button class="ctd-toggle-btn" data-val="motley" id="ctd-toggle-motley" style="display:none;">Motley</button>
						<button class="ctd-toggle-btn" data-val="tsbc" id="ctd-toggle-tsbc" style="display:none;">TSBC</button>
						<button class="ctd-toggle-btn ctd-active" data-val="personal">Personal</button>
					</div>
				</div>
				<div class="ctd-filter-group" id="ctd-person-group">
					<label class="ctd-label">User</label>
					<select id="ctd-person" class="ctd-select"></select>
				</div>
				<div class="ctd-filter-group">
					<label class="ctd-label">From</label>
					<input type="date" id="ctd-from" class="ctd-input" />
				</div>
				<div class="ctd-filter-group">
					<label class="ctd-label">To</label>
					<input type="date" id="ctd-to" class="ctd-input" />
				</div>
				<div class="ctd-filter-group ctd-safe-slot" id="ctd-safe-group" style="display:none;">
					<label class="ctd-label">Vault</label>
					<button class="ctd-safe-btn" id="ctd-toggle-safe" data-val="safe" title="Open the Safe">
						${vault_svg('ctd-safe-btn-logo')}<span>Safe</span>
					</button>
				</div>
				<div class="ctd-filter-group ctd-loan-slot" id="ctd-loan-group" style="display:none;">
					<label class="ctd-label">Loans</label>
					<button class="ctd-loan-btn" id="ctd-toggle-loan" data-val="loan" title="Open the Loan Book">
						<span class="ctd-loan-btn-icon">&#9878;</span><span>Loan Book</span>
					</button>
				</div>
			</div>

			<div class="ctd-cards">
				<div class="ctd-card ctd-card-in">
					<div class="ctd-card-label">Money In</div>
					<div class="ctd-card-value" id="ctd-total-in">$0.00</div>
				</div>
				<div class="ctd-card ctd-card-out">
					<div class="ctd-card-label">Money Out</div>
					<div class="ctd-card-value" id="ctd-total-out">$0.00</div>
				</div>
				<div class="ctd-card ctd-card-net">
					<div class="ctd-card-label">Net</div>
					<div class="ctd-card-value" id="ctd-total-net">$0.00</div>
				</div>
				<div class="ctd-card ctd-card-count">
					<div class="ctd-card-label">Entries</div>
					<div class="ctd-card-value" id="ctd-total-count">0</div>
				</div>
			</div>

			<div class="ctd-pending" id="ctd-pending" style="display:none;">
				<div class="ctd-pending-head">
					<span class="ctd-pending-title">${__('Pending Reimbursements')}</span>
					<span class="ctd-pending-sub" id="ctd-pending-sub"></span>
				</div>
				<table class="ctd-table ctd-pending-table">
					<thead><tr>
						<th>${__('Entry')}</th><th>${__('Person')}</th><th>${__('Business')}</th>
						<th>${__('Date')}</th><th class="ctd-num">${__('Amount')}</th><th class="ctd-num">${__('Days Pending')}</th>
						<th class="ctd-pending-actions-col">${__('Actions')}</th>
					</tr></thead>
					<tbody id="ctd-pending-body"></tbody>
				</table>
				<div class="ctd-pending-empty" id="ctd-pending-empty" style="display:none;">${__('No reimbursement requests are waiting for approval.')}</div>
			</div>

			<div class="ctd-pending ctd-loan-pending" id="ctd-loan-pending" style="display:none;">
				<div class="ctd-pending-head">
					<span class="ctd-pending-title">${__('Pending Loan Repayments')}</span>
					<span class="ctd-pending-sub" id="ctd-loan-pending-sub"></span>
				</div>
				<table class="ctd-table ctd-pending-table">
					<thead><tr>
						<th>${__('Request')}</th><th>${__('Loan')}</th><th>${__('Lender / Borrower')}</th><th>${__('From / Into')}</th>
						<th>${__('Date')}</th><th class="ctd-num">${__('Amount')}</th><th class="ctd-num">${__('Days Pending')}</th>
						<th class="ctd-pending-actions-col">${__('Actions')}</th>
					</tr></thead>
					<tbody id="ctd-loan-pending-body"></tbody>
				</table>
			</div>

			<div class="ctd-loans" id="ctd-loans" style="display:none;">
				<div class="ctd-loan-hero">
					<div>
						<div class="ctd-loan-eyebrow">${__('Loan Book')}</div>
						<h2 class="ctd-loan-title">${__('Loans')}</h2>
						<p class="ctd-loan-sub">${__('Money lent to the business and by the business. Repayments go through the Safe.')}</p>
					</div>
					<div class="ctd-loan-tabs" id="ctd-loan-tabs">
						<button class="ctd-loan-tab ctd-active" data-val="">${__('All')}</button>
						<button class="ctd-loan-tab" data-val="Loan Taken">${__('Taken')}</button>
						<button class="ctd-loan-tab" data-val="Loan Given">${__('Given')}</button>
						<button class="ctd-loan-tab" data-val="closed">${__('Closed')}</button>
					</div>
				</div>
				<div class="ctd-loan-stats" id="ctd-loan-stats"></div>
				<div class="ctd-loan-list" id="ctd-loan-list"></div>
				<div class="ctd-empty" id="ctd-loan-empty" style="display:none;">
					<div>${__('No loans here yet.')}</div>
				</div>
			</div>

			<div class="ctd-table-wrap">
				<table class="ctd-table">
					<thead>
						<tr>
							<th>Date</th>
							<th>ID</th>
							<th>Tracker</th>
							<th class="ctd-col-user">User</th>
							<th>Type</th>
							<th>Transaction Notes</th>
							<th>Business</th>
							<th>Sales Order</th>
							<th class="ctd-num">Money In</th>
							<th class="ctd-num">Money Out</th>
							<th>Status</th>
							<th class="ctd-col-processed">Processed</th>
						</tr>
						<tr class="ctd-filter-row">
							<th><input class="ctd-col-filter" data-key="date" placeholder="Filter"></th>
							<th><input class="ctd-col-filter" data-key="name" placeholder="Filter"></th>
							<th><input class="ctd-col-filter" data-key="tracker" placeholder="Filter"></th>
							<th class="ctd-col-user"><input class="ctd-col-filter" data-key="person" placeholder="Filter"></th>
							<th><input class="ctd-col-filter" data-key="category" placeholder="Filter"></th>
							<th><input class="ctd-col-filter" data-key="notes" placeholder="Filter"></th>
							<th><input class="ctd-col-filter" data-key="business" placeholder="Filter"></th>
							<th><input class="ctd-col-filter" data-key="sales_order" placeholder="Filter"></th>
							<th><input class="ctd-col-filter ctd-num" data-key="money_in" placeholder="e.g. >100" title="Number, or >, <, >=, <=, = followed by a number"></th>
							<th><input class="ctd-col-filter ctd-num" data-key="money_out" placeholder="e.g. >100" title="Number, or >, <, >=, <=, = followed by a number"></th>
							<th><input class="ctd-col-filter" data-key="status" placeholder="Filter"></th>
							<th class="ctd-col-processed">
								<select class="ctd-col-filter" data-key="processed">
									<option value="">All</option>
									<option value="yes">Yes</option>
									<option value="no">No</option>
								</select>
							</th>
						</tr>
					</thead>
					<tbody id="ctd-tbody"></tbody>
				</table>
				<div class="ctd-empty" id="ctd-empty" style="display:none;">
					<div class="ctd-empty-icon">&#128179;</div>
					<div>No cash tracking entries for the selected filters.</div>
				</div>
			</div>
		</div>
	`);

	function fmt_money(v) {
		v = v || 0;
		return (v < 0 ? '-$' : '$') + Math.abs(v).toLocaleString('en-US', {
			minimumFractionDigits: 2, maximumFractionDigits: 2
		});
	}

	function esc(s) { return frappe.utils.escape_html(s == null ? '' : String(s)); }

	function status_badge(s) {
		var cls = 'ctd-badge ctd-badge-' + (s || 'Draft').toLowerCase();
		return '<span class="' + cls + '">' + esc(s || 'Draft') + '</span>';
	}

	function tracker_badge(t) {
		var cls = 'ctd-tag ctd-tag-' + t.toLowerCase();
		return '<span class="' + cls + '">' + esc(t) + '</span>';
	}

	function show_motley(allowed) {
		$('#ctd-toggle-motley').toggle(!!allowed);
		if (!allowed && state.tracker === 'motley') {
			select_tracker('personal');
		}
	}

	function show_tsbc(allowed) {
		$('#ctd-toggle-tsbc').toggle(!!allowed);
		if (!allowed && state.tracker === 'tsbc') {
			select_tracker('personal');
		}
	}

	function show_safe(allowed) {
		$('#ctd-safe-group').toggle(!!allowed);
		if (!allowed && state.tracker === 'safe') {
			select_tracker('personal');
		}
	}

	function select_tracker(val) {
		state.tracker = val;
		$('#ctd-tracker-toggle .ctd-toggle-btn').removeClass('ctd-active');
		$('#ctd-tracker-toggle .ctd-toggle-btn[data-val="' + val + '"]').addClass('ctd-active');
		set_safe_mode(val === 'safe');
		page.main.find('.ctd-container').toggleClass('ctd-loan-mode', val === 'loan');
		$('#ctd-toggle-loan').toggleClass('ctd-loan-on', val === 'loan');
		$('#ctd-loans').toggle(val === 'loan');
		$('.ctd-actions .ctd-new').hide();
		if (val === 'loan' && !state.can_create_loan) return;
		$('#ctd-new-' + val).show();
	}

	function set_safe_mode(on) {
		var $c = page.main.find('.ctd-container');
		var entering = on && !$c.hasClass('ctd-safe-mode');
		$c.toggleClass('ctd-safe-mode', on);
		$('body').toggleClass('ctd-safe-body', on);
		$('#ctd-toggle-safe').toggleClass('ctd-safe-on', on);
		if (entering) play_vault_door($c);
		if (!on) $c.find('.ctd-vault-overlay').remove();
	}

	function play_vault_door($c) {
		if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
		$c.find('.ctd-vault-overlay').remove();
		$c.removeClass('ctd-safe-entering');
		void $c[0].offsetWidth;
		$c.addClass('ctd-safe-entering');
		var $overlay = $(`
			<div class="ctd-vault-overlay" aria-hidden="true">
				<div class="ctd-vault-glow"></div>
				<div class="ctd-vault-frame">
					<div class="ctd-vault-door">
						<div class="ctd-vault-bolts"></div>
						<svg class="ctd-vault-wheel" viewBox="0 0 100 100">
							<circle cx="50" cy="50" r="30" fill="none" stroke="#d4a72c" stroke-width="5"/>
							<g stroke="#e9c766" stroke-width="5" stroke-linecap="round">
								<line x1="50" y1="8" x2="50" y2="92"/><line x1="8" y1="50" x2="92" y2="50"/>
								<line x1="20" y1="20" x2="80" y2="80"/><line x1="80" y1="20" x2="20" y2="80"/>
							</g>
							<circle cx="50" cy="50" r="11" fill="#d4a72c" stroke="#8a6512" stroke-width="2"/>
						</svg>
					</div>
				</div>
				<div class="ctd-vault-caption">Opening the Safe</div>
			</div>`);
		$c.append($overlay);
		setTimeout(function () { $overlay.remove(); }, 2000);
		setTimeout(function () { $c.removeClass('ctd-safe-entering'); }, 3200);
	}

	function processed_cell(r) {
		if (!state.can_mark_processed) return '';
		var checked = r.processed ? ' checked' : '';
		var title = r.processed && r.processed_by
			? esc(r.processed_by) + (r.processed_on ? ' · ' + esc(frappe.datetime.str_to_user(r.processed_on)) : '')
			: __('Mark as processed');
		return '<label class="ctd-processed" title="' + title + '">' +
			'<input type="checkbox" class="ctd-processed-box" data-name="' + esc(r.name) +
			'" data-tracker="' + esc(r.tracker.toLowerCase()) + '"' + checked + '>' +
			'</label>';
	}

	function apply_processed_visibility() {
		$('.ctd-col-processed').toggle(!!state.can_mark_processed);
	}

	function doctype_of(tracker) {
		if (tracker === 'Personal') return 'Personal Cash Tracking';
		if (tracker === 'TSBC') return 'TSBC Cash Tracking';
		if (tracker === 'Safe') return 'Safe Cash Tracking';
		return 'Motley Cash Tracking';
	}

	function render(result) {
		if (typeof result.can_mark_processed !== 'undefined') {
			state.can_mark_processed = !!result.can_mark_processed;
		}
		if (result.tracker && result.tracker !== state.tracker) {
			select_tracker(result.tracker);
		}
		state.rows = result.rows || [];
		draw();
	}

	var FILTER_TEXT = {
		date: function (r) { return (frappe.datetime.str_to_user(r.date) || '') + ' ' + (r.date || ''); },
		name: function (r) { return r.name; },
		tracker: function (r) { return r.tracker; },
		person: function (r) { return r.person || r.user; },
		category: function (r) { return r.category; },
		notes: function (r) { return r.notes; },
		business: function (r) { return r.business; },
		sales_order: function (r) { return r.sales_order; },
		status: function (r) { return r.status; }
	};

	function match_amount(value, query) {
		var m = query.replace(/[$,\s]/g, '').match(/^(>=|<=|>|<|=)?(-?\d*\.?\d+)$/);
		if (!m) return false;
		var n = parseFloat(m[2]), v = flt(value);
		switch (m[1]) {
			case '>': return v > n;
			case '<': return v < n;
			case '>=': return v >= n;
			case '<=': return v <= n;
			default: return v === n;
		}
	}

	function row_matches(r) {
		return Object.keys(state.col_filters).every(function (key) {
			var q = (state.col_filters[key] || '').trim().toLowerCase();
			if (!q) return true;
			if (key === 'money_in' || key === 'money_out') return match_amount(r[key], q);
			if (key === 'processed') return (q === 'yes') === !!r.processed;
			return String(FILTER_TEXT[key](r) || '').toLowerCase().indexOf(q) !== -1;
		});
	}

	function draw() {
		var rows = state.shown = state.rows.filter(row_matches);
		var money_in = 0, money_out = 0;
		rows.forEach(function (r) { money_in += flt(r.money_in); money_out += flt(r.money_out); });
		$('#ctd-total-in').text(fmt_money(money_in));
		$('#ctd-total-out').text(fmt_money(money_out));
		var net = money_in - money_out;
		var $net = $('#ctd-total-net').text(fmt_money(net));
		$net.closest('.ctd-card-net').toggleClass('ctd-negative', net < 0);
		$('#ctd-total-count').text(rows.length);

		var $body = $('#ctd-tbody').empty();
		apply_processed_visibility();
		if (!rows.length) {
			$('#ctd-empty').show();
			return;
		}
		$('#ctd-empty').hide();

		rows.forEach(function (r) {
			var link = '/app/' + frappe.router.slug(doctype_of(r.tracker)) + '/' + encodeURIComponent(r.name);
			var so_cell = r.sales_order
				? '<a href="/app/sales-order/' + encodeURIComponent(r.sales_order) + '" class="ctd-link">' + esc(r.sales_order) + '</a>'
				: '';
			var tr = `
				<tr>
					<td>${esc(frappe.datetime.str_to_user(r.date) || r.date || '')}</td>
					<td><a href="${link}" class="ctd-link">${esc(r.name)}</a></td>
					<td>${tracker_badge(r.tracker)}</td>
					<td class="ctd-col-user">${esc(r.person || r.user || '')}</td>
					<td class="ctd-cat">${esc(r.category || '')}</td>
					<td class="ctd-notes" title="${esc(r.notes || '')}">${esc(r.notes || '')}</td>
					<td>${esc(r.business || '')}</td>
					<td>${so_cell}</td>
					<td class="ctd-num ctd-in">${r.money_in ? fmt_money(r.money_in) : ''}</td>
					<td class="ctd-num ctd-out">${r.money_out ? fmt_money(r.money_out) : ''}</td>
					<td>${status_badge(r.status)}</td>
					<td class="ctd-col-processed">${processed_cell(r)}</td>
				</tr>`;
			$body.append(tr);
		});
		apply_processed_visibility();
	}

	function export_csv() {
		if (!state.shown.length) {
			frappe.msgprint(__('There are no rows to export.'));
			return;
		}
		var processed = state.can_mark_processed;
		var header = ['Date', 'ID', 'Tracker', 'Cash Tracker Person', 'User', 'Employee',
			'Transaction Type', 'Transaction Notes', 'Business', 'Sales Order',
			'Money In', 'Money Out', 'Status'];
		if (processed) header.push('Processed', 'Processed By', 'Processed On');

		var data = [header];
		state.shown.forEach(function (r) {
			var line = [
				frappe.datetime.str_to_user(r.date) || r.date || '', r.name, r.tracker,
				r.person || '', r.user || '', r.employee || '',
				r.category || '', r.notes || '', r.business || '', r.sales_order || '',
				flt(r.money_in), flt(r.money_out), r.status || ''
			];
			if (processed) {
				line.push(r.processed ? 'Yes' : 'No', r.processed_by || '',
					r.processed_on ? frappe.datetime.str_to_user(r.processed_on) : '');
			}
			data.push(line);
		});
		var tracker = { motley: 'Motley', tsbc: 'TSBC', safe: 'Safe' }[state.tracker] || 'Personal';
		frappe.tools.downloadify(data, null,
			'Cash Tracking - ' + tracker + ' - ' + frappe.datetime.get_today());
	}

	function load_pending() {
		var show = state.tracker === 'safe' && state.reimbursement_queue;
		$('#ctd-pending').toggle(!!show);
		if (!show) return;
		frappe.call({
			method: 'cannabis_management.cash_management.page.cash_tracking_dashboard.cash_tracking_dashboard.get_pending_reimbursements',
			callback: function (r) {
				var rows = r.message || [];
				var $b = $('#ctd-pending-body').empty();
				var total = 0;
				state.pending = {};
				rows.forEach(function (p) {
					total += flt(p.amount);
					state.pending[p.name] = p;
					var link = '/app/personal-cash-tracking/' + encodeURIComponent(p.name);
					var actions = p.can_act
						? `<button class="btn btn-xs btn-success ctd-reimb-btn" data-action="Approve" data-name="${esc(p.name)}">${__('Approve')}</button>
						   <button class="btn btn-xs btn-danger ctd-reimb-btn" data-action="Reject" data-name="${esc(p.name)}">${__('Reject')}</button>`
						: '';
					$b.append(`<tr data-name="${esc(p.name)}">
						<td><a href="${link}" class="ctd-link">${esc(p.name)}</a></td>
						<td>${esc(p.person || '')}</td>
						<td>${esc(p.business || '')}</td>
						<td>${esc(frappe.datetime.str_to_user(p.date) || '')}</td>
						<td class="ctd-num">${fmt_money(p.amount)}</td>
						<td class="ctd-num">${esc(p.days_pending)}</td>
						<td class="ctd-pending-actions">${actions}</td>
					</tr>`);
				});
				$('#ctd-pending-empty').toggle(!rows.length);
				$('.ctd-pending-table').toggle(!!rows.length);
				$('#ctd-pending-sub').text(rows.length
					? __('{0} request(s), {1} — not yet deducted from the Safe balance', [rows.length, fmt_money(total)])
					: '');
			}
		});
	}

	function reimbursement_action(name, action, reason) {
		var $btns = $('#ctd-pending-body tr').filter(function () { return $(this).attr('data-name') === name; })
			.find('.ctd-reimb-btn');
		if ($btns.prop('disabled')) return;
		$btns.prop('disabled', true);
		frappe.call({
			method: 'cannabis_management.cash_management.doctype.personal_cash_tracking.personal_cash_tracking.reimbursement_action',
			type: 'POST',
			args: { name: name, action: action, reason: reason || null },
			callback: function (r) {
				var res = r.message || {};
				frappe.msgprint({
					title: action === 'Approve' ? __('Approved') : __('Rejected'),
					message: esc(res.message || ''),
					indicator: action === 'Approve' ? 'green' : 'orange'
				});
				load();
			},
			error: function () { $btns.prop('disabled', false); }
		});
	}

	page.main.on('click', '.ctd-reimb-btn', function () {
		var name = $(this).attr('data-name');
		var action = $(this).attr('data-action');
		var p = (state.pending || {})[name];
		if (!p || $(this).prop('disabled')) return;
		if (action === 'Approve') {
			frappe.confirm(
				__('Approve reimbursement {0} of {1} for {2}? This will post a cash-out from the Safe.',
					[esc(p.name), fmt_money(p.amount), esc(p.person || '')]),
				function () { reimbursement_action(name, 'Approve'); }
			);
			return;
		}
		var d = new frappe.ui.Dialog({
			title: __('Reject Reimbursement'),
			fields: [{ fieldname: 'reason', fieldtype: 'Small Text', label: __('Rejection Reason'), reqd: 1 }],
			primary_action_label: __('Reject'),
			primary_action: function (values) {
				d.hide();
				reimbursement_action(name, 'Reject', values.reason);
			}
		});
		d.show();
	});

	function request_repayment_dialog(loan, preset) {
		preset = preset || {};
		var left = flt(loan.outstanding_amount) - flt(loan.pending_amount);
		var given = loan.loan_type === 'Loan Given';
		var d = new frappe.ui.Dialog({
			title: (given ? __('Request Recovery') : __('Request Repayment')) + ' — ' + loan.name,
			fields: [
				{ fieldtype: 'HTML', options: '<p class="text-muted">' + esc(loan.party_name || '') + ' · ' + __('Left to request') + ': <b>' + fmt_money(left) + '</b></p>' },
				{ fieldname: 'amount', fieldtype: 'Currency', label: __('Amount'), reqd: 1, default: preset.amount || Math.max(0, Math.min(left, flt(loan.monthly_payment) || left)), description: __('Monthly Payment: {0}', [fmt_money(loan.monthly_payment)]) },
				{ fieldname: 'repay_from', fieldtype: 'Select', label: given ? __('Receive Into') : __('Repay From'), reqd: 1,
					options: ['Safe', 'Bank', 'Motley Cash', 'TSBC Cash', 'Personal', 'Other'], default: loan.repay_from || 'Safe',
					description: __('Only Safe posts an entry in the Safe; the others are recorded on the loan.') },
				{ fieldname: 'repay_from_details', fieldtype: 'Data', label: __('Details (bank / account / person)'),
					default: loan.repay_from_details || '', depends_on: "eval:doc.repay_from!='Safe'" },
				{ fieldname: 'notes', fieldtype: 'Small Text', label: __('Notes'), default: preset.notes || '' }
			],
			primary_action_label: __('Send for Approval'),
			primary_action: function (v) {
				frappe.call({
					method: 'cannabis_management.cash_management.doctype.loan_repayment.loan_repayment.request_repayment',
					type: 'POST', freeze: true,
					args: { loan: loan.name, amount: v.amount, notes: v.notes, repay_from: v.repay_from, repay_from_details: v.repay_from_details },
					callback: function (r) {
						d.hide();
						frappe.show_alert({ message: esc((r.message || {}).message || ''), indicator: 'green' }, 5);
						load();
					}
				});
			}
		});
		d.show();
	}

	function loan_schedule(l) {
		var rows = [], left = flt(l.principal_amount), cum = 0;
		var repaid = flt(l.repaid_amount), pending = flt(l.pending_amount);
		var today = frappe.datetime.get_today();
		for (var i = 1; i <= (l.months_to_pay || 0); i++) {
			var pr = Math.min(flt(l.monthly_principal), left);
			left = flt(left - pr, 2);
			var pay = flt(pr + flt(l.monthly_interest), 2);
			var start = cum; cum = flt(cum + pay, 2);
			var due = frappe.datetime.add_months(l.loan_date, i);
			var st;
			if (repaid >= cum - 0.005) st = 'Paid';
			else if (repaid + pending >= cum - 0.005) st = 'Pending Approval';
			else if (repaid > start + 0.005) st = 'Part Paid';
			else st = due < today ? 'Overdue' : 'Upcoming';
			rows.push({ n: i, due: due, principal: pr, interest: flt(l.monthly_interest), payment: pay, balance: left,
				status: st, open_amount: flt(Math.max(0, cum - Math.max(start, repaid + pending)), 2) });
		}
		return rows;
	}

	function open_loan_detail(name) {
		var d = new frappe.ui.Dialog({ title: __('Loan'), size: 'extra-large' });
		d.$wrapper.addClass('ctd-loan-dialog');
		state.detail = { dialog: d, name: name };
		d.onhide = function () { state.detail = null; };
		d.$body.on('click', '[data-ld]', function () {
			var l = (state.loans || []).find(function (x) { return x.name === state.detail.name; });
			if (!l) return;
			var act = $(this).attr('data-ld'), arg = $(this).attr('data-arg');
			if (act === 'pay') {
				var row = loan_schedule(l)[cint(arg) - 1];
				request_repayment_dialog(l, { amount: row.open_amount, notes: __('Month {0} payment (due {1})', [row.n, frappe.datetime.str_to_user(row.due)]) });
			} else if (act === 'custom') {
				request_repayment_dialog(l);
			} else if (act === 'approve' || act === 'reject') {
				var p = (l.repayments || []).find(function (x) { return x.name === arg; });
				state.loan_pending = state.loan_pending || {};
				state.loan_pending[arg] = Object.assign({}, p, { loan_type: l.loan_type, party_name: l.party_name });
				d.$body.find('.ctd-loan-btn-act-proxy').remove();
				var $b = $('<button class="ctd-loan-btn-act" style="display:none">').attr('data-name', arg).attr('data-action', act === 'approve' ? 'Approve' : 'Reject');
				page.main.append($b); $b.trigger('click'); $b.remove();
			} else if (act === 'submit') {
				frappe.confirm(__('Submit loan {0}? It can no longer be edited after this.', [esc(l.name)]), function () {
					frappe.call({ method: 'cannabis_management.cash_management.page.cash_tracking_dashboard.cash_tracking_dashboard.submit_loan', type: 'POST', freeze: true, args: { name: l.name },
						callback: function () { frappe.show_alert({ message: __('Loan submitted'), indicator: 'green' }); load(); } });
				});
			} else if (act === 'spend') {
				spend_dialog(l);
			} else if (act === 'form') {
				frappe.set_route('Form', 'Loan Tracking', l.name);
			}
		});
		render_loan_detail();
		d.show();
	}

	function render_loan_detail() {
		var det = state.detail; if (!det) return;
		var l = (state.loans || []).find(function (x) { return x.name === det.name; });
		var d = det.dialog;
		if (!l) { d.$body.html('<p class="text-muted">' + __('Loan not found.') + '</p>'); return; }
		var taken = l.loan_type === 'Loan Taken';
		var total = flt(l.total_amount);
		var pct = total ? Math.min(100, Math.round(flt(l.repaid_amount) / total * 100)) : 0;
		d.set_title((taken ? __('Loan taken from {0}', [l.party_name]) : __('Loan given to {0}', [l.party_name])) + ' — ' + l.name);
		var sched = loan_schedule(l);
		var next = sched.find(function (r) { return r.status === 'Overdue' || r.status === 'Upcoming' || r.status === 'Part Paid'; });
		var submitted = l.docstatus === 1;
		var sched_html = sched.map(function (r) {
			var btn = submitted && next && r.n === next.n && r.open_amount > 0
				? '<button class="btn btn-xs btn-primary" data-ld="pay" data-arg="' + r.n + '">' + (taken ? __('Pay {0}', [fmt_money(r.open_amount)]) : __('Receive {0}', [fmt_money(r.open_amount)])) + '</button>' : '';
			return '<tr class="ctd-ld-' + r.status.toLowerCase().replace(/\s+/g, '-') + '"><td>' + r.n + '</td><td>' + esc(frappe.datetime.str_to_user(r.due)) + '</td>' +
				'<td class="ctd-num">' + fmt_money(r.principal) + '</td><td class="ctd-num">' + fmt_money(r.interest) + '</td>' +
				'<td class="ctd-num"><b>' + fmt_money(r.payment) + '</b></td><td class="ctd-num">' + fmt_money(r.balance) + '</td>' +
				'<td>' + loan_status_badge(r.status) + '</td><td>' + btn + '</td></tr>';
		}).join('');
		var reps = (l.repayments || []).map(function (p) {
			var acts = p.can_act
				? '<button class="btn btn-xs btn-success" data-ld="approve" data-arg="' + esc(p.name) + '">' + __('Approve') + '</button> ' +
				  '<button class="btn btn-xs btn-danger" data-ld="reject" data-arg="' + esc(p.name) + '">' + __('Reject') + '</button>'
				: (p.safe_entry ? esc(p.safe_entry) : esc(p.rejection_reason || ''));
			return '<tr><td>' + esc(p.name) + '</td><td>' + esc(frappe.datetime.str_to_user(p.request_date) || '') + '</td>' +
				'<td class="ctd-num">' + fmt_money(p.amount) + '</td><td>' + esc((p.repay_from || 'Safe') + (p.repay_from_details ? ' · ' + p.repay_from_details : '')) + '</td>' +
				'<td>' + loan_status_badge(p.status) + '</td><td>' + esc(p.requested_by_name || '') + '</td><td>' + esc(p.notes || '') + '</td><td>' + acts + '</td></tr>';
		}).join('');
		var exp_rows = (l.expenses || []).map(function (e) {
			var tail = [];
			if (e.safe_entry) tail.push(esc(e.safe_entry));
			if (e.receipt) tail.push('<a class="ctd-link" target="_blank" href="' + encodeURI(e.receipt) + '">' + __('Receipt') + '</a>');
			return '<tr><td>' + esc(e.name) + (e.docstatus === 0 ? ' (' + __('Draft') + ')' : '') + '</td><td>' + esc(frappe.datetime.str_to_user(e.expense_date) || '') + '</td>' +
				'<td>' + esc(e.description || '') + '</td><td>' + esc(e.vendor || '') + '</td><td>' + esc(e.category || '') + '</td>' +
				'<td>' + esc((e.paid_from || '') + (e.paid_from_details ? ' · ' + e.paid_from_details : '')) + '</td>' +
				'<td class="ctd-num">' + fmt_money(e.amount) + '</td><td>' + tail.join(' · ') + '</td></tr>';
		}).join('');
		d.$body.html(`
			<div class="ctd-ld">
				<div class="ctd-ld-head ${taken ? 'ctd-loan-taken' : 'ctd-loan-given'}">
					<div>
						<div class="ctd-loan-kind">${taken ? __('Taken from') : __('Given to')}</div>
						<div class="ctd-ld-party">${esc(l.party_name)}</div>
						<div class="ctd-loan-meta">${esc(l.name)} · ${esc(l.business || '')} · ${__('Started')} ${esc(frappe.datetime.str_to_user(l.loan_date))}</div>
						<div class="ctd-loan-src">${taken ? __('Repay from') : __('Receive into')}: <b>${esc(l.repay_from || 'Safe')}</b>${l.repay_from_details ? ' · ' + esc(l.repay_from_details) : ''}</div>
					</div>
					<div class="ctd-ld-headside">
						${loan_status_badge(l.status)}
						<div class="ctd-ld-out"><span>${__('Outstanding')}</span><b>${fmt_money(submitted ? l.outstanding_amount : total)}</b></div>
					</div>
				</div>
				<div class="ctd-ld-figs">
					<div><span>${__('Loan Amount')}</span><b>${fmt_money(l.principal_amount)}</b></div>
					<div><span>${__('Monthly Principal')}</span><b>${fmt_money(l.monthly_principal)}</b></div>
					<div><span>${__('Monthly Interest')}</span><b>${fmt_money(l.monthly_interest)}</b></div>
					<div class="ctd-loan-pay"><span>${__('Monthly Payment')}</span><b>${fmt_money(l.monthly_payment)}</b></div>
					<div><span>${__('Months')}</span><b>${esc(l.months_to_pay || 0)}</b></div>
					<div><span>${__('Total Interest')}</span><b>${fmt_money(l.interest_amount)}</b></div>
					<div><span>${__('Total Payable')}</span><b>${fmt_money(total)}</b></div>
					<div><span>${taken ? __('Repaid') : __('Recovered')}</span><b>${fmt_money(l.repaid_amount)}</b></div>
					<div><span>${__('Pending Approval')}</span><b>${fmt_money(l.pending_amount)}</b></div>
					${taken ? '<div class="ctd-ld-spentfig"><span>' + __('Spent from Loan') + '</span><b>' + fmt_money(l.spent_amount) + '</b></div><div class="ctd-ld-availfig"><span>' + __('Available to Spend') + '</span><b>' + fmt_money(submitted ? l.available_amount : l.principal_amount) + '</b></div>' : ''}
				</div>
				<div class="ctd-loan-bar"><i style="width:${pct}%"></i></div>
				<div class="ctd-ld-actions">
					${!submitted ? '<span class="text-muted">' + __('This loan is a draft. Submit it to start the schedule.') + '</span> <button class="btn btn-sm btn-primary" data-ld="submit">' + __('Submit Loan') + '</button>' : ''}
					${submitted && next ? '<span>' + __('Next: month {0}, due {1} — {2}', [next.n, frappe.datetime.str_to_user(next.due), fmt_money(next.open_amount)]) + '</span>' : ''}
					${submitted && !next && l.status !== 'Repaid' ? '<span class="text-muted">' + __('All months are paid or waiting for approval.') + '</span>' : ''}
					${submitted && l.status === 'Repaid' ? '<span class="ctd-ld-done">' + __('Fully repaid') + '</span>' : ''}
					<span class="ctd-ld-spacer"></span>
					${submitted && (flt(l.outstanding_amount) - flt(l.pending_amount)) > 0.005 ? '<button class="btn btn-sm btn-default" data-ld="custom">' + __('Other amount') + '</button>' : ''}
					${submitted && taken && flt(l.available_amount) > 0.005 ? '<button class="btn btn-sm btn-success" data-ld="spend">' + __('Buy / Spend from this loan') + '</button>' : ''}
					<button class="btn btn-sm btn-default" data-ld="form">${__('Open full form')}</button>
				</div>
				<h6 class="ctd-ld-h">${__('Payment Schedule')}</h6>
				<div class="ctd-ld-scroll"><table class="ctd-table ctd-ld-table">
					<thead><tr><th>#</th><th>${__('Due Date')}</th><th class="ctd-num">${__('Principal')}</th><th class="ctd-num">${__('Interest')}</th>
						<th class="ctd-num">${__('Payment')}</th><th class="ctd-num">${__('Balance After')}</th><th>${__('Status')}</th><th></th></tr></thead>
					<tbody>${sched_html || '<tr><td colspan="8" class="text-muted">' + __('No schedule') + '</td></tr>'}</tbody>
				</table></div>
				<h6 class="ctd-ld-h">${__('Payments & Requests')}</h6>
				<div class="ctd-ld-scroll"><table class="ctd-table ctd-ld-table">
					<thead><tr><th>${__('Request')}</th><th>${__('Date')}</th><th class="ctd-num">${__('Amount')}</th><th>${__('From / Into')}</th>
						<th>${__('Status')}</th><th>${__('By')}</th><th>${__('Notes')}</th><th>${__('Safe Entry / Action')}</th></tr></thead>
					<tbody>${reps || '<tr><td colspan="8" class="text-muted">' + __('No payments yet.') + '</td></tr>'}</tbody>
				</table></div>
				${taken ? '<h6 class="ctd-ld-h">' + __('Bought with this loan') + '</h6><div class="ctd-ld-scroll"><table class="ctd-table ctd-ld-table"><thead><tr><th>' + __('Entry') + '</th><th>' + __('Date') + '</th><th>' + __('What') + '</th><th>' + __('Vendor') + '</th><th>' + __('Category') + '</th><th>' + __('Paid From') + '</th><th class="ctd-num">' + __('Amount') + '</th><th>' + __('Safe Entry / Receipt') + '</th></tr></thead><tbody>' + (exp_rows || '<tr><td colspan="8" class="text-muted">' + __('Nothing bought with this loan yet.') + '</td></tr>') + '</tbody></table></div>' : ''}
				${l.notes ? '<div class="ctd-ld-notes"><b>' + __('Notes') + ':</b> ' + esc(l.notes) + '</div>' : ''}
			</div>`);
	}

	function spend_dialog(l) {
		var OPTS = ['Safe', 'Bank', 'Motley Cash', 'TSBC Cash', 'Personal', 'Other'];
		var d = new frappe.ui.Dialog({
			title: __('Buy / Spend from loan {0}', [l.name]), size: 'large',
			fields: [
				{ fieldtype: 'HTML', options: '<p class="text-muted">' + esc(l.party_name || '') + ' · ' + __('Available to spend') + ': <b>' + fmt_money(l.available_amount) + '</b></p>' },
				{ fieldname: 'description', fieldtype: 'Small Text', label: __('What are you buying?'), reqd: 1 },
				{ fieldname: 'vendor', fieldtype: 'Data', label: __('Vendor / Paid To') },
				{ fieldname: 'category', fieldtype: 'Select', label: __('Category'),
					options: ['', 'Motley - Hardware', 'Fresh Frozen Procurement', 'Tolling Partner Payment', 'Motley - Packaging', 'Lab Testing', 'Payroll',
						'Lab Consumables', 'Marketing', 'Seeds/Clones for Farm', 'Rent', 'Lab Setup', 'Lab Supplies', 'Loan', 'Other'] },
				{ fieldname: 'cb1', fieldtype: 'Column Break' },
				{ fieldname: 'amount', fieldtype: 'Currency', label: __('Amount'), reqd: 1 },
				{ fieldname: 'expense_date', fieldtype: 'Date', label: __('Date'), reqd: 1, default: frappe.datetime.get_today() },
				{ fieldname: 'paid_from', fieldtype: 'Select', label: __('Paid From'), reqd: 1, options: OPTS, default: 'Safe',
					description: __('Safe = posts a Money Out entry in the Safe.') },
				{ fieldname: 'paid_from_details', fieldtype: 'Data', label: __('Details (bank / account / person)'), depends_on: "eval:doc.paid_from!='Safe'" },
				{ fieldname: 'receipt', fieldtype: 'Attach', label: __('Receipt') }
			],
			primary_action_label: __('Record Purchase'),
			primary_action: function (v) {
				if (flt(v.amount) > flt(l.available_amount) + 0.005) {
					frappe.msgprint(__('Only {0} of this loan is left to spend.', [fmt_money(l.available_amount)]));
					return;
				}
				frappe.call({
					method: 'cannabis_management.cash_management.doctype.loan_expense.loan_expense.create_loan_expense',
					type: 'POST', freeze: true,
					args: { values: Object.assign({ loan: l.name }, v) },
					callback: function (r) {
						d.hide();
						frappe.show_alert({ message: esc((r.message || {}).message || ''), indicator: 'green' }, 6);
						load();
					}
				});
			}
		});
		d.show();
	}

	function new_loan_dialog() {
		var OPTS = ['Safe', 'Bank', 'Motley Cash', 'TSBC Cash', 'Personal', 'Other'];
		var d = new frappe.ui.Dialog({
			title: __('New Loan'), size: 'large',
			fields: [
				{ fieldname: 'loan_type', fieldtype: 'Select', label: __('Type'), reqd: 1, options: ['Loan Taken', 'Loan Given'], default: 'Loan Taken',
					description: __('Taken = someone lent to the business. Given = the business lent to someone.') },
				{ fieldname: 'party_name', fieldtype: 'Data', label: __('Lender / Borrower'), reqd: 1 },
				{ fieldname: 'business', fieldtype: 'Link', options: 'Company', label: __('Company'), reqd: 1 },
				{ fieldname: 'cb1', fieldtype: 'Column Break' },
				{ fieldname: 'loan_date', fieldtype: 'Date', label: __('Loan Date'), reqd: 1, default: frappe.datetime.get_today() },
				{ fieldname: 'notes', fieldtype: 'Small Text', label: __('Notes'), reqd: 1 },
				{ fieldname: 'sb1', fieldtype: 'Section Break', label: __('Loan Setup') },
				{ fieldname: 'principal_amount', fieldtype: 'Currency', label: __('Loan Amount'), reqd: 1 },
				{ fieldname: 'monthly_principal', fieldtype: 'Currency', label: __('Monthly Principal'), reqd: 1 },
				{ fieldname: 'monthly_interest', fieldtype: 'Currency', label: __('Monthly Interest') },
				{ fieldname: 'cb2', fieldtype: 'Column Break' },
				{ fieldname: 'calc', fieldtype: 'HTML' },
				{ fieldname: 'sb2', fieldtype: 'Section Break', label: __('Cash & Repayment') },
				{ fieldname: 'repay_from', fieldtype: 'Select', label: __('Repay From / Receive Into'), reqd: 1, options: OPTS, default: 'Safe' },
				{ fieldname: 'repay_from_details', fieldtype: 'Data', label: __('Details (bank / account / person)'), depends_on: "eval:doc.repay_from!='Safe'" },
				{ fieldname: 'cb3', fieldtype: 'Column Break' },
				{ fieldname: 'through_safe', fieldtype: 'Check', label: __('Loan cash went through the Safe'), default: 1,
					description: __('Posts the loan amount to the Safe on submit (Taken = Money In, Given = Money Out).') }
			],
			primary_action_label: __('Create & Submit'),
			primary_action: function (v) { save(v, 1); },
			secondary_action_label: __('Save as Draft'),
			secondary_action: function () { var v = d.get_values(); if (v) save(v, 0); }
		});
		function calc() {
			var v = d.get_values(true) || {};
			var amt = flt(v.principal_amount, 2), mp = flt(v.monthly_principal, 2), mi = flt(v.monthly_interest);
			var months = mp > 0 ? Math.ceil(+(amt / mp).toFixed(6)) : 0;
			d.fields_dict.calc.$wrapper.html(`<div class="ctd-ld-calc">
				<div><span>${__('Monthly Payment')}</span><b>${fmt_money(mp + mi)}</b></div>
				<div><span>${__('Kitne months mein loan pay ho jayega')}</span><b>${months}</b></div>
				<div><span>${__('Total Interest')}</span><b>${fmt_money(mi * months)}</b></div>
				<div><span>${__('Total Payable')}</span><b>${fmt_money(amt + mi * months)}</b></div></div>`);
		}
		['principal_amount', 'monthly_principal', 'monthly_interest'].forEach(function (f) { d.fields_dict[f].df.onchange = calc; });
		function save(v, submit) {
			frappe.call({
				method: 'cannabis_management.cash_management.page.cash_tracking_dashboard.cash_tracking_dashboard.create_loan', type: 'POST', freeze: true,
				args: { values: v, submit: submit },
				callback: function (r) {
					d.hide();
					frappe.show_alert({ message: __('Loan {0} created ({1})', [r.message.name, r.message.status]), indicator: 'green' }, 5);
					state.after_load_open = r.message.name;
					load();
				}
			});
		}
		d.show(); calc();
	}

	function load_loan_pending() {
		var show = state.tracker === 'safe' && state.allow_loans;
		if (!show) { $('#ctd-loan-pending').hide(); return; }
		frappe.call({
			method: 'cannabis_management.cash_management.page.cash_tracking_dashboard.cash_tracking_dashboard.get_pending_loan_repayments',
			callback: function (r) {
				var rows = r.message || [];
				state.loan_pending = {};
				$('#ctd-loan-pending').toggle(rows.length > 0);
				var $b = $('#ctd-loan-pending-body').empty(), out = 0, inn = 0;
				rows.forEach(function (p) {
					state.loan_pending[p.name] = p;
					var taken = p.loan_type === 'Loan Taken';
					if (taken) out += flt(p.amount); else inn += flt(p.amount);
					var acts = p.can_act
						? `<button class="btn btn-xs btn-success ctd-loan-btn-act" data-action="Approve" data-name="${esc(p.name)}">${__('Approve')}</button>
						   <button class="btn btn-xs btn-danger ctd-loan-btn-act" data-action="Reject" data-name="${esc(p.name)}">${__('Reject')}</button>`
						: '';
					$b.append(`<tr data-name="${esc(p.name)}">
						<td><a class="ctd-link" href="/app/loan-repayment/${encodeURIComponent(p.name)}">${esc(p.name)}</a></td>
						<td><a class="ctd-link" href="/app/loan-tracking/${encodeURIComponent(p.loan)}">${esc(p.loan)}</a></td>
						<td>${esc(p.party_name || '')}<div class="ctd-loan-mini">${esc(__('requested by {0}', [p.requested_by_name || '']))}</div></td>
						<td><span class="ctd-loan-dir ${taken ? 'ctd-dir-out' : 'ctd-dir-in'}">${esc((taken ? __('Out of') : __('Into')) + ' ' + (p.repay_from || 'Safe'))}</span>${p.repay_from_details ? '<div class="ctd-loan-mini">' + esc(p.repay_from_details) + '</div>' : ''}</td>
						<td>${esc(frappe.datetime.str_to_user(p.date) || '')}</td>
						<td class="ctd-num">${fmt_money(p.amount)}</td>
						<td class="ctd-num">${esc(p.days_pending)}</td>
						<td class="ctd-pending-actions">${acts}</td>
					</tr>`);
				});
				var parts = [];
				if (out) parts.push(__('{0} to pay out', [fmt_money(out)]));
				if (inn) parts.push(__('{0} to receive', [fmt_money(inn)]));
				$('#ctd-loan-pending-sub').text(parts.join(' · '));
			}
		});
	}

	function loan_action(name, action, reason) {
		var $btns = $('.ctd-loan-btn-act[data-name="' + name + '"]');
		$btns.prop('disabled', true);
		frappe.call({
			method: 'cannabis_management.cash_management.doctype.loan_repayment.loan_repayment.loan_repayment_action',
			type: 'POST',
			args: { name: name, action: action, reason: reason || null },
			callback: function (r) {
				frappe.msgprint({ title: action === 'Approve' ? __('Approved') : __('Rejected'),
					message: esc((r.message || {}).message || ''), indicator: action === 'Approve' ? 'green' : 'orange' });
				load();
			},
			error: function () { $btns.prop('disabled', false); }
		});
	}

	function load_loans() {
		frappe.call({
			method: 'cannabis_management.cash_management.page.cash_tracking_dashboard.cash_tracking_dashboard.get_loans',
			callback: function (r) {
				var m = r.message || {};
				state.loans = m.loans || [];
				state.can_create_loan = !!m.can_create_loan;
				$('#ctd-new-loan').toggle(state.can_create_loan);
				draw_loans();
				if (state.detail && state.detail.dialog && state.detail.dialog.display) render_loan_detail();
				if (state.after_load_open) { var n = state.after_load_open; state.after_load_open = null; open_loan_detail(n); }
			}
		});
	}

	function loan_status_badge(s) {
		return '<span class="ctd-loan-status ctd-ls-' + esc((s || 'Draft').toLowerCase().replace(/\s+/g, '-')) + '">' + esc(s || 'Draft') + '</span>';
	}

	function draw_loans() {
		var tab = state.loan_tab || '';
		var all = state.loans || [];
		var rows = all.filter(function (l) {
			var closed = l.status === 'Repaid';
			if (tab === 'closed') return closed;
			if (closed) return false;
			return !tab || l.loan_type === tab;
		});
		var t = { taken: 0, given: 0, principal: 0, interest: 0, repaid: 0, pending: 0, monthly: 0 };
		all.forEach(function (l) {
			if (l.docstatus !== 1) return;
			if (l.loan_type === 'Loan Taken') t.taken += flt(l.outstanding_amount); else t.given += flt(l.outstanding_amount);
		});
		rows.forEach(function (l) {
			if (l.docstatus !== 1) return;
			t.principal += flt(l.principal_amount); t.interest += flt(l.interest_amount);
			t.repaid += flt(l.repaid_amount); t.pending += flt(l.pending_amount);
			if (l.status !== 'Repaid') t.monthly += flt(l.monthly_payment);
		});
		$('#ctd-loan-stats').html(`
			<div class="ctd-loan-stat ctd-ls-owe"><span>${__('We Owe')}</span><b>${fmt_money(t.taken)}</b><em>${__('outstanding on loans taken')}</em></div>
			<div class="ctd-loan-stat ctd-ls-owed"><span>${__('Owed To Us')}</span><b>${fmt_money(t.given)}</b><em>${__('outstanding on loans given')}</em></div>
			<div class="ctd-loan-stat"><span>${__('Monthly Payments')}</span><b>${fmt_money(t.monthly)}</b><em>${__('due each month, open loans')}</em></div>
			<div class="ctd-loan-stat"><span>${__('Loan Amount')}</span><b>${fmt_money(t.principal)}</b><em>${__('in this view')}</em></div>
			<div class="ctd-loan-stat"><span>${__('Total Interest')}</span><b>${fmt_money(t.interest)}</b><em>${__('in this view')}</em></div>
			<div class="ctd-loan-stat"><span>${__('Repaid / Recovered')}</span><b>${fmt_money(t.repaid)}</b><em>${t.pending ? __('{0} awaiting the Safe', [fmt_money(t.pending)]) : __('nothing pending')}</em></div>`);
		var $list = $('#ctd-loan-list').empty();
		$('#ctd-loan-empty').toggle(!rows.length);
		rows.forEach(function (l) {
			var total = flt(l.total_amount) || (flt(l.principal_amount) + flt(l.interest_amount));
			var pct = total ? Math.min(100, Math.round(flt(l.repaid_amount) / total * 100)) : 0;
			var taken = l.loan_type === 'Loan Taken';
			var paid_m = flt(l.monthly_payment) ? Math.min(l.months_to_pay || 0, Math.floor(flt(l.repaid_amount) / flt(l.monthly_payment) + 1e-6)) : 0;
			var can_request = l.docstatus === 1 && (flt(l.outstanding_amount) - flt(l.pending_amount)) > 0.005;
			var reps = (l.repayments || []).map(function (p) {
				return `<tr><td><a class="ctd-link" href="/app/loan-repayment/${encodeURIComponent(p.name)}">${esc(p.name)}</a></td>
					<td>${esc(frappe.datetime.str_to_user(p.request_date) || '')}</td>
					<td class="ctd-num">${fmt_money(p.amount)}</td>
					<td>${loan_status_badge(p.status)}</td>
					<td>${esc(p.requested_by_name || '')}</td>
					<td>${esc((p.repay_from || 'Safe') + (p.repay_from_details ? ' · ' + p.repay_from_details : ''))}</td>
					<td>${p.safe_entry ? '<a class="ctd-link" href="/app/safe-cash-tracking/' + encodeURIComponent(p.safe_entry) + '">' + esc(p.safe_entry) + '</a>' : esc(p.rejection_reason || '')}</td></tr>`;
			}).join('');
			$list.append(`
				<div class="ctd-loan-card ${taken ? 'ctd-loan-taken' : 'ctd-loan-given'}" data-name="${esc(l.name)}" title="${__('Click to open the loan')}">
					<div class="ctd-loan-main">
						<div class="ctd-loan-who">
							<span class="ctd-loan-kind">${taken ? __('Taken from') : __('Given to')}</span>
							<span class="ctd-loan-party">${esc(l.party_name || '')}</span>
							<span class="ctd-loan-meta"><a class="ctd-link" href="/app/loan-tracking/${encodeURIComponent(l.name)}">${esc(l.name)}</a> · ${esc(l.business || '')} · ${esc(frappe.datetime.str_to_user(l.loan_date) || '')}</span>
							<span class="ctd-loan-src">${taken ? __('Repay from') : __('Receive into')}: <b>${esc(l.repay_from || 'Safe')}</b>${l.repay_from_details ? ' · ' + esc(l.repay_from_details) : ''}</span>
							${taken && l.docstatus === 1 ? '<span class="ctd-loan-spent">' + __('Spent') + ': <b>' + fmt_money(l.spent_amount) + '</b> · ' + __('Available') + ': <b>' + fmt_money(l.available_amount) + '</b></span>' : ''}
						</div>
						<div class="ctd-loan-figs">
							<div><span>${__('Loan Amount')}</span><b>${fmt_money(l.principal_amount)}</b></div>
							<div><span>${__('Monthly Principal')}</span><b>${fmt_money(l.monthly_principal)}</b></div>
							<div><span>${__('Monthly Interest')}</span><b>${fmt_money(l.monthly_interest)}</b></div>
							<div class="ctd-loan-pay"><span>${__('Monthly Payment')}</span><b>${fmt_money(l.monthly_payment)}</b></div>
							<div><span>${__('Months')}</span><b>${esc(paid_m)} / ${esc(l.months_to_pay || 0)}</b></div>
							<div><span>${__('Total Payable')}</span><b>${fmt_money(total)}</b></div>
							<div class="ctd-loan-out"><span>${__('Outstanding')}</span><b>${fmt_money(l.docstatus === 1 ? l.outstanding_amount : total)}</b></div>
						</div>
						<div class="ctd-loan-side">
							${loan_status_badge(l.status)}
							${can_request ? '<button class="btn btn-xs btn-primary ctd-loan-request" data-name="' + esc(l.name) + '">' + (taken ? __('Request Repayment') : __('Request Recovery')) + '</button>' : ''}
						</div>
					</div>
					<div class="ctd-loan-bar"><i style="width:${pct}%"></i></div>
					<div class="ctd-loan-foot">
						<span>${esc(__('{0}% repaid', [pct]))}${l.months_to_pay ? ' · ' + esc(__('{0} month(s) left', [Math.max(0, (l.months_to_pay || 0) - paid_m)])) : ''}${flt(l.pending_amount) ? ' · ' + esc(__('{0} pending approval', [fmt_money(l.pending_amount)])) : ''}</span>
						${reps ? '<button class="btn btn-xs btn-default ctd-loan-toggle">' + __('History') + ' (' + (l.repayments || []).length + ')</button>' : ''}
					</div>
					${reps ? '<div class="ctd-loan-history"><table class="ctd-table"><thead><tr><th>' + __('Request') + '</th><th>' + __('Date') + '</th><th class="ctd-num">' + __('Amount') + '</th><th>' + __('Status') + '</th><th>' + __('By') + '</th><th>' + __('From / Into') + '</th><th>' + __('Safe Entry / Reason') + '</th></tr></thead><tbody>' + reps + '</tbody></table></div>' : ''}
				</div>`);
		});
	}

	function load() {
		if (state.tracker === 'loan') {
			$('#ctd-pending, #ctd-loan-pending').hide();
			load_loans();
			return;
		}
		load_pending();
		load_loan_pending();
		frappe.call({
			method: 'cannabis_management.cash_management.page.cash_tracking_dashboard.cash_tracking_dashboard.get_entries',
			args: {
				tracker: state.tracker,
				person: state.person,
				from_date: state.from_date,
				to_date: state.to_date
			},
			freeze: false,
			callback: function (r) {
				if (r.message) { render(r.message); }
			}
		});
	}

	function load_persons() {
		frappe.call({
			method: 'cannabis_management.cash_management.page.cash_tracking_dashboard.cash_tracking_dashboard.get_persons',
			callback: function (r) {
				var data = r.message || {};
				state.is_admin = !!data.is_admin;
				state.allow_motley = !!data.allow_motley;
				show_motley(state.allow_motley);
				state.allow_tsbc = !!data.allow_tsbc;
				show_tsbc(state.allow_tsbc);
				state.allow_safe = !!data.allow_safe;
				state.reimbursement_queue = !!data.reimbursement_queue;
				show_safe(state.allow_safe);
				state.allow_loans = !!data.allow_loans;
				state.can_create_loan = !!data.can_create_loan;
				$('#ctd-loan-group').toggle(state.allow_loans);
				if (!state.allow_loans && state.tracker === 'loan') select_tracker('personal');
				else select_tracker(state.tracker);

				var persons = data.persons || [];
				var shared = data.shared || [];
				var $sel = $('#ctd-person').empty();

				if (state.is_admin) {
					$sel.append('<option value="">All Users</option>');
				} else if (shared.length) {
					$sel.append('<option value="">Mine + shared</option>');
				}

				persons.forEach(function (p) {
					var is_shared = shared.indexOf(p.name) !== -1;
					$sel.append('<option value="' + esc(p.name) + '">' +
						esc(p.full_name || p.name) + (is_shared ? ' (shared)' : '') + '</option>');
				});

				if (state.is_admin) {
					$('#ctd-subtitle').text('All users — cash entries');
				} else if (shared.length) {
					$sel.prop('disabled', false);
					state.person = '';
					$sel.val('');
					$('#ctd-subtitle').text('Your cash entries, plus ' + shared.length +
						' shared with you');
				} else {
					if (persons.length) {
						state.person = persons[0].name;
						$sel.val(state.person);
					}
					$sel.prop('disabled', true);
					$('#ctd-subtitle').text('Your cash entries');
				}
				load();
			}
		});
	}

	$('#ctd-toggle-loan').on('click', function () {
		if (!state.allow_loans || state.tracker === 'loan') { return; }
		select_tracker('loan');
		load();
	});
	$('#ctd-new-loan').on('click', function () { new_loan_dialog(); });
	page.main.on('click', '.ctd-loan-tab', function () {
		state.loan_tab = $(this).attr('data-val') || '';
		$('.ctd-loan-tab').removeClass('ctd-active');
		$(this).addClass('ctd-active');
		draw_loans();
	});
	page.main.on('click', '.ctd-loan-request', function () {
		var loan = (state.loans || []).find(function (l) { return l.name === $(this).attr('data-name'); }.bind(this));
		if (loan) request_repayment_dialog(loan);
	});
	page.main.on('click', '.ctd-loan-card', function (e) {
		if ($(e.target).closest('a, button, input').length) return;
		open_loan_detail($(this).attr('data-name'));
	});
	page.main.on('click', '.ctd-loan-toggle', function () {
		$(this).closest('.ctd-loan-card').toggleClass('ctd-open');
	});
	page.main.on('click', '.ctd-loan-btn-act', function () {
		var name = $(this).attr('data-name'), action = $(this).attr('data-action');
		var p = (state.loan_pending || {})[name];
		if (!p || $(this).prop('disabled')) return;
		if (action === 'Approve') {
			var src = p.repay_from || 'Safe';
			var dir = src !== 'Safe' ? __('a payment through {0} (no Safe entry)', [src])
				: (p.loan_type === 'Loan Taken' ? __('a cash-out from the Safe') : __('a cash-in to the Safe'));
			frappe.confirm(__('Approve {0} of {1} for {2}? This will post {3}.', [esc(p.name), fmt_money(p.amount), esc(p.party_name || ''), dir]),
				function () { loan_action(name, 'Approve'); });
			return;
		}
		var d = new frappe.ui.Dialog({
			title: __('Reject Loan Repayment'),
			fields: [{ fieldname: 'reason', fieldtype: 'Small Text', label: __('Rejection Reason'), reqd: 1 }],
			primary_action_label: __('Reject'),
			primary_action: function (v) { d.hide(); loan_action(name, 'Reject', v.reason); }
		});
		d.show();
	});

	$('#ctd-toggle-safe').on('click', function () {
		if (!state.allow_safe || state.tracker === 'safe') { return; }
		select_tracker('safe');
		load();
	});

	$('#ctd-tracker-toggle').on('click', '.ctd-toggle-btn', function () {
		var val = $(this).data('val');
		if (val === 'motley' && !state.allow_motley) { return; }
		if (val === 'tsbc' && !state.allow_tsbc) { return; }
		if (val === 'safe' && !state.allow_safe) { return; }
		select_tracker(val);
		load();
	});

	$('#ctd-person').on('change', function () {
		if ($(this).prop('disabled')) { return; }
		state.person = $(this).val();
		load();
	});

	$('#ctd-from').on('change', function () { state.from_date = $(this).val(); load(); });
	$('#ctd-to').on('change', function () { state.to_date = $(this).val(); load(); });
	page.main.on('change', '.ctd-processed-box', function () {
		var $box = $(this);
		var name = $box.data('name');
		var tracker = $box.data('tracker');
		var value = $box.is(':checked') ? 1 : 0;
		var row = state.rows.find(function (r) { return r.name === name; });

		$box.prop('disabled', true);
		frappe.call({
			method: 'cannabis_management.cash_management.page.cash_tracking_dashboard.cash_tracking_dashboard.set_processed',
			args: { tracker: tracker, name: name, processed: value },
			callback: function (r) {
				$box.prop('disabled', false);
				if (row) {
					row.processed = value;
					row.processed_by = r.message ? r.message.processed_by : null;
				}
				frappe.show_alert({
					message: value ? __('{0} marked processed', [name]) : __('{0} unmarked', [name]),
					indicator: value ? 'green' : 'orange'
				}, 3);
			},
			error: function () {
				$box.prop('disabled', false).prop('checked', !value);
			}
		});
	});

	page.main.on('input change', '.ctd-col-filter', frappe.utils.debounce(function () {
		$('.ctd-col-filter').each(function () {
			state.col_filters[$(this).data('key')] = $(this).val();
		});
		draw();
	}, 200));

	$('#ctd-export').on('click', export_csv);
	$('#ctd-refresh').on('click', function () { load(); });
	$('#ctd-new-motley').on('click', function () { frappe.new_doc('Motley Cash Tracking'); });
	$('#ctd-new-tsbc').on('click', function () { frappe.new_doc('TSBC Cash Tracking'); });
	$('#ctd-new-safe').on('click', function () { frappe.new_doc('Safe Cash Tracking'); });
	$('#ctd-new-personal').on('click', function () { frappe.new_doc('Personal Cash Tracking'); });
	function apply_route_options() {
		var opts = frappe.route_options || {};
		frappe.route_options = null;
		if (opts.tracker && opts.tracker !== 'all') { state.tracker = opts.tracker; }
		if (opts.from_date) { state.from_date = opts.from_date; }
		if (opts.to_date) { state.to_date = opts.to_date; }

		select_tracker(state.tracker);
		$('#ctd-from').val(state.from_date || '');
		$('#ctd-to').val(state.to_date || '');
	}

	$(wrapper).on('hide', function () { $('body').removeClass('ctd-safe-body'); });
	$(wrapper).on('show', function () { $('body').toggleClass('ctd-safe-body', state.tracker === 'safe'); });

	page.apply_route_options = apply_route_options;
	page.reload_data = load;

	apply_route_options();
	load_persons();
};

frappe.pages['cash-tracking-dashboard'].on_page_show = function (wrapper) {
	var page = wrapper.page;
	if (page && page.apply_route_options && frappe.route_options) {
		page.apply_route_options();
		page.reload_data();
	}
};
