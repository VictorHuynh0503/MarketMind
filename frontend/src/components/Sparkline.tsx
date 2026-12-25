export default function Sparkline({ points, up }: { points: number[]; up: boolean }) {
  if (points.length < 2) return <svg width={72} height={22} aria-hidden />;
  const min = Math.min(...points), max = Math.max(...points), span = max - min || 1;
  const d = points.map((p, i) => `${i ? "L" : "M"}${(i / (points.length - 1)) * 70 + 1},${20 - ((p - min) / span) * 18}`).join(" ");
  return (
    <svg width={72} height={22} aria-hidden>
      <path d={d} fill="none" stroke={up ? "var(--up)" : "var(--down)"} strokeWidth={1.5} strokeLinejoin="round" />
    </svg>
  );
}
