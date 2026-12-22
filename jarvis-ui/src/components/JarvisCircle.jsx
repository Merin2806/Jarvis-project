import "./JarvisCircle.css";
import Waveform from "./Waveform";

export default function JarvisCircle({
  state = "idle",
  statusMessage = "Jarvis is ready...",
  userQuery = "",
}) {
  return (
    <div className="reactor-stage">
      <div className="circle-wrapper">
        <svg
          viewBox="0 0 800 800"
          className={`arc-reactor-svg ${state}`}
          aria-label="J.A.R.V.I.S. Arc Reactor"
        >
          <defs>
            <filter id="glow" x="-20%" y="-20%" width="140%" height="140%">
              <feGaussianBlur stdDeviation="6" result="blur" />
              <feMerge>
                <feMergeNode in="blur" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
            <filter id="glow-strong" x="-50%" y="-50%" width="200%" height="200%">
              <feGaussianBlur stdDeviation="15" result="blur1" />
              <feGaussianBlur stdDeviation="5" result="blur2" />
              <feMerge>
                <feMergeNode in="blur1" />
                <feMergeNode in="blur2" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
            <filter id="glow-subtle" x="-10%" y="-10%" width="120%" height="120%">
              <feGaussianBlur stdDeviation="2.5" result="blur" />
              <feMerge>
                <feMergeNode in="blur" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>

            <pattern
              id="honeycomb"
              width="16"
              height="27.71"
              patternUnits="userSpaceOnUse"
              patternTransform="scale(1.2)"
            >
              <path
                d="M8 0 L16 4.62 L16 13.86 L8 18.48 L0 13.86 L0 4.62 Z"
                fill="none"
                stroke="rgba(255, 80, 0, 0.45)"
                strokeWidth="0.8"
              />
              <path
                d="M0 27.71 L8 23.09 L16 27.71"
                fill="none"
                stroke="rgba(255, 80, 0, 0.45)"
                strokeWidth="0.8"
              />
            </pattern>

            <radialGradient id="coreGlow" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="#ffffff" />
              <stop offset="25%" stopColor="#ffea00" />
              <stop offset="65%" stopColor="#ff5100" stopOpacity="0.95" />
              <stop offset="100%" stopColor="#7a0000" stopOpacity="0.2" />
            </radialGradient>

            <radialGradient id="reactorBgGlow" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="#ff3300" stopOpacity="0.22" />
              <stop offset="50%" stopColor="#ff2200" stopOpacity="0.06" />
              <stop offset="100%" stopColor="#000000" stopOpacity="0" />
            </radialGradient>

            <linearGradient id="horizontalGlow" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stopColor="#ff2200" stopOpacity="0.8" />
              <stop offset="25%" stopColor="#ff5500" stopOpacity="0.5" />
              <stop offset="42%" stopColor="#ff3300" stopOpacity="0.05" />
              <stop offset="50%" stopColor="#ff2200" stopOpacity="0" />
              <stop offset="58%" stopColor="#ff3300" stopOpacity="0.05" />
              <stop offset="75%" stopColor="#ff5500" stopOpacity="0.5" />
              <stop offset="100%" stopColor="#ff2200" stopOpacity="0.8" />
            </linearGradient>

            <linearGradient id="bracketGlow" x1="0%" y1="0%" x2="100%" y2="0%">
              <stop offset="0%" stopColor="#ff1a00" />
              <stop offset="50%" stopColor="#ffaa00" />
              <stop offset="100%" stopColor="#ff1a00" />
            </linearGradient>
          </defs>

          {/* Background glow behind reactor */}
          <circle cx="400" cy="400" r="300" fill="url(#reactorBgGlow)" pointerEvents="none" />

          {/* Left & Right Concentric Ripples */}
          <g className="audio-ripples" filter="url(#glow)">
            <circle cx="400" cy="400" r="230" fill="none" stroke="url(#horizontalGlow)" strokeWidth="1" />
            <circle cx="400" cy="400" r="260" fill="none" stroke="url(#horizontalGlow)" strokeWidth="1.5" />
            <circle cx="400" cy="400" r="290" fill="none" stroke="url(#horizontalGlow)" strokeWidth="2" />
            <circle cx="400" cy="400" r="320" fill="none" stroke="url(#horizontalGlow)" strokeWidth="1.5" />
            <circle cx="400" cy="400" r="350" fill="none" stroke="url(#horizontalGlow)" strokeWidth="1" />
          </g>

          {/* Horizontal Center Axis Grid Lines */}
          <g className="grid-lines" opacity="0.4">
            <line x1="50" y1="400" x2="750" y2="400" stroke="#ff3c00" strokeWidth="0.5" strokeDasharray="2 15" />
          </g>

          {/* Dynamic Audio Visualizer Waves */}
          <Waveform state={state} />

          {/* Main HUD Circles */}
          <g className="hud-rings">
            <circle cx="400" cy="400" r="210" fill="none" stroke="#ff1a00" strokeWidth="1" strokeDasharray="2 8" opacity="0.3" />
            <circle cx="400" cy="400" r="200" fill="none" stroke="#ff3c00" strokeWidth="1" opacity="0.5" />

            <g className="outer-hud-ring-group">
              <circle cx="400" cy="400" r="185" fill="none" stroke="#ff5500" strokeWidth="3" strokeDasharray="230 60" filter="url(#glow-subtle)" />
              <circle cx="400" cy="400" r="176" fill="none" stroke="#ff1a00" strokeWidth="4" strokeDasharray="1 6" opacity="0.6" />
            </g>

            <g className="middle-hud-ring-group">
              <circle cx="400" cy="400" r="160" fill="none" stroke="#ff7700" strokeWidth="1.5" strokeDasharray="120 40" />
              <circle cx="400" cy="400" r="152" fill="none" stroke="#ff1a00" strokeWidth="3" strokeDasharray="2 12" opacity="0.7" />
            </g>

            <g className="reactor-shields-group" filter="url(#glow-subtle)">
              <circle cx="400" cy="400" r="135" fill="none" stroke="url(#bracketGlow)" strokeWidth="12" strokeDasharray="165 47" />
              <circle cx="400" cy="400" r="143" fill="none" stroke="#ffaa00" strokeWidth="1.5" strokeDasharray="165 47" />
              <circle cx="400" cy="400" r="127" fill="none" stroke="#ff3300" strokeWidth="1" strokeDasharray="165 47" />
            </g>

            <g className="inner-hud-ring-group">
              <circle cx="400" cy="400" r="114" fill="none" stroke="#ff1a00" strokeWidth="1" strokeDasharray="10 30" />
              <circle cx="400" cy="400" r="106" fill="none" stroke="#ffaa00" strokeWidth="5" strokeDasharray="1 8" opacity="0.8" />
            </g>

            <g className="core-frame-ticks" opacity="0.8">
              <circle cx="400" cy="400" r="88" fill="none" stroke="#ff3c00" strokeWidth="1.5" />
              <circle cx="400" cy="400" r="82" fill="none" stroke="#ff5500" strokeWidth="3" strokeDasharray="4 12" />
              <circle cx="400" cy="400" r="76" fill="none" stroke="#ffaa00" strokeWidth="1" strokeDasharray="2 4" />
            </g>
          </g>

          {/* Glowing Center Core */}
          <g className="reactor-core-group">
            <circle cx="400" cy="400" r="62" fill="url(#coreGlow)" filter="url(#glow-strong)" />
            <circle cx="400" cy="400" r="62" fill="url(#honeycomb)" />
            <circle cx="400" cy="400" r="62" fill="none" stroke="#ffea00" strokeWidth="2" filter="url(#glow)" opacity="0.9" />
            <circle cx="400" cy="400" r="15" fill="#ffffff" filter="url(#glow)" />
          </g>

          {/* Footer HUD */}
          <g className="footer-hud">
            <path d="M 280 620 L 265 620 L 265 655 L 280 655" fill="none" stroke="#ff3c00" strokeWidth="2" opacity="0.8" filter="url(#glow-subtle)" />
            <path d="M 520 620 L 535 620 L 535 655 L 520 655" fill="none" stroke="#ff3c00" strokeWidth="2" opacity="0.8" filter="url(#glow-subtle)" />
            <text x="400" y="646" textAnchor="middle" className="jarvis-title-text" filter="url(#glow-subtle)">
              J.A.R.V.I.S.
            </text>
            <g opacity="0.8" filter="url(#glow-subtle)">
              <line x1="290" y1="664" x2="510" y2="664" stroke="#ff3c00" strokeWidth="1.5" />
              <polygon points="400,672 395,664 405,664" fill="#ff3c00" />
              <circle cx="290" cy="664" r="3" fill="#ff3c00" />
              <circle cx="510" cy="664" r="3" fill="#ff3c00" />
              <line x1="345" y1="664" x2="345" y2="669" stroke="#ff3c00" strokeWidth="1.5" />
              <line x1="455" y1="664" x2="455" y2="669" stroke="#ff3c00" strokeWidth="1.5" />
            </g>
          </g>
        </svg>
      </div>

      {userQuery && <p className="user-query">You: &ldquo;{userQuery}&rdquo;</p>}
      <p className="response">{statusMessage}</p>
    </div>
  );
}
