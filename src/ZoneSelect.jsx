import { memo, useMemo } from "react";
import { allZones, offsetLabel } from "./timeZones.js";

const labelOf = zone => { try { return `${zone.replace(/_/g, " ")} (${offsetLabel(zone)})`; } catch { return `${zone} (not a known time zone)`; } };

/** Several hundred choices, so they are rendered once and not again on every keystroke in the form around them. */
const ZoneOptions = memo(function ZoneOptions({ extra }) {
  const groups = useMemo(() => {
    const map = new Map();
    for (const zone of [...allZones(), ...(extra ? [extra] : [])]) {
      const region = zone.includes("/") ? zone.split("/")[0] : "Other";
      map.set(region, [...(map.get(region) || []), [zone, labelOf(zone)]]);
    }
    return [...map];
  }, [extra]);
  return groups.map(([region, zones]) => <optgroup key={region} label={region}>{zones.map(([zone, text]) => <option key={zone} value={zone}>{text}</option>)}</optgroup>);
});

/** Time-zone choices grouped by region, each with its current offset. `none` labels the empty choice. */
export default function ZoneSelect({ value, onChange, none = "Not set", required = false }) {
  return <select required={required} value={value || ""} onChange={e => onChange(e.target.value)}>
    <option value="">{none}</option>
    <ZoneOptions extra={value && !allZones().includes(value) ? value : ""} />
  </select>;
}
