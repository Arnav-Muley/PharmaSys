const paths = {
  settings: <><path d="M4 7h16M4 17h16" /><circle cx="9" cy="7" r="3" /><circle cx="15" cy="17" r="3" /></>,
  dashboard: <><rect x="3" y="3" width="7" height="7" rx="1.5" /><rect x="14" y="3" width="7" height="7" rx="1.5" /><rect x="3" y="14" width="7" height="7" rx="1.5" /><rect x="14" y="14" width="7" height="7" rx="1.5" /></>,
  medicine: <path d="m9 15 6-6M5 19a5 5 0 0 1 0-7l7-7a5 5 0 0 1 7 7l-7 7a5 5 0 0 1-7 0Z" />,
  supplier: <><path d="M3 7h12v12H3zM15 11h4l3 4v4h-7M3 4h8" /><circle cx="7" cy="19" r="2" /><circle cx="18" cy="19" r="2" /></>,
  batch: <path d="m3 7 9-4 9 4v10l-9 4-9-4V7Zm0 0 9 4 9-4M12 11v10M7 5l10 4" />,
  purchase: <><path d="M4 4h2l2 12h11l2-9H7M12 2v8m-3-3 3 3 3-3" /><circle cx="10" cy="20" r="1" /><circle cx="18" cy="20" r="1" /></>,
  sale: <path d="M5 3h14v18l-3-2-4 2-4-2-3 2V3ZM9 7h6M9 11h6M9 15h3" />,
  expiry: <><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></>,
  stock: <path d="M4 20h16M6 16v-4m6 4V8m6 8V4" />,
  forecast: <path d="m3 17 6-6 4 3 8-10M15 4h6v6M3 21h18" />,
  arrow: <path d="M5 12h14m-5-5 5 5-5 5" />,
  plus: <path d="M12 5v14M5 12h14" />,
  logout: <path d="M9 4H4v16h5M10 12h11m-4-4 4 4-4 4" />,
  menu: <path d="M4 6h16M4 12h16M4 18h16" />,
  close: <path d="m6 6 12 12M6 18 18 6" />,
  search: <><circle cx="10" cy="10" r="6" /><path d="m15 15 5 5" /></>,
  wallet: <><rect x="3" y="5" width="18" height="15" rx="2" /><path d="M3 9h18M16 14h5M5 5V3h12" /></>,
};
export default function Icon({ name, size = 20, ...props }) {
  return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" {...props}>{paths[name] || paths.medicine}</svg>;
}
