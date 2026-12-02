function setupList({ call, toast, $dialog, router, list }) {
  const ctx = { call, toast, createDialog: $dialog, router }
  return {
    bulk_actions: [
      {
        label: __('Send to Sales Board'),
        onClick: ({ selections, unselectAll }) =>
          sobSend(Array.from(selections), { ...ctx, done: () => { unselectAll(); list.reload() } }),
      },
      {
        label: __('Merge Leads'),
        onClick: ({ selections, unselectAll }) => {
          const names = Array.from(selections)
          if (names.length < 2) return toast.warning(__('Select at least two leads to merge.'))
          unselectAll()
          sobMerge(names, ctx)
        },
      },
    ],
  }
}
