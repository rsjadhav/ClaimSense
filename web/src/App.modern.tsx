import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, Navigate, Route, Routes, useParams } from 'react-router-dom';
import { Activity, AlertTriangle, ArrowLeft, Check, ChevronRight, CircleGauge, FileText, LogOut, MessageCircle, RotateCcw, Search, Send, ShieldCheck, Square, UserCheck, X } from 'lucide-react';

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

type ClaimAssistantDetails = {
  claim_id: string;
  policy_number: string;
  product: string;
  claim_type: string;
  status: string;
  incident_date: string;
  reported_date: string;
  claimed_amount: number | null;
  documents_received: string[];
  claimant_statement: string;
  vehicle: { make_model: string; age_years: number } | null;
  estimate: Record<string, number> | null;
  policy: {
    inception_date: string | null;
    expiry_date: string | null;
    sum_insured: number | null;
    deductible: number | null;
    currency: string;
  };
  provisional_assessment: {
    decision: string;
    payout_amount: number;
    missing_documents: string[];
    fraud_indicators: string[];
  };
};

type PolicyMessage = { role: 'handler' | 'assistant'; text: string; citations?: string[]; claim?: ClaimAssistantDetails };
type AuthUser = { username: string; role: string };

const API = import.meta.env.VITE_API_BASE_URL || '/api';
const TOKEN_KEY = 'claimsense_access_token';
const formatInr = (amount: number | null | undefined = 0) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(amount ?? 0);

async function readJson<T>(response: Response): Promise<T> {
  const text = await response.text();
  try {
    return JSON.parse(text) as T;
  } catch {
    throw new Error(response.ok
      ? 'The API returned an invalid response.'
      : `API unavailable (${response.status}).`);
  }
}

async function apiFetch(input: RequestInfo | URL, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  const token = localStorage.getItem(TOKEN_KEY);
  if (token) headers.set('Authorization', `Bearer ${token}`);
  const response = await fetch(input, { ...init, headers });
  if (response.status === 401) {
    localStorage.removeItem(TOKEN_KEY);
    window.dispatchEvent(new Event('claimsense-auth-expired'));
  }
  return response;
}

function Login({ onLogin }: { onLogin: (token: string, user: AuthUser) => void }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError('');
    try {
      const response = await fetch(`${API}/auth/login`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username, password }),
      });
      const body = await readJson<{ access_token: string; user: AuthUser; detail?: string }>(response);
      if (!response.ok) throw new Error(body.detail || `Login failed (${response.status})`);
      onLogin(body.access_token, body.user);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : 'Login failed.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="login-page">
      <form className="login-card" onSubmit={submit}>
        <span className="brand-mark">AG</span>
        <p className="kicker">Aster General</p>
        <h1>Claims operations</h1>
        <label>Username<input autoComplete="username" value={username} onChange={event => setUsername(event.target.value)} required/></label>
        <label>Password<input type="password" autoComplete="current-password" value={password} onChange={event => setPassword(event.target.value)} required/></label>
        {error && <p className="login-error" role="alert">{error}</p>}
        <button className="login-submit" type="submit" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</button>
      </form>
    </main>
  );
}

function PolicyAssistant({ claimId, product }: { claimId?: string; product?: string }) {
  const [open, setOpen] = useState(false);
  const [question, setQuestion] = useState('');
  const [busy, setBusy] = useState(false);
  const [messages, setMessages] = useState<PolicyMessage[]>([]);

  const ask = async (value = question) => {
    const trimmedQuestion = value.trim();
    if (!trimmedQuestion || busy) return;
    setQuestion('');
    setBusy(true);
    setMessages(previous => [...previous, { role: 'handler', text: trimmedQuestion }]);
    try {
      const response = await apiFetch(`${API}/policy/chat`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ question: trimmedQuestion, claim_id: claimId || null, product: product || null }),
      });
      if (!response.ok) {
        const errorBody = await response.json();
        throw new Error(errorBody.detail || `Assistant returned ${response.status}`);
      }
      const body = await response.json();
      setMessages(previous => [...previous, {
        role: 'assistant',
        text: body.answer,
        citations: body.citations || [],
        claim: body.claim,
      }]);
    } catch (error) {
      setMessages(previous => [...previous, {
        role: 'assistant',
        text: error instanceof Error ? error.message : 'Assistant request failed.',
      }]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="assistant-widget">
      {!open && <button className="assistant-launcher" onClick={() => setOpen(true)} aria-label="Open ClaimSense assistant">
        <MessageCircle size={20}/><span>Ask ClaimSense</span>
      </button>}
      {open && <>
        <button className="assistant-backdrop" onClick={() => setOpen(false)} aria-label="Close assistant panel"/>
        <section className="assistant-drawer" role="dialog" aria-modal="true" aria-labelledby="assistant-title">
          <header className="assistant-header">
            <div><p className="kicker">Claims & policy support</p><h2 id="assistant-title">ClaimSense Assistant</h2></div>
            <button onClick={() => setOpen(false)} aria-label="Close assistant"><X size={19}/></button>
          </header>
          <div className="assistant-context">{claimId ? `Current claim: ${claimId}` : product ? `Policy context: ${product} · Ask about any claim by ID or wording.` : 'Ask about any claim by ID or ask a policy wording question.'}</div>
          <div className="policy-messages assistant-messages" aria-live="polite">
            {messages.length === 0
              ? <p>Ask for claim details, status, documents, or payout assessment—or ask about coverage and policy wording. Try: “Provide details of CLM-20260017”.</p>
              : messages.map((message, index) => (
                <div className={`policy-message ${message.role}`} key={`${message.role}-${index}`}>
                  <b>{message.role === 'handler' ? 'You' : 'ClaimSense Assistant'}</b>
                  {message.claim ? <ClaimAssistantCard claim={message.claim}/> : <p>{message.text}</p>}
                  {message.citations?.length ? <div className="policy-citations">{message.citations.map(clause => <span key={clause}>{clause}</span>)}</div> : null}
                </div>
              ))}
            {busy && <div className="policy-wait">Looking up claim and policy information…</div>}
          </div>
          <form className="policy-input assistant-input" onSubmit={event => { event.preventDefault(); void ask(); }}>
            <input value={question} onChange={event => setQuestion(event.target.value)} placeholder="Ask about a claim or policy…" aria-label="Ask about a claim or policy"/>
            <button type="submit" disabled={busy || !question.trim()} aria-label="Send question"><Send size={16}/></button>
          </form>
        </section>
      </>}
    </div>
  );
}

function ClaimAssistantCard({ claim }: { claim: ClaimAssistantDetails }) {
  const currency = claim.policy.currency || 'INR';
  const amount = (value: number | null | undefined) => value == null
    ? 'Not recorded'
    : new Intl.NumberFormat('en-IN', { style: 'currency', currency, maximumFractionDigits: 0 }).format(value);
  const assessment = claim.provisional_assessment;
  const fields: Array<[string, string]> = [
    ['Product / type', `${claim.product} / ${claim.claim_type.replaceAll('_', ' ')}`],
    ['Status', claim.status],
    ['Incident date', claim.incident_date],
    ['Reported date', claim.reported_date],
    ['Claimed amount', amount(claim.claimed_amount)],
    ['Documents received', claim.documents_received.length ? claim.documents_received.join(', ').replaceAll('_', ' ') : 'None recorded'],
    ['Policy', claim.policy_number],
    ['Policy period', `${claim.policy.inception_date || 'Unknown'} to ${claim.policy.expiry_date || 'Unknown'}`],
    ['Sum insured', amount(claim.policy.sum_insured)],
    ['Deductible', amount(claim.policy.deductible)],
    ...(claim.vehicle ? [['Vehicle', `${claim.vehicle.make_model}, ${claim.vehicle.age_years} years old`] as [string, string]] : []),
    ...(claim.estimate ? [['Repair estimate', Object.entries(claim.estimate).map(([key, value]) => `${key.replaceAll('_', ' ')}: ${amount(value)}`).join(' · ')] as [string, string]] : []),
  ];

  return (
    <div className="claim-assistant-result">
      <div className="claim-result-heading"><span>CLAIM DETAILS</span><strong>{claim.claim_id}</strong></div>
      <dl className="claim-result-grid">
        {fields.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{value}</dd></div>)}
      </dl>
      <div className="claim-assessment">
        <b>Provisional assessment · not a final decision</b>
        <span>{assessment.decision.replaceAll('_', ' ')} · {amount(assessment.payout_amount)}</span>
        <small>Missing documents: {assessment.missing_documents.length ? assessment.missing_documents.join(', ').replaceAll('_', ' ') : 'none identified'}</small>
        {assessment.fraud_indicators.length > 0 && <small>Flags for handler review: {assessment.fraud_indicators.join(', ').replaceAll('_', ' ')}</small>}
      </div>
    </div>
  );
}

function Shell({ children, claimId, assistantProduct, user, onLogout }: {
  children: React.ReactNode;
  claimId?: string;
  assistantProduct?: string;
  user: AuthUser;
  onLogout: () => void;
}) {
  return (
    <div className="shell">
      <aside className="rail">
        <Link className="brand" to="/"><span className="brand-mark">AG</span><div><b>Aster General</b><small>Claims operations</small></div></Link>
        <nav>
          <Link to="/"><Activity size={18}/><span>Claims queue</span></Link>
          <Link to="/ops"><CircleGauge size={18}/><span>Operations</span></Link>
          {user.role === 'admin' && <Link to="/admin"><CircleGauge size={18}/><span>Admin dashboard</span></Link>}
        </nav>
        <div className="handler"><span>{user.username.slice(0, 2).toUpperCase()}</span><div><b>{user.username}</b><small>{user.role}</small></div><button className="logout-button" onClick={onLogout} aria-label="Sign out"><LogOut size={16}/></button></div>
      </aside>
      <main>{children}</main>
      <PolicyAssistant claimId={claimId} product={assistantProduct}/>
    </div>
  );
}

function Queue({ user, onLogout }: { user: AuthUser; onLogout: () => void }) {
  const [claims, setClaims] = useState<Claim[]>([]);
  const [product, setProduct] = useState('MOTOR');
  const [search, setSearch] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    apiFetch(`${API}/claims${product === 'ALL' ? '' : `?product=${product}`}`)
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
    <Shell user={user} onLogout={onLogout} assistantProduct={product === 'ALL' ? undefined : product}>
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

function Detail({ user, onLogout }: { user: AuthUser; onLogout: () => void }) {
  const { claimId } = useParams();
  const [claim, setClaim] = useState<any>(null);
  const [events, setEvents] = useState<Array<{event:string; data:any}>>([]);
  const [result, setResult] = useState<Result | null>(null);
  const [reviewer, setReviewer] = useState('');
  const [note, setNote] = useState('');
  const [override, setOverride] = useState('');
  const [streamState, setStreamState] = useState<'idle'|'running'|'complete'|'stopped'|'error'>('idle');
  const [workflowPopup, setWorkflowPopup] = useState(false);
  const [actionStatus, setActionStatus] = useState('');
  const [actionHistory, setActionHistory] = useState<Array<any>>([]);
  const controller = useRef<AbortController | null>(null);

  useEffect(() => {
    apiFetch(`${API}/claims/${claimId}`).then(response => response.ok ? response.json() : null).then(setClaim).catch(() => setClaim(null));
    apiFetch(`${API}/actions?claim_id=${claimId}`).then(response => response.ok ? response.json() : []).then(setActionHistory).catch(() => setActionHistory([]));
  }, [claimId]);

  const stopStream = () => {
    if (!controller.current) return;
    controller.current.abort();
    controller.current = null;
    setStreamState('stopped');
  };

  const run = (showPopup = false) => {
    stopStream();
    const active = new AbortController();
    controller.current = active;
    setWorkflowPopup(showPopup);
    setEvents([]);
    setResult(null);
    setActionStatus('');
    setStreamState('running');

    apiFetch(`${API}/claims/${claimId}/triage`, { method: 'POST', signal: active.signal, headers: { Accept: 'text/event-stream' } })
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
              if (event === 'done') setStreamState(data.status === 'error' ? 'error' : 'complete');
            }
            boundary = buffer.indexOf('\n\n');
          }
        }
        if (!active.signal.aborted) setStreamState(previous => previous === 'stopped' || previous === 'error' ? previous : 'complete');
      })
      .catch(error => {
        if (active.signal.aborted) return;
        setStreamState('error');
        setEvents(previous => [...previous, { event: 'error', data: { message: error instanceof Error ? error.message : 'Stream stopped' } }]);
      });
  };

  useEffect(() => { run(); return () => controller.current?.abort(); }, [claimId]);

  const closeWorkflow = async () => {
    setWorkflowPopup(false);
    try {
      const [claimResponse, actionsResponse] = await Promise.all([
        apiFetch(`${API}/claims/${claimId}`),
        apiFetch(`${API}/actions?claim_id=${claimId}`),
      ]);
      if (!claimResponse.ok || !actionsResponse.ok) throw new Error('Claim refresh failed');
      setClaim(await claimResponse.json());
      setActionHistory(await actionsResponse.json());
    } catch (error) {
      setActionStatus(error instanceof Error ? error.message : 'Claim refresh failed.');
    }
  };

  const approve = async (approved: boolean) => {
    if (!result) return;
    const response = await apiFetch(`${API}/approvals/${result.thread_id}`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ approve: approved, reviewer, note, payout_override: override ? Number(override) : null })
    });
    const body = await response.text();
    setActionStatus(approved ? 'Decision and payout approved by licensed handler.' : 'Decision rejected and saved in the audit database. No payout was issued.');
    setEvents(previous => [...previous, { event: 'approval', data: body }]);
    apiFetch(`${API}/actions?claim_id=${result.claim_id}`).then(response => response.json()).then(setActionHistory).catch(() => undefined);
  };

  const terminalAction = async () => {
    if (!result) return;
    const isDocuments = result.decision === 'NEEDS_INFO';
    const response = await apiFetch(`${API}/actions/${result.thread_id}/${isDocuments ? 'request-documents' : 'refer-siu'}`, {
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
    apiFetch(`${API}/actions?claim_id=${result.claim_id}`).then(response => response.json()).then(setActionHistory).catch(() => undefined);
  };

  const guard = events.filter(event => event.event === 'guard').at(-1)?.data;
  const steps = ['load_claim','screen_input','fraud_specialist','hybrid_rag','motor_coverage_specialist','settlement_calculator','critic_guard','approval_gate'];

  return (
    <Shell user={user} onLogout={onLogout} claimId={claimId}>
      <header className="detail-topbar"><Link className="back-link" to="/"><ArrowLeft size={17}/>Claims queue</Link><div><p className="kicker">Live triage</p><h1>{claimId}</h1></div><div className="stream-actions"><span className={`stream-state ${streamState}`}><i/> {streamState}</span><button onClick={stopStream} disabled={streamState !== 'running'}><Square size={15}/>Stop</button><button onClick={() => run(true)}><RotateCcw size={15}/>Retry</button></div></header>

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
      {workflowPopup && <WorkflowPopup steps={steps} events={events} streamState={streamState} onClose={closeWorkflow}/>}
    </Shell>
  );
}

function WorkflowPopup({ steps, events, streamState, onClose }: {
  steps: string[];
  events: Array<{ event: string; data: any }>;
  streamState: string;
  onClose: () => void;
}) {
  const activeStep = [...events].reverse().find(event => event.event === 'status')?.data?.step;
  const activeIndex = steps.indexOf(activeStep);
  const completed = events.some(event => event.event === 'decision');
  return (
    <div className="workflow-overlay">
      <section className="workflow-dialog" role="dialog" aria-modal="true" aria-labelledby="workflow-title">
        <header className="workflow-dialog-header">
          <div><p className="kicker">Live agent execution</p><h2 id="workflow-title">Claim workflow</h2></div>
          <span className={`stream-state ${streamState}`}><i/>{streamState}</span>
        </header>
        <div className="workflow-graph" aria-live="polite">
          {steps.map((step, index) => {
            const state = completed || (activeIndex >= 0 && index < activeIndex)
              ? 'done'
              : index === activeIndex && streamState === 'running'
                ? 'active'
                : streamState === 'error' && index === activeIndex
                  ? 'error'
                  : 'pending';
            const event = [...events].reverse().find(item => item.event === 'status' && item.data?.step === step);
            return <div className={`workflow-node ${state}`} key={step}>
              <span className="workflow-node-marker">{state === 'done' ? <Check size={14}/> : index + 1}</span>
              <div><b>{step.replaceAll('_', ' ')}</b><small>{event?.data?.message || (state === 'done' ? 'Completed' : state === 'active' ? 'In progress' : 'Waiting')}</small></div>
              {index < steps.length - 1 && <span className="workflow-connector"/>}
            </div>;
          })}
          {events.filter(event => event.event === 'evidence').length > 0 && <div className="workflow-evidence">{events.filter(event => event.event === 'evidence').length} policy evidence clauses retrieved</div>}
          {events.filter(event => event.event === 'error').map((event, index) => <p className="workflow-error" key={index}>{event.data?.message || 'Workflow failed.'}</p>)}
        </div>
        <footer className="workflow-dialog-footer">
          <span>{completed ? 'Assessment complete. Close to refresh claim details.' : streamState === 'error' ? 'Execution failed. Close to refresh claim details.' : 'This window can be closed when execution finishes.'}</span>
          <button onClick={onClose} disabled={streamState === 'running'}>Close and refresh claim</button>
        </footer>
      </section>
    </div>
  );
}

function eventComplete(events: Array<{event:string;data:any}>, step:string) {
  if (step === 'approval_gate') return events.some(event => event.event === 'decision');
  if (step === 'critic_guard') return events.some(event => event.event === 'decision');
  if (step === 'motor_coverage_specialist' || step === 'settlement_calculator') return events.some(event => event.event === 'decision');
  return events.some(event => event.data?.step === step);
}

function Ops({ user, onLogout }: { user: AuthUser; onLogout: () => void }) {
  const [metrics, setMetrics] = useState<any>({});
  const [claimsStatus, setClaimsStatus] = useState<any>(null);
  useEffect(() => {
    const load = async () => {
      const [metricsResponse, claimsResponse] = await Promise.all([apiFetch(`${API}/metrics`), apiFetch(`${API}/ops/claim-status`)]);
      if (!metricsResponse.ok || !claimsResponse.ok) throw new Error('Could not load operations metrics');
      setMetrics(await metricsResponse.json());
      setClaimsStatus(await claimsResponse.json());
    };
    void load();
    const interval = setInterval(() => { void load(); }, 5000);
    return () => clearInterval(interval);
  }, []);
  return <Shell user={user} onLogout={onLogout}><header className="topbar"><div><p className="kicker">System health</p><h1>Operations</h1></div></header><section className="workspace"><div className="metric-grid"><div><small>RUNS</small><b>{metrics.runs || 0}</b></div><div><small>P50 LATENCY</small><b>{metrics.latency_p50_ms || 0}<em> ms</em></b></div><div><small>P95 LATENCY</small><b>{metrics.latency_p95_ms || 0}<em> ms</em></b></div><div><small>GUARD HITS</small><b>{metrics.guard_hits || 0}</b></div><div><small>ERRORS</small><b>{metrics.errors || 0}</b></div><div><small>COST / CLAIM</small><b>{(metrics.cost_usd || 0).toFixed(4)}</b></div></div><ClaimStatusChart status={claimsStatus}/></section></Shell>;
}

function ClaimStatusChart({ status }: { status: any }) {
  const decisions = status?.decision_counts as Record<string, number> | undefined;
  const rows = Object.entries(decisions || {});
  const maximum = Math.max(1, ...rows.map(([, count]) => count));
  return (
    <section className="panel live-claims">
      <div className="panel-heading"><span>LIVE CLAIM STATUS</span><b>{status ? `${status.total_claims} claims · refreshed ${new Date(status.updated_at).toLocaleTimeString()}` : 'Loading…'}</b></div>
      <div className="claim-status-summary">{Object.entries(status?.status_counts || {}).map(([name, count]) => <div key={name}><span>{name.replaceAll('_', ' ')}</span><b>{count as number}</b></div>)}</div>
      <div className="status-chart" role="img" aria-label="Claim counts by current triage assessment">
        {rows.map(([name, count]) => <div className="status-bar-row" key={name}>
          <span>{name.replaceAll('_', ' ')}</span><div><i style={{ width: `${(count / maximum) * 100}%` }}/></div><b>{count}</b>
        </div>)}
      </div>
      <small className="live-caption">Assessment counts refresh every 5 seconds.</small>
    </section>
  );
}

type UsageMonth = {
  month: string;
  request_count: number;
  request_tokens: number;
  response_tokens: number;
  total_tokens: number;
  request_cost_usd: number;
  response_cost_usd: number;
  total_cost_usd: number;
};

function AdminDashboard({ user, onLogout }: { user: AuthUser; onLogout: () => void }) {
  const [month, setMonth] = useState(() => new Date().toISOString().slice(0, 7));
  const [usage, setUsage] = useState<any>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    let active = true;
    apiFetch(`${API}/admin/llm-usage?month=${month}`)
      .then(async response => {
        if (!response.ok) throw new Error((await response.json()).detail || 'Could not load LLM usage');
        return response.json();
      })
      .then(body => { if (active) { setUsage(body); setError(''); } })
      .catch(loadError => { if (active) setError(loadError instanceof Error ? loadError.message : 'Could not load LLM usage'); });
    return () => { active = false; };
  }, [month]);

  const selected: UsageMonth | undefined = usage?.selected;
  const amounts = selected ? [
    ['Total tokens', selected.total_tokens.toLocaleString('en-IN')],
    ['Total request tokens', selected.request_tokens.toLocaleString('en-IN')],
    ['Total response tokens', selected.response_tokens.toLocaleString('en-IN')],
    ['Request token cost', `$${selected.request_cost_usd.toFixed(6)}`],
    ['Response token cost', `$${selected.response_cost_usd.toFixed(6)}`],
    ['Total cost', `$${selected.total_cost_usd.toFixed(6)}`],
  ] : [];
  const months: UsageMonth[] = usage?.months || [];
  const maxCost = Math.max(0.000001, ...months.map(row => row.total_cost_usd));
  return (
    <Shell user={user} onLogout={onLogout}>
      <header className="topbar"><div><p className="kicker">Administration</p><h1>LLM usage & cost</h1></div><label className="month-picker">Monthly view<input type="month" value={month} onChange={event => setMonth(event.target.value)}/></label></header>
      <section className="workspace">
        {error && <p className="dashboard-error" role="alert">{error}</p>}
        <div className="metric-grid usage-cards">{amounts.map(([label, value]) => <div key={label}><small>{label}</small><b>{value}</b></div>)}</div>
        <section className="panel usage-chart-panel">
          <div className="panel-heading"><span>MONTHLY LLM COST · LAST 12 MONTHS</span><b>{selected?.request_count || 0} requests this month</b></div>
          <div className="usage-chart" role="img" aria-label="LLM usage cost by month">
            {months.map(row => <div className="usage-month-bar" key={row.month} title={`${row.month}: $${row.total_cost_usd.toFixed(6)}`}>
              <span>${row.total_cost_usd < 0.01 ? row.total_cost_usd.toFixed(4) : row.total_cost_usd.toFixed(2)}</span>
              <i style={{ height: `${Math.max(row.total_cost_usd ? 4 : 0, (row.total_cost_usd / maxCost) * 100)}%` }}/>
              <small>{row.month.slice(5)}</small>
            </div>)}
          </div>
          <div className="pricing-note">Rates per 1M tokens: input ${usage?.rates_per_million_tokens.llm_input_usd} · output ${usage?.rates_per_million_tokens.llm_output_usd} · embeddings ${usage?.rates_per_million_tokens.embedding_input_usd}</div>
        </section>
        <section className="panel model-usage-panel">
          <div className="panel-heading"><span>MODEL BREAKDOWN · {month}</span></div>
          <div className="model-usage-table"><div><b>Model</b><b>Request tokens</b><b>Response tokens</b><b>Total cost</b></div>
            {(usage?.models || []).map((model: any) => <div key={model.model}><span>{model.model}</span><span>{Number(model.request_tokens).toLocaleString('en-IN')}</span><span>{Number(model.response_tokens).toLocaleString('en-IN')}</span><b>${Number(model.request_cost_usd + model.response_cost_usd).toFixed(6)}</b></div>)}
            {(!usage?.models || usage.models.length === 0) && <p>No token usage recorded for this month.</p>}
          </div>
        </section>
      </section>
    </Shell>
  );
}

export default function App() {
  const [user, setUser] = useState<AuthUser | null>(null);
  const [checkingAuth, setCheckingAuth] = useState(true);

  useEffect(() => {
    const logoutExpired = () => setUser(null);
    window.addEventListener('claimsense-auth-expired', logoutExpired);
    const token = localStorage.getItem(TOKEN_KEY);
    if (!token) {
      setCheckingAuth(false);
    } else {
      apiFetch(`${API}/auth/me`)
        .then(response => response.ok ? readJson<AuthUser>(response) : null)
        .then(setUser)
        .catch(() => setUser(null))
        .finally(() => setCheckingAuth(false));
    }
    return () => window.removeEventListener('claimsense-auth-expired', logoutExpired);
  }, []);

  const signOut = () => {
    localStorage.removeItem(TOKEN_KEY);
    setUser(null);
  };
  const signIn = (token: string, authenticatedUser: AuthUser) => {
    localStorage.setItem(TOKEN_KEY, token);
    setUser(authenticatedUser);
  };

  if (checkingAuth) return <main className="login-page"><p>Checking session…</p></main>;
  if (!user) return <Login onLogin={signIn}/>;
  return <Routes>
    <Route path="/" element={<Queue user={user} onLogout={signOut}/>}/>
    <Route path="/claims/:claimId" element={<Detail user={user} onLogout={signOut}/>}/>
    <Route path="/ops" element={<Ops user={user} onLogout={signOut}/>}/>
    <Route path="/admin" element={user.role === 'admin' ? <AdminDashboard user={user} onLogout={signOut}/> : <Navigate to="/" replace/>}/>
    <Route path="*" element={<Navigate to="/" replace/>}/>
  </Routes>;
}
