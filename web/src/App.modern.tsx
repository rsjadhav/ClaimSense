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
  workflow_frozen?: boolean;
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

type PolicyMessage = {
  role: 'handler' | 'assistant';
  text: string;
  citations?: string[];
  claim?: ClaimAssistantDetails;
  answerSource?: 'llm' | 'retrieval' | 'claim_data' | 'no_match';
  modelUsed?: string;
  modelFallbackReason?: string;
};
type AuthUser = { username: string; role: string };

const API = import.meta.env.VITE_API_BASE_URL || '/api';
const TOKEN_KEY = 'claimsense_access_token';
const formatInr = (amount: number | null | undefined = 0) => new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(amount ?? 0);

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
      const body = await response.json();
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
        answerSource: body.answer_source,
        modelUsed: body.model_used,
        modelFallbackReason: body.model_fallback_reason,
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
                  {message.role === 'assistant' && message.answerSource && <small className="assistant-source">
                    {message.answerSource === 'llm' ? `Generated by ${message.modelUsed || 'chat model'}`
                      : message.answerSource === 'claim_data' ? 'Structured claim data · no chat model used'
                        : message.answerSource === 'retrieval' ? 'Retrieved policy wording · no chat model used'
                          : 'No matching wording · no chat model used'}
                  </small>}
                  {message.claim ? <ClaimAssistantCard claim={message.claim}/> : <p>{message.text}</p>}
                  {message.modelFallbackReason && <small className="assistant-fallback">{message.modelFallbackReason}</small>}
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
  const [actionFilter, setActionFilter] = useState('all');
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
    .filter(claim => {
      const matchesSearch = `${claim.claim_id} ${claim.claim_type} ${claim.product}`.toLowerCase().includes(search.toLowerCase());
      const matchesAction = actionFilter === 'all'
        || (actionFilter === 'frozen' ? claim.workflow_frozen : claim.human_intervention === {
          handler: 'Handler approval',
          documents: 'Request documents',
          siu: 'SIU referral',
        }[actionFilter]);
      return matchesSearch && matchesAction;
    })
    .sort((a, b) => a.claim_id.localeCompare(b.claim_id)), [claims, search, actionFilter]);
  const interventionCount = claims.filter(claim => claim.human_intervention && !claim.workflow_frozen).length;
  const frozenCount = claims.filter(claim => claim.workflow_frozen).length;
  const actionCounts = {
    handler: claims.filter(claim => !claim.workflow_frozen && claim.human_intervention === 'Handler approval').length,
    documents: claims.filter(claim => !claim.workflow_frozen && claim.human_intervention === 'Request documents').length,
    siu: claims.filter(claim => !claim.workflow_frozen && claim.human_intervention === 'SIU referral').length,
  };

  return (
    <Shell user={user} onLogout={onLogout} assistantProduct={product === 'ALL' ? undefined : product}>
      <header className="topbar"><div><p className="kicker">Claims operations</p><h1>Open claims</h1></div><div className="topbar-summary"><span><b>{claims.length}</b> in this queue</span><span><b>{interventionCount}</b> need action</span><span><b>{frozenCount}</b> frozen</span><span className="avatar" title={user.username} aria-label={`Signed in as ${user.username}`}>{user.username.slice(0, 2).toUpperCase()}</span></div></header>
      <section className="workspace">
        <div className="toolbar"><div className="segmented"><button className={product === 'MOTOR' ? 'active' : ''} onClick={() => setProduct('MOTOR')}>MOTOR focus</button><button className={product === 'ALL' ? 'active' : ''} onClick={() => setProduct('ALL')}>All products</button></div><label className="queue-filter"><span>Next step</span><select aria-label="Filter by next step" value={actionFilter} onChange={event => setActionFilter(event.target.value)}><option value="all">All next steps · {claims.length}</option><option value="handler">Handler approval · {actionCounts.handler}</option><option value="documents">Request documents · {actionCounts.documents}</option><option value="siu">SIU referral · {actionCounts.siu}</option><option value="frozen">Frozen · {frozenCount}</option></select></label><label className="search"><Search size={16}/><input aria-label="Search claim ID, type, or product" value={search} onChange={event => setSearch(event.target.value)} placeholder="Search claim ID or type"/></label></div>
        <div className="queue-result-count" role="status">Showing {visible.length} of {claims.length} claims</div>
        <div className="queue-table">
          <div className="queue-head"><span>CLAIM</span><span>TYPE</span><span>CLAIMED</span><span>INCIDENT</span><span>NEXT STEP</span><span/></div>
          {loading ? <div className="empty-row">Loading open claims...</div> : visible.map(claim => (
            <Link className="queue-row" to={`/claims/${claim.claim_id}`} key={claim.claim_id}>
              <div><b>{claim.claim_id}</b><small>{claim.product}</small></div>
              <span>{claim.claim_type.replaceAll('_', ' ')}</span>
              <strong>{formatInr(claim.claimed_amount)}</strong>
              <span>{claim.incident_date}</span>
              <span className={`intervention ${claim.workflow_frozen ? 'frozen' : claim.human_intervention?.toLowerCase().replaceAll(' ', '-')}`}>{claim.human_intervention || 'Review required'}</span>
              <ChevronRight size={18}/>
            </Link>
          ))}
          {!loading && visible.length === 0 && <div className="empty-row">No claims match these filters. Adjust the product, next step, or search.</div>}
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
  const [note, setNote] = useState('');
  const [override, setOverride] = useState('');
  const [streamState, setStreamState] = useState<'idle'|'running'|'waiting'|'complete'|'stopped'|'error'>('idle');
  const [workflowPopup, setWorkflowPopup] = useState(false);
  const [actionStatus, setActionStatus] = useState('');
  const [actionHistory, setActionHistory] = useState<Array<any>>([]);
  const [workflowStatus, setWorkflowStatus] = useState<{ frozen: boolean; freeze: { action: string; reviewer: string | null; created_at: string } | null } | null>(null);
  const [initializing, setInitializing] = useState(true);
  const controller = useRef<AbortController | null>(null);

  const stopStream = () => {
    if (!controller.current) return;
    controller.current.abort();
    controller.current = null;
    setStreamState('stopped');
  };

  const run = (showPopup = false, initialRun = false) => {
    if (workflowStatus?.frozen || (!initialRun && (initializing || !workflowStatus))) return;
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
              if (event === 'done') {
                setStreamState(data.status === 'error' ? 'error' : ['awaiting_approval', 'awaiting_action'].includes(data.status) ? 'waiting' : 'complete');
              }
            }
            boundary = buffer.indexOf('\n\n');
          }
        }
        if (!active.signal.aborted) setStreamState(previous => ['stopped', 'error', 'waiting'].includes(previous) ? previous : 'complete');
      })
      .catch(error => {
        if (active.signal.aborted) return;
        setStreamState('error');
        setEvents(previous => [...previous, { event: 'error', data: { message: error instanceof Error ? error.message : 'Stream stopped' } }]);
      });
  };

  useEffect(() => {
    let active = true;
    const initialize = async () => {
      try {
        const [claimResponse, actionsResponse, statusResponse] = await Promise.all([
          apiFetch(`${API}/claims/${claimId}`),
          apiFetch(`${API}/actions?claim_id=${claimId}`),
          apiFetch(`${API}/claims/${claimId}/workflow-status`),
        ]);
        if (!claimResponse.ok || !actionsResponse.ok || !statusResponse.ok) {
          throw new Error('Could not load claim and workflow status. No workflow was started.');
        }
        const [nextClaim, nextActions, nextStatus] = await Promise.all([
          claimResponse.json(),
          actionsResponse.json(),
          statusResponse.json(),
        ]);
        if (!active) return;
        setClaim(nextClaim);
        setActionHistory(nextActions);
        setWorkflowStatus(nextStatus);
        setInitializing(false);
        if (nextStatus.frozen) {
          setStreamState('complete');
          setActionStatus(`This claim is frozen after the handler action: ${nextStatus.freeze.action.replaceAll('_', ' ')}.`);
          return;
        }
        run(false, true);
      } catch (error) {
        if (!active) return;
        setInitializing(false);
        setStreamState('error');
        setActionStatus(error instanceof Error ? error.message : 'Could not load claim workflow status.');
      }
    };
    void initialize();
    return () => {
      active = false;
      controller.current?.abort();
    };
  }, [claimId]);

  const closeWorkflow = async () => {
    setWorkflowPopup(false);
    try {
      const [claimResponse, actionsResponse, statusResponse] = await Promise.all([
        apiFetch(`${API}/claims/${claimId}`),
        apiFetch(`${API}/actions?claim_id=${claimId}`),
        apiFetch(`${API}/claims/${claimId}/workflow-status`),
      ]);
      if (!claimResponse.ok || !actionsResponse.ok || !statusResponse.ok) throw new Error('Claim refresh failed');
      setClaim(await claimResponse.json());
      setActionHistory(await actionsResponse.json());
      setWorkflowStatus(await statusResponse.json());
    } catch (error) {
      setActionStatus(error instanceof Error ? error.message : 'Claim refresh failed.');
    }
  };

  const resumeWorkflow = async (selection: Record<string, unknown>, successMessage: string) => {
    if (!result) return;
    setWorkflowPopup(true);
    setStreamState('running');
    setActionStatus('');
    try {
      const response = await apiFetch(`${API}/workflows/${result.thread_id}/resume`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
        body: JSON.stringify(selection),
      });
      if (!response.ok) throw new Error(`Workflow action failed (${response.status})`);
      const reader = response.body?.getReader();
      if (!reader) throw new Error('Workflow streaming is unavailable');
      const decoder = new TextDecoder();
      let buffer = '';
      let actionError = '';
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
            if (event === 'error') actionError = data.message || 'Workflow action failed.';
          }
          boundary = buffer.indexOf('\n\n');
        }
      }
      if (actionError) throw new Error(actionError);
      setStreamState('complete');
      setActionStatus(successMessage);
      const [claimResponse, actionsResponse, statusResponse] = await Promise.all([
        apiFetch(`${API}/claims/${result.claim_id}`),
        apiFetch(`${API}/actions?claim_id=${result.claim_id}`),
        apiFetch(`${API}/claims/${result.claim_id}/workflow-status`),
      ]);
      if (!claimResponse.ok || !actionsResponse.ok || !statusResponse.ok) throw new Error('Action saved, but refreshing claim details failed.');
      setClaim(await claimResponse.json());
      setActionHistory(await actionsResponse.json());
      const nextStatus = await statusResponse.json();
      setWorkflowStatus(nextStatus);
      if (!nextStatus.frozen) throw new Error('Action was recorded, but the claim freeze could not be confirmed.');
    } catch (error) {
      setStreamState('error');
      setActionStatus(error instanceof Error ? error.message : 'Workflow action failed.');
    }
  };

  const approve = (approved: boolean) => {
    if (!result) return;
    const action = !approved ? 'reject' : override ? 'edit' : 'approve';
    const successMessage = action === 'reject'
      ? 'Decision rejected and saved in the audit database. No payout was issued.'
      : action === 'edit'
        ? 'Edited payout and approval saved by the licensed handler.'
        : 'Decision and payout approved by the licensed handler.';
    void resumeWorkflow({
      action,
      note,
      payout_override: override ? Number(override) : null,
    }, successMessage);
  };

  const terminalAction = (action: 'request_documents' | 'refer_siu' | 'reject') => {
    if (!result) return;
    const message = action === 'request_documents'
      ? `Document request recorded for ${result.missing_documents.join(', ').replaceAll('_', ' ')}.`
      : action === 'refer_siu'
        ? `Claim referred to SIU for indicators ${result.fraud_indicators.join(', ') || 'handler review'}.`
        : 'Claim rejected and the handler action was recorded.';
    void resumeWorkflow({ action, note }, message);
  };

  const guard = events.filter(event => event.event === 'guard').at(-1)?.data;
  const coreSteps = ['load_claim','screen_input','fraud_check','retrieve_clauses','assess','settle','validate_output'];
  const gateStep = result?.decision === 'NEEDS_INFO'
    ? 'document_action_gate'
    : result?.decision === 'REFER_SIU'
      ? 'siu_action_gate'
      : result
        ? 'handler_review_gate'
        : undefined;
  const actionNodes = ['record_approval','record_rejection','request_documents','refer_siu'];
  const actionStep = [...events].reverse().find(event =>
    event.event === 'status' && actionNodes.includes(event.data?.step)
  )?.data?.step;
  const steps = [...coreSteps, ...(gateStep ? [gateStep] : []), ...(actionStep ? [actionStep] : [])];

  return (
    <Shell user={user} onLogout={onLogout} claimId={claimId}>
      <header className="detail-topbar"><Link className="back-link" to="/"><ArrowLeft size={17}/>Claims queue</Link><div><p className="kicker">Live triage</p><h1>{claimId}</h1></div><div className="stream-actions"><span className={`stream-state ${streamState}`}><i/> {initializing ? 'loading' : workflowStatus?.frozen ? 'frozen' : streamState}</span><button onClick={stopStream} disabled={streamState !== 'running'}><Square size={15}/>Stop</button><button onClick={() => run(true)} disabled={initializing || !workflowStatus || workflowStatus.frozen || streamState === 'running'}><RotateCcw size={15}/>Retry</button></div></header>

      {workflowStatus?.frozen && <div className="claim-frozen-banner" role="status"><ShieldCheck size={18}/><div><b>Claim frozen after handler action</b><span>{workflowStatus.freeze?.action.replaceAll('_', ' ')} by {workflowStatus.freeze?.reviewer || 'authenticated handler'} · {workflowStatus.freeze?.created_at ? new Date(workflowStatus.freeze.created_at).toLocaleString() : ''}. Agent reruns are disabled.</span></div></div>}
      {guard && (guard.pii_redacted || guard.injection_flagged) && <div className="guard-banner"><ShieldCheck size={20}/><div><b>Claim statement protected</b><span>PII redaction and injection defences were applied</span></div>{guard.pii_redacted && <em>PII redacted</em>}{guard.injection_flagged && <em>Injection flagged</em>}</div>}

      <div className="detail-layout">
        <section className="left-column">
          <div className="panel statement"><div className="panel-heading"><span>CLAIMANT STATEMENT</span><b>{claim?.product} · {claim?.claim_type?.replaceAll('_',' ')}</b></div><div className="claim-summary"><div><span>Claimed amount</span><strong>{formatInr(claim?.claimed_amount)}</strong></div><div><span>Incident date</span><strong>{claim?.incident_date || '—'}</strong></div><div><span>Reported date</span><strong>{claim?.reported_date || '—'}</strong></div></div><p>{claim?.claimant_statement || 'Loading claim statement...'}</p></div>
          <div className="panel"><div className="panel-heading"><span>RECEIVED DOCUMENTS</span><b>{claim?.documents_received?.length || 0} items</b></div><div className="document-list">{claim?.documents_received?.map((document:string) => <span key={document}><FileText size={14}/>{document.replaceAll('_',' ')}</span>)}</div></div>
          {result && <div className="panel"><div className="panel-heading"><span>POLICY EVIDENCE</span><b>{result.cited_clauses.length} clauses</b></div>{result.cited_clauses.map(clause => <details key={clause}><summary><b>{clause}</b><ChevronRight size={15}/></summary><p>Retrieved clause supporting the final assessment.</p></details>)}</div>}
          {actionHistory.length > 0 && <div className="panel"><div className="panel-heading"><span>ACTION AUDIT</span><b>{actionHistory.length} saved</b></div><div className="audit-list">{actionHistory.map(item => <div key={item.idempotency_key}><span>{item.action.replaceAll('_',' ')}</span><b>{item.status || 'saved'}</b><small>{item.reviewer || 'System'} · {item.created_at}</small></div>)}</div></div>}
        </section>

        <aside className="right-column">
          {!workflowStatus?.frozen && <div className="panel workflow"><div className="panel-heading"><span>AGENT WORKFLOW</span><b>{streamState}</b></div><div className="steps">{steps.map((step, index) => { const isDone = eventComplete(events, step); const isActive = !isDone && events.some(event => event.event === 'status' && event.data?.step === step); const waiting = isActive && streamState === 'waiting'; return <div className={isDone ? 'done' : isActive ? 'active' : ''} key={step}><span>{index + 1}</span><div><b>{step.replaceAll('_',' ')}</b><small>{isDone ? 'Completed' : waiting ? 'Waiting for handler action' : isActive ? 'In progress' : 'Pending'}</small></div></div>; })}</div></div>}

          {result && <div className="panel recommendation"><div className="decision-head"><div><span>RECOMMENDATION</span><h2>{result.decision.replaceAll('_',' ')}</h2></div><strong>{result.decision === 'COVERED' ? formatInr(result.payout_amount) : result.decision === 'NEEDS_INFO' ? 'INFO REQUIRED' : 'NO PAYOUT'}</strong></div><p className="rationale">{result.rationale}</p>{result.missing_documents.length > 0 && <div className="missing"><AlertTriangle size={16}/><span>Missing: {result.missing_documents.join(', ').replaceAll('_',' ')}</span></div>}</div>}

          {result && <div className="panel payout-breakdown"><div className="panel-heading"><span>PAYOUT BREAKDOWN</span><b>{result.decision === 'COVERED' ? 'Calculated' : 'Not payable'}</b></div><div className="breakdown-grid"><div><span>Claimed amount</span><b>{formatInr(claim?.claimed_amount)}</b></div><div><span>Deductible</span><b>{formatInr(result.payout_breakdown.deductible)}</b></div><div><span>Depreciated parts</span><b>{formatInr(result.payout_breakdown.depreciated_parts)}</b></div><div><span>Depreciation rate</span><b>{result.payout_breakdown.depreciation_rate == null ? 'N/A' : `${((result.payout_breakdown.depreciation_rate || 0) * 100).toFixed(0)}%`}</b></div><div><span>Final settlement</span><b>{formatInr(result.payout_breakdown.final_settlement)}</b></div><div><span>IDV cap</span><b>{formatInr(result.payout_breakdown.idv_cap)}</b></div><div><span>Labour</span><b>{formatInr(result.payout_breakdown.labour)}</b></div><div><span>Parts estimate</span><b>{formatInr(result.payout_breakdown.parts_estimate)}</b></div><div><span>Vehicle age</span><b>{result.payout_breakdown.vehicle_age_years == null ? 'N/A' : `${result.payout_breakdown.vehicle_age_years} years`}</b></div><div className="net-settlement"><span>Net payout</span><b>{formatInr(result.payout_amount)}</b></div></div></div>}

          {actionStatus && <div className={streamState === 'error' ? 'action-error' : 'action-success'} role={streamState === 'error' ? 'alert' : 'status'}>{streamState === 'error' ? <AlertTriangle size={17}/> : <Check size={17}/>}<span>{actionStatus}</span></div>}

          {result?.status === 'awaiting_action' && !workflowStatus?.frozen && <div className="panel action-card"><div className="panel-heading"><span>HUMAN ACTION</span><UserCheck size={16}/></div><p>{result.decision === 'NEEDS_INFO' ? 'Choose a next step for the missing-document claim.' : 'Review and route this fraud-flagged claim.'}</p><p>Handler: <b>{user.username}</b></p>{result.decision === 'NEEDS_INFO' && <button className="primary-action" disabled={streamState === 'running'} onClick={() => terminalAction('request_documents')}>Request documents</button>}<button className="primary-action" disabled={streamState === 'running'} onClick={() => terminalAction('refer_siu')}>Refer to SIU</button><label>Handler note<input value={note} onChange={event => setNote(event.target.value)} placeholder="Optional context for this action"/></label><button className="reject" disabled={streamState === 'running' || !note} onClick={() => terminalAction('reject')}><X size={16}/>Reject workflow</button></div>}

          {result?.status === 'awaiting_approval' && !workflowStatus?.frozen && <div className="panel approval-card"><div className="panel-heading"><span>LICENSED HANDLER APPROVAL</span><UserCheck size={16}/></div><p>Handler: <b>{user.username}</b></p><label>Decision note<textarea value={note} onChange={event => setNote(event.target.value)} placeholder="Required for payout edit or rejection"/></label>{result.decision === 'COVERED' && <label>Payout edit (INR)<input type="number" value={override} onChange={event => setOverride(event.target.value)} placeholder="Leave empty to approve calculated amount"/></label>}<div className="approval-actions"><button className="reject" disabled={streamState === 'running' || !note} onClick={() => approve(false)}><X size={16}/>Reject</button><button className="approve" disabled={streamState === 'running' || Boolean(override && !note)} onClick={() => approve(true)}><Check size={16}/>{override ? 'Edit & approve' : 'Approve'}</button></div></div>}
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
  const finalStatus = [...events].reverse().find(event => event.event === 'done')?.data?.status;
  const completed = ['complete', 'stopped'].includes(streamState) && finalStatus !== undefined && finalStatus !== 'error';
  const interruptedStep = [...events].reverse().find(event => event.event === 'interrupt')?.data?.kind;
  const pendingActions = streamState === 'waiting'
    ? [...events].reverse().find(event => event.event === 'interrupt')?.data?.actions as string[] | undefined
    : undefined;
  return (
    <div className="workflow-overlay">
      <section className="workflow-dialog" role="dialog" aria-modal="true" aria-labelledby="workflow-title">
        <header className="workflow-dialog-header">
          <div><p className="kicker">Live agent execution</p><h2 id="workflow-title">Claim workflow</h2></div>
          <span className={`stream-state ${streamState}`}><i/>{streamState}</span>
        </header>
        <div className="workflow-graph" aria-live="polite">
          {steps.map((step, index) => {
            const nodeDone = events.some(event => event.event === 'node_complete' && event.data?.step === step);
            const state = nodeDone
              ? 'done'
              : index === activeIndex && streamState === 'running'
                ? 'active'
                : ((step === 'handler_review_gate' && interruptedStep === 'handler_review')
                  || (step === 'document_action_gate' && interruptedStep === 'document_or_siu_action')
                  || (step === 'siu_action_gate' && interruptedStep === 'siu_action'))
                  ? 'active'
                : streamState === 'error' && index === activeIndex
                  ? 'error'
                  : 'pending';
            const event = [...events].reverse().find(item => item.event === 'status' && item.data?.step === step);
            return <div className={`workflow-node ${state}`} key={step}>
              <span className="workflow-node-marker">{state === 'done' ? <Check size={14}/> : index + 1}</span>
              <div><b>{step.replaceAll('_', ' ')}</b><small>{nodeDone ? 'Completed' : interruptedStep && state === 'active' ? 'Waiting for handler action' : event?.data?.message || (state === 'active' ? 'In progress' : 'Waiting')}</small></div>
              {index < steps.length - 1 && <span className="workflow-connector"/>}
            </div>;
          })}
          {pendingActions?.length ? <div className="workflow-evidence">Paused at a human-in-the-loop gate · available actions: {pendingActions.join(', ').replaceAll('_', ' ')}</div> : null}
          {events.filter(event => event.event === 'evidence').length > 0 && <div className="workflow-evidence">{events.filter(event => event.event === 'evidence').length} policy evidence clauses retrieved</div>}
          {events.filter(event => event.event === 'error').map((event, index) => <p className="workflow-error" key={index}>{event.data?.message || 'Workflow failed.'}</p>)}
        </div>
        <footer className="workflow-dialog-footer">
          <span>{streamState === 'waiting' ? 'Graph checkpoint paused for a handler choice. Close to refresh claim details.' : completed ? 'Action node completed. Close to refresh claim details.' : streamState === 'error' ? 'Execution failed. Close to refresh claim details.' : 'This window can be closed when execution finishes.'}</span>
          <button onClick={onClose} disabled={streamState === 'running'}>Close and refresh claim</button>
        </footer>
      </section>
    </div>
  );
}

function eventComplete(events: Array<{event:string;data:any}>, step:string) {
  return events.some(event => event.event === 'node_complete' && event.data?.step === step);
}

function Ops({ user, onLogout }: { user: AuthUser; onLogout: () => void }) {
  const [metrics, setMetrics] = useState<any>(null);
  const [claimsStatus, setClaimsStatus] = useState<any>(null);
  const [loadError, setLoadError] = useState('');
  const [loading, setLoading] = useState(true);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  useEffect(() => {
    let active = true;
    let requestInFlight = false;
    const load = async () => {
      if (requestInFlight) return;
      requestInFlight = true;
      try {
        const [metricsResponse, claimsResponse] = await Promise.all([
          apiFetch(`${API}/metrics`),
          apiFetch(`${API}/ops/claim-status`),
        ]);
        if (!metricsResponse.ok || !claimsResponse.ok) {
          throw new Error('The operations data could not be refreshed.');
        }
        const [nextMetrics, nextClaimsStatus] = await Promise.all([
          metricsResponse.json(),
          claimsResponse.json(),
        ]);
        if (!active) return;
        setMetrics(nextMetrics);
        setClaimsStatus(nextClaimsStatus);
        setLastUpdated(new Date());
        setLoadError('');
      } catch {
        if (active) setLoadError('Unable to refresh operations data. Check your connection and try again.');
      } finally {
        requestInFlight = false;
        if (active) setLoading(false);
      }
    };
    void load();
    const interval = setInterval(() => { void load(); }, 5000);
    return () => {
      active = false;
      clearInterval(interval);
    };
  }, [refreshKey]);
  const latencySamples = metrics?.latency_sample_count ?? 0;
  const latencyWindow = latencySamples === 1 ? '1 recorded run' : `${latencySamples} recorded runs`;
  const formatLatency = (latencyMs: number | undefined) => {
    if (latencyMs == null || latencySamples === 0) return '—';
    return latencyMs >= 1000 ? `${(latencyMs / 1000).toFixed(2)} s` : `${Math.round(latencyMs)} ms`;
  };
  const formatUsd = (amount: number | undefined) => new Intl.NumberFormat('en-US', {
    style: 'currency',
    currency: 'USD',
    minimumFractionDigits: 4,
    maximumFractionDigits: 6,
  }).format(amount ?? 0);
  return <Shell user={user} onLogout={onLogout}>
    <header className="topbar">
      <div><p className="kicker">Management overview</p><h1>Operations</h1></div>
      <div className="ops-header-actions">
        <span className="ops-updated" aria-live="polite">
          {lastUpdated ? `Updated ${lastUpdated.toLocaleTimeString()}` : loading ? 'Loading live data…' : 'No live data'}
        </span>
        <button className="ops-refresh-button" type="button" onClick={() => setRefreshKey(key => key + 1)}><RotateCcw size={15}/>Refresh now</button>
      </div>
    </header>
    <section className="workspace ops-dashboard">
      {loadError && <p className="ops-load-error" role="alert">{loadError}{metrics && claimsStatus ? ' Showing the last successfully loaded data.' : ''}</p>}
      <ClaimStatusChart status={claimsStatus} loading={loading}/>
      <section className="ops-section" aria-labelledby="workflow-performance-heading">
        <div className="ops-section-heading">
          <div>
            <h2 id="workflow-performance-heading">Workflow performance</h2>
            <p>Workflow counters and estimated model spend since the API last started.</p>
          </div>
          <span>Refreshes every 5 seconds</span>
        </div>
        <div className="metric-grid ops-metric-grid">
          <article className="ops-metric-card">
            <small>Triage runs</small>
            <b>{metrics?.runs ?? '—'}</b>
            <p>Workflow attempts started since the API started.</p>
          </article>
          <article className="ops-metric-card" title={latencySamples ? `Calculated from ${latencyWindow}; time is measured until a result or handler pause.` : 'No triage runs have returned a result or paused for handler review yet.'}>
            <small>P50 · typical latency</small>
            <b>{formatLatency(metrics?.latency_p50_ms)}</b>
            <p>About half of recorded runs returned a result or paused within this time.</p>
          </article>
          <article className="ops-metric-card" title={latencySamples ? `Calculated from ${latencyWindow}; time is measured until a result or handler pause.` : 'No triage runs have returned a result or paused for handler review yet.'}>
            <small>P95 · slower-run latency</small>
            <b>{formatLatency(metrics?.latency_p95_ms)}</b>
            <p>95% of recorded runs returned a result or paused within this time; 5% took longer.</p>
          </article>
          <article className="ops-metric-card">
            <small>Guarded runs</small>
            <b>{metrics?.guard_hits ?? '—'}</b>
            <p>Runs where personal data or suspicious instructions were detected.</p>
          </article>
          <article className="ops-metric-card">
            <small>Failed runs</small>
            <b>{metrics?.errors ?? '—'}</b>
            <p>Workflow executions that ended with an error.</p>
          </article>
          <article className="ops-metric-card">
            <small>Estimated LLM spend · USD</small>
            <b>{formatUsd(metrics?.cost_usd)}</b>
            <p>Combined model usage cost; this is not a per-claim amount.</p>
          </article>
        </div>
        <p className="ops-sample-note">
          Latency percentiles use {latencySamples ? latencyWindow : 'no recorded runs yet'} since the API started.
          {latencySamples === 1 ? ' P50 and P95 are equal because there is only one sample.' : ''}
          {' '}Elapsed time ends when the workflow returns a result or pauses for handler action.
        </p>
      </section>
    </section>
  </Shell>;
}

function ClaimStatusChart({ status, loading }: { status: any; loading: boolean }) {
  const decisions = status?.decision_counts as Record<string, number> | undefined;
  const statusCounts = status?.status_counts as Record<string, number> | undefined;
  const rows = Object.entries(decisions || {});
  const maximum = Math.max(1, ...rows.map(([, count]) => count));
  const awaitingHandler = Object.entries(statusCounts || {}).reduce(
    (total, [name, count]) => name.startsWith('awaiting_') ? total + count : total,
    0,
  );
  const documentAndSiuFollowUps = (statusCounts?.awaiting_documents || 0) + (statusCounts?.awaiting_siu_review || 0);
  return (
    <section className="panel live-claims">
      <div className="ops-claim-heading">
        <div><h2>Portfolio overview</h2><p>Current claim volume and work waiting on a handler.</p></div>
        <b>{status ? `${status.total_claims} claims · updated ${new Date(status.updated_at).toLocaleTimeString()}` : loading ? 'Loading…' : 'No status data'}</b>
      </div>
      <div className="ops-backlog-strip" aria-label="Claim workload summary">
        <div><small>Claims tracked</small><b>{status?.total_claims ?? '—'}</b><span>Across all products</span></div>
        <div><small>Awaiting handler</small><b>{status ? awaitingHandler : '—'}</b><span>Approval, documents, or SIU review</span></div>
        <div><small>Documents / SIU</small><b>{status ? documentAndSiuFollowUps : '—'}</b><span>Follow-up work still required</span></div>
      </div>
      <div className="claim-status-summary" aria-label="Claims by workflow status">{Object.entries(statusCounts || {}).map(([name, count]) => <div key={name}><span>{name.replaceAll('_', ' ')}</span><b>{count as number}</b></div>)}</div>
      <div className="status-chart" role="img" aria-label="Claim counts by current triage assessment">
        {rows.map(([name, count]) => <div className="status-bar-row" key={name}>
          <span>{name.replaceAll('_', ' ')}</span><div><i style={{ width: `${(count / maximum) * 100}%` }}/></div><b>{count}</b>
        </div>)}
      </div>
      {!loading && !status && <p className="ops-empty-state">Claim status is not available right now.</p>}
      <small className="live-caption">Decision bars are scaled against the largest decision count shown.</small>
    </section>
  );
}

type UsageMonth = {
  month: string;
  request_count: number;
  embedding_requests: number;
  chat_completion_requests: number;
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
          <div className="panel-heading"><span>MONTHLY LLM COST · LAST 12 MONTHS</span><b>{selected?.request_count || 0} model API calls this month</b></div>
          <div className="usage-chart" role="img" aria-label="LLM usage cost by month">
            {months.map(row => <div className="usage-month-bar" key={row.month} title={`${row.month}: $${row.total_cost_usd.toFixed(6)}`}>
              <span>${row.total_cost_usd < 0.01 ? row.total_cost_usd.toFixed(4) : row.total_cost_usd.toFixed(2)}</span>
              <i style={{ height: `${Math.max(row.total_cost_usd ? 4 : 0, (row.total_cost_usd / maxCost) * 100)}%` }}/>
              <small>{row.month.slice(5)}</small>
            </div>)}
          </div>
          <div className="pricing-note">
            This month: {selected?.chat_completion_requests || 0} chat completions · {selected?.embedding_requests || 0} embedding calls.
            Chat completion runs for policy wording Q&amp;A; claim details and triage use structured data and deterministic policy rules.
            Embeddings support semantic clause retrieval. Rates per 1M tokens: chat input ${usage?.rates_per_million_tokens.llm_input_usd} · chat output ${usage?.rates_per_million_tokens.llm_output_usd} · embeddings ${usage?.rates_per_million_tokens.embedding_input_usd}.
          </div>
        </section>
        <section className="panel model-usage-panel">
          <div className="panel-heading"><span>MODEL BREAKDOWN · {month}</span></div>
          <div className="model-usage-table"><div><b>Model</b><b>Type</b><b>API calls</b><b>Request tokens</b><b>Response tokens</b><b>Total cost</b></div>
            {(usage?.models || []).map((model: any) => <div key={model.model}><span>{model.model}</span><span>{model.type === 'embedding' ? 'Embedding' : 'Chat completion'}</span><span>{Number(model.requests).toLocaleString('en-IN')}</span><span>{Number(model.request_tokens).toLocaleString('en-IN')}</span><span>{Number(model.response_tokens).toLocaleString('en-IN')}</span><b>${Number(model.request_cost_usd + model.response_cost_usd).toFixed(6)}</b></div>)}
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
        .then(response => response.ok ? response.json() : null)
        .then(setUser)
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
