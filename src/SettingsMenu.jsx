import { useEffect, useRef, useState } from "react";
import { FileText, LogOut, PlugZap, Settings, SlidersHorizontal } from "lucide-react";

/** The account, connection and sign-out choices behind one icon. A mouse opens it by pointing; a click or key keeps it open. */
export default function SettingsMenu({ name, email, signedIn, onConnection, onSettings, onPrivacy, onSignOut }) {
  const [open, setOpen] = useState(""); // "", "hover" or "pinned"
  const root = useRef(null);
  const button = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    const onKey = event => { if (event.key === "Escape") { setOpen(""); button.current?.focus(); } };
    const onPress = event => { if (!root.current?.contains(event.target)) setOpen(""); };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPress);
    return () => { document.removeEventListener("keydown", onKey); document.removeEventListener("pointerdown", onPress); };
  }, [open]);
  const choose = action => () => { setOpen(""); button.current?.focus(); action(); };
  return <div className="settings-menu" ref={root}
    onPointerEnter={event => { if (event.pointerType === "mouse") setOpen(current => current || "hover"); }}
    onPointerLeave={() => setOpen(current => (current === "hover" ? "" : current))}
    onBlur={event => { if (event.relatedTarget && !root.current?.contains(event.relatedTarget)) setOpen(""); }}>
    <button ref={button} className="icon-btn" aria-label="Settings and account" aria-expanded={!!open} aria-controls="settings-menu"
      onClick={() => setOpen(current => (current === "pinned" ? "" : "pinned"))}><Settings size={20}/></button>
    {open && <div className="settings-drop" id="settings-menu"><div className="settings-card">
      <div className="settings-account"><b>{name}</b>{email && <small>{email}</small>}</div>
      <button onClick={choose(onConnection)}><PlugZap size={16}/>Connection settings</button>
      {onSettings && <button onClick={choose(onSettings)}><SlidersHorizontal size={16}/>All settings</button>}
      {onPrivacy && <button onClick={choose(onPrivacy)}><FileText size={16}/>Privacy notice</button>}
      {signedIn && <button onClick={choose(onSignOut)}><LogOut size={16}/>Sign out</button>}
    </div></div>}
  </div>;
}
