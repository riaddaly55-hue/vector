import { createContext, useContext, useSyncExternalStore } from "react";
import type { ChatState, ChatStore } from "./store";

export const ChatContext = createContext<ChatStore | null>(null);

export function useChatStore(): ChatStore {
  const store = useContext(ChatContext);
  if (!store) throw new Error("useChatStore must be used inside <ChatContext.Provider>");
  return store;
}

/** Subscribe to a slice of the chat state; components re-render only when it changes. */
export function useChat<T>(select: (s: ChatState) => T): T {
  const store = useChatStore();
  return useSyncExternalStore(store.subscribe, () => select(store.getState()));
}
