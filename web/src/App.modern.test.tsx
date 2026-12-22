import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, test, expect, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import App from './App.modern';

afterEach(() => {
  localStorage.clear();
  cleanup();
  vi.unstubAllGlobals();
});

test('requires login before showing the claims workbench', () => {
  render(<MemoryRouter><App/></MemoryRouter>);
  expect(screen.getByRole('heading', { name: 'Claims operations' })).toBeTruthy();
  expect(screen.getByLabelText('Username')).toBeTruthy();
  expect(screen.getByLabelText('Password')).toBeTruthy();
});

test('explains operations percentiles and labels model spend in USD', async () => {
  localStorage.setItem('claimsense_access_token', 'test-token');
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === 'object' && 'url' in input ? input.url : String(input);
    const path = new URL(url, window.location.origin).pathname;
    const body = path.endsWith('/auth/me')
      ? { username: 'PolicyHandler', role: 'admin' }
      : path.endsWith('/metrics')
        ? {
          runs: 1,
          errors: 0,
          guard_hits: 0,
          cost_usd: 0.0002,
          latency_p50_ms: 2229,
          latency_p95_ms: 2229,
          latency_sample_count: 1,
        }
        : {
          total_claims: 1,
          status_counts: { awaiting_handler_approval: 1 },
          decision_counts: { COVERED: 1 },
          updated_at: '2026-12-22T08:51:00Z',
        };
    return { ok: true, status: 200, json: async () => body } as Response;
  }));

  render(<MemoryRouter initialEntries={['/ops']}><App/></MemoryRouter>);

  expect(await screen.findByText('$0.0002')).toBeTruthy();
  expect(await screen.findByText('95% of recorded runs returned a result or paused within this time; 5% took longer.')).toBeTruthy();
  expect(screen.getByText(/P50 and P95 are equal because there is only one sample/)).toBeTruthy();
  expect(screen.getAllByText('2.23 s')).toHaveLength(2);
});

test('restores a handler-frozen claim without starting another triage run', async () => {
  localStorage.setItem('claimsense_access_token', 'test-token');
  const requests: string[] = [];
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === 'object' && 'url' in input ? input.url : String(input);
    const path = new URL(url, window.location.origin).pathname;
    requests.push(path);
    const body = path.endsWith('/auth/me')
      ? { username: 'PolicyHandler', role: 'admin' }
      : path.endsWith('/workflow-status')
        ? {
          claim_id: 'CLM-TEST-1',
          frozen: true,
          freeze: {
            action: 'approve',
            reviewer: 'PolicyHandler',
            created_at: '2026-12-22T08:51:00Z',
          },
        }
        : path.endsWith('/actions')
          ? [{ idempotency_key: 'approve-thread', action: 'approve', status: 'recorded' }]
          : { claim_id: 'CLM-TEST-1', product: 'MOTOR', claim_type: 'collision' };
    return { ok: true, status: 200, json: async () => body } as Response;
  }));

  render(<MemoryRouter initialEntries={['/claims/CLM-TEST-1']}><App/></MemoryRouter>);

  expect(await screen.findByText('Claim frozen after handler action')).toBeTruthy();
  expect(screen.getByText('This claim is frozen after the handler action: approve.')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Retry' })).toHaveProperty('disabled', true);
  expect(screen.queryByText('AGENT WORKFLOW')).toBeNull();
  expect(requests.some(path => path.endsWith('/triage'))).toBe(false);
});

test('keeps frozen claims visible in the queue without counting them as needing review', async () => {
  localStorage.setItem('claimsense_access_token', 'test-token');
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === 'object' && 'url' in input ? input.url : String(input);
    const path = new URL(url, window.location.origin).pathname;
    const body = path.endsWith('/auth/me')
      ? { username: 'PolicyHandler', role: 'admin' }
      : [{
        claim_id: 'CLM-TEST-5',
        product: 'MOTOR',
        claim_type: 'collision',
        claimed_amount: 50000,
        incident_date: '2026-10-01',
        human_intervention: 'Frozen · approved',
        workflow_frozen: true,
      }];
    return { ok: true, status: 200, json: async () => body } as Response;
  }));

  render(<MemoryRouter initialEntries={['/']}><App/></MemoryRouter>);

  expect(await screen.findByText('Frozen · approved')).toBeTruthy();
  expect(screen.getByText('0')).toBeTruthy();
  expect(screen.getByText('need action')).toBeTruthy();
});

test('filters the queue by the handler next step', async () => {
  localStorage.setItem('claimsense_access_token', 'test-token');
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = typeof input === 'object' && 'url' in input ? input.url : String(input);
    const path = new URL(url, window.location.origin).pathname;
    const body = path.endsWith('/auth/me')
      ? { username: 'PolicyHandler', role: 'admin' }
      : [
        { claim_id: 'CLM-TEST-6', product: 'MOTOR', claim_type: 'collision', claimed_amount: 50000, incident_date: '2026-10-01', human_intervention: 'Handler approval', workflow_frozen: false },
        { claim_id: 'CLM-TEST-7', product: 'MOTOR', claim_type: 'glass_damage', claimed_amount: 12000, incident_date: '2026-10-02', human_intervention: 'Request documents', workflow_frozen: false },
        { claim_id: 'CLM-TEST-8', product: 'MOTOR', claim_type: 'theft', claimed_amount: 90000, incident_date: '2026-10-03', human_intervention: 'Frozen · approved', workflow_frozen: true },
      ];
    return { ok: true, status: 200, json: async () => body } as Response;
  }));

  render(<MemoryRouter initialEntries={['/']}><App/></MemoryRouter>);

  expect(await screen.findByText('CLM-TEST-6')).toBeTruthy();
  expect(screen.getByText('CLM-TEST-7')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Filter by next step'), { target: { value: 'documents' } });
  expect(screen.getByText('CLM-TEST-7')).toBeTruthy();
  expect(screen.queryByText('CLM-TEST-6')).toBeNull();
  expect(screen.queryByText('CLM-TEST-8')).toBeNull();
  expect(screen.getByText('Showing 1 of 3 claims')).toBeTruthy();
});
