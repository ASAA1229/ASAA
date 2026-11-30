import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import ProjectsPanel from "../../src/ProjectsWorkspace.jsx";
import { axeViolations } from "./helpers.js";

// All records below are TEMPORARY / TEST DATA.
const dashboard = { as_of: "2026-11-30", projects: [{ id: "p1", code: "PRJ-1", name: "TEST DATA project", status: "Active", priority: "High", due_date: "2026-12-31", overdue: false, progress_pct: 50, tasks_by_status: {} }],
  task_status: { Pending: 1, "In Progress": 0, Completed: 1, Cancelled: 0, Overdue: 1 }, overdue_tasks: [{ id: "t1", code: "T1", title: "Late task", project_code: "PRJ-1", assignee_subject: "dev1", due_date: "2026-11-29", days_overdue: 1 }],
  workload: [{ assignee_subject: "dev1", open_tasks: 1, overdue_tasks: 1, estimated_hours: "4.00" }], pending_approvals: { timesheets: 2 } };
const project = { id: "p1", code: "PRJ-1", name: "TEST DATA project", status: "Active", priority: "High", due_date: "2026-12-31", manager_subject: "pm", archived: false };
const task = { id: "t1", project_id: "p1", code: "T1", title: "Late task", status: "Pending", overdue: true, priority: "High", assignee_subject: "dev1", due_date: "2026-11-29", estimated_hours: "4.00", actual_hours: "0.00" };

const router = routes => vi.fn(async (path, options = {}) => {
  const key = Object.keys(routes).find(k => `${options.method || "GET"} ${path}`.startsWith(k));
  if (!key) throw new Error(`unexpected ${options.method || "GET"} ${path}`);
  return routes[key];
});
const all = { "GET /api/v1/delivery/dashboard": dashboard, "GET /api/v1/delivery/projects": [project], "GET /api/v1/delivery/tasks": [task] };

describe("Projects and tasks panel", () => {
  it("shows dashboard, overdue work and tasks and is accessible", async () => {
    const api = router(all);
    const { container } = render(<ProjectsPanel api={api} claims={{ permissions: ["delivery:project:read", "delivery:task:read"] }} connected />);
    expect(await screen.findByText("Late task", { selector: "td" }, { timeout: 3000 }).catch(() => screen.findAllByText(/Late task/))).toBeTruthy();
    expect(screen.getByLabelText("Work dashboard")).toHaveTextContent("Pending approvals: timesheets 2");
    expect(screen.getByLabelText("Tasks")).toHaveTextContent("Pending (overdue)");
    expect(screen.queryByLabelText("Create project")).toBeNull();
    expect(screen.queryByText("Start")).toBeNull();
    expect(await axeViolations(container)).toEqual([]);
  });

  it("does not call the API without permission", () => {
    const api = router({});
    const { container } = render(<ProjectsPanel api={api} claims={{ permissions: [] }} connected />);
    expect(container).toBeEmptyDOMElement();
    expect(api).not.toHaveBeenCalled();
  });

  it("starts a task through the API and reloads", async () => {
    const calls = [];
    const api = vi.fn(async (path, options = {}) => {
      calls.push(`${options.method || "GET"} ${path}`);
      if (path === "/api/v1/delivery/dashboard") return dashboard;
      if (path === "/api/v1/delivery/projects") return [project];
      if (path === "/api/v1/delivery/tasks") return [task];
      if (path === "/api/v1/delivery/tasks/t1/status") return { ...task, status: "In Progress" };
      throw new Error(`unexpected ${path}`);
    });
    render(<ProjectsPanel api={api} claims={{ permissions: ["delivery:project:read", "delivery:task:read", "delivery:task:write"] }} connected />);
    await userEvent.click(await screen.findByText("Start"));
    await waitFor(() => expect(calls).toContain("POST /api/v1/delivery/tasks/t1/status"));
    expect(await screen.findByRole("status")).toHaveTextContent("Task in progress.");
    expect(api.mock.calls.find(([p]) => p === "/api/v1/delivery/tasks/t1/status")[1].body).toBe(JSON.stringify({ status: "In Progress" }));
  });

  it("requires a reason before cancelling a task", async () => {
    const api = router(all);
    render(<ProjectsPanel api={api} claims={{ permissions: ["delivery:project:read", "delivery:task:read", "delivery:task:write"] }} connected />);
    await userEvent.click(await screen.findByText("Cancel"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Enter a reason first.");
    expect(within(screen.getByLabelText("Tasks")).queryAllByRole("row").length).toBeGreaterThan(1);
  });

  it("opens project budget and task detail panels from the lists", async () => {
    const api = vi.fn(async (path) => {
      if (path === "/api/v1/delivery/dashboard") return dashboard;
      if (path === "/api/v1/delivery/projects") return [project];
      if (path === "/api/v1/delivery/tasks") return [task];
      if (path.endsWith("/budget")) return { currency: "INR", budget_amount: "100.00", lines: {}, actual: "0.00", committed: "0.00", total_spend: "0.00", remaining: "100.00", spend_pct: "0.0", over_budget: false, other_currency_items_not_converted: 0 };
      if (path.endsWith("/overview")) return { members: [{ subject: "pm", role: "Manager" }] };
      if (path.endsWith("/tasks/t1")) return { depends_on: [], subtasks: [] };
      return [];
    });
    render(<ProjectsPanel api={api} claims={{ permissions: ["delivery:project:read", "delivery:task:read"] }} connected />);
    await userEvent.click(await screen.findByText("Budget and members"));
    expect(await screen.findByLabelText("Project PRJ-1 details")).toBeInTheDocument();
    await userEvent.click(screen.getByText("Details"));
    expect(await screen.findByLabelText("Task T1 details")).toBeInTheDocument();
  });
});
