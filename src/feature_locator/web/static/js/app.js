/* Feature Locator UI スクリプト (T13 Phase 7)
 *
 * 責務:
 *   - パスコピーボタン (data-path-copy)
 *   - step-up MFA モーダル開閉 + focus trap
 *   - HTMX 後の aria-live アナウンス
 *
 * 依存:
 *   - HTMX 1.9 (base.html.j2 で読込)
 *   - グローバル: navigator.clipboard
 */

(function () {
  'use strict';

  /** aria-live announcer に文字列を送出する */
  function announce(message) {
    const node = document.getElementById('aria-live-announcer');
    if (!node) return;
    node.textContent = '';
    // 次フレームで再設定 (SR に変化を検知させる)
    requestAnimationFrame(() => {
      node.textContent = message;
    });
  }

  /** クリップボード書き込み (raw / md / ticket 形式) */
  function copyPath(format, value) {
    if (!value) return;
    let text = value;
    if (format === 'md') {
      text = '[`' + value + '`](file://' + value.replace(/\\/g, '/') + ')';
    } else if (format === 'ticket') {
      text = 'path: ' + value;
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(
        () => announce('パスをコピーしました'),
        () => announce('クリップボードへのコピーに失敗しました')
      );
    } else {
      announce('このブラウザはクリップボード API に対応していません');
    }
  }

  document.addEventListener('click', function (ev) {
    const target = ev.target instanceof Element ? ev.target.closest('[data-path-copy]') : null;
    if (target) {
      ev.preventDefault();
      const format = target.getAttribute('data-path-copy') || 'raw';
      const value = target.getAttribute('data-path-value') || '';
      copyPath(format, value);
      return;
    }
    // step-up modal close
    const closer = ev.target instanceof Element ? ev.target.closest('[data-step-up-close]') : null;
    if (closer) {
      ev.preventDefault();
      const modal = document.getElementById('step-up-modal');
      if (modal) {
        modal.setAttribute('hidden', '');
        modal.classList.add('hidden');
      }
    }
  });

  // ESC キーでモーダルを閉じる (a11y)
  document.addEventListener('keydown', function (ev) {
    if (ev.key !== 'Escape') return;
    const modals = document.querySelectorAll('[data-step-up-modal]:not(.hidden)');
    modals.forEach((m) => {
      m.classList.add('hidden');
      m.setAttribute('hidden', '');
    });
  });

  // HTMX 完了時のアナウンス
  document.addEventListener('htmx:afterSwap', function (ev) {
    const node = ev.target;
    if (node && node.id === 'search-results') {
      announce('検索結果を更新しました');
    }
  });
})();
