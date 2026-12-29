// Dates and time zones. The browser already knows the zone of the device; nothing here needs a library or a service.

const pad = value => String(value).padStart(2, "0");
/** A calendar date (YYYY-MM-DD) where this device is, not in UTC: before 05:30 in India the UTC date is still yesterday. */
export const localDate = (date = new Date()) => `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
export const today = () => localDate();
export const plusDays = days => { const date = new Date(); date.setDate(date.getDate() + days); return localDate(date); };

// Browsers may still report a zone by its former name; servers can lack those names.
const RENAMED = { "Asia/Calcutta": "Asia/Kolkata", "Asia/Katmandu": "Asia/Kathmandu", "Asia/Rangoon": "Asia/Yangon", "Asia/Saigon": "Asia/Ho_Chi_Minh",
  "Europe/Kiev": "Europe/Kyiv", "America/Buenos_Aires": "America/Argentina/Buenos_Aires", "Africa/Asmera": "Africa/Asmara", "Atlantic/Faeroe": "Atlantic/Faroe",
  "America/Godthab": "America/Nuuk", "Pacific/Truk": "Pacific/Chuuk", "Pacific/Ponape": "Pacific/Pohnpei", "America/Indianapolis": "America/Indiana/Indianapolis",
  "America/Louisville": "America/Kentucky/Louisville", "America/Catamarca": "America/Argentina/Catamarca", "America/Cordoba": "America/Argentina/Cordoba",
  "America/Jujuy": "America/Argentina/Jujuy", "America/Mendoza": "America/Argentina/Mendoza", "America/Coral_Harbour": "America/Atikokan" };
const current = zone => RENAMED[zone] || zone;

/** The zone of this device, for example Asia/Kolkata. */
export const deviceZone = () => { try { return current(Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"); } catch { return "UTC"; } };

let cache;
export function allZones() {
  if (!cache) {
    const listed = typeof Intl.supportedValuesOf === "function" ? Intl.supportedValuesOf("timeZone") : [];
    cache = [...new Set([...listed.map(current), deviceZone(), "UTC"])].sort();
  }
  return cache;
}

const formatters = new Map();
function partsIn(zone, instant) {
  if (!formatters.has(zone)) {
    formatters.set(zone, new Intl.DateTimeFormat("en-GB", { timeZone: zone, hourCycle: "h23", weekday: "short", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" }));
  }
  return Object.fromEntries(formatters.get(zone).formatToParts(instant).map(part => [part.type, part.value]));
}
/** Minutes ahead of UTC in a zone at an instant. */
export function offsetMinutes(zone, instant) {
  const p = partsIn(zone, instant);
  return Math.round((Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute) - Math.floor(instant.getTime() / 60000) * 60000) / 60000);
}
export function offsetLabel(zone, instant = new Date()) {
  const minutes = offsetMinutes(zone, instant);
  const size = Math.abs(minutes);
  return `UTC${minutes < 0 ? "-" : "+"}${pad(Math.floor(size / 60))}:${pad(size % 60)}`;
}
/** The instant when clocks in `zone` show this date and time, or null when the input is incomplete. Daylight saving is included. */
export function instantAt(date, time, zone) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date || "") || !/^\d{2}:\d{2}$/.test(time || "") || !zone) return null;
  const wall = Date.parse(`${date}T${time}:00Z`);
  if (Number.isNaN(wall)) return null;
  try {
    // The second pass settles times close to a daylight-saving change.
    const first = wall - offsetMinutes(zone, new Date(wall)) * 60000;
    return new Date(wall - offsetMinutes(zone, new Date(first)) * 60000);
  } catch { return null; }
}
/** What a clock in `zone` shows: { date, time, weekday, working } with working = Monday to Friday, 09:00 to 18:00. */
export function clockIn(zone, instant) {
  const p = partsIn(zone, instant);
  const hour = Number(p.hour);
  return { date: `${p.year}-${p.month}-${p.day}`, time: `${p.hour}:${p.minute}`, weekday: p.weekday, working: !["Sat", "Sun"].includes(p.weekday) && hour >= 9 && hour < 18 };
}

// Places whose zone does not carry their name. Countries that span several zones are left out on purpose: the city decides.
const PLACES = {
  "Asia/Kolkata": "india,in,hyderabad,bengaluru,bangalore,chennai,mumbai,pune,delhi,new delhi,noida,gurugram,gurgaon,ahmedabad,kochi,visakhapatnam,vijayawada,warangal,telangana,andhra pradesh,karnataka,tamil nadu,maharashtra,kerala",
  "Europe/London": "united kingdom,uk,gb,england,scotland,wales,manchester,birmingham,edinburgh,leeds,bristol", "Europe/Dublin": "ireland,ie",
  "Europe/Berlin": "germany,de,munich,frankfurt,hamburg,cologne", "Europe/Paris": "france,fr,lyon", "Europe/Amsterdam": "netherlands,nl,rotterdam", "Europe/Madrid": "spain,es,barcelona",
  "Europe/Rome": "italy,it,milan", "Europe/Zurich": "switzerland,ch,geneva", "Europe/Stockholm": "sweden,se", "Europe/Oslo": "norway,no", "Europe/Copenhagen": "denmark,dk",
  "Europe/Helsinki": "finland,fi", "Europe/Warsaw": "poland,pl,krakow", "Europe/Lisbon": "portugal,pt", "Europe/Vienna": "austria,at", "Europe/Brussels": "belgium,be", "Europe/Istanbul": "turkey,tr",
  "Asia/Dubai": "united arab emirates,uae,ae,abu dhabi,sharjah", "Asia/Riyadh": "saudi arabia,sa,jeddah", "Asia/Qatar": "doha,qa", "Asia/Kuwait": "kw", "Asia/Jerusalem": "israel,il,tel aviv",
  "Asia/Singapore": "sg", "Asia/Hong_Kong": "hk", "Asia/Tokyo": "japan,jp,osaka", "Asia/Seoul": "south korea,kr", "Asia/Shanghai": "china,cn,beijing,shenzhen", "Asia/Manila": "philippines,ph,cebu",
  "Asia/Bangkok": "thailand,th", "Asia/Kuala_Lumpur": "malaysia,my", "Asia/Dhaka": "bangladesh,bd", "Asia/Colombo": "sri lanka,lk", "Asia/Kathmandu": "nepal,np", "Asia/Karachi": "pakistan,pk,lahore,islamabad", "Asia/Ho_Chi_Minh": "vietnam,vn,hanoi",
  "Africa/Johannesburg": "south africa,za,cape town", "Africa/Lagos": "nigeria,ng", "Africa/Nairobi": "kenya,ke", "Africa/Cairo": "egypt,eg", "Pacific/Auckland": "new zealand,nz,wellington",
  "America/New_York": "washington dc,boston,atlanta,miami,philadelphia,charlotte,new jersey", "America/Chicago": "dallas,houston,austin,minneapolis,texas,illinois",
  "America/Denver": "colorado,salt lake city", "America/Los_Angeles": "california,san francisco,seattle,san jose,san diego,portland", "America/Toronto": "ottawa,montreal,ontario", "America/Vancouver": "british columbia"
};
const plain = text => String(text || "").toLowerCase().replace(/[^a-z\s,]/g, " ").replace(/\s+/g, " ").trim();
let index;
function placeIndex() {
  if (!index) {
    index = new Map();
    // "America/Argentina/Buenos_Aires" is found as "buenos aires".
    for (const zone of allZones()) if (zone.includes("/") && !zone.startsWith("Etc/")) index.set(plain(zone.split("/").pop().replace(/_/g, " ")), zone);
    for (const [zone, names] of Object.entries(PLACES)) for (const name of names.split(",")) index.set(name, zone);
  }
  return index;
}
/** The zone for a place such as "Hyderabad, India" or "GB"; empty when it is unknown or could be several zones. */
export function zoneForPlace(text) {
  const places = placeIndex();
  const whole = plain(text).replace(/,/g, " ").replace(/\s+/g, " ").trim();
  for (const part of [whole, ...plain(text).split(",").map(item => item.trim())]) if (part && places.has(part)) return places.get(part);
  return "";
}
