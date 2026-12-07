interface TowerCrestProps {
  className?: string;
}

export function TowerCrest({ className = "h-6 w-6" }: TowerCrestProps) {
  return (
    <svg
      viewBox="0 0 32 32"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={className}
      aria-hidden="true"
    >
      {/* Spire cross */}
      <path d="M16 2.5V8M13.5 5H18.5" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" />
      {/* Belfry roof */}
      <path
        d="M9 12.5L16 8L23 12.5"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      {/* Tower walls & base */}
      <path
        d="M10.5 12.5V27.5H21.5V12.5M8.5 27.5H23.5"
        stroke="currentColor"
        strokeWidth="1.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      {/* Bell inside arch */}
      <path
        d="M13 21.5C13 18.8 14.2 17 16 17C17.8 17 19 18.8 19 21.5L20 23H12L13 21.5Z"
        fill="currentColor"
        fillOpacity="0.2"
        stroke="currentColor"
        strokeWidth="1.4"
        strokeLinejoin="round"
      />
      <circle cx="16" cy="24.2" r="1.1" fill="currentColor" />
    </svg>
  );
}
