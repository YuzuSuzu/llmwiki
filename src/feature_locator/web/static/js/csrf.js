/**
 * Feature Locator: HTMX に CSRF ヘッダを自動付与する補助スクリプト。
 *
 * H-7 (T17): CSP ``script-src 'self'`` 厳格化のためインラインから
 * 外部ファイルに分離 (base.html.j2 から ``<script>`` インラインを撤去)。
 * NFR-S-04 / R1-C-2 の機能挙動は維持する。
 */
(function () {
  "use strict";

  document.addEventListener("DOMContentLoaded", function () {
    var meta = document.querySelector('meta[name="csrf-token"]');
    var token = meta ? meta.getAttribute("content") : "";
    if (!token || !window.htmx) {
      return;
    }
    document.body.addEventListener("htmx:configRequest", function (evt) {
      evt.detail.headers["X-CSRF-Token"] = token;
    });
  });
})();
