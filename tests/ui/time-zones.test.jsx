import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import AdministrationWorkspace from "../../src/AdministrationWorkspace.jsx";
import MeetingPlanner from "../../src/MeetingPlanner.jsx";
import PeopleWorkspace from "../../src/PeopleWorkspace.jsx";
import { allZones, clockIn, deviceZone, instantAt, localDate, offsetLabel, zoneForPlace } from "../../src/timeZones.js";
import { axeViolations } from "./helpers.js";

afterEach(() => { cleanup(); vi.useRealTimers(); });
const change = (node, value) => fireEvent.change(node, { target: { value } });

describe("time-zone maths", () => {
  it.each([
    ["2026-03-10", "15:30", "Asia/Kolkata", "2026-03-10T10:00:00.000Z"],
    ["2026-01-15", "09:00", "America/New_York", "2026-01-15T14:00:00.000Z"],
    ["2026-07-15", "09:00", "America/New_York", "2026-07-15T13:00:00.000Z"], // daylight saving
    ["2026-03-08", "03:30", "America/New_York", "2026-03-08T07:30:00.000Z"], // the hour after clocks go forward
    ["2026-11-01", "03:00", "America/New_York", "2026-11-01T08:00:00.000Z"], // the morning clocks go back
    ["2026-01-01", "00:15", "Pacific/Auckland", "2025-12-31T11:15:00.000Z"],
    ["2026-05-05", "12:00", "Asia/Kathmandu", "2026-05-05T06:15:00.000Z"]
  ])("%s %s in %s is %s", (date, time, zone, expected) => {
    const instant = instantAt(date, time, zone);
    expect(instant.toISOString()).toBe(expected);
    expect(clockIn(zone, instant)).toMatchObject({ date, time });
  });

  it("refuses incomplete input instead of guessing", () => {
    for (const args of [["", "09:00", "UTC"], ["2026-01-01", "", "UTC"], ["2026-01-01", "09:00", ""], ["2026-01-01", "09:00", "Nowhere/City"]]) expect(instantAt(...args)).toBeNull();
  });

  it("knows working hours and offsets", () => {
    expect(clockIn("Asia/Kolkata", new Date("2026-03-10T03:30:00Z")).working).toBe(true); // Tuesday 09:00
    expect(clockIn("Asia/Kolkata", new Date("2026-03-10T12:30:00Z")).working).toBe(false); // 18:00
    expect(clockIn("Asia/Kolkata", new Date("2026-03-14T06:00:00Z")).working).toBe(false); // Saturday
    expect(offsetLabel("Asia/Kolkata")).toBe("UTC+05:30");
    expect(offsetLabel("America/New_York", new Date("2026-01-15T00:00:00Z"))).toBe("UTC-05:00");
  });

  it.each([["Hyderabad, India", "Asia/Kolkata"], ["IN", "Asia/Kolkata"], ["London", "Europe/London"], ["Austin, Texas", "America/Chicago"], ["new york", "America/New_York"],
    ["Buenos Aires", "America/Argentina/Buenos_Aires"], ["", ""], ["USA", ""], ["Atlantis", ""]])("finds the zone of %s", (place, zone) => { expect(zoneForPlace(place)).toBe(zone); });

  it("offers current zone names only and includes this device's zone", () => {
    expect(allZones()).toContain("Asia/Kolkata");
    expect(allZones()).not.toContain("Asia/Calcutta");
    expect(allZones()).toContain(deviceZone());
  });

  it("uses the date on this device, not the UTC date", () => {
    const early = new Date(2026, 2, 10, 0, 30);
    expect(localDate(early)).toBe("2026-03-10");
    expect(localDate(new Date(2026, 2, 10, 23, 30))).toBe("2026-03-10");
  });
});

describe("time zones in the portal", () => {
  it("sets a new employee's zone from the work location and saves both", async () => {
    const writes = [];
    const api = async (path, options = {}) => { if (options.method) { writes.push(JSON.parse(options.body)); return { id: "e1" }; } return []; };
    render(<PeopleWorkspace name="People directory" api={api} claims={{ permissions: ["hr:employee:read", "hr:employee:write", "hr:employment:write"] }} connected />);
    const form = within(await screen.findByRole("form", { name: "Add employee" }));
    change(form.getByLabelText("First name"), "Asha"); change(form.getByLabelText("Last name"), "Rao"); change(form.getByLabelText("Employment type"), "Employee");
    change(form.getByLabelText("Work location (optional)"), "Austin, Texas");
    expect(form.getByLabelText("Time zone").value).toBe("America/Chicago");
    change(form.getByLabelText("Work location (optional)"), "Hyderabad");
    expect(form.getByLabelText("Time zone").value).toBe("Asia/Kolkata");
    change(form.getByLabelText("Time zone"), "Europe/London");
    change(form.getByLabelText("Work location (optional)"), "Hyderabad, India");
    expect(form.getByLabelText("Time zone").value).toBe("Europe/London"); // a choice made by hand stays
    fireEvent.click(form.getByRole("button", { name: /Add employee/ }));
    await waitFor(() => expect(writes).toHaveLength(2));
    expect(writes[0].time_zone).toBe("Europe/London");
    expect(writes[1].work_location).toBe("Hyderabad, India");
  });

  it("edits the organization profile with only the fields the server accepts, starting from a sensible zone", async () => {
    const saved = { id: "p1", organization_id: "org-1", display_name: "ASAA", legal_name: null, lifecycle_status: "Active", country_code: "IN", timezone: null, website: null,
      registration_reference: null, registered_address: null, version: 3, created_at: "x", updated_at: "x", updated_by: "o" };
    const writes = [];
    const api = async (path, options = {}) => { if (options.method) { writes.push([options.method, JSON.parse(options.body)]); return saved; } return path.endsWith("/profile") ? saved : []; };
    render(<AdministrationWorkspace name="Organization & entities" api={api} claims={{ permissions: ["organization:profile:read", "organization:profile:write", "organization:structure:read"] }} connected />);
    fireEvent.click(await screen.findByRole("button", { name: "Edit profile" }));
    expect(screen.getByLabelText("Time zone").value).toBe("Asia/Kolkata");
    fireEvent.click(screen.getByRole("button", { name: "Save profile" }));
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0]).toEqual(["PATCH", { display_name: "ASAA", legal_name: null, lifecycle_status: "Active", country_code: "IN", timezone: "Asia/Kolkata", website: null, registration_reference: null, expected_version: 3 }]);
  });

  it("shows a call in everyone's time and the hours that suit all", async () => {
    const people = [["Asha", "Asia/Kolkata", "Active"], ["Ben", "Europe/London", "Active"], ["Gone", "Asia/Tokyo", "Inactive"], ["NoZone", null, "Active"]]
      .map(([first_name, time_zone, status], id) => ({ id: String(id), first_name, last_name: "Test", time_zone, status }));
    const { container } = render(<MeetingPlanner api={async () => people} claims={{ permissions: ["hr:employee:read"] }} connected />);
    await screen.findByText("Ben Test");
    change(screen.getByLabelText("Date"), "2026-03-10"); change(screen.getByLabelText("Time"), "15:00"); change(screen.getByLabelText("In time zone"), "Asia/Kolkata");
    const row = name => screen.getByText(name).closest("tr").textContent;
    expect(row("Ben Test")).toContain("09:30");
    expect(row("Asha Test")).toContain("15:00");
    expect(screen.queryByText("Gone Test")).toBeNull();
    if (["Asia/Kolkata", "Europe/London"].includes(deviceZone())) {
      expect([...container.querySelectorAll("[aria-pressed]")].map(button => button.textContent)).toEqual(["15:00", "16:00", "17:00"]);
    }
    change(screen.getByLabelText("Add another time zone"), "Australia/Sydney");
    expect(screen.getByText(/No hour on this day/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Remove Australia/Sydney" }));
    expect(screen.queryByText("Australia/Sydney", { selector: "b" })).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });
});
