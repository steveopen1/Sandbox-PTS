import { useEffect, useRef } from "react";

/**
 * 环境背板（复刻 ALKAID abyss-backdrop）：外壳色由 body 承担，这里只画
 * 右上品牌蓝 / 左下蓝紫两束光池，以及静态拓扑网格（节点 + 邻近连线）。
 */
export default function Backdrop() {
  const ref = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const cv = ref.current;
    if (!cv) return;
    let raf = 0;
    const draw = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const w = window.innerWidth;
      const h = window.innerHeight;
      cv.width = Math.max(1, Math.floor(w * dpr));
      cv.height = Math.max(1, Math.floor(h * dpr));
      const g = cv.getContext("2d");
      if (!g) return;
      g.setTransform(dpr, 0, 0, dpr, 0, 0);
      g.clearRect(0, 0, w, h);
      let seed = 20261218;
      const rnd = () => {
        seed = (seed * 1664525 + 1013904223) % 4294967296;
        return seed / 4294967296;
      };
      const n = Math.min(130, Math.max(36, Math.round((w * h) / 30000)));
      const pts: { x: number; y: number; r: number }[] = [];
      for (let i = 0; i < n; i += 1) pts.push({ x: rnd() * w, y: rnd() * h, r: 0.6 + rnd() * 1.0 });
      const link = Math.max(120, Math.round(Math.min(w, h) * 0.17));
      g.lineWidth = 1;
      for (let i = 0; i < pts.length; i += 1) {
        for (let j = i + 1; j < pts.length; j += 1) {
          const dx = pts[i].x - pts[j].x;
          const dy = pts[i].y - pts[j].y;
          const d = Math.hypot(dx, dy);
          if (d < link) {
            g.strokeStyle = `rgba(129,167,255,${(0.11 * (1 - d / link)).toFixed(3)})`;
            g.beginPath();
            g.moveTo(pts[i].x, pts[i].y);
            g.lineTo(pts[j].x, pts[j].y);
            g.stroke();
          }
        }
      }
      for (const p of pts) {
        g.fillStyle = "rgba(129,167,255,0.24)";
        g.beginPath();
        g.arc(p.x, p.y, p.r, 0, Math.PI * 2);
        g.fill();
      }
    };
    const schedule = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(draw);
    };
    draw();
    window.addEventListener("resize", schedule);
    return () => {
      window.removeEventListener("resize", schedule);
      cancelAnimationFrame(raf);
    };
  }, []);

  return (
    <div className="ak-backdrop" aria-hidden="true">
      <div className="ak-backdrop__pool ak-backdrop__pool--a" />
      <div className="ak-backdrop__pool ak-backdrop__pool--b" />
      <canvas ref={ref} className="ak-backdrop__canvas" />
    </div>
  );
}
