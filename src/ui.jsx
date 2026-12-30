// Small shared pieces: loading placeholders, the refresh icon and forms that fold away on a phone.
import { useId, useState } from "react";
import { ChevronDown, RefreshCw } from "lucide-react";

/** Grey rows in place of records that are on their way. They keep the space, so nothing jumps when the records arrive. */
export function Skeleton({ rows = 4, label = "Loading…" }) {
  return <div className="skeleton" role="status"><span className="status-quiet">{label}</span>{Array.from({ length: rows }, (_, i) => <i key={i} aria-hidden="true"/>)}</div>;
}

/** A whole page on its way: a few number cards and a list. */
export function PageSkeleton({ label = "Loading the page…" }) {
  return <div className="page-skeleton" role="status"><span className="status-quiet">{label}</span><div aria-hidden="true">{[0, 1, 2, 3].map(i => <i key={i}/>)}</div><i aria-hidden="true"/><i aria-hidden="true"/></div>;
}

/** Reload one panel. Its records stay on screen; only the icon turns. */
export function RefreshButton({ onClick, loading = false, disabled = false, label = "Refresh" }) {
  return <button type="button" className="icon-btn refresh-btn" title={label} aria-label={label} aria-busy={loading} onClick={() => onClick()} disabled={loading || disabled}><RefreshCw size={16} className={loading ? "spin" : ""}/></button>;
}

/** On a phone a long form would push the records far down, so it starts closed there. On wider screens the form is always open. */
export function FormFold({ children }) {
  const name = children.props["aria-label"];
  const [open, setOpen] = useState(false);
  const id = useId();
  return <div className="form-fold" data-open={open}>
    <button type="button" className="btn btn-quiet form-fold-toggle" aria-expanded={open} aria-controls={id} onClick={() => setOpen(value => !value)}><ChevronDown size={15}/>{open ? "Close" : "Open"} form: {name}</button>
    <div id={id} className="form-fold-body">{children}</div>
  </div>;
}
