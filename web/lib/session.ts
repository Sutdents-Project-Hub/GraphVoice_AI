let tabSessionId: string | undefined;

export function getSessionId(): string {
  if (typeof window === "undefined") return "";
  tabSessionId ??= window.crypto.randomUUID();
  return tabSessionId;
}
