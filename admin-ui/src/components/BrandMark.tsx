/**
 * BrandMark：Sandbox-PTS 的品牌标记（沙箱立方体 + 运行时节点）。
 * 外层沿用 ALKAID 的 .ak-logo 渐变圆角底，内部为 currentColor 线性图标，
 * 深/浅色主题下都跟随 .ak-logo 的前景色。
 */
export default function BrandMark({ size = 28, className = "ak-logo" }: { size?: number; className?: string }) {
  const glyph = Math.round(size * 0.68);
  return (
    <span className={className} style={{ width: size, height: size, borderRadius: Math.round(size * 0.28) }} aria-hidden="true">
      <svg viewBox="0 0 24 24" width={glyph} height={glyph} fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <path d="M12 2.9 4.1 7.1v9.8L12 21.1l7.9-4.2V7.1L12 2.9Z" />
        <path d="M4.1 7.1 12 11.3l7.9-4.2" />
        <path d="M12 11.3v9.8" opacity="0.5" />
        <circle cx="12" cy="7.1" r="1.45" fill="currentColor" stroke="none" />
      </svg>
    </span>
  );
}
