/** Crownlab's mark: the crown of the app icon (src/qt_ui/assets/crownlab.png), drawn as SVG so it stays sharp. */
export function CrownlabMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 64 64" className={className} role="img" aria-label="Crownlab">
      <defs>
        <linearGradient id="cl-bg" x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#33467a" /><stop offset="1" stopColor="#23315a" />
        </linearGradient>
      </defs>
      <rect x="2" y="2" width="60" height="60" rx="15" fill="url(#cl-bg)" stroke="#43588c" strokeWidth="2" />
      <path d="M13 23.5 23.5 33 32 17l8.5 16L51 23.5 47 44H17Z" fill="none" stroke="#6fd3ff" strokeWidth="4.6" strokeLinejoin="round" />
      <circle cx="32" cy="34.5" r="3.2" fill="#ffc46b" />
      <rect x="19" y="48" width="26" height="4" rx="2" fill="#ffc46b" />
    </svg>
  )
}
