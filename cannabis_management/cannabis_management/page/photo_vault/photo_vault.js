// Copyright (c) 2026, alltechvirtual.com and contributors
// Photo Vault — a grid of every item with its photo, or a drop zone where the
// photo is missing. Drop an image on a card (or click it) to upload: the file is
// saved public, attached to the Item, and written to Item.image, so the same
// photo shows when the item is opened. See photo_vault.py.
//
// Wrapped in its own scope: desk page scripts share one window.

(function () {
const METHOD = 'cannabis_management.cannabis_management.page.photo_vault.photo_vault.';
const PAGE_SIZE = 60;
const MAX_MB = 15;

const ICON = {
	camera: '<path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/><circle cx="12" cy="13" r="4"/>',
	upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="M17 8l-5-5-5 5"/><path d="M12 3v12"/>',
	eye: '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z"/><circle cx="12" cy="12" r="3"/>',
	open: '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/><path d="M15 3h6v6"/><path d="M10 14L21 3"/>',
	trash: '<path d="M3 6h18"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/><path d="M10 11v6M14 11v6"/><path d="M9 6V4h6v2"/>',
	more: '<circle cx="12" cy="5" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="12" cy="19" r="1"/>',
	close: '<path d="M18 6L6 18M6 6l12 12"/>',
};

function svg(name, size) {
	return `<svg viewBox="0 0 24 24" width="${size || 16}" height="${size || 16}">${ICON[name]}</svg>`;
}

function esc(value) {
	return frappe.utils.escape_html(value == null ? '' : String(value));
}

frappe.pages['photo-vault'].on_page_load = function (wrapper) {
	const page = frappe.ui.make_app_page({ parent: wrapper, title: __('Photo Vault'), single_column: true });
	$(wrapper).addClass('mg-glass-page');
	wrapper.photo_vault = new PhotoVault(page);
};

frappe.pages['photo-vault'].on_page_show = function (wrapper) {
	if (!wrapper.photo_vault) return;
	wrapper.photo_vault.place_toolbar();
	if (wrapper.photo_vault.loaded) wrapper.photo_vault.refresh_counts();
};

class PhotoVault {
	constructor(page) {
		this.page = page;
		this.state = { view: 'missing', search: '', category: '' };
		this.items = [];
		this.start = 0;
		this.done = false;
		this.busy = false;
		this.can_write = false;
		this.token = 0;

		this.$root = $(`
			<div class="pv mg" data-mg-native="1">
				<div class="mg-bg" aria-hidden="true"><i></i></div>
				<div class="pv-head">
					<div class="pv-head-text">
						<span class="mg-badge accent" data-stat="warehouse">${__('In stock at Main Storage')}</span>
						<p class="pv-lede">${__('Drop a photo on any item to upload it. It is saved as a public image and set as the item’s picture.')}</p>
					</div>
				</div>
				<div class="mg-kpis pv-kpis">
					<div class="mg-kpi"><div class="mg-kpi-label">${__('Items')}</div><div class="mg-kpi-value" data-stat="total">–</div><div class="mg-kpi-sub">${__('in stock')}</div></div>
					<div class="mg-kpi good"><div class="mg-kpi-label">${__('With photo')}</div><div class="mg-kpi-value" data-stat="with">–</div><div class="mg-kpi-sub">${__('ready to show')}</div></div>
					<div class="mg-kpi attn"><div class="mg-kpi-label">${__('Missing')}</div><div class="mg-kpi-value" data-stat="missing">–</div><div class="mg-kpi-sub">${__('need a photo')}</div></div>
					<div class="mg-kpi pv-cover"><div class="mg-kpi-label">${__('Coverage')}</div><div class="mg-kpi-value" data-stat="pct">–</div><div class="pv-bar"><i data-stat="bar"></i></div></div>
				</div>

				<div class="mg-bar pv-toolbar">
					<div class="mg-glass pv-glass">
						<div class="pv-seg" role="tablist">
							<button type="button" data-view="missing" class="mg-chip on" aria-pressed="true">${__('Missing photo')} <span data-count="missing"></span></button>
							<button type="button" data-view="with" class="mg-chip" aria-pressed="false">${__('With photo')} <span data-count="with"></span></button>
							<button type="button" data-view="all" class="mg-chip" aria-pressed="false">${__('All')} <span data-count="total"></span></button>
						</div>
						<span class="mg-sep"></span>
						<input class="mg-in pv-search" type="search" placeholder="${__('Search item code, name or group')}">
						<span class="mg-sep"></span>
						<select class="mg-in pv-cat" aria-label="${__('Category')}"><option value="">${__('All categories')}</option></select>
					</div>
				</div>

				<div class="pv-note pv-hidden"></div>
				<div class="pv-grid"></div>
				<div class="pv-foot">
					<span class="pv-muted pv-shown"></span>
					<button type="button" class="mg-btn pv-more pv-hidden">${__('Load more')}</button>
				</div>
				<div class="pv-sentinel"></div>
				<input type="file" class="pv-file" accept="image/*" hidden>
			</div>`).appendTo(page.main);

		this.page.set_secondary_action(__('Refresh'), () => this.reload());
		this.bind();
		this.reload();

		this.place_toolbar();
		$(window).on('resize.photo_vault', frappe.utils.debounce(() => this.place_toolbar(), 150));
	}

	// The toolbar sticks just under the Desk title row. The theme changes the header's height (and
	// --navbar-height), so the offset is measured rather than assumed; otherwise the bar sticks too far
	// down and covers the first row of cards.
	place_toolbar() {
		const head = this.page.wrapper.closest('.page-container').find('.page-head').get(0)
			|| document.querySelector('.navbar');
		if (!head || !head.offsetParent) return;
		const stick = Math.max(0, Math.round(head.getBoundingClientRect().bottom)) + 8;
		this.$root.get(0).style.setProperty('--pv-stick', stick + 'px');
		this.$root.get(0).style.setProperty('--mg-stick', stick + 'px');
	}

	// ── data ────────────────────────────────────────────────────────────────

	args(start) {
		return Object.assign({}, this.state, { start: start, page_length: PAGE_SIZE });
	}

	reload() {
		this.items = [];
		this.start = 0;
		this.done = false;
		this.token++;
		this.$root.find('.pv-grid').html(this.skeleton(12));
		this.load_more(true);
	}

	load_more(first) {
		if (this.busy || this.done) return;
		this.busy = true;
		const token = this.token;
		this.$root.find('.pv-more').prop('disabled', true);

		frappe
			.xcall(METHOD + 'get_items', this.args(this.start))
			.then((data) => {
				if (token !== this.token) return;
				this.loaded = true;
				this.can_write = data.can_write;
				this.set_counts(data);
				if (first) this.$root.find('.pv-grid').empty();
				this.items = this.items.concat(data.items);
				this.start += data.items.length;
				this.done = data.items.length < PAGE_SIZE;
				this.$root.find('.pv-grid').append(data.items.map((item) => this.card(item)).join(''));
				this.after_render(data);
			})
			.finally(() => {
				if (token === this.token) this.busy = false;
				this.$root.find('.pv-more').prop('disabled', false);
			});
	}

	refresh_counts() {
		frappe.xcall(METHOD + 'get_items', Object.assign(this.args(0), { page_length: 1 })).then((data) => this.set_counts(data));
	}

	set_counts(data) {
		this.counts = data;
		const pct = data.total ? Math.round((data.with_image / data.total) * 100) : 0;
		const fmt = (n) => new Intl.NumberFormat().format(n || 0);
		this.$root.find('[data-stat="total"]').text(fmt(data.total));
		this.$root.find('[data-stat="with"]').text(fmt(data.with_image));
		this.$root.find('[data-stat="missing"]').text(fmt(data.missing));
		this.$root.find('[data-stat="pct"]').text(pct + '%');
		this.$root.find('[data-stat="bar"]').css('width', pct + '%');
		this.$root.find('[data-count="total"]').text(fmt(data.total));
		this.$root.find('[data-count="with"]').text(fmt(data.with_image));
		this.$root.find('[data-count="missing"]').text(fmt(data.missing));
		if (data.warehouse) this.$root.find('[data-stat="warehouse"]').text(__('In stock at {0}', [data.warehouse]));
		if (data.categories) this.set_categories(data.categories);
	}

	// The category dropdown, rebuilt with live counts (search narrows them).
	set_categories(sections) {
		const current = this.state.category;
		const fmt = (n) => new Intl.NumberFormat().format(n || 0);
		let html = `<option value="">${__('All categories')}</option>`;
		sections.forEach((section) => {
			html += `<optgroup label="${esc(section.section)}">`;
			html += `<option value="${esc(section.section)}">${esc(__('All {0}', [section.section]))} (${fmt(section.count)})</option>`;
			section.items.forEach((item) => {
				html += `<option value="${esc(item.label)}">${esc(item.label)} (${fmt(item.count)})</option>`;
			});
			html += '</optgroup>';
		});
		const $select = this.$root.find('.pv-cat').html(html);
		$select.val(current);
	}

	after_render(data) {
		const $grid = this.$root.find('.pv-grid');
		if (!this.items.length) {
			const message =
				this.state.view === 'missing' && !this.state.search
					? __('Every item in stock here has a photo.')
					: __('No items match these filters.');
			$grid.html(`<div class="pv-empty">${message}</div>`);
		}
		this.$root
			.find('.pv-shown')
			.text(this.items.length ? __('Showing {0} of {1}', [this.items.length, data.matched]) : '');
		this.$root.find('.pv-more').toggleClass('pv-hidden', this.done);

		const $note = this.$root.find('.pv-note');
		if (!this.can_write) {
			$note.text(__('You can view photos but not upload them: that needs edit access to Items.')).removeClass('pv-hidden');
		} else {
			$note.addClass('pv-hidden');
		}
	}

	// ── rendering ───────────────────────────────────────────────────────────

	skeleton(n) {
		return Array.from({ length: n }, () => '<div class="pv-card pv-skel"><div class="pv-media"></div><div class="pv-body"><i></i><i></i></div></div>').join('');
	}

	card(item) {
		const has = !!item.image;
		const media = has
			? `<img src="${esc(item.image)}" alt="${esc(item.item_name || item.name)}" loading="lazy" decoding="async">`
			: `<div class="pv-drop">
					${svg('camera', 30)}
					<span>${this.can_write ? __('Drop photo or click to upload') : __('No photo')}</span>
				</div>`;
		const actions = [];
		if (has) actions.push(`<button type="button" data-act="view" title="${__('View full size')}">${svg('eye')}</button>`);
		if (this.can_write) {
			actions.push(`<button type="button" data-act="upload" title="${has ? __('Replace photo') : __('Upload photo')}">${svg('upload')}</button>`);
			actions.push(`<button type="button" data-act="more" title="${__('More upload options (camera, link, library)')}">${svg('more')}</button>`);
			if (has) actions.push(`<button type="button" data-act="remove" title="${__('Remove photo from item')}">${svg('trash')}</button>`);
		}
		actions.push(`<a data-act="open" href="/app/item/${encodeURIComponent(item.name)}" title="${__('Open item')}">${svg('open')}</a>`);

		return `
			<div class="pv-card${has ? ' has-photo' : ' no-photo'}${this.can_write ? ' can-write' : ''}" data-item="${esc(item.name)}">
				<div class="pv-media">${media}
					<div class="pv-progress pv-hidden"><div class="pv-ring"></div><span>0%</span></div>
					<div class="pv-actions">${actions.join('')}</div>
				</div>
				<div class="pv-body">
					<div class="pv-name" title="${esc(item.item_name || item.name)}">${esc(item.item_name || item.name)}</div>
					<div class="pv-meta">
						<span class="pv-code" title="${esc(item.name)}">${esc(item.name)}</span>
						${item.item_group ? `<span class="pv-tag">${esc(item.item_group)}</span>` : ''}
						${item.qty != null ? `<span class="pv-tag is-qty" title="${__('On hand at Main Storage')}">${esc(format_number(item.qty, null, 2).replace(/\.00$/, ''))} ${esc(item.stock_uom || '')}</span>` : ''}
					</div>
				</div>
			</div>`;
	}

	replace_card(item) {
		const index = this.items.findIndex((row) => row.name === item.name);
		if (index !== -1) this.items[index] = item;
		this.$card(item.name).replaceWith(this.card(item));
	}

	$card(name) {
		return this.$root.find('.pv-card').filter(function () {
			return this.getAttribute('data-item') === name;
		});
	}

	// ── upload ──────────────────────────────────────────────────────────────

	pick(name) {
		this.pick_for = name;
		const input = this.$root.find('.pv-file')[0];
		input.value = '';
		input.click();
	}

	upload(name, file) {
		if (!this.can_write) return;
		if (!file || !/^image\//.test(file.type)) {
			frappe.msgprint(__('Please choose an image file (JPG, PNG, WebP, GIF).'));
			return;
		}
		if (file.size > MAX_MB * 1024 * 1024) {
			frappe.msgprint(__('That image is larger than {0} MB.', [MAX_MB]));
			return;
		}

		const $card = this.$card(name);
		const $progress = $card.find('.pv-progress');
		$card.addClass('is-uploading');
		$progress.removeClass('pv-hidden').find('span').text('0%');

		const form = new FormData();
		form.append('file', file, file.name);
		form.append('is_private', 0);
		form.append('doctype', 'Item');
		form.append('docname', name);
		form.append('fieldname', 'image');
		form.append('folder', 'Home/Attachments');
		form.append('optimize', 1);
		form.append('max_width', 1600);
		form.append('max_height', 1600);

		const xhr = new XMLHttpRequest();
		xhr.open('POST', '/api/method/upload_file', true);
		xhr.setRequestHeader('Accept', 'application/json');
		xhr.setRequestHeader('X-Frappe-CSRF-Token', frappe.csrf_token);
		xhr.upload.addEventListener('progress', (event) => {
			if (event.lengthComputable) {
				const pct = Math.round((event.loaded / event.total) * 100);
				$progress.find('span').text(pct + '%');
				$progress.find('.pv-ring').css('--p', pct);
			}
		});
		xhr.onload = () => {
			let body = {};
			try { body = JSON.parse(xhr.responseText || '{}'); } catch (e) { /* not JSON */ }
			if (xhr.status !== 200 || !body.message || !body.message.file_url) {
				this.upload_failed($card, body);
				return;
			}
			this.attach(name, body.message.file_url, $card);
		};
		xhr.onerror = () => this.upload_failed($card, {});
		xhr.send(form);
	}

	attach(name, file_url, $card) {
		frappe
			.xcall(METHOD + 'set_item_image', { item: name, file_url: file_url })
			.then((res) => {
				const item = Object.assign({}, this.items.find((row) => row.name === name) || { name: name }, { image: res.image });
				this.replace_card(item);
				this.bump(+1);
				frappe.show_alert({ message: __('Photo saved for {0}', [item.item_name || name]), indicator: 'green' });
			})
			.catch(() => {
				$card.removeClass('is-uploading').find('.pv-progress').addClass('pv-hidden');
			});
	}

	upload_failed($card, body) {
		$card.removeClass('is-uploading').find('.pv-progress').addClass('pv-hidden');
		let message = __('Upload failed. Please try again.');
		try {
			const server = body._server_messages && JSON.parse(body._server_messages);
			if (server && server.length) message = JSON.parse(server[0]).message || message;
		} catch (e) { /* keep the generic message */ }
		frappe.msgprint({ title: __('Upload failed'), message: message, indicator: 'red' });
	}

	// Camera, web link or a file already in the library, through Frappe's uploader.
	more_options(name) {
		new frappe.ui.FileUploader({
			doctype: 'Item',
			docname: name,
			fieldname: 'image',
			folder: 'Home/Attachments',
			allow_multiple: false,
			make_attachments_public: true,
			restrictions: { allowed_file_types: ['image/*'] },
			on_success: (file) => this.attach(name, file.file_url, this.$card(name)),
		});
	}

	remove(name) {
		const item = this.items.find((row) => row.name === name);
		frappe.confirm(__('Remove the photo from {0}? The file stays in the File manager.', [esc(item.item_name || name)]), () => {
			frappe.xcall(METHOD + 'remove_item_image', { item: name }).then(() => {
				this.replace_card(Object.assign({}, item, { image: null }));
				this.bump(-1);
			});
		});
	}

	// Keep the header numbers in step without a round trip.
	bump(delta) {
		if (!this.counts) return;
		this.counts.with_image = Math.max(0, this.counts.with_image + delta);
		this.counts.missing = Math.max(0, this.counts.total - this.counts.with_image);
		this.set_counts(this.counts);
	}

	view(name) {
		const item = this.items.find((row) => row.name === name);
		if (!item || !item.image) return;
		const dialog = new frappe.ui.Dialog({ title: item.item_name || item.name, size: 'large' });
		dialog.$body.html(`
			<div class="pv-lightbox">
				<img src="${esc(item.image)}" alt="${esc(item.item_name || item.name)}">
				<div class="pv-lightbox-foot">
					<span class="pv-muted">${esc(item.name)}${item.item_group ? ' · ' + esc(item.item_group) : ''}</span>
					<span>
						<a class="btn btn-default btn-sm" href="${esc(item.image)}" target="_blank" rel="noopener">${__('Open image')}</a>
						<a class="btn btn-primary btn-sm" href="/app/item/${encodeURIComponent(item.name)}">${__('Open item')}</a>
					</span>
				</div>
			</div>`);
		dialog.$body.find('a.btn-primary').on('click', (e) => {
			e.preventDefault();
			dialog.hide();
			frappe.set_route('Form', 'Item', item.name);
		});
		dialog.show();
	}

	// ── filters and events ──────────────────────────────────────────────────

	bind() {
		const $root = this.$root;

		$root.on('click', '.pv-seg button', (e) => {
			const view = $(e.currentTarget).attr('data-view');
			if (view === this.state.view) return;
			this.state.view = view;
			$root.find('.pv-seg button').removeClass('on').attr('aria-pressed', 'false');
			$(e.currentTarget).addClass('on').attr('aria-pressed', 'true');
			this.reload();
		});

		$root.on('input', '.pv-search', frappe.utils.debounce((e) => {
			this.state.search = e.target.value.trim();
			this.reload();
		}, 300));

		$root.on('change', '.pv-cat', (e) => {
			this.state.category = e.target.value;
			this.reload();
		});

		$root.on('click', '.pv-more', () => this.load_more());

		$root.on('click', '.pv-actions [data-act]', (e) => {
			const act = e.currentTarget.getAttribute('data-act');
			const name = $(e.currentTarget).closest('.pv-card').attr('data-item');
			if (act === 'open') {
				if (e.ctrlKey || e.metaKey || e.shiftKey || e.button !== 0) return;
				e.preventDefault();
				frappe.set_route('Form', 'Item', name);
				return;
			}
			e.preventDefault();
			e.stopPropagation();
			if (act === 'view') this.view(name);
			else if (act === 'upload') this.pick(name);
			else if (act === 'more') this.more_options(name);
			else if (act === 'remove') this.remove(name);
		});

		// Clicking the photo views it; clicking an empty slot uploads.
		$root.on('click', '.pv-media', (e) => {
			if ($(e.target).closest('.pv-actions').length) return;
			const $card = $(e.currentTarget).closest('.pv-card');
			if ($card.hasClass('is-uploading')) return;
			const name = $card.attr('data-item');
			if ($card.hasClass('has-photo')) this.view(name);
			else if (this.can_write) this.pick(name);
		});

		$root.on('change', '.pv-file', (e) => {
			const file = e.target.files && e.target.files[0];
			if (file && this.pick_for) this.upload(this.pick_for, file);
		});

		// Drag and drop straight onto a card.
		$root.on('dragenter dragover', '.pv-card.can-write', (e) => {
			e.preventDefault();
			$(e.currentTarget).addClass('is-over');
		});
		$root.on('dragleave dragend', '.pv-card.can-write', (e) => {
			if (!e.currentTarget.contains(e.relatedTarget)) $(e.currentTarget).removeClass('is-over');
		});
		$root.on('drop', '.pv-card.can-write', (e) => {
			e.preventDefault();
			const $card = $(e.currentTarget).removeClass('is-over');
			const files = e.originalEvent.dataTransfer && e.originalEvent.dataTransfer.files;
			if (files && files.length) this.upload($card.attr('data-item'), files[0]);
		});

		// Load the next page as the bottom comes into view.
		if ('IntersectionObserver' in window) {
			this.observer = new IntersectionObserver((entries) => {
				if (entries.some((entry) => entry.isIntersecting) && this.loaded && !this.busy && !this.done) this.load_more();
			}, { rootMargin: '600px' });
			this.observer.observe($root.find('.pv-sentinel')[0]);
		}
	}
}
})();
