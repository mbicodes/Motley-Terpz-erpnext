// Sales Operation Board Update #3: shared by the CRM Lead form and list scripts (installed by crm_bridge.install)
const SOB = 'cannabis_management.crm_bridge.'
const sobEsc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])

async function sobSend(names, { call, toast, done }) {
  const r = await call(SOB + 'send_to_sales_board', { names })
  const created = r.created || [], skipped = r.skipped || []
  if (created.length === 1) {
    toast.success(__('Sent to Sales Board as {0}', [created[0].deal]))
    window.open(created[0].url, '_blank')
  } else if (created.length) {
    toast.success(__('{0} leads sent to Sales Board', [created.length]))
  }
  skipped.forEach((s) => toast.warning(`${s.lead}: ${s.reason}${s.deal ? ' (' + s.deal + ')' : ''}`))
  done && done(r)
  return r
}

async function sobMerge(names, { call, toast, createDialog, router }) {
  const p = await call(SOB + 'merge_preview', { names })
  const leads = p.leads
  const head = leads.map((l) => `<th style="padding:4px 8px;text-align:left">${sobEsc(l.title)}<div style="font-weight:normal;color:#888">${sobEsc(l.name)}</div></th>`).join('')
  const rows = p.fields.map((f) => `<tr><td style="padding:4px 8px;color:#666">${sobEsc(f.label)}</td>${f.values.map((v, i) =>
    `<td style="padding:4px 8px"><label style="display:flex;gap:6px;align-items:flex-start"><input type="radio" name="sobkeep_${f.fieldname}" value="${sobEsc(leads[i].name)}"${i === f.default ? ' checked' : ''}>
     <span>${v ? sobEsc(v) : '<span style="color:#aaa">—</span>'}</span></label></td>`).join('')}</tr>`).join('')
  const deals = p.deals.length ? `<p style="margin-top:8px;color:#b45309">${__('On the Sales Board: {0}. The deal will link to the new lead.', [p.deals.join(', ')])}</p>` : ''
  createDialog({
    title: __('Merge Leads'),
    size: '4xl',
    html: `<div style="overflow:auto;max-height:60vh"><table style="width:100%;font-size:13px"><thead><tr><th style="padding:4px 8px;text-align:left">${__('Keep')}</th>${head}</tr></thead><tbody>${rows}</tbody></table></div>
      <p style="margin-top:8px">${__('Co-owners: everyone who owned or co-owned any of these leads.')}</p>${deals}
      <p style="margin-top:8px;font-weight:600;color:#b91c1c">${__('The selected leads will be deleted after merging.')}</p>`,
    actions: [{
      label: __('Merge'), variant: 'solid', theme: 'red',
      onClick: async ({ close }) => {
        const choices = {}
        p.fields.forEach((f) => {
          const el = document.querySelector(`input[name="sobkeep_${f.fieldname}"]:checked`)
          if (el) choices[f.fieldname] = el.value
        })
        const r = await call(SOB + 'merge_leads', { names, choices })
        close()
        toast.success(__('Leads merged into {0}', [r.name]))
        if (r.warning) toast.warning(r.warning)
        router.push({ name: 'Lead', params: { leadId: r.name } })
      },
    }],
  })
}
