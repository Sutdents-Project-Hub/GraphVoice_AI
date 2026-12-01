import type { ReactNode } from "react";

const drawings = {
  upload: <><path d="M10 13V3m-4 4 4-4 4 4"/><path d="M3 12v4a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-4"/></>,
  microphone: <><rect x="7" y="2" width="6" height="10" rx="3"/><path d="M4 9v1a6 6 0 0 0 12 0V9m-6 7v2m-3 0h6"/></>,
  stop: <rect x="5" y="5" width="10" height="10" rx="1"/>,
  play: <path d="m6 3 10 7-10 7Z"/>,
  info: <><circle cx="10" cy="10" r="7.5"/><path d="M10 9.5V14m0-8v.25"/></>,
  check: <path d="m4 10 4 4 8-8"/>,
  warning: <><path d="M9 3.8a1.2 1.2 0 0 1 2 0l6.6 11.4a1 1 0 0 1-.9 1.5H3.3a1 1 0 0 1-.9-1.5Z"/><path d="M10 8v3m0 2.5v.25"/></>,
  right: <path d="M3 10h13m-5-5 5 5-5 5"/>,
  up: <path d="M10 17V4M5 9l5-5 5 5"/>,
  plus: <path d="M4 10h12M10 4v12"/>,
  minus: <path d="M4 10h12"/>,
  close: <path d="m5 5 10 10M15 5 5 15"/>,
  ruler: <path d="M4 13v-3m4 3V6m4 7v-3m4 3v-3"/>,
  chart: <><path d="M4 3v13h13"/><path d="m6 12 4-4 3 2 4-5"/></>,
} satisfies Record<string, ReactNode>;

export function Icon({ name }: { name: keyof typeof drawings }) {
  return (
    <svg className="icon" width="20" height="20" viewBox="0 0 20 20" fill="none"
      stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round"
      aria-hidden="true" focusable="false">
      {drawings[name]}
    </svg>
  );
}
