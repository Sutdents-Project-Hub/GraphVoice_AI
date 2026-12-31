// Loaded on demand: the hand model is several megabytes and only the camera mode needs it.
export type { TrackerFrame, TrackerStatus } from "@/lib/hand-tracker";
export type HandTracker = Awaited<ReturnType<typeof import("@/lib/hand-tracker").createHandTracker>>;

export const loadTracker = () => import("@/lib/hand-tracker").then(module => module.createHandTracker);
