import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, Route, Routes, useParams } from 'react-router-dom';
import { Activity, AlertTriangle, ArrowLeft, Check, ChevronRight, CircleGauge, FileText, RotateCcw, Search, ShieldCheck, Square, UserCheck, X } from 'lucide-react';

type Claim = {
  claim_id: string;
  product: string;
  claim_type: string;
  claimed_amount?: number;
  incident_date: string;
  status: string;
  human_intervention?: string;
  vehicle?: { make_model: string; registration: string; age_years: number };
};

type Result = {
  claim_id: string;
  decision: string;
  payout_amount: number;
  payout_breakdown: Record<string, number | null>;
  cited_clauses: string[];
  primary_clause: string;
  status: string;
  thread_id: string;
  rationale: string;
  missing_documents: string[];
  fraud_indicators: string[];
};

const API = import.meta.env.VITE_API_BASE_URL || '/api';
const formatInr = (amount: number | null | undefined = 0) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(amount ?? 0);

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div className="shell">
      <aside className="rail">
        <Link className="brand" to="/"><span className="brand-mark">AG</span><div><b>Aster General</b><small>Claims operations</small></div></Link>
        <nav>
          <Link to="/"><Activity size={18}/><span>Claims queue</span></Link>
          <Link to="/ops"><CircleGauge size={18}/><span>Operations</span></Link>
        </nav>
        <div className="handler"><span>RS</span><div><b>Rahul Sharma</b><small>Licensed handler</small></div></div>
      </aside>
      <main>{children}</main>
    </div>
  );
}

function Queue() {
  const [claims, setClaims] = useState<Claim[]>([]);
  const [product, setProduct] = useState('MOTOR');
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    fetch(`${API}/claims${product === 'ALL' ? '' : `?product=${product}`}`)
      .then(response => response.json())
      .then(rows => setClaims(rows))
      .catch(() => setClaims([]))
      .finally(() => setLoading(false));
  }, [product]);

  const visible = useMemo(() => claims
    .filter(claim => `${claim.claim_id} ${claim.claim_type} ${claim.product}`.toLowerCase().includes(search.toLowerCase()))
    .sort((a, b) => a.claim_id.localeCompare(b.claim_id)), [claims, search]);
  const interventionCount = claims.filter(claim => claim.human_intervention).length;

  return (
    <Shell>
      <header className="topbar"><div><p className="kicker">Claims operations</p><h1>Open claims</h1></div><div className="topbar-summary"><span><b>{claims.length}</b> open</span><span><b>{interventionCount}</b> need review</span><button className="avatar">RS</button></div></header>
      <section className="workspace">
        <div className="toolbar"><div className="segmented"><button className={product === 'MOTOR' ? 'active' : ''} onClick={() => setProduct('MOTOR')}>MOTOR focus</button><button className={product === 'ALL' ? 'active' : ''} onClick={() => setProduct('ALL')}>All products</button></div><label className="search"><Search size={16}/><input value={search} onChange={event => setSearch(event.target.value)} placeholder="Search claim or type"/></label></div>
        <div className="queue-table">
          <div className="queue-head"><span>CLAIM</span><span>TYPE</span><span>CLAIMED</span><span>INCIDENT</span><span>HUMAN INTERVENTION</span><span/></div>
          {loading ? <div className="empty-row">Loading open claims...</div> : visible.map(claim => (
            <Link className="queue-row" to={`/claims/${claim.claim_id}`} key={claim.claim_id}>
              <div><b>{claim.claim_id}</b><small>{claim.product}</small></div>
              <span>{claim.claim_type.replaceAll('_', ' ')}</span>
              <strong>{formatInr(claim.claimed_amount)}</strong>
              <span>{claim.incident_date}</span>
              <span className={`intervention ${claim.human_intervention?.toLowerCase().replaceAll(' ', '-')}`}>{claim.human_intervention || 'Review required'}</span>
              <ChevronRight size={18}/>
            </Link>
          ))}
          {!loading && visible.length === 0 && <div className="empty-row">No claims match this view.</div>}
        </div>
      </section>
    </Shell>
  );
}

function Detail() {
  const { claimId } = useParams();
  const [claim, setClaim] = useState<any>(null);
  const [events, setEvents] = useState<Array<{event:string; data:any}>>([]);
  const [result, setResult] = useState<Result | null>(null);
  const [reviewer, setReviewer] = useState('');
  const [note, setNote] = useState('');
  const [override, setOverride] = useState('');
  const [streamState, setStreamState] = useState<'idle'|'running'|'complete'|'stopped'|'error'>('idle');
  const [actionStatus, setActionStatus] = useState('');
  const [actionHistory, setActionHistory] = useState<Array<any>>([]);
  const controller = useRef<AbortController | null>(null);

  useEffect(() => {
    fetch(`${API}/claims/${claimId}`).then(response => response.json()).then(setClaim).catch(() => setClaim(null));
    fetch(`${API}/actions?claim_id=${claimId}`).then(response => response.json()).then(setActionHistory).catch(() => setActionHistory([]));
  }, [claimId]);

  const stopStream = () => {
    if (!controller.current) return;
    controller.current.abort();
    controller.current = null;
    setStreamState('stopped');
  };

  const run = () => {
    stopStream();
    const active = new AbortController();
    controller.current = active;
    setEvents([]);
    setResult(null);
    setActionStatus('');
    setStreamState('running');

    fetch(`${API}/claims/${claimId}/triage/run`, { method: 'POST', signal: active.signal })
      .then(response => response.ok ? response.json() : null)
      .then((fallback: Result | null) => {
        if (fallback && !active.signal.aborted) setResult(fallback);
      })
      .catch(() => undefined);

    fetch(`${API}/claims/${claimId}/triage`, { method: 'POST', signal: active.signal, headers: { Accept: 'text/event-stream' } })
      .then(async response => {
        if (!response.ok) throw new Error(`Triage request failed (${response.status})`);
        const reader = response.body?.getReader();
        if (!reader) throw new Error('Streaming is unavailable');
        const decoder = new TextDecoder();
        let buffer = '';
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });
          let boundary = buffer.indexOf('\n\n');
          while (boundary >= 0) {
            const frame = buffer.slice(0, boundary);
            buffer = buffer.slice(boundary + 2);
            const eventLine = frame.split('\n').find(line => line.startsWith('event: '));
            const dataLine = frame.split('\n').find(line => line.startsWith('data: '));
            if (eventLine && dataLine) {
              const event = eventLine.slice(7);
              const data = JSON.parse(dataLine.slice(6));
              setEvents(previous => [...previous, { event, data }]);
              if (event === 'decision') setResult(data as Result);
              if (event === 'done') setStreamState('complete');
            }
            boundary = buffer.indexOf('\n\n');
          }
        }
        if (!active.signal.aborted) setStreamState(previous => previous === 'stopped' ? previous : 'complete');
      })
      .catch(error => {
        if (active.signal.aborted) return;
        setStreamState('error');
        setEvents(previous => [...previous, { event: 'error', data: { message: error instanceof Error ? error.message : 'Stream stopped' } }]);
      });
  };

  useEffect(() => { run(); return () => controller.current?.abort(); }, [claimId]);

  const approve = async (approved: boolean) => {
    if (!result) return;
    const response = await fetch(`${API}/approvals/${result.thread_id}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ approve: approved, reviewer, note, payout_override: override ? Number(override) : null })
    });
    const body = await response.text();
    setActionStatus(approved ? 'Decision and payout approved by licensed handler.' : 'Decision rejected and saved in the audit database. No payout was issued.');
    setEvents(previous => [...previous, { event: 'approval', data: body }]);
    fetch(`${API}/actions?claim_id=${result.claim_id}`).then(response => response.json()).then(setActionHistory).catch(() => undefined);
  };

  const terminalAction = async () => {
    if (!result) return;
    const isDocuments = result.decision === 'NEEDS_INFO';
    const response = await fetch(`${API}/actions/${result.thread_id}/${isDocuments ? 'request-documents' : 'refer-siu'}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(isDocuments
        ? { claim_id: result.claim_id, documents: result.missing_documents }
        : { claim_id: result.claim_id, indicators: result.fraud_indicators })
    });
    const body = await response.json();
    setActionStatus(isDocuments
      ? `Document request recorded for ${body.documents?.join(', ').replaceAll('_', ' ') || 'missing documents'}.`
      : `Claim referred to SIU for indicators ${body.fraud_indicators?.join(', ') || 'detected'}.`);
    setEvents(previous => [...previous, { event: 'act', data: body }]);
    fetch(`${API}/actions?claim_id=${result.claim_id}`).then(response => response.json()).then(setActionHistory).catch(() => undefined);
  };

  const guard = events.filter(event => event.event === 'guard').at(-1)?.data;
  const steps = ['load_claim','screen_input','fraud_specialist','hybrid_rag','motor_coverage_specialist','settlement_calculator','critic_guard','approval_gate'];

  return (
    <Shell>
      <header className="detail-topbar"><Link className="back-link" to="/"><ArrowLeft size={17}/>Claims queue</Link><div><p className="kicker">Live triage</p><h1>{claimId}</h1></div><div className="stream-actions"><span className={`stream-state ${streamState}`}><i/> {streamState}</span><button onClick={stopStream} disabled={streamState !== 'running'}><Square size={15}/>Stop</button><button onClick={run}><RotateCcw size={15}/>Retry</button></div></header>

      {guard && (guard.pii_redacted || guard.injection_flagged) && <div className="guard-banner"><ShieldCheck size={20}/><div><b>Claim statement protected</b><span>PII redaction and injection defences were applied</span></div>{guard.pii_redacted && <em>PII redacted</em>}{guard.injection_flagged && <em>Injection flagged</em>}</div>}

      <div className="detail-layout">
        <section className="left-column">
          <div className="panel statement"><div className="panel-heading"><span>CLAIMANT STATEMENT</span><b>{claim?.product} · {claim?.claim_type?.replaceAll('_',' ')}</b></div><div className="claim-summary"><div><span>Claimed amount</span><strong>{formatInr(claim?.claimed_amount)}</strong></div><div><span>Incident date</span><strong>{claim?.incident_date || '—'}</strong></div><div><span>Reported date</span><strong>{claim?.reported_date || '—'}</strong></div></div><p>{claim?.claimant_statement || 'Loading claim statement...'}</p></div>
          <div className="panel"><div className="panel-heading"><span>RECEIVED DOCUMENTS</span><b>{claim?.documents_received?.length || 0} items</b></div><div className="document-list">{claim?.documents_received?.map((document:string) => <span key={document}><FileText size={14}/>{document.replaceAll('_',' ')}</span>)}</div></div>
          {result && <div className="panel"><div className="panel-heading"><span>POLICY EVIDENCE</span><b>{result.cited_clauses.length} clauses</b></div>{result.cited_clauses.map(clause => <details key={clause}><summary><b>{clause}</b><ChevronRight size={15}/></summary><p>Retrieved clause supporting the final assessment.</p></details>)}</div>}
          {actionHistory.length > 0 && <div className="panel"><div className="panel-heading"><span>ACTION AUDIT</span><b>{actionHistory.length} saved</b></div><div className="audit-list">{actionHistory.map(item => <div key={item.idempotency_key}><span>{item.action.replaceAll('_',' ')}</span><b>{item.status || 'saved'}</b><small>{item.reviewer || 'System'} · {item.created_at}</small></div>)}</div></div>}
        </section>

        <aside className="right-column">
          <div className="panel workflow"><div className="panel-heading"><span>AGENT WORKFLOW</span><b>{streamState}</b></div><div className="steps">{steps.map((step, index) => { const isDone = events.some(event => event.data?.step === step) || eventComplete(events, step); return <div className={isDone ? 'done' : ''} key={step}><span>{index + 1}</span><div><b>{step.replaceAll('_',' ')}</b><small>{isDone ? 'Completed' : 'Pending'}</small></div></div>; })}</div></div>

          {result && <div className="panel recommendation"><div className="decision-head"><div><span>RECOMMENDATION</span><h2>{result.decision.replaceAll('_',' ')}</h2></div><strong>{result.decision === 'COVERED' ? formatInr(result.payout_amount) : result.decision === 'NEEDS_INFO' ? 'INFO REQUIRED' : 'NO PAYOUT'}</strong></div><p className="rationale">{result.rationale}</p>{result.missing_documents.length > 0 && <div className="missing"><AlertTriangle size={16}/><span>Missing: {result.missing_documents.join(', ').replaceAll('_',' ')}</span></div>}</div>}

          {result && <div className="panel payout-breakdown"><div className="panel-heading"><span>PAYOUT BREAKDOWN</span><b>{result.decision === 'COVERED' ? 'Calculated' : 'Not payable'}</b></div><div className="breakdown-grid"><div><span>Claimed amount</span><b>{formatInr(claim?.claimed_amount)}</b></div><div><span>Deductible</span><b>{formatInr(result.payout_breakdown.deductible)}</b></div><div><span>Depreciated parts</span><b>{formatInr(result.payout_breakdown.depreciated_parts)}</b></div><div><span>Depreciation rate</span><b>{result.payout_breakdown.depreciation_rate == null ? 'N/A' : `${((result.payout_breakdown.depreciation_rate || 0) * 100).toFixed(0)}%`}</b></div><div><span>Final settlement</span><b>{formatInr(result.payout_breakdown.final_settlement)}</b></div><div><span>IDV cap</span><b>{formatInr(result.payout_breakdown.idv_cap)}</b></div><div><span>Labour</span><b>{formatInr(result.payout_breakdown.labour)}</b></div><div><span>Parts estimate</span><b>{formatInr(result.payout_breakdown.parts_estimate)}</b></div><div><span>Vehicle age</span><b>{result.payout_breakdown.vehicle_age_years == null ? 'N/A' : `${result.payout_breakdown.vehicle_age_years} years`}</b></div><div className="net-settlement"><span>Net payout</span><b>{formatInr(result.payout_amount)}</b></div></div></div>}

          {actionStatus && <div className="action-success"><Check size={17}/><span>{actionStatus}</span></div>}

          {result?.status === 'awaiting_action' && <div className="panel action-card"><div className="panel-heading"><span>HUMAN ACTION</span><UserCheck size={16}/></div><p>{result.decision === 'NEEDS_INFO' ? 'Request the missing documents before deciding the claim.' : 'Create an SIU referral for this fraud-flagged claim.'}</p><button className="primary-action" onClick={terminalAction}>{result.decision === 'NEEDS_INFO' ? 'Request documents' : 'Refer to SIU'}</button></div>}

          {result?.status === 'awaiting_approval' && <div className="panel approval-card"><div className="panel-heading"><span>LICENSED HANDLER APPROVAL</span><UserCheck size={16}/></div><label>Reviewer name<input value={reviewer} onChange={event => setReviewer(event.target.value)} placeholder="Full name"/></label><label>Decision note<textarea value={note} onChange={event => setNote(event.target.value)} placeholder="Required for override or rejection"/></label><label>Payout override<input type="number" value={override} onChange={event => setOverride(event.target.value)} placeholder="INR"/></label><div className="approval-actions"><button className="reject" onClick={() => approve(false)}><X size={16}/>Reject</button><button className="approve" disabled={!reviewer} onClick={() => approve(true)}><Check size={16}/>Approve</button></div></div>}
        </aside>
      </div>
    </Shell>
  );
}

function eventComplete(events: Array<{event:string;data:any}>, step:string) {
  if (step === 'approval_gate') return events.some(event => event.event === 'decision');
  if (step === 'critic_guard') return events.some(event => event.event === 'decision');
  if (step === 'motor_coverage_specialist' || step === 'settlement_calculator') return events.some(event => event.event === 'decision');
  return events.some(event => event.data?.step === step);
}

function Ops() {
  const [metrics, setMetrics] = useState<any>({});
  useEffect(() => { const load = () => fetch(`${API}/metrics`).then(response => response.json()).then(setMetrics); load(); const interval = setInterval(load, 3000); return () => clearInterval(interval); }, []);
  return <Shell><header className="topbar"><div><p className="kicker">System health</p><h1>Operations</h1></div></header><section className="workspace"><div className="metric-grid"><div><small>RUNS</small><b>{metrics.runs || 0}</b></div><div><small>P50 LATENCY</small><b>{metrics.latency_p50_ms || 0}<em> ms</em></b></div><div><small>P95 LATENCY</small><b>{metrics.latency_p95_ms || 0}<em> ms</em></b></div><div><small>GUARD HITS</small><b>{metrics.guard_hits || 0}</b></div><div><small>ERRORS</small><b>{metrics.errors || 0}</b></div><div><small>COST / CLAIM</small><b>{(metrics.cost_usd || 0).toFixed(4)}</b></div></div></section></Shell>;
}

export default function App() {
  return <Routes><Route path="/" element={<Queue/>}/><Route path="/claims/:claimId" element={<Detail/>}/><Route path="/ops" element={<Ops/>}/></Routes>;
}
