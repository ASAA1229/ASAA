import { useMemo, useState } from "react";
import { employeeName, useOptions } from "./RecordSelect.jsx";
import { clockIn, deviceZone, instantAt, offsetLabel, today } from "./timeZones.js";
import ZoneSelect from "./ZoneSelect.jsx";

const zoneName = zone => zone.replace(/_/g, " ");
const nextHour = () => `${String((new Date().getHours() + 1) % 24).padStart(2, "0")}:00`;

/** Shows what one call time means for everyone: each time zone in use, who is there, and which hours suit all of them. Nothing is stored. */
export default function MeetingPlanner({ api, claims = {}, connected }) {
  const permissions = Array.isArray(claims.permissions) ? claims.permissions : [];
  const here = deviceZone();
  const [call, setCall] = useState({ date: today(), time: nextHour(), zone: here });
  const [added, setAdded] = useState([]);
  const employees = useOptions(api, "/api/v1/hr/employees", connected && permissions.includes("hr:employee:read"));

  const rows = useMemo(() => {
    const people = new Map([[call.zone, []], [here, []], ...added.map(zone => [zone, []])]);
    for (const person of employees || []) {
      if (!person.time_zone || ["Inactive", "Offboarding"].includes(person.status)) continue;
      people.set(person.time_zone, [...(people.get(person.time_zone) || []), employeeName(person)]);
    }
    people.delete("");
    return [...people];
  }, [employees, added, call.zone, here]);

  const instant = instantAt(call.date, call.time, call.zone);
  // Whole hours of the chosen day, on the clock of the chosen zone, when every listed zone is inside working hours.
  const shared = useMemo(() => Array.from({ length: 24 }, (_, hour) => `${String(hour).padStart(2, "0")}:00`).filter(time => {
    const at = instantAt(call.date, time, call.zone);
    return at && rows.every(([zone]) => clockIn(zone, at).working);
  }), [call.date, call.zone, rows]);

  if (!connected) return null;
  const set = (key, value) => setCall(current => ({ ...current, [key]: value }));
  return <section className="panel list-panel" aria-label="Call planner">
    <div className="list-heading"><div><h2>Call planner</h2><p>Choose a time to see it in every time zone your people work in. Working hours are Monday to Friday, 09:00 to 18:00.</p></div></div>
    <div className="form-grid">
      <label className="field"><span>Date</span><input type="date" value={call.date} onChange={e => set("date", e.target.value)} /></label>
      <label className="field"><span>Time</span><input type="time" value={call.time} onChange={e => set("time", e.target.value)} /></label>
      <label className="field"><span>In time zone</span><ZoneSelect required value={call.zone} none="Select..." onChange={value => set("zone", value || here)} /></label>
      <label className="field"><span>Add another time zone</span><ZoneSelect value="" none="Select..." onChange={value => value && setAdded(list => (list.includes(value) ? list : [...list, value]))} /></label>
    </div>
    {!instant ? <p className="field-help" role="status">Enter a date and a time.</p> : <div className="table-wrap" tabIndex={0} role="region" aria-label="Call time in each time zone"><table>
      <thead><tr><th>Time zone</th><th>Local time</th><th>Day</th><th>Working hours</th><th>People</th></tr></thead>
      <tbody>{rows.map(([zone, people]) => { const local = clockIn(zone, instant); return <tr key={zone} className={local.working ? "" : "planner-out"}>
        <td><b>{zoneName(zone)}</b><small>{offsetLabel(zone, instant)}{zone === here ? ", your device" : ""}</small></td><td><b>{local.time}</b></td><td>{local.weekday} {local.date}</td>
        <td>{local.working ? "Yes" : "No"}</td><td className="planner-days">{people.join(", ") || "-"}{added.includes(zone) && !people.length && <button className="btn btn-quiet" aria-label={`Remove ${zoneName(zone)}`} onClick={() => setAdded(list => list.filter(item => item !== zone))}>Remove</button>}</td></tr>; })}</tbody></table></div>}
    {rows.length > 1 && <div className="list-tools"><span>{shared.length ? "Hours that suit everyone:" : "No hour on this day is inside working hours everywhere."}</span>
      <div className="workforce-buttons">{shared.map(time => <button key={time} className="btn btn-quiet" aria-pressed={call.time === time} onClick={() => set("time", time)}>{time}</button>)}</div></div>}
  </section>;
}
