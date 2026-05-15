/**
 * Tailwind CSS 設定 (Feature Locator T17 H-7)。
 *
 * 目的:
 *   - CDN (`https://cdn.tailwindcss.com`) 依存を排除し、本番デプロイで
 *     オフライン稼働 + CSP `script-src 'self'` 厳格化を可能にする。
 *   - design tokens (Stitch UI / Material Design 3 風) を base.html.j2 と
 *     同等の値で固定し、外観回帰を避ける。
 */
module.exports = {
  darkMode: "class",
  content: [
    "./src/feature_locator/web/templates/**/*.html.j2",
    "./src/feature_locator/web/templates/**/*.html",
  ],
  theme: {
    extend: {
      colors: {
        "outline-variant": "#c4c5d6",
        outline: "#747686",
        "surface-bright": "#fbf8ff",
        "surface-dim": "#dad9e4",
        "surface-container-low": "#f4f2fe",
        "surface-container-highest": "#e2e1ec",
        "surface-variant": "#e2e1ec",
        "surface-container-lowest": "#ffffff",
        "surface-container": "#eeedf8",
        "surface-container-high": "#e8e7f2",
        background: "#fbf8ff",
        surface: "#fbf8ff",
        "surface-card": "#FFFFFF",
        primary: "#1a40c2",
        "primary-container": "#3b5bdb",
        "primary-fixed": "#dde1ff",
        secondary: "#5c5f60",
        "secondary-container": "#dee0e2",
        tertiary: "#863700",
        "on-surface": "#1a1b23",
        "on-surface-variant": "#444654",
        "on-primary": "#ffffff",
        "on-primary-container": "#e2e5ff",
        "on-secondary": "#ffffff",
        "on-error": "#ffffff",
        "text-primary": "#1F2937",
        "text-muted": "#4B5563",
        error: "#ba1a1a",
        "error-red": "#DC2626",
        "error-container": "#ffdad6",
        "border-subtle": "#E4E7EB",
        "warning-amber": "#B45309",
        "mark-highlight": "rgba(59, 91, 219, 0.15)",
        "inverse-on-surface": "#f1effb",
        "inverse-surface": "#2f3038",
        "inverse-primary": "#b8c3ff",
      },
      borderRadius: {
        DEFAULT: "0.125rem",
        lg: "0.25rem",
        xl: "0.5rem",
        full: "0.75rem",
      },
      spacing: {
        "card-padding": "24px",
        gutter: "24px",
        unit: "8px",
        "max-content-width": "1280px",
        "header-height": "64px",
        "sidebar-width": "280px",
      },
      fontFamily: {
        "body-default": ["Inter", "system-ui", "sans-serif"],
        "headline-xl": ["Inter"],
        "headline-lg": ["Inter"],
        "headline-md": ["Inter"],
        "label-caps": ["Inter"],
        "body-sm": ["Inter"],
        "monospace-path": ["JetBrains Mono", "Consolas", "monospace"],
      },
      fontSize: {
        "body-default": ["14px", { lineHeight: "1.6", fontWeight: "400" }],
        "body-sm": ["13px", { lineHeight: "1.5", fontWeight: "400" }],
        "headline-xl": ["32px", { lineHeight: "1.2", fontWeight: "300" }],
        "headline-lg": ["24px", { lineHeight: "1.3", fontWeight: "600" }],
        "headline-md": ["20px", { lineHeight: "1.4", fontWeight: "600" }],
        "label-caps": [
          "12px",
          { lineHeight: "1", letterSpacing: "0.05em", fontWeight: "600" },
        ],
        "monospace-path": ["13px", { lineHeight: "1.4", fontWeight: "400" }],
      },
    },
  },
  plugins: [
    require("@tailwindcss/forms"),
    require("@tailwindcss/container-queries"),
  ],
};
