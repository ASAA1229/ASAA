import { createContext, useContext, useEffect, useRef } from "react";

/** The latest "Create new" choice: { key, request }. `request` grows by one per choice, so the same choice works twice. */
export const CreateRequestContext = createContext({ key: "", request: 0 });

/** Open a panel's form once for each matching choice. `forms` maps a choice key to the function that opens its form. */
export function useCreateRequest(forms, ready = true) {
  const { key, request } = useContext(CreateRequestContext);
  const handled = useRef(0);
  useEffect(() => {
    const open = forms[key];
    if (!request || !ready || !open || handled.current === request) return;
    handled.current = request;
    open();
  });
}

/** Bring a form into view and put the cursor in its first field, waiting while its page loads. Calls `missing` when it never appears. */
export function focusForm(selector, missing, waitMs = 10000) {
  const started = Date.now();
  const timer = setInterval(() => {
    const target = document.querySelector(selector);
    const field = target?.matches("form") ? target.querySelector("input:not([disabled]),select:not([disabled]),textarea:not([disabled])") : target;
    const folded = field?.closest(".form-fold")?.querySelector(".form-fold-toggle[aria-expanded=false]");
    if (folded) folded.click(); // folded on a phone: open it now, reach the field on the next round
    else if (field) { clearInterval(timer); target.scrollIntoView?.({ block: "center" }); field.focus({ preventScroll: true }); }
    else if (Date.now() - started > waitMs) { clearInterval(timer); missing(); }
  }, 60);
  return () => clearInterval(timer);
}
