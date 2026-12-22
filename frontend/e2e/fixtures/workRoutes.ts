const now = '2026-12-01T02:00:00Z';

const item = (id: number, title: string, extra: object = {}) => ({
  wbs_id: id, project_id: 1, project_name: 'Harbour Bridge Upgrade', wbs_code: `1.${id}`, wbs_title: title, approval_status: 'submitted',
  submitted_by: 'sam', rejection_comment: null, total_pert: 12500, updated_at: now, ...extra,
});

export const myWork = {
  to_approve: { items: [item(1, 'Site establishment'), item(2, 'Piling')], total: 2 },
  returned: {
    items: [item(3, 'Deck replacement', { approval_status: 'rejected', rejection_comment: 'Quote is out of date' })],
    total: 1,
  },
  no_estimate: { items: [item(4, 'Landscaping', { approval_status: 'draft', submitted_by: null, total_pert: 0 })], total: 1 },
};

const snapshot = (id: number, name: string, reason: string, total_pert: number) => ({ id, name, reason, created_by: 'sam', total_pert, created_at: now });
const side = (name: string, total_pert: number) => ({
  name, total_pert, confidence_80_low: total_pert * 0.9, confidence_80_high: total_pert * 1.1, risk_exposure: 5000,
});

/** My Work and estimate snapshots. */
export const workRoutes: Record<string, unknown> = {
  'GET /my-work': myWork,
  'POST /approvals/bulk': {
    results: [
      { wbs_id: 1, ok: true, error: null },
      { wbs_id: 2, ok: false, error: 'This item is no longer waiting for approval' },
    ],
    succeeded: 1,
    failed: 1,
  },
  'GET /projects/1/snapshots': { items: [snapshot(2, 'Tender submission', 'manual', 100000), snapshot(1, 'Before import', 'import', 80000)], total: 2 },
  'POST /projects/1/snapshots': snapshot(3, 'Final offer', 'manual', 120000),
  'GET /projects/1/snapshots/compare': {
    before: side('Tender submission', 100000),
    after: side('Current estimate', 120000),
    change: 20000,
    items: [
      { wbs_id: 2, wbs_code: '1.2', wbs_title: 'Piling', kind: 'changed', before: 40000, after: 55000, change: 15000 },
      { wbs_id: 9, wbs_code: '1.9', wbs_title: 'Drainage', kind: 'added', before: 0, after: 5000, change: 5000 },
    ],
  },
};
