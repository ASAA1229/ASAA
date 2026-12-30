import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import App from "../../src/App.jsx";
import { axeViolations, makeToken, mockApi } from "./helpers.js";

const signIn = async () => {
  mockApi({ "GET /health": { status: "ok" }, "GET /api/v1/me": { subject: "u1", organization_id: "org-a", permissions: [] } });
  render(<App />);
  await userEvent.click(screen.getByPlaceholderText(/Paste a development access token/));
  await userEvent.paste(makeToken({ sub: "u1", name: "Test Person", email: "person@example.test", org_id: "org-a", permissions: [] }));
  await userEvent.click(screen.getByRole("button", { name: /Connect with development token/ }));
  await screen.findByText("API connected");
};
const icon = () => screen.getByRole("button", { name: "Settings and account" });
const card = () => document.querySelector(".settings-card");

describe("settings menu", () => {
  it("keeps the account, connection and sign-out out of the sidebar until the icon is opened", async () => {
    await signIn();
    for (const text of ["Secure workspace", "ASAA Workspace", "Connection settings", "Sign out", "person@example.test"]) expect(screen.queryByText(text), text).toBeNull();
    expect(within(document.querySelector("nav")).queryByRole("button", { name: "Settings" })).toBeNull();
    await userEvent.click(icon());
    expect(icon()).toHaveAttribute("aria-expanded", "true");
    expect(within(card()).getByText("Test Person")).toBeInTheDocument();
    expect(within(card()).getByText("person@example.test")).toBeInTheDocument();
    expect(await axeViolations(document.body)).toEqual([]);
  });

  it("opens the connection dialog and the settings page, and signs out", async () => {
    await signIn();
    await userEvent.click(icon());
    await userEvent.click(screen.getByRole("button", { name: "Connection settings" }));
    expect(card()).toBeNull();
    expect(screen.getByRole("dialog", { name: "API connection" })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    await userEvent.click(icon());
    await userEvent.click(screen.getByRole("button", { name: "All settings" }));
    expect(screen.getByRole("heading", { level: 1, name: "Settings" })).toBeInTheDocument();
    await userEvent.click(icon());
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("button", { name: /Connect with development token/ })).toBeInTheDocument();
    await userEvent.click(icon());
    expect(within(card()).getByText("Not signed in")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
  });

  it("closes with Escape, a press beside it or a second click", async () => {
    await signIn();
    await userEvent.click(icon());
    await userEvent.keyboard("{Escape}");
    expect(card()).toBeNull();
    expect(icon()).toHaveFocus();
    await userEvent.click(icon());
    fireEvent.pointerDown(document.body);
    expect(card()).toBeNull();
    await userEvent.click(icon());
    await userEvent.click(icon());
    expect(card()).toBeNull();
  });
});
