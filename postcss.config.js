/**
 * PostCSS 設定 (Feature Locator T17 H-7)。
 *
 * tailwindcss CLI が PostCSS plugins を解決する際に参照する。
 * autoprefixer で Chromium 系のベンダープレフィックスを補い、
 * GP01 Edge 等のオンプレ環境でも整合性を保つ。
 */
module.exports = {
  plugins: {
    tailwindcss: {},
    autoprefixer: {},
  },
};
