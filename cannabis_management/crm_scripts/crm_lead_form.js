class CRMLead {
  async onLoad() {
    await this.sobActions()
  }

  async sobActions() {
    const ctx = { call: this.call, toast: this.toast, createDialog: this.createDialog, router: this.router }
    const st = await this.call(SOB + 'sales_board_status', { name: this.doc.name })
    const open = { label: __('Open on Sales Board'), icon: 'external-link', onClick: () => window.open(st.url, '_blank') }
    const send = { label: __('Send to Sales Board'), icon: 'send', onClick: () => sobSend([this.doc.name], { ...ctx, done: () => this.sobActions() }) }
    // on the Leads board only (pulled as a lead card): open it there, or send it as a deal
    const board = st.deal ? [open] : st.account ? [open, send] : [send]
    this.actions = [
      ...board,
      { group: __('Merge'), hideLabel: true, items: [{ label: __('Merge with…'), icon: 'git-merge', onClick: () => this.mergeWith(ctx) }] },
    ]
  }

  // Duplicate hint: another open lead with the same email, phone or organization
  async onSave() {
    const d = await this.call(SOB + 'possible_duplicates', { name: this.doc.name })
    if (!d.length) return
    // CRM saves on every side panel change: show the hint once per set of matches
    const key = 'sob-dup:' + this.doc.name, sig = d.map((x) => x.name).join(',')
    try { if (sessionStorage.getItem(key) === sig) return; sessionStorage.setItem(key, sig) } catch (e) {}
    const ctx = { call: this.call, toast: this.toast, createDialog: this.createDialog, router: this.router }
    this.createDialog({
      title: __('Possible duplicate: {0}', [d[0].title]),
      html: `<ul style="font-size:13px">${d.map((x) => `<li><a href="/crm/leads/${encodeURIComponent(x.name)}" target="_blank">${sobEsc(x.title)}</a> (${sobEsc(x.name)}) · ${__('same')} ${sobEsc(x.matched)}${x.owner_name ? ' · ' + sobEsc(x.owner_name) : ''}</li>`).join('')}</ul>`,
      actions: [{ label: __('Merge'), variant: 'solid', onClick: ({ close }) => { close(); sobMerge([this.doc.name, ...d.map((x) => x.name)], ctx) } }],
    })
  }

  mergeWith(ctx) {
    const picked = new Set()
    const me = this.doc.name
    const id = 'sobmw' + Date.now()
    this.createDialog({
      title: __('Merge with…'),
      size: 'xl',
      html: `<input id="${id}_q" class="form-input w-full" placeholder="${__('Search by name, organization, email or phone')}" autocomplete="off">
        <div id="${id}_r" style="margin-top:8px;max-height:45vh;overflow:auto;font-size:13px"></div>`,
      actions: [{
        label: __('Next'), variant: 'solid',
        onClick: ({ close }) => {
          if (!picked.size) return ctx.toast.warning(__('Pick at least one lead.'))
          close()
          sobMerge([me, ...picked], ctx)
        },
      }],
    })
    let t
    const bind = () => {
      const q = document.getElementById(id + '_q'), out = document.getElementById(id + '_r')
      if (!q) return setTimeout(bind, 50)
      q.focus()
      q.addEventListener('input', () => {
        clearTimeout(t)
        t = setTimeout(async () => {
          const rows = await ctx.call(SOB + 'search_leads', { txt: q.value, exclude: me })
          out.innerHTML = rows.map((r) => `<label style="display:flex;gap:8px;padding:4px 0"><input type="checkbox" value="${sobEsc(r.name)}"${picked.has(r.name) ? ' checked' : ''}>
            <span><b>${sobEsc(r.organization || r.lead_name || r.name)}</b> ${sobEsc(r.lead_name || '')} · ${sobEsc(r.email || '')} · ${sobEsc(r.status || '')} <span style="color:#888">${sobEsc(r.name)}</span></span></label>`).join('')
            || `<p style="color:#888">${__('No leads found')}</p>`
        }, 250)
      })
      out.addEventListener('change', (e) => { if (e.target.checked) picked.add(e.target.value); else picked.delete(e.target.value) })
    }
    bind()
  }
}
