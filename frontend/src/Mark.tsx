export function Mark() {
  return (
    <svg viewBox="0 0 36 36" width="34" height="34" aria-hidden="true">
      <rect width="36" height="36" rx="11" fill="#405cf3" />
      <path d="m9 12 9-5 10 5-10 6z" fill="#fff" />
      <path d="m9 17 9 5 10-5v4l-10 6-9-6z" fill="#b2ceff" />
      <path d="M9 21v-4l9 5v5z" fill="#fff" />
    </svg>
  )
}

export function Bot() {
  return (
    <svg aria-hidden="true" viewBox="0 0 226 126" className="bot">
      <defs>
        <linearGradient id="shell" x1="0" y1="0" x2=".65" y2="1">
          <stop stopColor="white" />
          <stop offset=".55" stopColor="#edf5ff" />
          <stop offset="1" stopColor="#b5caff" />
        </linearGradient>
        <linearGradient id="face" x2="0.1" y2="1">
          <stop stopColor="#172764" />
          <stop offset="1" stopColor="#0a1336" />
        </linearGradient>
        <linearGradient id="blue" x2=".2" y2=".9">
          <stop stopColor="#7ac8ff" />
          <stop offset="1" stopColor="#3948f4" />
        </linearGradient>
        <radialGradient id="shadow">
          <stop stopColor="#5472fd" stopOpacity=".22" />
          <stop offset="1" stopColor="#667bff" stopOpacity="0" />
        </radialGradient>
      </defs>
      <ellipse cx="112" cy="114" rx="66" ry="10" fill="url(#shadow)" />
      <g transform="rotate(-6 112 67)">
        <path d="M111 34V16" stroke="#5770ee" strokeWidth="4" />
        <circle cx="111" cy="15" r="6" fill="url(#blue)" />
        <rect x="57" y="50" width="112" height="29" rx="11" fill="url(#blue)" />
        <rect x="67" y="28" width="92" height="70" rx="29" fill="url(#shell)" stroke="#b5ccff" />
        <rect
          x="75"
          y="41"
          width="76"
          height="46"
          rx="20"
          fill="url(#face)"
          stroke="#a4bdf7"
          strokeWidth="2"
        />
        <path
          d="M83 60q2-14 18-14h18"
          stroke="#fff"
          strokeOpacity=".25"
          strokeWidth="2"
          strokeLinecap="round"
          fill="none"
        />
        <g fill="#7decff">
          <rect x="93" y="54" rx="4" width="8" height="16" />
          <rect x="124" y="54" rx="4" width="8" height="16" />
        </g>
        <path
          d="M107 71q5 6 11 0"
          fill="none"
          stroke="#97f5ff"
          strokeWidth="2.5"
          strokeLinecap="round"
        />
        <ellipse
          cx="70"
          cy="93"
          rx="8"
          ry="13"
          transform="rotate(48 70 93)"
          fill="url(#shell)"
          stroke="#c7d7ff"
        />
        <ellipse
          cx="166"
          cy="86"
          rx="8"
          ry="13"
          transform="rotate(35 166 86)"
          fill="url(#shell)"
          stroke="#c7d7ff"
        />
      </g>
      <path
        d="M171 11q0 13 12 14-12 2-12 14-2-12-13-14 12-1 13-14M41 58q1 9 10 10-9 0-10 10-1-10-10-10 9-1 10-10"
        fill="#6883fc"
      />
      <circle cx="58" cy="29" r="3" fill="#92c5ff" />
      <circle cx="188" cy="73" r="3.5" fill="#ac98ff" />
    </svg>
  )
}
