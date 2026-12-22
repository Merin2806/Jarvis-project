import { useEffect, useRef } from "react";

export default function Waveform({ state }) {
  const leftWaveRef = useRef(null);
  const rightWaveRef = useRef(null);

  useEffect(() => {
    let animationId;
    let phase = 0;

    const updateWaves = () => {
      phase += 0.12;

      let maxAmp = 1.5;
      let freq = 0.03;

      if (state === "speaking") {
        maxAmp = 26 + Math.sin(phase * 2) * 10;
        freq = 0.08;
      } else if (state === "listening" || state === "wake_word_detected") {
        maxAmp = 9 + Math.sin(phase) * 3;
        freq = 0.045;
      } else if (state === "processing" || state === "transcribing" || state === "thinking" || state === "tool_executing") {
        maxAmp = 4 + Math.sin(phase * 1.5) * 2;
        freq = 0.12;
      } else if (state === "confirmation_required") {
        maxAmp = 6;
        freq = 0.06;
      } else if (state === "error" || state === "offline") {
        maxAmp = 0.6;
        freq = 0.02;
      }

      const generateWavePath = (startX, endX) => {
        const width = endX - startX;
        const points = [];
        const segments = 45;

        for (let i = 0; i <= segments; i++) {
          const x = startX + (i / segments) * width;
          const envelope = Math.sin((i / segments) * Math.PI);
          const noise = Math.sin(x * freq + phase) * Math.cos(x * 0.02 - phase * 0.5);
          const y = 400 + envelope * maxAmp * noise;
          points.push(`${i === 0 ? "M" : "L"} ${x.toFixed(1)} ${y.toFixed(1)}`);
        }
        return points.join(" ");
      };

      if (leftWaveRef.current) {
        leftWaveRef.current.setAttribute("d", generateWavePath(50, 320));
      }
      if (rightWaveRef.current) {
        rightWaveRef.current.setAttribute("d", generateWavePath(480, 750));
      }

      animationId = requestAnimationFrame(updateWaves);
    };

    updateWaves();
    return () => cancelAnimationFrame(animationId);
  }, [state]);

  const strokeColor =
    state === "error"
      ? "#ff1744"
      : state === "confirmation_required"
        ? "#ffea00"
        : state === "offline"
          ? "#663322"
          : "#ff3c00";

  return (
    <>
      <path ref={leftWaveRef} fill="none" stroke={strokeColor} strokeWidth="2.5" filter="url(#glow)" />
      <path ref={rightWaveRef} fill="none" stroke={strokeColor} strokeWidth="2.5" filter="url(#glow)" />
    </>
  );
}
