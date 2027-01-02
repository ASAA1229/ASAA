// The published privacy notice: loaded once per session, shown until the person confirms having read this version.
import { useCallback, useEffect, useState } from "react";
import { day } from "./format.js";

export function usePrivacyNotice(api, connected) {
  const [state, setState] = useState({ notice: null, acceptedAt: null });
  useEffect(() => {
    if (!connected) { setState({ notice: null, acceptedAt: null }); return undefined; }
    let live = true;
    // Without an answer (an older server, for example) the person simply works on; the notice is asked for again at the next sign-in.
    api("/api/v1/privacy/notice").then(data => { if (live && data?.notice) setState({ notice: data.notice, acceptedAt: data.accepted_at }); }).catch(() => {});
    return () => { live = false; };
  }, [api, connected]);
  const accept = useCallback(async () => {
    const answer = await api("/api/v1/privacy/notice/accept", { method: "POST", body: JSON.stringify({ notice_id: state.notice.id }) });
    setState(current => ({ ...current, acceptedAt: answer.accepted_at }));
  }, [api, state.notice]);
  return { ...state, accept };
}

export function PrivacyNoticeDialog({ notice, acceptedAt, accept, onClose }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const confirm = async () => {
    setBusy(true); setError("");
    try { await accept(); onClose(); } catch (e) { setError(e.message || "This could not be saved."); setBusy(false); }
  };
  return <div className="privacy-notice"><p className="field-help">Version {notice.number}, published {day(notice.published_at)}</p>
    <div className="privacy-text" tabIndex={0} role="region" aria-label="Text of the privacy notice">{notice.body}</div>
    {error && <div className="form-error" role="alert">{error}</div>}
    <div className="modal-actions">{acceptedAt ? <><span className="field-help">You confirmed this version on {day(acceptedAt)}.</span><button className="btn btn-quiet" onClick={onClose}>Close</button></>
      : <><button className="btn btn-quiet" onClick={onClose}>Later</button><button className="btn btn-primary" disabled={busy} onClick={confirm}>I have read this notice</button></>}</div></div>;
}
