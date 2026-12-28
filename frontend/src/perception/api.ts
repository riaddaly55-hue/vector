/** Perception REST calls. Only structured results are sent; there is no call that uploads a frame. */
import { api, getToken } from "../api/client";
import type { CameraEvent, Explanation, Observation, PerceptionStatus, Scene } from "./types";

const BASE = "/perception";

type Detail = Record<string, string | number | boolean | null>;

export const perceptionApi = {
  status: () => api.get<PerceptionStatus>(`${BASE}/status`),
  /** Camera and consent changes go to the Guardian audit log. */
  event: (type: CameraEvent, detail: Detail = {}) => api.post<PerceptionStatus>(`${BASE}/events`, { type, detail }, { keepalive: true }), // also when the page is just closing
  observe: (observation: Observation, conversationId: string | null) =>
    api.post<{ scene: Scene; explanation: Explanation }>(`${BASE}/observations`, { observation, conversation_id: conversationId }),
  latest: (lang: "en" | "ar", conversationId?: string | null) =>
    api.get<{ age_s: number; scene: Scene; explanation: Explanation }>(
      `${BASE}/latest?lang=${lang}${conversationId ? `&conversation_id=${encodeURIComponent(conversationId)}` : ""}`,
    ),
  forget: () => api.delete<{ removed: number }>(`${BASE}/observations`),
  decline: (requestId: string, reason = "declined") =>
    api.post<{ declined: boolean }>(`${BASE}/requests/${encodeURIComponent(requestId)}/decline`, { reason }),
  remember: (lang: "en" | "ar", note?: string) =>
    api.post<{ stored: string; image_stored: false }>(`${BASE}/remember`, { language: lang, note: note || null }),
};

/** A pinned model file from the gateway (verified there against its SHA-256), as bytes. */
export async function fetchModel(name: string): Promise<Uint8Array> {
  const headers = new Headers();
  const token = getToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const res = await fetch(`/api/v1${BASE}/models/${encodeURIComponent(name)}`, { headers, credentials: "same-origin" }); // see api/client.ts (Codespaces proxy cookie)
  if (!res.ok) {
    let msg = res.statusText;
    try {
      const d = (await res.json()) as { detail?: { message?: string } };
      msg = d.detail?.message ?? msg;
    } catch {
      /* not JSON */
    }
    throw new Error(msg);
  }
  return new Uint8Array(await res.arrayBuffer());
}
