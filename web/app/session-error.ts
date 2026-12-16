import { ApiError } from "@/lib/api";

export function redirectIfLocked(reason: unknown) {
  if (reason instanceof ApiError && reason.status === 401 &&
      process.env.NEXT_PUBLIC_GRAPHVOICE_DESKTOP !== "1" && window.location.pathname !== "/unlock") {
    window.location.replace("/unlock");
    return true;
  }
  return false;
}
