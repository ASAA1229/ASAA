import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ProjectDetail, TaskDetail, explain } from "../../src/ProjectDetail.jsx";
import { axeViolations } from "./helpers.js";

// All records below are TEMPORARY / TEST DATA.
const project = { id: "p1", code: "PRJ-1", name: "TEST DATA project" };
const budget = { project_id: "p1", currency: "INR", budget_amount: "5000.00", lines: { expenses: "250.00", purchase_orders: "840.00", purchase_requests: "0.00", time_at_project_rate: "400.00" },
  actual: "650.00", committed: "840.00", total_spend: "1490.00", remaining: "3510.00", spend_pct: "29.8", over_budget: false, other_currency_items_not_converted: 1 };
const overview = { members: [{ subject: "pm", role: "Manager" }, { subject: "dev1", role: "Developer" }] };
const err = detail => Object.assign(new Error(JSON.stringify(detail)), {});

function makeApi(routes) {
  const calls = [];
  const api = vi.fn(async (path, options = {}) => {
    const method = options.method || "GET";
    calls.push({ method, path, body: options.body ? JSON.parse(options.body) : undefined });
    const handler = routes[`${method} ${path}`];
    if (handler === undefined) throw new Error(`unexpected ${method} ${path}`);
    if (typeof handler === "function") return handler(options);
    return handler;
  });
  api.calls = calls;
  return api;
}
const projectRoutes = { "GET /api/v1/delivery/projects/p1/budget": budget, "GET /api/v1/delivery/projects/p1/overview": overview };
const ALL = ["delivery:project:read", "delivery:project:write", "delivery:project:manage"];

describe("explain", () => {
  it("turns API codes into plain language and keeps unknown text", () => {
    expect(explain(err({ code: "dependency_cycle" }))).toMatch(/cycle/);
    expect(explain(err({ code: "dependencies_incomplete", blocked_by: ["A", "B"] }))).toMatch(/Blocked by: A, B/);
    expect(explain(new Error("Forbidden"))).toBe("Forbidden");
  });
});

describe("ProjectDetail", () => {
  it("shows committed versus actual, the budget lines and members, and is accessible", async () => {
    const api = makeApi(projectRoutes);
    const { container } = render(<ProjectDetail api={api} permissions={ALL} project={project} />);
    const region = await screen.findByLabelText("Project PRJ-1 details");
    await waitFor(() => expect(region).toHaveTextContent("840.00"));
    expect(region).toHaveTextContent("Committed");
    expect(region).toHaveTextContent("Actual");
    expect(region).toHaveTextContent("purchase orders");
    expect(region).toHaveTextContent("1 item(s) in another currency are not included.");
    expect(region).toHaveTextContent("dev1");
    expect(await axeViolations(container)).toEqual([]);
  });

  it("shows the open-task guard message when a member cannot be removed", async () => {
    const api = makeApi({ ...projectRoutes, "DELETE /api/v1/delivery/projects/p1/members/dev1": () => { throw err({ code: "member_has_open_tasks" }); } });
    render(<ProjectDetail api={api} permissions={ALL} project={project} />);
    await userEvent.click(await screen.findByText("Remove dev1"));
    expect(await screen.findByRole("alert")).toHaveTextContent("still has open tasks");
    expect(screen.queryByText("Remove pm")).toBeNull();  // the manager is never removable
  });

  it("adds a member, sets budget and rate through PATCH, and reloads", async () => {
    const api = makeApi({ ...projectRoutes, "POST /api/v1/delivery/projects/p1/members": { subject: "dev2" }, "PATCH /api/v1/delivery/projects/p1": {} });
    render(<ProjectDetail api={api} permissions={ALL} project={project} />);
    await userEvent.type(await screen.findByLabelText("Member subject"), "dev2");
    await userEvent.click(screen.getByText("Add member"));
    await waitFor(() => expect(api.calls).toContainEqual({ method: "POST", path: "/api/v1/delivery/projects/p1/members", body: { subject: "dev2", role: "Member" } }));
    await userEvent.type(screen.getByLabelText("Budget amount"), "6000.00");
    await userEvent.click(screen.getByText("Set budget"));
    await userEvent.type(screen.getByLabelText("Hourly billing rate"), "250.00");
    await userEvent.click(screen.getByText("Set rate"));
    await waitFor(() => expect(api.calls.filter(c => c.method === "PATCH").map(c => c.body)).toEqual([{ budget_amount: "6000.00" }, { hourly_rate: "250.00" }]));
    expect(await screen.findByRole("status")).toHaveTextContent("Hourly rate updated and audited.");
  });

  it("hides every edit control without write or manage permission", async () => {
    const api = makeApi(projectRoutes);
    render(<ProjectDetail api={api} permissions={["delivery:project:read"]} project={project} />);
    await screen.findByText("dev1");
    expect(screen.queryByLabelText("Add member")).toBeNull();
    expect(screen.queryByLabelText("Edit budget")).toBeNull();
    expect(screen.queryByLabelText("Edit rate")).toBeNull();
    expect(screen.queryByText("Remove dev1")).toBeNull();
  });

  it("explains a pending billing run when the rate change is refused", async () => {
    const api = makeApi({ ...projectRoutes, "PATCH /api/v1/delivery/projects/p1": () => { throw err({ code: "billing_runs_pending" }); } });
    render(<ProjectDetail api={api} permissions={ALL} project={project} />);
    await userEvent.type(await screen.findByLabelText("Hourly billing rate"), "300");
    await userEvent.click(screen.getByText("Set rate"));
    expect(await screen.findByRole("alert")).toHaveTextContent("billing run is waiting for approval");
  });
});

const task = { id: "t1", code: "T1", title: "TEST DATA build" };
const siblings = [task, { id: "t2", code: "T2", title: "TEST DATA design" }, { id: "t3", code: "T3", title: "TEST DATA test" }];
const taskRoutes = {
  "GET /api/v1/delivery/tasks/t1": { depends_on: ["t2"], subtasks: [] },
  "GET /api/v1/delivery/tasks/t1/comments": [{ id: "c1", author_subject: "dev1", body: "TEST DATA first note", created_at: "2026-11-30T10:00:00Z" }],
  "GET /api/v1/delivery/tasks/t1/attachments": [{ id: "a1", file_name: "spec.pdf", storage_reference: "private-object://t/spec.pdf", uploaded_by: "dev1" }],
  "GET /api/v1/delivery/tasks/t1/activity": [{ action: "task.created", actor: "pm", at: "2026-11-30T09:00:00Z", details: {} }, { action: "task.commented", actor: "dev1", at: "2026-11-30T10:00:00Z", details: {} }],
};
const WRITE = ["delivery:task:read", "delivery:task:write"];

describe("TaskDetail", () => {
  it("shows dependencies by code, comments, attachments and activity history, and is accessible", async () => {
    const api = makeApi(taskRoutes);
    const { container } = render(<TaskDetail api={api} permissions={WRITE} task={task} projectTasks={siblings} />);
    const region = await screen.findByLabelText("Task T1 details");
    await waitFor(() => expect(region).toHaveTextContent("TEST DATA first note"));
    expect(region).toHaveTextContent("T2");
    expect(region).toHaveTextContent("spec.pdf");
    expect(region).toHaveTextContent("task.created");
    expect(region).toHaveTextContent("task.commented");
    expect(await axeViolations(container)).toEqual([]);
  });

  it("offers only other tasks not already depended on, and shows the cycle error", async () => {
    const api = makeApi({ ...taskRoutes, "POST /api/v1/delivery/tasks/t1/dependencies": () => { throw err({ code: "dependency_cycle" }); } });
    render(<TaskDetail api={api} permissions={WRITE} task={task} projectTasks={siblings} />);
    const select = await screen.findByLabelText("Depends on task");
    await waitFor(() => expect([...select.options].map(o => o.textContent)).toEqual(["Select a task", "T3 TEST DATA test"]));  // not itself, not T2
    await userEvent.selectOptions(select, "t3");
    await userEvent.click(screen.getByText("Add dependency"));
    expect(await screen.findByRole("alert")).toHaveTextContent("would create a cycle");
    expect(api.calls).toContainEqual({ method: "POST", path: "/api/v1/delivery/tasks/t1/dependencies", body: { depends_on_task_id: "t3" } });
  });

  it("removes a dependency", async () => {
    const api = makeApi({ ...taskRoutes, "DELETE /api/v1/delivery/tasks/t1/dependencies/t2": { depends_on: [] } });
    render(<TaskDetail api={api} permissions={WRITE} task={task} projectTasks={siblings} />);
    await userEvent.click(await screen.findByText("Remove dependency on T2"));
    await waitFor(() => expect(api.calls).toContainEqual({ method: "DELETE", path: "/api/v1/delivery/tasks/t1/dependencies/t2", body: undefined }));
    expect(await screen.findByRole("status")).toHaveTextContent("Dependency on T2 removed.");
  });

  it("adds a comment and an attachment, and surfaces an unsafe storage reference error", async () => {
    let reject = true;
    const api = makeApi({ ...taskRoutes, "POST /api/v1/delivery/tasks/t1/comments": { id: "c2" },
      "POST /api/v1/delivery/tasks/t1/attachments": () => { if (reject) { reject = false; throw new Error("storage_reference must not carry credentials, a signed query string or an insecure scheme"); } return { id: "a2" }; } });
    render(<TaskDetail api={api} permissions={WRITE} task={task} projectTasks={siblings} />);
    await userEvent.type(await screen.findByLabelText("Comment"), "TEST DATA second note");
    await userEvent.click(screen.getByText("Add comment"));
    await waitFor(() => expect(api.calls).toContainEqual({ method: "POST", path: "/api/v1/delivery/tasks/t1/comments", body: { body: "TEST DATA second note" } }));
    await userEvent.type(screen.getByLabelText("File name"), "x.png");
    await userEvent.type(screen.getByLabelText("Storage reference"), "https://h/x?sig=1");
    await userEvent.click(screen.getByText("Add attachment"));
    expect(await screen.findByRole("alert")).toHaveTextContent("signed query string");
    await userEvent.click(screen.getByText("Add attachment"));
    expect(await screen.findByRole("status")).toHaveTextContent("Attachment recorded.");
  });

  it("is read-only without the write permission", async () => {
    const api = makeApi(taskRoutes);
    render(<TaskDetail api={api} permissions={["delivery:task:read"]} task={task} projectTasks={siblings} />);
    await screen.findByText("TEST DATA first note");
    for (const label of ["Add dependency", "Add comment", "Add attachment"]) expect(screen.queryByLabelText(label)).toBeNull();
    expect(screen.queryByText("Remove spec.pdf")).toBeNull();
    expect(api.calls.every(c => c.method === "GET")).toBe(true);
  });
});
