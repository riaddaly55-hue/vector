import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { App } from "../App";
import { EnergyCore, toCoreState } from "../components/core/EnergyCore";
import { I18nProvider } from "../i18n/I18n";
import { caps, mockFetch, status, TOKEN } from "./fixtures";

const routes = {
  "/api/v1/system/status": status,
  "/api/v1/capabilities": caps,
  "/api/v1/guardian/approvals": {
    items: [{ id: "ap1", actor: "agent:research", tool: "web_read", summary: "fetch arxiv", risk: "R0", reason: "", status: "pending", expires_at: 0 }],
  },
  "/api/v1/guardian/approvals/ap1": { status: "approved" },
};

describe("App", () => {
  it("shows the connect screen without a token", () => {
    render(<App />);
    expect(screen.getByText("Connect to V.E.C.T.O.R.")).toBeInTheDocument();
  });

  it("renders live backend data in the dashboard", async () => {
    sessionStorage.setItem("vector.token", TOKEN);
    mockFetch(routes);
    render(<App />);
    expect(await screen.findByText(/edge-lite · v0.1.0.dev1/)).toBeInTheDocument();
    expect(screen.getByText(/Intel Celeron N4020/)).toBeInTheDocument();
    expect(await screen.findByText(/M3 · Built/)).toBeInTheDocument();
    expect(screen.getByText(/M1 · Planned/)).toBeInTheDocument();
    expect(screen.getByText(/M2 · In progress/)).toBeInTheDocument();
    expect(await screen.findByText(/Intact · 7 records/)).toBeInTheDocument();
    expect(screen.getByTestId("status")).toHaveTextContent("Operational");
    // The command bar must not pretend the engine exists yet.
    expect(screen.getByRole("textbox")).toBeDisabled();
  });

  it("approves a pending Guardian request through the API", async () => {
    sessionStorage.setItem("vector.token", TOKEN);
    const spy = mockFetch(routes);
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    await waitFor(() =>
      expect(spy.mock.calls.some(([url, init]) => String(url).endsWith("/guardian/approvals/ap1") && init?.method === "POST")).toBe(true),
    );
  });

  it("hides approval actions in read-only preview mode", async () => {
    sessionStorage.setItem("vector.token", TOKEN);
    mockFetch({ ...routes, "/api/v1/system/status": { ...status, admin_actions_enabled: false } });
    render(<App />);
    expect(await screen.findByText(/Read-only preview/)).toBeInTheDocument();
    expect(await screen.findByText("web_read")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).toBeNull();
  });

  it("flags a tampered audit chain", async () => {
    sessionStorage.setItem("vector.token", TOKEN);
    mockFetch({ ...routes, "/api/v1/system/status": { ...status, guardian: { ...status.guardian, audit_ok: false } } });
    render(<App />);
    expect(await screen.findByText(/TAMPERED/)).toBeInTheDocument();
    expect(screen.getByTestId("status")).toHaveTextContent("Degraded");
  });

  it("switches to Arabic with RTL layout", async () => {
    sessionStorage.setItem("vector.token", TOKEN);
    mockFetch(routes);
    render(<App />);
    await act(async () => fireEvent.click(screen.getByRole("button", { name: "العربية" })));
    expect(document.documentElement.dir).toBe("rtl");
    expect(document.documentElement.lang).toBe("ar");
    expect(screen.getByText("الحارس")).toBeInTheDocument();
  });
});

describe("EnergyCore", () => {
  it("maps unknown states to idle and exposes state accessibly", () => {
    expect(toCoreState("thinking")).toBe("thinking");
    expect(toCoreState("hacked")).toBe("idle");
    render(<I18nProvider initial="en"><EnergyCore state="alert" /></I18nProvider>);
    expect(screen.getByRole("img", { name: "Core state: alert" })).toHaveAttribute("data-state", "alert");
  });
});
