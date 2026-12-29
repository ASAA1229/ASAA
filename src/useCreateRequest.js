import { useEffect, useRef } from "react";

/** Open a page's create form once for each "Create new" choice made in the page header. */
export function useCreateRequest(request, ready, open) {
  const handled = useRef(0);
  useEffect(() => {
    if (!request || !ready || handled.current === request) return;
    handled.current = request;
    open();
  });
}
