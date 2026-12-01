import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { OperationalReportsPanel } from "../../src/PlatformWorkspaces.jsx";

const body = { generated_at: "2026-11-30T00:00:00Z", sources: ["hr_employees"], data: { total: 3, by_status: { Active: 3 } } };

describe("operational reports panel", () => {
  it("renders only reports the session may read", async () => {
    const api = vi.fn(async () => body);
    render(<OperationalReportsPanel api={api} claims={{ permissions: ["hr:employee:read"] }} connected />);
    expect(await screen.findByText("Headcount")).toBeInTheDocument();
    expect(screen.queryByText(/Payroll summary/)).toBeNull();
    expect(api).toHaveBeenCalledTimes(1);
    expect(api).toHaveBeenCalledWith("/api/v1/reports/headcount");
  });
  it("renders nothing without permission or connection", () => {
    const api = vi.fn();
    const { container } = render(<OperationalReportsPanel api={api} claims={{ permissions: [] }} connected />);
    expect(container).toBeEmptyDOMElement();
    expect(api).not.toHaveBeenCalled();
  });
  it("shows an error message when the API fails", async () => {
    const api = vi.fn(async () => { throw new Error("Report unavailable"); });
    render(<OperationalReportsPanel api={api} claims={{ permissions: ["delivery:engagement:read"] }} connected />);
    expect(await screen.findByText(/Report unavailable/)).toBeInTheDocument();
  });
});
