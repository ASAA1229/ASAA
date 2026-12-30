import { useEffect, useState } from "react";

const HEADINGS = ".panel h2, .people-panel h2, .payroll-panel h2";
const outline = root => [...root.querySelectorAll(HEADINGS)].map(node => node.textContent.trim()).filter(Boolean);

/** A wide table scrolls inside its box, so the box must be reachable with the keyboard and have a name. */
function reachable(table) {
  const box = table.closest(".table-wrap, .people-table-wrap, .payroll-table-wrap");
  if (!box || box.hasAttribute("tabindex")) return;
  const heading = table.closest("section, .panel")?.querySelector("h2, h3")?.textContent.trim();
  box.tabIndex = 0;
  box.setAttribute("role", "group");
  box.setAttribute("aria-label", heading ? `${heading}, table` : "Table");
}

/** Give each cell the name of its column. On a phone the styles show a table row as a card and use this name as the label. */
function labelTables(root) {
  for (const table of root.querySelectorAll("table")) {
    const names = [...table.querySelectorAll("thead th")].map(node => node.textContent.trim());
    reachable(table);
    if (!names.length) continue;
    table.dataset.stack = "";
    for (const row of table.tBodies[0]?.rows || []) for (const [index, cell] of [...row.cells].entries()) {
      if (cell.colSpan === 1 && names[index] && cell.dataset.label !== names[index]) cell.dataset.label = names[index];
    }
  }
}

/** The section titles on the open page, kept current while records load. Pages need no code of their own for this. */
export function usePageOutline(id) {
  const [titles, setTitles] = useState([]);
  useEffect(() => {
    const root = document.getElementById(id);
    if (!root) return undefined;
    const read = () => { labelTables(root); const next = outline(root); setTitles(current => (current.join("\n") === next.join("\n") ? current : next)); };
    read();
    const observer = new MutationObserver(read);
    observer.observe(root, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, [id]);
  return titles;
}

/** Move to a section by its position, and put the keyboard focus there. */
export function goToSection(id, index) {
  const node = [...(document.getElementById(id)?.querySelectorAll(HEADINGS) || [])].filter(item => item.textContent.trim())[index];
  if (!node) return;
  node.tabIndex = -1;
  node.scrollIntoView({ block: "start" });
  node.focus({ preventScroll: true });
}
